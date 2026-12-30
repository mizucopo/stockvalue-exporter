# 設定

主な環境変数は次のとおりです。

| 環境変数 | デフォルト | 説明 |
| --- | --- | --- |
| `DEFAULT_SYMBOLS` | `AAPL,GOOGL,MSFT,TSLA,^GSPC,^NDX,998405.T,^N225,BTC-USD` | `symbols` を省略した場合の対象 |
| `MAX_SYMBOLS_PER_REQUEST` | `12` | 1リクエストで指定できるシンボル数 |
| `CACHE_TTL_SECONDS` | `600` | キャッシュの有効期間（秒） |
| `CACHE_MAX_SIZE` | `100` | キャッシュの最大エントリ数 |
| `AUTO_CLEAR_METRICS` | `true` | リクエストごとに既存のメトリクスをクリアするかどうか |
| `LOG_LEVEL` | `INFO` | ログレベル |
| `ENVIRONMENT` | `development` | 実行環境。`production` ではデバッグ用メトリクスが既定で無効になります。 |
| `ENABLE_DEBUG_METRICS` | 実行環境による | 取得時間と取得エラーのメトリクスを有効にするかどうか |

環境変数は `docker run` の `-e` オプションで指定できます。

```bash
docker run --rm -p 9100:9100 \
  -e DEFAULT_SYMBOLS="AAPL,MSFT,^N225" \
  -e CACHE_TTL_SECONDS=300 \
  mizucopo/stockvalue-exporter:latest
```
