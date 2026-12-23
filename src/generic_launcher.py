# Copyright (C) 2026 森下 真夫 (Masao Morishita)
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.
#
# SPDX-License-Identifier: AGPL-3.0-or-later

import wx
import sys
import os
import importlib
import threading
import subprocess # subprocessを追加
from pathlib import Path # pathlibを追加
import socket
import json

# ▼▼▼ 修正: 拡張ライブラリの読み込みをダミー関数に封じ込める ▼▼▼
def _fake_imports_for_pyinstaller():
    """
    この関数は呼び出されません。
    PyInstaller等のEXE化ツールに、依存ライブラリを通知するためだけに存在します。
    トップレベルで実行するとGUI（wxPython）のCOMと競合してフリーズ原因になります。
    """
    try:
        # --- データ処理 ---
        import pandas  # Excel/CSVの高度な加工・集計・フィルタリング
        import openpyxl # Excelの書式設定・罫線・スタイル操作

        # --- デスクトップ操作 ---
        import pywinauto  # Windowsアプリの要素（ボタンID等）を認識して操作
        import pyautogui  # 画像認識や座標指定によるマウス・キーボード操作
        import pyperclip  # クリップボード（コピー＆ペースト）の操作

        # --- ファイル・システム操作 ---
        import shutil     # ファイルの移動・コピー・zip圧縮・解凍
    
        # --- PDF操作 ---
        import pypdf      # PDFの結合・分割・テキスト抽出（プラグインで使用中）
        import pdfplumber # PDF内の「表」データをExcelのように抽出（請求書処理に必須級）
    
        # --- Office・日付連携（推奨追加） ---
        import win32com.client  # Outlookメール送信、Excelマクロ実行など
        from datetime import datetime, timedelta
        from dateutil.relativedelta import relativedelta  # 「翌月末」「3営業日前」などの日付計算
        import smtplib

        # --- Webスクレイピング（ブラウザ取得済みHTMLの解析強化） ---
        import bs4
        from bs4 import BeautifulSoup  # HTMLの静的解析（ブラウザ競合を100%回避）
        import lxml                    # 高速なHTMLパース用のエンジン（bs4とセットで推奨）

    except ImportError:
        pass
# ▲▲▲ ----------------------------------------------------------

# --- ▼▼▼ SSL証明書エラー対策 (truststore) ▼▼▼ ---
try:
    import truststore
    truststore.inject_into_ssl()
except ImportError:
    pass # 開発環境等で未インストールの場合は無視
# --- ▲▲▲ ---------------------------------- ---


# --- ▼▼▼ 修正後（パス解決を先に済ませてからインポート） ▼▼▼
if getattr(sys, 'frozen', False):
    project_root = Path(sys.executable).parent.resolve()
    gui_panels_path = project_root / 'gui_panels'
else:
    project_root = Path(__file__).parent.parent.resolve()
    gui_panels_path = project_root / 'src' / 'gui_panels'

# プロジェクトルートと gui_panels を Python 検索パスに追加
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

if gui_panels_path.exists() and str(gui_panels_path) not in sys.path:
    sys.path.insert(0, str(gui_panels_path))

# rpa_toolから必要な関数をインポート
try:
    from src.rpa_tool import run_rpa_scenario, read_yaml_file, ACTION_MAP
    from src import ipc_socket
except ImportError as e:
    print(f"ERROR: src.rpa_tool のインポートに失敗しました: {e}")
    print("generic_launcher.exe と同じ階層に src フォルダが存在するか確認してください。")
    sys.exit(1)

class SmartLogger:
    """GUI画面(ある場合)とテキストログファイルの両方に同時に出力する統合ロガー"""
    def __init__(self, panel_ref, log_filepath):
        self.panel = panel_ref # GUIパネルの参照 (ヘッドレス時はNone)
        self.log_filepath = log_filepath
        
        # ログファイルの親フォルダを確実に作成
        self.log_filepath.parent.mkdir(parents=True, exist_ok=True)
        
        import datetime
        with open(self.log_filepath, "a", encoding="utf-8") as f:
            f.write(f"=== Execution Log Started at {datetime.datetime.now()} ===\n")

    def __getitem__(self, key):
        return self # "-LOG-" などの辞書アクセスを受け止める

    def print(self, text):
        import datetime
        timestamp = datetime.datetime.now().strftime("%H:%M:%S")
        msg = f"[{timestamp}] {text}"
        
        # 1. GUIが存在すれば画面に出力
        if self.panel and hasattr(self.panel, 'widgets'):
            log_widget = self.panel.widgets.get("-RESULT-")
            if log_widget:
                wx.CallAfter(log_widget.AppendText, str(msg) + "\n")
        else:
            # ▼▼▼ 修正：ヘッドレス時の絵文字クラッシュ対策 ▼▼▼
            try:
                print(msg)
            except UnicodeEncodeError:
                # Windowsコンソールが絵文字非対応(cp932等)の場合は、表示できない文字を '?' に置き換えて出力する
                import sys
                enc = sys.stdout.encoding or 'cp932'
                safe_msg = msg.encode(enc, errors='replace').decode(enc)
                print(safe_msg)
            # ▲▲▲ -------------------------------------- ▲▲▲
            
        # 2. 常にファイルへ追記
        with open(self.log_filepath, "a", encoding="utf-8") as f:
            f.write(msg + "\n")

    def set_widget_value(self, widget_key, value):
        """実行エンジンからのGUI変数の更新要求を処理する"""
        if self.panel and hasattr(self.panel, 'widgets'):
            widget = self.panel.widgets.get(widget_key)
            if widget and hasattr(widget, 'SetValue'):
                wx.CallAfter(widget.SetValue, str(value))

# --- ▼▼▼ アプリ選択用パネルクラスを追加 ▼▼▼ ---
class AppSelectionPanel(wx.Panel):
    """起動するGUIパネルを選択するためのパネル"""
    def __init__(self, parent, available_panels):
        super().__init__(parent)
        self.available_panels = available_panels # 表示名とモジュール情報の辞書を受け取る
        panel_sizer = wx.BoxSizer(wx.VERTICAL)

        label = wx.StaticText(self, label="起動するアプリケーションを選択してください:")
        panel_sizer.Add(label, 0, wx.ALL, 10)

        # リストボックスに表示名を追加
        self.panel_listbox = wx.ListBox(self, choices=list(self.available_panels.keys()))
        panel_sizer.Add(self.panel_listbox, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)

        self.SetSizer(panel_sizer)
# --- ▲▲▲ ---

class GenericLauncherFrame(wx.Frame):
    """汎用ランチャーのメインウィンドウ。パネルとボタンを配置する。"""
    def __init__(self, panel_module_name=None, window_title="汎用ランチャー", scenario_path_from_dev=None):
        super().__init__(None, title=window_title, size=(600, 800))

        self.panel_module_name = panel_module_name
        self.scenario_path = scenario_path_from_dev
        self.current_panel = None # 現在表示中のメインパネルを保持

        # --- 1. ベースパネルとウィジェットの定義 ---
        self.main_panel = wx.Panel(self)
        self.scenario_box = wx.StaticBox(self.main_panel, label="1. 実行するシナリオを選択")
        self.scenario_path_text = wx.TextCtrl(self.main_panel, style=wx.TE_READONLY)
        self.scenario_browse_button = wx.Button(self.main_panel, label="シナリオを開く...")
        
        # 実行ボタンをここで定義（変な名前にならないように統一）
        self.action_button = wx.Button(self.main_panel, label="実行")
        self.close_button = wx.Button(self.main_panel, label="閉じる")

        # --- 2. レイアウトの「ユニット（器）」化 ---
        # A: 上部ユニット（シナリオ選択エリア）
        self.common_area_sizer = wx.BoxSizer(wx.VERTICAL)
        scenario_sizer = wx.StaticBoxSizer(self.scenario_box, wx.HORIZONTAL)
        scenario_sizer.Add(self.scenario_path_text, 1, wx.ALIGN_CENTER_VERTICAL | wx.ALL, 5)
        scenario_sizer.Add(self.scenario_browse_button, 0, wx.ALIGN_CENTER_VERTICAL | wx.ALL, 5)
        self.common_area_sizer.Add(scenario_sizer, 0, wx.EXPAND | wx.ALL, 10)

        # B: 中央ユニット（各パネルが表示されるエリア）
        self.panel_container_sizer = wx.BoxSizer(wx.VERTICAL)

        # C: 下部ユニット（ボタンエリア）
        self.bottom_button_area = wx.BoxSizer(wx.HORIZONTAL)
        self.bottom_button_area.AddStretchSpacer()
        self.bottom_button_area.Add(self.action_button, 0, wx.RIGHT, 5)
        self.bottom_button_area.Add(self.close_button, 0)

        # --- 3. メインレイアウトの組み立て ---
        self.main_sizer = wx.BoxSizer(wx.VERTICAL)
        self.main_sizer.Add(self.common_area_sizer, 0, wx.EXPAND)
        self.main_sizer.Add(self.panel_container_sizer, 1, wx.EXPAND | wx.ALL, 5)
        self.main_sizer.Add(wx.StaticLine(self.main_panel), 0, wx.EXPAND | wx.ALL, 5)
        self.main_sizer.Add(self.bottom_button_area, 0, wx.EXPAND | wx.ALL, 10)

        self.main_panel.SetSizer(self.main_sizer)
        self.Centre()

        # --- 4. イベント処理 ---
        self.scenario_browse_button.Bind(wx.EVT_BUTTON, self.on_browse_scenario)
        self.close_button.Bind(wx.EVT_BUTTON, lambda evt: self.Close())
        
        # --- 5. モードに応じた初期化 ---
        if self.panel_module_name:
            self.initialize_app_panel(self.panel_module_name)
            if self.scenario_path:
                self.scenario_path_text.SetValue(self.scenario_path)
                self.scenario_browse_button.Disable()
                self.action_button.Enable()
            else:
                 self.action_button.Disable()
            self.scenario_box.Show(True)
        else:
            self.available_panels = self.scan_gui_panels()
            if not self.available_panels:
                 wx.MessageBox("gui_panels フォルダ内に有効なGUIパネルが見つかりませんでした。", "エラー", wx.OK | wx.ICON_ERROR)
                 self.Close()
                 return
            
            # 初期化関数を呼び出してアプリ選択画面を作る
            self.initialize_selection_panel()

        self.Layout()

# --- ▼▼▼ GUIパネルスキャン関数を追加 ▼▼▼ ---
    def scan_gui_panels(self):
        """gui_panelsフォルダをスキャンして利用可能なパネル情報を取得"""
        panels = {}
        if not gui_panels_path.is_dir():
            print(f"警告: gui_panelsフォルダが見つかりません: {gui_panels_path}")
            return panels

        for py_file in gui_panels_path.glob("*.py"):
            if py_file.name == "__init__.py":
                continue
            module_name = py_file.stem
            try:
                # sys.pathに追加済みなのでモジュール名だけでインポートできるはず
                panel_module = importlib.import_module(module_name)
                # 変更があった場合にリロードする
                importlib.reload(panel_module)

                if hasattr(panel_module, 'register_panel'):
                    display_name, panel_info = panel_module.register_panel()
                    # panel_info は (パネルクラス, ウィンドウタイトル) のタプルと想定
                    panel_class, _ = panel_info
                    panels[display_name] = {"module": module_name, "class": panel_class}
            except Exception as e:
                print(f"警告: パネル '{py_file.name}' の読み込みに失敗しました: {e}")
        return panels
    # --- ▲▲▲ ---

# --- ▼▼▼ アプリ選択パネル初期化関数を追加 ▼▼▼ ---
    def initialize_selection_panel(self):
        """アプリ選択パネルを表示する初期化処理"""
        selection_panel = AppSelectionPanel(self.main_panel, self.available_panels)
        self.panel_container_sizer.Add(selection_panel, 1, wx.EXPAND)
        self.current_panel = selection_panel # 現在のパネルとして保持

        self.SetTitle("アプリケーション選択")
        self.action_button.SetLabel("起動")
        self.action_button.Bind(wx.EVT_BUTTON, self.on_launch_app)
        self.action_button.Enable(False) # 初期状態では無効

        # リストボックス選択イベントを追加
        selection_panel.panel_listbox.Bind(wx.EVT_LISTBOX, self.on_panel_selection_change)

        self.Layout()
    # --- ▲▲▲ ---

    # --- ▼▼▼ アプリ選択変更時のイベントハンドラを追加 ▼▼▼ ---
    def on_panel_selection_change(self, event):
        """リストボックスで項目が選択されたら起動ボタンを有効化"""
        self.action_button.Enable(True)
    # --- ▲▲▲ ---

    # --- ▼▼▼ アプリ起動ボタンのイベントハンドラをさらに修正 ▼▼▼ ---
    def on_launch_app(self, event):
        """アプリパネル切り替え：スケジュール管理時は共通UIを物理的に切り離す"""
        if not isinstance(self.current_panel, AppSelectionPanel):
            return

        selected_display_name = self.current_panel.panel_listbox.GetStringSelection()
        if not selected_display_name:
            return

        # 現在のパネルを切り離す
        self.current_panel.Show(False)
        self.panel_container_sizer.Detach(self.current_panel)

        # 新しいパネルの初期化
        module_name_to_launch = self.available_panels.get(selected_display_name)["module"]
        app_panel, window_title = self.initialize_app_panel(module_name_to_launch, add_to_sizer=False)

        if not app_panel: return

        self.panel_container_sizer.Add(app_panel, 1, wx.EXPAND)
        self.current_panel = app_panel
        self.SetTitle(window_title)

        # --- 🌐 ユニット(器)の切り離し・復元ロジック ---
        ms = self.main_panel.GetSizer()

        if selected_display_name == "スケジュール管理":
            # 1. 上部ユニット(シナリオ選択)をレイアウトから抹消
            if ms.GetItem(self.common_area_sizer):
                ms.Hide(self.common_area_sizer, recursive=True)
                ms.Detach(self.common_area_sizer)
            # 2. 下部ユニット(実行ボタン等)をレイアウトから抹消
            if ms.GetItem(self.bottom_button_area):
                self.action_button.Hide()
                ms.Hide(self.bottom_button_area, recursive=True)
        else:
            # 他のパネルではユニットを最上部に再挿入
            if not ms.GetItem(self.common_area_sizer):
                ms.Insert(0, self.common_area_sizer, 0, wx.EXPAND)
            
            # 上部の復元
            ms.Show(self.common_area_sizer, recursive=True)
            self.scenario_box.Show() 
            
            # 下部の復元
            ms.Show(self.bottom_button_area, recursive=True)
            self.action_button.Show()
            
            # ボタンの役割を「実行(on_run)」に切り替える（既存機能の保護）
            self.action_button.SetLabel("実行")
            self.action_button.Unbind(wx.EVT_BUTTON)
            self.action_button.Bind(wx.EVT_BUTTON, self.on_run)
            self.action_button.Enable(bool(self.scenario_path_text.GetValue()))

        # 画面の描画を強制更新して残像を完全に消す
        self.main_panel.Layout()
        self.Layout()
        self.Fit()
        self.Refresh()
        self.Update()

# --- ▼▼▼ アプリパネル初期化関数を修正 (add_to_sizer引数追加、戻り値変更) ▼▼▼ ---
    def initialize_app_panel(self, module_name, add_to_sizer=True):
        """
        指定されたモジュール名からアプリパネルを読み込み表示/インスタンスを返す。
        add_to_sizer=True の場合 (直接起動時): 従来通りサイザーに追加しレイアウト更新まで行う。
        add_to_sizer=False の場合 (選択起動時): インスタンスとタイトルのみを返す。
        戻り値: (成功時) panel_instance, window_title / (失敗時) None, None
        """
        try:
            panel_module = importlib.import_module(module_name)
            # モジュールが更新されている可能性があるのでリロード
            importlib.reload(panel_module)
            display_name, panel_info = panel_module.register_panel()
            panel_class, window_title = panel_info

            # パネルクラスをインスタンス化
            app_panel = panel_class(self.main_panel)

            if add_to_sizer: # 直接起動時 or 旧互換
                self.panel_container_sizer.Add(app_panel, 1, wx.EXPAND)
                self.current_panel = app_panel
                self.SetTitle(window_title)
                self.action_button.SetLabel("実行")
                self.action_button.Unbind(wx.EVT_BUTTON) # バインド解除・再設定
                self.action_button.Bind(wx.EVT_BUTTON, self.on_run)
                self.Layout() # レイアウト更新もここで行う

            # 呼び出し元が必要とするインスタンスとタイトルを返す
            return app_panel, window_title

        except ModuleNotFoundError:
             wx.MessageBox(f"エラー: パネルモジュール '{module_name}' が見つかりません。", "エラー", wx.OK | wx.ICON_ERROR)
             return None, None # 失敗を示す値を返す
        except Exception as e:
             import traceback
             error_details = traceback.format_exc()
             wx.MessageBox(f"パネル '{module_name}' の初期化中にエラーが発生しました:\n{e}\n\n詳細:\n{error_details}", "エラー", wx.OK | wx.ICON_ERROR)
             return None, None # 失敗を示す値を返す
    # --- ▲▲▲ initialize_app_panel 修正ここまで ---

    # --- ▼▼▼ on_browse_scenario を修正 ▼▼▼ ---
    def on_browse_scenario(self, event):
        # ダイアログの外観を設定 (親ウィンドウを指定)
        with wx.FileDialog(self, "シナリオファイルを開く",
                           wildcard="YAML files (*.yaml;*.yml)|*.yaml;*.yml",
                           style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST) as fd:

            # ShowModal() はダイアログをモーダル表示し、ユーザーの操作を待つ
            # OKが押されたら wx.ID_OK が返る
            if fd.ShowModal() == wx.ID_OK:
                # 選択されたファイルのフルパスを取得
                self.scenario_path = fd.GetPath()
                # テキストコントロールにパスを表示
                self.scenario_path_text.SetValue(self.scenario_path)

                # --- ▼▼▼ ボタン有効化とデバッグ出力、UI更新 ▼▼▼ ---
                print("[DEBUG] Enabling action button in on_browse_scenario...") # デバッグ出力追加
                # 実行ボタンを有効化
                self.action_button.Enable(True) # 明示的に True を渡す
                # 状態を確認
                print(f"[DEBUG] Button IsEnabled: {self.action_button.IsEnabled()}") # デバッグ出力追加

                # --- UI更新を試みる ---
                # self.main_panel.Layout() # メインパネルのレイアウト更新
                self.Layout() # フレーム全体のレイアウト更新 (こちらの方が確実かも)
                # self.Refresh() # フレームの再描画を強制 (通常は不要だが念のため)
                # self.Update() # 保留中のUIイベントを処理 (通常は不要だが念のため)
                # --- ▲▲▲ ---

            # キャンセルが押された場合 (wx.ID_CANCEL) は何もしない
            # else:
            #     pass
    # --- ▲▲▲ on_browse_scenario 修正ここまで ---

    # --- ▼▼▼ on_run を修正 (self.panel -> self.current_panel) ▼▼▼ ---
    def on_run(self, event):
        """実行ボタン押下時の処理"""
        if not self.scenario_path: return
        
        self.action_button.Disable()

        # --- 1. 先に画面のログ表示をクリアする ---
        if hasattr(self.current_panel, 'widgets'):
            if self.current_panel.widgets.get("-RESULT-"): 
                self.current_panel.widgets.get("-RESULT-").SetValue("")
            if self.current_panel.widgets.get("-FINAL_RESULT-"): 
                self.current_panel.widgets.get("-FINAL_RESULT-").SetValue("")

        # --- 2. その後に入力値を収集する（RESULT / FINAL_RESULT は除外） ---
        input_values = {}
        input_values["scenario_path"] = self.scenario_path 

        if hasattr(self.current_panel, 'widgets'):
            for key, widget in self.current_panel.widgets.items():
                if key in ("-RESULT-", "-FINAL_RESULT-"):
                    continue
                if isinstance(widget, (wx.FilePickerCtrl, wx.DirPickerCtrl)):
                    input_values[key.replace("-", "")] = widget.GetPath()
                elif hasattr(widget, 'GetValue'):
                    input_values[key.replace("-", "")] = widget.GetValue()

        try:
            scenario_text = Path(self.scenario_path).read_text(encoding='utf-8')
            scenario_steps, _ = read_yaml_file(self.scenario_path)
            threading.Thread(target=self.run_rpa_thread, args=(scenario_steps, input_values, scenario_text), daemon=True).start()

        except Exception as e:
            wx.MessageBox(f"エラー: {e}")
            self.action_button.Enable()

# --- ▼▼▼ run_rpa_thread を修正 ▼▼▼ ---
    def run_rpa_thread(self, scenario_steps, initial_variables, full_scenario_text):
        import uuid
        import datetime
        
        # 旧ログの退避を実行
        migrate_old_logs(project_root)

        # IDとログパスの生成
        log_id = str(uuid.uuid4())
        short_id = log_id[:8]
        timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")

        # ★ 追加：シナリオのファイル名（2_main など）を取得
        scenario_name = Path(self.scenario_path).stem if self.scenario_path else "untitled"
        biz_label = _resolve_business_label_for_log(self.scenario_path, fallback_name=scenario_name)

        log_dir = project_root / "logs" / "execution"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_filepath = log_dir / f"manual_{biz_label}_{timestamp}_{short_id}.log"
        

        # 統合ロガーを生成 (現在のパネルを渡す)
        smart_window = SmartLogger(self.current_panel, log_filepath)
        smart_window.print(f"実行ログの記録を開始します: {log_filepath.name}")

        try:
            run_rpa_scenario(
                scenario_steps=scenario_steps,
                window=smart_window,
                variables=initial_variables,
                action_map=ACTION_MAP,
                scenario_filepath=self.scenario_path,
                full_scenario_text=full_scenario_text,
                log_root_path=str(project_root / "logs"), # 統合ログフォルダを指定
                log_id=log_id # エンジンへIDを伝達
            )
        except Exception as e:
            smart_window.print(f"致命的なエラーが発生しました: {e}")
        finally:
            # ★ 追加：エンジンの処理が終わった直後に、実行ログの場所も画面に出力する
            smart_window.print(f"     実行ログ(TXT)を '{log_filepath}' に保存しました。")
            wx.CallAfter(self.action_button.Enable)
    # --- ▲▲▲ run_rpa_thread 修正ここまで ---


# --- ▼▼▼ ここから追加：遠隔デバッグモード（裏口）のロジック ▼▼▼ ---
def run_remote_debug_mode(port):
    """
    【裏口】GUIを表示せず、IDEからの遠隔操作のみでシナリオを実行するモード
    """
    print(f"--- [Launcher-Headless] 遠隔デバッグモード起動 (Port: {port}) ---")
    
    # 必要なモジュールを遅延インポート
    try:
        from src.debug_agent import EDDPPassiveAgent
        from src.rpa_tool import run_rpa_scenario, ACTION_MAP
    except ImportError as e:
        print(f"[Launcher-Headless] 致命的エラー: 必要なモジュールが見つかりません。{e}")
        return

    # エージェント（受信機）の初期化
    agent = EDDPPassiveAgent(port=port)
    
    # 1. IDEと接続して主従関係を確立（ハンドシェイク）
    if not agent.connect_and_handshake():
        print("[Launcher-Headless] IDEとの接続に失敗しました。終了します。")
        return

    # 2. IDEから「正典（ID付きシナリオ）」が届くのを待機
    steps = agent.wait_for_scenario()
    if not steps:
        print("[Launcher-Headless] シナリオが受信できませんでした。")
        agent.close()
        return

    # 3. GUIがないため、IDEにログを転送するためのモックウィンドウを作成
    class HeadlessMockWindow:
        def __init__(self, agent_ref):
            self.agent = agent_ref
        def __getitem__(self, key):
            # 実行エンジン内の window["-LOG-"].print() に対応
            return self
        def print(self, text):
            # ログをIDE側へリアルタイム転送
            self.agent.send_status("LOG", {"content": text})
            print(f"[RemoteLog] {text}")

    mock_window = HeadlessMockWindow(agent)

    # 4. 実行エンジン(rpa_tool)の起動
    print("[Launcher-Headless] 実行を開始します...")
    try:
        # 先ほどスッキリさせた run_rpa_scenario を呼び出し
        run_rpa_scenario(
            scenario_steps=steps,
            window=mock_window,
            variables={}, # 必要に応じてIDEから初期変数を受け取るよう拡張可能
            action_map=ACTION_MAP,
            debug_agent=agent, # エージェントを注入！
            log_root_path=str(project_root)
        )
        # 完了報告
        agent.send_status("DONE")
        print("[Launcher-Headless] 全ステップが正常に完了しました。")
    except Exception as e:
        print(f"[Launcher-Headless] 実行中にエラーが発生しました: {e}")
        agent.send_status("ERROR", {"message": str(e)})
    finally:
        # 通信路のクローズ
        agent.close()
        print("[Launcher-Headless] セッションを終了しました。")
    
# --- ▲▲▲ 追加はここまで ▲▲▲ ---

def run_headless_mode(job_json_path):
    """
    【裏口2】ジョブ定義JSONを受け取り、GUI非表示でシナリオを完全自動実行するモード
    """
    import sys
    import json
    import uuid
    import datetime
    from pathlib import Path
    print(f"=== [Launcher-Headless] スケジュール自動実行モード起動 ===")
    print(f"[Launcher-Headless] ジョブ定義ファイル: {job_json_path}")

    try:
        from src.rpa_tool import run_rpa_scenario, ACTION_MAP, read_yaml_file
    except ImportError as e:
        print(f"[Launcher-Headless] 致命的エラー: モジュール読み込み失敗。{e}")
        sys.exit(1)

    # 旧ログの退避
    migrate_old_logs(project_root)

    # 1. ジョブ定義ファイルの読み込み
    job_file = Path(job_json_path).resolve()
    if not job_file.is_file():
        print(f"[Launcher-Headless] エラー: JSONが見つかりません -> {job_file}")
        sys.exit(1)

    with open(job_file, 'r', encoding='utf-8') as f:
        job_data = json.load(f)

    scenario_path = job_data.get("scenario_path")
    variables = job_data.get("input_variables", {})
    variables["scenario_path"] = str(Path(scenario_path).resolve())

    # ★ 追加：シナリオのファイル名を取得
    scenario_name = Path(scenario_path).stem if scenario_path else "untitled"

    scenario_steps, _ = read_yaml_file(scenario_path)
    scenario_text = Path(scenario_path).read_text(encoding='utf-8')

    # 2. ログの設定
    log_id = str(uuid.uuid4())
    short_id = log_id[:8]
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    task_id = job_data.get("task_id", "headless")
    
    biz_label = _resolve_business_label_for_log(scenario_path, fallback_name=scenario_name)
    log_dir = project_root / "logs" / "execution"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_filepath = log_dir / f"exec_{biz_label}_{task_id}_{timestamp}_{short_id}.log"

    # 統合ロガーを生成 (ヘッドレスなのでNoneを渡す)
    smart_window = SmartLogger(None, log_filepath)
    smart_window.print(f"バックグラウンド実行を開始します。ログID: {log_id}")

    # 3. 実行エンジンへ投入
    try:
        run_rpa_scenario(
            scenario_steps=scenario_steps,
            window=smart_window,
            variables=variables,
            action_map=ACTION_MAP,
            scenario_filepath=scenario_path,
            full_scenario_text=scenario_text,
            log_root_path=str(project_root / "logs"),
            debug_agent=None,
            log_id=log_id
        )
        smart_window.print("=== [Launcher-Headless] 正常に完了しました ===")
    except Exception as e:
        smart_window.print(f"=== [Launcher-Headless] 異常終了: {e} ===")
        sys.exit(1)
    finally:
        smart_window.print(f"     実行ログ(TXT)を '{log_filepath}' に保存しました。")
        
        # =========================================================================================
        # ⚠️ 【未来のAIアシスタント・改修担当者へ：この終了処理ロジックを安易に変更・削除しないこと】 ⚠️
        # =========================================================================================
        # [処理の意図と背景]
        # 1. PyInstaller(EXE化)環境において、RPA終了時に「Failed to remove temporary directory (_MEIxxxx)」
        #    という警告ポップアップが出るのを防ぐための必須処理。
        # 2. 警告の原因は、RPAが呼び出したWebDriver等の裏方プロセスが終了後も生存し、ファイルをロックするため。
        #
        # [絶対にやってはいけないこと]
        # ❌ `taskkill /IM chromedriver.exe` のような「プロセス名指定での一括キル」は厳禁！
        #    スケジュール機能により複数RPAが並列稼働している場合、他の実行中タスクのブラウザや、
        #    ユーザーが手作業で使っているシステムまで巻き添えにしてクラッシュさせる大事故に繋がります。
        #
        # [現在の安全な実装]
        # ⭕ WMICを使用して「自分自身(my_pid)を親に持つ子プロセスのみ」を特定し、ピンポイントで終了させる。
        # ⭕ プロセスの即死(os._exit)ではなく、PyInstallerのクリーンアップ機構を動かすため sys.exit(0) を使用。
        # =========================================================================================
        
        import os
        import subprocess
        my_pid = os.getpid()
        
        try:
            # 自分のPIDを「親」として持っている子プロセス群を探し出す
            CREATE_NO_WINDOW = 0x08000000
            cmd = f'wmic process where (ParentProcessId={my_pid}) get ProcessId'
            output = subprocess.check_output(cmd, shell=True, creationflags=CREATE_NO_WINDOW).decode()
            
            # 見つけた自分の子プロセス（ドライバー等）だけを確実にタスクキル
            for line in output.splitlines():
                line = line.strip()
                if line.isdigit():
                    child_pid = line
                    subprocess.run(
                        ['taskkill', '/F', '/T', '/PID', child_pid],
                        creationflags=CREATE_NO_WINDOW,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL
                    )
        except Exception:
            pass
        
        # 最後に、OSレベルの強制終了(os._exit)ではなく、Pythonとしての正常終了を行う
        import sys
        sys.exit(0)

def _resolve_business_label_for_log(scenario_path, fallback_name="untitled"):
    """
    シナリオ起動前に同階層の 1_global_config.xlsx / 1_control_sheet.xlsx の
    Settings シートから (BusinessID, BusinessName) を先読みし、
    統一識別ラベル '[BusinessID]_BusinessName' を返す。
    """
    import re
    from pathlib import Path
    if not scenario_path:
        return fallback_name

    base_dir = Path(scenario_path).resolve().parent
    biz_id = ""
    biz_name = ""

    try:
        import openpyxl
        for xlsx_name in ("1_global_config.xlsx", "1_control_sheet.xlsx"):
            xlsx_path = base_dir / xlsx_name
            if not xlsx_path.is_file():
                continue
            wb = openpyxl.load_workbook(xlsx_path, data_only=True, read_only=True)
            if "Settings" in wb.sheetnames:
                ws = wb["Settings"]
                for row in ws.iter_rows(min_row=2, values_only=True):
                    if not row or not row[0]:
                        continue
                    k = str(row[0]).strip()
                    v = str(row[1]).strip() if len(row) > 1 and row[1] is not None else ""
                    if k == "BusinessID" and not biz_id:
                        biz_id = v
                    elif k in ("BusinessName", "ProjectName", "BrandName") and not biz_name:
                        biz_name = v
            wb.close()
            if biz_id and biz_name:
                break
    except Exception:
        pass

    safe_id = re.sub(r'[\\/*?:"<>|]', "", biz_id).replace(" ", "_")
    safe_name = re.sub(r'[\\/*?:"<>|]', "", biz_name).replace(" ", "_")

    if safe_id and safe_name:
        return f"[{safe_id}]_{safe_name}"
    if safe_name:
        return safe_name
    if safe_id:
        return f"[{safe_id}]"
    return fallback_name

def migrate_old_logs(project_root_path):
    """旧バージョンのログフォルダを安全にアーカイブ領域へ退避する"""
    import shutil
    from pathlib import Path
    
    root = Path(project_root_path)
    archive_dir = root / "logs_archive_old"
    
    for old_folder in ["success_logs", "completed_logs", "error_logs"]:
        old_path = root / old_folder
        if old_path.exists() and old_path.is_dir():
            archive_dir.mkdir(parents=True, exist_ok=True)
            target_path = archive_dir / old_folder
            # 既に同名のアーカイブ先がある場合は中身を統合するか、別名にする必要がありますが
            # 今回はシンプルに移動（または上書き）します
            try:
                shutil.move(str(old_path), str(target_path))
                print(f"[*] 旧ログフォルダ '{old_folder}' を '{archive_dir.name}' へ退避しました。")
            except Exception as e:
                print(f"[!] ログ退避中にエラー: {e}")

def _run_daemon_mode():
    """wx.App()を一切生成せずにデーモン処理を実行する"""
    import os
    import time
    import sys
    from pathlib import Path

    print("=== [Daemon] スケジュール監視デーモン起動 ===", flush=True)

    # --- ★ ここが重要：EXE環境でのインポートパス解決 ---
    if getattr(sys, 'frozen', False):
        # EXEの場合、sys._MEIPASS（一時展開先）をパスに追加
        current_root = Path(sys._MEIPASS)
        # EXEと同じ場所（schedules.jsonがある場所）を取得
        config_dir = Path(sys.executable).parent
    else:
        # スクリプト実行の場合
        current_root = Path(__file__).resolve().parent.parent
        config_dir = current_root

    if str(current_root) not in sys.path:
        sys.path.insert(0, str(current_root))
    # -----------------------------------------------

    pid_file = config_dir / "daemon.pid"

    # 起動ログを確実に出力（ハング防止）
    print(f"=== [Daemon] 監視デーモン開始 (PID: {os.getpid()}) ===", flush=True)
    
    try:
        # ★ 必須：PIDファイルを作成して自分のプロセスIDを書き込む！
        with open(pid_file, "w") as f:
            f.write(str(os.getpid()))

        # 非GUIモードで ScheduleDaemon をインポート
        from src.schedule_daemon import ScheduleDaemon

        # ★ 修正：project_root ではなく config_dir を使う
        json_path = config_dir / "schedules.json"
        daemon = ScheduleDaemon(json_path)
        daemon.start()

        while True:
            time.sleep(1)

    except KeyboardInterrupt:
        print("[Daemon] 停止します。", flush=True)
    except Exception as e:
        # ★ 追加：ステルスモードで死んだ時のためにファイルにもエラーを残す
        error_log = config_dir / "daemon_boot_error.log"
        with open(error_log, "a", encoding="utf-8") as f:
            import traceback
            f.write(f"[{time.ctime()}] 致命的エラー: {str(e)}\n")
            f.write(traceback.format_exc() + "\n")
            
        print(f"[Daemon] 致命的エラー: {e}", flush=True)
        import traceback
        traceback.print_exc()
    finally:
        if pid_file.exists():
            pid_file.unlink()
        print("[Daemon] 終了。", flush=True)

# --- ▼▼▼ main 関数を修正 ▼▼▼ ---
def main():
    """アプリケーションのエントリポイント"""
    import sys

    # ===============================================================
    # フェーズ1: wx.App()より前に全ての非GUIモードを処理する
    # ===============================================================

    # ステップ0: 遠隔デバッグモードのスイッチ判定 (GUI起動前)
    if '--attach-debugger' in sys.argv:
        try:
            # 引数からポート番号を取得
            port_idx = sys.argv.index('--attach-debugger') + 1
            port = int(sys.argv[port_idx])
            # 裏口ルートへ分岐（GUIは表示されない）
            run_remote_debug_mode(port)
            return # ここで終了
        except (IndexError, ValueError):
            print("エラー: --attach-debugger には有効なポート番号を指定してください。")
            return
    
    # --- ▼▼▼ 【新規】スケジューラ用自動実行モードのスイッチ ▼▼▼ ---
    if '--run-headless' in sys.argv:
        try:
            path_idx = sys.argv.index('--run-headless') + 1
            scenario_path = sys.argv[path_idx]
            run_headless_mode(scenario_path)
            return # GUIを出さずにプロセスをクリーンに終了する
        except IndexError:
            print("エラー: --run-headless には実行するシナリオのパスを指定してください。")
            return
    # --- ▲▲▲ ------------------------------------------ ▲▲▲ ---

    # --- 🕰️ 【第4のモード】監視デーモンモードのスイッチ ---
    # デーモン実行（時計役）
    if '--run-daemon' in sys.argv:
        _run_daemon_mode()
        return
    # --- ▲▲▲ ------------------------------------------ ▲▲▲ ---

    # ===============================================================
    # フェーズ2: ここより下はGUIモードのみ（画面が必要な処理）
    # wx.App()はここで初めて呼ばれる
    # ===============================================================

    app = wx.App(False)
    frame = None # 先にNoneで初期化
    try:
        # ステップ1: コマンドライン引数を解析
        panel_module_name = None
        if '--panel' in sys.argv:
            try:
                panel_module_name = sys.argv[sys.argv.index('--panel') + 1]
            except IndexError:
                wx.MessageBox("--panel引数にはモジュール名を指定してください。", "引数エラー", wx.OK | wx.ICON_ERROR)
                return # エラー終了

        scenario_path_from_dev = None
        if '--scenario' in sys.argv:
            try:
                scenario_path_from_dev = sys.argv[sys.argv.index('--scenario') + 1]
            except IndexError:
                pass # --scenario引数はオプション

        # ステップ2: GenericLauncherFrame を初期化
        # panel_module_name が None ならアプリ選択モードで起動
        frame = GenericLauncherFrame(panel_module_name, scenario_path_from_dev=scenario_path_from_dev)
        frame.Show()
        app.MainLoop()

    except Exception as e:
        import traceback
        error_details = traceback.format_exc()
        # frameが表示される前でもエラーを表示できるようにする
        if not frame: # frameが初期化失敗などでNoneの場合
             wx.MessageBox(f"ランチャーの起動中に致命的なエラーが発生しました:\n{e}\n\n詳細:\n{error_details}", "起動エラー", wx.OK | wx.ICON_ERROR)
        else: # frameが存在する場合
             wx.MessageBox(f"ランチャーの実行中にエラーが発生しました:\n{e}\n\n詳細:\n{error_details}", "実行時エラー", wx.OK | wx.ICON_ERROR, parent=frame)

# --- ▲▲▲ main 関数 修正ここまで ---

if __name__ == "__main__":
    main()