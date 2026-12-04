"""Uniform DART business-text extraction and verified quarterly sales composition.

Unrecognized tables remain review-needed, never 'not disclosed'. No fabricated splits.
"""
import calendar
import html
import io
import re
import xml.etree.ElementTree as ET
from zipfile import ZipFile, BadZipFile
from refresh_dart import DartError, _number, _finite

VERSION = 1


def tag(node):
    return node.tag.rsplit('}', 1)[-1].upper() if isinstance(node.tag, str) else ''


def text(node):
    return re.sub(r'\s+', ' ', ' '.join(node.itertext())).strip()


def compact(value):
    return re.sub(r'\s+', '', value)


def read_document(payload, receipt, corp_code):
    if not isinstance(payload, bytes):
        raise DartError('document_format', '공시 원문 파일이 없습니다.')
    try:
        with ZipFile(io.BytesIO(payload)) as archive:
            files = [p for p in archive.infolist() if p.filename.lower().endswith('.xml')]
            if sum(p.file_size for p in files) > 80 * 1024 * 1024:
                raise DartError('response_too_large', '공시 원문 크기 초과')
            exact = [p for p in files if p.filename.rsplit('/', 1)[-1] == receipt + '.xml']
            selected = exact if len(exact) == 1 else files
            if len(selected) != 1 or selected[0].file_size > 40 * 1024 * 1024:
                raise DartError('document_format', '공시 본문 파일을 하나로 특정하지 못했습니다.')
            raw = archive.read(selected[0])
        if b'<!ENTITY' in raw.upper() or b'<!DOCTYPE' in raw.upper():
            raise DartError('document_format', '지원되지 않는 XML 선언입니다.')
        declaration = re.search(br'encoding=["\x27]([^"\x27]+)', raw[:200], re.I)
        encodings = [declaration.group(1).decode('ascii')] if declaration else ['utf-8-sig', 'euc-kr', 'cp949']
        content = None
        for encoding in encodings:
            if encoding.lower() not in {'utf-8', 'utf-8-sig', 'euc-kr', 'cp949', 'ks_c_5601-1987'}:
                raise DartError('document_format', '지원되지 않는 문자 인코딩입니다.')
            try:
                content = raw.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        if content is None:
            raise DartError('document_format', '공시 원문을 해독하지 못했습니다.')
        content = re.sub(r'&([A-Za-z][A-Za-z0-9]+);', lambda m: html.escape(html.unescape(m.group()), quote=False) if m.group(1) not in {'amp', 'lt', 'gt', 'quot', 'apos'} else m.group(), content)
        root = ET.fromstring(content)
        identities = {n.attrib.get('AREGCIK') for n in root.iter() if tag(n) == 'COMPANY-NAME' and n.attrib.get('AREGCIK')}
        if identities and identities != {corp_code}:
            raise DartError('ticker_mismatch', '공시 원문의 기업 식별자가 다릅니다.')
        return root
    except (BadZipFile, ET.ParseError, UnicodeError, LookupError, RuntimeError, KeyError):
        raise DartError('document_format', '공시 원문을 해석하지 못했습니다.') from None


def filing_period(name, fiscal_month=12):
    found = re.search(r'(사업|반기|분기)보고서\s*\((20\d{2})\.(\d{2})\)', name)
    if not found or not isinstance(fiscal_month, int) or not 1 <= fiscal_month <= 12:
        return None
    kind, year, month = found.group(1), int(found.group(2)), int(found.group(3))
    if not 1 <= month <= 12:
        return None
    distance = (month - fiscal_month) % 12
    if distance % 3:
        return None
    quarter = distance // 3 or 4
    if (kind == '사업') != (quarter == 4) or (kind == '반기' and quarter != 2):
        return None
    fiscal_year = year + (month > fiscal_month)
    return {'year': fiscal_year, 'quarter': quarter, 'period': f'{fiscal_year}Q{quarter}',
            'periodEnd': f'{year}-{month:02d}-{calendar.monthrange(year, month)[1]}', 'fiscalMonth': fiscal_month}


def provenance(filing):
    return {'label': 'DART ' + filing['report_nm'], 'url': 'https://dart.fss.or.kr/dsaf001/main.do?rcpNo=' + filing['rcept_no'],
            'filingId': filing['rcept_no'], 'publishedAt': filing.get('rcept_dt')}


def profile_from_document(root, company, filing, as_of):
    parents = {child: parent for parent in root.iter() for child in parent}
    candidates = []
    for node in root.iter():
        if tag(node) not in {'TITLE', 'SUBTITLE'}:
            continue
        title = re.sub(r'^[\dIVXivx.\-()\s]+', '', text(node))
        if compact(title) not in {'사업의개요', '사업개요', '주요사업의내용', '주요사업내용'}:
            continue
        section = parents.get(node)
        active = False
        for paragraph in section.iter():
            if paragraph is node:
                active = True
                continue
            if not active:
                continue
            if tag(paragraph) in {'TITLE', 'SUBTITLE'}:
                break
            if tag(paragraph) not in {'P', 'PC'}:
                continue
            ancestor, in_table = paragraph, False
            while ancestor in parents and ancestor is not section:
                ancestor = parents[ancestor]
                in_table |= tag(ancestor) == 'TABLE'
            value = text(paragraph)
            if in_table or not 35 <= len(value) <= 3000 or not re.search(r'사업|제품|서비스|제조|생산|판매|공급|고객|수익|매출', value):
                continue
            if re.search(r'사업보고서.{0,30}(참조|참고)|기재를?\s*생략|작성지침', value):
                continue
            if value not in candidates:
                candidates.append(value)
    if not candidates:
        return None
    paragraphs = [v[:900] + ('…' if len(v) > 900 else '') for v in candidates[:5]]
    headline = re.split(r'(?<=[다요])\.\s+', paragraphs[0])[0]
    headline = headline[:85] + ('…' if len(headline) > 85 else '')
    model = next((v for v in paragraphs if re.search(r'매출|판매|수익|공급', v)), paragraphs[0])
    return {'headline': headline, 'summary': paragraphs[0], 'details': paragraphs[1:], 'businessModel': model,
            'businesses': [], 'checkedAt': as_of, 'sourceKind': 'dart_report_extract',
            'reportEnd': filing['period']['periodEnd'], 'sources': [provenance(filing)], 'note': '공시 사업 개요의 원문 발췌입니다.'}


def table_grid(table):
    rows = [r for r in table.iter() if tag(r) == 'TR']
    if len(rows) > 300:
        return []
    occupied, result = {}, []
    for ri, row in enumerate(rows):
        col = 0
        for cell in row:
            if tag(cell) not in {'TD', 'TH', 'TE'}:
                continue
            while (ri, col) in occupied:
                col += 1
            try:
                rs, cs = int(cell.get('ROWSPAN', cell.get('rowspan', 1))), int(cell.get('COLSPAN', cell.get('colspan', 1)))
            except ValueError:
                return []
            if not 1 <= rs <= 300 or not 1 <= cs <= 40 or col + cs > 40:
                return []
            for r in range(ri, ri + rs):
                for c in range(col, col + cs):
                    if (r, c) in occupied:
                        return []
                    occupied[r, c] = text(cell)
            col += cs
        width = max((c + 1 for r, c in occupied if r == ri), default=0)
        result.append([occupied.get((ri, c), '') for c in range(width)])
    width = max(map(len, result), default=0)
    return [r + [''] * (width - len(r)) for r in result]


def table_context(root):
    parents = {child: parent for parent in root.iter() for child in parent}
    previous, titles = [], []
    for node in root.iter():
        if tag(node) in {'TITLE', 'SUBTITLE'}:
            titles.append(text(node))
            previous = []
        elif tag(node) in {'P', 'PC', 'TU'}:
            previous.append(text(node))
        elif tag(node) == 'TABLE':
            ancestor, nested, ancestry = node, False, []
            while ancestor in parents:
                ancestor = parents[ancestor]
                nested |= tag(ancestor) == 'TABLE'
                ancestry += [text(c) for c in ancestor if tag(c) in {'TITLE', 'SUBTITLE'}]
            if not nested:
                yield node, ' '.join(ancestry[:5] + titles[-2:] + previous[-4:])[-2200:]
                caption = text(node)
                if len(caption) <= 220 and re.search(r'단위\s*[:：]', caption):
                    previous.append(caption)


def expected_totals(financials, period, basis):
    rows = [r for r in financials if r.get('basis') == basis and r.get('currency') == 'KRW' and r.get('status') == 'actual']
    quarters = {r['quarter']: r['revenue'] for r in rows if r.get('frequency') == 'quarterly' and r.get('year') == period['year'] and _finite(r.get('revenue'))}
    quarter = quarters.get(period['quarter'])
    ytd = sum(quarters[q] for q in range(1, period['quarter'] + 1)) if all(q in quarters for q in range(1, period['quarter'] + 1)) else None
    if period['quarter'] == 4:
        annual = [r for r in rows if r.get('frequency') == 'annual' and r.get('year') == period['year'] and _finite(r.get('revenue'))]
        if len(annual) == 1:
            ytd = annual[0]['revenue']
    return quarter, ytd


def close(a, b):
    return _finite(a) and _finite(b) and abs(a - b) <= max(1, abs(b) * .0005)


def extract_tables(root, filing, financials, expected_basis):
    candidates, saw_candidate = [], False
    period = filing['period']
    for table, context in table_context(root):
        grid = table_grid(table)
        if not grid:
            continue
        heading = ' '.join(' '.join(row) for row in grid[:4])
        scope = compact(context + ' ' + heading)
        if not re.search(r'제품|품목|사업부문|영업부문|부문별', scope) or not re.search(r'매출|수익', scope):
            continue
        saw_candidate = True
        if re.search(r'내부거래|부문간|내부매출|USD|달러|위안|백만엔', scope):
            continue
        units = set(re.findall(r'단위[:：]?(십억원|백만원|천원|억원|원)', scope))
        if len(units) != 1:
            continue
        unit = {'원': 1, '천원': 1000, '백만원': 1000000, '억원': 100000000, '십억원': 1000000000}[units.pop()]
        cfs = bool(re.search(r'연결기준|연결재무|연결매출|연결회사', scope))
        ofs = bool(re.search(r'별도기준|별도재무|개별재무|별도매출', scope))
        basis = 'CFS' if cfs and not ofs else 'OFS' if ofs and not cfs else None
        headers, first_data = [], None
        for ri, row in enumerate(grid):
            if ri and any(_number(v) is not None for v in row[1:]) and any(re.search(r'[가-힣A-Za-z]', v) for v in row[:2]) and not any(re.search(r'단위|당분기|당반기|당기|제\d+기|20\d{2}년', compact(v)) for v in row):
                first_data = ri
                break
            headers.append(row)
        if first_data is None:
            continue
        columns = [' '.join(row[c] for row in headers) for c in range(len(grid[0]))]
        label_cols = [i for i, v in enumerate(columns) if re.search(r'품목|제품|사업부문|부문|구분', v) and not re.search(r'20\d{2}|매출액|매출비', v)]
        if not label_cols:
            continue
        label_col = min(label_cols, key=lambda i: (0 if re.search(r'품목|제품명', columns[i]) else 1, i))
        ordinals = [int(n) for v in columns for n in re.findall(r'제\s*(\d+)\s*기', v)]
        current_columns = []
        for i, value in enumerate(columns):
            if i <= label_col or re.search(r'비중|비율|%', value):
                continue
            years = re.findall(r'(20\d{2})', value)
            ordinal = re.findall(r'제\s*(\d+)\s*기', value)
            current = period['periodEnd'][:4] in years or (not years and re.search(r'당기|당분기|당반기', value)) or (not years and ordinal and int(ordinal[0]) == max(ordinals))
            if current and not re.search(r'전기|전분기|전반기|전년', value):
                current_columns.append(i)
        for column in current_columns:
            values, totals, duplicates = {}, [], False
            for row in grid[first_data:]:
                label, amount = row[label_col].strip(), _number(row[column])
                if amount is None or not label:
                    continue
                if any(compact(v) in {'합계', '총계', '총합계', '전체', '계'} for v in row[:column]):
                    totals.append(amount * unit)
                    continue
                if any(compact(v) in {'소계', '부분합계'} for v in row[:column]):
                    continue
                if label in values:
                    duplicates = True
                values[label] = amount * unit
            if duplicates or not values or len(values) > 40 or any(v < 0 for v in values.values()) or len(set(totals)) > 1:
                continue
            total = sum(values.values())
            if total <= 0 or (totals and not close(total, totals[0])):
                continue
            q_total, y_total = expected_totals(financials, period, basis) if basis else (None, None)
            column_header = compact(columns[column])
            explicit_quarter = bool(re.search(r'3개월|삼개월', column_header))
            explicit_ytd = '누적' in column_header or re.search(r'[69]개월', column_header)
            quarter_match, ytd_match = close(total, q_total), close(total, y_total)
            kind = 'quarter' if quarter_match and (not explicit_ytd or period['quarter'] == 1) else ('annual' if period['quarter'] == 4 else 'ytd') if ytd_match and not explicit_quarter else 'unconfirmed'
            if basis != expected_basis:
                kind = 'unconfirmed'
            candidates.append({**period, 'periodType': kind, 'basis': basis, 'currency': 'KRW', 'dimension': '제품·사업부문별', 'totalRevenue': total,
                'segments': [{'name': k, 'revenue': v} for k, v in values.items()], 'sourceLabel': provenance(filing)['label'],
                'sourceUrl': provenance(filing)['url'], 'filingId': filing['rcept_no'], 'header': columns[column],
                'measure': 'externalRevenue' if kind != 'unconfirmed' else 'unverifiedRevenue'})
    unique = {}
    for row in candidates:
        unique[(row['periodType'], row['basis'], tuple((r['name'], r['revenue']) for r in row['segments']))] = row
    return list(unique.values()), saw_candidate


def choose_composition(candidates, previous, financials, period, basis, as_of):
    direct = [r for r in candidates if r['periodType'] == 'quarter']
    if len(direct) == 1:
        return {**direct[0], 'status': 'verified', 'checkedAt': as_of, 'note': '공시 항목 합계와 동일 분기 DART 매출을 대조했습니다.'}
    cumulative = [r for r in candidates if r['periodType'] in {'ytd', 'annual'}]
    if direct or len(cumulative) != 1 or period['quarter'] == 1:
        return None
    current = cumulative[0]
    prior = [r for r in previous if r['periodType'] in {'quarter', 'ytd'} and r['year'] == period['year'] and r['quarter'] == period['quarter'] - 1 and r['basis'] == basis]
    if len(prior) != 1 or (prior[0]['quarter'] != 1 and prior[0]['periodType'] != 'ytd'):
        return None
    before = {r['name']: r['revenue'] for r in prior[0]['segments']}
    if set(before) != {r['name'] for r in current['segments']}:
        return None
    segments = [{'name': r['name'], 'revenue': r['revenue'] - before[r['name']]} for r in current['segments']]
    total = sum(r['revenue'] for r in segments)
    expected, _ = expected_totals(financials, period, basis)
    if any(r['revenue'] < 0 for r in segments) or not close(total, expected):
        return None
    return {**current, 'periodType': 'quarter', 'segments': segments, 'totalRevenue': total,
        'status': 'verified', 'checkedAt': as_of, 'derived': True,
        'componentSources': [provenance_from_table(current), provenance_from_table(prior[0])],
        'note': '동일 항목의 당기 누적 − 직전 누적으로 계산하고 단독 분기 매출과 대조했습니다.'}


def provenance_from_table(row):
    return {'label': row['sourceLabel'], 'url': row['sourceUrl'], 'filingId': row['filingId']}
