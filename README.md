# StockValue Exporter

StockValue Exporter は、Yahoo Finance から株式、指数、暗号資産、為替のデータを取得し、Prometheus 形式のメトリクスとして公開するエクスポーターです。金融データを確認するための JSON API も提供します。

## 主な機能

- 株式、指数、暗号資産、為替に対応
- Prometheus 形式のメトリクスを公開
- シンボルを指定できる JSON API
- API へのアクセスを抑えるインメモリキャッシュ
- Docker イメージによる実行

## クイックスタート

Docker で StockValue Exporter を起動します。

```bash
docker run --rm -p 9100:9100 mizucopo/stockvalue-exporter:latest
```

コンテナを起動したまま、別の端末でメトリクスを取得します。

```bash
curl "http://localhost:9100/metrics?symbols=AAPL,^N225,BTC-USD"
```

`financial_price_current` などの Prometheus 形式のメトリクスが返れば、起動は成功です。

同じ銘柄のデータを JSON でも確認できます（任意）。

```bash
curl "http://localhost:9100/api/stocks?symbols=AAPL,^N225,BTC-USD"
```

Gunicorn の設定例や、キャッシュ、同時リクエスト、タイムアウトに関する注意点は、[Docker での運用と測定結果](docs/gunicorn-benchmark.md#docker-での運用)を参照してください。

## API

| エンドポイント | 説明 |
| --- | --- |
| `GET /` | アプリケーションの稼働状態を返します。 |
| `GET /health` | ヘルスチェック結果を JSON で返します。 |
| `GET /version` | アプリケーションのバージョン情報を返します。 |
| `GET /metrics` | Prometheus 形式のメトリクスを返します。 |
| `GET /api/stocks` | 金融データを JSON で返します。 |

`/metrics` と `/api/stocks` は、`symbols` クエリパラメータを受け付けます。カンマ区切り、同名パラメータの繰り返し、またはその組み合わせで指定できます。

```bash
curl "http://localhost:9100/metrics?symbols=AAPL,MSFT"
curl "http://localhost:9100/metrics?symbols=AAPL&symbols=MSFT"
```

`symbols` を省略した場合は、設定されたデフォルトシンボルを使用します。重複したシンボルは、最初に現れた順序を保って除去されます。

## Prometheus の設定例

```yaml
scrape_configs:
  - job_name: stockvalue-exporter
    static_configs:
      - targets:
          - localhost:9100
    params:
      symbols:
        - AAPL,^N225,BTC-USD
```

公開される主なメトリクスは次のとおりです。

| メトリクス | 説明 |
| --- | --- |
| `financial_price_current` | 現在価格、レート、または値 |
| `financial_volume_current` | 出来高 |
| `financial_previous_close` | 前日終値 |
| `financial_price_change` | 前日終値からの変動額 |
| `financial_price_change_percent` | 前日終値からの変動率 |
| `financial_market_cap` | 時価総額 |
| `financial_last_updated_timestamp` | データの最終更新時刻 |
| `financial_fetch_errors_total` | メトリクス消去後のデータ取得エラー数 |
| `financial_fetch_duration_seconds` | データ取得時間 |

メトリクスには、対象に応じて `symbol`、`name`、`currency`、`exchange`、`asset_type` などのラベルが付与されます。

## 設定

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

旧環境変数 `REQUEST_TIMEOUT_SECONDS`、`MAX_RETRIES`、`METRICS_TTL_SECONDS` は無視されるため、設定から削除できます。
外部の Python コードで同名の `Config` 属性を直接参照している場合は、その参照も削除してください。
株価キャッシュの有効期間は引き続き `CACHE_TTL_SECONDS` で設定します。
取得のtimeout・retryを制御する代替設定はなく、yfinanceによる取得動作は従来どおりです。

環境変数は `docker run` の `-e` オプションで指定できます。

```bash
docker run --rm -p 9100:9100 \
  -e DEFAULT_SYMBOLS="AAPL,MSFT,^N225" \
  -e CACHE_TTL_SECONDS=300 \
  mizucopo/stockvalue-exporter:latest
```

## 開発

### 必要なもの

- Python 3.15 系（`.python-version` で指定）
- [uv](https://docs.astral.sh/uv/)
- Docker および Docker Compose（イメージをビルドする場合）

依存関係をインストールします。

```bash
uv sync --locked
uv run --frozen python --version
```

開発サーバーを起動します。

```bash
uv run python -m src.main
```

テストと静的解析を実行します。

```bash
uv run --frozen task check
```

Docker ではベースイメージの Python を使い、uv による Python の追加ダウンロードを無効にしています。開発用イメージは本番用イメージを継承するため、リポジトリのルートで次の順にビルドします。

```bash
docker compose build prod
docker compose build dev
```

PR では公開対象と同じ `linux/amd64` と `linux/arm64` の両方でイメージをビルドし、`/app/.venv` の Python が `.python-version` と一致すること、実行権限、`/health` の応答を確認します。

## リリース

Pull Request は squash merge します。`main` への push で `.github/workflows/docker-release.yml` が起動し、最新のマージ済み PR の `release:patch`・`release:minor`・`release:major` ラベルに応じて自動採番します。分類ラベルがない PR では公開をスキップします。

リリースでは、`pyproject.toml` を更新した採番コミットと同じソースから次を実行します。

- `linux/amd64` と `linux/arm64` のDockerイメージをDocker Hubへ公開
- `latest` とバージョン番号のDocker image tagを作成
- バージョン番号をそのまま Git タグに使用（例 `2.1.35`）
- GitHub Releaseを作成

既存の `v2.1.34` 以前の Git タグはそのまま残ります。新しいタグを参照する自動処理では、先頭の `v` を外してください。Docker イメージのタグ形式は変わりません。

Docker Hub へのログインには、対象イメージの照会と公開ができるトークンを GitHub Actions のシークレット `DOCKERHUB_TOKEN` に登録してください。

分類基準は [CONTRIBUTING.md](CONTRIBUTING.md#リリース分類)、設定と復旧手順は [docs/release.md](docs/release.md) を参照してください。

## ライセンス

このプロジェクトは [MIT License](LICENSE) の下で公開されています。
