# src/gui_panels/brand_test_panel.py
import wx
import os
import json

class BrandTestPanel(wx.Panel):
    """ブランドサイトテスト実行用パネル (新仕様版)"""
    
    # --- Linter/Wizard用定義 ---
    WIDGET_MANIFEST = [
        {"key": "test_case_filepath", "type": "ファイル選択", "label": "テストケース (*.xlsx)"},
        # ユーザーには見せないが、YAMLに渡すために定義しておく
        {"key": "brand_folder", "type": "文字列入力(1行)", "label": "ブランドフォルダ(自動計算)"},
    ]
    LAYOUT_MANIFEST = { 
        "type": "vertical", 
        "children": ["test_case_filepath"] 
        # brand_folderは隠し項目のためレイアウトには含めない、または表示してReadonlyにする
    }

    def __init__(self, parent):
        super().__init__(parent)
        self.widgets = {}

        # --- (1) UI部品の定義 ---
        # 1. テストケース選択ボタン
        self.widgets["test_case_filepath"] = wx.FilePickerCtrl(
            self, 
            message="テストケースファイルを選択",
            wildcard="Excel files (*.xlsx)|*.xlsx",
            style=wx.FLP_USE_TEXTCTRL
        )

        # 2. 自動計算されるフォルダパス用（ユーザーには見えなくて良いが、GenericLauncherが値を拾うために必要）
        self.widgets["brand_folder"] = wx.TextCtrl(self, style=wx.TE_READONLY)
        self.widgets["brand_folder"].Hide() # ← 画面上は隠す

        # 3. 共通の出力欄 (invoice_processor_panel.py に準拠)
        self.widgets["-FINAL_RESULT-"] = wx.TextCtrl(self, style=wx.TE_MULTILINE | wx.TE_READONLY)
        self.widgets["-RESULT-"] = wx.TextCtrl(self, style=wx.TE_MULTILINE | wx.TE_READONLY | wx.HSCROLL)
        
        # --- (2) レイアウト設定 ---
        main_sizer = wx.BoxSizer(wx.VERTICAL)
        
        # 入力エリア
        input_box = wx.StaticBox(self, label="設定")
        input_sizer = wx.StaticBoxSizer(input_box, wx.VERTICAL)
        
        input_sizer.Add(wx.StaticText(self, label="テストケース (*.xlsx):"), 0, wx.LEFT|wx.TOP, 5)
        input_sizer.Add(self.widgets["test_case_filepath"], 0, wx.EXPAND|wx.ALL, 5)
        
        # 隠しウィジェットもSizerに追加しておかないと機能しない場合があるが、Hide()しているので見えない
        input_sizer.Add(self.widgets["brand_folder"], 0, wx.EXPAND|wx.ALL, 0)

        main_sizer.Add(input_sizer, 0, wx.EXPAND|wx.ALL, 10)

        # 出力エリア
        main_sizer.Add(wx.StaticLine(self), 0, wx.EXPAND|wx.ALL, 10)
        main_sizer.Add(wx.StaticText(self, label="--- 最終結果 ---"), 0, wx.LEFT|wx.TOP, 10)
        main_sizer.Add(self.widgets["-FINAL_RESULT-"], 1, wx.EXPAND|wx.ALL, 5)
        main_sizer.Add(wx.StaticText(self, label="--- 実行ログ ---"), 0, wx.LEFT|wx.TOP, 10)
        main_sizer.Add(self.widgets["-RESULT-"], 2, wx.EXPAND|wx.ALL, 5)

        self.SetSizer(main_sizer)

        # --- (3) イベント処理 ---
        # ファイルが選ばれたら、フォルダパスを自動計算して隠しフィールドにセットする
        self.widgets["test_case_filepath"].Bind(wx.EVT_FILEPICKER_CHANGED, self.on_file_changed)

    def on_file_changed(self, event):
        """ファイルパスが変更されたら、親フォルダのパスを計算してbrand_folderにセットする"""
        path = event.GetPath()
        if path:
            folder_path = os.path.dirname(path)
            self.widgets["brand_folder"].SetValue(folder_path)

def register_panel():
    """ランチャーに登録する表示名とクラス"""
    return "ブランドサイトテスト (新版)", (BrandTestPanel, "ブランドサイトテスト実行")