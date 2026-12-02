"""Import downloaded official DART bulk financial ZIP files (stdlib only).

Reads headers rather than fixed amount offsets. Keeps accounting bases separate,
selects one reporting vintage per statement component, and never converts a
missing, ambiguous, unsupported-currency or cumulative value into a quarter.
"""
from __future__ import annotations

import argparse
import calendar
from collections import Counter, defaultdict
import csv
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import io
import json
from pathlib import Path
import re
import shutil
from zipfile import ZipFile

SOURCE = {"label": "금융감독원 DART 재무정보 일괄다운로드", "url": "https://opendart.fss.or.kr/disclosureinfo/fnltt/dwld/main.do"}
PREFIX = ["재무제표종류", "종목코드", "회사명", "시장구분", "업종", "업종명", "결산월", "결산기준일", "보고서종류", "통화", "항목코드", "항목명"]
FLOWS = ("revenue", "grossProfit", "operatingProfit", "netIncome", "netIncomeParent")
STOCKS = ("cash", "liabilities", "equity")
METRICS = FLOWS + STOCKS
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
REPORTS = {"사업보고서": None, "1분기보고서": 1, "반기보고서": 2, "3분기보고서": 3}


def number(value: str):
    value = value.strip().replace(",", "").replace("−", "-")
    if value in {"", "-", "—", "–", "N/A", "null"}:
        return None
    if value.startswith("(") and value.endswith(")"):
        value = "-" + value[1:-1]
    try:
        result = Decimal(value)
        if not result.is_finite():
            return None
        return int(result) if result == result.to_integral_value() else float(result)
    except InvalidOperation:
        return None


def account_metric(account_id: str, account_name: str, component: str):
    allowed = FLOWS if component == "PL" else STOCKS
    for metric in allowed:
        if account_id in IDS[metric]:
            return metric, "id"
    # Never re-label a known, different standard account (e.g. GrossProfit named
    # 영업수익, a banking presentation) as total Revenue using its display label.
    if account_id.startswith(("ifrs", "dart_")) or "Abstract" in account_id:
        return None
    normalized_name = re.sub(r"\s+", "", account_name)
    normalized_name = re.sub(r"^[IVXⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ0-9]+[.)·．]", "", normalized_name)
    for metric in allowed:
        if normalized_name in NAMES[metric]:
            return metric, "name"
    return None


def financial_basis(statement: str):
    if re.search(r"-\s*연결", statement):
        return "CFS"
    if re.search(r"-\s*별도", statement):
        return "OFS"
    return None


def period_info(report_end: str, fiscal_month: int, quarter):
    end = date.fromisoformat(report_end)
    if fiscal_month not in range(1, 13):
        return None
    expected_month = fiscal_month if quarter is None else (fiscal_month + 3 * quarter - 1) % 12 + 1
    if end.month != expected_month or end.day != calendar.monthrange(end.year, end.month)[1]:
        return None
    # Non-December issuers use fiscal-year-ending labels, not calendar quarters.
    year = end.year + (1 if quarter is not None and end.month > fiscal_month else 0)
    return {"year": year, "quarter": quarter, "frequency": "annual" if quarter is None else "quarterly",
            "period": str(year) if quarter is None else f"{year}Q{quarter}", "periodEnd": end.isoformat(),
            "fiscalMonth": fiscal_month, "periodBasis": "fiscal_year_end"}


def columns_for(header: list[str], component: str, report_end: str, fiscal_month: int, quarter):
    current = period_info(report_end, fiscal_month, quarter)
    if current is None:
        return []
    indexes = {}
    for i, label in enumerate(header):
        label = label.strip()
        if label:
            if label in indexes:
                raise ValueError(f"Duplicate named column: {label}")
            indexes[label] = i
    out = []
    if quarter is None:
        for lag, label in enumerate(("당기", "전기", "전전기")):
            if lag and fiscal_month != 12:
                continue
            if label not in indexes:
                continue
            target_end = f"{date.fromisoformat(report_end).year-lag}-{fiscal_month:02d}-{calendar.monthrange(date.fromisoformat(report_end).year-lag, fiscal_month)[1]:02d}"
            target = period_info(target_end, fiscal_month, None)
            out.append((indexes[label], target, "value", lag > 0))
    elif component == "BS":
        label = {1: "당기 1분기말", 2: "당기 반기말", 3: "당기 3분기말"}[quarter]
        if label in indexes:
            out.append((indexes[label], current, "value", False))
        if fiscal_month == 12:
            for lag, label in ((1, "전기말"), (2, "전전기말")):
                if label in indexes:
                    target = period_info(f"{current['year']-lag}-12-31", 12, None)
                    out.append((indexes[label], target, "value", True))
    else:
        label = {1: "1분기", 2: "반기", 3: "3분기"}[quarter]
        for prefix, lag in (("당기", 0), ("전기", 1)):
            if lag and fiscal_month != 12:
                continue
            target = dict(current)
            if lag:
                end = date.fromisoformat(current["periodEnd"])
                target = period_info(f"{end.year-1}-{end.month:02d}-{calendar.monthrange(end.year-1,end.month)[1]:02d}", fiscal_month, quarter)
            for suffix, kind in (("3개월", "value"), ("누적", "cumulative")):
                column = f"{prefix} {label} {suffix}"
                if column in indexes:
                    out.append((indexes[column], target, kind, bool(lag)))
        # Financial-sector "당기 반기말" alone does not prove standalone vs YTD.
        # Keep these flow cells unavailable rather than guessing their duration.
    return out


class Candidate:
    def __init__(self, period: dict, component: str, report_end: str, basis: str):
        self.period = period
        self.component = component
        self.report_end = report_end
        self.basis = basis
        self.values = defaultdict(lambda: {"id": set(), "name": set()})
        self.files = set()
        self.comparative = False

    def add(self, metric, priority, kind, value, source_file, comparative):
        if value is not None:
            self.values[(kind, metric)][priority].add(value)
        self.files.add(source_file)
        self.comparative = self.comparative or comparative

    def resolved(self, kind="value"):
        result, conflicts = {}, []
        for metric in (FLOWS if self.component == "PL" else STOCKS):
            variants = self.values[(kind, metric)]
            values = variants["id"] or variants["name"]
            result[metric] = next(iter(values)) if len(values) == 1 else None
            if len(values) > 1:
                conflicts.append(metric)
        return result, conflicts

    def usable(self):
        return any(value is not None for value in self.resolved()[0].values())

    def provenance(self):
        return {"reportEnd": self.report_end, "sourceFiles": sorted(self.files), "comparative": self.comparative}


class BulkImporter:
    def __init__(self, companies: list[dict], as_of: str):
        self.companies = {company["ticker"]: company for company in companies}
        self.as_of = as_of
        self.candidates = {}
        self.notes = defaultdict(set)
        self.seen_bases = defaultdict(set)
        self.stats = Counter()
        self.source_files = []

    def ingest_rows(self, header, rows, *, source_file: str, component: str, expected_quarter):
        header = [value.strip() for value in header]
        if header[:12] != PREFIX:
            raise ValueError(f"Unrecognized DART header in {source_file}")
        column_cache = {}
        for row in rows:
            self.stats["rawRows"] += 1
            if len(row) < 12:
                if any(value.strip() for value in row):
                    raise ValueError(f"Truncated metadata row in {source_file}")
                continue
            ticker = row[1].strip().removeprefix("[").removesuffix("]")
            if ticker not in self.companies:
                continue
            self.stats["universeSourceRows"] += 1
            basis = financial_basis(row[0])
            if basis is None:
                self.notes[ticker].add("연결·별도 기준을 확인할 수 없는 행은 제외했습니다.")
                self.stats["unclassifiedBasisRows"] += 1
                continue
            self.seen_bases[ticker].add(basis)
            if row[9].strip() != "KRW":
                self.stats["unsupportedCurrencyRows"] += 1
                self.notes[ticker].add("KRW 이외 통화의 재무자료는 원화로 환산하거나 표시하지 않았습니다.")
                continue
            quarter = REPORTS.get(row[8].strip(), "unknown")
            if quarter == "unknown" or quarter != expected_quarter:
                raise ValueError(f"Report type mismatches archive in {source_file}")
            try:
                fiscal_month = int(row[6])
                report_end = date.fromisoformat(row[7].strip()).isoformat()
            except (ValueError, TypeError):
                self.stats["invalidPeriodRows"] += 1
                continue
            if report_end > self.as_of or period_info(report_end, fiscal_month, quarter) is None:
                self.stats["unalignedPeriodRows"] += 1
                self.notes[ticker].add("결산월과 보고서 종료일이 일치하지 않는 기간은 제외했습니다.")
                continue
            if fiscal_month != 12:
                self.notes[ticker].add("비12월 결산: 회계연도 종료 연도와 실제 기간말을 표시하며, 기간을 확인할 수 없는 전기 비교값은 제외했습니다.")
            identity = account_metric(row[10].strip(), row[11], component)
            if identity is None:
                continue
            key = (report_end, fiscal_month, quarter)
            if key not in column_cache:
                column_cache[key] = columns_for(header, component, report_end, fiscal_month, quarter)
            columns = column_cache[key]
            if not columns:
                self.stats["ambiguousQuarterFlowRows"] += 1
                self.notes[ticker].add("단독 3개월 금액이 구분되지 않는 금융업 분기 손익은 표시하지 않았습니다.")
                continue
            metric, priority = identity
            for index, period, kind, comparative in columns:
                # Trailing empty fields are sometimes omitted by DART's TSV writer.
                value = number(row[index]) if index < len(row) else None
                candidate_key = (ticker, basis, period["period"], component, report_end)
                candidate = self.candidates.setdefault(candidate_key, Candidate(period, component, report_end, basis))
                candidate.add(metric, priority, kind, value, source_file, comparative)

    def ingest_zip(self, path: Path):
        match = re.fullmatch(r"(\d{4})_([1-4])Q_(PL|BS)_(\d{14})\.zip", path.name)
        if not match:
            raise ValueError(f"Unrecognized official archive filename: {path.name}")
        _, report_quarter, component, generated = match.groups()
        quarter = None if report_quarter == "4" else int(report_quarter)
        raw = path.read_bytes()
        before = dict(self.stats)
        members = 0
        with ZipFile(io.BytesIO(raw)) as archive:
            for member in archive.infolist():
                if member.is_dir():
                    continue
                if member.file_size > 100_000_000:
                    raise ValueError("Unexpectedly large DART archive member")
                contents = archive.read(member).decode("cp949", errors="strict")
                rows = csv.reader(io.StringIO(contents), delimiter="\t")
                header = next(rows)
                self.ingest_rows(header, rows, source_file=path.name, component=component, expected_quarter=quarter)
                members += 1
        self.source_files.append({"name": path.name, "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw),
                                  "retrievedAt": datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat().replace("+00:00", "Z"),
                                  "fileGenerationTimestamp": generated, "members": members,
                                  "rawRows": self.stats["rawRows"] - before.get("rawRows", 0),
                                  "universeRows": self.stats["universeSourceRows"] - before.get("universeSourceRows", 0)})

    def finish(self):
        by_company = defaultdict(lambda: defaultdict(lambda: defaultdict(lambda: defaultdict(list))))
        for (ticker, basis, period, component, _), candidate in self.candidates.items():
            by_company[ticker][basis][period][component].append(candidate)
        bundles = {}
        record_counts = Counter()
        metric_coverage = Counter()
        missing = []
        for ticker, company in self.companies.items():
            bases = by_company[ticker]
            usable_bases = [basis for basis in ("CFS", "OFS") if any(candidate.usable() for components in bases[basis].values() for candidates in components.values() for candidate in candidates)]
            basis = usable_bases[0] if usable_bases else ("CFS" if "CFS" in self.seen_bases[ticker] else "OFS" if "OFS" in self.seen_bases[ticker] else None)
            if basis is None:
                missing.append(ticker)
                continue
            financials = []
            chosen = {}
            for period, components in bases[basis].items():
                selected = {}
                for component, candidates in components.items():
                    # Pick one reporting vintage for a statement component; do
                    # not backfill individual missing fields from older vintages.
                    if candidates:
                        selected[component] = max(candidates, key=lambda candidate: candidate.report_end)
                if not selected:
                    continue
                chosen[period] = selected
                anchor = selected.get("PL") or selected["BS"]
                record = {**anchor.period, "status": "actual", "basis": basis, "currency": "KRW", "asOf": self.as_of,
                          **dict.fromkeys(METRICS), "componentSources": {component: candidate.provenance() for component, candidate in selected.items()}}
                conflicts = []
                for candidate in selected.values():
                    values, clashes = candidate.resolved()
                    record.update(values)
                    conflicts.extend(clashes)
                files = sorted({filename for candidate in selected.values() for filename in candidate.files})
                record["reportEnd"] = max(candidate.report_end for candidate in selected.values())
                record["sourceFiles"] = files
                record["source"] = {**SOURCE, "reportEnd": record["reportEnd"], "sourceFiles": files}
                if conflicts:
                    record["conflicts"] = sorted(set(conflicts))
                    self.notes[ticker].add("동일 기준의 계정 금액이 충돌하는 지표는 빈 값으로 표시했습니다.")
                    self.stats["conflictingMetricPeriods"] += len(set(conflicts))
                if not any(record[metric] is not None for metric in METRICS):
                    continue
                financials.append(record)
            # Annual minus 9M uses explicitly cumulative flows. No BS subtraction.
            for annual in list(financials):
                if annual["quarter"] is not None or annual["fiscalMonth"] != 12:
                    continue
                year = annual["year"]
                third = chosen.get(f"{year}Q3", {}).get("PL")
                annual_pl = chosen.get(str(year), {}).get("PL")
                if third is None or annual_pl is None:
                    continue
                annual_values, _ = annual_pl.resolved()
                cumulative, clashes = third.resolved("cumulative")
                quarters = [chosen.get(f"{year}Q{quarter}", {}).get("PL") for quarter in (1, 2, 3)]
                quarter_values = [candidate.resolved()[0] if candidate else {} for candidate in quarters]
                values = dict.fromkeys(FLOWS)
                suppressed = {}
                for metric in FLOWS:
                    if annual_values[metric] is None or cumulative[metric] is None:
                        continue
                    standalone = [values_by_quarter.get(metric) for values_by_quarter in quarter_values]
                    if any(value is None for value in standalone):
                        suppressed[metric] = "missing_standalone_quarter"
                        continue
                    # Official values are full KRW amounts, not rounded chart
                    # labels: only a one-won arithmetic tolerance is allowed.
                    tolerance = 1
                    if abs(sum(standalone) - cumulative[metric]) > tolerance:
                        suppressed[metric] = "nine_months_do_not_reconcile"
                        continue
                    values[metric] = annual_values[metric] - cumulative[metric]
                if suppressed:
                    self.stats["suppressedDerivedQ4Metrics"] += len(suppressed)
                    self.stats["incoherentDerivedQ4Metrics"] += sum(reason == "nine_months_do_not_reconcile" for reason in suppressed.values())
                    self.notes[ticker].add("1~3분기 합계와 9개월 누적 금액이 일치하지 않거나 분기값이 없는 지표는 4분기 계산에서 제외했습니다.")
                if not any(value is not None for value in values.values()):
                    continue
                files = sorted(set(annual["sourceFiles"]) | {filename for candidate in quarters if candidate for filename in candidate.files})
                q4 = {**annual, "quarter": 4, "frequency": "quarterly", "period": f"{year}Q4", **values,
                      "derived": True, "derivation": "annual_minus_nine_months", "sourceFiles": files,
                      "derivationValidation": {"kind": "quarter_sum_vs_nine_months", "absoluteToleranceKRW": 1},
                      "suppressedDerivedMetrics": suppressed,
                      "componentSources": {**annual["componentSources"], "nineMonthsPL": third.provenance(),
                                           **{f"Q{quarter}PL": candidate.provenance() for quarter, candidate in enumerate(quarters, 1) if candidate}},
                      "reportEnd": max(annual["reportEnd"], third.report_end)}
                q4["source"] = {**SOURCE, "reportEnd": q4["reportEnd"], "sourceFiles": files, "derivation": "annual_minus_nine_months"}
                if clashes:
                    q4["conflicts"] = sorted(set(q4.get("conflicts", [])) | set(clashes))
                financials.append(q4)
            financials.sort(key=lambda record: (record["periodEnd"], record["frequency"] == "annual"))
            if not financials:
                missing.append(ticker)
                bundles[ticker] = {"basis": basis, "financials": [], "issues": sorted(self.notes[ticker])}
                continue
            if any(record.get("derived") for record in financials):
                self.notes[ticker].add("4분기 손익은 연간 실적에서 9개월 누적 실적을 차감했습니다. 재작성 비교 수치가 있으면 보고서 기준일을 함께 확인하세요.")
            for record in financials:
                record_counts[record["frequency"]] += 1
            for metric in METRICS:
                if any(record[metric] is not None for record in financials):
                    metric_coverage[metric] += 1
            bundles[ticker] = {"basis": basis, "financials": financials, "issues": sorted(self.notes[ticker])}
        covered = sum(bool(bundle["financials"]) for bundle in bundles.values())
        flow_covered = sum(any(record[metric] is not None for record in bundle["financials"] for metric in FLOWS) for bundle in bundles.values())
        latest_quarter = sum(any(record["period"] == "2026Q3" and record["fiscalMonth"] == 12 and record["revenue"] is not None for record in bundle["financials"]) for bundle in bundles.values())
        return {"schemaVersion": 1, "asOf": self.as_of, "source": SOURCE, "sourceFiles": self.source_files,
                "stats": {**dict(self.stats), "universeCount": len(self.companies), "companiesWithFinancials": covered,
                          "companiesWithoutFinancials": len(self.companies)-covered, "missingTickers": sorted(missing),
                          "companiesWithFlowFinancials": flow_covered, "companiesWithoutFlowFinancials": len(self.companies)-flow_covered,
                          "latest2026Q3RevenueCount": latest_quarter, "records": dict(record_counts),
                          "metricCompanyCoverage": dict(metric_coverage),
                          "basisCounts": dict(Counter(bundle["basis"] for bundle in bundles.values() if bundle["financials"]))},
                "bundles": bundles}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--universe", type=Path, default=Path("config/market-universe.json"))
    parser.add_argument("--output", type=Path, default=Path("config/market-financials.json"))
    parser.add_argument("--as-of", required=True)
    parser.add_argument("--raw-directory", type=Path, default=Path("data/raw/dart"))
    parser.add_argument("files", nargs="+", type=Path)
    args = parser.parse_args()
    date.fromisoformat(args.as_of)
    universe = json.loads(args.universe.read_text("utf-8"))
    importer = BulkImporter(universe["companies"], args.as_of)
    if len({path.name for path in args.files}) != len(args.files):
        raise ValueError("Duplicate source archive filename")
    for path in args.files:
        importer.ingest_zip(path)
        print(f"Read {path.name}", flush=True)
    result = importer.finish()
    if not result["stats"]["companiesWithFinancials"]:
        raise ValueError("No usable financials; prior output was not replaced")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.output.with_name(args.output.name + ".tmp")
    temporary.write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    temporary.replace(args.output)
    args.raw_directory.mkdir(parents=True, exist_ok=True)
    for path in args.files:
        destination = args.raw_directory / path.name
        if path.resolve() != destination.resolve():
            shutil.copy2(path, destination)
    print(json.dumps({"output": str(args.output), "stats": result["stats"]}, ensure_ascii=True))


if __name__ == "__main__":
    main()
