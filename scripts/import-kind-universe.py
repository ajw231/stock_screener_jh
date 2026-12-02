"""Import the official KIND HTML-based XLS export without external packages.

The export lists issuers, not every tradable share class. A complete import
requires the independent source row count observed on KIND's export/list page.
No network requests or generated company descriptions are made here.
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import date, datetime, timezone
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from urllib.parse import urlsplit


HEADERS = [
    "회사명", "시장구분", "종목코드", "업종", "주요제품", "상장일", "결산월",
    "대표자명", "홈페이지", "지역",
]
MARKETS = {"유가": "KOSPI", "유가증권": "KOSPI", "코스피": "KOSPI", "코스닥": "KOSDAQ", "코넥스": "KONEX"}
SOURCE_URL = "https://kind.krx.co.kr/corpgeneral/corpList.do?method=loadInitPage"


class KindTableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[str]] = []
        self.row: list[str] | None = None
        self.cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "tr":
            if self.row is not None:
                raise ValueError("Malformed KIND table: nested or unclosed row")
            self.row = []
        elif tag in {"td", "th"} and self.row is not None:
            if self.cell is not None:
                raise ValueError("Malformed KIND table: nested or unclosed cell")
            if any(key in {"colspan", "rowspan"} and value != "1" for key, value in attrs):
                raise ValueError("Unexpected merged cells in KIND export")
            self.cell = []
        elif tag == "br" and self.cell is not None:
            self.cell.append(" ")

    def handle_data(self, data: str) -> None:
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag in {"td", "th"} and self.cell is not None:
            assert self.row is not None
            self.row.append(" ".join("".join(self.cell).split()))
            self.cell = None
        elif tag == "tr" and self.row is not None:
            if self.cell is not None:
                raise ValueError("Malformed KIND table: unclosed cell")
            self.rows.append(self.row)
            self.row = None


def parse_export(raw: bytes) -> list[list[str]]:
    # KIND declares euc-kr; CP949 also covers the extended Korean characters.
    text = raw.decode("cp949", errors="strict")
    parser = KindTableParser()
    parser.feed(text)
    parser.close()
    if parser.row is not None or parser.cell is not None:
        raise ValueError("Truncated KIND export")
    if not parser.rows or parser.rows[0] != HEADERS:
        raise ValueError("KIND column schema differs from the verified export")
    rows = parser.rows[1:]
    if not rows or any(len(row) != len(HEADERS) for row in rows):
        raise ValueError("KIND export has empty or malformed rows")
    return rows


def import_universe(raw: bytes, *, as_of: str, retrieved_at: str, expected_source_count: int) -> dict:
    as_of_date = date.fromisoformat(as_of)
    retrieved = datetime.fromisoformat(retrieved_at.replace("Z", "+00:00"))
    if retrieved.tzinfo is None:
        raise ValueError("retrievedAt must include a timezone")
    if expected_source_count <= 0:
        raise ValueError("Expected source count must be a positive independently verified count")
    rows = parse_export(raw)
    if len(rows) != expected_source_count:
        raise ValueError(f"Incomplete KIND export: expected {expected_source_count}, received {len(rows)}")

    counts: Counter[str] = Counter()
    seen: set[str] = set()
    companies: list[dict] = []
    invalid_homepages = 0
    for index, row in enumerate(rows, start=2):
        name, raw_market, ticker, sector, products, listed_at, raw_month, _, homepage, region = row
        if raw_market not in MARKETS:
            raise ValueError(f"Unknown market in source row {index}: {raw_market}")
        market = MARKETS[raw_market]
        if not re.fullmatch(r"[0-9A-Z]{6}", ticker):
            raise ValueError(f"Invalid stock code in source row {index}: {ticker}")
        if ticker in seen:
            raise ValueError(f"Duplicate stock code in KIND export: {ticker}")
        seen.add(ticker)
        if not name:
            raise ValueError(f"Missing company name in source row {index}")
        if date.fromisoformat(listed_at) > as_of_date:
            raise ValueError(f"Listing date is after asOf for {ticker}")
        month_match = re.fullmatch(r"(0?[1-9]|1[0-2])월?", raw_month)
        if not month_match:
            raise ValueError(f"Invalid fiscal month for {ticker}: {raw_month}")
        fiscal_month = int(month_match.group(1))
        counts[market] += 1
        if market == "KONEX":
            continue
        safe_homepage = None
        if homepage:
            parsed = urlsplit(homepage)
            if parsed.scheme in {"http", "https"} and parsed.netloc:
                safe_homepage = homepage
            else:
                invalid_homepages += 1
        companies.append({
            "ticker": ticker, "name": name, "market": market,
            "sector": sector or None, "products": products or None,
            "listedAt": listed_at, "fiscalMonth": fiscal_month,
            "homepage": safe_homepage, "region": region or None,
            "basis": None, "corpCode": None,
        })

    if not counts["KOSPI"] or not counts["KOSDAQ"]:
        raise ValueError("Complete universe must contain both KOSPI and KOSDAQ")
    included_count = counts["KOSPI"] + counts["KOSDAQ"]
    if len(companies) + counts["KONEX"] != expected_source_count:
        raise ValueError("Market coverage count does not reconcile")
    return {
        "schemaVersion": 1,
        "asOf": as_of,
        "retrievedAt": retrieved.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        "source": {
            "label": "KRX KIND 상장법인목록", "url": SOURCE_URL,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "rowCount": len(rows), "expectedRowCount": expected_source_count,
        },
        "scope": "listed_companies",
        "complete": True,
        "expectedCount": included_count,
        "excludedCount": counts["KONEX"],
        "marketCounts": {"KOSPI": counts["KOSPI"], "KOSDAQ": counts["KOSDAQ"]},
        "invalidHomepageCount": invalid_homepages,
        "companies": sorted(companies, key=lambda company: company["ticker"]),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("config/market-universe.json"))
    parser.add_argument("--as-of", required=True, help="Source observation date, YYYY-MM-DD")
    parser.add_argument("--expected-source-count", type=int, required=True,
                        help="Independently observed KIND total, including KONEX")
    parser.add_argument("--retrieved-at", help="Download completion timestamp with timezone; defaults to file mtime")
    args = parser.parse_args()
    retrieved_at = args.retrieved_at or datetime.fromtimestamp(args.input.stat().st_mtime, timezone.utc).isoformat()
    universe = import_universe(args.input.read_bytes(), as_of=args.as_of,
                               retrieved_at=retrieved_at, expected_source_count=args.expected_source_count)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    # Validate completely before replacing the prior usable universe.
    temporary = args.output.with_name(args.output.name + ".tmp")
    temporary.write_text(json.dumps(universe, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(args.output)
    print(json.dumps({"output": str(args.output), "count": universe["expectedCount"],
                      "marketCounts": universe["marketCounts"], "excludedKONEX": universe["excludedCount"],
                      "sourceSha256": universe["source"]["sha256"],
                      "invalidHomepageCount": universe["invalidHomepageCount"]}, ensure_ascii=True))


if __name__ == "__main__":
    main()
