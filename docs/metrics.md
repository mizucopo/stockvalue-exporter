# Prometheus メトリクスと監視

公開される主なメトリクスは次のとおりです。

| メトリクス | 説明 |
| --- | --- |
| `financial_fetch_status` | 銘柄の取得状態（ラベルは `symbol`、`asset_type`、`status`） |
| `financial_price_current` | 現在価格、レート、または値 |
| `financial_volume_current` | 出来高 |
| `financial_previous_close` | 前日終値 |
| `financial_price_change` | 前日終値からの変動額 |
| `financial_price_change_percent` | 前日終値からの変動率 |
| `financial_market_cap` | 時価総額 |
| `financial_last_updated_timestamp` | 現在価格を取得した時刻（Unix 秒） |
| `financial_fetch_errors_total` | メトリクス消去後のデータ取得エラー数（デバッグ用） |
| `financial_fetch_duration_seconds` | データ取得時間（デバッグ用） |

メトリクスには、対象に応じて `symbol`、`name`、`currency`、`exchange`、`asset_type` などのラベルが付与されます。

### 銘柄ごとの取得失敗を監視する

Prometheus の `up` はスクレイプの成否を示します。`up` が 1 でも、個々の銘柄の取得に失敗することがあります。
取得に失敗した銘柄は、次の PromQL で検出できます。

```promql
financial_fetch_status{status!="ok"} == 1
```

`financial_fetch_status` は `ENVIRONMENT=production` でも有効です。銘柄ごとに現在の状態の系列だけを値 1 で公開します。

`AUTO_CLEAR_METRICS=false` の場合、今回指定した銘柄の古い状態・価格・更新時刻は消えますが、指定しなかった銘柄は以前の結果を保持します。
`clear=true` または `force_clear=true` を指定すると、全銘柄のメトリクスを消去してから更新します。
最新の取得状態を監視する銘柄は毎回指定してください。

2.x から更新する場合は、[旧版からの移行](migration.md)に沿って JSON の集計方法と監視ルールを見直してください。
