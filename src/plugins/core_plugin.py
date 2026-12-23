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

import json
import copy
import sys
import os
import datetime
import ast

import logging
logger = logging.getLogger("autopilot.core_plugin")

# --- ▼▼▼ 診断スナップショット機構 (v1.1) インポート安全化 ▼▼▼ ---
_SNAPSHOT_FUNC = None
_SNAPSHOT_RESOLVED = False

def _get_snapshot_func():
    """実行形態(EXE / スクリプト直接実行)に依らず capture_failure_snapshot を解決する"""
    global _SNAPSHOT_FUNC, _SNAPSHOT_RESOLVED
    if _SNAPSHOT_RESOLVED:
        return _SNAPSHOT_FUNC
        
    try:
        from plugins.web_plugin import capture_failure_snapshot
        _SNAPSHOT_FUNC = capture_failure_snapshot
    except Exception:
        try:
            from src.plugins.web_plugin import capture_failure_snapshot
            _SNAPSHOT_FUNC = capture_failure_snapshot
        except Exception as e:
            logger.debug("[snapshot] web_plugin を解決できないため無効化します: %s", e)
            _SNAPSHOT_FUNC = None
            
    _SNAPSHOT_RESOLVED = True
    return _SNAPSHOT_FUNC
# --- ▲▲▲ ---------------------------------------------------- ▲▲▲ ---

# custom_actionsのインポート試行
try:
    import custom_actions
except ImportError:
    custom_actions = None

# ------------------------------------------------------------------------------
# アクション関数定義
# ------------------------------------------------------------------------------

def _run_sub_scenario(parameters, variables, window):
    """
    別のYAMLシナリオファイルを呼び出し、サブルーチンとして実行します。
    - parameters:
        - file: (必須) 呼び出すサブシナリオのファイルパス。
        - variables: (任意) サブシナリオに渡したい変数を含む辞書。
    戻り値: サブシナリオ完了後の、すべての変数を含む辞書オブジェクト。
    @example_instruction:
        - "「`login_module.yaml`という共通ログイン処理を呼び出す」"
    """
    import copy
    import os
    # 循環参照防止のため内部インポート
    from src.rpa_tool import read_yaml_file, run_rpa_scenario, ACTION_MAP
    
    sub_scenario_path = parameters["file"]
    sub_variables_to_pass = parameters.get("variables", {})
    
    if not os.path.exists(sub_scenario_path):
        raise FileNotFoundError(f"Sub scenario file not found: {sub_scenario_path}")

    sub_scenario_steps, _ = read_yaml_file(sub_scenario_path)
    
    # ★本質的修正：親の変数をディープコピーしてメモリ空間を分離
    try:
        scoped_variables = copy.deepcopy(variables)
    except Exception:
        # ブラウザハンドル等コピー不可なものがある場合は浅いコピーで回避
        scoped_variables = variables.copy()
    
    # ★本質的修正：親のモジュール情報を削除（子側で再ロードさせるため）
    if "__custom_actions_module__" in scoped_variables:
        del scoped_variables["__custom_actions_module__"]
        
    scoped_variables.update(sub_variables_to_pass)

    # 特定のリソースを退避
    protected = {k: variables[k] for k in ["browser", "playwright", "excel_app"] if k in variables}

    # ============================================================
    # ✨ 修正追加：コンテキスト認識パスの自動動的同期 (安全確定版)
    # ============================================================
    # 元々の変数「sub_scenario_path」から、そのファイルがあるフォルダの絶対パスを正確に抽出
    target_dir = os.path.dirname(os.path.abspath(sub_scenario_path))
    # 子の独立したメモリ空間（scoped_variables）のパス起点だけをピンポイントに書き換える
    scoped_variables["scenario_path"] = target_dir

    # 実行
    res = run_rpa_scenario(sub_scenario_steps, window, scoped_variables, ACTION_MAP, is_sub_scenario=True)
    
    # 消失時のみ書き戻し
    for k, v in protected.items():
        if variables.get(k) is None: variables[k] = v
    # --- ▲ 変更差分ここまで ---
    
    return res

def _run_custom_action(parameters, variables, window):
    """
    開発者が定義したPython関数を実行します。
    シナリオと同名の.pyファイルがあればそれを優先し、なければsrc/custom_actions.pyを使用します。
    - parameters:
        - function_name: (必須) 実行したい関数の名前（文字列）。
        - args: (任意) 指定した関数に渡したい引数をまとめた辞書。
    戻り値: 実行したカスタム関数の戻り値。
    @example_instruction:
        - "「カスタム関数`calculate_tax`を実行し、結果を受け取る」"
    """
    module_to_use = variables.get('__custom_actions_module__')

    if module_to_use is None:
        if custom_actions is None:
            raise ImportError("カスタムアクションが読み込まれていません。'src/custom_actions.py'が存在するか、シナリオと同じ階層に同名の.pyファイルが存在するか確認してください。")
        module_to_use = custom_actions
    
    function_name = parameters["function_name"]
    args = parameters.get("args", {})
    
    if not hasattr(module_to_use, function_name):
        raise AttributeError(f"アクションファイル '{module_to_use.__name__}.py' に関数 '{function_name}' が見つかりません。")

    custom_function = getattr(module_to_use, function_name)
    
    # 実行前に特定のリソースを退避
    protected = {k: variables[k] for k in ["browser", "playwright", "excel_app"] if k in variables}

    try:
        # 実行
        res = custom_function(variables, **args)

        # 消失時のみ書き戻し
        for k, v in protected.items():
            if variables.get(k) is None: variables[k] = v

        return res

    except Exception as e:
        # --- ▼▼▼ 診断スナップショット連携 (v1.1) ▼▼▼ ---
        func_name = "custom_action"
        if isinstance(parameters, dict):
            func_name = parameters.get("function_name") or func_name

        # ★追加: エラーが発生したカスタムアクションのソースコードを動的に取得
        try:
            import inspect
            if 'custom_function' in locals():
                failed_code = inspect.getsource(custom_function)
        except Exception:
            failed_code = "Source code extraction failed or not available."
            
        snapshot_result = {}
        snapshot_func = _get_snapshot_func()
        
        if snapshot_func:
            try:
                snapshot_result = snapshot_func(
                    variables, parameters, action_name=f"custom_{func_name}", exc=e) or {}
            except Exception:
                pass # スナップショット失敗は業務エラー処理を阻害しない
                
        error_msg = f"カスタムアクション '{func_name}' の実行中に例外が発生しました: {e}"
        
        # 消失時のみ書き戻し (エラー時も保護)
        for k, v in protected.items():
            if variables.get(k) is None: variables[k] = v

        return {
            "ok": False,
            "status": "CUSTOM_ACTION_ERROR",
            "message": error_msg,
            "data": {},
            "error": error_msg,
            "artifacts": snapshot_result.get("artifacts", {}),
            "failedActionCode": failed_code, # ★追加: 取得したソースコードをEnvelopeに格納
        }
        # --- ▲▲▲ -------------------------------- ▲▲▲ ---

# ------------------------------------------------------------------------------
# 既存の標準アクション
# ------------------------------------------------------------------------------

def _set_variable(parameters, variables, window):
    """
    指定された値をそのまま返し、変数として定義するために使用します。
    - parameters:
        - value: (必須) 変数に設定したい値。
    戻り値: `value`パラメータで指定された値そのもの。
    @example_instruction:
        - "「`https://www.google.com/` というURLを、変数`target_url`として保存する」"
    """
    return parameters.get("value")

def _create_envelope(parameters, variables, window):
    """
    EDDP仕様に準拠したResult Envelope（ステータス管理用の辞書）を生成します。
    YAMLシナリオ内で安全にステータスオブジェクトを構築し、親シナリオへ返却するために使用します。
    - parameters:
        - ok: (任意) 処理が成功したかどうかの真偽値（"True" または "False"）。デフォルトは True。
        - status: (任意) ステータスを表す文字列（例: "SUCCESS", "ERROR", "EMPTY_DATA"）。デフォルトは "SUCCESS"。
        - message: (任意) 詳細な結果やエラー内容を表すメッセージ文字列。
        - gui_messages: (任意) GUIログに出力したいメッセージの文字列またはリスト。
        - data: (任意) 後続の処理に引き継ぎたい任意のデータ。
        - error: (任意) エラー発生時の詳細情報（辞書など）。
        - artifacts: (任意) 処理によって生成されたファイルパス等のリスト。
    @example_instruction:
        - "「対象データが0件だったため、ステータスERRORのエンベロープを作成する」"
        - "「すべての処理が完了したことを示す、ステータスSUCCESSのエンベロープを生成する」"
    """
    # 1. 'ok' の文字列/真偽値の安全なパース
    ok_raw = parameters.get("ok", True)
    if isinstance(ok_raw, str):
        is_ok = ok_raw.strip().lower() in ['true', '1', 'yes', 'on']
    else:
        is_ok = bool(ok_raw)

    # 2. 基本項目の取得
    status = str(parameters.get("status", "SUCCESS"))
    message = str(parameters.get("message", ""))

    # 3. オプション項目の取得と型合わせ（gui_messagesが単一文字列で来た場合のケア）
    gui_messages = parameters.get("gui_messages", [])
    if isinstance(gui_messages, str):
        gui_messages = [gui_messages]

    data = parameters.get("data")
    error = parameters.get("error")
    artifacts = parameters.get("artifacts", [])

    # 4. make_resultと完全に同一の構造で辞書を返す
    return {
        "ok": is_ok,
        "status": status,
        "message": message,
        "gui_messages": gui_messages,
        "data": data,
        "error": error,
        "artifacts": artifacts
    }

def _log_to_gui(parameters, variables, window):
    """
    YAMLから渡されたメッセージを、GUIのログエリアに表示します。
    - parameters:
        - message: (必須) GUIログに表示したいメッセージ文字列。
    @example_instruction:
        - "「処理が完了したことをログに表示する」"
    """
    if window: window["-LOG-"].print(parameters.get("message", ""))

def _log_envelope_messages(parameters, variables, window):
    """
    カスタムアクションの戻り値(エンベロープ)に含まれる `gui_messages` を、リストの括弧なしで綺麗にGUIへ出力します。
    Python側で作り込まれた「複数行の装飾ログ（絵文字やインデント付き）」をそのまま画面に表示したい場合に最適です。
    - parameters:
        - envelope: (必須) `make_result` 関数で生成された辞書データを含む変数。
    @example_instruction:
        - "「変数`dl_count_result`の処理結果メッセージ(gui_messages)をログに出力する」"
    """
    envelope = parameters.get("envelope", {})
    
    # --------------------------------------------------------
    # ▼▼▼ テスト用：受け取った直後のデータと型をプリント ▼▼▼
    print(f"\n--- [DEBUG] log_envelope_messages ---")
    print(f"1. 受信直後の型: {type(envelope)}")
    # --------------------------------------------------------

    if isinstance(envelope, str):
        try:
            envelope = ast.literal_eval(envelope)
            # --------------------------------------------------------
            # ▼▼▼ テスト用：復元成功時のデータと型をプリント ▼▼▼
            print(f"2. 復元成功！変換後の型: {type(envelope)}")
            # --------------------------------------------------------
        except (ValueError, SyntaxError) as e:
            # --------------------------------------------------------
            # ▼▼▼ テスト用：復元失敗時のエラーをプリント ▼▼▼
            print(f"2. 復元失敗... 原因: {e}")
            # --------------------------------------------------------
            pass 

    # 辞書(エンベロープ)から gui_messages を取り出す
    messages = []
    if isinstance(envelope, dict):
        messages = envelope.get("gui_messages", [])
        print(f"3. 辞書からメッセージを抽出しました。件数: {len(messages)}件") # テスト用
    elif isinstance(envelope, list):
        messages = envelope
        print(f"3. リストとしてメッセージを抽出しました。件数: {len(messages)}件") # テスト用
    else:
        print(f"3. 抽出スキップ（辞書でもリストでもありませんでした）") # テスト用
        
    print(f"-------------------------------------\n")

    if window and messages:
        for msg in messages:
            window["-LOG-"].print(str(msg))

    return envelope

def _get_current_time(parameters, variables, window):
    """
    現在の日時を指定されたフォーマットの文字列で返します。
    - parameters:
        - format: (任意) 日時の書式。デフォルトは`"%Y/%m/%d %H:%M:%S"`です。
    戻り値: フォーマットされた現在日時の文字列。
    @example_instruction:
        - "「現在時刻を`%Y%m%d`の形式で取得し、変数`today`に保存する」"
    """
    return datetime.datetime.now().strftime(parameters.get("format", "%Y/%m/%d %H:%M:%S"))

def _set_gui_value(parameters, variables, window):
    """
    カスタムGUI上の指定されたウィジェットに値を設定します。
    - parameters:
        - widget_key: (必須) 値を設定したいGUIウィジェットのキー。
        - value: (必須) 設定したい値。
    @example_instruction:
        - "「`result_display`という名前のテキストボックスに、変数`result_text`の値を表示する」"
    """
    if window and hasattr(window, 'set_widget_value'):
        window.set_widget_value(parameters.get("widget_key"), str(parameters.get("value", "")))

def _read_json_file(parameters, variables, window):
    """
    指定されたJSONファイルを読み込み、内容を辞書またはリストとして返します。
    - parameters:
        - filepath: (必須) 読み込むJSONファイルのパス。
        - encoding: (任意) ファイルの文字コード（デフォルト: utf-8）。
    戻り値: 読み込んだJSONデータ（辞書またはリスト）。
    @example_instruction:
        - "「`config.json`ファイルを読み込み、変数`config_data`に保存する」"
    """
    with open(parameters.get("filepath"), 'r', encoding=parameters.get("encoding", "utf-8")) as f:
        return json.load(f)

# ------------------------------------------------------------------------------
# アクション登録
# ------------------------------------------------------------------------------
def register_actions():
    return {
        # "run_sub_scenario": _run_sub_scenario,  # ← 実行エンジン本体(rpa_tool.py)に一本化したため削除
        "run_custom_action": _run_custom_action,
        "log_to_gui": _log_to_gui,
        "log_envelope_messages": _log_envelope_messages,
        "set_variable": _set_variable,
        "get_current_time": _get_current_time,
        "set_gui_value": _set_gui_value,
        "read_json_file": _read_json_file,
        "create_envelope": _create_envelope,
        # if / for のオーバーライドは削除しました（本体で直すべきだからです）
    }