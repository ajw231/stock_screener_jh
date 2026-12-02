"""Offline orchestration checks for one-key DART and public-data refresh."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from datetime import datetime, timezone

SPEC = importlib.util.spec_from_file_location('refresh_market', Path(__file__).resolve().parents[1] / 'scripts/refresh-market.py')
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)
NOW = datetime(2026, 12, 2, 17, 17, tzinfo=timezone.utc)
STAMP = '2026-12-02T17:17:00Z'


def unavailable_public(*args, **kwargs):
    return {'status': 'failed', 'publishable': False}


class RefreshMarketTests(unittest.TestCase):
    def test_partial_dart_publishes_and_retains_retry_cursor(self):
        status, code = MODULE.refresh_market(self.root, {'DART_API_KEY': 'key'},
            dart_refresh=lambda *a, **kw: {'status': 'partial', 'publishable': True, 'changed': True,
                'nextState': {'cursor': '2026-12-01', 'processedFilings': ['20261202000001']}, 'errorCodes': ['pending']},
            naver_refresh=unavailable_public, now=NOW)
        self.assertEqual(code, 0)
        self.assertEqual(status['status'], 'partial')
        self.assertEqual(MODULE.read_json(self.root / 'config/refresh-state.json', {})['dart']['cursor'], '2026-12-01')
        self.assertEqual(status['sources']['dart']['errorCodes'], ['pending'])
    def test_public_local_error_is_not_silently_removed_from_diagnostics(self):
        self.assertEqual(MODULE.safe_result({'errorCodes': ['local_error']})['errorCodes'], ['local_error'])
    def setUp(self):
        base = Path(__file__).resolve().parents[1] / 'deliverables'
        base.mkdir(exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir=base)
        self.root = Path(self.tmp.name)
        (self.root / 'config').mkdir()
        MODULE.write_json(self.root / 'config/market-financials.json', {'asOf': '2026-12-01', 'bundles': {'A': {'financials': [1]}}})

    def tearDown(self):
        self.tmp.cleanup()

    def test_no_dart_key_still_refreshes_public_data_without_brokerage_credentials(self):
        before = (self.root / 'config/market-financials.json').read_bytes()
        calls = []
        def bad_dart(*args, **kwargs):
            self.fail('DART must not be called without its key')
        def public(root, as_of, *, state, limit):
            calls.append((root, as_of, state, limit))
            return {'status': 'complete', 'publishable': True, 'updatedCount': 400, 'nextState': {'offset': 400}}
        status, code = MODULE.refresh_market(self.root, {}, dart_refresh=bad_dart, naver_refresh=public, now=NOW)
        self.assertEqual(code, 0)
        self.assertEqual(calls, [(self.root, '2026-12-03', {}, 400)])
        self.assertEqual(status['status'], 'partial')
        self.assertEqual(status['sources']['dart']['status'], 'not_configured')
        self.assertEqual(status['sources']['naver']['lastSuccessfulAt'], STAMP)
        self.assertEqual(before, (self.root / 'config/market-financials.json').read_bytes())
        self.assertEqual(MODULE.read_json(self.root / 'config/refresh-state.json', {})['naver'], {'offset': 400})

    def test_dart_cursor_starts_from_prior_data_uses_korea_date_and_strips_private_state(self):
        seen = {}
        def dart(root, key, as_of, **kwargs):
            seen.update(kwargs)
            self.assertEqual(as_of, '2026-12-03')
            return {'status': 'ok', 'changed': False, 'nextState': {'cursor': as_of,
                'processedFilings': ['20261203000123', 'secret-invalid'], 'key': key}}
        status, code = MODULE.refresh_market(self.root, {'DART_API_KEY': 'secret-key-123'},
            dart_refresh=dart, naver_refresh=unavailable_public, now=NOW)
        self.assertEqual(code, 0)
        self.assertEqual(status['status'], 'partial')
        self.assertEqual(seen['state']['cursor'], '2026-12-01')
        state = MODULE.read_json(self.root / 'config/refresh-state.json', {})
        self.assertEqual(state['dart']['processedFilings'], ['20261203000123'])
        self.assertNotIn('secret-key-123', json.dumps(state) + json.dumps(status))

    def test_both_successful_sources_keep_independent_cursors_and_scheduled_state(self):
        MODULE.write_json(self.root / 'config/refresh-state.json', {'schemaVersion': 1,
            'dart': {'cursor': '2026-12-01'}, 'naver': {'offset': 800}})
        def dart(*args, **kwargs):
            return {'status': 'ok', 'nextState': {'cursor': '2026-12-03', 'processedFilings': []}}
        def public(root, as_of, *, state, limit):
            self.assertEqual(state, {'offset': 800})
            self.assertIsNone(limit)
            return {'status': 'complete', 'publishable': True, 'nextState': {'offset': 0, 'raw': 'do-not-copy'}}
        status, code = MODULE.refresh_market(self.root,
            {'DART_API_KEY': 'key', 'GITHUB_ACTIONS': 'true', 'AUTO_UPDATE_ENABLED': 'true'},
            dart_refresh=dart, naver_refresh=public, now=NOW, limit=None)
        self.assertEqual(code, 0)
        self.assertEqual(status['status'], 'ok')
        self.assertEqual(status['execution'], 'github_actions')
        self.assertTrue(status['schedule']['enabled'])
        state = MODULE.read_json(self.root / 'config/refresh-state.json', {})
        self.assertEqual(state['naver'], {'offset': 0})
        self.assertEqual(state['dart']['cursor'], '2026-12-03')

    def test_dart_failure_keeps_old_success_while_public_rotation_advances(self):
        MODULE.write_json(self.root / 'config/refresh-status.json', {'sources': {'dart': {'lastSuccessfulAt': '2026-12-01T00:00:00Z'}}})
        def fail(*args, **kwargs):
            raise RuntimeError('URL?crtfc_key=do-not-leak')
        def public(*args, **kwargs):
            return {'status': 'complete', 'publishable': True, 'updatedCount': 2,
                'issues': ['secret'], 'nextState': {'offset': 2}}
        status, code = MODULE.refresh_market(self.root, {'DART_API_KEY': 'do-not-leak'},
            dart_refresh=fail, naver_refresh=public, now=NOW)
        self.assertEqual(code, 0)
        self.assertEqual(status['status'], 'partial')
        self.assertEqual(status['sources']['dart']['lastSuccessfulAt'], '2026-12-01T00:00:00Z')
        self.assertNotIn('do-not-leak', json.dumps(status))
        self.assertNotIn('issues', status['sources']['naver'])
        state = MODULE.read_json(self.root / 'config/refresh-state.json', {})
        self.assertEqual(state['dart'], {})
        self.assertEqual(state['naver'], {'offset': 2})

    def test_unpublishable_public_run_keeps_rotation_and_previous_source_success(self):
        MODULE.write_json(self.root / 'config/refresh-state.json', {'schemaVersion': 1, 'dart': {}, 'naver': {'offset': 400}})
        MODULE.write_json(self.root / 'config/refresh-status.json', {'sources': {'naver': {'lastSuccessfulAt': '2026-12-01T00:00:00Z'}}})
        status, code = MODULE.refresh_market(self.root, {'DART_API_KEY': 'key'},
            dart_refresh=lambda *a, **kw: {'status': 'ok'},
            naver_refresh=lambda *a, **kw: {'status': 'complete', 'publishable': False, 'nextState': {'offset': 800}}, now=NOW)
        self.assertEqual(code, 0)
        self.assertEqual(status['status'], 'partial')
        self.assertEqual(status['sources']['naver']['lastSuccessfulAt'], '2026-12-01T00:00:00Z')
        self.assertEqual(MODULE.read_json(self.root / 'config/refresh-state.json', {})['naver'], {'offset': 400})

    def test_public_partial_refresh_is_visible_even_when_dart_succeeds(self):
        status, code = MODULE.refresh_market(self.root, {'DART_API_KEY': 'key'},
            dart_refresh=lambda *a, **kw: {'status': 'ok'},
            naver_refresh=lambda *a, **kw: {'status': 'partial', 'publishable': True, 'nextState': {'offset': 400}, 'failedCount': 2}, now=NOW)
        self.assertEqual(code, 0)
        self.assertEqual(status['status'], 'partial')
        self.assertEqual(status['sources']['naver']['failedCount'], 2)

    def test_all_failures_do_not_advance_either_cursor_or_last_success(self):
        original = {'schemaVersion': 1, 'dart': {'cursor': '2026-12-01'}, 'naver': {'offset': 1200}}
        MODULE.write_json(self.root / 'config/refresh-state.json', original)
        MODULE.write_json(self.root / 'config/refresh-status.json', {'lastSuccessfulAt': 'old'})
        def failure(*args, **kwargs):
            raise RuntimeError('untrusted private response')
        status, code = MODULE.refresh_market(self.root, {'DART_API_KEY': 'x'},
            dart_refresh=failure, naver_refresh=failure, now=NOW)
        self.assertEqual(code, 1)
        self.assertEqual(status['lastSuccessfulAt'], 'old')
        self.assertEqual(MODULE.read_json(self.root / 'config/refresh-state.json', {}), original)
        self.assertNotIn('untrusted private response', json.dumps(status))

    def test_invalid_public_rotation_is_not_persisted(self):
        for offset in (-1, 1_000_000, 'do-not-copy', True):
            with self.subTest(offset=offset):
                MODULE.write_json(self.root / 'config/refresh-state.json', {'schemaVersion': 1, 'naver': {'offset': 400}})
                MODULE.refresh_market(self.root, {},
                    naver_refresh=lambda *a, **kw: {'status': 'complete', 'publishable': True, 'nextState': {'offset': offset}}, now=NOW)
                self.assertEqual(MODULE.read_json(self.root / 'config/refresh-state.json', {})['naver'], {'offset': 400})

    def test_env_file_only_loads_dart_and_never_executes_or_overrides_injected_key(self):
        (self.root / '.env').write_text('DART_API_KEY="local"\nKIS_APP_KEY=legacy\nKIS_APP_SECRET=legacy-secret\nNETLIFY_AUTH_TOKEN=legacy-token\nOTHER=$(anything)\n', encoding='utf-8')
        env = {'DART_API_KEY': 'injected'}
        MODULE.load_local_env(self.root, env)
        self.assertEqual(env, {'DART_API_KEY': 'injected'})
        self.assertEqual(MODULE.configuration(env), {'dart': True, 'naver': True, 'hosting': 'github_pages_no_extra_key'})

    def test_diagnostics_only_keep_known_error_codes(self):
        result = MODULE.safe_result({'status': 'failed', 'errorCode': 'pending',
            'issues': [{'code': 'authentication_failed'}, {'code': 'credential-url-secret'}, 'raw-error-secret']})
        self.assertEqual(result['errorCodes'], ['authentication_failed', 'pending'])
        self.assertNotIn('secret', json.dumps(result))


if __name__ == '__main__':
    unittest.main()
