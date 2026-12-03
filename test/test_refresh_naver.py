"""Offline contract fixtures; these tests do not certify live endpoint access."""
import importlib.util
import json
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('refresh_naver', ROOT / 'scripts/refresh_naver.py')
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)
NOW = datetime(2026, 12, 2, 1, 2, tzinfo=timezone.utc)
OBSERVED = '2026-12-02T01:02:00Z'


def annual():
    return {'itemCode': '005930', 'financeInfo': {'description': 'IFRS 연결', 'unit': '억원',
        'trTitleList': [{'key': '202512', 'title': '2025.12.', 'isConsensus': 'N'},
            {'key': '202612', 'title': '2026.12.', 'isConsensus': 'Y'},
            {'key': '202712', 'title': '2027.12.', 'isConsensus': 'Y'}],
        'rowList': [
            {'title': '매출액', 'columns': {'202512': {'value': '1,000'}, '202612': {'value': '1,200'}, '202712': {'value': '1,500'}}},
            {'title': '영업이익', 'columns': {'202512': {'value': '0'}, '202612': {'value': '-10'}, '202712': {'value': '20'}}},
            {'title': 'EPS(원)', 'columns': {'202512': {'value': '12.5'}, '202612': {'value': '-25'}, '202712': {'value': '-'}}},
            {'title': 'BPS(원)', 'columns': {'202512': {'value': '5,000'}, '202612': {'value': '5,100'}, '202712': {'value': '5,200'}}}
        ]}}


def quotes(code='005930'):
    return {'itemCode': code, 'closePrice': '50,000', 'localTradedAt': '2026-12-01T15:30:00+09:00', 'marketValue': '2조 1,500억'}


def prices(code='005930'):
    return f'<protocol><chartdata symbol="{code}"><item data="20210104|10|12|8|11|100"/><item data="20251103|10|12|8|11|100"/><item data="20251128|10|14|8|13|100"/><item data="20261201|10|15|8|14|100"/></chartdata></protocol>'


class NaverParsingTests(unittest.TestCase):
    def test_euc_kr_xml_bytes_decode_before_expat(self):
        raw = ('<?xml version="1.0" encoding="euc-kr"?>' + prices().replace('<protocol>', '<protocol name="삼성전자">')).encode('euc-kr')
        self.assertEqual(M.parse_prices(raw, '005930', '2026-12-02'), M.parse_prices(prices(), '005930', '2026-12-02'))
        with self.assertRaises(M.PublicDataError):
            M.parse_prices(b'<?xml version="1.0" encoding="unknown"?><protocol/>', '005930', '2026-12-02')
    def test_annual_amount_units_forecast_separation_and_unknown_publication_date(self):
        result = M.parse_annual(annual(), '005930', '2026-12-02', OBSERVED)
        self.assertEqual(len(result['financials']), 1)
        self.assertEqual(result['financials'][0]['revenue'], 100_000_000_000)
        self.assertEqual(result['financials'][0]['eps'], 12.5)
        self.assertEqual(result['financials'][0]['operatingProfit'], 0)
        self.assertEqual(result['forecasts']['rows'][1]['operatingProfit'], -1_000_000_000)
        self.assertEqual([row['year'] for row in result['forecasts']['rows']], [2025, 2026, 2027])
        self.assertIsNone(result['forecasts']['rows'][2]['eps'])
        self.assertIsNone(result['forecasts']['asOf'])
        self.assertEqual(result['forecasts']['observedAt'], OBSERVED)
        self.assertEqual(result['forecasts']['basis'], 'CFS')
    def test_first_forecast_growth_has_actual_denominator_from_same_source_table(self):
        result = M.parse_annual(annual(), '005930', '2026-12-02', OBSERVED)
        rows = result['forecasts']['rows']
        prior, current = rows[0], rows[1]
        self.assertEqual(prior['status'], 'actual')
        self.assertEqual(current['status'], 'estimate')
        self.assertEqual(prior['year'], current['year'] - 1)
        self.assertAlmostEqual((current['revenue'] / prior['revenue'] - 1) * 100, 20)
        self.assertEqual(prior['source'], current['source'])
        self.assertEqual(prior['observedAt'], current['observedAt'])
    def test_unknown_accounting_basis_not_inferred(self):
        raw = annual()
        raw['financeInfo'].pop('description')
        self.assertIsNone(M.parse_annual(raw, '005930', '2026-12-02', OBSERVED)['forecasts']['basis'])
    def test_absent_estimate_year_is_not_manufactured(self):
        raw = annual()
        raw['financeInfo']['trTitleList'] = raw['financeInfo']['trTitleList'][:1]
        result = M.parse_annual(raw, '005930', '2026-12-02', OBSERVED)
        self.assertEqual(result['forecasts']['rows'], [])
        self.assertEqual(result['forecasts']['status'], 'no_coverage')
    def test_period_requires_explicit_estimate_flag(self):
        for flag in (None, '', 'unknown'):
            raw = annual()
            raw['financeInfo']['trTitleList'][1]['isConsensus'] = flag
            with self.assertRaises(M.PublicDataError):
                M.parse_annual(raw, '005930', '2026-12-02', OBSERVED)
    def test_future_actual_and_duplicate_periods_rejected(self):
        raw = annual()
        raw['financeInfo']['trTitleList'][1]['isConsensus'] = 'N'
        with self.assertRaises(M.PublicDataError):
            M.parse_annual(raw, '005930', '2026-12-02', OBSERVED)
        raw = annual()
        raw['financeInfo']['trTitleList'].append(raw['financeInfo']['trTitleList'][0])
        with self.assertRaises(M.PublicDataError):
            M.parse_annual(raw, '005930', '2026-12-02', OBSERVED)
    def test_changed_units_and_conflicting_duplicate_metrics_rejected(self):
        raw = annual()
        raw['financeInfo']['unit'] = '백만원'
        with self.assertRaises(M.PublicDataError):
            M.parse_annual(raw, '005930', '2026-12-02', OBSERVED)
        raw = annual()
        raw['financeInfo']['rowList'].append({'title': 'EPS', 'columns': {'202512': {'value': '999'}}})
        with self.assertRaises(M.PublicDataError):
            M.parse_annual(raw, '005930', '2026-12-02', OBSERVED)
    def test_quote_date_and_explicit_marketcap_units(self):
        quote = M.parse_quote(quotes(), '005930', '2026-12-02', OBSERVED)
        self.assertEqual(quote['price'], 50000)
        self.assertEqual(quote['marketCap'], 2_150_000_000_000)
        self.assertEqual(quote['asOf'], '2026-12-01')
        raw = quotes()
        raw['marketValue'] = '21500'
        raw.pop('localTradedAt')
        quote = M.parse_quote(raw, '005930', '2026-12-02', OBSERVED)
        self.assertIsNone(quote['marketCap'])
        self.assertIsNone(quote['asOf'])
        self.assertEqual(quote['observedAt'], OBSERVED)
    def test_quote_wrong_ticker_future_date_and_zero_rejected(self):
        for changes in ({'itemCode': '000660'}, {'closePrice': '0'}, {'localTradedAt': '2027-01-01'}):
            raw = {**quotes(), **changes}
            with self.assertRaises(M.PublicDataError):
                M.parse_quote(raw, '005930', '2026-12-02', OBSERVED)
    def test_integration_marketcap_requires_explicit_units_and_separate_observation_date(self):
        cap = M.parse_market_cap({'totalInfos': [{'code': 'marketValue', 'value': '2조 1,500억원'}]}, '005930', OBSERVED)
        self.assertEqual(cap['marketCap'], 2_150_000_000_000)
        self.assertIsNone(cap['marketCapAsOf'])
        self.assertEqual(cap['marketCapObservedAt'], OBSERVED)
        for raw in ({'totalInfos': [{'code': 'marketValue', 'value': '21500'}]},
            {'totalInfos': [{'code': 'marketValue', 'value': '2조'}, {'code': 'marketValue', 'value': '3조'}]}):
            with self.assertRaises(M.PublicDataError):
                M.parse_market_cap(raw, '005930', OBSERVED)
    def test_history_month_end_observations_preserve_missing_months_and_unknown_adjustment(self):
        rows = M.parse_prices(prices(), '005930', '2026-12-02')
        self.assertEqual([r['date'] for r in rows], ['2025-11-28', '2026-12-01'])
        self.assertEqual(rows[0]['close'], 13)
        self.assertEqual(rows[0]['priceBasis'], 'provider_unspecified')
    def test_history_rejects_html_wrong_ticker_malformed_or_duplicate_conflict(self):
        for raw in ('<html>Blocked</html>', prices('000660'), prices().replace('|13|100', '|oops|100'),
            prices().replace('</chartdata>', '<item data="20261201|10|15|8|99|100"/></chartdata>')):
            with self.assertRaises(M.PublicDataError):
                M.parse_prices(raw, '005930', '2026-12-02')
    def test_remote_error_html_is_never_a_valid_empty_forecast(self):
        with self.assertRaises(M.PublicDataError):
            M.parse_annual('<html>Unavailable</html>', '005930', '2026-12-02', OBSERVED)


class NaverRefreshTests(unittest.TestCase):
    def test_time_budget_saves_completed_company_and_resumes_next(self):
        elapsed = [0]
        def fetch(url):
            raw = self.transport(url)
            if 'sise.nhn' in url:
                elapsed[0] = 6
            return raw
        first = self.refresh(limit=None, fetcher=fetch, clock=lambda: elapsed[0], max_seconds=5)
        self.assertEqual(first['status'], 'partial')
        self.assertIn('budget_exhausted', first['errorCodes'])
        self.assertEqual(first['nextState'], {'offset': 1})
        self.assertEqual(set(self.read()['bundles']), {'005930'})
        second = self.refresh(limit=1, state=first['nextState'])
        self.assertEqual(second['status'], 'ok')
        self.assertEqual(second['nextState'], {'offset': 0})
        self.assertEqual(set(self.read()['bundles']), {'005930', '000660'})
    def test_time_budget_mid_company_saves_component_and_retries_same_issuer(self):
        elapsed = [0]
        def fetch(url):
            elapsed[0] = 6
            return self.transport(url)
        result = self.refresh(limit=None, fetcher=fetch, clock=lambda: elapsed[0], max_seconds=5)
        self.assertTrue(result['publishable'])
        self.assertEqual(result['counts']['requests'], 1)
        self.assertEqual(result['nextState'], {'offset': 0})
        self.assertTrue(self.read()['bundles']['005930']['financials'])
    def test_expired_budget_performs_no_requests_and_keeps_state(self):
        result = self.refresh(state={'offset': 1}, max_seconds=0, clock=lambda: 0,
            fetcher=lambda _: self.fail('no request after budget'))
        self.assertEqual(result['nextState'], {'offset': 1})
        self.assertFalse(result['publishable'])
        self.assertIn('budget_exhausted', result['errorCodes'])
    def test_unexpected_price_parser_error_keeps_quotes_and_continues_batch(self):
        with patch.object(M, 'parse_prices', side_effect=ValueError('private response')):
            result = self.refresh(limit=None)
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(result['counts']['updatedCompanies'], 2)
        self.assertEqual(self.read()['bundles']['005930']['quote']['price'], 50000)
        self.assertIn('component_error', result['errorCodes'])
        self.assertNotIn('private response', json.dumps(result))
    def setUp(self):
        (ROOT / 'deliverables').mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / 'deliverables')
        self.root = Path(self.temp.name)
        (self.root / 'config').mkdir()
        self.write('market-universe', {'companies': [{'ticker': '005930'}, {'ticker': '000660'}]})
    def tearDown(self):
        self.temp.cleanup()
    def write(self, name, data):
        (self.root / f'config/{name}.json').write_text(json.dumps(data), encoding='utf-8')
    def read(self):
        return json.loads((self.root / 'config/market-public.json').read_text('utf-8'))
    def transport(self, url):
        code = '005930' if '005930' in url else '000660'
        if '/finance/annual' in url:
            raw = annual()
            raw['itemCode'] = code
            return raw
        return quotes(code) if url.endswith('/basic') else prices(code)
    def refresh(self, **kwargs):
        return M.refresh_naver(self.root, '2026-12-02', fetcher=kwargs.pop('fetcher', self.transport), now=NOW, sleep=lambda _: None, **kwargs)
    def test_keyless_full_refresh_atomic_public_data(self):
        result = self.refresh(limit=None)
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(result['counts']['updatedCompanies'], 2)
        self.assertEqual(result['counts']['requests'], 6)
        self.assertTrue(result['publishable'])
        self.assertEqual(result['nextState'], {'offset': 0})
        self.assertEqual(set(self.read()['bundles']), {'005930', '000660'})
    def test_batch_rotation_resumes_without_repeating_first_company(self):
        first = self.refresh(limit=1)
        self.assertEqual(first['nextState'], {'offset': 1})
        second = self.refresh(limit=1, state=first['nextState'])
        self.assertEqual(second['nextState'], {'offset': 0})
        self.assertEqual(set(self.read()['bundles']), {'005930', '000660'})
    def test_missing_basic_marketcap_uses_one_optional_integration_request(self):
        def fetch(url):
            if url.endswith('/integration'):
                return {'totalInfos': [{'code': 'marketValue', 'value': '1조 2,000억'}]}
            raw = self.transport(url)
            if url.endswith('/basic'):
                raw.pop('marketValue')
            return raw
        result = self.refresh(limit=1, fetcher=fetch)
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(result['counts']['requests'], 4)
        self.assertEqual(self.read()['bundles']['005930']['quote']['marketCap'], 1_200_000_000_000)
    def test_optional_marketcap_failure_does_not_fail_valid_core_data(self):
        def fetch(url):
            if url.endswith('/integration'):
                return {'totalInfos': []}
            raw = self.transport(url)
            if url.endswith('/basic'):
                raw.pop('marketValue')
            return raw
        result = self.refresh(limit=1, fetcher=fetch)
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(result['counts']['missingMarketCapCompanies'], 1)
        self.assertEqual(self.read()['bundles']['005930']['quote']['price'], 50000)
    def test_component_failure_keeps_old_forecasts_while_refreshing_prices(self):
        self.refresh(limit=1)
        previous = self.read()['bundles']['005930']['forecasts']
        def fetch(url):
            return {'unexpected': []} if '/finance/annual' in url else self.transport(url)
        result = self.refresh(limit=1, fetcher=fetch)
        self.assertEqual(result['status'], 'partial')
        current = self.read()['bundles']['005930']
        self.assertEqual(current['forecasts'], previous)
        self.assertEqual(current['quote']['price'], 50000)
        self.assertEqual(current['componentErrors'][0]['code'], 'financial_schema')
    def test_all_failure_preserves_file_and_cursor_and_redacts_raw_errors(self):
        self.refresh(limit=1)
        path = self.root / 'config/market-public.json'
        before = path.read_bytes()
        def fail(url):
            raise RuntimeError('private-user-token-must-not-leak')
        result = self.refresh(fetcher=fail, state={'offset': 1})
        self.assertEqual(result['status'], 'failed')
        self.assertEqual(result['nextState'], {'offset': 1})
        self.assertEqual(before, path.read_bytes())
        self.assertNotIn('private-user-token', json.dumps(result))
    def test_403_and_429_abort_immediately_without_bypass(self):
        for status in (403, 429):
            def blocked(url):
                raise HTTPError(url, status, 'blocked', {}, None)
            result = self.refresh(fetcher=blocked)
            self.assertEqual(result['counts']['requests'], 1)
            self.assertFalse(result['publishable'])
    def test_global_schema_failures_stop_after_five_issuers(self):
        self.write('market-universe', {'companies': [{'ticker': f'{i:06d}'} for i in range(30)]})
        result = self.refresh(limit=None, fetcher=lambda _: {'unexpected': True})
        self.assertEqual(result['counts']['attemptedCompanies'], 5)
        self.assertEqual(result['nextState'], {})
        self.assertIn('public_batch_stopped', result['errorCodes'])
    def test_failed_atomic_write_preserves_old_file(self):
        self.refresh(limit=1)
        path = self.root / 'config/market-public.json'
        previous = path.read_bytes()
        with patch.object(M.os, 'replace', side_effect=OSError('disk full')):
            result = self.refresh(limit=1)
        self.assertFalse(result['publishable'])
        self.assertEqual(previous, path.read_bytes())
        self.assertFalse(path.with_suffix('.json.tmp').exists())
    def test_invalid_ticker_never_reaches_transport(self):
        self.write('market-universe', {'companies': [{'ticker': '../secret'}]})
        result = self.refresh(fetcher=lambda _: self.fail('unexpected network call'))
        self.assertEqual(result['errorCodes'], ['invalid_ticker'])


if __name__ == '__main__':
    unittest.main()
