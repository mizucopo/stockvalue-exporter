# JSON API と取得状態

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

### 銘柄ごとの取得状態と欠測

両エンドポイントとも、銘柄の一部または全部で取得に失敗しても HTTP 200 を返します。
`/api/stocks` では `data` 内の各銘柄の `status`、`/metrics` では `financial_fetch_status` の `status` ラベルで結果を確認できます。

| `status` | 意味 |
| --- | --- |
| `ok` | 有効な現在価格を取得しました。実際の 0 とキャッシュからの取得も含みます。 |
| `fetch_error` | 取得時に例外が発生したか、応答が空または辞書形式以外でした。 |
| `invalid_price` | 応答に有効な現在価格がありませんでした。 |

全資産で現在価格を必須とし、`currentPrice`、`regularMarketPrice` の順に最初の有限な数値を使います。
文字列、真偽値、`null`、NaN、無限大は使いません。
失敗した銘柄の金融データと更新時刻は JSON では `null` になり、Prometheus では該当する系列が消えます。
他の銘柄の正常な結果は引き続き取得できます。

成功時も、欠測や対象外の項目は同様に扱います。

- 前日終値がなければ変動額と変動率も欠測です。前日終値が 0 の場合は変動額だけを計算します。
- 出来高は株式・指数・暗号資産、時価総額は株式・暗号資産が対象です。
- JSON の最上位の `timestamp` は応答の生成時刻です。銘柄ごとの `timestamp` は現在価格を取得した時刻（Unix 秒）です。キャッシュから返す場合も取得時刻を維持します。

JSON を集計するときは、`status` が `ok` の銘柄だけを対象にしてください。
任意項目は項目ごとに `null` を除外し、実際の 0 は集計に含めます。

Prometheus での失敗監視は [Prometheus メトリクスと監視](metrics.md) を参照してください。
