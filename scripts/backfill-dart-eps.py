"""Backfill annual basic EPS from the already verified DART bulk archives.

Amounts are KRW per share, never multiplied by the financial chart's units.
Only the exact income-statement vintage chosen by market-financials is used.
This writes a supplemental public file, leaving verified financials unchanged.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import importlib.util
import io
import json
from pathlib import Path
from zipfile import ZipFile

SPEC = importlib.util.spec_from_file_location('dart_bulk_eps_helpers', Path(__file__).with_name('import-dart-bulk.py'))
BULK = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BULK)
EPS_IDS = {'ifrs-full_BasicEarningsLossPerShare', 'ifrs_BasicEarningsLossPerShare'}


class EpsCollector:
    def __init__(self, financials):
        self.financials = financials
        self.targets = {}
        self.values = defaultdict(set)
        self.files = defaultdict(set)
        self.stats = Counter()
        for ticker, bundle in financials.get('bundles', {}).items():
            for row in bundle.get('financials', []):
                component = row.get('componentSources', {}).get('PL') if isinstance(row.get('componentSources'), dict) else None
                if row.get('frequency') != 'annual' or row.get('quarter') is not None or row.get('currency') != 'KRW' or not component:
                    continue
                key = (ticker, row['basis'], row['periodEnd'], component['reportEnd'])
                self.targets[key] = row

    def ingest_rows(self, header, rows, source_file):
        header = [value.strip() for value in header]
        if header[:12] != BULK.PREFIX:
            raise ValueError('Unrecognized DART bulk header')
        for row in rows:
            if len(row) < 12:
                continue
            if row[10].strip() not in EPS_IDS or '우선' in row[11]:
                continue
            if row[8].strip() != '사업보고서' or row[9].strip() != 'KRW':
                continue
            ticker = row[1].strip().removeprefix('[').removesuffix(']')
            basis = BULK.financial_basis(row[0])
            try:
                fiscal_month = int(row[6])
                columns = BULK.columns_for(header, 'PL', row[7].strip(), fiscal_month, None)
            except (ValueError, TypeError):
                continue
            for index, period, kind, comparative in columns:
                key = (ticker, basis, period['periodEnd'], row[7].strip())
                target = self.targets.get(key)
                if not target or source_file not in target['componentSources']['PL']['sourceFiles']:
                    continue
                self.stats['matchedRows'] += 1
                value = BULK.number(row[index]) if index < len(row) else None
                if value is not None:
                    self.values[key].add(value)
                    self.files[key].add(source_file)

    def finish(self):
        bundles = defaultdict(lambda: {'annual': []})
        for key, values in sorted(self.values.items()):
            if len(values) != 1:
                self.stats['conflictingPeriods'] += 1
                continue
            ticker, basis, period_end, report_end = key
            target = self.targets[key]
            source = {**BULK.SOURCE, 'type': 'dart-bulk-eps', 'reportEnd': report_end,
                      'sourceFiles': sorted(self.files[key])}
            bundles[ticker]['annual'].append({
                'year': target['year'], 'quarter': None, 'frequency': 'annual', 'period': target['period'],
                'periodEnd': period_end, 'fiscalMonth': target['fiscalMonth'], 'status': 'actual',
                'basis': basis, 'currency': 'KRW', 'eps': next(iter(values)), 'epsKind': 'basic',
                'epsShareBasis': 'reported_weighted_average', 'epsSource': source,
                'asOf': self.financials.get('asOf'), 'source': source,
            })
        for bundle in bundles.values():
            bundle['annual'].sort(key=lambda row: row['periodEnd'])
        self.stats['companies'] = len(bundles)
        self.stats['annualRecords'] = sum(len(bundle['annual']) for bundle in bundles.values())
        self.stats['positiveAnnualRecords'] = sum(row['eps'] > 0 for bundle in bundles.values() for row in bundle['annual'])
        return {'schemaVersion': 1, 'asOf': self.financials.get('asOf'), 'source': BULK.SOURCE,
                'method': 'annual_reported_basic_eps', 'stats': dict(self.stats), 'bundles': dict(bundles)}


def backfill(root):
    root = Path(root)
    financial_path = root / 'config/market-financials.json'
    financials = json.loads(financial_path.read_text('utf-8'))
    collector = EpsCollector(financials)
    manifest = {item['name']: item for item in financials.get('sourceFiles', [])}
    needed = sorted({filename for row in collector.targets.values() for filename in row['componentSources']['PL']['sourceFiles']})
    for filename in needed:
        if '_4Q_PL_' not in filename:
            continue
        if Path(filename).name != filename:
            raise ValueError('Unexpected bulk source filename')
        path = root / 'data/raw/dart' / filename
        content = path.read_bytes()
        if filename not in manifest or hashlib.sha256(content).hexdigest() != manifest[filename]['sha256']:
            raise ValueError('DART source archive checksum mismatch')
        with ZipFile(io.BytesIO(content)) as archive:
            for member in archive.infolist():
                if member.is_dir():
                    continue
                if member.file_size > 100_000_000:
                    raise ValueError('Unexpected DART archive member size')
                rows = csv.reader(io.StringIO(archive.read(member).decode('cp949')), delimiter='\t')
                collector.ingest_rows(next(rows), rows, filename)
    result = collector.finish()
    output = root / 'config/market-eps.json'
    temp = output.with_suffix('.json.tmp')
    try:
        temp.write_text(json.dumps(result, ensure_ascii=False, separators=(',', ':'), allow_nan=False) + '\n', encoding='utf-8')
        temp.replace(output)
    finally:
        temp.unlink(missing_ok=True)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    arguments = parser.parse_args()
    print(json.dumps(backfill(arguments.root)['stats']))
