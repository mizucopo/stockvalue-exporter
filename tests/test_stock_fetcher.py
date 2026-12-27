"""StockDataFetcherクラスのテストモジュール."""

from unittest.mock import Mock, patch

import pytest
from prometheus_client import CollectorRegistry

from src.stock_fetcher import StockDataFetcher


class TestStockDataFetcher:
    """StockDataFetcherクラスのテストケース."""

    def test_init(self, isolated_registry: CollectorRegistry) -> None:
        """StockDataFetcherクラスの初期化をテストする."""
        mock_duration = Mock()
        mock_errors = Mock()

        fetcher = StockDataFetcher(mock_duration, mock_errors)

        assert fetcher.cache.get("AAPL") is None
        assert fetcher.financial_fetch_duration == mock_duration
        assert fetcher.financial_fetch_errors == mock_errors

    def test_init_with_none_parameters(
        self, isolated_registry: CollectorRegistry
    ) -> None:
        """Noneパラメータでの初期化をテストする."""
        fetcher = StockDataFetcher()

        assert fetcher.cache.get("AAPL") is None
        assert fetcher.financial_fetch_duration is None
        assert fetcher.financial_fetch_errors is None

    @patch("src.stock_fetcher.yf.Ticker")
    def test_get_stock_data_from_cache(self, mock_ticker: Mock) -> None:
        """キャッシュヒット時はYahoo Financeへ再取得しない."""
        fetcher = StockDataFetcher()

        # キャッシュデータを設定（実際の形式に合わせる）
        stock_data = {
            "symbol": "AAPL",
            "current_price": 150.0,
            "name": "Apple Inc.",
        }
        fetcher.cache.put("AAPL", stock_data)

        result = fetcher.get_stock_data(["AAPL"])

        assert result == {"AAPL": stock_data}
        mock_ticker.assert_not_called()

    @pytest.mark.parametrize(
        ("age", "expected_price", "expected_fetches"),
        [(60, 150.0, 0), (61, 175.0, 1)],
        ids=["ttl-boundary-is-valid", "expired-is-refetched"],
    )
    @patch("src.stock_fetcher.yf.Ticker")
    def test_get_stock_data_cache_ttl(
        self,
        mock_ticker: Mock,
        monkeypatch: pytest.MonkeyPatch,
        age: int,
        expected_price: float,
        expected_fetches: int,
    ) -> None:
        """設定したTTLを超えた場合だけ再取得し、新しい結果を再利用する."""
        monkeypatch.setattr("src.config.config.CACHE_TTL_SECONDS", 60)
        fetcher = StockDataFetcher()
        mock_ticker.return_value.info = {
            "regularMarketPrice": 175.0,
            "regularMarketPreviousClose": 150.0,
        }
        with patch("time.time", return_value=1000):
            fetcher.cache.put("AAPL", {"symbol": "AAPL", "current_price": 150.0})

        with patch("time.time", return_value=1000 + age):
            result = fetcher.get_stock_data(["AAPL"])
            repeated = fetcher.get_stock_data(["AAPL"])

        assert result["AAPL"]["current_price"] == expected_price
        assert repeated == result
        assert mock_ticker.call_count == expected_fetches
        if expected_fetches:
            mock_ticker.assert_called_once_with("AAPL")

    @patch("src.stock_fetcher.yf")
    def test_get_stock_data_success(self, mock_yf: Mock) -> None:
        """株価データ取得成功をテストする."""
        fetcher = StockDataFetcher()

        # yfinanceのモックを設定
        mock_ticker = Mock()
        mock_info = {
            "symbol": "AAPL",
            "shortName": "Apple Inc.",
            "currency": "USD",
            "exchange": "NASDAQ",
            "regularMarketPrice": 150.0,
            "regularMarketVolume": 1000000,
            "marketCap": 2500000000000,
            "regularMarketPreviousClose": 148.0,
        }
        mock_ticker.info = mock_info
        mock_yf.Ticker.return_value = mock_ticker

        with patch("time.time", return_value=1638360000):
            result = fetcher.get_stock_data(["AAPL"])

            assert "AAPL" in result
            stock_data = result["AAPL"]
            assert stock_data["symbol"] == "AAPL"
            assert stock_data["name"] == "Apple Inc."
            assert stock_data["currency"] == "USD"
            assert stock_data["exchange"] == "NASDAQ"
            assert stock_data["asset_type"] == "stock"  # 統一メトリクス: asset_type追加
            assert stock_data["current_price"] == 150.0
            assert stock_data["price_change"] == 2.0  # 150 - 148
            assert stock_data["price_change_percent"] == pytest.approx(1.351, rel=1e-2)

    @patch("src.stock_fetcher.yf")
    def test_get_stock_data_exception(self, mock_yf: Mock) -> None:
        """株価データ取得時の例外をテストする."""
        mock_duration = Mock()
        mock_errors = Mock()
        fetcher = StockDataFetcher(mock_duration, mock_errors)

        # yfinanceで例外を発生させる
        mock_yf.Ticker.side_effect = Exception("Network error")

        with patch("time.time", return_value=1638360000):
            result = fetcher.get_stock_data(["AAPL"])

            # エラー時のデフォルト値を確認
            assert "AAPL" in result
            stock_data = result["AAPL"]
            assert stock_data["symbol"] == "AAPL"
            assert stock_data["asset_type"] == "stock"  # 統一メトリクス: asset_type追加
            assert stock_data["status"] == "fetch_error"
            assert stock_data["current_price"] is None
            assert stock_data["timestamp"] is None
            assert stock_data["name"] == "AAPL"

            # エラーメトリクスが記録されたか確認
            mock_errors.labels.assert_called()
            mock_errors.labels().inc.assert_called()

    @patch("src.stock_fetcher.yf.Ticker")
    def test_get_stock_data_retries_after_error(self, mock_ticker: Mock) -> None:
        """失敗はキャッシュせず、再試行で成功した結果だけを再利用する."""
        fetcher = StockDataFetcher()
        mock_ticker.side_effect = [
            ValueError("Network error"),
            Mock(info={"regularMarketPrice": 150.0}),
        ]

        with patch("time.time", return_value=1000):
            failed = fetcher.get_stock_data(["AAPL"])
            assert failed["AAPL"]["status"] == "fetch_error"
            assert failed["AAPL"]["current_price"] is None
            assert fetcher.cache.get("AAPL") is None

            recovered = fetcher.get_stock_data(["AAPL"])
            repeated = fetcher.get_stock_data(["AAPL"])

        assert recovered["AAPL"]["status"] == "ok"
        assert recovered["AAPL"]["current_price"] == 150.0
        assert repeated == recovered
        assert mock_ticker.call_count == 2

    @patch("src.stock_fetcher.yf")
    def test_get_stock_data_with_metrics(self, mock_yf: Mock) -> None:
        """メトリクス記録付きの株価データ取得をテストする."""
        mock_duration = Mock()
        mock_errors = Mock()
        fetcher = StockDataFetcher(mock_duration, mock_errors)

        # yfinanceのモックを設定
        mock_ticker = Mock()
        mock_ticker.info = {
            "symbol": "AAPL",
            "shortName": "Apple Inc.",
            "regularMarketPrice": 150.0,
            "regularMarketPreviousClose": 148.0,
        }
        mock_yf.Ticker.return_value = mock_ticker

        with patch("time.time") as mock_time:
            # 開始時間と終了時間を設定
            mock_time.side_effect = [
                1638360000,
                1638360002,
                1638360002,
                1638360002,
            ]  # start, end, cache timestamp
            fetcher.get_stock_data(["AAPL"])

            # 実行時間メトリクスが記録されたか確認（統一メトリクス対応）
            mock_duration.labels.assert_called_with(symbol="AAPL", asset_type="stock")
            mock_duration.labels().observe.assert_called_with(2)  # 2秒の実行時間

    @pytest.mark.parametrize(
        ("info", "status"),
        [
            (None, "fetch_error"),
            ([], "fetch_error"),
            (["price"], "fetch_error"),
            ({}, "fetch_error"),
            ({"previousClose": 42}, "invalid_price"),
            ({"currentPrice": None}, "invalid_price"),
            ({"currentPrice": True}, "invalid_price"),
            ({"regularMarketPrice": "42"}, "invalid_price"),
            ({"currentPrice": float("nan")}, "invalid_price"),
            ({"regularMarketPrice": float("inf")}, "invalid_price"),
            ({"currentPrice": -float("inf")}, "invalid_price"),
            ({"currentPrice": 10**400}, "invalid_price"),
        ],
    )
    @patch("src.stock_fetcher.yf.Ticker")
    def test_invalid_response_is_retried(
        self, ticker: Mock, info: object, status: str
    ) -> None:
        """不正な応答は保存せず、再取得した正常なゼロ価格を再利用する。"""
        errors = Mock()
        duration = Mock()
        fetcher = StockDataFetcher(duration, errors)
        ticker.side_effect = [
            Mock(info=info),
            Mock(info={"currentPrice": 0, "regularMarketPrice": 42}),
        ]
        failed = fetcher.get_stock_data(["BTC-USD"])["BTC-USD"]
        assert failed["status"] == status
        assert failed["current_price"] is None
        assert failed["timestamp"] is None
        assert fetcher.cache.get("BTC-USD") is None
        errors.labels.return_value.inc.assert_called_once()
        duration.labels.assert_not_called()

        recovered = fetcher.get_stock_data(["BTC-USD"])["BTC-USD"]
        assert recovered["status"] == "ok"
        assert recovered["current_price"] == 0
        assert recovered == fetcher.get_stock_data(["BTC-USD"])["BTC-USD"]
        assert ticker.call_count == 2
        duration.labels.return_value.observe.assert_called_once()

    @patch("src.stock_fetcher.yf.Ticker")
    def test_price_fallback_and_optional_fields(self, ticker: Mock) -> None:
        ticker.return_value.info = {
            "currentPrice": None,
            "regularMarketPrice": 15,
            "previousClose": float("nan"),
            "regularMarketPreviousClose": 0,
            "volume": "missing",
            "regularMarketVolume": 0,
            "marketCap": float("inf"),
            "longName": None,
            "shortName": "Apple",
            "currency": {},
            "exchange": ["bad"],
        }
        data = StockDataFetcher().get_stock_data(["AAPL"])["AAPL"]
        assert data["status"] == "ok"
        assert data["current_price"] == 15
        assert data["previous_close"] == 0
        assert data["price_change"] == 15
        assert data["price_change_percent"] is None
        assert data["volume"] == 0
        assert data["market_cap"] is None
        assert data["name"] == "Apple"
        assert data["currency"] == "USD"
        assert data["exchange"] == "Unknown"

    @pytest.mark.parametrize(
        ("previous", "change"),
        [(None, None), (False, None), (float("nan"), None), (-1e308, None), (1, 1e308)],
    )
    @patch("src.stock_fetcher.yf.Ticker")
    def test_unavailable_changes(
        self, ticker: Mock, previous: float | None, change: float | None
    ) -> None:
        """前日終値の欠測や計算結果のオーバーフローは現在価格と分けて扱う。"""
        ticker.return_value.info = {"currentPrice": 1e308, "previousClose": previous}
        data = StockDataFetcher().get_stock_data(["^GSPC"])["^GSPC"]
        assert data["status"] == "ok"
        assert data["current_price"] == 1e308
        assert data["price_change"] == change
        assert data["price_change_percent"] is None

    def test_get_stock_data_multiple_symbols(self) -> None:
        """複数シンボルの株価データ取得をテストする."""
        fetcher = StockDataFetcher()

        with patch("src.stock_fetcher.yf") as mock_yf:
            # 複数のティッカーモックを設定
            def mock_ticker_factory(symbol: str) -> Mock:
                mock_ticker = Mock()
                mock_ticker.info = {
                    "symbol": symbol,
                    "shortName": f"{symbol} Inc.",
                    "regularMarketPrice": 100.0,
                    "regularMarketPreviousClose": 95.0,
                }
                return mock_ticker

            mock_yf.Ticker.side_effect = mock_ticker_factory

            with patch("time.time", return_value=1638360000):
                result = fetcher.get_stock_data(["AAPL", "GOOGL"])

                assert len(result) == 2
                assert "AAPL" in result
                assert "GOOGL" in result
                assert result["AAPL"]["symbol"] == "AAPL"
                assert result["GOOGL"]["symbol"] == "GOOGL"

    def test_cache_storage(self) -> None:
        """取得したデータを保存し、次の要求で再取得せず返す."""
        fetcher = StockDataFetcher()

        with patch("src.stock_fetcher.yf") as mock_yf:
            mock_ticker = Mock()
            mock_ticker.info = {
                "symbol": "AAPL",
                "shortName": "Apple Inc.",
                "regularMarketPrice": 150.0,
                "regularMarketPreviousClose": 148.0,
            }
            mock_yf.Ticker.return_value = mock_ticker

            with patch("time.time", return_value=1638360000):
                result = fetcher.get_stock_data(["AAPL"])
                repeated = fetcher.get_stock_data(["AAPL"])

                cached_data = fetcher.cache.get("AAPL")
                assert cached_data == result["AAPL"]
                assert result["AAPL"]["current_price"] == 150.0
                assert repeated == result
                mock_yf.Ticker.assert_called_once_with("AAPL")

    @patch("src.stock_fetcher.yf")
    def test_get_stock_data_forex_pair(self, mock_yf: Mock) -> None:
        """為替ペアのデータ取得をテストする."""
        fetcher = StockDataFetcher()

        # yfinanceのモックを設定（為替レート用）
        mock_ticker = Mock()
        mock_info = {
            "symbol": "USDJPY=X",
            "shortName": "USD/JPY",
            "regularMarketPrice": 143.898,
            "regularMarketPreviousClose": 144.484,
            "exchange": "CCY",
        }
        mock_ticker.info = mock_info
        mock_yf.Ticker.return_value = mock_ticker

        with patch("time.time", return_value=1638360000):
            result = fetcher.get_stock_data(["USDJPY=X"])

            assert "USDJPY=X" in result
            forex_data = result["USDJPY=X"]
            assert forex_data["symbol"] == "USDJPY=X"
            assert forex_data["name"] == "USD/JPY"
            assert forex_data["current_price"] == 143.898
            assert forex_data["currency"] == "JPY"
            assert forex_data["exchange"] == "FX"
            # 為替ペア特有の値（株式では使用されない値）
            assert forex_data["market_cap"] is None
            assert forex_data["volume"] is None

    @patch("src.stock_fetcher.yf")
    def test_get_stock_data_forex_error(self, mock_yf: Mock) -> None:
        """為替ペアのエラー時デフォルト値をテストする."""
        mock_errors = Mock()
        fetcher = StockDataFetcher(financial_fetch_errors=mock_errors)

        # yfinanceで例外を発生させる
        mock_yf.Ticker.side_effect = Exception("Network error")

        with patch("time.time", return_value=1638360000):
            result = fetcher.get_stock_data(["USDJPY=X"])

            # エラー時のデフォルト値を確認（為替ペア用）
            assert "USDJPY=X" in result
            forex_data = result["USDJPY=X"]
            assert forex_data["symbol"] == "USDJPY=X"
            assert forex_data["currency"] == "JPY"
            assert forex_data["exchange"] == "FX"
            assert forex_data["asset_type"] == "forex"  # 統一メトリクス: asset_type追加
            assert forex_data["status"] == "fetch_error"
            assert forex_data["current_price"] is None
            assert forex_data["market_cap"] is None
            assert forex_data["volume"] is None

    @patch("src.stock_fetcher.yf")
    def test_get_stock_data_mixed_symbols(self, mock_yf: Mock) -> None:
        """株式と為替ペアの混合シンボルをテストする."""
        fetcher = StockDataFetcher()

        def mock_ticker_side_effect(symbol: str) -> Mock:
            mock_ticker = Mock()
            if symbol == "AAPL":
                mock_ticker.info = {
                    "symbol": "AAPL",
                    "shortName": "Apple Inc.",
                    "regularMarketPrice": 150.0,
                    "regularMarketPreviousClose": 148.0,
                    "marketCap": 2500000000000,
                    "volume": 50000000,
                }
            elif symbol == "USDJPY=X":
                mock_ticker.info = {
                    "symbol": "USDJPY=X",
                    "shortName": "USD/JPY",
                    "regularMarketPrice": 143.898,
                    "regularMarketPreviousClose": 144.484,
                    "exchange": "CCY",
                }
            return mock_ticker

        mock_yf.Ticker.side_effect = mock_ticker_side_effect

        with patch("time.time", return_value=1638360000):
            result = fetcher.get_stock_data(["AAPL", "USDJPY=X"])

            # 株式データの確認
            assert "AAPL" in result
            stock_data = result["AAPL"]
            assert stock_data["market_cap"] == 2500000000000
            assert stock_data["volume"] == 50000000

            # 為替レートデータの確認
            assert "USDJPY=X" in result
            forex_data = result["USDJPY=X"]
            assert forex_data["market_cap"] is None
            assert forex_data["volume"] is None

    def test_get_currency_symbol(self) -> None:
        """通貨記号の取得をテストする."""
        fetcher = StockDataFetcher()

        # 主要通貨の記号を確認
        assert fetcher._get_currency_symbol("USD") == "$"
        assert fetcher._get_currency_symbol("JPY") == "¥"
        assert fetcher._get_currency_symbol("EUR") == "€"
        assert fetcher._get_currency_symbol("GBP") == "£"
        assert fetcher._get_currency_symbol("CNY") == "¥"
        assert fetcher._get_currency_symbol("KRW") == "₩"
        assert fetcher._get_currency_symbol("AUD") == "A$"
        assert fetcher._get_currency_symbol("CAD") == "C$"
        assert fetcher._get_currency_symbol("CHF") == "CHF"
        assert fetcher._get_currency_symbol("HKD") == "HK$"
        assert fetcher._get_currency_symbol("SGD") == "S$"

        # 大文字小文字の処理を確認
        assert fetcher._get_currency_symbol("usd") == "$"
        assert fetcher._get_currency_symbol("jpy") == "¥"

        # 未知の通貨コードの場合はそのまま返す
        assert fetcher._get_currency_symbol("UNKNOWN") == "UNKNOWN"
        assert fetcher._get_currency_symbol("XYZ") == "XYZ"

    @patch("src.stock_fetcher.yf")
    def test_get_stock_data_index(self, mock_yf: Mock) -> None:
        """指数のデータ取得をテストする."""
        fetcher = StockDataFetcher()

        # yfinanceのモックを設定（指数用）
        mock_ticker = Mock()
        mock_info = {
            "symbol": "^GSPC",
            "shortName": "S&P 500",
            "regularMarketPrice": 6022.24,
            "regularMarketPreviousClose": 6038.81,
            "volume": 2978585000,
        }
        mock_ticker.info = mock_info
        mock_yf.Ticker.return_value = mock_ticker

        with patch("time.time", return_value=1638360000):
            result = fetcher.get_stock_data(["^GSPC"])

            assert "^GSPC" in result
            index_data = result["^GSPC"]
            assert index_data["symbol"] == "^GSPC"
            assert index_data["name"] == "S&P 500"
            assert index_data["current_price"] == 6022.24
            assert index_data["currency"] == "USD"
            assert index_data["exchange"] == "INDEX"
            assert index_data["volume"] == 2978585000
            # 指数特有の値（株式では使用される値）
            assert index_data["market_cap"] is None
