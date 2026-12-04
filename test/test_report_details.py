import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'scripts'))
from report_details import read_document, profile_from_document, filing_period, extract_tables, choose_composition
from refresh_details import refresh_details, filings_for_company
from refresh_dart import DartError, DartClient


def zipped(name, content):
    out = io.BytesIO()
    with ZipFile(out, 'w') as archive:
        archive.writestr(name, content)
    return out.getvalue()


def filing(quarter=3, code='00000001'):
    month = quarter * 3
    name = f'{"반기" if quarter == 2 else "분기"}보고서 (2026.{month:02d})'
    return {'report_nm': name, 'rcept_no': f'2026{month:02d}15000001', 'rcept_dt': f'2026{month:02d}15',
            'corp_code': code, 'period': filing_period(name)}


def report_xml(quarter=3, *, code='00000001', direct=False, basis='연결 기준', unit='백만원'):
    first, second = ((225, 75) if quarter == 2 else (450, 150))
    if direct:
        first, second = 225, 75
    return f'''<?xml version="1.0" encoding="UTF-8"?><DOCUMENT><COMPANY-NAME AREGCIK="{code}">검증기업</COMPANY-NAME>
<SECTION-1><TITLE>II. 사업의 내용</TITLE><SECTION-2><TITLE>1. 사업의 개요</TITLE>
<P>당사는 식품을 제조하고 국내 유통채널 및 해외 판매법인을 통해 제품을 공급하는 사업을 영위하고 있습니다.</P>
<P>주요 제품은 라면과 스낵이며 대형 유통점과 온라인 판매 채널을 통해 고객에게 판매하여 매출이 발생합니다.</P>
</SECTION-2><SECTION-2><TITLE>2. 주요 제품 및 서비스</TITLE><P>{basis}, 제품별 매출 현황 (단위: {unit})</P>
<TABLE><THEAD><TR><TH>품목</TH><TH>2026년 {quarter}분기 {"3개월" if direct else "누적"} 매출액</TH></TR></THEAD><TBODY>
<TR><TD>라면</TD><TD>{first}</TD></TR><TR><TD>스낵</TD><TD>{second}</TD></TR><TR><TD>합계</TD><TD>{first+second}</TD></TR>
</TBODY></TABLE></SECTION-2></SECTION-1></DOCUMENT>'''.encode()


def financials():
    return [{'year': 2026, 'quarter': q, 'period': f'2026Q{q}', 'frequency': 'quarterly', 'status': 'actual',
             'currency': 'KRW', 'basis': 'CFS', 'revenue': amount * 1000000} for q, amount in [(1, 100), (2, 200), (3, 300)]]


class ReportParsingTests(unittest.TestCase):
    def document(self, quarter=3, **kwargs):
        f = filing(quarter)
        return read_document(zipped(f['rcept_no']+'.xml', report_xml(quarter, **kwargs)), f['rcept_no'], '00000001')
    def test_business_profile_extracts_business_section_and_public_source(self):
        p = profile_from_document(self.document(), {'name': '검증기업'}, filing(), '2026-12-04')
        self.assertIn('식품을 제조', p['summary'])
        self.assertIn('온라인 판매', p['details'][0])
        self.assertEqual(p['sourceKind'], 'dart_report_extract')
        self.assertIn('rcpNo=', p['sources'][0]['url'])
        self.assertNotIn('600', str(p))
    def test_ytd_subtraction_requires_matching_labels_and_quarter_total(self):
        current, _ = extract_tables(self.document(), filing(), financials(), 'CFS')
        prior, _ = extract_tables(self.document(2), filing(2), financials(), 'CFS')
        self.assertEqual(current[0]['periodType'], 'ytd')
        self.assertIsNone(choose_composition(current, [], financials(), filing()['period'], 'CFS', '2026-12-04'))
        mix = choose_composition(current, prior, financials(), filing()['period'], 'CFS', '2026-12-04')
        self.assertEqual(mix['totalRevenue'], 300000000)
        self.assertEqual(mix['segments'][0]['revenue'], 225000000)
        self.assertEqual(mix['periodType'], 'quarter')
        prior[0]['segments'][0]['name'] = '분류변경'
        self.assertIsNone(choose_composition(current, prior, financials(), filing()['period'], 'CFS', '2026-12-04'))
    def test_explicit_three_months_reconciles_directly(self):
        candidates, _ = extract_tables(self.document(direct=True), filing(), financials(), 'CFS')
        mix = choose_composition(candidates, [], financials(), filing()['period'], 'CFS', '2026-12-04')
        self.assertEqual(mix['status'], 'verified')
        self.assertEqual(mix['totalRevenue'], 300000000)
    def test_first_quarter_cumulative_is_standalone_quarter(self):
        f = filing(1)
        raw = report_xml(1).replace(b'<TD>450</TD>', b'<TD>75</TD>').replace(b'<TD>150</TD>', b'<TD>25</TD>').replace(b'<TD>600</TD>', b'<TD>100</TD>')
        root = read_document(zipped(f['rcept_no']+'.xml', raw), f['rcept_no'], '00000001')
        tables, _ = extract_tables(root, f, financials(), 'CFS')
        mix = choose_composition(tables, [], financials(), f['period'], 'CFS', '2026-12-04')
        self.assertEqual(mix['totalRevenue'], 100000000)
        self.assertEqual(mix['periodType'], 'quarter')
    def test_caption_unit_and_multilevel_headers(self):
        raw = report_xml(direct=True).decode().replace('(단위: 백만원)</P>', '</P><TABLE><TR><TD>(단위: 백만원)</TD></TR></TABLE>')
        raw = raw.replace('<TH>품목</TH><TH>2026년 3분기 3개월 매출액</TH></TR>', '<TH ROWSPAN="2">제품</TH><TH COLSPAN="2">2026년 3분기</TH></TR><TR><TH>3개월 매출액</TH><TH>비중</TH></TR>')
        f = filing()
        root = read_document(zipped(f['rcept_no']+'.xml', raw), f['rcept_no'], '00000001')
        tables, _ = extract_tables(root, f, financials(), 'CFS')
        self.assertEqual(len(tables), 1)
        self.assertEqual(tables[0]['totalRevenue'], 300000000)
        self.assertEqual(tables[0]['periodType'], 'quarter')
    def test_unknown_basis_wrong_units_and_internal_sales_never_make_pie(self):
        for options in ({'basis': ''}, {'basis': '별도 기준'}, {'unit': 'USD'}, {'basis': '연결 기준 내부거래 포함'}):
            candidates, _ = extract_tables(self.document(direct=True, **options), filing(), financials(), 'CFS')
            self.assertIsNone(choose_composition(candidates, [], financials(), filing()['period'], 'CFS', '2026-12-04'))
        candidates, _ = extract_tables(self.document(direct=True), filing(), [], 'CFS')
        self.assertEqual(candidates[0]['periodType'], 'unconfirmed')
    def test_duplicate_categories_and_tampered_totals_rejected(self):
        for raw in (report_xml(direct=True).replace('스낵'.encode(), '라면'.encode()), report_xml(direct=True).replace(b'<TD>300</TD>', b'<TD>999</TD>')):
            f = filing()
            root = read_document(zipped(f['rcept_no']+'.xml', raw), f['rcept_no'], '00000001')
            self.assertEqual(extract_tables(root, f, financials(), 'CFS')[0], [])
    def test_wrong_issuer_and_entity_expansion_rejected(self):
        with self.assertRaises(DartError):
            self.document(code='00000002')
        with self.assertRaises(DartError):
            read_document(zipped('20260915000001.xml', b'<!DOCTYPE X [<!ENTITY x "y">]><X/>'), '20260915000001', '00000001')
    def test_non_december_report_fiscal_year(self):
        p = filing_period('분기보고서 (2026.06)', 3)
        self.assertEqual((p['year'], p['quarter'], p['periodEnd']), (2027, 1, '2026-06-30'))


class AllCompanyDetailsTests(unittest.TestCase):
    def setUp(self):
        (ROOT/'deliverables').mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=ROOT/'deliverables')
        self.root = Path(self.temp.name)
        (self.root/'config').mkdir()
        self.companies = [{'ticker': f'{n:06d}', 'name': f'검증기업{n}', 'fiscalMonth': 12} for n in range(1, 5)]
        self.write('market-universe', {'companies': self.companies})
        self.write('market-financials', {'bundles': {c['ticker']: {'basis': 'CFS', 'financials': financials()} for c in self.companies}})
    def tearDown(self):
        self.temp.cleanup()
    def write(self, name, data):
        (self.root/f'config/{name}.json').write_text(json.dumps(data), encoding='utf8')
    def read(self):
        return json.loads((self.root/'config/market-details.json').read_text('utf8'))
    def transport(self, endpoint, params):
        if endpoint == 'corpCode.xml':
            return zipped('CORPCODE.xml', '<result>' + ''.join(f'<list><corp_code>{n:08d}</corp_code><stock_code>{n:06d}</stock_code></list>' for n in range(1, 5)) + '</result>')
        if endpoint == 'list.json':
            code = params['corp_code']
            rows = [filing(q, code) for q in (3, 2)]
            for r in rows:
                r['rcept_no'] = r['rcept_no'][:-1] + code[-1]
            return {'status': '000', 'total_page': 1, 'total_count': 2, 'list': rows}
        receipt = params['rcept_no']
        return zipped(receipt+'.xml', report_xml(3 if receipt[4:6] == '09' else 2, code=receipt[-1].zfill(8)))
    def refresh(self, **kwargs):
        return refresh_details(self.root, 'a'*40, '2026-12-04', fetcher=self.transport, sleep=lambda _: None, **kwargs)
    def test_every_issuer_gets_both_fields_and_is_in_ledger(self):
        first = self.refresh(limit=2)
        self.assertEqual(first['nextState'], {'offset': 2})
        self.assertEqual(len(self.read()['coverage']), 4)
        self.assertEqual(self.read()['coverage']['000003']['components']['profile']['status'], 'not_collected')
        second = self.refresh(limit=2, state=first['nextState'])
        self.assertEqual(second['nextState'], {'offset': 0})
        self.assertEqual(second['counts']['profilesLoaded'], 4)
        self.assertEqual(second['counts']['quarterMixLoaded'], 4)
        self.assertEqual(second['counts']['notAttemptedCompanies'], 0)
    def test_missing_report_does_not_block_later_issuers(self):
        def transport(endpoint, params):
            return {'status': '013'} if endpoint == 'list.json' and params['corp_code'] == '00000001' else self.transport(endpoint, params)
        result = refresh_details(self.root, 'a'*40, '2026-12-04', fetcher=transport, sleep=lambda _: None)
        self.assertEqual(result['counts']['attemptedTotalCompanies'], 4)
        self.assertEqual(result['counts']['profilesLoaded'], 3)
        self.assertEqual(self.read()['bundles']['000001']['components']['profile']['status'], 'no_report')
    def test_incomplete_or_duplicate_filing_list_is_rejected(self):
        for duplicate in (False, True):
            def transport(endpoint, params):
                data = self.transport(endpoint, params)
                if endpoint == 'list.json':
                    if duplicate:
                        data['list'][1] = data['list'][0]
                    else:
                        data['total_count'] += 1
                return data
            client = DartClient('a'*40, fetcher=transport, sleep=lambda _: None)
            with self.assertRaises(DartError) as error:
                filings_for_company(client, '00000001', '2026-12-04', 12)
            self.assertEqual(error.exception.code, 'pagination')
    def test_budget_retains_completed_issuers_and_retries_interrupted_issuer(self):
        clock = [0]
        def transport(endpoint, params):
            value = self.transport(endpoint, params)
            if endpoint == 'list.json' and params['corp_code'] == '00000002':
                clock[0] = 100
            return value
        result = refresh_details(self.root, 'a'*40, '2026-12-04', fetcher=transport, sleep=lambda _: None, clock=lambda: clock[0], max_seconds=10)
        self.assertEqual(result['nextState'], {'offset': 1})
        self.assertEqual(result['counts']['profilesLoaded'], 1)
        self.assertIn('budget_exhausted', result['errorCodes'])
    def test_failure_preserves_content_without_exposing_secret(self):
        self.refresh(limit=1)
        before = self.read()['bundles']['000001']['profile']
        def broken(endpoint, params):
            return b'not a zip' if endpoint == 'document.xml' else self.transport(endpoint, params)
        result = refresh_details(self.root, 's'*40, '2026-12-04', fetcher=broken, sleep=lambda _: None, limit=1)
        after = self.read()['bundles']['000001']
        self.assertEqual(after['profile'], before)
        self.assertEqual(after['components']['profile']['status'], 'failed')
        self.assertNotIn('s'*40, json.dumps(result) + json.dumps(self.read()))


if __name__ == '__main__':
    unittest.main()
