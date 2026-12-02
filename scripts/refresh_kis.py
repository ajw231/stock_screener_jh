"""Collect public KRX price snapshots using server-side KIS credentials.

Current-price responses do not identify their trading date.  Consequently,
``asOf`` is deliberately null: ``observedAt`` only records receipt time.  A
weekend poll is never presented as a weekend close.  No orders are supported.

The injected fetcher accepts (url, *, method, headers, body) and returns a JSON
object.  This keeps offline tests separate from the credentialed transport.
"""

from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
import json
import os
from pathlib import Path
import re
import tempfile
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener


ORIGIN = "https://openapi.koreainvestment.com:9443"
TOKEN_URL = ORIGIN + "/oauth2/tokenP"
QUOTE_URL = ORIGIN + "/uapi/domestic-stock/v1/quotations/inquire-price"
SOURCE = {"label": "한국투자증권 KIS 현재가 조회", "url": "https://apiportal.koreainvestment.com/"}
AUTH_CODES = {"EGW00103", "EGW00104", "EGW00121", "EGW00122", "EGW00123"}
RATE_CODES = {"EGW00201"}
MAX_ATTEMPTS = 3
MAX_CONSECUTIVE_FAILURES = 5
MAX_RESPONSE_BYTES = 1024 * 1024
ISSUE_CODES = {
    "invalid_price", "market_cap_unverified", "network_error", "http_error",
    "provider_error", "authentication_failed", "rate_limited", "invalid_response",
}


class _Failure(Exception):
    def __init__(self, code, *, fatal=False, retryable=False):
        super().__init__(code)
        self.code = code
        self.fatal = fatal
        self.retryable = retryable


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Credentials must never follow a provider redirect to another host.
        return None


def _fetch_json(url, *, method="GET", headers=None, body=None):
    if url != TOKEN_URL and not url.startswith(QUOTE_URL + "?"):
        raise _Failure("invalid_request", fatal=True)
    encoded = None if body is None else json.dumps(body).encode("utf-8")
    request = Request(url, data=encoded, headers=headers or {}, method=method)
    with build_opener(_NoRedirect()).open(request, timeout=30) as response:
        raw = response.read(MAX_RESPONSE_BYTES + 1)
    if len(raw) > MAX_RESPONSE_BYTES:
        raise _Failure("invalid_response")
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeError, ValueError):
        raise _Failure("invalid_response") from None


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        return None
    text = str(value).strip().replace(",", "")
    if not text or len(text) > 40:
        return None
    try:
        number = Decimal(text)
    except InvalidOperation:
        return None
    if not number.is_finite() or number <= 0 or number > Decimal("1e17"):
        return None
    return number


def _json_number(number):
    return int(number) if number == number.to_integral_value() else float(number)


def _timestamp(now):
    value = now() if callable(now) else now
    value = value or datetime.now(timezone.utc)
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ValueError("An aware observation datetime is required")
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _safe_time(value, *, day=False):
    if not isinstance(value, str) or len(value) > 40:
        return None
    try:
        if day:
            return date.fromisoformat(value).isoformat() if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) else None
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return value if parsed.tzinfo is not None else None
    except ValueError:
        return None


def _previous_quotes(path, tickers):
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        previous = payload.get("quotes", {})
        if not isinstance(previous, dict):
            raise ValueError()
    except (OSError, ValueError, AttributeError):
        raise _Failure("invalid_previous_quotes", fatal=True) from None
    result = {}
    for ticker in tickers:
        quote = previous.get(ticker)
        if not isinstance(quote, dict):
            continue
        price = _number(quote.get("price"))
        if price is None:
            continue
        cap = _number(quote.get("marketCap"))
        observed_at = _safe_time(quote.get("observedAt"))
        quote_date = _safe_time(quote.get("asOf"), day=True)
        # Carry only approved public data. Never copy provider bodies/messages.
        clean = {
            "price": _json_number(price),
            "marketCap": _json_number(cap) if cap is not None else None,
            "asOf": quote_date,
            "marketCapAsOf": _safe_time(quote.get("marketCapAsOf"), day=True),
            "observedAt": observed_at,
            "dateKind": "trading_date" if quote_date else "observed_at",
            "source": dict(SOURCE),
            "provider": "KIS",
            "status": "observed_snapshot" if observed_at else "date_unverified",
        }
        shares = _number(quote.get("sharesOutstanding"))
        if shares is not None:
            clean["sharesOutstanding"] = _json_number(shares)
        issues = quote.get("issues", [])
        if isinstance(issues, list):
            clean["issues"] = [issue for issue in issues if isinstance(issue, str) and issue in ISSUE_CODES]
        result[ticker] = clean
    return result


def _universe(root):
    try:
        document = json.loads((root / "config" / "market-universe.json").read_text(encoding="utf-8"))
        companies = document["companies"]
        if not isinstance(companies, list) or not companies:
            raise ValueError()
        tickers = []
        for company in companies:
            ticker = company["ticker"]
            if company.get("market") not in {"KOSPI", "KOSDAQ"} or not isinstance(ticker, str) or not re.fullmatch(r"[0-9A-Z]{6}", ticker):
                raise ValueError()
            tickers.append(ticker)
        if len(set(tickers)) != len(tickers):
            raise ValueError()
        if document.get("complete") is not True or document.get("expectedCount") != len(tickers):
            raise ValueError()
        return tickers
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        raise _Failure("invalid_universe", fatal=True) from None


def _quote(response, observed_at):
    output = response.get("output")
    if not isinstance(output, dict):
        raise _Failure("invalid_response")
    price = _number(output.get("stck_prpr"))
    if price is None:
        raise _Failure("invalid_price")
    shares = _number(output.get("lstn_stcn"))
    cap_units = _number(output.get("hts_avls"))
    cap = cap_units * 100_000_000 if cap_units is not None else None
    # KIS hts_avls is displayed in KRW 100 million. Permit one display unit
    # of rounding, but reject different units or inconsistent share counts.
    valid_cap = (
        shares is not None and shares == shares.to_integral_value()
        and cap is not None and cap <= Decimal("1e17")
        and abs(cap - price * shares) <= Decimal(100_000_000)
    )
    result = {
        "price": _json_number(price),
        "marketCap": _json_number(cap) if valid_cap else None,
        "asOf": None,
        "marketCapAsOf": None,
        "observedAt": observed_at,
        "dateKind": "observed_at",
        "source": dict(SOURCE),
        "status": "observed_snapshot",
        "provider": "KIS",
        "issues": [] if valid_cap else ["market_cap_unverified"],
    }
    if shares is not None and shares == shares.to_integral_value():
        result["sharesOutstanding"] = _json_number(shares)
    return result


def refresh_kis(root, app_key, app_secret, as_of, fetcher=None, *,
                sleep=time.sleep, now=None, request_interval=0.25,
                max_failure_rate=0.05):
    """Refresh all listings; refuse publication on auth/rate/coverage failure.

    ``as_of`` is the collection job's date, not a trading date. Prior snapshots
    retain their original observation times on individual failures. The result
    and output contain no authentication material or raw provider messages.
    """
    result = {
        "status": "failed", "publishable": False, "asOf": None,
        "observedDate": as_of if _safe_time(as_of, day=True) else None,
        "expectedCount": 0, "attemptedCount": 0, "updatedCount": 0,
        "retainedCount": 0, "failedCount": 0, "missingMarketCapCount": 0,
        "issues": [],
    }
    if not isinstance(app_key, str) or not app_key.strip() or not isinstance(app_secret, str) or not app_secret.strip():
        result.update(status="skipped", issues=[{"code": "missing_credentials"}])
        return result
    if not _safe_time(as_of, day=True) or not 0 <= max_failure_rate < 1 or not 0 <= request_interval <= 60:
        result["issues"] = [{"code": "invalid_configuration"}]
        return result
    root = Path(root)
    destination = root / "config" / "market-quotes.json"
    try:
        tickers = _universe(root)
        previous = _previous_quotes(destination, tickers)
        result["expectedCount"] = len(tickers)
        _timestamp(now)  # Validate an injected clock before requesting a token.
    except _Failure as error:
        result["issues"] = [{"code": error.code}]
        return result
    except (TypeError, ValueError):
        result["issues"] = [{"code": "invalid_configuration"}]
        return result

    fetch = fetcher or _fetch_json
    request_count = 0

    def request(url, *, method, headers, body=None):
        nonlocal request_count
        # Token issuance itself is limited by KIS. Do not immediately retry a
        # potentially successful token POST after a response/network failure.
        attempts = 1 if method == "POST" else MAX_ATTEMPTS
        for attempt in range(attempts):
            if request_count:
                sleep(request_interval)
            request_count += 1
            try:
                response = fetch(url, method=method, headers=headers, body=body)
                if not isinstance(response, dict):
                    raise _Failure("invalid_response")
                provider_code = response.get("msg_cd")
                if provider_code in RATE_CODES:
                    raise _Failure("rate_limited", fatal=True)
                if provider_code in AUTH_CODES:
                    raise _Failure("authentication_failed", fatal=True)
                if method == "GET" and "rt_cd" not in response:
                    raise _Failure("invalid_response")
                if "rt_cd" in response and str(response["rt_cd"]) != "0":
                    raise _Failure("provider_error")
                return response
            except HTTPError as error:
                if error.code in (401, 403):
                    failure = _Failure("authentication_failed", fatal=True)
                elif error.code == 429:
                    failure = _Failure("rate_limited", fatal=True)
                else:
                    failure = _Failure("http_error", retryable=500 <= error.code < 600)
                error.close()
            except _Failure as error:
                failure = error
            except Exception:
                # Network exceptions can contain credentials/headers/URLs.
                # Never retain their representation, even in failure reports.
                failure = _Failure("network_error", retryable=True)
            if failure.fatal or not failure.retryable or attempt == attempts - 1:
                raise failure from None
            sleep(2 ** attempt)
        raise _Failure("network_error")

    try:
        token_response = request(TOKEN_URL, method="POST", headers={"Content-Type": "application/json"},
                                 body={"grant_type": "client_credentials", "appkey": app_key, "appsecret": app_secret})
        token = token_response.get("access_token")
        if not isinstance(token, str) or not token.strip() or len(token) > 8192 or "\r" in token or "\n" in token:
            raise _Failure("authentication_failed", fatal=True)
    except _Failure as error:
        result["failedCount"] = len(tickers)
        result["retainedCount"] = len(previous)
        result["issues"] = [{"code": error.code}]
        return result

    headers = {
        "Content-Type": "application/json", "authorization": "Bearer " + token,
        "appkey": app_key, "appsecret": app_secret,
        "tr_id": "FHKST01010100", "custtype": "P",
    }
    quotes = dict(previous)
    updated_tickers = set()
    failed_tickers = []
    consecutive_failures = 0
    aborted = False
    for ticker in tickers:
        result["attemptedCount"] += 1
        try:
            response = request(QUOTE_URL + "?" + urlencode({"FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": ticker}),
                               method="GET", headers=headers)
            quote = _quote(response, _timestamp(now))
            quotes[ticker] = quote
            updated_tickers.add(ticker)
            result["updatedCount"] += 1
            if quote["marketCap"] is None:
                result["missingMarketCapCount"] += 1
            consecutive_failures = 0
        except _Failure as error:
            failed_tickers.append(ticker)
            result["issues"].append({"ticker": ticker, "code": error.code})
            consecutive_failures = 0 if error.code == "invalid_price" else consecutive_failures + 1
            if error.fatal or consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                aborted = True
                if not error.fatal:
                    result["issues"].append({"code": "failure_circuit_open"})
                break

    result["failedCount"] = len(tickers) - result["updatedCount"]
    result["retainedCount"] = len(set(previous) - updated_tickers)
    quality_failures = result["failedCount"] + result["missingMarketCapCount"]
    if aborted or quality_failures / len(tickers) > max_failure_rate:
        result["issues"].append({"code": "coverage_below_threshold" if not aborted else "batch_aborted"})
        return result

    result["status"] = "partial" if quality_failures else "complete"
    result["publishable"] = True
    payload = {
        "schemaVersion": 1, "asOf": None, "observedDate": as_of,
        "retrievedAt": _timestamp(now), "dateKind": "observed_at",
        "source": dict(SOURCE), "quotes": quotes,
        "stats": {key: result[key] for key in (
            "status", "expectedCount", "attemptedCount", "updatedCount",
            "retainedCount", "failedCount", "missingMarketCapCount")},
    }
    payload["stats"]["failedTickers"] = failed_tickers
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", suffix=".tmp", prefix="market-quotes-", dir=destination.parent, delete=False) as handle:
            temp_path = Path(handle.name)
            json.dump(payload, handle, ensure_ascii=False, indent=2, allow_nan=False)
            handle.write("\n")
        temp_path.replace(destination)
    except (OSError, ValueError):
        result.update(status="failed", publishable=False)
        result["issues"].append({"code": "write_failed"})
    finally:
        if temp_path is not None and temp_path.exists():
            temp_path.unlink(missing_ok=True)
    return result


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Refresh the full listed-company KIS quote universe")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--as-of", default=datetime.now(timezone.utc).date().isoformat(), help="Collection date, never used as a trading date")
    arguments = parser.parse_args()
    outcome = refresh_kis(arguments.root, os.environ.get("KIS_APP_KEY"), os.environ.get("KIS_APP_SECRET"), arguments.as_of)
    print(json.dumps(outcome, ensure_ascii=False))
    raise SystemExit(0 if outcome["publishable"] else 1)
