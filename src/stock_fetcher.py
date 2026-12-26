"""株価データフェッチャーモジュール."""

import logging
import math
import time
from threading import Lock
from typing import Any

import yfinance as yf  # type: ignore[import-untyped]
from prometheus_client import Counter, Histogram

from .cache import LRUCache
from .symbol_classifier import AssetType, SymbolClassifier

logger = logging.getLogger(__name__)


class InvalidPriceError(ValueError):
    """取得したデータに有効な現在価格がない。"""


def _first_finite(*values: object) -> float | None:
    """候補から最初の有限な数値を返す。真偽値と数値文字列は除外する。"""
    for value in values:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        try:
            if math.isfinite(value):
                return value
        except OverflowError:
            # Prometheus の浮動小数点数で表現できない巨大な整数。
            continue
    return None


def _first_text(*values: object, default: str) -> str:
    """不正なメタデータを JSON やラベルに渡さない。"""
    for value in values:
        if isinstance(value, str) and value.strip():
            # 不正なサロゲートを含むラベルはスクレイプ全体の出力を妨げる。
            try:
                value.encode("utf-8")
            except UnicodeEncodeError:
                continue
            return value
    return default


class StockDataFetcher:
    """株価データを取得するクラス."""

    # yfinanceはプロセス内のsession/cookieを共有するため、cache missの取得を直列化。
    _fetch_lock = Lock()

    def __init__(
        self,
        financial_fetch_duration: Histogram | None = None,
        financial_fetch_errors: Counter | None = None,
    ) -> None:
        """株価データフェッチャーを初期化する.

        Args:
            financial_fetch_duration: フェッチ時間を計測するHistogramメトリクス
            financial_fetch_errors: エラー数を計測するCounterメトリクス
        """
        self.cache: LRUCache[dict[str, Any]] = LRUCache()
        self.financial_fetch_duration = financial_fetch_duration
        self.financial_fetch_errors = financial_fetch_errors

    def _calculate_price_changes(
        self, current_price: float, previous_close: float | None
    ) -> tuple[float | None, float | None]:
        """前日終値が 0 なら変動額だけを計算し、計算不能な値は欠測とする。"""
        if previous_close is None:
            return None, None
        change = _first_finite(current_price - previous_close)
        if change is None or previous_close == 0:
            return change, None
        return change, _first_finite(change / previous_close * 100)

    def _create_stock_data(
        self, symbol: str, info: dict[str, Any], asset_type: AssetType
    ) -> dict[str, Any]:
        """全資産で現在価格を必須とし、取得できた任意項目だけを含める。"""
        current_price = _first_finite(
            info.get("currentPrice"), info.get("regularMarketPrice")
        )
        if current_price is None:
            raise InvalidPriceError(f"No valid current price for symbol: {symbol}")
        previous_close = _first_finite(
            info.get("previousClose"), info.get("regularMarketPreviousClose")
        )
        price_change, price_change_percent = self._calculate_price_changes(
            current_price, previous_close
        )

        currency = SymbolClassifier.get_currency_for_symbol(symbol)
        exchange = SymbolClassifier.get_exchange_for_symbol(symbol)
        if asset_type == AssetType.STOCK:
            currency = _first_text(info.get("currency"), default=currency)
            exchange = _first_text(info.get("exchange"), default=exchange)

        return {
            "status": "ok",
            "symbol": symbol,
            "name": _first_text(
                info.get("longName"), info.get("shortName"), default=symbol
            ),
            "currency": currency,
            "exchange": exchange,
            "asset_type": asset_type.value,
            "current_price": current_price,
            "previous_close": previous_close,
            "price_change": price_change,
            "price_change_percent": price_change_percent,
            "volume": (
                _first_finite(info.get("volume"), info.get("regularMarketVolume"))
                if asset_type != AssetType.FOREX
                else None
            ),
            "market_cap": (
                _first_finite(info.get("marketCap"))
                if asset_type in (AssetType.STOCK, AssetType.CRYPTO)
                else None
            ),
            "timestamp": time.time(),
        }

    def _create_error_data(self, symbol: str, error: Exception) -> dict[str, Any]:
        """取得失敗時は銘柄と状態だけを示し、数値と更新時刻を欠測にする。"""
        return {
            "status": "invalid_price"
            if isinstance(error, InvalidPriceError)
            else "fetch_error",
            "symbol": symbol,
            "name": symbol,
            "currency": SymbolClassifier.get_currency_for_symbol(symbol),
            "exchange": SymbolClassifier.get_exchange_for_symbol(symbol),
            "asset_type": SymbolClassifier.get_asset_type(symbol).value,
            "current_price": None,
            "previous_close": None,
            "price_change": None,
            "price_change_percent": None,
            "volume": None,
            "market_cap": None,
            "timestamp": None,
        }

    def _get_currency_symbol(self, currency: str) -> str:
        """通貨コードに対応する通貨記号を取得する.

        Args:
            currency: 通貨コード (USD, JPY, EUR等)

        Returns:
            対応する通貨記号
        """
        currency_symbols = {
            "USD": "$",
            "JPY": "¥",
            "EUR": "€",
            "GBP": "£",
            "CNY": "¥",
            "KRW": "₩",
            "AUD": "A$",
            "CAD": "C$",
            "CHF": "CHF",
            "HKD": "HK$",
            "SGD": "S$",
        }
        return currency_symbols.get(currency.upper(), currency)

    def _record_metrics(
        self,
        symbol: str,
        asset_type: str,
        start_time: float,
        success: bool = True,
        error: Exception | None = None,
    ) -> None:
        """メトリクスを記録する.

        Args:
            symbol: 銘柄シンボル
            asset_type: 資産タイプ
            start_time: 開始時刻
            success: 成功フラグ
            error: エラー（失敗時）
        """
        if success and self.financial_fetch_duration:
            duration = time.time() - start_time
            self.financial_fetch_duration.labels(
                symbol=symbol, asset_type=asset_type
            ).observe(duration)
        elif not success and self.financial_fetch_errors and error:
            self.financial_fetch_errors.labels(
                symbol=symbol, error_type=type(error).__name__, asset_type=asset_type
            ).inc()

    def get_stock_data(self, symbols: list[str]) -> dict[str, Any]:
        """指定された銘柄の株価データ、為替レートデータ、指数データ、または暗号通貨データを取得する.

        Args:
            symbols: 取得する銘柄シンボル、為替ペア、指数、または暗号通貨のリスト

        Returns:
            銘柄別の株価データ、為替レートデータ、指数データ、または暗号通貨データ辞書
        """
        results = {}

        for symbol in symbols:
            start_time = time.time()

            try:
                # キャッシュチェック
                cached_data = self.cache.get(symbol)
                if cached_data is not None:
                    results[symbol] = cached_data
                    continue

                with self._fetch_lock:
                    # 待機中に別リクエストが取得していれば、その結果を共有する。
                    cached_data = self.cache.get(symbol)
                    if cached_data is not None:
                        results[symbol] = cached_data
                        continue

                    # Yahoo Finance APIから株価データ取得
                    ticker = yf.Ticker(symbol)
                    info = ticker.info

                    if not isinstance(info, dict) or not info:
                        raise ValueError(f"Invalid response for symbol: {symbol}")

                    # 資産タイプの判定
                    asset_type = SymbolClassifier.get_asset_type(symbol)

                    # 株価データ構造を作成
                    stock_data = self._create_stock_data(symbol, info, asset_type)

                    # キャッシュに保存
                    self.cache.put(symbol, stock_data)
                    results[symbol] = stock_data

                    # 成功メトリクス記録
                    self._record_metrics(
                        symbol, asset_type.value, start_time, success=True
                    )

                # 適切な通貨記号を取得
                currency_symbol = self._get_currency_symbol(stock_data["currency"])
                logger.info(
                    "Successfully fetched data for %s: %s%s",
                    symbol,
                    currency_symbol,
                    stock_data["current_price"],
                )

            except Exception as e:
                logger.error("Error fetching data for %s: %s", symbol, type(e).__name__)
                error_data = self._create_error_data(symbol, e)
                results[symbol] = error_data

                # エラーメトリクス記録
                self._record_metrics(
                    symbol, error_data["asset_type"], start_time, success=False, error=e
                )

        return results
