"""Coverage and corruption checks for the official KIND file importer."""

import hashlib
import importlib.util
from pathlib import Path
import unittest


SPEC = importlib.util.spec_from_file_location(
    "kind_import", Path(__file__).resolve().parents[1] / "scripts" / "import-kind-universe.py"
)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def export(rows):
    headers = ["회사명", "시장구분", "종목코드", "업종", "주요제품", "상장일", "결산월", "대표자명", "홈페이지", "지역"]
    html = "<html><table><tr>" + "".join(f"<th>{value}</th>" for value in headers) + "</tr>"
    html += "".join("<tr>" + "".join(f"<td>{value}</td>" for value in row) + "</tr>" for row in rows)
    return (html + "</table></html>").encode("cp949")


class KindImportTests(unittest.TestCase):
    def setUp(self):
        self.rows = [
            ["가나다전자", "유가", "005930", "전자업", "반도체 &amp; 장비", "1975-06-11", "12월", "대표", "https://example.com", "경기도"],
            ["신규기업", "코스닥", "0175C0", "통신업", "기지국", "2026-11-30", "03월", "대표", "https://example.org", "서울"],
            ["별도시장", "코넥스", "0061P0", "제조업", "부품", "2026-11-27", "6월", "대표", "", "인천"],
        ]

    def load(self, raw=None, count=3):
        return MODULE.import_universe(raw or export(self.rows), as_of="2026-12-02",
                                      retrieved_at="2026-12-02T03:54:39+09:00",
                                      expected_source_count=count)

    def test_preserves_stock_codes_fiscal_months_and_provenance(self):
        raw = export(self.rows)
        result = self.load(raw)
        self.assertEqual(result["expectedCount"], 2)
        self.assertEqual(result["excludedCount"], 1)
        self.assertEqual(result["marketCounts"], {"KOSPI": 1, "KOSDAQ": 1})
        self.assertEqual([company["ticker"] for company in result["companies"]], ["005930", "0175C0"])
        self.assertEqual(result["companies"][1]["fiscalMonth"], 3)
        self.assertEqual(result["companies"][0]["products"], "반도체 & 장비")
        self.assertIsNone(result["companies"][0]["basis"])
        self.assertIsNone(result["companies"][0]["corpCode"])
        self.assertEqual(result["scope"], "listed_companies")
        self.assertTrue(result["complete"])
        self.assertEqual(result["source"]["sha256"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(result["retrievedAt"], "2026-12-01T18:54:39Z")

    def test_independent_count_required_for_complete_export(self):
        with self.assertRaisesRegex(ValueError, "Incomplete KIND"):
            self.load(count=4)

    def test_duplicate_code_rejected_even_for_excluded_market(self):
        self.rows[2][2] = "005930"
        with self.assertRaisesRegex(ValueError, "Duplicate stock code"):
            self.load()

    def test_invalid_code_rejected_without_guessing_or_padding(self):
        self.rows[0][2] = "5930"
        with self.assertRaisesRegex(ValueError, "Invalid stock code"):
            self.load()

    def test_missing_market_and_unknown_market_rejected(self):
        self.rows[1][1] = "유가"
        with self.assertRaisesRegex(ValueError, "both KOSPI and KOSDAQ"):
            self.load()
        self.rows[1][1] = "미확인시장"
        with self.assertRaisesRegex(ValueError, "Unknown market"):
            self.load()

    def test_schema_change_or_truncation_rejected(self):
        raw = export(self.rows)
        changed = raw.replace("주요제품".encode("cp949"), "주력제품".encode("cp949"))
        with self.assertRaisesRegex(ValueError, "column schema"):
            self.load(changed)
        with self.assertRaises(ValueError):
            self.load(raw[:raw.rfind(b"</tr>")])

    def test_invalid_date_month_and_unsafe_homepage(self):
        self.rows[1][5] = "2026-12-03"
        with self.assertRaisesRegex(ValueError, "after asOf"):
            self.load()
        self.rows[1][5] = "2026-11-30"
        self.rows[1][6] = "13월"
        with self.assertRaisesRegex(ValueError, "Invalid fiscal month"):
            self.load()
        self.rows[1][6] = "3월"
        self.rows[1][8] = "javascript:alert(1)"
        result = self.load()
        self.assertIsNone(result["companies"][1]["homepage"])
        self.assertEqual(result["invalidHomepageCount"], 1)


if __name__ == "__main__":
    unittest.main()
