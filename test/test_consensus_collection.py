import json
from pathlib import Path
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from collect_consensus import collect


def payload(ticker, value='100'):
    return {'itemCode': ticker, 'financeInfo': {'trTitleList': [{'key': '202612', 'isConsensus': 'Y'}],
        'rowList': [{'title': '매출액', 'columns': {'202612': {'value': value}}}]}}


class ConsensusTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / 'config').mkdir()
        self.tickers = ['000001','000002','000003']
        self.write('market-universe', {'companies': [{'ticker': t} for t in self.tickers]})
        self.now = datetime(2026, 12, 4, tzinfo=timezone.utc)

    def tearDown(self):
        self.temp.cleanup()

    def write(self, name, data):
        (self.root / f'config/{name}.json').write_text(json.dumps(data), encoding='utf-8')

    def read(self, name):
        return json.loads((self.root / f'config/{name}.json').read_text('utf-8'))

    def test_all_issuers_have_equal_collection_and_no_dart_or_prices_dependency(self):
        seen = []
        def fetch(url):
            seen.append(url)
            return payload(url.split('/')[-3])
        result = collect(self.root, fetcher=fetch, now=self.now, interval=0)
        self.assertEqual(result['counts']['forecastsLoaded'], 3)
        self.assertEqual(result['counts']['pendingCompanies'], 0)
        self.assertTrue(all(url.endswith('/finance/annual') for url in seen))
        self.assertEqual(set(self.read('market-consensus')['bundles']), set(self.tickers))
        again = collect(self.root, fetcher=lambda url: self.fail('fresh issuers must not refetch'), now=self.now, interval=0)
        self.assertEqual(again['counts']['attemptedCompanies'], 0)

    def test_empty_response_is_distinct_from_network_failure_and_old_estimates_survive(self):
        old = {'rows': [{'status':'estimate','revenue':123}], 'observedAt':'2026-12-01'}
        self.write('market-consensus', {'bundles':{'000002':{'forecasts':old}},'ledger':{}})
        def fetch(url):
            ticker = url.split('/')[-3]
            if ticker == '000002':
                raise TimeoutError()
            return payload(ticker, '-' if ticker == '000001' else '100')
        collect(self.root, fetcher=fetch, now=self.now, interval=0, workers=1)
        saved = self.read('market-consensus')
        self.assertEqual(saved['ledger']['000001']['status'], 'no_estimates_in_table')
        self.assertEqual(saved['ledger']['000002']['status'], 'failed')
        self.assertEqual(saved['bundles']['000002']['forecasts'], old)

    def test_priority_resumes_unvisited_issuers_and_rate_limit_stops_requests(self):
        seen=[]
        collect(self.root, fetcher=lambda url: payload(url.split('/')[-3]), now=self.now, interval=0, workers=1, limit=1)
        def blocked(url):
            seen.append(url.split('/')[-3])
            raise HTTPError(url,429,'blocked',{},None)
        result=collect(self.root,fetcher=blocked,now=self.now,interval=0,workers=1)
        self.assertEqual(seen,['000002'])
        self.assertIn('rate_limited',result['errorCodes'])
        self.assertEqual(result['counts']['notAttemptedCompanies'],1)

    def test_zero_budget_leaves_unvisited_companies_pending(self):
        result=collect(self.root,fetcher=lambda url:self.fail('deadline passed'),now=self.now,max_seconds=0,interval=0)
        self.assertEqual(result['counts']['attemptedCompanies'],0)
        self.assertEqual(result['counts']['pendingCompanies'],3)


if __name__ == '__main__':
    unittest.main()
