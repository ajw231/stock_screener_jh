"""Collect only public annual consensus, independently of DART and price history.

Three bounded workers share one request throttle. All issuers use the same
parser; unvisited issuers are first. Checkpoints preserve estimates on failures.
"""
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from datetime import datetime, timezone, timedelta
from pathlib import Path
from threading import Event, Lock
from urllib.error import HTTPError
import argparse
import copy
import json
import time
from refresh_naver import _read, _write, _fetch, _ticker, parse_annual, PublicDataError


def collect(root, *, max_seconds=1800, workers=3, interval=0.6, fetcher=_fetch, now=None, limit=None):
    root = Path(root)
    now = now or datetime.now(timezone.utc)
    stamp = now.isoformat()
    today = now.astimezone(timezone(timedelta(hours=9))).date().isoformat()
    path = root / 'config/market-consensus.json'
    status_path = root / 'config/consensus-status.json'
    universe = _read(root / 'config/market-universe.json', {})['companies']
    tickers = [_ticker(c['ticker']) for c in universe]
    if not tickers or len(set(tickers)) != len(tickers):
        raise ValueError('Invalid issuer universe')
    output = _read(path, {'schemaVersion': 1, 'bundles': {}, 'ledger': {}})
    if not isinstance(output.get('bundles'), dict) or not isinstance(output.get('ledger'), dict):
        raise ValueError('Invalid saved consensus data')
    # Existing successful public responses remain available during migration.
    public = _read(root / 'config/market-public.json', {}).get('bundles', {})
    ledger, bundles = output['ledger'], output['bundles']
    for ticker in tickers:
        old = public.get(ticker, {})
        if ticker not in bundles and old.get('componentStatus', {}).get('annual', {}).get('status') == 'ok':
            bundles[ticker] = {'forecasts': copy.deepcopy(old['forecasts'])}
    def fresh(ticker):
        entry = ledger.get(ticker, {})
        return entry.get('checkedDate') == today and entry.get('status') in ('collected', 'no_estimates_in_table')
    selected = sorted((t for t in tickers if not fresh(t)), key=lambda t: ledger.get(t, {}).get('attemptedAt', ''))
    if limit is not None:
        selected = selected[:max(0, limit)]
    counts = {'expectedCompanies': len(tickers), 'attemptedCompanies': 0, 'updatedCompanies': 0, 'failedCompanies': 0}
    stop, lock, next_request = Event(), Lock(), [time.monotonic()]
    deadline = time.monotonic() + max_seconds
    errors, consecutive = set(), 0

    def request(ticker):
        with lock:
            delay = max(0, next_request[0] - time.monotonic())
            if stop.is_set() or time.monotonic() + delay >= deadline:
                return ticker, None, 'budget_exhausted'
            time.sleep(delay)
            next_request[0] = time.monotonic() + interval
        if stop.is_set():
            return ticker, None, 'stopped'
        try:
            body = fetcher(f'https://m.stock.naver.com/api/stock/{ticker}/finance/annual')
            return ticker, parse_annual(body, ticker, today, stamp)['forecasts'], None
        except HTTPError as exc:
            code = 'rate_limited' if exc.code == 429 else 'public_access_blocked' if exc.code in (401, 403) else 'http_error'
            exc.close()
            if code in ('rate_limited', 'public_access_blocked'):
                stop.set()
            return ticker, None, code
        except PublicDataError as exc:
            if exc.fatal:
                stop.set()
            return ticker, None, exc.code
        except Exception:
            return ticker, None, 'network_error'

    def checkpoint():
        active = [ledger.get(t, {}) for t in tickers]
        forecasts = [bundles.get(t, {}).get('forecasts', {}) for t in tickers]
        progress = {**counts,
            'forecastsLoaded': sum(any(r.get('status') == 'estimate' for r in f.get('rows', [])) for f in forecasts),
            'checkedCompanies': sum(e.get('status') in ('collected', 'no_estimates_in_table') for e in active),
            'noEstimatesInTable': sum(e.get('status') == 'no_estimates_in_table' for e in active),
            'failedTotalCompanies': sum(e.get('status') == 'failed' for e in active),
            'notAttemptedCompanies': sum(not e for e in active),
            'pendingCompanies': sum(not fresh(t) for t in tickers)}
        report = {'schemaVersion': 1, 'status': 'ok' if progress['pendingCompanies'] == 0 else 'partial' if counts['updatedCompanies'] or any(f.get('rows') for f in forecasts) else 'failed',
            'observedAt': stamp, 'counts': progress, 'errorCodes': sorted(errors),
            'lastSuccessfulAt': stamp if counts['updatedCompanies'] else output.get('lastSuccessfulAt')}
        output.update(observedAt=stamp, lastSuccessfulAt=report['lastSuccessfulAt'])
        _write(path, output)
        _write(status_path, report)
        return report

    queue = iter(selected)
    with ThreadPoolExecutor(max_workers=max(1, min(3, workers))) as pool:
        futures = set()
        def submit_one():
            ticker = next(queue, None)
            if ticker is not None:
                futures.add(pool.submit(request, ticker))
        for _ in range(max(1, min(3, workers))):
            submit_one()
        while futures:
            done, futures = wait(futures, return_when=FIRST_COMPLETED)
            for future in done:
                ticker, forecast, error = future.result()
                if error in ('stopped', 'budget_exhausted'):
                    errors.add(error)
                    stop.set()
                    continue
                counts['attemptedCompanies'] += 1
                if forecast is not None:
                    bundles[ticker] = {'forecasts': forecast}
                    has_estimates = any(r.get('status') == 'estimate' for r in forecast['rows'])
                    ledger[ticker] = {'status': 'collected' if has_estimates else 'no_estimates_in_table', 'attemptedAt': stamp, 'checkedDate': today}
                    counts['updatedCompanies'] += 1
                    consecutive = 0
                else:
                    ledger[ticker] = {'status': 'failed', 'attemptedAt': stamp, 'errorCode': error}
                    counts['failedCompanies'] += 1
                    errors.add(error)
                    consecutive += 1
                    if consecutive >= 5:
                        stop.set()
                        errors.add('repeated_failures')
                if counts['attemptedCompanies'] % 25 == 0:
                    checkpoint()
                    print(f"Consensus: {counts['attemptedCompanies']}/{len(selected)} attempted; {counts['updatedCompanies']} updated", flush=True)
                if time.monotonic() >= deadline:
                    stop.set()
                    errors.add('budget_exhausted')
                if not stop.is_set():
                    submit_one()
    return checkpoint()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--seconds', type=int, default=1800)
    parser.add_argument('--limit', type=int)
    args = parser.parse_args()
    if not 1 <= args.seconds <= 1800 or (args.limit is not None and args.limit < 1):
        parser.error('seconds must be 1..1800 and limit must be positive')
    result = collect(args.root, max_seconds=args.seconds, limit=args.limit)
    print(json.dumps(result, ensure_ascii=True), flush=True)
    raise SystemExit(0 if result['counts']['updatedCompanies'] or not result['counts']['pendingCompanies'] else 1)
