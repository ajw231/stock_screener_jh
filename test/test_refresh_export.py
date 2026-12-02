"""Offline integration: provider payloads -> refresh -> isolated static export."""

from datetime import datetime, timezone
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile


PROJECT = Path(__file__).resolve().parents[1]
TICKER = "0175C0"
CORP = "00123456"
FILING = "20261202000123"
NOW = datetime(2026, 12, 2, 17, 17, tzinfo=timezone.utc)
STAMP = "2026-12-02T17:17:00Z"
SECRETS = {"DART_API_KEY": "D" * 40}
PRIVATE_MARKER = "offline-private-response-must-not-be-exported"


def load_module(name, filename):
    spec = importlib.util.spec_from_file_location(name, PROJECT / "scripts" / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MARKET = load_module("refresh_export_market", "refresh-market.py")
DART = load_module("refresh_export_dart", "refresh_dart.py")
NAVER = load_module("refresh_export_naver", "refresh_naver.py")


def json_write(file, value):
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def json_read(file):
    return json.loads(file.read_text(encoding="utf-8"))


def config_hashes():
    # Read-only: detect accidental writes to the actual project, including new files.
    return {
        str(file.relative_to(PROJECT)): hashlib.sha256(file.read_bytes()).hexdigest()
        for file in (PROJECT / "config").rglob("*") if file.is_file()
    }


class RefreshExportIntegrationTests(unittest.TestCase):
    def setUp(self):
        scratch = (PROJECT / "deliverables").resolve()
        scratch.mkdir(exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="refresh-export-", dir=scratch)
        self.root = Path(self.temporary.name).resolve()
        self.assertEqual(self.root.parent, scratch)
        self.assertTrue(self.root.name.startswith("refresh-export-"))
        self.addCleanup(self.temporary.cleanup)
        self.original_hashes = config_hashes()
        self.addCleanup(lambda: self.assertEqual(config_hashes(), self.original_hashes))

        # Copy only executable source/assets. The real 30 MB market data is never copied.
        for folder, suffixes in (("src", {".mjs"}), ("scripts", {".mjs"}),
                                 ("public", {".mjs", ".css", ".html"})):
            destination = self.root / folder
            destination.mkdir()
            for file in (PROJECT / folder).iterdir():
                if file.is_file() and file.suffix in suffixes:
                    shutil.copyfile(file, destination / file.name)

        company = {"ticker": TICKER, "name": "오프라인 검증기업", "market": "KOSDAQ",
                   "sector": "검증", "fiscalMonth": 12, "basis": "CFS"}
        json_write(self.root / "config/companies.json", [company])
        json_write(self.root / "config/company-details.json", {})
        json_write(self.root / "config/market-universe.json", {
            "schemaVersion": 1, "complete": True, "expectedCount": 1,
            "asOf": "2026-12-01", "scope": "offline_fixture", "companies": [company],
        })
        json_write(self.root / "config/market-financials.json", {
            "schemaVersion": 1, "asOf": "2026-12-01", "stats": {},
            "source": {"label": "Offline baseline", "url": "https://example.test/filing"},
            "bundles": {TICKER: {"basis": "CFS", "issues": [], "financials": [{
                "year": 2026, "quarter": 3, "period": "2026Q3", "periodEnd": "2026-09-30",
                "frequency": "quarterly", "basis": "CFS", "currency": "KRW", "fiscalMonth": 12,
                "revenue": 111_000_000, "operatingProfit": 7_000_000, "netIncome": 5_000_000,
            }, {
                "year": 2025, "quarter": None, "period": "2025", "periodEnd": "2025-12-31",
                "frequency": "annual", "status": "actual", "basis": "CFS", "currency": "KRW", "fiscalMonth": 12,
                "asOf": "2026-03-25", "revenue": 800_000_000, "operatingProfit": 80_000_000, "netIncome": 70_000_000,
            }]}},
        })
        json_write(self.root / "config/market-public.json", {"bundles": {TICKER: {"quote": {
            "price": 1000, "marketCap": 1_000_000_000, "asOf": "2026-12-01",
            "observedAt": "2026-12-01T07:00:00Z",
        }}}})
        json_write(self.root / "config/refresh-status.json", {
            "status": "not_configured", "lastSuccessfulAt": None, "sources": {},
        })
        # Deliberate private inputs must never be copied to the static bundle.
        (self.root / ".env").write_text("\n".join(f"{key}={value}" for key, value in SECRETS.items()), encoding="utf-8")
        json_write(self.root / "data/raw/private-response.json", {"private": PRIVATE_MARKER, **SECRETS})

    def export(self):
        node = shutil.which("node")
        self.assertIsNotNone(node, "Node.js 24+ is required for the refresh/export integration test")
        result = subprocess.run(
            [node, "scripts/export-preview.mjs", "--site"], cwd=self.root,
            env={**os.environ, **SECRETS}, capture_output=True, text=True,
            encoding="utf-8", timeout=30, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        html = (self.root / "dist/index.html").read_text(encoding="utf-8")
        payload = re.search(r'<script id="preview-data" type="application/json">(.*?)</script>', html, re.S)
        self.assertIsNotNone(payload, "Exporter must emit its lazy snapshot manifest")
        manifest = json.loads(payload.group(1))
        snapshot = json_read(self.root / "dist" / manifest["__files"][f"/api/snapshot/{TICKER}?mode=live"])
        return manifest, snapshot

    def test_real_collectors_flow_through_orchestrator_into_a_fresh_static_build(self):
        before_manifest, before_snapshot = self.export()
        self.assertEqual(before_snapshot["financials"][0]["revenue"], 111_000_000)
        self.assertEqual(before_snapshot["quote"]["price"], 1000)
        self.assertEqual(before_manifest["/api/status?mode=live"]["refresh"]["status"], "not_configured")
        dart_calls, public_calls = [], []

        def dart_fetch(endpoint, params):
            dart_calls.append(endpoint)
            self.assertEqual(params["crtfc_key"], SECRETS["DART_API_KEY"])
            if endpoint == "corpCode.xml":
                buffer = io.BytesIO()
                with ZipFile(buffer, "w") as archive:
                    archive.writestr("CORPCODE.xml", f"<result><list><corp_code>{CORP}</corp_code><stock_code>{TICKER}</stock_code></list></result>")
                return buffer.getvalue()
            if endpoint == "list.json":
                return {"status": "000", "total_page": 1, "total_count": 1, "list": [{
                    "corp_code": CORP, "rcept_no": FILING, "rcept_dt": "20261202",
                    "report_nm": "[기재정정]분기보고서 (2026.09)",
                }]}
            self.assertEqual(endpoint, "fnlttSinglAcntAll.json")
            if params["reprt_code"] != "11014":
                return {"status": "013"}
            common = {"corp_code": CORP, "bsns_year": "2026", "reprt_code": "11014",
                      "fs_div": "CFS", "rcept_no": FILING, "currency": "KRW", "sj_div": "IS"}
            return {"status": "000", "list": [
                {**common, "account_id": account, "thstrm_amount": str(amount), "thstrm_add_amount": str(amount * 3)}
                for account, amount in (("ifrs-full_Revenue", 300_000_000),
                                        ("dart_OperatingIncomeLoss", 30_000_000),
                                        ("ifrs-full_ProfitLoss", 24_000_000))
            ]}

        def public_fetch(url):
            public_calls.append(url)
            self.assertIn(TICKER, url)
            if '/finance/annual' in url:
                return {"itemCode": TICKER, "financeInfo": {"description": "IFRS 연결", "unit": "억원",
                    "trTitleList": [{"key": "202512", "title": "2025.12.", "isConsensus": "N"},
                        {"key": "202612", "title": "2026.12.", "isConsensus": "Y"},
                        {"key": "202712", "title": "2027.12.", "isConsensus": "Y"}],
                    "rowList": [{"title": title, "columns": {
                        "202512": {"value": actual}, "202612": {"value": next_year}, "202712": {"value": later}}}
                        for title, actual, next_year, later in [
                            ("매출액", "9", "12", "15"),
                            ("영업이익", "1", "2", "3"),
                            ("EPS(원)", "500", "999", "1200"),
                            ("BPS(원)", "5000", "5100", "5200")]]}}
            if url.endswith('/basic'):
                return {"itemCode": TICKER, "closePrice": "7,500",
                    "localTradedAt": "2026-12-02T15:30:00+09:00", "marketValue": "75억"}
            self.assertIn('fchart', url)
            return f'<protocol><chartdata symbol="{TICKER}"><item data="20260401|7000|7600|6900|7500|100"/><item data="20261202|7000|7600|6900|7500|100"/></chartdata></protocol>'

        def dart_refresh(root, key, as_of, *, state):
            self.assertEqual(Path(root), self.root)
            self.assertEqual(state["cursor"], "2026-12-01")
            return DART.refresh_dart(root, key, as_of, state=state, fetcher=dart_fetch, sleep=lambda _: None)

        def naver_refresh(root, as_of, *, state, limit):
            self.assertEqual(Path(root), self.root)
            self.assertEqual(as_of, "2026-12-03")
            self.assertEqual(state, {})
            return NAVER.refresh_naver(root, as_of, state=state, limit=limit,
                fetcher=public_fetch, sleep=lambda _: None, now=NOW)

        environment = {**SECRETS, "GITHUB_ACTIONS": "true", "AUTO_UPDATE_ENABLED": "true"}
        with patch.object(DART, "_transport", side_effect=AssertionError("Network is forbidden")), \
             patch.object(NAVER, "_fetch", side_effect=AssertionError("Network is forbidden")):
            status, code = MARKET.refresh_market(self.root, environment, dart_refresh=dart_refresh,
                                               naver_refresh=naver_refresh, now=NOW, limit=None)
        self.assertEqual(code, 0, status)
        self.assertEqual(status["status"], "ok")
        self.assertEqual(status["lastSuccessfulAt"], STAMP)
        self.assertEqual(status["execution"], "github_actions")
        self.assertTrue(status["schedule"]["enabled"])
        self.assertIn("fnlttSinglAcntAll.json", dart_calls)
        self.assertEqual(len(public_calls), 3)
        self.assertEqual(json_read(self.root / "config/refresh-state.json")["dart"], {
            "cursor": "2026-12-03", "processedFilings": [FILING],
        })
        financials = json_read(self.root / "config/market-financials.json")
        self.assertEqual(financials["asOf"], "2026-12-03")
        self.assertEqual(next(row for row in financials["bundles"][TICKER]["financials"] if row["period"] == '2026Q3')["revenue"], 300_000_000)
        public_bundle = json_read(self.root / "config/market-public.json")["bundles"][TICKER]
        self.assertEqual(public_bundle["quote"]["price"], 7500)
        self.assertEqual(public_bundle["financials"][0]["eps"], 500)
        self.assertEqual(json_read(self.root / "config/refresh-state.json")["naver"], {"offset": 0})
        self.assertEqual(json_read(self.root / "config/refresh-status.json"), status)

        # A separate Node process must load the changed config, not cached imports.
        manifest, snapshot = self.export()
        self.assertEqual(snapshot["company"]["ticker"], TICKER)
        quarter = next(row for row in snapshot["financials"] if row["period"] == '2026Q3')
        annual = next(row for row in snapshot["financials"] if row["period"] == '2025')
        self.assertEqual(quarter["revenue"], 300_000_000)
        self.assertEqual(quarter["operatingProfit"], 30_000_000)
        self.assertEqual(quarter["netIncome"], 24_000_000)
        self.assertEqual(quarter["opm"], 10)
        self.assertEqual(annual['revenue'], 800_000_000, 'Public annual data must not replace verified DART revenue')
        self.assertEqual(annual['eps'], 500)
        self.assertEqual(snapshot["quote"]["price"], 7500)
        self.assertEqual(snapshot["quote"]["marketCap"], 7_500_000_000)
        self.assertEqual(snapshot["quote"]["observedAt"], STAMP)
        self.assertEqual(snapshot["quote"]["asOf"], '2026-12-02')
        self.assertEqual(snapshot['valuation']['method'], 'annual_actual')
        self.assertEqual(snapshot['valuation']['per'], 15)
        self.assertEqual(snapshot['valuation']['year'], 2025)
        self.assertEqual(snapshot['perBand']['status'], 'ok')
        self.assertEqual(len(snapshot['perBand']['points']), 2)
        for point in snapshot['perBand']['points']:
            self.assertEqual(point['year'], 2025)
            self.assertEqual(point['eps'], 500, 'Forecast EPS must never become actual PER band EPS')
            self.assertEqual(point['values'], [2500, 5000, 7500, 10000, 12500])
        estimates = [row for row in snapshot['forecasts']['rows'] if row['status'] == 'estimate']
        self.assertEqual([row['year'] for row in estimates], [2026, 2027])
        self.assertEqual(estimates[0]['eps'], 999)
        self.assertEqual(snapshot["refresh"], status)
        screen = manifest["/api/screener?mode=live"]
        self.assertEqual(screen["rows"][0]["revenue"], 300_000_000)
        self.assertEqual(screen["rows"][0]["marketCap"], 7_500_000_000)
        self.assertEqual(screen["rows"][0]["quoteObservedAt"], STAMP)
        self.assertEqual(screen["rows"][0]["quoteAsOf"], '2026-12-02')
        self.assertEqual(screen['rows'][0]['per'], 15)
        self.assertEqual(screen['rows'][0]['valuationBasis'], 'annual_actual')
        self.assertEqual(screen["refresh"], status)
        public_status = manifest["/api/status?mode=live"]
        self.assertEqual(public_status["refresh"], status)
        self.assertFalse(public_status['dartConfigured'])
        self.assertFalse(public_status['liveConnectionVerified'])

        self.assertFalse((self.root / "dist/.env").exists())
        self.assertFalse((self.root / "dist/data/raw").exists())
        for file in (self.root / "dist").rglob("*"):
            if file.is_file():
                content = file.read_bytes()
                for secret in (*SECRETS.values(), PRIVATE_MARKER):
                    self.assertNotIn(secret.encode(), content, str(file.relative_to(self.root)))
        self.assertEqual(config_hashes(), self.original_hashes)


if __name__ == "__main__":
    unittest.main()
