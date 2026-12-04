import importlib.util
import json
from datetime import datetime, timezone
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from refresh_naver import refresh_naver
from test_refresh_naver import annual, quotes, prices

spec = importlib.util.spec_from_file_location('collect_public', ROOT / 'scripts/collect-public.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class PublicCollectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / 'deliverables')
        self.root = Path(self.temp.name)
        (self.root / 'config').mkdir()
        self.write('market-universe', {'companies': [{'ticker': '005930'}, {'ticker': '000660'}]})
        self.write('refresh-state', {'schemaVersion': 1, 'dart': {'cursor': '2026-12-01'}, 'naver': {'offset': 1}})
    def tearDown(self):
        self.temp.cleanup()
    def write(self, name, data):
        (self.root / f'config/{name}.json').write_text(json.dumps(data), encoding='utf8')
    def read(self, name):
        return json.loads((self.root / f'config/{name}.json').read_text('utf8'))
    def transport(self, url):
        code = '005930' if '005930' in url else '000660'
        if '/finance/annual' in url:
            data = annual()
            data['itemCode'] = code
            return data
        return quotes(code) if url.endswith('/basic') else prices(code)
    def collector(self, root, today, **kwargs):
        return refresh_naver(root, today, fetcher=self.transport, sleep=lambda _: None, **kwargs)
    def collect(self, **kwargs):
        return module.collect(self.root, collector=self.collector, now=datetime(2026, 12, 4, tzinfo=timezone.utc), **kwargs)
    def test_priority_company_does_not_skip_normal_rotation_and_checkpoints_survive(self):
        report, code = self.collect(tickers=['005930'])
        self.assertEqual(code, 0)
        self.assertEqual(self.read('refresh-state')['naver']['offset'], 1)
        self.assertEqual(self.read('refresh-state')['dart']['cursor'], '2026-12-01')
        self.assertEqual(report['coverage']['pricesLoaded'], 1)
        self.assertEqual(report['coverage']['forecastsLoaded'], 1)
        report, code = self.collect(limit=1)
        self.assertEqual(report['coverage']['loadedCompanies'], 2)
        self.assertEqual(self.read('refresh-state')['naver']['offset'], 0)
        self.assertEqual(self.read('market-public')['bundles']['005930']['componentStatus']['annual']['status'], 'ok')
    def test_blocked_provider_stops_bootstrap_even_when_one_component_was_saved(self):
        def blocked(*args, **kwargs):
            return {'publishable': True, 'status': 'partial', 'nextState': {'offset': 1}, 'errorCodes': ['rate_limited']}
        report, code = module.collect(self.root, collector=blocked)
        self.assertEqual(code, 1)
        self.assertIn('rate_limited', report['result']['errorCodes'])
        self.assertEqual(self.read('refresh-state')['naver']['offset'], 1)
    def test_unknown_ticker_is_rejected_before_network_and_does_not_advance_cursor(self):
        result = refresh_naver(self.root, '2026-12-04', only_tickers=['999999'], fetcher=lambda _: self.fail('unexpected request'), state={'offset': 1})
        self.assertFalse(result['publishable'])
        self.assertEqual(result['errorCodes'], ['invalid_ticker'])
        self.assertEqual(result['nextState'], {'offset': 1})


if __name__ == '__main__':
    unittest.main()
