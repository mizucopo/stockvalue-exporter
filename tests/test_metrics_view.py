"""MetricsViewクラスのテストモジュール."""

from collections.abc import Generator
from unittest.mock import MagicMock, Mock, patch

from flask import Flask
from prometheus_client import CollectorRegistry

from src.metrics_view import MetricsView


class TestMetricsView:
    """MetricsViewクラスのテストケース."""

    def test_update_prometheus_metrics(
        self, isolated_registry: CollectorRegistry
    ) -> None:
        """銘柄名や取引所の変更、欠測、失敗で以前の系列が残らない."""
        from src.metrics_factory import MetricsFactory

        # 独立したレジストリでMetricsFactoryを作成
        metrics_factory = MetricsFactory(registry=isolated_registry)

        mock_app = Mock()
        mock_app.metrics_factory = metrics_factory

        # モック株価データ（統一メトリクス対応）
        stock_data = {
            "AAPL": {
                "symbol": "AAPL",
                "status": "ok",
                "name": "Apple Inc.",
                "currency": "USD",
                "exchange": "NASDAQ",
                "asset_type": "stock",  # 統一メトリクス: asset_type追加
                "current_price": 150.0,
                "volume": 1000000,
                "market_cap": 2500000000000,
                "previous_close": 148.0,
                "price_change": 2.0,
                "price_change_percent": 1.35,
                "timestamp": 1638360000,
            }
        }

        metrics_view = MetricsView(app_instance=mock_app)
        metrics_view.update_prometheus_metrics(stock_data)

        data = stock_data["AAPL"]
        updated = {
            **data,
            "name": "Apple",
            "exchange": "XPAR",
            "currency": "EUR",
            "current_price": 0,
            "volume": None,
            "market_cap": None,
            "previous_close": None,
            "price_change": None,
            "price_change_percent": None,
            "timestamp": 1638361000,
        }
        metrics_view.update_prometheus_metrics({"AAPL": updated})
        samples = [
            sample
            for family in isolated_registry.collect()
            for sample in family.samples
        ]
        assert sorted((s.name, s.value) for s in samples) == [
            ("financial_fetch_status", 1),
            ("financial_last_updated_timestamp", 1638361000),
            ("financial_price_current", 0),
        ]
        price = next(s for s in samples if s.name == "financial_price_current")
        assert price.labels["name"] == "Apple"
        assert price.labels["currency"] == "EUR"
        assert price.labels["exchange"] == "XPAR"

        # 価格が残っている入力でも、失敗時は状態だけを公開する。
        failed = {**data, "status": "invalid_price"}
        metrics_view.update_prometheus_metrics({"AAPL": failed})
        [failure] = [
            sample
            for family in isolated_registry.collect()
            for sample in family.samples
        ]
        assert failure.name == "financial_fetch_status"
        assert failure.labels["status"] == "invalid_price"
        assert failure.value == 1

    def test_update_prometheus_metrics_with_exception(
        self, isolated_registry: CollectorRegistry
    ) -> None:
        """メトリクス更新時の例外処理をテストする."""
        from src.metrics_factory import MetricsFactory

        mock_app = Mock()

        # 独立したレジストリでMetricsFactoryを作成
        MetricsFactory(registry=isolated_registry)

        # メトリクスファクトリーで例外を発生させる
        mock_metrics_factory = Mock()
        mock_error_metric = Mock()

        def get_metric_side_effect(metric_name: str) -> Mock | None:
            if metric_name == "financial_fetch_errors":  # 統一メトリクス名
                return mock_error_metric
            else:
                raise Exception("Metric error")

        mock_metrics_factory.get_metric.side_effect = get_metric_side_effect

        stock_data = {
            "AAPL": {
                "symbol": "AAPL",
                "status": "ok",
                "name": "Apple Inc.",
                "exchange": "NASDAQ",
                "asset_type": "stock",  # 統一メトリクス: asset_type追加
            }
        }

        mock_app.metrics_factory = mock_metrics_factory
        metrics_view = MetricsView(app_instance=mock_app)
        with patch("src.metrics_view.logger") as mock_logger:
            # 例外が発生しても処理が継続することを確認
            metrics_view.update_prometheus_metrics(stock_data)

            # エラーログが出力されたか確認
            mock_logger.error.assert_called()

    def test_get_method_with_default_symbols(
        self, request_context: Generator[None], isolated_registry: CollectorRegistry
    ) -> None:
        """デフォルトシンボルでのgetメソッドをテストする."""
        from src.metrics_factory import MetricsFactory

        mock_app = Mock()
        mock_fetcher = Mock()
        mock_app.fetcher = mock_fetcher

        # モック株価データ
        mock_stock_data = {
            "AAPL": {"symbol": "AAPL", "status": "ok", "current_price": 150.0},
        }
        mock_fetcher.get_stock_data.return_value = mock_stock_data

        # 独立したレジストリでMetricsFactoryを作成
        metrics_factory = MetricsFactory(registry=isolated_registry)
        mock_app.metrics_factory = metrics_factory

        metrics_view = MetricsView(app_instance=mock_app)

        with patch("src.base_view.request") as mock_request:
            with patch("src.metrics_view.generate_latest") as mock_generate:
                mock_args = MagicMock()
                mock_args.getlist.return_value = []
                mock_args.get.return_value = ""
                mock_args.__contains__.return_value = False  # No symbols parameter
                mock_request.args = mock_args
                mock_generate.return_value = b"# Prometheus metrics"

                # update_prometheus_metricsをモック
                with patch.object(
                    metrics_view, "update_prometheus_metrics"
                ) as mock_update:
                    result = metrics_view.get()

                    # デフォルトシンボルで呼ばれたか確認
                    mock_fetcher.get_stock_data.assert_called_once_with(
                        [
                            "AAPL",
                            "GOOGL",
                            "MSFT",
                            "TSLA",
                            "^GSPC",
                            "^NDX",
                            "998405.T",
                            "^N225",
                            "BTC-USD",
                        ]
                    )
                    mock_update.assert_called_once_with(mock_stock_data)

                    # レスポンスを確認
                    assert result[0] == "# Prometheus metrics"
                    assert result[1] == 200
                    assert result[2]["Content-Type"] == "text/plain; charset=utf-8"

    def test_get_method_with_custom_symbols(
        self, request_context: Generator[None], isolated_registry: CollectorRegistry
    ) -> None:
        """カスタムシンボルでのgetメソッドをテストする."""
        mock_app = Mock()
        mock_fetcher = Mock()
        mock_app.fetcher = mock_fetcher
        mock_fetcher.get_stock_data.return_value = {}

        metrics_view = MetricsView(app_instance=mock_app)

        with patch("src.base_view.request") as mock_request:
            with patch("src.metrics_view.generate_latest") as mock_generate:
                mock_args = MagicMock()
                mock_args.getlist.return_value = ["NVDA,AMD"]
                mock_args.get.return_value = "NVDA,AMD"
                mock_args.__contains__.return_value = True
                mock_request.args = mock_args
                mock_generate.return_value = b"# Metrics"

                with patch.object(metrics_view, "update_prometheus_metrics"):
                    metrics_view.get()

                    mock_fetcher.get_stock_data.assert_called_once_with(["NVDA", "AMD"])

    def test_get_method_with_array_symbols(
        self, request_context: Generator[None], isolated_registry: CollectorRegistry
    ) -> None:
        """配列シンボルでのgetメソッドをテストする."""
        mock_app = Mock()
        mock_fetcher = Mock()
        mock_app.fetcher = mock_fetcher
        mock_fetcher.get_stock_data.return_value = {}

        metrics_view = MetricsView(app_instance=mock_app)

        with patch("src.base_view.request") as mock_request:
            with patch("src.metrics_view.generate_latest") as mock_generate:
                mock_args = MagicMock()
                mock_args.getlist.return_value = ["TSLA", "META"]
                mock_args.__contains__.return_value = True
                mock_request.args = mock_args
                mock_generate.return_value = b"# Metrics"

                with patch.object(metrics_view, "update_prometheus_metrics"):
                    metrics_view.get()

                    mock_fetcher.get_stock_data.assert_called_once_with(
                        ["TSLA", "META"]
                    )

    def test_get_method_with_exception(
        self, request_context: Generator[None], isolated_registry: CollectorRegistry
    ) -> None:
        """getメソッドでの例外処理をテストする."""
        mock_app = Mock()
        mock_fetcher = Mock()
        mock_app.fetcher = mock_fetcher
        mock_fetcher.get_stock_data.side_effect = Exception("Fetch error")

        metrics_view = MetricsView(app_instance=mock_app)

        with patch("src.base_view.request") as mock_request:
            with patch("src.metrics_view.generate_latest") as mock_generate:
                with patch("src.metrics_view.logger") as mock_logger:
                    mock_args = MagicMock()
                    mock_args.getlist.return_value = ["AAPL"]
                    mock_args.__contains__.return_value = True
                    mock_request.args = mock_args
                    mock_generate.return_value = b"# Error metrics"

                    result = metrics_view.get()

                    # エラーログが出力されたか確認
                    mock_logger.error.assert_called()

                    # エラーレスポンスを確認
                    assert result[1] == 500

    def test_get_method_with_mixed_parameters(
        self, request_context: Generator[None], isolated_registry: CollectorRegistry
    ) -> None:
        """混合パラメータでのgetメソッドをテストする."""
        mock_app = Mock()
        mock_fetcher = Mock()
        mock_app.fetcher = mock_fetcher
        mock_fetcher.get_stock_data.return_value = {}

        metrics_view = MetricsView(app_instance=mock_app)

        with patch("src.base_view.request") as mock_request:
            with patch("src.metrics_view.generate_latest") as mock_generate:
                mock_args = MagicMock()
                # カンマ区切りと配列の混合
                mock_args.getlist.return_value = ["AAPL,GOOGL", "MSFT"]
                mock_args.__contains__.return_value = True
                mock_request.args = mock_args
                mock_generate.return_value = b"# Metrics"

                with patch.object(metrics_view, "update_prometheus_metrics"):
                    metrics_view.get()

                    # 重複を除去して順序を保持した結果を期待
                    mock_fetcher.get_stock_data.assert_called_once_with(
                        ["AAPL", "GOOGL", "MSFT"]
                    )

    def test_get_method_with_duplicate_symbols(
        self, request_context: Generator[None], isolated_registry: CollectorRegistry
    ) -> None:
        """重複シンボルでのgetメソッドをテストする."""
        mock_app = Mock()
        mock_fetcher = Mock()
        mock_app.fetcher = mock_fetcher
        mock_fetcher.get_stock_data.return_value = {}

        metrics_view = MetricsView(app_instance=mock_app)

        with patch("src.base_view.request") as mock_request:
            with patch("src.metrics_view.generate_latest") as mock_generate:
                mock_args = MagicMock()
                # 重複したシンボルを含む
                mock_args.getlist.return_value = ["AAPL,GOOGL,AAPL", "GOOGL"]
                mock_args.__contains__.return_value = True
                mock_request.args = mock_args
                mock_generate.return_value = b"# Metrics"

                with patch.object(metrics_view, "update_prometheus_metrics"):
                    metrics_view.get()

                    # 重複を除去して順序を保持した結果を期待
                    mock_fetcher.get_stock_data.assert_called_once_with(
                        ["AAPL", "GOOGL"]
                    )

    def test_inheritance_from_base_view(self) -> None:
        """BaseViewからの継承をテストする."""
        from src.base_view import BaseView

        assert issubclass(MetricsView, BaseView)

    def test_get_method_with_clear_parameter(
        self, app: Flask, isolated_registry: CollectorRegistry
    ) -> None:
        """clearパラメータ付きでのメトリクス取得をテストする."""
        with app.test_request_context("/?symbols=AAPL&clear=true"):
            with patch("src.config.config.AUTO_CLEAR_METRICS", False):
                # 独立したレジストリでMetricsFactoryを作成
                from src.metrics_factory import MetricsFactory

                metrics_factory = MetricsFactory(registry=isolated_registry)

                # Mockアプリケーションにfetcherとmetrics_factoryを設定
                mock_app = Mock()
                mock_app.metrics_factory = metrics_factory
                mock_app.fetcher.get_stock_data.return_value = {
                    "AAPL": {
                        "symbol": "AAPL",
                        "status": "ok",
                        "asset_type": "stock",
                        "name": "Apple Inc.",
                        "current_price": 150.0,
                        "currency": "USD",
                        "exchange": "NASDAQ",
                        "volume": 1000000,
                        "market_cap": 2500000000000,
                        "pe_ratio": 25.5,
                        "dividend_yield": 0.005,
                        "fifty_two_week_high": 180.0,
                        "fifty_two_week_low": 120.0,
                        "previous_close": 148.0,
                        "price_change": 2.0,
                        "price_change_percent": 1.35,
                        "timestamp": 1638360000,
                    }
                }

                view = MetricsView(app_instance=mock_app)

                with patch.object(
                    view.app.metrics_factory, "clear_all_metrics"
                ) as mock_clear:
                    response, status_code, headers = view.get()

                    # メトリクスクリアが呼ばれたことを確認
                    mock_clear.assert_called_once()

                    assert status_code == 200
                    assert headers["Content-Type"] == "text/plain; charset=utf-8"

    def test_get_method_with_auto_clear_config(
        self, app: Flask, isolated_registry: CollectorRegistry
    ) -> None:
        """AUTO_CLEAR_METRICS設定でのメトリクス取得をテストする."""
        with app.test_request_context("/?symbols=AAPL"):
            with patch("src.config.config.AUTO_CLEAR_METRICS", True):  # 自動クリア有効
                # 独立したレジストリでMetricsFactoryを作成
                from src.metrics_factory import MetricsFactory

                metrics_factory = MetricsFactory(registry=isolated_registry)

                # Mockアプリケーションにfetcherとmetrics_factoryを設定
                mock_app = Mock()
                mock_app.metrics_factory = metrics_factory
                mock_app.fetcher.get_stock_data.return_value = {
                    "AAPL": {
                        "symbol": "AAPL",
                        "status": "ok",
                        "asset_type": "stock",
                        "name": "Apple Inc.",
                        "current_price": 150.0,
                        "currency": "USD",
                        "exchange": "NASDAQ",
                        "volume": 1000000,
                        "market_cap": 2500000000000,
                        "pe_ratio": 25.5,
                        "dividend_yield": 0.005,
                        "fifty_two_week_high": 180.0,
                        "fifty_two_week_low": 120.0,
                        "previous_close": 148.0,
                        "price_change": 2.0,
                        "price_change_percent": 1.35,
                        "timestamp": 1638360000,
                    }
                }

                view = MetricsView(app_instance=mock_app)

                with patch.object(
                    view.app.metrics_factory, "clear_all_metrics"
                ) as mock_clear:
                    response, status_code, headers = view.get()

                    # 自動クリアが呼ばれたことを確認
                    mock_clear.assert_called_once()

                    assert status_code == 200
                    assert headers["Content-Type"] == "text/plain; charset=utf-8"

    def test_get_method_without_clear(
        self, app: Flask, isolated_registry: CollectorRegistry
    ) -> None:
        """クリアパラメータなしでのメトリクス取得をテストする."""
        with app.test_request_context("/?symbols=AAPL"):
            with patch("src.config.config.AUTO_CLEAR_METRICS", False):  # 自動クリア無効
                # MockアプリケーションにfetcherAttributeを追加
                mock_app = Mock()

                # 独立したレジストリでMetricsFactoryを作成
                from src.metrics_factory import MetricsFactory

                metrics_factory = MetricsFactory(registry=isolated_registry)
                mock_app.metrics_factory = metrics_factory

                mock_app.fetcher.get_stock_data.return_value = {
                    "AAPL": {
                        "symbol": "AAPL",
                        "status": "ok",
                        "asset_type": "stock",
                        "name": "Apple Inc.",
                        "current_price": 150.0,
                        "currency": "USD",
                        "exchange": "NASDAQ",
                        "volume": 1000000,
                        "market_cap": 2500000000000,
                        "pe_ratio": 25.5,
                        "dividend_yield": 0.005,
                        "fifty_two_week_high": 180.0,
                        "fifty_two_week_low": 120.0,
                        "previous_close": 148.0,
                        "price_change": 2.0,
                        "price_change_percent": 1.35,
                        "timestamp": 1638360000,
                    }
                }

                view = MetricsView(app_instance=mock_app)

                with patch.object(
                    view.app.metrics_factory, "clear_all_metrics"
                ) as mock_clear:
                    response, status_code, headers = view.get()

                    # メトリクスクリアが呼ばれていないことを確認
                    mock_clear.assert_not_called()

                    assert status_code == 200
                    assert headers["Content-Type"] == "text/plain; charset=utf-8"

    def test_get_method_with_force_clear_parameter(
        self, app: Flask, isolated_registry: CollectorRegistry
    ) -> None:
        """force_clearパラメータでのメトリクスクリアをテストする."""
        with app.test_request_context("/?symbols=AAPL&force_clear=true"):
            with patch("src.config.config.AUTO_CLEAR_METRICS", False):  # 自動クリア無効
                # MockアプリケーションにfetcherAttributeを追加
                mock_app = Mock()

                # 独立したレジストリでMetricsFactoryを作成
                from src.metrics_factory import MetricsFactory

                metrics_factory = MetricsFactory(registry=isolated_registry)
                mock_app.metrics_factory = metrics_factory

                mock_app.fetcher.get_stock_data.return_value = {
                    "AAPL": {
                        "symbol": "AAPL",
                        "status": "ok",
                        "name": "Apple Inc.",
                        "current_price": 150.0,
                        "currency": "USD",
                        "exchange": "NASDAQ",
                        "asset_type": "stock",
                        "volume": 1000000,
                        "market_cap": 2500000000000,
                        "previous_close": 148.0,
                        "price_change": 2.0,
                        "price_change_percent": 1.35,
                        "timestamp": 1638360000,
                    }
                }

                view = MetricsView(app_instance=mock_app)

                with patch.object(
                    view.app.metrics_factory, "clear_all_metrics"
                ) as mock_clear:
                    response, status_code, headers = view.get()

                    # force_clearパラメータによりメトリクスクリアが呼ばれることを確認
                    mock_clear.assert_called_once()

                    assert status_code == 200
                    assert headers["Content-Type"] == "text/plain; charset=utf-8"

    def test_get_clear_flags_method(self, app: Flask) -> None:
        """_get_clear_flagsメソッドをテストする."""
        mock_app = Mock()
        view = MetricsView(app_instance=mock_app)

        # force_clear=trueの場合
        with app.test_request_context("/?force_clear=true"):
            with patch("src.config.config.AUTO_CLEAR_METRICS", False):
                url_clear, force_clear_metrics, auto_clear, clear_metrics = (
                    view._get_clear_flags()
                )

                assert url_clear is False
                assert force_clear_metrics is True
                assert auto_clear is False
                assert clear_metrics is True

        # clear=trueの場合
        with app.test_request_context("/?clear=true"):
            with patch("src.config.config.AUTO_CLEAR_METRICS", False):
                url_clear, force_clear_metrics, auto_clear, clear_metrics = (
                    view._get_clear_flags()
                )

                assert url_clear is True
                assert force_clear_metrics is False
                assert auto_clear is False
                assert clear_metrics is True

        # auto_clear=trueの場合
        with app.test_request_context("/"):
            with patch("src.config.config.AUTO_CLEAR_METRICS", True):
                url_clear, force_clear_metrics, auto_clear, clear_metrics = (
                    view._get_clear_flags()
                )

                assert url_clear is False
                assert force_clear_metrics is False
                assert auto_clear is True
                assert clear_metrics is True

        # 全てfalseの場合
        with app.test_request_context("/"):
            with patch("src.config.config.AUTO_CLEAR_METRICS", False):
                url_clear, force_clear_metrics, auto_clear, clear_metrics = (
                    view._get_clear_flags()
                )

                assert url_clear is False
                assert force_clear_metrics is False
                assert auto_clear is False
                assert clear_metrics is False

    def test_deprecated_only_requested_parameter_removed(self, app: Flask) -> None:
        """非推奨のonly_requestedパラメータが削除されたことをテストする."""
        mock_app = Mock()
        view = MetricsView(app_instance=mock_app)

        # only_requestedパラメータは無視される（force_clearに置き換えられた）
        with app.test_request_context("/?only_requested=true"):
            with patch("src.config.config.AUTO_CLEAR_METRICS", False):
                url_clear, force_clear_metrics, auto_clear, clear_metrics = (
                    view._get_clear_flags()
                )

                assert url_clear is False
                assert force_clear_metrics is False  # only_requestedは無視される
                assert auto_clear is False
                assert clear_metrics is False  # 結果として全てfalse
