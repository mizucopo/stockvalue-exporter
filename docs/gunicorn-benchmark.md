# Gunicorn の運用と構成の比較

Docker イメージの既定値と、構成を変更するときに確認する測定結果をまとめます。

- [オフラインでの測定方法と出力の読み方](../benchmarks/gunicorn/README.md)

## Docker での運用

Docker イメージの既定では、Gunicorn は `gthread` の worker 1 個、スレッド 4 本で起動します。
worker のタイムアウトは 30 秒です。
コンテナは `appuser`（UID/GID `10001:10001`）で実行されます。
実行時に `/app` には書き込めません。キャッシュファイルの保存先は `/home/appuser/.cache` です。

### 銘柄データのキャッシュ

`/metrics` と `/api/stocks` は同じ worker 内で銘柄データのインメモリキャッシュを共有します。
[有効期間と最大件数](../README.md#設定)は環境変数で変更できます。
キャッシュは worker の再起動で失われ、別の worker やコンテナとは共有されません。
worker を増やすと、同じ銘柄の重複取得や Python・yfinance の常駐メモリが増える場合があります。
変更前に、実際の負荷で待ち時間、取得回数、メモリ使用量を比較してください。

### 同時リクエスト

- キャッシュにない銘柄は、プロセスごとに yfinance で 1 件ずつ取得します。
  待機後にキャッシュを再確認し、同じ銘柄なら先に取得した結果を共有します。
  [取得状態](../README.md#銘柄ごとの取得状態と欠測) が `ok` の結果だけをキャッシュします。
  取得失敗や現在価格の欠測・不正は、次のリクエストで再試行します。
- 取得中も、空きスレッドがあればキャッシュ済みの銘柄への `/api/stocks` や `/health` に応答できます。
  4 スレッドすべてが処理中またはロック待ちになると、`/health` も順番を待ちます。
- 同時に届いた `/metrics` のリクエストは、メトリクスの消去から出力まで順番に処理します。
  既定の `AUTO_CLEAR_METRICS=true` では、HTTP 200 の応答に含まれる価格系列は今回指定して取得に成功した銘柄に限られます。
  `false` でも、今回失敗した銘柄の価格系列は削除されます。`financial_fetch_status` は各銘柄を最後に指定した `/metrics` の結果を示します。
  パラメータの検証などで消去前にエラーが起きると、HTTP 400 や 500 の応答に直前の価格系列が残る場合があります。
  デバッグ用の取得時間とエラー数はプロセス内で共有し、同時に処理した `/api/stocks` の取得分も含む場合があります。
  メトリクスの消去時にリセットされるため、起動以来の累計やリクエスト単位の集計には使えません。

### タイムアウト

`--timeout 30` は Gunicorn が worker からの生存通知を 30 秒間受け取れないときに worker を再起動する設定です。
`gthread` は通信待ちでも通知を送るため、HTTP リクエストが 30 秒を超えて続くことがあります。
yfinance のタイムアウトは個々の通信に適用されます。複数の通信や銘柄の取得にはさらに時間がかかります。

Prometheus の `scrape_timeout` はキャッシュが空のときの取得時間を実測して設定し、
必要に応じて銘柄数を減らしてください。クライアント側でタイムアウトした後も、サーバー側の取得処理が続くことがあります。

### 1 sync worker での起動例

既定のコンテナを停止してから、次のコマンドで起動します。
この構成では、外部との通信を待つ間、ほかのリクエストも待機します。

```bash
docker run --rm -p 9100:9100 mizucopo/stockvalue-exporter:latest \
  gunicorn --workers 1 --worker-class sync --threads 1 --timeout 30 \
  --bind 0.0.0.0:9100 --chdir /app src.main:web
```

## 選定

通常の scrape、API、ヘルスチェックを同時に受け付ける小規模な用途を想定し、1 worker・4 スレッドの `gthread` を選んだ。
4 sync に比べて常駐メモリと銘柄の重複取得を減らし、1 sync で発生した通信待ち中の
キャッシュ済み API とヘルスチェックの遅延を避けられた。
無修正のスレッド構成では二重取得と価格系列の混在を再現したため、キャッシュミス時の取得と scrape の出力をロックで保護した。
キャッシュにない異なる銘柄を大量に並列取得する場合の処理能力は、この測定からは判断できない。

## 環境と方法

2026-10-13に最新main `71df6b9ce4e2c370983b5e154a122b42266f5093` をbaselineとして測定。
PR #91の削除を含むbaseから分離し、依存・version・Yahoo取得手順は変更していない。
Python 3.14.8、Gunicorn 26.2.0、yfinance 1.7.0、prometheus-client 0.22.1。
Docker Desktop上のLinux arm64、各コンテナ2 CPU / 512 MiB、UID/GID 10001:10001。
比較時のimage IDは次のとおり。

- baseline: `sha256:a3f0926e1d95786b8e78b57c539e4c5c20ce918f07c67e1988c5e2b346fd401c`
- 修正候補: `sha256:d4dc14e17e4f19cd5577f30d14163ce0bd395c6738441ddad5cb65f4b9d0b047`

各imageの4 sync / 1 sync / 1 gthread・4threadsを各3回、別コンテナで逐次測定した。
実際の `src.main:web`・Ticker生成・fetcher・LRUCache・HTTP view・registryを使い、
`Ticker.info` だけ固定の辞書と遅延へ差し替える。通常の遅延は1銘柄100ms。
観測用のPID headerとcache lookup/fetch開始・終了の記録を追加している。
`--network none` とPython socket guardで外部取得を防ぐ。実Yahooリクエストは0件。

idleは全workerのimport完了後に測定。server RSSはmaster＋workerの合計であり、
共有pageを重複計上する。cgroup memoryにはコンテナ内の小さなHTTP測定プロセスも
含まれる。workload中は20ms間隔で採取し、cgroupのlifetime peakも終了時点で読む。
これらは意味が異なるため、RSS合計をコンテナの物理使用量として扱わない。

表は3回の中央値。warm応答は各回8要求の中央値を使い、全workerへ事前にcacheを
入れる。観測用ファイルI/Oも応答時間に含む。数msの差を性能順位とは解釈しない。

## メモリと応答時間

| 測定 | 現行4 sync | 無修正1 sync | 無修正1×4threads | 修正後1×4threads |
| --- | ---: | ---: | ---: | ---: |
| idle server RSS合計 (MiB) | 493.79 | 143.32 | 144.02 | 144.12 |
| idle cgroup memory (MiB) | 342.01 | 113.50 | 114.04 | 113.91 |
| workload中server RSS最大 (MiB) | 495.80 | 143.87 | 144.56 | 144.56 |
| workload中cgroup current最大 (MiB) | 344.54 | 115.00 | 115.14 | 115.33 |
| 終了時cgroup lifetime peak (MiB) | 344.54 | 119.29 | 119.58 | 119.76 |
| warm `/api/stocks` (ms) | 0.73 | 1.17 | 1.26 | 0.75 |
| warm `/metrics` (ms) | 1.28 | 1.24 | 1.56 | 1.30 |
| cold default 9銘柄scrape (ms) | 949.93 | 936.35 | 945.75 | 946.78 |
| cold最大12銘柄scrape (ms) | 1258.48 | 1247.66 | 1260.84 | 1256.66 |
| 1.2秒のcold API中、cached API (ms) | 1.45 | 1200.12 | 2.18 | 1.38 |
| 同じcold API中、`/health` (ms) | 1.01 | 1200.60 | 1.74 | 1.02 |

修正後1×4threadsのidle cgroupは現行比約66.7%減、RSS合計は約70.8%減。
idle cgroupの3回rangeは現行341.84–342.54 MiB、修正後113.77–114.10 MiB。
master RSSは約26.5 MiB、worker単体は約117 MiB。1 syncも同程度のメモリになるが、
通信待ち中にcached APIとhealthが待つため、通常のscrape＋API用途の既定には選ばない。

修正コードでも4 sync / 1 syncを各3回再測定した。idle cgroupは341.96 / 113.63 MiB、
warm APIは0.89 / 1.04ms、warm metricsは1.21 / 1.19ms、同時coldのfetchは4 / 1回。
1 syncのcached API待ちは1198.11msで、構成上の差は同じだった。

scrapeのHTTP送信直前からbody読取完了までの専用samplerでも補足測定した。
開始・終了snapshotと20ms周期、各scrape41–56 samples。次の表は各構成**1回**の
補足値で、上の3回中央値とは別の実験。値はserver RSS peak / cgroup current最大。

| 構成 | cold 9銘柄中 (MiB) | cold 12銘柄中 (MiB) |
| --- | ---: | ---: |
| 現行4 sync | 497.53 / 343.71 | 497.71 / 344.03 |
| 無修正1 sync | 144.20 / 114.64 | 144.28 / 114.80 |
| 無修正1×4threads | 144.39 / 114.84 | 144.47 / 115.21 |
| 修正後1×4threads | 144.55 / 114.54 | 144.61 / 114.92 |

## cache・fetchと同時要求

| シナリオ | 現行4 sync | 無修正1 sync | 無修正1×4threads | 修正後1×4threads |
| --- | --- | --- | --- | --- |
| 同一銘柄8連続要求のfetch回数（各run） | 2 / 2 / 1 | 1 / 1 / 1 | 1 / 1 / 1 | 1 / 1 / 1 |
| 上記lookup hit / miss | 6/2・6/2・7/1 | 各7/1 | 各7/1 | 各7/2 |
| 同一cold銘柄4同時要求のfetch回数 | 各4 | 各1 | 各4 | 各1 |
| 上記lookup hit / miss | 各0/4 | 各3/1 | 各0/4 | 各3/5 |
| warm API / metricsのfetch回数 | 0 | 0 | 0 | 0 |
| 異なる銘柄4同時scrape、全応答分離 | 3/3 runs | 3/3 runs | 0/3 runs | 3/3 runs |

4 syncの8連続要求はacceptの偏りで全workerに分散しない場合がある。
同時cold要求では異なる4 PIDが同じ銘柄を各1回取得した。cacheはworker間で共有されず、
1プロセス化後は1回の取得結果を全4要求が共有した。
修正後のlookup missには取得ロック内の再確認も含まれる。lookup回数とfetch回数を
混同しない。同時coldでは最初の4 miss＋取得者の再確認miss1、待機者のhit3になる。
全runのdefault9 / 最大12銘柄scrapeはfetch9 / 12回と要求銘柄集合を検査した。
benchmarkの価格数値の検査はAPI応答に対して行う。scrapeの価格数値は既存の
HTTP契約テストと追加の競合テストで検査し、9 / 12銘柄benchmarkでは検査していない。

安全策はLRU public操作のロックとsnapshot反復、プロセス共通のcold取得ロック・
取得前のcache再確認、scrape全体のロック。価格・JSON形式・TTL・LRUの上限は維持する。
debug系列は個々のPrometheus操作として保護されるが、同時API取得を含み得る。
従来どおりscrapeのclearでresetされ、要求全体の厳密なsnapshotや永続累計ではない。

## timeout

新しいコンテナで `--timeout 2` と5秒遅延の単一銘柄を各3回測定した。
4 syncは2.13–2.18秒、1 syncは2.45–2.93秒でHTTP 500となり、worker PIDが変わった。
各runで `WORKER TIMEOUT` を1件確認し、その後のhealthは200へ復旧した。
修正後gthreadは5.006–5.009秒で200、worker再生成・timeout logなしだった。

Gunicorn 26.2.0の `config.py` にあるtimeout定義と `workers/gthread.py` のheartbeatを
インストール済みソースでも確認した。既定30秒はworker無応答の監視として維持し、
HTTP要求の期限とは扱わない。syncの要求打切りとgthreadのheartbeat監視は異なる。
requestsの中断や銘柄全体のdeadlineは追加していない。yfinanceのHTTP timeoutは
個々の通信に適用され、複数通信・複数銘柄の合計時間はこれより長くなり得る。
測定当時の `REQUEST_TIMEOUT_SECONDS` / `MAX_RETRIES` はfetcherへ渡されておらず、
取得動作に影響しなかった。これらの未使用設定はIssue #102で削除した。

## 再現手順

```bash
mkdir -p /tmp/issue73-baseline-source
git archive 71df6b9ce4e2c370983b5e154a122b42266f5093 | tar -x -C /tmp/issue73-baseline-source
docker build -t stockvalue-exporter:issue-73-baseline /tmp/issue73-baseline-source
docker build -t stockvalue-exporter:issue-73-candidate .
uv run --frozen python benchmarks/gunicorn/run.py \
  --image stockvalue-exporter:issue-73-baseline \
  --output /tmp/issue-73-baseline.json --repeats 3
uv run --frozen python benchmarks/gunicorn/run.py \
  --image stockvalue-exporter:issue-73-candidate \
  --output /tmp/issue-73-candidate.json --repeats 3
```

測定は同時に走らせず、JSONの `runs` が9件で `harness_error` がないことを確認する。
JSONには各PIDのRSS、cache lookupとfetch、要求ごとの応答時間、応答分離結果、
worker再起動とtimeout log数を保存する。
現在のハーネスはcold 9 / 12銘柄の `result.scrape_memory` に専用samplerの結果も
保存する。補足実験は同じコマンドを別output先と `--repeats 1` で実行した。

## 回帰検証と実環境の区別

変更前120 tests（coverage 92.81%）、変更後130 tests（93.94%）、Ruff check / format、
mypy、80% coverage gateを検証。
競合テストは変更前に7件が失敗し、修正後は通過した。cache反復・eviction、coldの
二重取得、異なるfetcherの共有session利用、取得例外後のlock解放、cached取得、
自動・明示・強制clearでの価格系列分離、400 / 500時の出力、healthを検査した。
既存の全資産タイプのJSON・メトリクス契約と、PR #91の削除も維持している。

Dockerは実際のLinux imageで起動・測定するが、金融データはfixtureである。
実Yahooの応答時間・rate limit、native curlの一時メモリ、実運用scrapeの分布や
production負荷は測っていない。fixtureのfetch1回は `Ticker.info` 1回を意味し、
YahooへのHTTPリクエスト1回とは限らない。yfinanceの共有session利用は直列化するが、
その内部のthread safetyをfixtureだけで証明したとは扱わない。
公開前のproduction環境での負荷確認は、別の実環境確認として扱う。
