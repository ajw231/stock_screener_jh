"""Offline contract tests: dates, market-cap units, coverage and secret safety."""

from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlparse


SPEC = importlib.util.spec_from_file_location(
    "refresh_kis", Path(__file__).resolve().parents[1] / "scripts" / "refresh_kis.py"
)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)

KEY = "private-app-key-never-output"
SECRET = "private-app-secret-never-output"
TOKEN = "private-access-token-never-output"
NOW = datetime(2026, 12, 5, 3, 4, 5, tzinfo=timezone.utc)  # Saturday


def price(**changes):
    # KIS's real field names: current KRW price, listed shares, cap in KRW 1e8.
    output = {"stck_prpr": "75,000", "lstn_stcn": "5969782550", "hts_avls": "4477336"}
    output.update(changes)
    return {"rt_cd": "0", "msg_cd": "MCA00000", "msg1": "정상처리 되었습니다.", "output": output}


class FakeProvider:
    def __init__(self, rows=None, token_response=None):
        self.rows = rows or {}
        self.token_response = token_response or {"access_token": TOKEN, "token_type": "Bearer", "expires_in": 86400}
        self.calls = []

    def __call__(self, url, *, method, headers, body):
        self.calls.append({"url": url, "method": method, "headers": headers, "body": body})
        if url == MODULE.TOKEN_URL:
            response = self.token_response
        else:
            ticker = parse_qs(urlparse(url).query)["FID_INPUT_ISCD"][0]
            response = self.rows.get(ticker, price())
            if isinstance(response, list):
                response = response.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


class RefreshKisTests(unittest.TestCase):
    def setUp(self):
        scratch = Path(__file__).resolve().parents[1] / "deliverables"
        scratch.mkdir(exist_ok=True)
        self.directory = tempfile.TemporaryDirectory(prefix="kis-", dir=scratch)
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        (self.root / "config").mkdir()
        self.destination = self.root / "config" / "market-quotes.json"
        self.sleeps = []
        self.make_universe(["005930", "0175C0"])

    def make_universe(self, tickers):
        self.tickers = tickers
        document = {
            "schemaVersion": 1, "complete": True, "expectedCount": len(tickers),
            "companies": [{"ticker": ticker, "market": "KOSPI" if i % 2 == 0 else "KOSDAQ"} for i, ticker in enumerate(tickers)],
        }
        (self.root / "config" / "market-universe.json").write_text(json.dumps(document), encoding="utf-8")

    def refresh(self, provider=None, **kwargs):
        return MODULE.refresh_kis(self.root, KEY, SECRET, "2026-12-05", provider or FakeProvider(),
                                  sleep=self.sleeps.append, now=NOW, **kwargs)

    def read(self):
        return json.loads(self.destination.read_text(encoding="utf-8"))

    def seed(self, **extra):
        quote = {
            "price": 74000, "marketCap": 441763900000000, "asOf": None,
            "marketCapAsOf": None, "observedAt": "2026-12-04T07:00:00Z",
            "dateKind": "observed_at", "provider": "KIS", "status": "observed_snapshot",
        }
        quote.update(extra)
        self.destination.write_text(json.dumps({"quotes": {"005930": quote}}), encoding="utf-8")
        return self.destination.read_bytes()

    def assert_no_secrets(self, value):
        encoded = json.dumps(value)
        for secret in (KEY, SECRET, TOKEN):
            self.assertNotIn(secret, encoded)

    def test_entire_universe_with_one_token_and_alphanumeric_tickers(self):
        provider = FakeProvider()
        result = self.refresh(provider)
        self.assertEqual(result["status"], "complete")
        self.assertTrue(result["publishable"])
        self.assertEqual(result["updatedCount"], 2)
        self.assertEqual([call["method"] for call in provider.calls], ["POST", "GET", "GET"])
        self.assertEqual(provider.calls[0]["body"], {"grant_type": "client_credentials", "appkey": KEY, "appsecret": SECRET})
        for call in provider.calls[1:]:
            self.assertTrue(call["url"].startswith(MODULE.QUOTE_URL + "?"))
            self.assertEqual(call["headers"]["authorization"], "Bearer " + TOKEN)
            self.assertEqual(call["headers"]["tr_id"], "FHKST01010100")
            self.assertEqual(parse_qs(urlparse(call["url"]).query)["FID_COND_MRKT_DIV_CODE"], ["J"])
        self.assertEqual(set(self.read()["quotes"]), set(self.tickers))
        self.assertEqual(self.sleeps, [0.25, 0.25])
        self.assert_no_secrets(result)
        self.assert_no_secrets(self.read())

    def test_weekend_receipt_is_not_a_fabricated_trading_day(self):
        self.refresh()
        output = self.read()
        self.assertIsNone(output["asOf"])
        self.assertEqual(output["observedDate"], "2026-12-05")
        self.assertEqual(output["retrievedAt"], "2026-12-05T03:04:05Z")
        quote = output["quotes"]["005930"]
        self.assertIsNone(quote["asOf"])
        self.assertIsNone(quote["marketCapAsOf"])
        self.assertEqual(quote["dateKind"], "observed_at")
        self.assertEqual(quote["observedAt"], "2026-12-05T03:04:05Z")
        self.assertNotIn("per", quote)

    def test_cap_scaled_by_100_million_and_checked_against_shares(self):
        self.refresh()
        quote = self.read()["quotes"]["005930"]
        self.assertEqual(quote["price"], 75000)
        self.assertEqual(quote["marketCap"], 447733600000000)
        self.assertEqual(quote["sharesOutstanding"], 5969782550)
        self.assertEqual(quote["issues"], [])

    def test_bad_cap_units_or_shares_never_publish_as_verified_market_cap(self):
        for overrides in ({"hts_avls": "447733600000000"}, {"lstn_stcn": ""}, {"lstn_stcn": "10.5"}, {"hts_avls": "NaN"}):
            with self.subTest(overrides=overrides):
                quote = MODULE._quote(price(**overrides), "2026-12-05T03:04:05Z")
                self.assertIsNone(quote["marketCap"])
                self.assertEqual(quote["issues"], ["market_cap_unverified"])
        prior = self.seed()
        result = self.refresh(FakeProvider({ticker: price(hts_avls="1") for ticker in self.tickers}))
        self.assertFalse(result["publishable"])
        self.assertEqual(result["missingMarketCapCount"], 2)
        self.assertEqual(self.destination.read_bytes(), prior)

    def test_zero_price_suspension_retains_old_date_in_small_partial_batch(self):
        self.make_universe(["005930"] + [f"{index:06d}" for index in range(1, 20)])
        self.seed(rawSecret=SECRET, untrustedBody={"token": TOKEN})
        result = self.refresh(FakeProvider({"005930": price(stck_prpr="0")}))
        self.assertEqual(result["status"], "partial")
        self.assertTrue(result["publishable"])
        self.assertEqual(result["updatedCount"], 19)
        self.assertEqual(result["retainedCount"], 1)
        self.assertEqual(result["failedCount"], 1)
        output = self.read()
        self.assertEqual(output["quotes"]["005930"]["price"], 74000)
        self.assertEqual(output["quotes"]["005930"]["observedAt"], "2026-12-04T07:00:00Z")
        self.assertEqual(output["stats"]["failedTickers"], ["005930"])
        self.assert_no_secrets(output)

    def test_unavailable_prices_over_threshold_keep_prior_file_byte_for_byte(self):
        prior = self.seed()
        result = self.refresh(FakeProvider({"005930": price(stck_prpr="0")}))
        self.assertEqual(result["status"], "failed")
        self.assertFalse(result["publishable"])
        self.assertEqual(self.destination.read_bytes(), prior)

    def test_invalid_prices_are_never_zero_or_nan_snapshots(self):
        for value in ("", "0", "-1", "NaN", "Infinity", None, True, {}, "1e999"):
            with self.subTest(value=value):
                with self.assertRaisesRegex(MODULE._Failure, "invalid_price"):
                    MODULE._quote(price(stck_prpr=value), "2026-12-05T03:04:05Z")

    def test_transient_quote_network_error_retries_without_reissuing_token(self):
        provider = FakeProvider({"005930": [URLError(SECRET), HTTPError(MODULE.QUOTE_URL, 503, TOKEN, {}, None), price()]})
        result = self.refresh(provider)
        self.assertTrue(result["publishable"])
        self.assertEqual(len(provider.calls), 5)
        self.assertEqual(sum(call["method"] == "POST" for call in provider.calls), 1)
        self.assertIn(1, self.sleeps)
        self.assertIn(2, self.sleeps)
        self.assert_no_secrets(result)

    def test_retry_is_bounded_and_raw_exception_never_reaches_results(self):
        prior = self.seed()
        provider = FakeProvider({"005930": [RuntimeError(KEY + SECRET + TOKEN)] * 3})
        result = self.refresh(provider)
        self.assertEqual(len(provider.calls), 5)
        self.assertFalse(result["publishable"])
        self.assertEqual(self.destination.read_bytes(), prior)
        self.assert_no_secrets(result)

    def test_http_auth_or_rate_error_stops_before_next_ticker(self):
        for code in (401, 403, 429):
            with self.subTest(code=code):
                prior = self.seed()
                provider = FakeProvider({"005930": HTTPError(MODULE.QUOTE_URL, code, SECRET, {}, None)})
                result = self.refresh(provider)
                self.assertFalse(result["publishable"])
                self.assertEqual(result["attemptedCount"], 1)
                self.assertEqual(len(provider.calls), 2)
                self.assertEqual(self.destination.read_bytes(), prior)
                self.assert_no_secrets(result)

    def test_provider_auth_or_rate_response_stops_and_redacts_msg1(self):
        for code in ("EGW00123", "EGW00201"):
            with self.subTest(code=code):
                prior = self.seed()
                provider = FakeProvider({"005930": {"rt_cd": "1", "msg_cd": code, "msg1": SECRET}})
                result = self.refresh(provider)
                self.assertFalse(result["publishable"])
                self.assertEqual(len(provider.calls), 2)
                self.assertEqual(self.destination.read_bytes(), prior)
                self.assert_no_secrets(result)

    def test_repeated_provider_errors_open_circuit_instead_of_hammering_universe(self):
        self.make_universe([f"{index:06d}" for index in range(20)])
        rows = {ticker: {"rt_cd": "1", "msg_cd": "UNKNOWN", "msg1": SECRET} for ticker in self.tickers}
        provider = FakeProvider(rows)
        result = self.refresh(provider)
        self.assertFalse(result["publishable"])
        self.assertEqual(result["attemptedCount"], 5)
        self.assertEqual(len(provider.calls), 6)
        self.assertIn({"code": "failure_circuit_open"}, result["issues"])
        self.assertFalse(self.destination.exists())
        self.assert_no_secrets(result)

    def test_missing_credentials_skips_without_network_or_file_changes(self):
        prior = self.seed()
        provider = FakeProvider()
        result = MODULE.refresh_kis(self.root, "", SECRET, "2026-12-05", provider)
        self.assertEqual(result["status"], "skipped")
        self.assertFalse(result["publishable"])
        self.assertEqual(provider.calls, [])
        self.assertEqual(self.destination.read_bytes(), prior)

    def test_invalid_universe_fails_before_token_request(self):
        for tickers in (["005930", "005930"], ["5930"], ["../bad"]):
            with self.subTest(tickers=tickers):
                self.make_universe(tickers)
                provider = FakeProvider()
                result = self.refresh(provider)
                self.assertEqual(result["issues"], [{"code": "invalid_universe"}])
                self.assertEqual(provider.calls, [])

    def test_truncated_universe_fails_before_token_request(self):
        path = self.root / "config" / "market-universe.json"
        document = json.loads(path.read_text(encoding="utf-8"))
        document["expectedCount"] = 2662
        path.write_text(json.dumps(document), encoding="utf-8")
        provider = FakeProvider()
        result = self.refresh(provider)
        self.assertFalse(result["publishable"])
        self.assertEqual(provider.calls, [])

    def test_invalid_token_never_attempts_quotes(self):
        provider = FakeProvider(token_response={"msg1": SECRET})
        result = self.refresh(provider)
        self.assertEqual(result["issues"], [{"code": "authentication_failed"}])
        self.assertEqual(len(provider.calls), 1)
        self.assertFalse(self.destination.exists())
        self.assert_no_secrets(result)

    def test_token_network_failure_is_not_retried_immediately(self):
        provider = FakeProvider(token_response=URLError(SECRET))
        result = self.refresh(provider)
        self.assertFalse(result["publishable"])
        self.assertEqual(len(provider.calls), 1)
        self.assertEqual(self.sleeps, [])
        self.assert_no_secrets(result)

    def test_unacknowledged_response_is_not_a_successful_quote(self):
        row = price()
        del row["rt_cd"]
        provider = FakeProvider({"005930": row})
        result = self.refresh(provider)
        self.assertFalse(result["publishable"])
        self.assertIn({"ticker": "005930", "code": "invalid_response"}, result["issues"])

    def test_atomic_replace_failure_preserves_old_file_and_cleans_temporary_file(self):
        prior = self.seed()
        with patch.object(Path, "replace", side_effect=OSError(SECRET)):
            result = self.refresh()
        self.assertFalse(result["publishable"])
        self.assertEqual(self.destination.read_bytes(), prior)
        self.assertEqual(list(self.destination.parent.glob("market-quotes-*.tmp")), [])
        self.assertIn({"code": "write_failed"}, result["issues"])
        self.assert_no_secrets(result)


if __name__ == "__main__":
    unittest.main()
