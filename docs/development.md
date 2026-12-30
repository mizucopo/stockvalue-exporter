# 開発・検査・リリース

ローカルでは Python と uv で起動できます。公開イメージと同じ条件で動作を確認するときは、Docker のビルド手順も参照してください。コマンドはリポジトリのルートで実行します。

## 作業の流れと関連文書

- [作業範囲と検証のルール](../AGENTS.md)
  - [パッケージ構成と Copier 更新時に維持する設定](../.codex/project.md)
  - [用語と設計方針を変更するとき](agents/domain.md)
  - [作業に使う共通スキルの選び方](agents/skills.md)
  - [README と詳細文書の整理](agents/readme.md)
- [Issue の選定と着手条件](agents/issue-tracker.md)
  - [ラベルの用途と保留条件](agents/triage-labels.md)
- [Python のテスト・静的解析・カバレッジ](../.codex/languages/python.md)
  - [Bandit のセキュリティ検査と指摘の確認](security-checks.md)
- [Docker のビルド入力とイメージ検証](docker-build-context.md)
- [PR の作成方針とリリース分類](../CONTRIBUTING.md)
  - [コミットする差分の確認](agents/commits.md)
  - [PR 本文のひな形](../.github/pull_request_template.md)
  - [既存コミットからの PR 作成](agents/create-pr.md)
  - [必須 CI と Codex レビューの確認](agents/codex-review.md)
- [バージョンの採番・公開と失敗時の復旧](release.md)

## ローカル開発

### 必要なもの

- Python 3.15 系（`.python-version` で指定）
- [uv](https://docs.astral.sh/uv/)
- Docker および Docker Compose（イメージをビルドする場合）

依存関係をインストールします。

```bash
uv sync --locked
uv run --frozen python --version
```

### 起動と検査

開発サーバーを起動します。

```bash
uv run python -m src.main
```

サーバーを停止するか別の端末を開き、テストと静的解析を実行します。

```bash
uv run --frozen task check
```

## Docker イメージのビルド

Compose の `prod` と `dev` はともに `linux/amd64` を指定しています。ベースイメージの Python を使い、uv による Python の追加ダウンロードを無効にしています。開発用イメージは本番用イメージを継承するため、次の順にビルドします。

```bash
docker compose build prod
docker compose build dev
```

PR では公開対象と同じ `linux/amd64` と `linux/arm64` の両方でイメージをビルドし、`/app/.venv` の Python が `.python-version` と一致すること、実行権限、`/health` の応答を確認します。

## リリース

Pull Request は squash merge します。`main` への push で `.github/workflows/docker-release.yml` が起動し、最新のマージ済み PR の `release:patch`・`release:minor`・`release:major` ラベルに応じて自動採番します。分類ラベルがない PR では公開をスキップします。

リリースでは、`pyproject.toml` を更新した採番コミットと同じソースから次を実行します。

- `linux/amd64` と `linux/arm64` の Docker イメージを Docker Hub へ公開
- 各イメージにバージョン番号のタグを付与し、最新の公開済み安定版だけに `latest` を付与
- バージョン番号をそのまま Git タグに使用（例 `2.1.35`）
- GitHub Release を作成

既存の `v2.1.34` 以前の Git タグはそのまま残ります。新しいタグを参照する自動処理では、先頭の `v` を外してください。Docker イメージのタグ形式は変わりません。

Docker Hub へのログインには、対象イメージの照会と公開ができるトークンを GitHub Actions のシークレット `DOCKERHUB_TOKEN` に登録してください。
