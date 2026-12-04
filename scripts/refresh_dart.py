"""Incrementally refresh public DART financial JSON; stdlib only.

Official API contracts:
https://opendart.fss.or.kr/guide/detail.do?apiGrpCd=DS001&apiId=2019001
https://opendart.fss.or.kr/guide/detail.do?apiGrpCd=DS001&apiId=2019018
https://opendart.fss.or.kr/guide/detail.do?apiGrpCd=DS003&apiId=2019020

No secret or authenticated request URL is returned, persisted, or printed.
The caller persists nextState only after its own successful commit/deployment.
"""
from __future__ import annotations

import argparse
import calendar
from collections import Counter
import copy
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import io
import json
import os
from pathlib import Path
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET
from zipfile import BadZipFile, ZipFile

ORIGIN = "https://opendart.fss.or.kr/api/"
SOURCE = {"label": "금융감독원 DART 재무정보 API", "url": "https://opendart.fss.or.kr/"}
FLOWS = ("revenue", "grossProfit", "operatingProfit", "netIncome", "netIncomeParent")
STOCKS = ("cash", "liabilities", "equity")
METRICS = FLOWS + STOCKS
BASIC_EPS_IDS = {"ifrs-full_BasicEarningsLossPerShare", "ifrs_BasicEarningsLossPerShare"}
REPORT_CODES = {None: "11011", 1: "11013", 2: "11012", 3: "11014"}
IDS = {
    "revenue": {"ifrs-full_Revenue", "ifrs_Revenue"},
    "grossProfit": {"ifrs-full_GrossProfit", "ifrs_GrossProfit"},
    "operatingProfit": {"dart_OperatingIncomeLoss", "ifrs-full_ProfitLossFromOperatingActivities", "ifrs_ProfitLossFromOperatingActivities"},
    "netIncome": {"ifrs-full_ProfitLoss", "ifrs_ProfitLoss"},
    "netIncomeParent": {"ifrs-full_ProfitLossAttributableToOwnersOfParent", "ifrs_ProfitLossAttributableToOwnersOfParent"},
    "cash": {"ifrs-full_CashAndCashEquivalents", "ifrs_CashAndCashEquivalents"},
    "liabilities": {"ifrs-full_Liabilities", "ifrs_Liabilities"},
    "equity": {"ifrs-full_Equity", "ifrs_Equity"},
}
NAMES = {
    "revenue": {"매출액", "수익(매출액)", "영업수익"},
    "grossProfit": {"매출총이익", "매출총이익(손실)"},
    "operatingProfit": {"영업이익", "영업이익(손실)", "영업손익"},
    "netIncome": {"당기순이익", "당기순이익(손실)", "분기순이익", "분기순이익(손실)", "반기순이익", "반기순이익(손실)"},
    "netIncomeParent": {"지배기업의소유주에게귀속되는당기순이익(손실)", "지배기업소유주에게귀속되는당기순이익(손실)"},
    "cash": {"현금및현금성자산"}, "liabilities": {"부채총계"}, "equity": {"자본총계"},
}


class DartError(Exception):
    """Safe, application-authored messages only; provider messages are untrusted."""
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class UnsupportedCurrency(DartError):
    pass


def _finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and Decimal(str(value)).is_finite()


def _number(value):
    if value is None:
        return None
    text = str(value).strip().replace(",", "").replace("−", "-")
    if not text or text in {"-", "—", "N/A"}:
        return None
    if text.startswith("(") and text.endswith(")"):
        text = "-" + text[1:-1]
    try:
        amount = Decimal(text)
        if not amount.is_finite():
            return None
        return int(amount) if amount == amount.to_integral_value() else float(amount)
    except InvalidOperation:
        return None


def _transport(endpoint, params):
    request = Request(ORIGIN + endpoint + "?" + urlencode(params), headers={"User-Agent": "EquitySnapshot/1.0", "Accept": "application/json,application/zip,application/xml"})
    with urlopen(request, timeout=30) as response:
        body = response.read(100 * 1024 * 1024 + 1)
    if len(body) > 100 * 1024 * 1024:
        raise DartError("response_too_large", "DART 응답 크기가 허용 범위를 초과했습니다.")
    return body if endpoint in {"corpCode.xml", "document.xml"} else json.loads(body)


class DartClient:
    def __init__(self, api_key, fetcher=None, sleep=time.sleep, *, deadline=None, clock=time.monotonic):
        self.api_key, self.fetcher, self.sleep = api_key, fetcher or _transport, sleep
        self.deadline, self.clock = deadline, clock
        self.calls = 0

    def get(self, endpoint, **params):
        if endpoint not in {"corpCode.xml", "document.xml", "list.json", "fnlttSinglAcntAll.json"}:
            raise DartError("endpoint", "허용되지 않은 DART 조회입니다.")
        for attempt in range(3):
            self.sleep(0.25)
            if self.deadline is not None and self.clock() >= self.deadline:
                raise DartError('budget_exhausted', 'Collection time budget reached; resume on the next run.')
            self.calls += 1
            if self.calls % 25 == 0:
                print(f'DART: {self.calls} requests', flush=True)
            try:
                value = self.fetcher(endpoint, {**params, "crtfc_key": self.api_key})
            except HTTPError as exc:
                transient = exc.code == 429 or 500 <= exc.code < 600
                if transient and attempt < 2:
                    self.sleep(2 ** attempt)
                    continue
                raise DartError("http", "DART 서버 응답 오류로 갱신하지 못했습니다.") from None
            except (TimeoutError, URLError, ConnectionError, OSError):
                if attempt < 2:
                    self.sleep(2 ** attempt)
                    continue
                raise DartError("network", "DART 연결 실패 또는 시간 초과입니다.") from None
            except DartError:
                raise
            except Exception:
                raise DartError("response", "DART 응답을 읽지 못했습니다.") from None
            if endpoint in {"corpCode.xml", "document.xml"}:
                if not isinstance(value, bytes):
                    raise DartError("schema", "DART 기업 고유번호 파일 형식이 다릅니다.")
                if value.startswith(b"PK"):
                    return value
                try:
                    value = {"status": ET.fromstring(value).findtext("status")}
                except ET.ParseError:
                    raise DartError("schema", "DART 기업 고유번호 파일을 읽지 못했습니다.") from None
            if not isinstance(value, dict) or not isinstance(value.get("status"), str):
                raise DartError("schema", "DART 응답의 상태 필드가 없습니다.")
            status = value["status"]
            if status == "000":
                return value
            if status == "013":
                return None
            if status in {"800", "900"} and attempt < 2:
                self.sleep(2 ** attempt)
                continue
            safe = {"020": "DART 요청 한도를 초과했습니다. 다음 실행에서 재시도합니다.", "010": "DART 인증키가 유효하지 않습니다.", "011": "DART 인증키가 사용 중지 상태입니다.", "012": "DART 인증키의 허용 IP를 확인하세요.", "901": "DART 계정의 정보 제공 동의를 갱신해야 합니다."}
            raise DartError(status if re.fullmatch(r"\d{3}", status) else "status", safe.get(status, "DART API 오류로 갱신하지 못했습니다."))
        raise DartError("retry", "DART 재시도 한도를 초과했습니다.")


def corporation_map(payload):
    if not isinstance(payload, bytes):
        raise DartError("schema", "DART 기업 고유번호 파일이 없습니다.")
    try:
        with ZipFile(io.BytesIO(payload)) as archive:
            members = [info for info in archive.infolist() if info.filename.upper() == "CORPCODE.XML"]
            if len(members) != 1 or members[0].file_size > 100 * 1024 * 1024:
                raise DartError("schema", "DART 기업 고유번호 ZIP 구성이 다릅니다.")
            xml = archive.read(members[0])
        if b"<!DOCTYPE" in xml.upper() or b"<!ENTITY" in xml.upper():
            raise DartError("schema", "DART 기업 고유번호 XML 구성이 다릅니다.")
        result = {}
        for item in ET.fromstring(xml).findall("list"):
            ticker, code = (item.findtext("stock_code") or "").strip(), (item.findtext("corp_code") or "").strip()
            if not ticker:
                continue
            if not re.fullmatch(r"[0-9A-Z]{6}", ticker) or not re.fullmatch(r"\d{8}", code):
                raise DartError("schema", "DART 기업 고유번호 항목이 유효하지 않습니다.")
            if ticker in result and result[ticker] != code:
                raise DartError("schema", "DART 종목코드에 중복 고유번호가 있습니다.")
            result[ticker] = code
        if not result:
            raise DartError("schema", "DART 상장기업 고유번호가 비어 있습니다.")
        return result
    except (BadZipFile, ET.ParseError, KeyError, RuntimeError):
        raise DartError("schema", "DART 기업 고유번호 파일을 해석하지 못했습니다.") from None


def report_period(name):
    """Only explicit December fiscal-year periods; never infer year from receipt date."""
    match = re.search(r"(사업|반기|분기)보고서\s*\(\s*(20\d{2})\s*\.\s*(\d{2})\s*\)", str(name))
    if not match:
        return None
    kind, year, month = match.group(1), int(match.group(2)), int(match.group(3))
    quarter = {("사업", 12): None, ("반기", 6): 2, ("분기", 3): 1, ("분기", 9): 3}
    return (year, quarter[(kind, month)]) if (kind, month) in quarter else None


def _metric(row):
    component = row.get("sj_div")
    allowed = FLOWS if component in {"IS", "CIS"} else STOCKS if component == "BS" else ()
    account = str(row.get("account_id", ""))
    for metric in allowed:
        if account in IDS[metric]:
            return metric, "id"
    if account.startswith(("ifrs", "dart_")) or "Abstract" in account:
        return None
    name = re.sub(r"\s+", "", str(row.get("account_nm", "")))
    name = re.sub(r"^[IVXⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ0-9]+[.)·．]", "", name)
    for metric in allowed:
        if name in NAMES[metric]:
            return metric, "name"
    return None


def normalize_financials(raw, *, year, quarter, basis, corp_code, as_of, expected_filing=None, observed_at=None):
    rows = raw.get("list")
    if not isinstance(rows, list) or not rows or any(not isinstance(row, dict) for row in rows):
        raise DartError("schema", "DART 재무제표 계정 목록이 비어 있거나 형식이 다릅니다.")
    relevant = [row for row in rows if row.get("sj_div") in {"BS", "IS", "CIS"}]
    if not relevant:
        raise DartError("schema", "DART 응답에 손익계산서나 재무상태표가 없습니다.")
    currencies = {row.get("currency") for row in relevant}
    if None in currencies or "" in currencies:
        raise DartError("currency_missing", "DART 재무제표의 통화가 명시되지 않았습니다.")
    if currencies != {"KRW"}:
        raise UnsupportedCurrency("currency", "원화 이외 공시의 자동 갱신은 지원하지 않습니다.")
    filing_ids = {row.get("rcept_no") for row in relevant}
    if len(filing_ids) != 1 or not re.fullmatch(r"\d{14}", str(next(iter(filing_ids)))):
        raise DartError("filing", "DART 재무제표 접수번호가 일치하지 않습니다.")
    filing_id = next(iter(filing_ids))
    if expected_filing and filing_id != expected_filing:
        raise DartError("pending", "새 공시가 재무정보 API에 아직 반영되지 않았습니다.")
    for row in relevant:
        if str(row.get("bsns_year")) != str(year) or row.get("reprt_code") != REPORT_CODES[quarter] or row.get("corp_code") != corp_code:
            raise DartError("period", "DART 응답의 기업·사업연도·보고서 코드가 요청과 다릅니다.")
        if row.get("fs_div") not in (None, basis):
            raise DartError("basis", "DART 응답의 연결·별도 기준이 요청과 다릅니다.")
    month = 12 if quarter is None else quarter * 3
    period_end = date(year, month, calendar.monthrange(year, month)[1])
    if period_end > date.fromisoformat(as_of):
        raise DartError("period", "DART 응답의 회계기간이 조회 기준일 이후입니다.")
    observed_at = observed_at or datetime.now(timezone.utc).isoformat()
    source = {**SOURCE, "type": "dart-api", "url": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={filing_id}", "filingId": filing_id, "observedAt": observed_at}
    record = {"year": year, "quarter": quarter, "frequency": "annual" if quarter is None else "quarterly",
              "period": str(year) if quarter is None else f"{year}Q{quarter}",
              "periodEnd": period_end.isoformat(),
              "fiscalMonth": 12, "periodBasis": "fiscal_year_end", "status": "actual", "basis": basis,
              "currency": "KRW", "provider": "DART", "asOf": as_of, "filingId": filing_id, "observedAt": observed_at,
              "source": source, "metricSources": {}, "cumulative": {}, "conflictingMetrics": []}
    candidates = {metric: {"id": [], "name": []} for metric in METRICS}
    for row in relevant:
        match = _metric(row)
        if match:
            metric, priority = match
            candidates[metric][priority].append(row)
    present = []
    for metric in METRICS:
        selected = candidates[metric]["id"] or candidates[metric]["name"]
        if selected:
            present.append(metric)
        for field, target in (("thstrm_amount", record), ("thstrm_add_amount", record["cumulative"])):
            if target is record["cumulative"] and metric not in FLOWS:
                continue
            values = {_number(row.get(field)) for row in selected} - {None}
            target[metric] = next(iter(values)) if len(values) == 1 else None
            if len(values) > 1:
                record["conflictingMetrics"].append(metric if target is record else f"cumulative.{metric}")
        if _finite(record[metric]):
            record["metricSources"][metric] = source
    if not present:
        raise DartError("schema", "DART 응답에서 지원하는 재무 계정을 찾지 못했습니다.")
    # Per-share amounts are not additive flow metrics. Read only annual basic
    # ordinary-share EPS; never derive Q4 EPS by subtracting cumulative EPS.
    if quarter is None:
        eps_rows = [row for row in relevant if row.get("sj_div") in {"IS", "CIS"}
                    and row.get("account_id") in BASIC_EPS_IDS
                    and "우선" not in str(row.get("account_nm", ""))]
        eps_values = {_number(row.get("thstrm_amount")) for row in eps_rows} - {None}
        record["eps"] = next(iter(eps_values)) if len(eps_values) == 1 else None
        record["epsKind"] = "basic"
        record["epsShareBasis"] = "reported_weighted_average"
        record["epsSource"] = source
        if len(eps_values) > 1:
            record["conflictingMetrics"].append("eps")
    record["presentMetrics"] = present
    return record


def _merge_period(old, new):
    if not old:
        return new
    if any(old.get(key) != new.get(key) for key in ("basis", "currency", "period", "periodEnd", "fiscalMonth")):
        # Do not overwrite historical fiscal-year changes with inferred dates.
        raise DartError("period", "기존 공시와 자동 수집 자료의 회계기간·기준이 다릅니다.")
    if old.get("filingId") == new.get("filingId"):
        for metric in METRICS:
            if metric not in new["presentMetrics"] and _finite(old.get(metric)):
                new[metric] = old[metric]
                new["metricSources"][metric] = old.get("metricSources", {}).get(metric, old.get("source"))
                new.setdefault("retainedMetrics", []).append(metric)
    return new


def derive_fourth_quarter(records, year, as_of):
    lookup = {row["period"]: row for row in records}
    annual = lookup.get(str(year))
    third = lookup.get(f"{year}Q3")
    existing = lookup.get(f"{year}Q4")
    if not annual:
        return records, 0
    # A changed input invalidates an old derived result even when new inputs are incomplete.
    result = [row for row in records if row["period"] != f"{year}Q4"]
    if existing and not existing.get("derived"):
        result.append(existing)
        return result, 0
    if not third:
        return result, 0
    quarters = [lookup.get(f"{year}Q{quarter}") for quarter in (1, 2, 3)]
    consistent = annual.get("currency") == "KRW" and annual.get("fiscalMonth") == 12 and all(row and row.get("basis") == annual.get("basis") and row.get("currency") == "KRW" and row.get("fiscalMonth") == 12 for row in quarters)
    component_filings = sorted({item["filingId"] for item in [annual, *quarters] if item and item.get("filingId")})
    row = {**annual, "quarter": 4, "frequency": "quarterly", "period": f"{year}Q4", "derived": True,
           "derivation": "annual_minus_nine_months", "asOf": as_of,
           "source": {**SOURCE, "type": "derived", "derivation": "annual_minus_nine_months", "filingIds": component_filings, "observedAt": annual.get("observedAt")},
           "componentFilings": component_filings, "componentSources": [item["source"] for item in [annual, *quarters] if item and item.get("source")],
           "metricSources": {}, "cumulative": {}, "conflictingMetrics": [], "presentMetrics": list(METRICS)}
    for inherited in ("filingId", "retainedMetrics", "sourceFiles", "eps", "epsKind", "epsShareBasis", "epsSource"):
        row.pop(inherited, None)
    suppressed = 0
    for metric in FLOWS:
        cumulative = third.get("cumulative", {}).get(metric)
        values = [item.get(metric) if item else None for item in quarters]
        valid = consistent and _finite(annual.get(metric)) and _finite(cumulative) and all(_finite(value) for value in values)
        if valid and abs(sum(values) - cumulative) <= 1:
            row[metric] = annual[metric] - cumulative
            row["metricSources"][metric] = row["source"]
        else:
            row[metric] = None
            suppressed += 1
    for metric in STOCKS:
        if _finite(row.get(metric)):
            row["metricSources"][metric] = annual.get("metricSources", {}).get(metric, annual.get("source"))
    if any(_finite(row.get(metric)) for metric in METRICS):
        result.append(row)
    return result, suppressed


def _date_windows(begin, end):
    while begin <= end:
        stop = min(end, begin + timedelta(days=79))
        yield begin, stop
        begin = stop + timedelta(days=1)


def _announcements(client, begin, end):
    found = {}
    for first, last in _date_windows(begin, end):
        page, expected_pages, expected_total = 1, None, None
        window_ids = set()
        while True:
            raw = client.get("list.json", bgn_de=first.strftime("%Y%m%d"), end_de=last.strftime("%Y%m%d"),
                             pblntf_ty="A", last_reprt_at="Y", page_no=str(page), page_count="100", sort="date", sort_mth="asc")
            if raw is None:
                if page != 1:
                    raise DartError("pagination", "DART 공시 목록의 중간 페이지가 비어 있습니다.")
                break
            try:
                pages, total = int(raw["total_page"]), int(raw["total_count"])
            except (KeyError, TypeError, ValueError):
                raise DartError("pagination", "DART 공시 목록의 페이지 정보가 다릅니다.") from None
            rows = raw.get("list")
            if pages < 1 or pages > 10000 or total < 1 or not isinstance(rows, list) or not rows:
                raise DartError("pagination", "DART 공시 목록이 불완전합니다.")
            if expected_pages is not None and (expected_pages != pages or expected_total != total):
                raise DartError("pagination", "조회 중 DART 공시 목록이 변경되어 다음 실행에서 재시도합니다.")
            if raw.get("page_no") is not None and str(raw["page_no"]) != str(page):
                raise DartError("pagination", "DART 공시 목록의 페이지 순서가 다릅니다.")
            expected_pages, expected_total = pages, total
            for row in rows:
                if not isinstance(row, dict) or not re.fullmatch(r"\d{14}", str(row.get("rcept_no", ""))) or not re.fullmatch(r"\d{8}", str(row.get("corp_code", ""))):
                    raise DartError("schema", "DART 공시 목록의 기업·접수번호가 유효하지 않습니다.")
                if row["rcept_no"] in window_ids:
                    raise DartError("pagination", "DART 공시 목록에 중복 페이지가 있습니다.")
                window_ids.add(row["rcept_no"])
                found[row["rcept_no"]] = row
            if page == pages:
                if len(window_ids) != total:
                    raise DartError("pagination", "DART 공시 목록의 전체 건수와 수집 건수가 다릅니다.")
                break
            page += 1
    return list(found.values())


def refresh_dart(root, api_key, as_of, *, fetcher=None, state=None, sleep=time.sleep, max_seconds=300, clock=time.monotonic):
    """Atomically save validated issuer-years, retaining pending issuer-years.

    fetcher(endpoint, params) -> dict for JSON, bytes for corpCode.xml ZIP.
    state: {cursor: ISO date, processedFilings: [14-digit receipt IDs]}.
    Pending filings keep the cursor back for retry. Other failures remain atomic.
    """
    root, state = Path(root), copy.deepcopy(state or {})
    observed_at = datetime.now(timezone.utc).isoformat()
    counts, issues = Counter(), []
    base = {"changed": False, "nextCursor": state.get("cursor"), "nextState": state, "observedAt": observed_at}
    if not api_key:
        return {**base, "status": "skipped", "counts": {}, "issues": ["DART_API_KEY가 없어 기존 실적을 유지합니다."]}
    if not re.fullmatch(r"[A-Za-z0-9]{40}", api_key):
        return {**base, "status": "failed", "counts": {}, "issues": ["DART_API_KEY 형식을 확인하세요. 인증키는 40자리입니다."]}
    client = DartClient(api_key, fetcher=fetcher, sleep=sleep, deadline=clock() + max(0, max_seconds), clock=clock)
    try:
        today = date.fromisoformat(as_of)
        financial_file = root / "config" / "market-financials.json"
        original = json.loads(financial_file.read_text("utf8"))
        cursor_text = state.get("cursor") or original.get("asOf")
        cursor = date.fromisoformat(cursor_text) if cursor_text else today - timedelta(days=7)
        if cursor > today or cursor < date(2015, 1, 1):
            raise DartError("cursor", "DART 갱신 기준일이 유효하지 않습니다.")
        begin = max(date(2015, 1, 1), cursor - timedelta(days=7))
        universe = json.loads((root / "config" / "market-universe.json").read_text("utf8"))
        companies = {item["ticker"]: item for item in universe["companies"]}
        if not companies or not isinstance(original.get("bundles"), dict):
            raise DartError("input", "기존 종목·재무자료 구성이 유효하지 않습니다.")
        mapping = corporation_map(client.get("corpCode.xml"))
        reverse = {mapping[ticker]: ticker for ticker in companies if ticker in mapping}
        counts["unmappedCompanies"] = len(companies) - len(reverse)
        announcements = _announcements(client, begin, today)
        counts["announcements"] = len(announcements)
        processed = {value for value in state.get("processedFilings", []) if re.fullmatch(r"\d{14}", str(value))}
        selected = {}
        group_ids = {}
        accepted = set()
        for filing in sorted(announcements, key=lambda value: value["rcept_no"]):
            filing_id, ticker = filing["rcept_no"], reverse.get(filing["corp_code"])
            if ticker is None:
                continue
            if companies[ticker].get("fiscalMonth") != 12:
                counts["skippedNonDecember"] += 1
                accepted.add(filing_id)
                continue
            period = report_period(filing.get("report_nm"))
            if not period:
                counts["skippedReportType"] += 1
                accepted.add(filing_id)
                continue
            year, quarter = period
            if year < 2015 or year > today.year:
                raise DartError("period", "DART 공시의 사업연도가 유효하지 않습니다.")
            selected.setdefault((ticker, year), {})[quarter] = filing
            group_ids.setdefault((ticker, year), set()).add(filing_id)
            # Older revisions in the same response are covered by its latest revision.
            # Commit these IDs only if the entire collection run succeeds.
            accepted.add(filing_id)
        updated = copy.deepcopy(original)
        groups = sorted(selected.items())
        for group_index, ((ticker, year), triggers) in enumerate(groups):
            triggers = {quarter: filing for quarter, filing in triggers.items() if filing["rcept_no"] not in processed}
            if not triggers:
                continue
            bundle = copy.deepcopy(updated["bundles"].get(ticker) or {"financials": [], "issues": []})
            basis = bundle.get("basis") if bundle.get("basis") in {"CFS", "OFS"} else None
            fetched = {}
            # Resolve the accounting basis with an actual triggered report first.
            first_quarter = next(iter(triggers))
            order = [first_quarter] + [quarter for quarter in REPORT_CODES if quarter != first_quarter]
            unsupported = False
            pending = False
            try:
                for quarter in order:
                    expected = triggers.get(quarter, {}).get("rcept_no")
                    candidates = [basis] if basis else ["CFS", "OFS"]
                    raw = None
                    for candidate in candidates:
                        raw = client.get("fnlttSinglAcntAll.json", corp_code=mapping[ticker], bsns_year=str(year), reprt_code=REPORT_CODES[quarter], fs_div=candidate)
                        counts["requestedReports"] += 1
                        if raw is not None:
                            basis = candidate
                            break
                    if raw is None:
                        counts["noDataReports"] += 1
                        if expected:
                            pending = True
                            break
                        continue
                    try:
                        fetched[quarter] = normalize_financials(raw, year=year, quarter=quarter, basis=basis, corp_code=mapping[ticker], as_of=as_of, expected_filing=expected, observed_at=observed_at)
                    except UnsupportedCurrency:
                        counts["unsupportedCurrency"] += 1
                        unsupported = True
                        break
                    except DartError as exc:
                        if exc.code != "pending":
                            raise
                        pending = True
                        break
            except DartError as exc:
                if exc.code != 'budget_exhausted':
                    raise
                for deferred_key, _ in groups[group_index:]:
                    accepted.difference_update(group_ids[deferred_key])
                counts['deferredIssuerYears'] = len(groups) - group_index
                break
            if pending:
                counts["pendingIssuerYears"] += 1
                accepted.difference_update(group_ids[(ticker, year)])
                continue
            if unsupported:
                accepted.update(item["rcept_no"] for item in triggers.values())
                continue
            rows = {row["period"]: row for row in bundle["financials"]}
            for record in fetched.values():
                rows[record["period"]] = _merge_period(rows.get(record["period"]), record)
            records, suppressed = derive_fourth_quarter(list(rows.values()), year, as_of)
            bundle.update({"basis": basis, "financials": sorted(records, key=lambda row: (row["periodEnd"], row["frequency"], row["period"])), "checkedAt": as_of, "automaticUpdatedAt": observed_at})
            if suppressed:
                counts["suppressedQ4Metrics"] += suppressed
                note = "자동 수집: 단독 1–3분기 합계와 누적 수치가 일치하지 않거나 누락된 4분기 지표는 표시하지 않습니다."
                bundle["issues"] = sorted(set(bundle.get("issues", []) + [note]))
            conflicts = sum(len(row["conflictingMetrics"]) for row in fetched.values())
            if conflicts:
                counts["conflictingMetrics"] += conflicts
                bundle["issues"] = sorted(set(bundle.get("issues", []) + ["자동 수집: 중복 계정 수치가 충돌하는 지표는 비워 두었습니다."]))
            updated["bundles"][ticker] = bundle
            counts["updatedCompanies"] += 1
            counts["updatedPeriods"] += len(fetched)
            accepted.update(item["rcept_no"] for item in triggers.values())
        changed = bool(counts["updatedCompanies"])
        incomplete = bool(counts["pendingIssuerYears"] or counts["deferredIssuerYears"])
        error_codes = (["pending"] if counts["pendingIssuerYears"] else []) + (["budget_exhausted"] if counts["deferredIssuerYears"] else [])
        if counts["deferredIssuerYears"] and not changed:
            return {**base, "status": "failed", "errorCodes": error_codes, "counts": {**dict(counts), "apiCalls": client.calls}}
        if counts["pendingIssuerYears"] and not changed:
            return {**base, "status": "failed", "errorCode": "pending", "counts": {**dict(counts), "apiCalls": client.calls}}
        if counts["skippedNonDecember"]:
            issues.append("비12월 결산 기업은 자동 수집 대상에서 제외하고 기존 실적을 유지했습니다.")
        if counts["unsupportedCurrency"]:
            issues.append("외화 공시는 자동 변환하지 않고 기존 실적을 유지했습니다.")
        next_cursor = cursor.isoformat() if incomplete else as_of
        cutoff = (date.fromisoformat(next_cursor) - timedelta(days=100)).strftime("%Y%m%d")
        next_state = {"cursor": next_cursor, "processedFilings": sorted(value for value in processed | accepted if value[:8] >= cutoff)}
        if changed:
            updated.setdefault("bulkSource", copy.deepcopy(original.get("source")))
            updated["source"] = {"label": "금융감독원 DART 공시 실적 · 일괄자료 및 API", "url": SOURCE["url"]}
            updated["asOf"] = as_of
            updated["automaticRefresh"] = {"source": SOURCE, "observedAt": observed_at, "asOf": as_of, "counts": dict(counts), "scope": "December-year-end KRW issuers in registered universe"}
            bundles = updated["bundles"]
            missing = [ticker for ticker in companies if not bundles.get(ticker, {}).get("financials")]
            with_flows = sum(any(_finite(row.get(metric)) for row in bundle.get("financials", []) for metric in FLOWS) for bundle in bundles.values())
            updated.setdefault("stats", {}).update({
                "universeCount": len(companies), "companiesWithFinancials": len(companies) - len(missing),
                "companiesWithoutFinancials": len(missing), "missingTickers": sorted(missing),
                "companiesWithFlowFinancials": with_flows, "companiesWithoutFlowFinancials": len(companies) - with_flows,
                "metricCompanyCoverage": {metric: sum(any(_finite(row.get(metric)) for row in bundle.get("financials", [])) for bundle in bundles.values()) for metric in METRICS},
                "basisCounts": dict(Counter(bundle["basis"] for bundle in bundles.values() if bundle.get("financials"))),
                "records": dict(Counter(row["frequency"] for bundle in bundles.values() for row in bundle.get("financials", [])))})
            for key in list(updated["stats"]):
                match = re.fullmatch(r"latest(20\d{2}Q[1-4])RevenueCount", key)
                if match:
                    updated["stats"][key] = sum(any(row.get("period") == match.group(1) and _finite(row.get("revenue")) for row in bundle.get("financials", [])) for bundle in bundles.values())
            temporary = financial_file.with_suffix(".json.tmp")
            try:
                temporary.write_text(json.dumps(updated, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n", encoding="utf8")
                os.replace(temporary, financial_file)
            finally:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass
        return {**base, "status": "partial" if incomplete else "ok", "publishable": True, "errorCodes": error_codes, "changed": changed, "nextCursor": next_cursor, "nextState": next_state, "counts": {**dict(counts), "apiCalls": client.calls}, "issues": issues}
    except DartError as exc:
        return {**base, "status": "failed", "counts": {**dict(counts), "apiCalls": client.calls}, "errorCode": exc.code, "issues": [str(exc)]}
    except Exception:
        return {**base, "status": "failed", "counts": {**dict(counts), "apiCalls": client.calls}, "errorCode": "local", "issues": ["DART 갱신 파일 처리에 실패했습니다. 기존 자료를 유지합니다."]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--as-of", default=datetime.now(timezone(timedelta(hours=9))).date().isoformat())
    args = parser.parse_args()
    result = refresh_dart(args.root, os.environ.get("DART_API_KEY"), args.as_of)
    print(json.dumps(result, ensure_ascii=False))
    raise SystemExit(1 if result["status"] == "failed" else 0)
