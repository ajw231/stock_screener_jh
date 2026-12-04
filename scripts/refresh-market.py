"""Refresh public market JSON for static builds; never export credentials or raw responses."""
from __future__ import annotations
import argparse
from datetime import datetime, timezone, timedelta
import json
import os
from pathlib import Path
import re
import sys

SECRET_NAMES = ('DART_API_KEY',)
KST = timezone(timedelta(hours=9))
SAFE_ERROR_CODES = frozenset(('010', '011', '012', '013', '014', '020', '021', '100', '101', '800', '900', '901',
    'response_too_large', 'endpoint', 'http', 'network', 'response', 'schema', 'status', 'retry',
    'currency', 'currency_missing', 'filing', 'pending', 'period', 'basis', 'pagination', 'cursor', 'input', 'local',
    'invalid_request', 'invalid_response', 'invalid_price', 'invalid_previous_quotes', 'invalid_universe',
    'authentication_failed', 'rate_limited', 'provider_error', 'http_error', 'network_error',
    'failure_circuit_open', 'coverage_below_threshold', 'batch_aborted', 'write_failed',
    'public_access_blocked', 'public_batch_stopped', 'financial_schema', 'financial_unit',
    'financial_period', 'future_actual', 'conflicting_metrics', 'price_schema', 'future_price',
    'invalid_price_history', 'empty_price_history', 'conflicting_prices', 'ticker_mismatch',
    'invalid_ticker', 'invalid_previous_data', 'market_cap_unavailable', 'market_cap_schema', 'price_encoding', 'component_error', 'local_error', 'budget_exhausted'))

SAFE_ERROR_CODES = SAFE_ERROR_CODES | {'document_format', 'detail_parser_error'}


def read_json(path, fallback):
    return json.loads(path.read_text('utf-8')) if path.exists() else fallback

def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf-8')
    temporary.replace(path)

def load_local_env(root, env):
    file = root / '.env'
    if not file.exists():
        return
    for line in file.read_text('utf-8-sig').splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        name, value = line.split('=', 1)
        name, value = name.strip(), value.strip()
        if name not in SECRET_NAMES:
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if value and not env.get(name):
            env[name] = value

def configuration(env):
    return {'dart': bool(env.get('DART_API_KEY')), 'naver': True,
            'hosting': 'github_pages_no_extra_key'}

def safe_result(result):
    # Publish only audited metadata. Provider errors may contain URLs/keys, so
    # public status carries fixed messages rather than exception strings.
    allowed = ('status', 'changed', 'updatedCount', 'retainedCount', 'failedCount', 'publishable', 'observedAt', 'asOf')
    clean = {key: result[key] for key in allowed if key in result and isinstance(result[key], (str, int, float, bool, type(None)))}
    clean['counts'] = {key: value for key, value in result.get('counts', {}).items()
                       if re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,60}', key) and isinstance(value, int) and not isinstance(value, bool)}
    codes = [result.get('errorCode')] + [issue.get('code') for issue in result.get('issues', []) if isinstance(issue, dict)]
    if isinstance(result.get('errorCodes'), list):
        codes += result['errorCodes']
    clean['errorCodes'] = sorted({code for code in codes if isinstance(code, str) and code in SAFE_ERROR_CODES})
    return clean

def refresh_market(root, env, *, dart_refresh=None, naver_refresh=None, now=None, limit=400, details_refresh=None):
    root = Path(root)
    now = now or datetime.now(timezone.utc)
    as_of = now.astimezone(KST).date().isoformat()
    attempted_at = now.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z')
    configured = configuration(env)
    state_path = root / 'config/refresh-state.json'
    status_path = root / 'config/refresh-status.json'
    state = read_json(state_path, {'schemaVersion': 1, 'dart': {}})
    previous_status = read_json(status_path, {})
    previous_financials = read_json(root / 'config/market-financials.json', {})
    dart_state = state.get('dart', {})
    if not dart_state.get('cursor') and previous_financials.get('asOf'):
        dart_state = {**dart_state, 'cursor': previous_financials['asOf']}
    results = {}
    successful = []
    if configured['dart']:
        if dart_refresh is None:
            from refresh_dart import refresh_dart
            dart_refresh = refresh_dart
        try:
            result = dart_refresh(root, env['DART_API_KEY'], as_of, state=dart_state)
        except Exception:
            result = {'status': 'failed', 'changed': False}
        if result.get('status') == 'ok' or (result.get('status') == 'partial' and result.get('publishable')):
            successful.append('dart')
            if isinstance(result.get('nextState'), dict):
                # State contains cursor and public filing IDs only; never copy
                # arbitrary provider metadata or response fields to Git.
                incoming = result['nextState']
                cursor = incoming.get('cursor')
                filings = incoming.get('processedFilings', [])
                if re.fullmatch(r'\d{4}-\d{2}-\d{2}', str(cursor)) and isinstance(filings, list):
                    state['dart'] = {'cursor': cursor, 'processedFilings': [v for v in filings if isinstance(v, str) and re.fullmatch(r'\d{14}', v)]}
        results['dart'] = safe_result(result)
    else:
        results['dart'] = {'status': 'not_configured'}
    # The public-data reader requires no brokerage account or extra key.
    if naver_refresh is None:
        from refresh_naver import refresh_naver
        naver_refresh = refresh_naver
    try:
        result = naver_refresh(root, as_of, state=state.get('naver', {}), limit=limit)
    except Exception:
        result = {'status': 'failed', 'publishable': False}
    if result.get('publishable') and result.get('status') in ('ok', 'complete', 'partial'):
        successful.append('naver')
        incoming = result.get('nextState', {})
        if isinstance(incoming, dict):
            # This state is only a rotation offset in the public issuer list.
            cursor = incoming.get('offset', incoming.get('cursor'))
            if isinstance(cursor, int) and not isinstance(cursor, bool) and 0 <= cursor < 1_000_000:
                state['naver'] = {'offset': cursor}
    results['naver'] = safe_result(result)
    if details_refresh is not None:
        try:
            result = details_refresh(root, env.get('DART_API_KEY'), as_of, state=state.get('details', {}), limit=limit)
        except Exception:
            result = {'status': 'failed', 'publishable': False, 'errorCodes': ['detail_parser_error']}
        if result.get('publishable'):
            successful.append('details')
            state['details'] = result['nextState']
        results['details'] = safe_result(result)
    # Every source retains its own last successful timestamp.
    for source, result in results.items():
        result['lastSuccessfulAt'] = attempted_at if source in successful else previous_status.get('sources', {}).get(source, {}).get('lastSuccessfulAt')
    overall = 'ok' if len(successful) == len(results) else 'partial' if successful else 'failed'
    if any(value.get('status') == 'partial' for value in results.values()) and overall == 'ok':
        overall = 'partial'
    status = {'schemaVersion': 1, 'status': overall, 'lastAttemptAt': attempted_at,
              'lastSuccessfulAt': attempted_at if successful else previous_status.get('lastSuccessfulAt'),
              'execution': 'github_actions' if env.get('GITHUB_ACTIONS') == 'true' else 'manual',
              'schedule': {'timezone': 'Asia/Seoul', 'time': '02:17', 'intervalHours': 4, 'enabled': env.get('AUTO_UPDATE_ENABLED') == 'true'},
              'sources': results,
              'limitations': ['기업 목록은 포함된 거래소 목록을 사용합니다.',
                              '전망치는 네이버 공개 자료에 있는 연도만 표시합니다. 없으면 전망 미제공으로 표시합니다.',
                              'PER 밴드는 연간 실제 EPS에 배수를 곱한 참고값이며 과거 선행 PER가 아닙니다.',
                              '무료 공개 페이지 변경·접속 제한 때는 기존 자료를 유지하고 원문 링크를 제공합니다.']}
    write_json(status_path, status)
    if successful:
        write_json(state_path, state)
    return status, (0 if successful else 1)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--check-config', action='store_true')
    parser.add_argument('--full', action='store_true', help='Visit as many issuers as the time budget allows; later runs resume the saved cursor')
    parser.add_argument('--limit', type=int, default=400, help='Public-data companies per scheduled run')
    args = parser.parse_args()
    env = dict(os.environ)
    load_local_env(args.root, env)
    if args.check_config:
        configured = configuration(env)
        print(json.dumps({'configured': configured, 'note': 'Only presence checked; credentials have not been authenticated.'}))
        return 0 if configured['dart'] else 2
    from refresh_details import refresh_details
    result, code = refresh_market(args.root, env, limit=None if args.full else max(1, args.limit), details_refresh=refresh_details)
    print(json.dumps(result, ensure_ascii=False), flush=True)
    return code

if __name__ == '__main__':
    sys.exit(main())
