import importlib.util
from pathlib import Path
import unittest

SPEC = importlib.util.spec_from_file_location("dart_bulk", Path(__file__).resolve().parents[1] / "scripts" / "import-dart-bulk.py")
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)

BASE = ["재무제표종류", "종목코드", "회사명", "시장구분", "업종", "업종명", "결산월", "결산기준일", "보고서종류", "통화", "항목코드", "항목명"]
ANNUAL_PL = BASE + ["", "당기", "", "", "전기", "전전기", ""]
ANNUAL_BS = BASE + ["당기", "전기", "전전기", ""]
Q3_PL = BASE + ["당기 3분기 3개월 ", "당기 3분기 누적 ", "전기 3분기 3개월 ", "전기 3분기 누적 ", "전기", "전전기"]
Q3_BS = BASE + ["당기 3분기말", "전기말", "전전기말", ""]
Q1_PL = BASE + ["당기 1분기 3개월", "당기 1분기 누적", "전기 1분기 3개월", "전기 1분기 누적", "전기", "전전기"]
Q2_PL = BASE + ["당기 반기 3개월", "당기 반기 누적", "전기 반기 3개월", "전기 반기 누적", "전기", "전전기"]


def row(account, values, *, name="", ticker="000001", kind="PL", end="2025-12-31", quarter=None, fiscal=12, basis="CFS", currency="KRW"):
    statement = ("손익계산서, 기능별 분류" if kind == "PL" else "재무상태표, 유동/비유동법") + (" - 연결" if basis == "CFS" else " - 별도")
    report = {None: "사업보고서", 1: "1분기보고서", 2: "반기보고서", 3: "3분기보고서"}[quarter]
    return [statement, f"[{ticker}]", "테스트기업", "유가증권시장상장법인", "264", "제조업", str(fiscal), end, report, currency, account, name] + list(map(str, values))


class DartBulkTests(unittest.TestCase):
    def importer(self, fiscal=12):
        return M.BulkImporter([{"ticker": "000001", "fiscalMonth": fiscal}], "2026-12-02")

    def ingest(self, importer, header, rows, *, component="PL", quarter=None, filename="test.zip"):
        importer.ingest_rows(header, rows, source_file=filename, component=component, expected_quarter=quarter)

    def records(self, importer):
        result = importer.finish()
        return {r["period"]: r for r in result["bundles"]["000001"]["financials"]}

    def test_missing_zero_negatives_remain_distinct(self):
        self.assertIsNone(M.number(""))
        self.assertIsNone(M.number("-"))
        self.assertEqual(M.number("0"), 0)
        self.assertEqual(M.number("(1,234)"), -1234)
        self.assertEqual(M.number("-1,234"), -1234)
        self.assertIsNone(M.number("NaN"))

    def test_annual_blank_columns_use_header_names(self):
        importer = self.importer()
        self.ingest(importer, ANNUAL_PL, [row("ifrs-full_Revenue", ["", 300, "", "", 200, 100])])
        records = self.records(importer)
        self.assertEqual([records[str(y)]["revenue"] for y in (2023, 2024, 2025)], [100, 200, 300])
        self.assertEqual(records["2023"]["source"]["reportEnd"], "2025-12-31")

    def test_quarter_never_uses_ytd_and_q4_subtracts_explicit_9m(self):
        importer = self.importer()
        self.ingest(importer, ANNUAL_PL, [row("ifrs-full_Revenue", ["", 300, "", "", 200, 100])], filename="annual.zip")
        self.ingest(importer, Q3_PL, [row("ifrs-full_Revenue", [42, 150, 31, 80, "", ""], end="2026-09-30", quarter=3)], quarter=3, filename="quarter.zip")
        self.ingest(importer, Q1_PL, [row("ifrs-full_Revenue", [50, 50, 20, 20, "", ""], end="2026-03-31", quarter=1)], quarter=1, filename="q1.zip")
        self.ingest(importer, Q2_PL, [row("ifrs-full_Revenue", [58, 108, 29, 49, "", ""], end="2026-06-30", quarter=2)], quarter=2, filename="q2.zip")
        records = self.records(importer)
        self.assertEqual(records["2026Q3"]["revenue"], 42)
        self.assertEqual(records["2025Q3"]["revenue"], 31)
        self.assertEqual(records["2025Q4"]["revenue"], 220)
        self.assertEqual(records["2025Q4"]["sourceFiles"], ["annual.zip", "q1.zip", "q2.zip", "quarter.zip"])
        self.assertEqual(records["2025Q4"]["derivation"], "annual_minus_nine_months")

    def test_q4_suppressed_when_comparative_quarters_do_not_reconcile(self):
        importer = self.importer()
        self.ingest(importer, ANNUAL_PL, [row("ifrs-full_Revenue", ["", 300, "", "", "", ""])])
        self.ingest(importer, Q1_PL, [row("ifrs-full_Revenue", [50, 50, 20, 20, "", ""], end="2026-03-31", quarter=1)], quarter=1)
        self.ingest(importer, Q2_PL, [row("ifrs-full_Revenue", [58, 108, 29, 49, "", ""], end="2026-06-30", quarter=2)], quarter=2)
        self.ingest(importer, Q3_PL, [row("ifrs-full_Revenue", [42, 150, 31, 60, "", ""], end="2026-09-30", quarter=3)], quarter=3)
        result = importer.finish()
        self.assertNotIn("2025Q4", {r["period"] for r in result["bundles"]["000001"]["financials"]})
        self.assertEqual(result["stats"]["incoherentDerivedQ4Metrics"], 1)

    def test_q4_not_derived_if_a_standalone_quarter_is_missing(self):
        importer = self.importer()
        self.ingest(importer, ANNUAL_PL, [row("ifrs-full_Revenue", ["", 300, "", "", "", ""])])
        self.ingest(importer, Q3_PL, [row("ifrs-full_Revenue", [42, 150, 31, 80, "", ""], end="2026-09-30", quarter=3)], quarter=3)
        result = importer.finish()
        self.assertNotIn("2025Q4", {r["period"] for r in result["bundles"]["000001"]["financials"]})
        self.assertEqual(result["stats"]["suppressedDerivedQ4Metrics"], 1)

    def test_balance_only_company_is_not_counted_as_flow_coverage(self):
        importer = self.importer()
        self.ingest(importer, ANNUAL_BS, [row("ifrs-full_CashAndCashEquivalents", [100, "", ""], kind="BS")], component="BS")
        stats = importer.finish()["stats"]
        self.assertEqual(stats["companiesWithFinancials"], 1)
        self.assertEqual(stats["companiesWithFlowFinancials"], 0)

    def test_financial_quarter_end_header_does_not_imply_three_months(self):
        importer = self.importer()
        self.ingest(importer, Q3_BS, [row("ifrs-full_Revenue", [150, 300, 200], end="2026-09-30", quarter=3)], quarter=3)
        result = importer.finish()
        self.assertEqual(result["stats"]["companiesWithFinancials"], 0)
        self.assertTrue(any("3개월" in note for note in result["bundles"]["000001"]["issues"]))

    def test_cfs_and_ofs_are_not_mixed_and_ofs_fallback_works(self):
        importer = self.importer()
        self.ingest(importer, ANNUAL_PL, [row("ifrs-full_Revenue", ["", 100, "", "", "", ""], basis="CFS"), row("ifrs-full_Revenue", ["", 900, "", "", "", ""], basis="OFS")])
        result = importer.finish()["bundles"]["000001"]
        self.assertEqual(result["basis"], "CFS")
        self.assertEqual(result["financials"][0]["revenue"], 100)
        fallback = self.importer()
        self.ingest(fallback, ANNUAL_PL, [row("ifrs-full_Revenue", ["", 900, "", "", "", ""], basis="OFS")])
        self.assertEqual(fallback.finish()["bundles"]["000001"]["basis"], "OFS")

    def test_newer_comparative_vintage_wins_as_a_statement(self):
        importer = self.importer()
        self.ingest(importer, ANNUAL_PL, [row("ifrs-full_Revenue", ["", 10, "", "", "", ""], end="2023-12-31"), row("dart_OperatingIncomeLoss", ["", 5, "", "", "", ""], end="2023-12-31")], filename="old.zip")
        self.ingest(importer, ANNUAL_PL, [row("ifrs-full_Revenue", ["", 300, "", "", 200, 30])], filename="new.zip")
        record = self.records(importer)["2023"]
        self.assertEqual(record["revenue"], 30)
        self.assertIsNone(record["operatingProfit"])
        self.assertEqual(record["sourceFiles"], ["new.zip"])

    def test_conflicting_latest_standard_accounts_null_not_old_fallback(self):
        importer = self.importer()
        self.ingest(importer, ANNUAL_PL, [row("ifrs-full_Revenue", ["", 10, "", "", "", ""], end="2023-12-31")], filename="old.zip")
        self.ingest(importer, ANNUAL_PL, [row("ifrs-full_Revenue", ["", 300, "", "", 200, 30]), row("ifrs-full_Revenue", ["", 300, "", "", 200, 31]), row("dart_OperatingIncomeLoss", ["", 3, "", "", 2, 1])], filename="new.zip")
        record = self.records(importer)["2023"]
        self.assertIsNone(record["revenue"])
        self.assertEqual(record["operatingProfit"], 1)
        self.assertIn("revenue", record["conflicts"])

    def test_known_other_account_not_relabelled_as_revenue(self):
        importer = self.importer()
        self.ingest(importer, ANNUAL_PL, [row("ifrs-full_GrossProfit", ["", 100, "", "", "", ""], name="영업수익")])
        record = self.records(importer)["2025"]
        self.assertIsNone(record["revenue"])
        self.assertEqual(record["grossProfit"], 100)

    def test_financial_sector_operating_profit_standard_id(self):
        importer = self.importer()
        self.ingest(importer, ANNUAL_BS, [row("ifrs-full_ProfitLossFromOperatingActivities", [8517711000000, 8045261000000, 6385021000000], name="영업이익")])
        record = self.records(importer)["2025"]
        self.assertEqual(record["operatingProfit"], 8517711000000)
        self.assertIsNone(record["revenue"])

    def test_foreign_currency_is_not_silently_converted(self):
        importer = self.importer()
        self.ingest(importer, ANNUAL_PL, [row("ifrs-full_Revenue", ["", 300, "", "", 200, 100], currency="USD")])
        result = importer.finish()
        self.assertEqual(result["stats"]["companiesWithFinancials"], 0)
        self.assertEqual(result["bundles"]["000001"]["financials"], [])

    def test_non_december_current_period_fiscal_year_end_and_no_guessed_comparatives(self):
        importer = self.importer(fiscal=3)
        self.ingest(importer, ANNUAL_PL, [row("ifrs-full_Revenue", ["", 300, "", "", 200, 100], end="2025-03-31", fiscal=3)])
        self.ingest(importer, Q1_PL, [row("ifrs-full_Revenue", [60, 60, 40, 40, "", ""], end="2026-06-30", quarter=1, fiscal=3)], quarter=1)
        records = self.records(importer)
        self.assertEqual(set(records), {"2025", "2027Q1"})
        self.assertEqual(records["2027Q1"]["periodEnd"], "2026-06-30")
        self.assertEqual(records["2027Q1"]["fiscalMonth"], 3)
        self.assertEqual(records["2027Q1"]["periodBasis"], "fiscal_year_end")

    def test_invalid_report_period_alignment_rejected(self):
        importer = self.importer()
        self.ingest(importer, Q1_PL, [row("ifrs-full_Revenue", [60, 60, 40, 40, "", ""], end="2026-06-30", quarter=1)], quarter=1)
        result = importer.finish()
        self.assertEqual(result["stats"]["companiesWithFinancials"], 0)
        self.assertEqual(result["stats"]["unalignedPeriodRows"], 1)

    def test_balance_comparatives_can_update_year_end_without_changing_pl(self):
        importer = self.importer()
        self.ingest(importer, ANNUAL_BS, [row("ifrs-full_CashAndCashEquivalents", [500, 400, 300], kind="BS")], component="BS", filename="annual-bs.zip")
        self.ingest(importer, ANNUAL_PL, [row("ifrs-full_Revenue", ["", 100, "", "", "", ""])], filename="annual-pl.zip")
        self.ingest(importer, Q3_BS, [row("ifrs-full_CashAndCashEquivalents", [700, 600, 400], kind="BS", end="2026-09-30", quarter=3)], component="BS", quarter=3, filename="quarter-bs.zip")
        record = self.records(importer)["2025"]
        self.assertEqual(record["cash"], 600)
        self.assertEqual(record["revenue"], 100)
        self.assertEqual(record["componentSources"]["BS"]["reportEnd"], "2026-09-30")
        self.assertEqual(record["componentSources"]["PL"]["reportEnd"], "2025-12-31")


if __name__ == "__main__":
    unittest.main()
