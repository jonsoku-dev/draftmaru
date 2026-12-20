---
title: 構成と実行範囲
slug: /dev/architecture
sidebar_position: 2
description: Codex の作業準備、Figma ホストでの実行、ローカルの受領記録とグラフの関係を説明します。
---

Codex が依頼を受け付け、同じコンピューターのローカルリレーに作業を登録します。ユーザーが起動した Figma 開発プラグインのホストが準備済みの作業を実行し、Codex がローカルに保存された実際の読み取り結果と受領記録を確認します。

- **作業の準備** — `tools/figma_workspace.py` がユーザー所有の開発 ID で固定ワークスペースを作り、対象ファイル、ページ、作業リビジョンを指定したパッケージを準備します。
- **ローカルリレー** — `tools/figma_control.py` が認証済みセッションを確認し、対象ファイルへの作業を受け付け、実行結果を非公開ワークスペースに保存します。
- **Figma ホスト** — `figma-bridge/workspace_host.js` とネイティブ実行コードが現在のファイル、ページ、権限を確認し、許可された操作を実行します。
- **パネルビューアー** — `panel-ui/src/app.jsx` が Figma の iframe に状態と選択内容を表示します。`tools/plugin_panel.py` がオフライン用のアセットを組み込みます。
- **グラフ同期** — `tools/graph_sync.py` と `tools/figma_follow.py` が読み取り結果をグラフと照合し、許可された場合に対応する値を反映します。

## ファイルの範囲と結果の状態 {#file-scope-and-status}

実行できる操作は作業の種類ごとに決まります。たとえば `discover` は `read` に、`native-edit` は `read` と準備済み計画の `apply` に対応します。複数のファイルを開いている場合は、それぞれのセッションを指定できます。同じファイル内の処理は直列に実行されます。

`run --no-wait` の応答は作業の受付を示します。`status` で最終結果を確認し、`readback` を開いて対象と値を照合します。実行の成功、個々の項目の結果、デザインの承認、Web との一致には、それぞれ確認できる記録が必要です。[Codex リレーの仕様](https://github.com/jonsoku-dev/figma-flow/blob/main/specs/codex-relay/spec.md)

## グラフを基準に変更する {#graph-driven-changes}

要件、画面、コード、検証を安定した ID でつなぎます。機能を変えるときは、実際の利用場面に結び付いた受け入れ条件と該当する正本グラフを先に確認します。グラフ、Figma の読み取り結果、Web の実測値を比較するときは、同じ対象範囲と入力を使います。

逆同期は変更イベントを受け取り、Figma の現在値を再取得してグラフへの反映候補を作ります。受信できなかった区間、リスナーの停止、セッションやカーソルの不一致が見つかると、自動反映は確認待ちになります。Figma のバインディングを実際に変更するには、署名付きの作業を別途準備します。[ライブ変更同期の仕様](https://github.com/jonsoku-dev/figma-flow/blob/main/specs/live-change-sync/spec.md)

## v2.0 永続デーモンとマルチデバイスパイプライン {#daemon-and-device-pipeline}

- **永続デーモン・バイナリ保存** — `tools/figma_daemon.py` が WebSocket（`/control/ws`、`FFBL` バイナリフレーム）と UDS JSON-RPC（`tools/ff_rpc.py`）を処理し、`tools/blob_store.py` と `tools/dynamic_plan.py` が画像ブロブと署名付き再起動不要プランを管理します。`figma-bridge/native_fast_read.js` と `figma-bridge/device_overlay.js` はプラグインの `code.js` に同梱されます。
- **マルチデバイスファーム・照合・スタジオ** — `tools/device_farm.py`・`framework_adapters.py` が並列デバイス観測を実行し、`tools/design_device_diff.py`・`prototype_journey.py`・`device_review_studio.py`・`live_token_bridge.py` が3階層差分比較、ジャーニー生成、HMAC-SHA256 署名レシート、CSP 保護レビュー UI を提供します。[マルチデバイス検証仕様](https://github.com/jonsoku-dev/figma-flow/blob/main/specs/device-design-verify/spec.md)
