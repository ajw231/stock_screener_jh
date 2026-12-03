"""Create complete, deterministic-layout source/repair ZIPs from explicit public inputs.

No environment files, Git metadata, raw data or local databases are packaged.
Always validate the extracted ZIP with the same test/build commands used in CI.
"""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import argparse
import hashlib
import json
import os

ROOT = Path(__file__).resolve().parents[1]
FOLDERS = {'src': {'.mjs'}, 'public': {'.mjs', '.css', '.html'},
           'scripts': {'.py', '.mjs'}, 'test': {'.py', '.mjs', '.json'},
           'docs': {'.md'}, '.github/workflows': {'.yml', '.yaml'}}
CONFIG = ('companies.json', 'company-details.json', 'market-universe.json',
          'market-financials.json', 'market-eps.json', 'refresh-status.json',
          'kis-mapping.example.json')


def source_files():
    files = [ROOT / name for name in ('package.json', '.gitignore', '.env.example', 'README.md')]
    for directory, suffixes in FOLDERS.items():
        files += [p for p in (ROOT / directory).rglob('*')
                  if p.is_file() and p.suffix in suffixes and '__pycache__' not in p.parts]
    return sorted(set(files))


def write_archive(target, entries):
    temp = target.with_suffix('.tmp.zip')
    names = [name for name, _ in entries]
    assert len(names) == len(set(names)), 'Duplicate ZIP entry'
    for name in names:
        assert '\\' not in name and not name.startswith('/') and '..' not in name.split('/')
        assert Path(name).name != '.env'
    try:
        with ZipFile(temp, 'w', ZIP_DEFLATED) as archive:
            for name, file in entries:
                archive.write(file, name)
        with ZipFile(temp) as archive:
            assert archive.testzip() is None
            assert set(archive.namelist()) == set(names)
            for name, file in entries:
                assert hashlib.sha256(archive.read(name)).digest() == hashlib.sha256(file.read_bytes()).digest()
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tag', default='2026-12-04')
    args = parser.parse_args()
    if not __import__('re').fullmatch(r'[0-9-]+', args.tag):
        parser.error('tag must be a date')
    output = ROOT / 'deliverables'
    output.mkdir(exist_ok=True)
    code = source_files()
    repair_entries = [(p.relative_to(ROOT).as_posix(), p) for p in code]
    repair = output / f'equity-source-repair-{args.tag}.zip'
    write_archive(repair, repair_entries)
    configs = [ROOT / 'config' / name for name in CONFIG]
    full_entries = [('source/' + p.relative_to(ROOT).as_posix(), p) for p in code + configs]
    full_entries += [('site/' + p.relative_to(ROOT / 'dist').as_posix(), p)
                     for p in sorted((ROOT / 'dist').rglob('*')) if p.is_file()]
    full_entries.append(('AUTO_UPDATE.md', ROOT / 'docs/AUTO_UPDATE.md'))
    full = output / f'equity-snapshot-complete-{args.tag}.zip'
    write_archive(full, full_entries)
    print(json.dumps({'repair': str(repair), 'repairFiles': len(repair_entries),
                      'full': str(full), 'fullFiles': len(full_entries)}, ensure_ascii=True))


if __name__ == '__main__':
    main()
