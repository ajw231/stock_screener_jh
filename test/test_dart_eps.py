import copy
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


BACKFILL = module('backfill_dart_eps', 'scripts/backfill-dart-eps.py')
DART = module('refresh_dart_eps', 'scripts/refresh_dart.py')


def annual(year, report_end='2025-12-31'):
    return {'year': year, 'quarter': None, 'frequency': 'annual', 'period': str(year),
            'periodEnd': f'{year}-12-31', 'fiscalMonth': 12, 'basis': 'CFS', 'currency': 'KRW',
            'componentSources': {'PL': {'reportEnd': report_end, 'sourceFiles': ['fixture.zip']}}}


def raw_eps(account='ifrs-full_BasicEarningsLossPerShare', name='기본주당이익', basis='연결', amount='1,234.5', report_end='2025-12-31'):
    return [f'손익계산서, 기능별 분류 - {basis}', '[005930]', '기업', '유가증권시장상장법인', '264', '제조업', '12', report_end,
            '사업보고서', 'KRW', account, name, amount, '1,000', '(500)']


class BulkEpsTests(unittest.TestCase):
    def collector(self):
        return BACKFILL.EpsCollector({'asOf': '2026-12-02', 'bundles': {'005930': {'financials': [annual(2023), annual(2024), annual(2025)]}}})

    def test_selects_matching_vintage_basis_and_preserves_per_share_unit(self):
        collector = self.collector()
        rows = [raw_eps(), raw_eps(account='ifrs-full_DilutedEarningsLossPerShare', amount='999'),
                raw_eps(name='우선주기본주당이익', amount='222'), raw_eps(basis='별도', amount='333'),
                raw_eps(amount='777', report_end='2023-12-31')]
        collector.ingest_rows(BACKFILL.BULK.PREFIX + ['당기', '전기', '전전기'], rows, 'fixture.zip')
        output = collector.finish()['bundles']['005930']['annual']
        self.assertEqual([row['eps'] for row in output], [-500, 1000, 1234.5])
        self.assertEqual(output[-1]['epsShareBasis'], 'reported_weighted_average')
        self.assertEqual(output[-1]['source']['sourceFiles'], ['fixture.zip'])

    def test_conflicting_basic_eps_is_not_replaced_by_diluted_or_older_vintage(self):
        collector = self.collector()
        collector.ingest_rows(BACKFILL.BULK.PREFIX + ['당기', '전기', '전전기'], [raw_eps(), raw_eps(amount='567')], 'fixture.zip')
        result = collector.finish()
        self.assertEqual(result['stats']['conflictingPeriods'], 1)
        self.assertEqual([row['year'] for row in result['bundles']['005930']['annual']], [2023, 2024])

    def test_wrong_archive_and_unsupported_currency_do_not_backfill(self):
        collector = self.collector()
        row = raw_eps()
        collector.ingest_rows(BACKFILL.BULK.PREFIX + ['당기', '전기', '전전기'], [row], 'unselected.zip')
        row[9] = 'USD'
        collector.ingest_rows(BACKFILL.BULK.PREFIX + ['당기', '전기', '전전기'], [row], 'fixture.zip')
        self.assertEqual(collector.finish()['bundles'], {})


class ApiEpsTests(unittest.TestCase):
    def response(self, quarter=None, eps_values=('1234',)):
        base = {'rcept_no': '20260312000001', 'corp_code': '00126380', 'bsns_year': '2025',
                'reprt_code': DART.REPORT_CODES[quarter], 'currency': 'KRW', 'sj_div': 'IS'}
        return {'status': '000', 'list': [dict(base, account_id='ifrs-full_Revenue', account_nm='매출액', thstrm_amount='1000000')]
                + [dict(base, account_id='ifrs-full_BasicEarningsLossPerShare', account_nm='기본주당이익', thstrm_amount=value) for value in eps_values]
                + [dict(base, account_id='ifrs-full_DilutedEarningsLossPerShare', account_nm='희석주당이익', thstrm_amount='900')]}

    def normalize(self, raw, quarter=None):
        return DART.normalize_financials(raw, year=2025, quarter=quarter, basis='CFS', corp_code='00126380', as_of='2026-12-02')

    def test_annual_eps_is_basic_not_diluted_and_unscaled(self):
        row = self.normalize(self.response())
        self.assertEqual(row['eps'], 1234)
        self.assertEqual(row['epsKind'], 'basic')
        self.assertEqual(row['epsSource']['filingId'], row['filingId'])

    def test_quarter_has_no_annual_eps_and_conflict_is_null(self):
        self.assertNotIn('eps', self.normalize(self.response(quarter=3), quarter=3))
        row = self.normalize(self.response(eps_values=('1234', '5678')))
        self.assertIsNone(row['eps'])
        self.assertIn('eps', row['conflictingMetrics'])

    def test_derived_q4_does_not_inherit_annual_eps(self):
        records = [self.normalize(self.response())]
        for quarter in (1, 2, 3):
            row = self.normalize(self.response(quarter=quarter), quarter=quarter)
            row['revenue'] = 100000
            row['cumulative'] = {'revenue': quarter * 100000}
            records.append(row)
        rows, _ = DART.derive_fourth_quarter(records, 2025, '2026-12-02')
        fourth = next(row for row in rows if row['period'] == '2025Q4')
        for name in ('eps', 'epsKind', 'epsShareBasis', 'epsSource'):
            self.assertNotIn(name, fourth)


if __name__ == '__main__':
    unittest.main()
