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

import time
# 【修正】冒頭でのインポートを削除します (GUIフリーズ回避のため)
# from pywinauto.application import Application
# from pywinauto import Desktop

def _get_window_or_element(parent, selector):
    """
    内部ヘルパー: ウィンドウや要素を特定するためのオブジェクトを返します。
    selectorが辞書の場合は child_window の引数として展開します。
    """
    if not selector:
        return parent
    
    # selectorが辞書（YAMLで定義された {title: "...", auto_id: "..."}）の場合
    if isinstance(selector, dict):
        # Pywinautoの child_window(**kwargs) に渡す
        return parent.child_window(**selector)
    
    # 文字列の場合は title として扱う簡易実装（必要に応じて拡張可能）
    return parent.child_window(title=str(selector))

def _start_app(parameters, variables, window):
    """
    アプリケーションを起動、または実行中のプロセスに接続します。
    - parameters:
        - path: (起動時) 実行ファイルのパス (例: "notepad.exe")。
        - process_id: (接続時) 接続するプロセスID。
        - title: (接続時) 接続するウィンドウのタイトル（正規表現可）。
        - backend: (任意) "uia" (推奨) または "win32"。デフォルトは "uia"。
    戻り値: アプリケーションオブジェクト (app_session)。
    @example_instruction:
        - "「`notepad.exe`を起動し、操作対象として変数`notepad_app`に保存する」"
        - "「プロセスID`1234`のアプリに接続する」"
    """
    # 【修正】ここでインポートすることで、GUI操作時の競合を防ぎます
    from pywinauto.application import Application
    backend = parameters.get("backend", "uia")
    app = Application(backend=backend)
    
    path = parameters.get("path")
    pid = parameters.get("process_id")
    title_pattern = parameters.get("title")
    timeout = int(parameters.get("timeout", 10))

    if path:
        # 新規起動
        app.start(path, timeout=timeout)
    elif pid:
        # プロセスIDで接続
        app.connect(process=int(pid), timeout=timeout)
    elif title_pattern:
        # ウィンドウタイトルで接続
        app.connect(title=title_pattern, timeout=timeout)
    else:
        raise ValueError("アプリケーションを特定するための `path`, `process_id`, `title` のいずれかが必要です。")
    
    return app

def _get_main_window(parameters, variables, window):
    """
    アプリケーションの中から操作対象となるトップレベルウィンドウを特定します。
    - parameters:
        - app_ref: (必須) `start_app` で取得したアプリケーションオブジェクト。
        - selector: (必須) ウィンドウを特定する条件（辞書形式）。例: `{title: "無題 - メモ帳"}`
    戻り値: ウィンドウオブジェクト (window_ref)。
    @example_instruction:
        - "「変数`notepad_app`から、タイトルが`無題 - メモ帳`のウィンドウを取得し、変数`main_win`とする」"
    """
    app = parameters.get("app_ref")
    selector = parameters.get("selector")
    
    if not app:
        raise ValueError("`app_ref` (アプリケーションオブジェクト) が必要です。")
    if not selector:
        # セレクタがない場合は top_window() を試みる
        return app.top_window()
    
    # window(**selector) でウィンドウを特定
    win = app.window(**selector)
    
    # ウィンドウが存在するか待機して確認
    timeout = int(parameters.get("timeout", 10))
    win.wait("exists", timeout=timeout)
    
    return win

def _click_element(parameters, variables, window):
    """
    指定された要素をクリックします。
    - parameters:
        - window_ref: (必須) 操作対象のウィンドウオブジェクト。
        - selector: (必須) クリックしたい要素を特定する条件（辞書形式）。
          例: `{auto_id: "Button1", control_type: "Button"}`
    @example_instruction:
        - "「`計算`ボタンをクリックする」"
    """
    win = parameters.get("window_ref")
    selector = parameters.get("selector")
    
    element = _get_window_or_element(win, selector)
    
    # クリック実行
    element.click_input()

def _type_text(parameters, variables, window):
    """
    指定された要素（または現在のフォーカス）にキー入力を送信します。
    - parameters:
        - window_ref: (必須) 操作対象のウィンドウオブジェクト。
        - selector: (任意) 入力先の要素。省略時はウィンドウ全体へ送信。
        - text: (必須) 入力するテキスト。特殊キーは `{ENTER}` のように指定。
    @example_instruction:
        - "「編集エリアに`Hello World`と入力する」"
        - "「`保存`ダイアログで`{ENTER}`キーを押す」"
    """
    win = parameters.get("window_ref")
    selector = parameters.get("selector")
    text = parameters.get("text", "")
    
    element = _get_window_or_element(win, selector)
    
    # type_keys はフォーカスを当ててからキーストロークを送る
    element.type_keys(text, with_spaces=True)

def _get_text(parameters, variables, window):
    """
    指定された要素のテキストを取得します。
    - parameters:
        - window_ref: (必須) 操作対象のウィンドウオブジェクト。
        - selector: (必須) 要素を特定する条件。
    戻り値: 取得したテキスト文字列。
    @example_instruction:
        - "「`結果表示`ラベルのテキストを取得し、変数`result_val`に保存する」"
    """
    win = parameters.get("window_ref")
    selector = parameters.get("selector")
    
    element = _get_window_or_element(win, selector)
    return element.window_text()

def _wait_for_element(parameters, variables, window):
    """
    指定された要素が表示されるまで待機します。
    - parameters:
        - window_ref: (必須) 操作対象のウィンドウオブジェクト。
        - selector: (必須) 待機対象の要素。
        - timeout: (任意) タイムアウト秒数。
    @example_instruction:
        - "「`完了`メッセージが表示されるまで待機する」"
    """
    win = parameters.get("window_ref")
    selector = parameters.get("selector")
    timeout = int(parameters.get("timeout", 20))
    
    element = _get_window_or_element(win, selector)
    element.wait("visible", timeout=timeout)

def _close_app(parameters, variables, window):
    """
    アプリケーションを終了します。
    - parameters:
        - app_ref: (必須) 終了するアプリケーションオブジェクト。
    @example_instruction:
        - "「変数`notepad_app`のアプリを終了する」"
    """
    app = parameters.get("app_ref")
    if app:
        app.kill()

def register_actions():
    return {
        "desktop_start_app": _start_app,
        "desktop_get_window": _get_main_window,
        "desktop_click": _click_element,
        "desktop_type": _type_text,
        "desktop_get_text": _get_text,
        "desktop_wait": _wait_for_element,
        "desktop_close_app": _close_app,
    }