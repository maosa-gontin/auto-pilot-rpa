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
import os
import sys
import socket
import threading
import json

# --- パス解決とインポート (ツール本体との連携用) ---
current_dir = os.path.dirname(os.path.abspath(__file__))
src_dir = os.path.dirname(current_dir)
if src_dir not in sys.path:
    sys.path.insert(0, src_dir)

try:
    import rpa_tool
    import ipc_socket
except ImportError as e:
    # 実行には影響しない場合もあるためログのみ出力
    print(f"モジュールのインポート警告: {e}")

class GenericExcelRunnerPanel(wx.Panel):
    """
    Excel駆動汎用ランナーパネル
    Ver 2.0 アーキテクチャ (Control Sheet + Main YAML) 専用のGUIです。
    """
    
    # ---------------------------------------------------------
    # ランチャー/ツールへの変数引き渡し定義
    # ---------------------------------------------------------
    WIDGET_MANIFEST = [
        # ツール標準のシナリオ選択欄を利用
        {"key": "scenario_path", "type": "ファイル選択", "label": "実行するシナリオ"},
        # ユーザーに選択させるExcelファイル (YAML内で {{ excel_path }} として参照)
        {"key": "excel_path", "type": "ファイル選択", "label": "制御シート(Excel)"},
    ]
    
    # LAYOUT_MANIFESTは定義しない（__init__内で手動構築するため）

    def __init__(self, parent):
        super().__init__(parent)
        self.widgets = {}

        # --- 1. Excelファイル選択 ---
        self.widgets["excel_path"] = wx.FilePickerCtrl(
            self, 
            message="制御シート(1_control_sheet.xlsx)を選択してください", 
            wildcard="Excel files (*.xlsx)|*.xlsx",
            style=wx.FLP_USE_TEXTCTRL | wx.FLP_OPEN | wx.FLP_FILE_MUST_EXIST
        )
        
        # --- 2. ログ・結果エリア (ツール標準出力用) ---
        self.widgets["-RESULT-"] = wx.TextCtrl(self, style=wx.TE_MULTILINE | wx.TE_READONLY | wx.HSCROLL)
        self.widgets["-FINAL_RESULT-"] = wx.TextCtrl(self, style=wx.TE_MULTILINE | wx.TE_READONLY)
        self.widgets["-FINAL_RESULT-"].SetBackgroundColour(wx.Colour(230, 255, 230))

        # --- 3. デバッグ実行ボタン (IPC通信用) ---
        # 開発ツール(DevFrame)から起動された場合のみボタンを表示
        self.debug_port = os.environ.get("RPA_DEBUG_PORT")
        if self.debug_port:
            self.run_btn = wx.Button(self, label="開発用デバッグ実行 (IPC)")
            self.run_btn.SetBackgroundColour(wx.Colour(200, 255, 200))
            self.run_btn.Bind(wx.EVT_BUTTON, self.on_debug_run)
        else:
            self.run_btn = None

        # --- レイアウト構築 ---
        main_sizer = wx.BoxSizer(wx.VERTICAL)
        
        # 入力エリア
        input_box = wx.StaticBox(self, label="実行設定")
        input_sizer = wx.StaticBoxSizer(input_box, wx.VERTICAL)
        input_sizer.Add(wx.StaticText(self, label="制御Excelファイル:"), 0, wx.LEFT|wx.TOP, 5)
        input_sizer.Add(self.widgets["excel_path"], 0, wx.EXPAND|wx.ALL, 5)
        main_sizer.Add(input_sizer, 0, wx.EXPAND|wx.ALL, 10)

        # 出力エリア
        main_sizer.Add(wx.StaticLine(self), 0, wx.EXPAND|wx.ALL, 5)
        main_sizer.Add(wx.StaticText(self, label="--- 実行ログ ---"), 0, wx.LEFT|wx.TOP, 10)
        main_sizer.Add(self.widgets["-RESULT-"], 1, wx.EXPAND|wx.ALL, 5)
        main_sizer.Add(wx.StaticText(self, label="--- 最終結果サマリー ---"), 0, wx.LEFT|wx.TOP, 5)
        main_sizer.Add(self.widgets["-FINAL_RESULT-"], 0, wx.EXPAND|wx.ALL, 5)
        
        # デバッグボタン配置
        if self.run_btn:
            btn_sizer = wx.BoxSizer(wx.HORIZONTAL)
            btn_sizer.AddStretchSpacer()
            btn_sizer.Add(self.run_btn, 0, wx.ALL, 10)
            main_sizer.Add(btn_sizer, 0, wx.EXPAND)

        self.SetSizer(main_sizer)

        # 起動時チェックログ
        wx.CallAfter(self._check_environment)

    def log(self, message):
        """ログエリアへの追記"""
        wx.CallAfter(self.widgets["-RESULT-"].AppendText, f"{message}\n")

    def _check_environment(self):
        """環境変数のチェック（デバッグモードか否か）"""
        if self.debug_port:
            self.log(f"ℹ️ 開発モードで起動中 (Debug Port: {self.debug_port})")
        else:
            self.log("ℹ️ ユーザーモードで起動中")

    def on_debug_run(self, event):
        """
        デバッグ実行ボタンが押された時の処理 (IPC通信)
        注意: 本番実行(generic_launcherの実行ボタン)とは別経路です。
        """
        excel_file = self.widgets["excel_path"].GetPath()

        if not excel_file or not os.path.exists(excel_file):
            wx.MessageBox("Excelファイルを選択してください。", "エラー", wx.ICON_ERROR)
            return

        if self.debug_port:
            self.log(f"デバッグサーバーへ実行指示を送信します...")
            threading.Thread(target=self._send_debug_command, args=(self.debug_port, excel_file), daemon=True).start()

    def _send_debug_command(self, port, excel_file):
        """デバッグサーバー(DevFrame)へ変数を送信して実行させる"""
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.connect(('localhost', int(port)))
            
            # 親ウィンドウ(DevTool)のエディタにあるYAMLを使って実行させる
            # 必要な変数(Excelパス)だけを送る
            payload = {
                "command": "run_scenario",
                "file": None, 
                "variables": {
                    "excel_path": excel_file
                }
            }
            
            ipc_socket.send_message(sock, payload)
            sock.close()
            self.log("✅ デバッグ実行指示を送信しました。")
            
        except Exception as e:
            self.log(f"❌ デバッグサーバーへの接続エラー: {e}")
            import traceback
            self.log(traceback.format_exc())

def register_panel():
    """ランチャーに登録する名前とクラス"""
    # 汎用的に使える名前で登録
    return "Excel駆動型汎用ロボット", (GenericExcelRunnerPanel, "業務実行画面")