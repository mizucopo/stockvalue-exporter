"""HTTP contracts for all supported asset types through the application entrypoint."""

import runpy
from datetime import datetime
from functools import partial
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest
from flask import Flask
from flask.testing import FlaskClient
from prometheus_client import CollectorRegistry, generate_latest
from prometheus_client.parser import text_string_to_metric_families

from src.base_view import BaseView

pytestmark = pytest.mark.integration

FETCH_TIMESTAMP = 1_750_000_000.0
CACHE_TTL = 60
ASSETS = {
    "AAPL": ("Apple", "stock", "EUR", "XPAR", 1234, 9000),
    "USDJPY=X": ("US Dollar / Yen", "forex", "JPY", "FX", None, None),
    "^GSPC": ("S&P 500", "index", "USD", "INDEX", 1234, None),
    "BTC-USD": ("Bitcoin", "crypto", "USD", "CRYPTO", 1234, 9000),
}
SYMBOL_QUERY = [("symbols", " aapl,usdjpy=x "), ("symbols", "^gspc,btc-usd")]


@pytest.fixture
def endpoint_client(monkeypatch: pytest.MonkeyPatch) -> tuple[FlaskClient, Mock]:
    """Run the real route setup with isolated metrics and only upstream data mocked."""
    registry = CollectorRegistry()
    monkeypatch.setattr("src.metrics_factory.REGISTRY", registry)
    monkeypatch.setattr(
        "src.metrics_view.generate_latest", partial(generate_latest, registry=registry)
    )
    monkeypatch.setattr("src.config.config.ENABLE_DEBUG_METRICS", True)
    monkeypatch.setattr("src.config.config.AUTO_CLEAR_METRICS", True)
    monkeypatch.setattr("src.config.config.CACHE_TTL_SECONDS", CACHE_TTL)
    monkeypatch.setattr("src.stock_fetcher.time.time", lambda: FETCH_TIMESTAMP)
    # src.main configures this shared view dependency; restore it during teardown.
    monkeypatch.setattr(BaseView, "_app_instance", BaseView._app_instance)

    upstream = Mock(
        side_effect=lambda symbol: SimpleNamespace(
            info={
                "longName": ASSETS[symbol][0],
                "currentPrice": 110.0,
                "previousClose": 100.0,
                "volume": 1234,
                "marketCap": 9000,
                "currency": "EUR",
                "exchange": "XPAR",
            }
        )
    )
    monkeypatch.setattr("src.stock_fetcher.yf.Ticker", upstream)

    namespace = runpy.run_module("src.main", run_name="src._endpoint_contract")
    web = namespace["web"]
    assert isinstance(web, Flask)
    web.config["TESTING"] = True
    return web.test_client(), upstream


def test_metrics_http_contract_for_all_asset_types(
    endpoint_client: tuple[FlaskClient, Mock],
) -> None:
    """Expose the current financial sample names, labels and asset-specific fields."""
    client, upstream = endpoint_client
    response = client.get("/metrics", query_string=SYMBOL_QUERY)

    assert response.status_code == 200
    assert response.content_type == "text/plain; charset=utf-8"
    families = list(text_string_to_metric_families(response.get_data(as_text=True)))
    samples = [sample for family in families for sample in family.samples]
    # Client-generated creation timestamps can be disabled independently of the app.
    actual = {
        (sample.name, tuple(sorted(sample.labels.items()))): sample.value
        for family in families
        if family.type == "gauge" and not family.name.endswith("_created")
        for sample in family.samples
    }
    expected = {}
    for symbol, (
        name,
        asset_type,
        currency,
        exchange,
        volume,
        market_cap,
    ) in ASSETS.items():
        labels = {
            "symbol": symbol,
            "name": name,
            "exchange": exchange,
            "asset_type": asset_type,
        }
        for metric_name, value in {
            "financial_previous_close": 100.0,
            "financial_price_change": 10.0,
            "financial_price_change_percent": 10.0,
        }.items():
            expected[(metric_name, tuple(sorted(labels.items())))] = value
        price_labels = {**labels, "currency": currency}
        expected[("financial_price_current", tuple(sorted(price_labels.items())))] = (
            110.0
        )
        timestamp_labels = {"symbol": symbol, "asset_type": asset_type}
        expected[
            (
                "financial_last_updated_timestamp",
                tuple(sorted(timestamp_labels.items())),
            )
        ] = FETCH_TIMESTAMP
        status_labels = {**timestamp_labels, "status": "ok"}
        expected[("financial_fetch_status", tuple(sorted(status_labels.items())))] = 1
        if volume is not None:
            expected[("financial_volume_current", tuple(sorted(labels.items())))] = (
                volume
            )
        if market_cap is not None:
            expected[("financial_market_cap", tuple(sorted(labels.items())))] = (
                market_cap
            )

    # Exact sample equality also checks missing forex volume and forex/index market cap.
    assert actual == expected
    assert not any(sample.name.endswith("fetch_errors_total") for sample in samples)
    upstream.assert_has_calls([call(symbol) for symbol in ASSETS])
    assert upstream.call_count == len(ASSETS)


def test_stocks_http_contract_for_all_asset_types(
    endpoint_client: tuple[FlaskClient, Mock],
) -> None:
    """Keep the JSON envelope and normalized financial data for every asset type."""
    client, upstream = endpoint_client
    response = client.get("/api/stocks", query_string=SYMBOL_QUERY)

    assert response.status_code == 200
    assert response.content_type == "application/json"
    payload = response.get_json()
    assert isinstance(payload, dict)
    assert set(payload) == {"timestamp", "symbols", "data"}
    assert isinstance(payload["timestamp"], str)
    datetime.fromisoformat(payload["timestamp"])
    assert payload["symbols"] == list(ASSETS)
    expected_data = {
        symbol: {
            "symbol": symbol,
            "status": "ok",
            "name": name,
            "currency": currency,
            "exchange": exchange,
            "asset_type": asset_type,
            "current_price": 110.0,
            "previous_close": 100.0,
            "price_change": 10.0,
            "price_change_percent": 10.0,
            "volume": volume,
            "market_cap": market_cap,
            "timestamp": FETCH_TIMESTAMP,
        }
        for symbol, (name, asset_type, currency, exchange, volume, market_cap) in (
            ASSETS.items()
        )
    }
    assert payload["data"] == expected_data
    upstream.assert_has_calls([call(symbol) for symbol in ASSETS])
    assert upstream.call_count == len(ASSETS)


def test_invalid_label_text_does_not_break_other_symbols(
    endpoint_client: tuple[FlaskClient, Mock], monkeypatch: pytest.MonkeyPatch
) -> None:
    """An unpaired surrogate in upstream JSON must not poison the shared registry."""
    client, upstream = endpoint_client
    monkeypatch.setattr("src.config.config.AUTO_CLEAR_METRICS", False)
    upstream.side_effect = [
        SimpleNamespace(
            info={
                "currentPrice": 1,
                "longName": None,
                "shortName": "\ud800",
                "currency": "\ud800",
                "exchange": "\udfff",
            }
        ),
        SimpleNamespace(info={"currentPrice": 2, "longName": "Apple"}),
    ]
    for symbols in ("BAD,AAPL", "AAPL"):
        response = client.get("/metrics", query_string={"symbols": symbols})
        assert response.status_code == 200
        prices = {
            sample.labels["symbol"]: sample
            for family in text_string_to_metric_families(
                response.get_data(as_text=True)
            )
            for sample in family.samples
            if sample.name == "financial_price_current"
        }
        assert prices["AAPL"].value == 2
        assert prices["BAD"].value == 1
        assert prices["BAD"].labels["name"] == "BAD"
        assert prices["BAD"].labels["currency"] == "USD"
        assert prices["BAD"].labels["exchange"] == "Unknown"


@pytest.mark.parametrize("auto_clear", [True, False])
def test_partial_failure_and_recovery(
    endpoint_client: tuple[FlaskClient, Mock],
    monkeypatch: pytest.MonkeyPatch,
    auto_clear: bool,
) -> None:
    """Expired prices disappear on failure, including with persistent gauges."""
    client, upstream = endpoint_client
    monkeypatch.setattr("src.config.config.AUTO_CLEAR_METRICS", auto_clear)
    # Prime gauges with real metadata, including an unrelated symbol.
    first = client.get("/metrics?symbols=AAPL,USDJPY=X,^GSPC")
    assert first.status_code == 200
    assert 'name="Apple"' in first.get_data(as_text=True)
    now = FETCH_TIMESTAMP + CACHE_TTL + 1
    monkeypatch.setattr("src.stock_fetcher.time.time", lambda: now)

    def partial_failure(symbol: str) -> SimpleNamespace:
        if symbol == "AAPL":
            return SimpleNamespace(info={"currentPrice": float("nan"), "volume": 5})
        if symbol == "USDJPY=X":
            raise RuntimeError("upstream unavailable")
        return SimpleNamespace(
            info={"currentPrice": 0, "previousClose": 2, "volume": 0}
        )

    upstream.side_effect = partial_failure
    query = {"symbols": "AAPL,USDJPY=X,BTC-USD"}
    response = client.get("/api/stocks", query_string=query)
    assert response.status_code == 200
    data = response.get_json()["data"]
    assert data["AAPL"]["status"] == "invalid_price"
    assert data["USDJPY=X"]["status"] == "fetch_error"
    for symbol in ("AAPL", "USDJPY=X"):
        for key in (
            "current_price",
            "previous_close",
            "price_change",
            "price_change_percent",
            "volume",
            "market_cap",
            "timestamp",
        ):
            assert data[symbol][key] is None
    assert data["BTC-USD"]["status"] == "ok"
    assert data["BTC-USD"]["current_price"] == 0
    assert data["BTC-USD"]["price_change_percent"] == -100
    assert data["BTC-USD"]["timestamp"] == now

    def scrape() -> dict[str, dict[str, float]]:
        response = client.get("/metrics", query_string=query)
        assert response.status_code == 200
        gauges: dict[str, dict[str, float]] = {}
        for family in text_string_to_metric_families(response.get_data(as_text=True)):
            if family.type != "gauge" or family.name.endswith("_created"):
                continue
            for sample in family.samples:
                values = gauges.setdefault(sample.labels["symbol"], {})
                key = sample.labels.get("status", sample.name)
                assert key not in values
                values[key] = sample.value
        return gauges

    now += 1
    failed = scrape()
    assert failed["AAPL"] == {"invalid_price": 1}
    assert failed["USDJPY=X"] == {"fetch_error": 1}
    assert ("^GSPC" in failed) is not auto_clear
    assert failed["BTC-USD"] == {
        "ok": 1,
        "financial_price_current": 0,
        "financial_previous_close": 2,
        "financial_price_change": -2,
        "financial_price_change_percent": -100,
        "financial_volume_current": 0,
        "financial_last_updated_timestamp": now - 1,
    }

    upstream.side_effect = None
    upstream.return_value = SimpleNamespace(info={"regularMarketPrice": 123})
    recovered = scrape()
    for symbol in ("AAPL", "USDJPY=X"):
        assert recovered[symbol] == {
            "ok": 1,
            "financial_price_current": 123,
            "financial_last_updated_timestamp": now,
        }
    assert recovered["BTC-USD"] == failed["BTC-USD"]
    assert upstream.call_count == 10  # 3 initial + 3 JSON + 2 failures + 2 retries
