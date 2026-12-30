# StockValue Exporter

StockValue Exporter は、Yahoo Finance から株式、指数、暗号資産、為替のデータを取得し、Prometheus 形式のメトリクスとして公開するエクスポーターです。金融データを確認するための JSON API も提供します。

## 主な機能

- 株式、指数、暗号資産、為替に対応
- Prometheus 形式のメトリクスを公開
- シンボルを指定できる JSON API
- API へのアクセスを抑えるインメモリキャッシュ
- Docker イメージによる実行

## ドキュメント

- [JSON API と取得状態](docs/api.md)
- [Prometheus メトリクスと監視](docs/metrics.md)
- [設定](docs/configuration.md)
- [Docker での運用と性能の測定](docs/gunicorn-benchmark.md) — Gunicorn の設定、キャッシュ、同時リクエスト、タイムアウト
- [旧版からの移行](docs/migration.md) — 廃止された環境変数と 3.0 での欠測値の扱い
- [開発・検査・リリース](docs/development.md) — ローカルでの起動、テスト、イメージのビルドと公開
- [MIT License](LICENSE) — 利用・再配布の条件

## クイックスタート

Docker で Linux コンテナを実行できる環境が必要です。公開イメージは `linux/amd64` と `linux/arm64` に対応しています。次のコマンドで起動し、ホストの 9100 番ポートからアクセスします。

```bash
docker run --rm -p 9100:9100 mizucopo/stockvalue-exporter:latest
```

コンテナを起動したまま、別の端末でメトリクスを取得します。

```bash
curl "http://localhost:9100/metrics?symbols=AAPL,^N225,BTC-USD"
```

`financial_fetch_status` が返れば、エクスポーターは起動しています。`status="ok"` の銘柄では `financial_price_current` も確認できます。

同じ銘柄のデータを JSON でも確認できます（任意）。

```bash
curl "http://localhost:9100/api/stocks?symbols=AAPL,^N225,BTC-USD"
```

キャッシュはメモリ上にあり、worker の再起動で失われます。Gunicorn の設定例と運用上の注意点は「Docker での運用と性能の測定」を参照してください。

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

詳しいメトリクスと取得失敗の監視は「Prometheus メトリクスと監視」、環境変数は「設定」を参照してください。
