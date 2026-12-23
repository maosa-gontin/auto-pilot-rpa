先ほどの `README.md` は内部にコードブロック（`````）が含まれていたため、表示が途中で崩れていました。

全体を4つのバッククォート（``````）で囲み直しましたので、**枠の右上にあるコピーボタンを1回押すだけ**で、そのまま `README.md` に貼り付けられます。

```markdown
# Auto-Pilot RPA

[![License: AGPL v3](https://img.shields.io/badge/License-AGPL_v3-blue.svg)](LICENSE)

YAML シナリオとプラグインアーキテクチャで動作する、Windows 向けの Python 製 RPA 実行エンジン・ランチャーです。  
Web ブラウザ操作（Playwright）、デスクトップアプリ操作（pywinauto / PyAutoGUI）、Excel・CSV・PDF 処理、スケジュール自動実行、エラー時の証跡パッケージ化（サニタイズ機能付き）を備えています。

## 主な機能

- **YAML ベース＆プラグイン構造のシナリオ実行エンジン (`src/rpa_tool.py`)**
  - `web_plugin` / `desktop_plugin` / `excel_plugin` / `csv_plugin` / `integration_plugin` / `voice_plugin` / `core_plugin` による拡張可能なアクション設計
  - サブシナリオ呼び出し（`run_sub_scenario`）、条件分岐・ループ（`if` / `for` / `while`）、フェイルソフト継続実行に対応
- **汎用 GUI ランチャー＆ヘッドレス実行 (`src/generic_launcher.py`)**
  - wxPython 製のパネル切り替え式 GUI ランチャー
  - スケジューラ連携用のヘッドレス自動実行モード（`--run-headless`）およびリモートデバッグモード（`--attach-debugger`）
- **スケジュール監視デーモン (`src/schedule_daemon.py`)**
  - 毎日・毎週・毎月（月末含む）・指定日 1 回きりのバックグラウンド自動実行と Watchdog 監視
- **機密情報サニタイズ＆証跡パッケージ化 (`src/sanitizer.py`, `src/triage_packager.py`)**
  - ログ・変数・Excel・CSV・JSON 内のパスワード、トークン、PII（メール・電話番号・カード番号等）を自動マスキング
  - エラー発生時・完走時のトレースログやスクリーンショットを ZIP 化

## 動作環境

- **OS:** Windows 10 / 11（`pywin32` / `pywinauto` / PowerShell トースト通知を使用）
- **Python:** 3.10 以上

## インストール

```powershell
git clone [https://github.com/maosa-gontin/auto-pilot-rpa.git](https://github.com/maosa-gontin/auto-pilot-rpa.git)
cd auto-pilot-rpa
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
playwright install chromium
```

## 使い方

### 1. GUI ランチャーを起動する
```powershell
python src/generic_launcher.py
```

### 2. ヘッドレス（バックグラウンド）で実行する
```powershell
python src/generic_launcher.py --run-headless path/to/job.json
```

### 3. スケジュール監視デーモンを起動する
```powershell
python src/generic_launcher.py --run-daemon
```

## ディレクトリ構成

```text
auto-pilot-rpa/
├── src/
│   ├── generic_launcher.py       # GUIランチャー・各種起動モードのエントリポイント
│   ├── rpa_tool.py               # RPAシナリオ実行エンジン
│   ├── sanitizer.py              # 機密情報・PIIサニタイズエンジン
│   ├── schedule_daemon.py        # スケジュール監視デーモン
│   ├── triage_packager.py        # エラー・完走証跡ZIPパッケージャ
│   ├── ipc_socket.py             # デバッガ連携用IPCソケット
│   ├── debugger_controller.py    # 遠隔デバッグ制御
│   ├── generate_action_schema.py # アクション辞書・リファレンス生成
│   ├── actions_dictionary.json   # アクション定義辞書
│   ├── actions_reference.html    # アクションリファレンス
│   ├── gui_panels/               # GUIパネル群
│   └── plugins/                  # 各種アクションプラグイン群
├── requirements.txt
├── LICENSE
└── README.md
```

## ライセンス

このプロジェクトは、**Auto-Pilot の設計理念を維持するため**、[GNU Affero General Public License v3.0 (AGPL-3.0-or-later)](LICENSE) の下で公開されています。

- **私用・クローズドな環境での利用:** 個人の PC 内など、外部への配布やネットワーク越しの提供を行わない範囲であれば、そのまま自由にご利用いただけます。
- **外部配布・サービス提供を行う場合:** 商用・非商用を問わず、改変したコードや組み込んだシステム全体のソースコードを **AGPL v3** の下で全公開する義務があります。
- **個別ライセンス（AGPL v3 免除）について:** 商用利用などにおいて、ソースコード非公開での利用を希望される場合は、別途定める条件・契約に基づく個別ライセンスをご相談ください。

## コントリビューション（PR）について

著作権の一元管理およびデュアルライセンス（個別免除）運用の維持のため、現在外部からの Pull Request（コードの修正提案）は受け付けておりません。  
不具合の報告や改善アイデアがある場合は、Issue にてお知らせください。

Copyright (C) 2026 森下 真夫 (Masao Morishita)