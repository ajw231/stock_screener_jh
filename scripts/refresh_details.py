"""One DART business-description/revenue-mix pipeline for the entire universe."""
import copy
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import re
import time
from refresh_dart import DartClient, DartError, corporation_map
from refresh_naver import _read, _write
from report_details import VERSION, filing_period, read_document, profile_from_document, extract_tables, choose_composition, provenance

FATAL = {'010', '011', '012', '020', '901', 'budget_exhausted'}


def filings_for_company(client, code, as_of, fiscal_month):
    page, rows, expected, receipts = 1, [], None, set()
    while True:
        response = client.get('list.json', corp_code=code, pblntf_ty='A', last_reprt_at='Y',
            bgn_de=(date.fromisoformat(as_of)-timedelta(days=550)).strftime('%Y%m%d'), end_de=as_of.replace('-', ''),
            page_no=str(page), page_count='100', sort='date', sort_mth='desc')
        if response is None:
            if page != 1:
                raise DartError('pagination', '공시 목록 중간 페이지가 없습니다.')
            return []
        try:
            pages, count = int(response['total_page']), int(response['total_count'])
        except (TypeError, KeyError, ValueError):
            raise DartError('pagination', '공시 목록 페이지 정보 오류') from None
        if not 1 <= pages <= 30 or not 1 <= count <= pages * 100 or not isinstance(response.get('list'), list) or (expected is not None and expected != (pages, count)):
            raise DartError('pagination', '공시 목록이 불완전합니다.')
        expected = pages, count
        for row in response['list']:
            if row.get('corp_code') != code or not re.fullmatch(r'\d{14}', str(row.get('rcept_no', ''))):
                raise DartError('ticker_mismatch', '공시 목록 기업 식별자 오류')
            if row['rcept_no'] in receipts:
                raise DartError('pagination', '공시 목록에 중복 접수번호가 있습니다.')
            receipts.add(row['rcept_no'])
            period = filing_period(row.get('report_nm', ''), fiscal_month)
            if period and period['periodEnd'] <= as_of:
                rows.append({**row, 'period': period})
        if page == pages:
            break
        page += 1
    if len(receipts) != expected[1]:
        raise DartError('pagination', '공시 목록 건수가 일치하지 않습니다.')
    latest = {}
    for row in rows:
        key = row['period']['periodEnd']
        if key not in latest or row['rcept_no'] > latest[key]['rcept_no']:
            latest[key] = row
    return sorted(latest.values(), key=lambda r: r['period']['periodEnd'], reverse=True)


def details_counts(companies, bundles):
    counts = {'expectedCompanies': len(companies), 'attemptedTotalCompanies': 0, 'profilesLoaded': 0,
        'quarterMixLoaded': 0, 'disclosureTablesLoaded': 0, 'reviewNeededCompanies': 0, 'failedCompanies': 0, 'noReportCompanies': 0}
    for company in companies:
        row = bundles.get(company['ticker'], {})
        states = row.get('components', {})
        counts['attemptedTotalCompanies'] += bool(row.get('attemptedAt'))
        counts['profilesLoaded'] += bool(row.get('profile'))
        counts['quarterMixLoaded'] += states.get('revenueMix', {}).get('status') == 'collected'
        counts['disclosureTablesLoaded'] += bool(row.get('disclosures'))
        counts['reviewNeededCompanies'] += any(v.get('status') == 'needs_review' for v in states.values())
        counts['failedCompanies'] += any(v.get('status') == 'failed' for v in states.values())
        counts['noReportCompanies'] += any(v.get('status') == 'no_report' for v in states.values())
    counts['notAttemptedCompanies'] = counts['expectedCompanies'] - counts['attemptedTotalCompanies']
    return counts


def refresh_details(root, api_key, as_of, *, state=None, fetcher=None, sleep=time.sleep,
                    max_seconds=120, limit=200, clock=time.monotonic, only_tickers=None):
    root, state = Path(root), copy.deepcopy(state or {})
    universe = _read(root/'config/market-universe.json', {}).get('companies', [])
    path = root/'config/market-details.json'
    saved = _read(path, {'schemaVersion': 1, 'bundles': {}})
    base = {'status': 'not_configured', 'publishable': False, 'changed': False,
        'counts': details_counts(universe, saved.get('bundles', {})), 'nextState': state, 'errorCodes': []}
    if not api_key:
        return base
    if not re.fullmatch(r'[A-Za-z0-9]{40}', api_key) or not universe:
        return {**base, 'status': 'failed', 'errorCodes': ['input']}
    deadline = clock() + max_seconds
    client = DartClient(api_key, fetcher=fetcher, sleep=sleep, deadline=deadline, clock=clock)
    tickers = [c['ticker'] for c in universe]
    if len(tickers) != len(set(tickers)):
        return {**base, 'status': 'failed', 'errorCodes': ['invalid_universe']}
    offset = state.get('offset', 0)
    offset = offset % len(universe) if isinstance(offset, int) and offset >= 0 else 0
    selected = (universe[offset:] + universe[:offset])[:limit]
    if only_tickers is not None:
        if not only_tickers or any(t not in tickers for t in only_tickers):
            return {**base, 'status': 'failed', 'errorCodes': ['invalid_ticker']}
        selected = [c for c in universe if c['ticker'] in only_tickers]
    finances = _read(root/'config/market-financials.json', {}).get('bundles', {})
    updated, completed, errors, attempts = copy.deepcopy(saved), 0, set(), 0
    try:
        mapping = corporation_map(client.get('corpCode.xml'))
        for company in selected:
            if clock() >= deadline:
                errors.add('budget_exhausted')
                break
            ticker = company['ticker']
            entry = copy.deepcopy(updated['bundles'].get(ticker, {}))
            entry.update(attemptedAt=datetime.now(timezone.utc).isoformat(), parserVersion=VERSION)
            attempts += 1
            try:
                code = mapping.get(ticker)
                if not code:
                    entry['components'] = {k: {'status': 'needs_review', 'reason': 'DART 기업 고유번호를 연결하지 못했습니다.'} for k in ('profile', 'revenueMix')}
                else:
                    reports = filings_for_company(client, code, as_of, company.get('fiscalMonth', 12))
                    if not reports:
                        entry['components'] = {k: {'status': 'no_report', 'reason': '조회 기간 내 정기보고서를 찾지 못했습니다.'} for k in ('profile', 'revenueMix')}
                    else:
                        latest, docs = reports[0], {}
                        entry['latestReport'], entry['period'] = provenance(latest), latest['period']
                        def document(filing):
                            receipt = filing['rcept_no']
                            if receipt not in docs:
                                docs[receipt] = read_document(client.get('document.xml', rcept_no=receipt), receipt, code)
                            return docs[receipt]
                        body = document(latest)
                        profile = profile_from_document(body, company, latest, as_of)
                        if not profile:
                            annual = next((r for r in reports if r['period']['quarter'] == 4 and r['rcept_no'] != latest['rcept_no']), None)
                            if annual:
                                profile = profile_from_document(document(annual), company, annual, as_of)
                        entry['components'] = {}
                        if profile:
                            entry['profile'] = profile
                            entry['components']['profile'] = {'status': 'collected', 'source': profile['sources'][0]}
                        else:
                            entry['components']['profile'] = {'status': 'needs_review', 'reason': '사업 개요 문단을 자동으로 특정하지 못했습니다. 공시 확인이 필요합니다.'}
                        financial = finances.get(ticker, {})
                        basis, rows = financial.get('basis') or company.get('basis'), financial.get('financials', [])
                        tables, saw_table = extract_tables(body, latest, rows, basis)
                        previous, period = [], latest['period']
                        if any(t['periodType'] in {'ytd', 'annual'} for t in tables) and not any(t['periodType'] == 'quarter' for t in tables) and period['quarter'] > 1:
                            earlier = next((r for r in reports if r['period']['year'] == period['year'] and r['period']['quarter'] == period['quarter'] - 1), None)
                            if earlier:
                                previous, _ = extract_tables(document(earlier), earlier, rows, basis)
                        mix = choose_composition(tables, previous, rows, period, basis, as_of)
                        newer = any(r.get('frequency') == 'quarterly' and r.get('status') == 'actual' and r.get('basis') == basis
                            and r.get('year', 0)*4 + (r.get('quarter') or 0) > period['year']*4 + period['quarter'] for r in rows)
                        if newer:
                            mix = None
                        entry['disclosures'] = tables[:3]
                        if mix:
                            entry['revenueMix'] = mix
                            entry['components']['revenueMix'] = {'status': 'collected', 'source': provenance(latest)}
                        else:
                            reason = '최신 실적 분기에 맞는 매출 구성 공시가 필요합니다.' if newer else '매출표의 기간·회계 기준·합계 또는 분기 환산을 검증하지 못했습니다.' if saw_table else '매출 구성 표를 자동으로 특정하지 못했습니다. 미공시로 단정하지 않습니다.'
                            entry['components']['revenueMix'] = {'status': 'needs_review', 'source': provenance(latest), 'reason': reason}
                        entry['checkedAt'] = as_of
                updated['bundles'][ticker] = entry
                completed += 1
            except DartError as exc:
                errors.add(exc.code)
                if exc.code == 'budget_exhausted':
                    break
                entry['components'] = {k: {'status': 'failed', 'code': exc.code, 'reason': '공시 원문 수집 또는 해석에 실패했습니다. 기존 자료는 유지합니다.'} for k in ('profile', 'revenueMix')}
                updated['bundles'][ticker] = entry
                if exc.code in FATAL:
                    break
                completed += 1
            except Exception:
                errors.add('detail_parser_error')
                entry['components'] = {k: {'status': 'failed', 'code': 'detail_parser_error', 'reason': '공시 해석 중 오류가 발생했습니다. 기존 자료는 유지합니다.'} for k in ('profile', 'revenueMix')}
                updated['bundles'][ticker] = entry
                completed += 1
            if completed and completed % 10 == 0:
                print(f'DART business details: {completed}/{len(selected)} issuers checked', flush=True)
    except DartError as exc:
        errors.add(exc.code)
    changed = updated != saved
    progress = details_counts(universe, updated['bundles'])
    progress.update(attemptedCompanies=attempts, apiCalls=client.calls)
    coverage = {c['ticker']: {'name': c.get('name'), 'components': updated['bundles'].get(c['ticker'], {}).get('components',
        {k: {'status': 'not_collected'} for k in ('profile', 'revenueMix')})} for c in universe}
    if changed:
        updated.update(schemaVersion=1, asOf=as_of, stats=progress, coverage=coverage)
        _write(path, updated)
    return {**base, 'status': 'partial' if changed else 'failed', 'changed': changed, 'publishable': changed,
        'counts': progress, 'errorCodes': sorted(errors),
        'nextState': {'offset': offset if only_tickers is not None else (offset + completed) % len(universe)}}
