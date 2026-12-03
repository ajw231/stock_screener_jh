import copy
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from zipfile import ZipFile

SPEC = importlib.util.spec_from_file_location("refresh_dart", Path(__file__).resolve().parents[1] / "scripts" / "refresh_dart.py")
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)
KEY = "a" * 40
CORP = "00123456"
TICKER = "0175C0"
FILING = {None: "20260318000001", 1: "20260515000001", 2: "20260814000001", 3: "20261130000001"}


def corp_zip():
    data = io.BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr("CORPCODE.xml", f"<result><list><corp_code>{CORP}</corp_code><stock_code>{TICKER}</stock_code></list></result>")
    return data.getvalue()


def financial(quarter=3, *, year=2026, basis="CFS", filing=None, revenue=None, cumulative=None):
    filing = filing or FILING[quarter]
    common = {"corp_code": CORP, "bsns_year": str(year), "reprt_code": M.REPORT_CODES[quarter], "fs_div": basis, "rcept_no": filing, "currency": "KRW"}
    if revenue is None:
        revenue = {None: 1000, 1: 100, 2: 200, 3: 300}[quarter]
    if cumulative is None:
        cumulative = {None: 1000, 1: 100, 2: 300, 3: 600}[quarter]
    return {"status": "000", "list": [
        {**common, "sj_div": "IS", "account_id": "ifrs-full_Revenue", "thstrm_amount": str(revenue), "thstrm_add_amount": str(cumulative)},
        {**common, "sj_div": "IS", "account_id": "ifrs-full_ProfitLossFromOperatingActivities", "thstrm_amount": "10", "thstrm_add_amount": str({None: 40, 1: 10, 2: 20, 3: 30}[quarter])},
        {**common, "sj_div": "BS", "account_id": "ifrs-full_CashAndCashEquivalents", "thstrm_amount": "40"},
    ]}


def announcement(quarter=3, *, year=2026, filing=None):
    names = {None: "사업보고서", 1: "분기보고서", 2: "반기보고서", 3: "분기보고서"}
    month = 12 if quarter is None else quarter * 3
    return {"corp_code": CORP, "rcept_no": filing or FILING[quarter], "report_nm": f"[기재정정]{names[quarter]} ({year}.{month:02d})", "rcept_dt": "20261130"}


class Fake:
    def __init__(self, reports=None, filings=None):
        self.reports = reports if reports is not None else {quarter: financial(quarter) for quarter in (1, 2, 3)}
        self.filings = filings if filings is not None else [announcement()]
        self.calls = []

    def __call__(self, endpoint, params):
        self.calls.append((endpoint, dict(params)))
        if endpoint == "corpCode.xml":
            return corp_zip()
        if endpoint == "list.json":
            if not self.filings:
                return {"status": "013"}
            return {"status": "000", "total_page": 1, "total_count": len(self.filings), "list": self.filings}
        quarter = {value: key for key, value in M.REPORT_CODES.items()}[params["reprt_code"]]
        value = self.reports.get(quarter, {"status": "013"})
        if isinstance(value, Exception):
            raise value
        return copy.deepcopy(value)


class RefreshDartTests(unittest.TestCase):
    def test_time_budget_saves_completed_year_and_does_not_mark_unfetched_filings(self):
        elapsed = [0]
        ready_id = '20261129000002'
        fake = Fake(filings=[announcement(year=2025, filing=ready_id), announcement()])
        def fetch(endpoint, params):
            if endpoint != 'fnlttSinglAcntAll.json':
                return fake(endpoint, params)
            year = int(params['bsns_year'])
            self.assertEqual(year, 2025)
            quarter = {v: k for k, v in M.REPORT_CODES.items()}[params['reprt_code']]
            if quarter == 2:
                elapsed[0] = 6
            return financial(quarter, year=year, filing=ready_id)
        first = self.run_refresh(fetch, clock=lambda: elapsed[0], max_seconds=5,
            state={'cursor': '2026-11-29', 'processedFilings': []})
        self.assertEqual(first['status'], 'partial')
        self.assertEqual(first['nextState']['cursor'], '2026-11-29')
        self.assertIn(ready_id, first['nextState']['processedFilings'])
        self.assertNotIn(FILING[3], first['nextState']['processedFilings'])
        self.assertIn('budget_exhausted', first['errorCodes'])
        self.assertTrue(self.current()['bundles'][TICKER]['financials'])
        retry = self.run_refresh(Fake(), state=first['nextState'])
        self.assertEqual(retry['status'], 'ok')
        self.assertIn(FILING[3], retry['nextState']['processedFilings'])
    def test_time_budget_mid_year_keeps_previous_data_and_state(self):
        elapsed = [0]
        fake = Fake()
        def fetch(endpoint, params):
            raw = fake(endpoint, params)
            if endpoint == 'fnlttSinglAcntAll.json':
                elapsed[0] = 6
            return raw
        state = {'cursor': '2026-11-29', 'processedFilings': []}
        result = self.run_refresh(fetch, clock=lambda: elapsed[0], max_seconds=5, state=state)
        self.assertEqual(result['status'], 'failed')
        self.assertIn('budget_exhausted', result['errorCodes'])
        self.assertEqual(result['nextState'], state)
        self.assertEqual(self.current(), self.old)
    def test_pending_year_retains_old_data_but_saves_other_year_and_retries(self):
        ready_id = '20261129000002'
        pending_old = '20261128000001'
        pending_id = FILING[3]
        fake = Fake(filings=[announcement(year=2025, filing=ready_id), announcement(filing=pending_old), announcement()])
        def mixed(endpoint, params):
            if endpoint != 'fnlttSinglAcntAll.json':
                return fake(endpoint, params)
            if params['bsns_year'] == '2026':
                return {'status': '013'}
            quarter = {v: k for k, v in M.REPORT_CODES.items()}[params['reprt_code']]
            return financial(quarter, year=2025, filing=ready_id)
        result = self.run_refresh(mixed, state={'cursor': '2026-11-29', 'processedFilings': []})
        self.assertEqual(result['status'], 'partial')
        self.assertTrue(result['publishable'])
        self.assertEqual(result['nextState']['cursor'], '2026-11-29')
        self.assertIn(ready_id, result['nextState']['processedFilings'])
        self.assertNotIn(pending_id, result['nextState']['processedFilings'])
        self.assertNotIn(pending_old, result['nextState']['processedFilings'])
        saved = self.current()['bundles'][TICKER]['financials']
        self.assertTrue(saved)
        self.assertTrue(all(row['year'] == 2025 for row in saved))
        retry = self.run_refresh(Fake(filings=[announcement()]), state=result['nextState'])
        self.assertEqual(retry['status'], 'ok')
        self.assertIn(pending_id, retry['nextState']['processedFilings'])
        self.assertTrue(any(row['year'] == 2026 for row in self.current()['bundles'][TICKER]['financials']))
    def setUp(self):
        scratch = Path(__file__).resolve().parents[1] / "deliverables"
        scratch.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(prefix="dart-test-", dir=scratch)
        self.root = Path(self.temp.name)
        (self.root / "config").mkdir()
        self.universe = {"companies": [{"ticker": TICKER, "name": "기업", "fiscalMonth": 12}]}
        self.old = {"schemaVersion": 1, "asOf": "2026-11-01", "source": {"label": "기존", "url": "https://example.test"}, "sourceFiles": [{"file": "bulk.zip", "sha256": "digest"}], "stats": {}, "bundles": {TICKER: {"basis": "CFS", "financials": [], "issues": []}}}
        self.write_inputs()

    def tearDown(self):
        self.temp.cleanup()

    def write_inputs(self):
        (self.root / "config/market-universe.json").write_text(json.dumps(self.universe), encoding="utf8")
        (self.root / "config/market-financials.json").write_text(json.dumps(self.old), encoding="utf8")

    def run_refresh(self, fake=None, **kwargs):
        return M.refresh_dart(self.root, kwargs.pop("api_key", KEY), kwargs.pop("as_of", "2026-12-02"), fetcher=fake or Fake(), sleep=lambda _: None, **kwargs)

    def current(self):
        return json.loads((self.root / "config/market-financials.json").read_text("utf8"))

    def test_new_filing_updates_public_json_and_preserves_unrelated_history(self):
        untouched = {"period": "2024", "periodEnd": "2024-12-31", "year": 2024, "quarter": None, "basis": "CFS", "currency": "KRW", "fiscalMonth": 12, "frequency": "annual", "revenue": 9}
        self.old["bundles"][TICKER]["financials"] = [untouched]
        self.write_inputs()
        result = self.run_refresh()
        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["changed"])
        rows = {row["period"]: row for row in self.current()["bundles"][TICKER]["financials"]}
        self.assertEqual(rows["2026Q2"]["revenue"], 200)
        self.assertEqual(rows["2026Q2"]["cumulative"]["revenue"], 300)
        self.assertEqual(rows["2024"], untouched)
        self.assertEqual(self.current()["sourceFiles"], self.old["sourceFiles"])
        self.assertIn(FILING[3], result["nextState"]["processedFilings"])
        self.assertNotIn(KEY, json.dumps(self.current()))

    def test_no_new_filing_advances_cursor_without_rewriting_data_timestamp(self):
        before = (self.root / "config/market-financials.json").read_bytes()
        result = self.run_refresh(Fake(filings=[]))
        self.assertEqual(result["status"], "ok")
        self.assertFalse(result["changed"])
        self.assertEqual(result["nextCursor"], "2026-12-02")
        self.assertEqual((self.root / "config/market-financials.json").read_bytes(), before)

    def test_first_run_covers_time_since_bundled_data_not_only_recent_days(self):
        self.old["asOf"] = "2026-03-01"
        self.write_inputs()
        fake = Fake(filings=[])
        self.assertEqual(self.run_refresh(fake)["status"], "ok")
        first = next(params for endpoint, params in fake.calls if endpoint == "list.json")
        self.assertEqual(first["bgn_de"], "20260222")

    def test_already_processed_filing_does_not_refetch_financials(self):
        fake = Fake()
        result = self.run_refresh(fake, state={"cursor": "2026-12-01", "processedFilings": [FILING[3]]})
        self.assertFalse(result["changed"])
        self.assertFalse(any(endpoint == "fnlttSinglAcntAll.json" for endpoint, _ in fake.calls))

    def test_latest_revision_covers_older_ids_and_does_not_stall_next_run(self):
        previous = "20261129000001"
        fake = Fake(filings=[announcement(filing=previous), announcement()])
        first = self.run_refresh(fake)
        self.assertEqual(first["status"], "ok")
        self.assertIn(previous, first["nextState"]["processedFilings"])
        self.assertEqual(next(row for row in self.current()["bundles"][TICKER]["financials"] if row["period"] == "2026Q3")["filingId"], FILING[3])
        fake.calls.clear()
        second = self.run_refresh(fake, state={"cursor": "2026-12-01", "processedFilings": [FILING[3]]})
        self.assertEqual(second["status"], "ok")
        self.assertFalse(any(endpoint == "fnlttSinglAcntAll.json" for endpoint, _ in fake.calls))

    def test_multiple_list_pages_are_fetched_and_incomplete_pages_fail_closed(self):
        fake = Fake()
        unlisted = [{**announcement(filing=str(20261130010000 + i)), "corp_code": "88999999"} for i in range(100)]
        def pages(endpoint, params):
            if endpoint != "list.json":
                return fake(endpoint, params)
            page = int(params["page_no"])
            self.assertEqual(params["last_reprt_at"], "Y")
            self.assertEqual(params["pblntf_ty"], "A")
            return {"status": "000", "page_no": page, "total_page": 2, "total_count": 101, "list": unlisted if page == 1 else [announcement()]}
        result = self.run_refresh(pages)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["counts"]["announcements"], 101)
        self.write_inputs()
        def missing(endpoint, params):
            raw = pages(endpoint, params)
            if endpoint == "list.json" and params["page_no"] == "2":
                return {"status": "013"}
            return raw
        result = self.run_refresh(missing)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["errorCode"], "pagination")
        self.assertEqual(self.current(), self.old)

    def test_count_mismatch_and_duplicate_list_pages_do_not_advance_cursor(self):
        fake = Fake()
        for duplicate in (False, True):
            def invalid(endpoint, params):
                if endpoint != "list.json":
                    return fake(endpoint, params)
                return {"status": "000", "total_page": 2 if duplicate else 1, "total_count": 2, "list": [announcement()]}
            result = self.run_refresh(invalid, state={"cursor": "2026-11-29"})
            self.assertEqual(result["status"], "failed")
            self.assertEqual(result["errorCode"], "pagination")
            self.assertEqual(result["nextCursor"], "2026-11-29")
            self.assertEqual(self.current(), self.old)

    def test_triggered_report_013_keeps_entire_dataset_and_cursor(self):
        before = (self.root / "config/market-financials.json").read_bytes()
        state = {"cursor": "2026-11-29", "processedFilings": []}
        result = self.run_refresh(Fake(reports={}), state=state)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["errorCode"], "pending")
        self.assertEqual(result["nextState"], state)
        self.assertEqual((self.root / "config/market-financials.json").read_bytes(), before)

    def test_atomic_replace_failure_keeps_previous_file_and_removes_temporary(self):
        before = (self.root / "config/market-financials.json").read_bytes()
        with patch.object(M.os, "replace", side_effect=OSError("fixture disk failure " + KEY)):
            result = self.run_refresh()
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["errorCode"], "local")
        self.assertFalse(result["changed"])
        self.assertEqual((self.root / "config/market-financials.json").read_bytes(), before)
        self.assertFalse((self.root / "config/market-financials.json.tmp").exists())
        self.assertNotIn(KEY, json.dumps(result))

    def test_late_optional_report_failure_rolls_back_earlier_new_records(self):
        fake = Fake(reports={3: financial(), None: {"status": "020", "message": KEY}})
        result = self.run_refresh(fake)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(self.current(), self.old)
        self.assertNotIn(KEY, json.dumps(result))
        self.assertEqual(sum(endpoint == "fnlttSinglAcntAll.json" for endpoint, _ in fake.calls), 2)

    def test_network_failure_is_retried_three_times_and_redacted(self):
        calls = []
        def failing(endpoint, params):
            calls.append(endpoint)
            raise URLError("https://example.test?crtfc_key=" + KEY)
        result = self.run_refresh(failing)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(len(calls), 3)
        self.assertNotIn(KEY, json.dumps(result))
        self.assertEqual(self.current(), self.old)

    def test_transient_api_error_retries_then_recovers(self):
        fake = Fake(filings=[])
        count = [0]
        def flaky(endpoint, params):
            if endpoint == "list.json" and count[0] < 2:
                count[0] += 1
                return {"status": "800", "message": KEY}
            return fake(endpoint, params)
        self.assertEqual(self.run_refresh(flaky)["status"], "ok")
        self.assertEqual(count[0], 2)

    def test_schema_and_filing_vintage_mismatch_never_overwrite(self):
        for mutation, expected in ((lambda raw: raw["list"][0].update(bsns_year="2025"), "period"),
                                   (lambda raw: [row.update(rcept_no="20261129000001") for row in raw["list"]], "pending"),
                                   (lambda raw: raw["list"][0].pop("currency"), "currency_missing")):
            raw = financial()
            mutation(raw)
            result = self.run_refresh(Fake(reports={3: raw}))
            self.assertEqual(result["status"], "failed")
            self.assertEqual(result["errorCode"], expected)
            self.assertEqual(self.current(), self.old)

    def test_api_cannot_publish_a_financial_period_that_has_not_ended(self):
        with self.assertRaises(M.DartError):
            M.normalize_financials(financial(None), year=2026, quarter=None, basis="CFS", corp_code=CORP, as_of="2026-12-02")

    def test_non_december_and_foreign_currency_are_explicit_skips(self):
        self.universe["companies"][0]["fiscalMonth"] = 6
        self.write_inputs()
        fake = Fake()
        result = self.run_refresh(fake)
        self.assertEqual(result["counts"]["skippedNonDecember"], 1)
        self.assertTrue(result["issues"])
        self.assertFalse(any(endpoint == "fnlttSinglAcntAll.json" for endpoint, _ in fake.calls))
        self.universe["companies"][0]["fiscalMonth"] = 12
        self.write_inputs()
        raw = financial()
        for row in raw["list"]:
            row["currency"] = "USD"
        result = self.run_refresh(Fake(reports={3: raw}))
        self.assertEqual(result["counts"]["unsupportedCurrency"], 1)
        self.assertFalse(result["changed"])
        self.assertEqual(self.current(), self.old)

    def test_same_basis_retained_and_new_issuer_can_use_ofs(self):
        self.old["bundles"][TICKER]["basis"] = "OFS"
        self.write_inputs()
        fake = Fake(reports={quarter: financial(quarter, basis="OFS") for quarter in (1, 2, 3)})
        self.assertEqual(self.run_refresh(fake)["status"], "ok")
        self.assertTrue(all(params["fs_div"] == "OFS" for endpoint, params in fake.calls if endpoint == "fnlttSinglAcntAll.json"))
        self.old["bundles"] = {}
        self.write_inputs()
        def fallback(endpoint, params):
            if endpoint == "fnlttSinglAcntAll.json" and params["fs_div"] == "CFS":
                return {"status": "013"}
            return fake(endpoint, params)
        self.assertEqual(self.run_refresh(fallback)["status"], "ok")
        self.assertEqual(self.current()["bundles"][TICKER]["basis"], "OFS")

    def test_conflicting_standard_accounts_are_null_not_prior_values(self):
        raw = financial()
        raw["list"].append({**raw["list"][0], "thstrm_amount": "999"})
        record = M.normalize_financials(raw, year=2026, quarter=3, basis="CFS", corp_code=CORP, as_of="2026-12-02")
        old = {**record, "revenue": 123}
        merged = M._merge_period(old, record)
        self.assertIsNone(merged["revenue"])
        self.assertIn("revenue", merged["conflictingMetrics"])

    def test_explicit_blank_is_not_carried_over_and_nonnumeric_values_are_not_zero(self):
        raw = financial()
        old = M.normalize_financials(raw, year=2026, quarter=3, basis="CFS", corp_code=CORP, as_of="2026-12-01")
        raw["list"][0]["thstrm_amount"] = "-"
        new = M.normalize_financials(raw, year=2026, quarter=3, basis="CFS", corp_code=CORP, as_of="2026-12-02")
        self.assertIsNone(M._merge_period(old, new)["revenue"])
        for value in ("NaN", "Infinity", "garbage", "", None):
            self.assertIsNone(M._number(value))
        self.assertEqual(M._number("(1,000)"), -1000)

    def test_missing_account_carries_only_same_filing_and_same_period(self):
        raw = financial()
        old = M.normalize_financials(raw, year=2026, quarter=3, basis="CFS", corp_code=CORP, as_of="2026-12-01")
        raw["list"] = raw["list"][1:]
        new = M.normalize_financials(raw, year=2026, quarter=3, basis="CFS", corp_code=CORP, as_of="2026-12-02")
        self.assertEqual(M._merge_period(old, copy.deepcopy(new))["revenue"], 300)
        old["filingId"] = "20261128000001"
        self.assertIsNone(M._merge_period(old, copy.deepcopy(new))["revenue"])
        old["periodEnd"] = "2026-06-30"
        with self.assertRaises(M.DartError):
            M._merge_period(old, new)

    def test_q4_derivation_requires_all_quarters_reconciled_to_explicit_9m(self):
        rows = [M.normalize_financials(financial(quarter, year=2025), year=2025, quarter=quarter, basis="CFS", corp_code=CORP, as_of="2026-12-02") for quarter in REPORT_CODES]
        result, _ = M.derive_fourth_quarter(rows, 2025, "2026-12-02")
        q4 = next(row for row in result if row["period"] == "2025Q4")
        self.assertEqual(q4["revenue"], 400)
        self.assertEqual(q4["cash"], 40)
        self.assertEqual(q4["source"]["type"], "derived")
        self.assertEqual(len(q4["componentFilings"]), 4)
        self.assertNotIn("filingId", q4)
        self.assertEqual(rows[0]["source"]["type"], "dart-api")
        self.assertIn("observedAt", rows[0]["source"])
        rows[1]["revenue"] = 98
        result, suppressed = M.derive_fourth_quarter(rows, 2025, "2026-12-02")
        q4 = next(row for row in result if row["period"] == "2025Q4")
        self.assertIsNone(q4["revenue"])
        self.assertGreater(suppressed, 0)

    def test_report_names_use_explicit_fiscal_period_not_receipt_year(self):
        self.assertEqual(M.report_period("[첨부정정]사업보고서 (2025.12)"), (2025, None))
        self.assertEqual(M.report_period("분기보고서 (2026.09)"), (2026, 3))
        self.assertIsNone(M.report_period("분기보고서 (2026.12)"))
        self.assertIsNone(M.report_period("사업보고서 (2026.06)"))
        self.assertIsNone(M.report_period("감사보고서 (2026.12)"))

    def test_long_downtime_is_split_into_safe_api_date_windows(self):
        fake = Fake(filings=[])
        result = self.run_refresh(fake, state={"cursor": "2026-01-01"})
        self.assertEqual(result["status"], "ok")
        windows = [params for endpoint, params in fake.calls if endpoint == "list.json"]
        self.assertGreater(len(windows), 1)
        for params in windows:
            start = M.datetime.strptime(params["bgn_de"], "%Y%m%d").date()
            end = M.datetime.strptime(params["end_de"], "%Y%m%d").date()
            self.assertLessEqual((end - start).days, 79)

    def test_no_key_and_invalid_key_do_not_make_requests(self):
        fake = Fake()
        self.assertEqual(self.run_refresh(fake, api_key=None)["status"], "skipped")
        self.assertEqual(self.run_refresh(fake, api_key="invalid")["status"], "failed")
        self.assertEqual(fake.calls, [])

    def test_empty_or_duplicate_corporation_mapping_fails_closed(self):
        with self.assertRaises(M.DartError):
            M.corporation_map(b"not a zip")
        data = io.BytesIO()
        with ZipFile(data, "w") as archive:
            archive.writestr("CORPCODE.XML", f"<result><list><corp_code>{CORP}</corp_code><stock_code>{TICKER}</stock_code></list><list><corp_code>00999999</corp_code><stock_code>{TICKER}</stock_code></list></result>")
        with self.assertRaises(M.DartError):
            M.corporation_map(data.getvalue())


REPORT_CODES = M.REPORT_CODES

if __name__ == "__main__":
    unittest.main()
