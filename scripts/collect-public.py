"""Bounded all-company collection with independent provider checkpoints.

Naver needs no key; business details reuse DART_API_KEY. Never guesses estimates.
The workflow commits files after each batch, not after a multi-hour full crawl.
"""
import argparse
import copy
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
import sys

from refresh_naver import refresh_naver, _read, _write
from refresh_details import refresh_details, details_counts


def coverage(root):
    universe = _read(root / 'config/market-universe.json', {}).get('companies', [])
    bundles = _read(root / 'config/market-public.json', {}).get('bundles', {})
    counts = dict(expectedCompanies=len(universe), loadedCompanies=0, quotesLoaded=0,
                  pricesLoaded=0, forecastsLoaded=0, epsForecastsLoaded=0,
                  bpsForecastsLoaded=0, noForecastCoverage=0, partialCompanies=0)
    for company in universe:
        bundle = bundles.get(company['ticker'])
        if not bundle:
            continue
        counts['loadedCompanies'] += 1
        counts['quotesLoaded'] += bool(bundle.get('quote', {}).get('price'))
        counts['pricesLoaded'] += bool(bundle.get('prices'))
        forecast = bundle.get('forecasts') or {}
        rows = [r for r in forecast.get('rows', []) if r.get('status') == 'estimate']
        counts['forecastsLoaded'] += bool(rows)
        counts['epsForecastsLoaded'] += any(isinstance(r.get('eps'), (int, float)) and r['eps'] > 0 for r in rows)
        counts['bpsForecastsLoaded'] += any(isinstance(r.get('bps'), (int, float)) and r['bps'] > 0 for r in rows)
        counts['noForecastCoverage'] += forecast.get('status') == 'no_coverage'
        counts['partialCompanies'] += bundle.get('status') == 'partial'
    counts['notCollectedCompanies'] = counts['expectedCompanies'] - counts['loadedCompanies']
    details = _read(root / 'config/market-details.json', {}).get('bundles', {})
    counts.update({'details' + key[0].upper() + key[1:]: value for key, value in details_counts(universe, details).items()})
    return counts


def collect(root, *, tickers=None, max_seconds=240, limit=200, collector=refresh_naver, now=None,
            api_key=None, details_collector=refresh_details, skip_naver=False, skip_details=False):
    now = now or datetime.now(timezone.utc)
    observed = now.isoformat()
    today = now.astimezone(timezone(timedelta(hours=9))).date().isoformat()
    state_path, status_path = root / 'config/refresh-state.json', root / 'config/refresh-status.json'
    state = _read(state_path, {'schemaVersion': 1})
    per_source = max(1, max_seconds // 2) if api_key and not skip_naver and not skip_details else max_seconds
    result = collector(root, today, state=state.get('naver', {}), only_tickers=tickers,
                       max_seconds=per_source, limit=limit, now=now) if not skip_naver else {'status': 'skipped', 'counts': {}, 'errorCodes': []}
    detail_result = details_collector(root, api_key, today, state=state.get('details', {}), only_tickers=tickers,
                                     max_seconds=per_source, limit=limit) if not skip_details else {'status': 'skipped', 'counts': {}, 'errorCodes': []}
    from importlib.util import spec_from_file_location, module_from_spec
    spec = spec_from_file_location('refresh_market', Path(__file__).with_name('refresh-market.py'))
    refresh = module_from_spec(spec)
    spec.loader.exec_module(refresh)
    previous = _read(status_path, {})
    success = bool(result.get('publishable'))
    if success:
        state['naver'] = result['nextState']
    if detail_result.get('publishable'):
        state['details'] = detail_result['nextState']
    if success or detail_result.get('publishable'):
        _write(state_path, state)
    progress = coverage(root)
    report = copy.deepcopy(previous.get('sources', {}).get('naver', refresh.safe_result(result))) if skip_naver else refresh.safe_result(result)
    report.setdefault('counts', {})
    report['counts'].update(progress)
    old = previous.get('sources', {}).get('naver', {})
    report['lastSuccessfulAt'] = observed if success else old.get('lastSuccessfulAt')
    previous.update(schemaVersion=1, lastAttemptAt=observed,
                    lastSuccessfulAt=observed if success else previous.get('lastSuccessfulAt'),
                    status='partial' if success else 'failed', execution='github_actions')
    previous.setdefault('sources', {})['naver'] = report
    details_report = copy.deepcopy(previous['sources'].get('details', refresh.safe_result(detail_result))) if skip_details else refresh.safe_result(detail_result)
    details_report['lastSuccessfulAt'] = observed if detail_result.get('publishable') else previous['sources'].get('details', {}).get('lastSuccessfulAt')
    previous['sources']['details'] = details_report
    if detail_result.get('publishable'):
        previous.update(status='partial', lastSuccessfulAt=observed)
    _write(status_path, previous)
    blocked = bool(set(result.get('errorCodes', [])) & {'public_access_blocked', 'rate_limited'})
    return {'result': report, 'detailsResult': details_report, 'coverage': progress}, 0 if (success or detail_result.get('publishable')) and not blocked else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--tickers', default='', help='Comma separated priority companies; does not move the normal cursor')
    parser.add_argument('--seconds', type=int, default=240)
    parser.add_argument('--limit', type=int, default=200)
    parser.add_argument('--skip-naver', action='store_true')
    parser.add_argument('--skip-details', action='store_true')
    args = parser.parse_args()
    if not 1 <= args.seconds <= 300 or not 1 <= args.limit <= 400:
        parser.error('seconds must be 1..300; limit must be 1..400')
    tickers = [t.strip().upper() for t in args.tickers.split(',') if t.strip()] or None
    import os
    from importlib.util import spec_from_file_location, module_from_spec
    spec = spec_from_file_location('refresh_env', Path(__file__).with_name('refresh-market.py'))
    env_module = module_from_spec(spec)
    spec.loader.exec_module(env_module)
    env = dict(os.environ)
    env_module.load_local_env(args.root, env)
    report, code = collect(args.root, tickers=tickers, max_seconds=args.seconds, limit=args.limit,
        api_key=env.get('DART_API_KEY'), skip_naver=args.skip_naver, skip_details=args.skip_details)
    print(json.dumps(report, ensure_ascii=True), flush=True)
    return code


if __name__ == '__main__':
    sys.exit(main())
