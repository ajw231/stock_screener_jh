"""Keyless public Naver snapshots for the simple screener (stdlib only).

These are public website endpoints, not a contracted/stable API. A changed or
blocked response is an error, never an empty company or fabricated forecast.
Real transport availability must be checked by the first deployment run.
"""
from __future__ import annotations

import argparse
import calendar
import copy
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import json
import os
from pathlib import Path
import re
import time
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import xml.etree.ElementTree as ET

PROVIDER = 'NAVER'
LABEL = '네이버 증권 공개 자료'
MAX_BYTES = 8 * 1024 * 1024
METRICS = {
    '매출액': 'revenue', '영업이익': 'operatingProfit', '당기순이익': 'netIncome',
    '지배주주순이익': 'netIncomeParent', '당기순이익(지배)': 'netIncomeParent',
    '지배주주지분순이익': 'netIncomeParent', 'EPS': 'eps', 'EPS(원)': 'eps',
    'BPS': 'bps', 'BPS(원)': 'bps',
}


class PublicDataError(Exception):
    def __init__(self, code, *, fatal=False):
        super().__init__(code)
        self.code, self.fatal = code, fatal


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # A web-page migration requires parser review, not a guessed new route.
        return None


def source(ticker):
    return {'label': LABEL, 'url': f'https://stock.naver.com/domestic/stock/{ticker}/info'}


def _ticker(value):
    if not isinstance(value, str) or not re.fullmatch(r'[0-9A-Z]{6}', value):
        raise PublicDataError('invalid_ticker')
    return value


def _iso(value):
    if not isinstance(value, str):
        return None
    value = value[:10]
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        return None


def _observed(now=None):
    current = now() if callable(now) else now or datetime.now(timezone.utc)
    return current.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z')


def _number(value):
    if isinstance(value, bool) or value is None:
        return None
    text = str(value).strip().replace(',', '').replace('−', '-')
    if text.startswith('(') and text.endswith(')'):
        text = '-' + text[1:-1]
    if not re.fullmatch(r'-?\d+(?:\.\d+)?', text):
        return None
    try:
        result = Decimal(text)
    except InvalidOperation:
        return None
    if not result.is_finite() or abs(result) > Decimal('1e18'):
        return None
    return int(result) if result == result.to_integral_value() else float(result)


def _json(value):
    if isinstance(value, bytes):
        try:
            value = value.decode('utf-8-sig')
        except UnicodeError:
            raise PublicDataError('invalid_response') from None
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            raise PublicDataError('invalid_response') from None
    if not isinstance(value, dict):
        raise PublicDataError('invalid_response')
    return value


def _fetch(url):
    parsed = urlsplit(url)
    if parsed.scheme != 'https' or parsed.hostname not in ('m.stock.naver.com', 'fchart.stock.naver.com'):
        raise PublicDataError('invalid_request', fatal=True)
    req = Request(url, headers={'User-Agent': 'EquitySnapshot/1.0', 'Accept': 'application/json,text/xml;q=0.9'})
    with build_opener(_NoRedirect()).open(req, timeout=15) as response:
        body = response.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise PublicDataError('response_too_large')
    return body


def _basis(info):
    # Do not invent accounting basis from the issuer's usual basis.
    labels = ' '.join(str(info.get(key) or '') for key in ('title', 'description', 'financeType', 'statementType', 'basis'))
    cfs, ofs = '연결' in labels or 'CFS' in labels, '별도' in labels or 'OFS' in labels
    return 'CFS' if cfs and not ofs else 'OFS' if ofs and not cfs else None


def parse_annual(payload, ticker, as_of, observed_at):
    """Normalize Naver financeInfo rows; E columns remain estimates.

    The website's annual finance table uses KRW100m for statement amounts and
    KRW for EPS/BPS. An explicit conflicting unit is rejected. Its publication
    date is not supplied: asOf stays null and observedAt identifies collection.
    """
    raw = _json(payload)
    if raw.get('itemCode') not in (None, ticker) or raw.get('stockItem') not in (None, ticker):
        raise PublicDataError('ticker_mismatch')
    info = raw.get('financeInfo')
    if not isinstance(info, dict):
        raise PublicDataError('financial_schema')
    titles, rows = info.get('trTitleList'), info.get('rowList')
    if not isinstance(titles, list) or not isinstance(rows, list) or not titles or not rows:
        raise PublicDataError('financial_schema')
    unit = info.get('unit') or raw.get('unit')
    if unit is not None and str(unit).replace(' ', '') not in ('억원', '단위:억원', '(단위:억원)', 'KRW100m'):
        raise PublicDataError('financial_unit')
    accounting = _basis(info)
    columns = []
    seen = set()
    for title in titles:
        if not isinstance(title, dict):
            raise PublicDataError('financial_schema')
        key = str(title.get('key', ''))
        if not re.fullmatch(r'\d{6}', key) or key in seen or title.get('isConsensus') not in ('Y', 'N'):
            raise PublicDataError('financial_period')
        year, month = int(key[:4]), int(key[4:])
        if not 1990 <= year <= date.fromisoformat(as_of).year + 5 or not 1 <= month <= 12:
            raise PublicDataError('financial_period')
        end = f'{year}-{month:02d}-{calendar.monthrange(year, month)[1]}'
        status = 'estimate' if title['isConsensus'] == 'Y' else 'actual'
        if status == 'actual' and end > as_of:
            raise PublicDataError('future_actual')
        seen.add(key)
        columns.append((key, {'year': year, 'quarter': None, 'frequency': 'annual', 'period': str(year),
            'periodEnd': end, 'fiscalMonth': month, 'status': status, 'currency': 'KRW', 'basis': accounting,
            'asOf': None, 'observedAt': observed_at, 'provider': PROVIDER, 'source': source(ticker),
            'shareBasis': 'provider_unspecified', 'amountUnit': 'KRW', 'perShareUnit': 'KRW'}))
    matched = 0
    values = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get('columns'), dict):
            raise PublicDataError('financial_schema')
        name = re.sub(r'\s+', '', str(row.get('title', '')))
        metric = METRICS.get(name)
        if not metric:
            continue
        matched += 1
        for key, record in columns:
            cell = row['columns'].get(key)
            if cell is not None and not isinstance(cell, dict):
                raise PublicDataError('financial_schema')
            value = _number(cell.get('value')) if cell else None
            if value is not None and metric not in ('eps', 'bps'):
                value = int(Decimal(str(value)) * 100000000)
            cell_key = key, metric
            if cell_key in values and values[cell_key] != value:
                raise PublicDataError('conflicting_metrics')
            values[cell_key] = value
            record[metric] = value
    if not matched:
        raise PublicDataError('financial_schema')
    present = [record for _, record in columns if any(record.get(metric) is not None for metric in METRICS.values())]
    actuals = [row for row in present if row['status'] == 'actual']
    # Limit forward horizon, not by manufacturing absent years.
    estimate_years = sorted({row['year'] for row in present if row['status'] == 'estimate' and row['year'] >= date.fromisoformat(as_of).year})[:3]
    forecasts = [row for row in present if row['status'] == 'estimate' and row['year'] in estimate_years]
    # The nearest actual from this same table is the first forecast year's YoY
    # denominator. Never splice a different provider/vintage into that comparison.
    prior_actuals = [row for row in actuals if forecasts and row['year'] < min(estimate_years)]
    comparison_rows = ([max(prior_actuals, key=lambda row: row['periodEnd'])] if prior_actuals else []) + forecasts if forecasts else []
    return {'financials': actuals, 'forecasts': {'provider': PROVIDER, 'label': '네이버 증권 공개 전망',
        'sourceKind': 'market_consensus', 'status': 'ok' if forecasts else 'no_coverage',
        'asOf': None, 'observedAt': observed_at, 'dateKind': 'observed_at', 'basis': accounting,
        'source': source(ticker), 'rows': comparison_rows, 'forward12m': None,
        'note': '공개 표에 있는 전망 연도만 표시합니다. 자료 발표일은 수집 시각과 다릅니다.'}}


def _market_cap(value):
    # Bare marketValue numbers can mean won or KRW100m; do not guess units.
    if not isinstance(value, str):
        return None
    compact = value.replace(',', '').replace(' ', '').removesuffix('원')
    if not re.fullmatch(r'(?:(\d+(?:\.\d+)?)조)?(?:(\d+(?:\.\d+)?)억)?', compact) or not compact:
        return None
    total = Decimal(0)
    for number, unit in re.findall(r'(\d+(?:\.\d+)?)(조|억)', compact):
        total += Decimal(number) * (1000000000000 if unit == '조' else 100000000)
    return int(total) if total > 0 else None


def parse_quote(payload, ticker, as_of, observed_at):
    raw = _json(payload)
    identity = raw.get('itemCode') or raw.get('stockItem')
    if identity is not None and identity != ticker:
        raise PublicDataError('ticker_mismatch')
    price = _number(raw.get('closePrice'))
    if price is None or price <= 0:
        raise PublicDataError('invalid_price')
    traded = _iso(raw.get('localTradedAt'))
    if traded and traded > as_of:
        raise PublicDataError('future_price')
    market_cap = _market_cap(raw.get('marketValue'))
    return {'price': price, 'marketCap': market_cap,
        'marketCapAsOf': None, 'marketCapObservedAt': observed_at if market_cap is not None else None,
        'asOf': traded, 'observedAt': observed_at, 'provider': PROVIDER, 'source': source(ticker),
        'status': 'public_snapshot', 'shareBasis': 'provider_unspecified',
        'dateKind': 'provider_trade_date' if traded else 'observed_at',
        'note': '공개 화면의 가격입니다. 정규장 종가 확정값으로 간주하지 않습니다.'}


def parse_market_cap(payload, ticker, observed_at):
    raw = _json(payload)
    identity = raw.get('itemCode') or raw.get('stockItem')
    if identity is not None and identity != ticker:
        raise PublicDataError('ticker_mismatch')
    fields = raw.get('totalInfos', [])
    if not isinstance(fields, list):
        raise PublicDataError('market_cap_schema')
    candidates = [_market_cap(raw.get('marketValue'))] + [
        _market_cap(item.get('value')) for item in fields
        if isinstance(item, dict) and item.get('code') == 'marketValue']
    values = {value for value in candidates if value is not None}
    if len(values) != 1:
        raise PublicDataError('market_cap_unavailable')
    return {'marketCap': values.pop(), 'marketCapAsOf': None, 'marketCapObservedAt': observed_at}


def parse_prices(payload, ticker, as_of):
    if not isinstance(payload, (str, bytes)):
        raise PublicDataError('price_schema')
    has_doctype = b'<!DOCTYPE' in payload.upper() if isinstance(payload, bytes) else '<!DOCTYPE' in payload.upper()
    if has_doctype:
        raise PublicDataError('price_schema')
    try:
        if isinstance(payload, bytes):
            # Expat cannot read multibyte XML encodings such as EUC-KR.
            declaration = re.match(br'\s*<\?xml[^>]*encoding=[\"\x27]([^\"\x27]+)', payload[:256], re.I)
            encoding = declaration.group(1).decode('ascii').lower() if declaration else 'utf-8-sig'
            if encoding not in ('utf-8', 'utf-8-sig', 'euc-kr', 'euc_kr', 'cp949', 'ks_c_5601-1987'):
                raise PublicDataError('price_encoding')
            payload = payload.decode(encoding)
        root = ET.fromstring(payload)
    except (ET.ParseError, ValueError, LookupError):
        raise PublicDataError('price_schema') from None
    chart = root.find('.//chartdata')
    if chart is not None and chart.attrib.get('symbol') not in (None, ticker):
        raise PublicDataError('ticker_mismatch')
    today = date.fromisoformat(as_of)
    cutoff = today - timedelta(days=366 * 5)
    days = {}
    items = root.findall('.//item')
    if not items:
        raise PublicDataError('price_schema')
    for item in items:
        parts = item.attrib.get('data', '').split('|')
        if len(parts) != 6 or not re.fullmatch(r'\d{8}', parts[0]):
            raise PublicDataError('price_schema')
        stamp = _iso(f'{parts[0][:4]}-{parts[0][4:6]}-{parts[0][6:]}')
        close = _number(parts[4])
        if not stamp or stamp > as_of or close is None or close <= 0:
            raise PublicDataError('invalid_price_history')
        if stamp in days and days[stamp] != close:
            raise PublicDataError('conflicting_prices')
        if stamp >= cutoff.isoformat():
            days[stamp] = close
    # At most ~61 monthly observations keep every company payload small.
    monthly = {}
    for stamp, close in sorted(days.items()):
        monthly[stamp[:7]] = {'date': stamp, 'close': close, 'priceBasis': 'provider_unspecified'}
    if not monthly:
        raise PublicDataError('empty_price_history')
    return list(monthly.values())


def _read(path, fallback):
    return json.loads(path.read_text('utf-8')) if path.exists() else copy.deepcopy(fallback)


def _write(path, payload):
    temp = path.with_suffix('.json.tmp')
    try:
        temp.write_text(json.dumps(payload, ensure_ascii=False, separators=(',', ':'), allow_nan=False) + '\n', encoding='utf-8')
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def refresh_naver(root, as_of, *, fetcher=None, state=None, limit=400, sleep=time.sleep, now=None, request_interval=0.35,
                  max_seconds=300, clock=time.monotonic, only_tickers=None):
    """Refresh a rotating batch; limit=None means every registered issuer.

    fetcher(url)-> dict/bytes/str. Existing successful components survive another
    component's failure. Five consecutive *company* failures stop the batch.
    The caller persists nextState; the all-failure case never advances it.
    """
    root = Path(root)
    deadline = clock() + max(0, max_seconds)
    date.fromisoformat(as_of)
    state = copy.deepcopy(state or {})
    counts = {'expectedCompanies': 0, 'attemptedCompanies': 0, 'updatedCompanies': 0,
        'failedCompanies': 0, 'retainedCompanies': 0, 'missingForecastCompanies': 0,
        'financialsUpdated': 0, 'quotesUpdated': 0, 'pricesUpdated': 0,
        'marketCapsUpdated': 0, 'missingMarketCapCompanies': 0, 'requests': 0}
    result = {'status': 'failed', 'changed': False, 'publishable': False, 'counts': counts,
        'nextState': state, 'errorCodes': [], 'observedAt': _observed(now)}
    path = root / 'config/market-public.json'
    try:
        universe = _read(root / 'config/market-universe.json', {})
        companies = universe.get('companies')
        if not isinstance(companies, list) or not companies:
            raise PublicDataError('invalid_universe')
        tickers = [_ticker(row['ticker']) for row in companies]
        if len(set(tickers)) != len(tickers):
            raise PublicDataError('invalid_universe')
        counts['expectedCompanies'] = len(tickers)
        original = _read(path, {'schemaVersion': 1, 'bundles': {}})
        if not isinstance(original.get('bundles'), dict):
            raise PublicDataError('invalid_previous_data')
        updated = copy.deepcopy(original)
        start = state.get('offset', 0)
        if not isinstance(start, int) or isinstance(start, bool) or start < 0:
            start = 0
        start %= len(tickers)
        batch_size = len(tickers) if limit is None else min(len(tickers), max(1, int(limit)))
        selected = (tickers[start:] + tickers[:start])[:batch_size]
        if only_tickers is not None:
            selected = list(dict.fromkeys(_ticker(value) for value in only_tickers))
            if not selected or any(value not in tickers for value in selected):
                raise PublicDataError('invalid_ticker')
        transport = fetcher or _fetch
        errors, consecutive, aborted = set(), 0, False
        completed = 0

        def request(url):
            for attempt in range(2):
                if counts['requests']:
                    sleep(max(0.0, request_interval))
                if clock() >= deadline:
                    raise PublicDataError('budget_exhausted', fatal=True)
                counts['requests'] += 1
                try:
                    return transport(url)
                except HTTPError as exc:
                    status = exc.code
                    exc.close()
                    if status in (401, 403, 429):
                        raise PublicDataError('rate_limited' if status == 429 else 'public_access_blocked', fatal=True) from None
                    if status < 500 or attempt:
                        raise PublicDataError('http_error') from None
                except PublicDataError:
                    raise
                except Exception:
                    if attempt:
                        raise PublicDataError('network_error') from None
                sleep(1)

        for ticker in selected:
            if clock() >= deadline:
                errors.add('budget_exhausted')
                break
            counts['attemptedCompanies'] += 1
            bundle = copy.deepcopy(updated['bundles'].get(ticker) or {})
            observed_at = _observed(now)
            successes, local_errors, quote_updated = 0, [], False
            component_status = copy.deepcopy(bundle.get('componentStatus', {}))
            requests = [
                ('annual', f'https://m.stock.naver.com/api/stock/{ticker}/finance/annual'),
                ('quote', f'https://m.stock.naver.com/api/stock/{ticker}/basic'),
                ('prices', 'https://fchart.stock.naver.com/sise.nhn?' + urlencode({'symbol': ticker, 'timeframe': 'day', 'count': '1600', 'requestType': '0'})),
            ]
            for component, url in requests:
                try:
                    raw = request(url)
                    if component == 'annual':
                        bundle.update(parse_annual(raw, ticker, as_of, observed_at))
                        counts['financialsUpdated'] += 1
                        if not any(row.get('status') == 'estimate' for row in bundle['forecasts']['rows']):
                            counts['missingForecastCompanies'] += 1
                    elif component == 'quote':
                        bundle['quote'] = parse_quote(raw, ticker, as_of, observed_at)
                        counts['quotesUpdated'] += 1
                        quote_updated = True
                    else:
                        bundle['prices'] = parse_prices(raw, ticker, as_of)
                        bundle['pricesObservedAt'] = observed_at
                        bundle['priceBasis'] = 'provider_unspecified'
                        counts['pricesUpdated'] += 1
                    successes += 1
                    component_status[component] = {'status': 'ok', 'observedAt': observed_at}
                except PublicDataError as exc:
                    errors.add(exc.code)
                    local_errors.append({'component': component, 'code': exc.code})
                    component_status[component] = {'status': 'failed', 'code': exc.code, 'attemptedAt': observed_at}
                    if exc.fatal:
                        aborted = True
                        break
                except Exception:
                    # Keep already parsed components; never expose exception text.
                    errors.add('component_error')
                    local_errors.append({'component': component, 'code': 'component_error'})
                    component_status[component] = {'status': 'failed', 'code': 'component_error', 'attemptedAt': observed_at}
            if quote_updated:
                # Basic quotes often omit capitalization. The optional public
                # integration payload uses explicit Korean units; failure here
                # must not discard the usable price, history, or forecasts.
                if bundle['quote']['marketCap'] is None and not aborted:
                    try:
                        extra = request(f'https://m.stock.naver.com/api/stock/{ticker}/integration')
                        bundle['quote'].update(parse_market_cap(extra, ticker, observed_at))
                    except PublicDataError as exc:
                        if exc.fatal:
                            errors.add(exc.code)
                            aborted = True
                    except Exception:
                        errors.add('component_error')
                        local_errors.append({'component': 'marketCap', 'code': 'component_error'})
                if bundle['quote']['marketCap'] is None:
                    counts['missingMarketCapCompanies'] += 1
                else:
                    counts['marketCapsUpdated'] += 1
            if successes:
                bundle.update({'source': source(ticker), 'checkedAt': as_of, 'observedAt': observed_at,
                    'componentErrors': local_errors, 'componentStatus': component_status, 'status': 'partial' if local_errors else 'ok'})
                updated['bundles'][ticker] = bundle
                counts['updatedCompanies'] += 1
                consecutive = 0
            else:
                counts['failedCompanies'] += 1
                if ticker in original['bundles']:
                    counts['retainedCompanies'] += 1
                consecutive += 1
            if aborted or consecutive >= 5:
                errors.add('public_batch_stopped')
                break
            completed += 1
            if completed % 10 == 0:
                print(f'NAVER: processed {completed}/{len(selected)} issuers; saved candidates {counts["updatedCompanies"]}', flush=True)
        if not counts['updatedCompanies']:
            result['errorCodes'] = sorted(errors)
            return result
        partial = bool(errors)
        updated.update({'schemaVersion': 1, 'asOf': as_of, 'observedAt': _observed(now), 'source': {'label': LABEL, 'url': 'https://stock.naver.com/'},
            'stats': {**counts, 'loadedCompanies': len(updated['bundles'])},
            'note': '무료 공개 화면 기반 자료입니다. 공개되지 않은 전망은 만들지 않으며 시세·EPS의 주식수 조정 기준은 미확인입니다.'})
        _write(path, updated)
        return {**result, 'status': 'partial' if partial else 'ok', 'changed': True, 'publishable': True,
            'nextState': {'offset': start if only_tickers is not None else (start + completed) % len(tickers)},
            'errorCodes': sorted(errors), 'pendingCompanies': len(tickers) - counts['attemptedCompanies']}
    except PublicDataError as exc:
        result['errorCodes'] = [exc.code]
    except Exception:
        result['errorCodes'] = ['local_error']
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--as-of', default=datetime.now(timezone(timedelta(hours=9))).date().isoformat())
    parser.add_argument('--limit', type=int, default=400, help='0 = whole universe; default rotating 400-company batch')
    args = parser.parse_args()
    report = refresh_naver(args.root, args.as_of, limit=None if args.limit == 0 else args.limit)
    print(json.dumps(report, ensure_ascii=True))
    raise SystemExit(0 if report['publishable'] else 1)
