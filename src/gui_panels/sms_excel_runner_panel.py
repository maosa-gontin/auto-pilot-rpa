# src/gui_panels/sms_excel_runner_panel.py
import wx
import os
import sys
import socket
import threading
import json

# --- パス解決とインポート ---
current_dir = os.path.dirname(os.path.abspath(__file__))
src_dir = os.path.dirname(current_dir)
if src_dir not in sys.path:
    sys.path.insert(0, src_dir)

try:
    import rpa_tool
    import ipc_socket
except ImportError as e:
    print(f"モジュールのインポートに失敗しました: {e}")

class SmsExcelRunnerPanel(wx.Panel):
    """SMSLINK Excel駆動配信パネル (シナリオ選択欄削除・標準機能依存版)"""
    
    # ツール側に「このキーの値を渡して」と依頼する定義
    # ここに書いておけば、generic_launcher.py が標準のシナリオ欄の値を
    # 実行時に渡してくれる仕組みを利用します。
    WIDGET_MANIFEST = [
        {"key": "scenario_path", "type": "ファイル選択", "label": "実行するシナリオを選択"},
        {"key": "excel_path", "type": "ファイル選択", "label": "配信設定リスト(Excel)"},
    ]
    
    # LAYOUT_MANIFESTは定義しない（自動生成を抑制）

    def __init__(self, parent):
        super().__init__(parent)
        self.widgets = {}

        # --- 手動UI作成 ---
        
        # 1. シナリオ選択欄は削除しました
        # (ツール標準のものが上部にあるため)

        # 2. Excelファイル選択
        self.widgets["excel_path"] = wx.FilePickerCtrl(
            self, 
            message="配信設定リスト(Excel)を選択してください", 
            wildcard="Excel files (*.xlsx)|*.xlsx",
            style=wx.FLP_USE_TEXTCTRL | wx.FLP_OPEN | wx.FLP_FILE_MUST_EXIST
        )
        
        # 3. ログ・結果エリア
        self.widgets["-RESULT-"] = wx.TextCtrl(self, style=wx.TE_MULTILINE | wx.TE_READONLY | wx.HSCROLL)
        self.widgets["-FINAL_RESULT-"] = wx.TextCtrl(self, style=wx.TE_MULTILINE | wx.TE_READONLY)
        self.widgets["-FINAL_RESULT-"].SetBackgroundColour(wx.Colour(230, 255, 230))

        # 4. デバッグ実行ボタン (IPC通信用)
        # 環境変数をチェックして表示/非表示を切り替え
        self.debug_port = os.environ.get("RPA_DEBUG_PORT")
        if self.debug_port:
            self.run_btn = wx.Button(self, label="デバッグ実行 (IPC)")
            self.run_btn.SetBackgroundColour(wx.Colour(200, 255, 200))
            self.run_btn.Bind(wx.EVT_BUTTON, self.on_run)
        else:
            self.run_btn = None # 通常時はボタンなし

        # --- レイアウト構築 ---
        main_sizer = wx.BoxSizer(wx.VERTICAL)
        
        main_sizer.Add(wx.StaticText(self, label="▼ 配信設定リスト(Excel)を選択してください:"), 0, wx.LEFT|wx.TOP, 10)
        main_sizer.Add(self.widgets["excel_path"], 0, wx.EXPAND|wx.ALL, 5)

        main_sizer.Add(wx.StaticLine(self), 0, wx.EXPAND|wx.ALL, 10)
        main_sizer.Add(wx.StaticText(self, label="--- 実行ログ ---"), 0, wx.LEFT|wx.TOP, 10)
        main_sizer.Add(self.widgets["-RESULT-"], 1, wx.EXPAND|wx.ALL, 5)
        main_sizer.Add(wx.StaticText(self, label="--- 最終結果 ---"), 0, wx.LEFT|wx.TOP, 10)
        main_sizer.Add(self.widgets["-FINAL_RESULT-"], 0, wx.EXPAND|wx.ALL, 5)
        
        # ボタン配置 (デバッグ時のみ)
        if self.run_btn:
            btn_sizer = wx.BoxSizer(wx.HORIZONTAL)
            btn_sizer.AddStretchSpacer()
            btn_sizer.Add(self.run_btn, 0, wx.ALL, 10)
            main_sizer.Add(btn_sizer, 0, wx.EXPAND)

        self.SetSizer(main_sizer)

        # 起動時チェック
        wx.CallAfter(self._check_environment)

    def log(self, message):
        """ログエリアへの追記"""
        wx.CallAfter(self.widgets["-RESULT-"].AppendText, f"{message}\n")

    def _check_environment(self):
        """環境変数のチェック"""
        if self.debug_port:
            self.log(f"ℹ️ デバッグポートを検出しました: {self.debug_port}")

    def on_run(self, event):
        """実行ボタンが押された時の処理"""
        # シナリオパスはツール標準のものを使いたいが、ここからは直接アクセスできない場合がある
        # そのため、generic_launcher.py 側で収集して送ってもらう形にするか、
        # もしくは generic_launcher.py が WIDGET_MANIFEST を見て値を注入してくれるのを待つ。
        
        # ここでは「デバッグ実行ボタン」が押された時だけ動くロジックを書く。
        # 通常の「実行」ボタン（ツール標準）が押された時は generic_launcher.py の on_run が動く。
        
        excel_file = self.widgets["excel_path"].GetPath()

        if not excel_file or not os.path.exists(excel_file):
            wx.MessageBox("Excelファイルが選択されていないか、存在しません。", "エラー", wx.ICON_ERROR)
            return

        if self.debug_port:
            # シナリオファイルパスは親(generic_launcher)が持っているものを使うため、
            # ここでは「Excelファイルのパス」だけを確実に送る。
            # 親側でそれらをマージして実行する。
            
            # ただし、パネル側から能動的に送る場合は、シナリオパスが不明だと困る。
            # そこで、generic_launcher.py が起動時に注入してくれた値（もしあれば）を使うか、
            # 親ウィンドウを探索して取得するハックが必要になる。
            
            # 今回はシンプルに「Excelファイルだけチェックして、あとは親に任せる」方式にするため、
            # ボタン押下イベント自体を親に委譲できればベストだが、それが難しい場合は
            # 親へのIPCメッセージに「Excelパス」を含めて送る。
            
            self.log(f"デバッグモードで親画面に指示を送信します... (Port: {self.debug_port})")
            threading.Thread(target=self._send_debug_command, args=(self.debug_port, excel_file), daemon=True).start()

    def _send_debug_command(self, port, excel_file):
        """デバッグサーバーへ実行指示を送信"""
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.connect(('localhost', int(port)))
            
            # シナリオパスは親側で補完してもらうため、空文字またはNoneを送る
            # もしくは "use_loaded_scenario": True のようなフラグを送る
            payload = {
                "command": "run_scenario",
                "file": None, # 親側でエディタの内容を使う
                "variables": {
                    "excel_path": excel_file
                }
            }
            
            ipc_socket.send_message(sock, payload)
            sock.close()
            self.log("✅ 実行指示を送信しました。ログは親ウィンドウで確認してください。")
            
        except Exception as e:
            self.log(f"❌ デバッグサーバーへの接続エラー: {e}")
            import traceback
            self.log(traceback.format_exc())

def register_panel():
    return "SMSLINK Excel一括ダウンロード", (SmsExcelRunnerPanel, "SMSLINK Excel駆動ランナー")