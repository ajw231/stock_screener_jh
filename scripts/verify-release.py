"""Verify a source ZIP in a fresh directory; collector preflight must run first."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]


def verify(archive):
    spec = importlib.util.spec_from_file_location('packaging', ROOT/'scripts/package-release.py')
    packaging = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(packaging)
    output = ROOT/'deliverables'
    output.mkdir(exist_ok=True)
    checkout = Path(tempfile.mkdtemp(prefix='verify-all-company-', dir=output)).resolve()
    checkout.relative_to(output.resolve())
    with ZipFile(archive) as bundle:
        assert bundle.testzip() is None
        for info in bundle.infolist():
            name, path = info.filename, Path(info.filename)
            assert not path.is_absolute() and '\\' not in name and '..' not in path.parts
            assert path.parts[0] not in {'.git', 'config', 'dist', 'deliverables'} and path.name != '.env'
            (checkout/path).resolve().relative_to(checkout)
        bundle.extractall(checkout)
    (checkout/'config').mkdir()
    for name in packaging.CONFIG:
        shutil.copyfile(ROOT/'config'/name, checkout/'config'/name)
    assert not (checkout/'deliverables').exists()
    assert not (checkout/'dist').exists()
    steps = [
        ('collector_preflight_first', [sys.executable, '-m', 'unittest', 'discover', '-s', 'test', '-p', 'test_public_collection.py']),
        ('consensus_preflight', [sys.executable, '-m', 'unittest', 'discover', '-s', 'test', '-p', 'test_consensus_collection.py']),
        ('business_details_preflight', [sys.executable, '-m', 'unittest', 'discover', '-s', 'test', '-p', 'test_report_details.py']),
        ('python_suite', [sys.executable, '-m', 'unittest', 'discover', '-s', 'test', '-p', 'test_*.py']),
        ('source_files', ['node', 'scripts/check-source.mjs']),
        ('node_suite', ['node', '--test', 'test/*.test.mjs']),
        ('static_build', ['node', 'scripts/export-preview.mjs', '--site']),
        ('static_validation', ['node', 'scripts/check-static.mjs']),
        ('seed_collected_fixture', ['node', 'test/fixtures/seed-collected-market.mjs']),
        ('node_suite_collected', ['node', '--test', 'test/*.test.mjs']),
        ('static_build_collected', ['node', 'scripts/export-preview.mjs', '--site']),
        ('static_validation_collected', ['node', 'scripts/check-static.mjs']),
    ]
    results = []
    for name, command in steps:
        if name == 'seed_collected_fixture':
            (checkout/'.release-fixture-checkout').write_text('test-only', encoding='utf8')
        run = subprocess.run(command, cwd=checkout, capture_output=True, timeout=300)
        (checkout/f'{name}.log').write_bytes(run.stdout + run.stderr)
        results.append({'name': name, 'exitCode': run.returncode})
        print(f'{name}: {"PASS" if run.returncode == 0 else "FAIL"}', flush=True)
        if run.returncode:
            print((run.stdout + run.stderr).decode('utf8', errors='replace')[-6000:])
            break
    report = {'archive': archive.name, 'sha256': hashlib.sha256(archive.read_bytes()).hexdigest(),
        'freshCheckout': str(checkout), 'deliverablesAbsentBeforeFirstTest': True,
        'sourceOnlyNoCredentials': True, 'networkUsed': False, 'steps': results,
        'collectionStatesTested': ['initial_missing_quotes', 'collected_quotes_and_details'],
        'passed': len(results) == len(steps) and all(r['exitCode'] == 0 for r in results)}
    (output/'all-company-release-verification.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf8')
    print(json.dumps(report, ensure_ascii=True))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    sys.exit(verify(parser.parse_args().archive.resolve()))
