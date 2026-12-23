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

import os
print(f"--- EXECUTING FILE: {os.path.abspath(__file__)} ---")
# rpa_tool.py (最終版)
import ast
import configparser
import importlib.util
import sys
import os
import threading
import time
import re
import yaml
import subprocess
from queue import Queue, Empty
import tempfile
import json
# --- ▼▼▼ ここから追加 ▼▼▼ ---
import uuid
import traceback
from collections import deque
from pathlib import Path
# --- ▲▲▲ 追加はここまで ▲▲▲ ---
import pyperclip
import shutil

# --- ▼▼▼ 機密情報のマスキング用キーワードリスト（小文字で定義） ▼▼▼ ---
SENSITIVE_KEYWORDS = ["password", "pw", "token", "apikey", "secret", "credential"]
# --- ▲▲▲ ---

# --- ▼▼▼ パス解決ブロック (これが正しい形です) ▼▼▼ ---
if getattr(sys, 'frozen', False):
    # .exeの場合、PyInstallerが展開した一時フォルダが基準
    project_root = sys._MEIPASS
else:
    # .pyの場合、このファイルの親(src)の親(プロジェクトルート)を基準にする
    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# プロジェクトルートをPythonの検索パスの先頭に追加
if project_root not in sys.path:
    sys.path.insert(0, project_root)
# --- ▲▲▲ ---

if getattr(sys, 'frozen', False):
    # --onefile の場合、展開先の一時フォルダ(sys._MEIPASS)内にある
    # ms-playwright フォルダを指定する
    browsers_path = os.path.join(sys._MEIPASS, 'ms-playwright')
    os.environ['PLAYWRIGHT_BROWSERS_PATH'] = browsers_path

import wx
import wx.stc as stc

# --- custom_actionsは 'src' パスを追加した後にインポート ---
try:
    from src import custom_actions
except ImportError:
    custom_actions = None

from src import ipc_socket # ← この行を追加してください

# ▼▼▼ パス解決の修正 ▼▼▼
# rag_pipeline へのパスを通しつつ、yaml_parser を安全にインポート
#rag_dir = Path(__file__).resolve().parent.parent / 'rag_pipeline'
#dse_dir = Path(__file__).resolve().parent / 'dse'

# ▼▼▼ パス解決とYAMLブロック解析の統合 ▼▼▼
dse_dir = Path(__file__).resolve().parent / 'dse'
if str(dse_dir) not in sys.path:
    sys.path.append(str(dse_dir))

def parse_yaml_for_function_blocks(file_path: str) -> dict[int, str]:
    """
    YAMLファイルを1行ずつ読み込み、各ステップのインデックスとFunctionBlockIdの対応マップを作成する。
    """
    step_to_block_map = {}
    current_block_id = None
    step_index = 0

    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            for line in f:
                stripped_line = line.strip()
                if stripped_line.startswith('#'):
                    match = re.search(r'@function_block:\s*(\S+)', stripped_line)
                    if match:
                        current_block_id = match.group(1).strip()
                        continue
                if stripped_line.startswith('- ') or stripped_line == '-':
                    if current_block_id:
                        step_to_block_map[step_index] = current_block_id
                    step_index += 1
        return step_to_block_map
    except FileNotFoundError:
        return {}
    except Exception:
        return {}
# ▲▲▲

plugin_modules = [
    'src.plugins.core_plugin', 
    'src.plugins.web_plugin',
    'src.plugins.excel_plugin',
    'src.plugins.csv_plugin',
    'src.plugins.voice_plugin',
    'src.plugins.integration_plugin',
    'src.plugins.desktop_plugin',
]

def load_plugins_and_get_actions():
    """プラグインを動的に読み込む"""
    all_actions = {}
    for module_name in plugin_modules:
        try:
            plugin_module = importlib.import_module(module_name)
            if hasattr(plugin_module, 'register_actions'):
                actions = plugin_module.register_actions()
                all_actions.update(actions)
        except ImportError as e:
            print(f"ERROR: Could not import plugin '{module_name}': {e}")
    return all_actions

def read_yaml_file(filepath):
    encodings_to_try = ['utf-8', 'utf-8-sig', 'utf-16', 'shift_jis']
    for encoding in encodings_to_try:
        try:
            with open(filepath, 'r', encoding=encoding) as f:
                content = yaml.safe_load(f)
                return content, encoding
        except UnicodeDecodeError:
            continue
        except Exception as e:
            raise e
    return None, None

def _ensure_list(val):
    """
    変数展開の影響で文字列化されたリスト構造を、安全にPythonオブジェクトへ復元します。
    """
    if isinstance(val, list):
        return val
    if isinstance(val, str) and (val.startswith('[') or val.startswith('{')):
        try:
            # 安全にリテラル評価を行い、文字列をリストや辞書に戻す
            import ast
            return ast.literal_eval(val)
        except (ValueError, SyntaxError):
            return val
    return val

def read_yaml_from_text(text):
    try:
        return yaml.safe_load(text)
    except Exception as e:
        raise e

def validate_scenario_syntax(steps):
    defined_variables = set()
    for i, step in enumerate(steps):
        step_num = i + 1
        if "output_variable" in step:
            defined_variables.add(step["output_variable"])
        params = step.get("parameters", {})
        ref_keys = ["page_ref", "browser_ref"]
        for key in ref_keys:
            if key in params:
                value = params[key]
                if not isinstance(value, str):
                    return f"ステップ {step_num}: `{key}`の値は文字列である必要があります。"
                match = re.match(r"^\s*\{\{\s*(.*?)\s*\}\}\s*$", value)
                if not match:
                    return f"ステップ {step_num}: `{key}`の値 '{value}' は `{{...}}` で囲む必要があります。"
                var_name = match.group(1)
                if var_name not in defined_variables:
                    return f"ステップ {step_num}: `{key}` で参照されている変数 '{var_name}' は、前のステップで定義されていません。"
    return None

def _substitute_variables(data, variables):
    if isinstance(data, dict):
        return {k: _substitute_variables(v, variables) for k, v in data.items()}
    if isinstance(data, list):
        return [_substitute_variables(i, variables) for i in data]
    if not isinstance(data, str):
        return data

    # --- ▼▼▼ ここからが新しいロジック ▼▼▼ ---
    # {{...}} 形式のプレースホルダーをすべて見つける
    matches = re.findall(r"\{\{(.*?)\}\}", data)
    
    # プレースホルダーがなければ、そのままの文字列を返す
    if not matches:
        return data

    # プレースホルダーが一つだけで、文字列全体がそのプレースホルダーの場合
    # (例: "{{ test_case }}")
    # この場合は、変数の型（リストや辞書など）を維持したまま返す
    if len(matches) == 1 and data.strip() == f"{{{{{matches[0]}}}}}":
        var_name_full = matches[0].strip()
        parts = var_name_full.split('.')
        
        value = variables
        try:
            for part in parts:
                if isinstance(value, dict):
                    value = value.get(part)
                else: # 辞書でないものにドットアクセスしようとした場合
                    return data # 見つからなければ元の文字列を返す
            return value
        except (KeyError, TypeError):
            return data # 見つからなければ元の文字列を返す

    # 文字列内にプレースホルダーが埋め込まれている場合
    # (例: "ファイル名は {{ test_case.ScreenshotFileName }} です")
    # この場合は、すべての変数を文字列に変換して埋め込む
    else:
        temp_data = data
        for var_name_full in matches:
            var_name_full_stripped = var_name_full.strip()
            parts = var_name_full_stripped.split('.')
            
            value = variables
            found = True
            try:
                for part in parts:
                    if isinstance(value, dict):
                        value = value.get(part)
                    else:
                        found = False
                        break
                if found:
                    temp_data = temp_data.replace(f"{{{{{var_name_full}}}}}", str(value))
            except (KeyError, TypeError):
                pass # 見つからなければ置換しない
        return temp_data
    # --- ▲▲▲ 新しいロジックはここまで ▲▲▲ ---

def convert_codegen_code_to_yaml(python_code_string):
    def parse_codegen_chain(chain_str):
        iframe_selectors, target_selector_parts = [], []
        parts = re.split(r'\.(?=[a-zA-Z])', chain_str)
        i = 0
        while i < len(parts):
            part = parts[i]
            m_frame = re.match(r'frame_locator\((.+)\)', part)
            if m_frame:
                iframe_selectors.append(m_frame.group(1).strip("'\"").replace('\\"', '"'))
                i += 1
                continue
            if "locator(" in part and (i + 1 < len(parts) and parts[i+1] == "content_frame"):
                m_loc = re.match(r'locator\((.+)\)', part)
                if m_loc:
                    iframe_selectors.append(m_loc.group(1).strip("'\"").replace('\\"', '"'))
                i += 2
                continue
            m_role = re.match(r'get_by_role\("([^"]+)",\s*name="([^"]+)"\)', part)
            if m_role:
                target_selector_parts.append(f'role={m_role.group(1)}[name="{m_role.group(2)}"]')
            elif (m_text := re.match(r'get_by_text\("([^"]+)"\)', part)):
                target_selector_parts.append(f'text="{m_text.group(1)}"')
            elif (m_label := re.match(r'get_by_label\("([^"]+)"\)', part)):
                target_selector_parts.append(f'label="{m_label.group(1)}"')
            elif (m_locator := re.match(r'locator\((.+)\)', part)):
                target_selector_parts.append(m_locator.group(1).strip("'\"").replace('\\"', '"'))
            else:
                target_selector_parts.append(f"UNSUPPORTED[{part}]")
            i += 1
        return iframe_selectors, " >> ".join(target_selector_parts)

    steps = []
    in_run_function = False
    action_pattern = re.compile(r"^\s*page\.(.+?)\.(click|fill|press|check|select_option)\((.*)\)")
    navigate_pattern = re.compile(r'^\s*page\.goto\("([^"]+)"\)')
    for line in python_code_string.splitlines():
        if "def run(playwright: Playwright)" in line: in_run_function = True; continue
        if line.strip().startswith("with sync_playwright()"): in_run_function = False; continue
        if not in_run_function: continue
        stripped_line = line.strip()
        if not stripped_line or stripped_line.startswith("#"): continue
        step, nav_match, act_match = {}, navigate_pattern.match(stripped_line), action_pattern.match(stripped_line)
        if nav_match:
            step = {"step_name": f"'{nav_match.group(1)[:40]}...' へ移動", "action": "navigate_to", "parameters": {"url": nav_match.group(1)}}
        elif act_match:
            locator_chain, action_type, action_args_str = act_match.groups()
            iframe_selectors, target_selector = parse_codegen_chain(locator_chain)
            action_map = {"click": "click_element", "fill": "type_text", "press": "press_key", "check": "check_element", "select_option": "select_option"}
            iframe_action_map = {"click": "click_in_iframe", "fill": "type_in_iframe", "check": "check_in_iframe", "select_option": "select_option_in_iframe"}
            if iframe_selectors:
                if action_type in iframe_action_map:
                    step["action"] = iframe_action_map[action_type]
                    step["parameters"] = {"iframe_selectors": iframe_selectors, "target_selector": target_selector}
                    if action_type == "fill": step["parameters"]["text_to_type"] = action_args_str.strip("'\"")
                    elif action_type == "select_option": step["parameters"]["value"] = action_args_str.strip("'\"")
                else: step["action"] = f"unsupported_iframe_{action_type}"
            else:
                if action_type in action_map:
                    step["action"] = action_map[action_type]
                    step["parameters"] = {"selector": target_selector}
                    if action_type == "fill": step["parameters"]["text_to_type"] = action_args_str.strip("'\"")
                    elif action_type == "press": step["parameters"]["key"] = action_args_str.strip("'\"")
                    elif action_type == "select_option": step["parameters"]["value"] = action_args_str.strip("'\"")
            step["step_name"] = f"'{target_selector}' に対して {step.get('action', 'unknown')} を実行"
        if step: steps.append(step)
    start_step = {"step_name": "ブラウザを起動", "action": "start_browser", "parameters": {"headless": False}, "output_variable": "browser_session"}
    end_step = {"step_name": "ブラウザを終了", "action": "close_browser", "parameters": {"browser_ref": "{{ browser_session }}"}}
    for step in steps: step["parameters"]["page_ref"] = "{{ browser_session }}"
    final_steps = [start_step] + steps + [end_step]
    yaml_parts = ["# 自動生成されたシナリオです。step_nameの修正や、output_variableの追加を検討してください。", "---"]
    for i, step in enumerate(final_steps):
        yaml_parts.append(f"\n# Step {i+1}/{len(final_steps)}"); yaml_parts.append(yaml.dump([step], allow_unicode=True, sort_keys=False).strip())
    return "\n".join(yaml_parts)

def safe_eval_condition(condition_str):
    """
    安全に条件式を評価する。Windowsのファイルパスに含まれるバックスラッシュを
    正しく扱えるように修正済み。
    """
    # --- ▼▼▼ 新しいヘルパー関数を、この関数の中に追加 ▼▼▼ ---
    def _get_value_from_literal_str(literal_str):
        s = literal_str.strip()
        # 文字列リテラルの場合、ast.literal_evalを避け、単純にクォートを外す
        if (s.startswith("'") and s.endswith("'")) or \
           (s.startswith('"') and s.endswith('"')):
            return s[1:-1]
        # それ以外の型（数値、真偽値、None）は安全なliteral_evalに任せる
        else:
            return ast.literal_eval(s)
    # --- ▲▲▲ ---

    sub_conditions = [s.strip() for s in condition_str.split(' and ')]
    for sub_condition in sub_conditions:
        operators = {
            '==': lambda a, b: a == b, '!=': lambda a, b: a != b,
            '>': lambda a, b: a > b, '<': lambda a, b: a < b,
            '>=': lambda a, b: a >= b, '<=': lambda a, b: a <= b,
        }
        evaluated_once = False
        for op_str, op_func in operators.items():
            if op_str in sub_condition:
                try:
                    left_str, right_str = sub_condition.split(op_str, 1)
                    
                    # --- ▼▼▼ ast.literal_evalを新しいヘルパー関数に置き換え ▼▼▼ ---
                    left_val = _get_value_from_literal_str(left_str)
                    right_val = _get_value_from_literal_str(right_str)
                    # --- ▲▲▲ ---
                    
                    if not op_func(left_val, right_val):
                        return False
                    evaluated_once = True
                    break
                except (ValueError, SyntaxError):
                    raise ValueError(f"条件式の値の形式が不正です: {sub_condition}")
        if not evaluated_once:
             raise ValueError(f"対応していない演算子が条件式に含まれています: {sub_condition}")
    return True

def record_and_generate_scenario_wx(url, frame):
    frame.log_print("シナリオの記録を開始します... 記録用のブラウザを操作してください。")
    temp_filepath = None
    try:
        with tempfile.NamedTemporaryFile(mode="w+", delete=False, suffix=".py", encoding="utf-8") as temp_f:
            temp_filepath = temp_f.name
        subprocess.run(["playwright", "codegen", url, "--output", temp_filepath], check=True)
        with open(temp_filepath, "r", encoding="utf-8") as f:
            recorded_code = f.read()
        if not recorded_code or "page.goto" not in recorded_code:
            frame.log_print("記録がキャンセルされました。操作は記録されませんでした。")
            return
        frame.log_print("記録を終了しました。YAMLへの変換処理を開始します...")
        yaml_text = convert_codegen_code_to_yaml(recorded_code)
        wx.CallAfter(frame.editor_ctrl.SetText, yaml_text)
        frame.log_print("✅ YAMLへの変換が完了し、エディタに反映しました。")
    except FileNotFoundError:
        wx.CallAfter(wx.MessageBox, "`playwright`コマンドが見つかりません。", "エラー", wx.OK | wx.ICON_ERROR)
    except subprocess.CalledProcessError as e:
        wx.CallAfter(wx.MessageBox, f"Codegenの実行に失敗しました。\nURLが正しいか確認してください。\n詳細: {e}", "エラー", wx.OK | wx.ICON_ERROR)
    except Exception as e:
        wx.CallAfter(wx.MessageBox, f"記録中に予期せぬエラーが発生しました:\n{e}", "エラー", wx.OK | wx.ICON_ERROR)
    finally:
        if temp_filepath and os.path.exists(temp_filepath):
            os.remove(temp_filepath)

def create_new_profile_wx(profile_name, frame):
    from playwright.sync_api import sync_playwright
    if not profile_name or re.search(r'[\\/:*?"<>|]', profile_name):
        wx.CallAfter(wx.MessageBox, "無効なプロファイル名です。", "エラー", wx.OK | wx.ICON_ERROR)
        return
    profiles_dir = "profiles"
    os.makedirs(profiles_dir, exist_ok=True)
    user_data_dir = os.path.join(profiles_dir, profile_name)
    if os.path.exists(user_data_dir):
        wx.CallAfter(wx.MessageBox, f"プロファイル '{profile_name}' は既に存在します。", "情報", wx.OK | wx.ICON_INFORMATION)
        return
    frame.log_print(f"新しいプロファイル '{profile_name}' を作成中...")
    try:
        with sync_playwright() as p:
            context = p.chromium.launch_persistent_context(user_data_dir, headless=True, channel="chrome")
            context.close()
        frame.log_print(f"✅ プロファイル '{profile_name}' を作成しました。場所: {user_data_dir}")
        wx.CallAfter(wx.MessageBox, f"プロファイル '{profile_name}' を作成しました。", "成功", wx.OK | wx.ICON_INFORMATION)
    except Exception as e:
        frame.log_print(f"❌ プロファイル作成中にエラーが発生しました: {e}")
        wx.CallAfter(wx.MessageBox, f"プロファイル作成エラー: {e}", "エラー", wx.OK | wx.ICON_ERROR)
    
def _sanitize_variables(data, current_key=None):
    """
    GUIに表示するため、複雑なオブジェクトを除外し、
    辞書やリストの中身も再帰的にチェックして変数を単純化・マスキングする。
    """
    # ▼▼▼ 1. キー名ベースのマスキング判定 ▼▼▼completed_dir
    # キー名に機密キーワードが含まれていれば、中身の型に関わらず強制マスキング
    if isinstance(current_key, str):
        key_lower = current_key.lower()
        if any(keyword in key_lower for keyword in SENSITIVE_KEYWORDS):
            return "********"
    # ▲▲▲

    # 文字列, 数値, 真偽値, Noneはそのまま返す
    if isinstance(data, (str, int, float, bool, type(None))):
        return data
        
    # 辞書の場合は、各要素を再帰的に処理
    elif isinstance(data, dict):
        safe_dict = {}
        
        # ▼▼▼ 2. inputParameters 漏洩防止のスマート判定 ▼▼▼
        # type_text アクション等で、セレクタ名に password が含まれる場合、
        # text_to_type の中身も保護する（キー名がpasswordでなくても保護する仕組み）
        is_password_input = False
        if "selector" in data and isinstance(data["selector"], str):
            sel_lower = data["selector"].lower()
            if any(kw in sel_lower for kw in SENSITIVE_KEYWORDS):
                is_password_input = True
        # ▲▲▲
        
        for key, value in data.items():
            if isinstance(key, str):
                # スマート判定に合致した場合は強制マスキング
                if is_password_input and key == "text_to_type":
                    safe_dict[key] = "********"
                else:
                    # 通常の再帰呼び出し（子の判定用にキー名を引き継ぐ）
                    safe_dict[key] = _sanitize_variables(value, current_key=key)
        return safe_dict
        
    # リストの場合は、各要素を再帰的に処理
    elif isinstance(data, list):
        # リスト要素にはキー名がないため、親のキー名を引き継ぐ
        return [_sanitize_variables(item, current_key=current_key) for item in data]
        
    # ▼▼▼ 【修正版】Playwrightオブジェクトなどを検知 ▼▼▼
    elif hasattr(data, '__class__'):
        cls_name = data.__class__.__name__
        forbidden_keywords = ['Page', 'Browser', 'Playwright', 'BrowserContext', 'ElementHandle', 'Frame', 'Locator']
        
        # 危険なキーワードが含まれる場合のみ、ここで return する
        if any(k in cls_name for k in forbidden_keywords):
            return f"<{cls_name} Object (Saved safely)>"
            
        # 【重要】キーワードに合致しない一般オブジェクトは、ここで文字列化して返す
        # これがないと None になってしまいます
        return f"<{cls_name} object>"
    # --- ▲▲▲ ------------------------------------ ▲▲▲ ---
    
    else:
        return f"<{type(data).__name__} object>"

def _extract_business_label(variables, fallback_name="untitled"):
    """
    variables 内の設定辞書から (business_id, business_name, biz_label) を抽出する。
    Windows禁止文字を除去し、DSE側と同一の '[BusinessID]_BusinessName' 形式へ正規化する。
    """
    candidates = []
    if isinstance(variables, dict):
        g_env = variables.get("global_config_envelope")
        if isinstance(g_env, dict) and isinstance(g_env.get("data"), dict) and isinstance(g_env["data"].get("settings"), dict):
            candidates.append(g_env["data"]["settings"])
        if isinstance(variables.get("global_settings"), dict):
            candidates.append(variables["global_settings"])
        e_data = variables.get("excel_data")
        if isinstance(e_data, dict) and isinstance(e_data.get("settings"), dict):
            candidates.append(e_data["settings"])
        e_env = variables.get("excel_result_envelope")
        if isinstance(e_env, dict) and isinstance(e_env.get("data"), dict) and isinstance(e_env["data"].get("settings"), dict):
            candidates.append(e_env["data"]["settings"])
        if isinstance(variables.get("settings"), dict):
            candidates.append(variables["settings"])

    biz_id = ""
    biz_name = ""
    for c in candidates:
        if not biz_id:
            biz_id = str(c.get("BusinessID") or "").strip()
        if not biz_name:
            biz_name = str(c.get("BusinessName") or c.get("ProjectName") or c.get("BrandName") or "").strip()

    safe_id = re.sub(r'[\\/*?:"<>|]', "", biz_id).replace(" ", "_")
    safe_name = re.sub(r'[\\/*?:"<>|]', "", biz_name).replace(" ", "_")

    if safe_id and safe_name:
        biz_label = f"[{safe_id}]_{safe_name}"
    elif safe_name:
        biz_label = safe_name
    elif safe_id:
        biz_label = f"[{safe_id}]"
    else:
        biz_label = fallback_name

    return biz_id, biz_name, biz_label

# --- ▼▼▼ RPA実行エンジンの本体 (最終修正版) ▼▼▼ ---
def run_rpa_scenario(scenario_steps, window, variables, action_map, 
                     is_sub_scenario=False, 
                     full_scenario_text="",
                     execution_trace=None,
                     scenario_filepath="",
                     log_root_path=None,
                     sub_scenario_filepath=None, # <= サブシナリオのパス (サブ実行時のみ)
                     calling_step_info=None, # <= 呼び出し元のステップ情報 (サブ実行時のみ)
                     loaded_scenarios_cache=None,
                     debug_agent=None,
                     log_id=None,
                     ignored_exceptions=None # ▼ 追加: 無視されたエラーの追跡リスト
                    ):
    
    # --- ▼▼▼ 大本シナリオパス (root_scenario_path) の不変保持 ▼▼▼ ---
    if not is_sub_scenario:
        _root_candidate = scenario_filepath or variables.get("scenario_path")
        if _root_candidate:
            variables["root_scenario_path"] = str(Path(_root_candidate).resolve())

    # --- [DSE連携] ルート基準のシナリオ相対パス解決ヘルパー (非破壊・フォールバック付き) ---
    def _get_scenario_rel_key(target_fp: str) -> str:
        if not target_fp:
            return ""
        p_target = Path(target_fp).resolve()
        root_p = variables.get("root_scenario_path")
        if root_p:
            try:
                rel = p_target.relative_to(Path(root_p).resolve().parent).as_posix()
                if not rel.startswith(".."):
                    return rel
            except ValueError:
                pass
        return p_target.name

    current_scenario_rel_path = _get_scenario_rel_key(scenario_filepath)
    # --- ▲▲▲ ---------------------------------------------------- ▲▲▲ ---

    # --- ▼▼▼ 診断スナップショット機構 (v1.1) 初期化 ▼▼▼ ---
    variables.setdefault("max_snapshots", 5)
    variables["snapshot_count"] = 0
    variables["_snapshot_limit_warned"] = False
    variables.setdefault("error_artifacts", [])
    # --- ▲▲▲ -------------------------------------- ▲▲▲ ---

    # ▼ 追加: リストの初期化（参照渡しで全階層で共有する）
    if ignored_exceptions is None:
        ignored_exceptions = []
    
    # --- ★ 追加: IDとパスの解決ロジック ---
    # ランチャーからIDが渡されていればそれを使い、直接呼び出された場合は新規発行する
    current_log_id = log_id if log_id else str(uuid.uuid4())
    short_id = current_log_id[:8]
    
    # ▼▼▼ 追加: 実行前にシナリオ名（カセット名）を取得しておく ▼▼▼
    current_scenario_name = Path(scenario_filepath).stem if scenario_filepath else "untitled"
    # ▲▲▲ 追加ここまで ▲▲▲

    # ログ出力先ディレクトリの確定
    # log_root_pathが指定されていればそこを使い、なければカレントディレクトリ直下の logs を使う
    base_log_dir = Path(log_root_path) if log_root_path else Path(os.getcwd()) / "logs"
    completed_dir = base_log_dir / "completed_logs" # 変更: success_dir -> completed_dir
    error_dir = base_log_dir / "error_logs"
    
    # ▼▼▼ 修正版: カセット配下の error_snapshots 内の古いスナップショットを一括削除 ▼▼▼
    if not is_sub_scenario:
        try:
            _sc_path = variables.get("scenario_path") or scenario_filepath
            
            if _sc_path and Path(_sc_path).is_file():
                base_dir = Path(_sc_path).resolve().parent
            else:
                base_dir = Path.cwd()
                
            # カセット配下にあるすべての "logs/error_snapshots" フォルダを再帰的に検索
            target_dirs = list(base_dir.rglob("logs/error_snapshots"))
            if not target_dirs and (base_dir / "logs" / "error_snapshots").exists():
                target_dirs = [base_dir / "logs" / "error_snapshots"]

            log_key = "-LOG-"
            total_deleted = 0
            
            for snap_dir in target_dirs:
                if snap_dir.exists():
                    if window:
                        try: window[log_key].print(f"[CLEANUP] 診断スナップショット掃除対象: {snap_dir}")
                        except Exception: print(f"[CLEANUP] 診断スナップショット掃除対象: {snap_dir}")
                    else:
                        print(f"[CLEANUP] 診断スナップショット掃除対象: {snap_dir}")

                    # 画像とHTMLのみを安全に削除
                    for ext in ('*.png', '*.html'):
                        for file_path in snap_dir.glob(ext):
                            if file_path.is_file():
                                try:
                                    file_path.unlink()
                                    total_deleted += 1
                                except Exception:
                                    pass

            if total_deleted > 0:
                msg = f"  └ 合計 {total_deleted}件の古いスナップショット(.png/.html)を削除しました。"
                if window:
                    try: window[log_key].print(msg)
                    except Exception: print(msg)
                else:
                    print(msg)

        except Exception as e:
            print(f"[WARN] スナップショットのクリーンアップに失敗しました: {e}")
    # ▲▲▲ ここまで修正 ▲▲▲

    # フォルダが存在しない場合は作成
    completed_dir.mkdir(parents=True, exist_ok=True)
    error_dir.mkdir(parents=True, exist_ok=True)
    # -----------------------------------

    execution_mode = 'CONTINUE'
    log_key = "-LOG-"

    # ▼▼▼ 追加: キャッシュの初期化と自身の登録 ▼▼▼
    if loaded_scenarios_cache is None:
        loaded_scenarios_cache = {}
        
    if scenario_filepath and full_scenario_text:
        cache_key = current_scenario_rel_path or Path(scenario_filepath).name
        if cache_key not in loaded_scenarios_cache:
            loaded_scenarios_cache[cache_key] = full_scenario_text
    # ▲▲▲

    if not is_sub_scenario and window: window[log_key].print("--- RPAシナリオ実行開始 ---")

    # --- ▼▼▼ このブロックを丸ごと追加してください ▼▼▼ ---
    # シナリオ固有のカスタムアクションを動的に読み込む
    #if not is_sub_scenario and scenario_filepath:
    # サブシナリオであっても、新しいディレクトリのpyファイルをロードする必要があるため条件を緩和
    #if scenario_filepath:
    # ★追加: 前回読み込んだファイルと同じなら、リロードもログ出力もしない
    if scenario_filepath and variables.get('__loaded_scenario_path__') != str(Path(scenario_filepath).resolve()):
        try:
            py_filepath = Path(scenario_filepath).with_suffix('.py')
            if py_filepath.exists():
                module_name = py_filepath.stem
                spec = importlib.util.spec_from_file_location(module_name, py_filepath)
                custom_module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(custom_module)
                # 読み込んだモジュールを、後続のステップで使えるように変数辞書に格納
                variables['__custom_actions_module__'] = custom_module

                # ★追加: 読み込んだパスを記録しておく
                variables['__loaded_scenario_path__'] = str(Path(scenario_filepath).resolve())

                if window:
                    window[log_key].print(f"  [INFO] シナリオ固有のアクションファイル '{py_filepath.name}' を読み込みました。")
        except Exception as e:
            if window:
                window[log_key].print(f"  [WARN] シナリオ固有アクションの読み込みに失敗しました: {e}")
    # --- ▲▲▲ 追加はここまで ▲▲▲ ---

    # ▼▼▼ 変更点1：シナリオ開始時にYAMLを事前解析 ▼▼▼
    step_to_block_map = {}
    if scenario_filepath and Path(scenario_filepath).is_file():
        step_to_block_map = parse_yaml_for_function_blocks(scenario_filepath)
    # ▲▲▲

    if execution_trace is None:
        # --- ▼▼▼ maxlen=5 の制限を解除 ▼▼▼ ---
        execution_trace = deque() 
        # --- ▲▲▲ ---

    evaluation_mode = variables.get("__evaluation_mode__", "safe")
    error_occurred = False

    # ▼▼▼ 変更点1：最終ステップの結果を保持する変数を追加 ▼▼▼
    final_step_result = None
    # ▲▲▲

    try:
        # --- ▼▼▼ 変更点2：戻り値にexecution_traceを追加 ▼▼▼ ---
        if not scenario_steps: return variables, execution_trace
        # --- ▲▲▲ ---

        # ★追加：実行直前にデータの整合性をチェックし、文字列化を修復する
        # scenario_steps 自体が文字列化されているケースに対応
        scenario_steps = _ensure_list(scenario_steps)

        for i, step in enumerate(scenario_steps):
            # --- ▼▼▼ 古い if is_debug_mode... を全削除し、これに置き換え ▼▼▼ ---
            if debug_agent and not is_sub_scenario and step.get("debug", {}).get("breakpoint"):
                if window: window[log_key].print(f"  ⛔ ブレークポイント到達: {step.get('step_name', f'Step {i+1}')}")
                
                # エージェント経由でIDEへ報告
                debug_agent.send_status("PAUSED", {
                    "step_id": step.get('step_id', str(i)),
                    "variableState": _sanitize_variables(variables)
                })
                # IDEからの再開指示を待つ
                debug_agent.wait_for_resume()
                
                if window: window[log_key].print("  ▶️ 処理を再開します")
            # --- ▲▲▲ ---------------------------------------------------- ---

            step_name = step.get("step_name", f"無名ステップ {i+1}")
            log_prefix = "  " if is_sub_scenario else ""
            try:
                action = step.get("action")
                # --- ▼▼▼ run_sub_scenario の処理ブロック (v3.4 ハイブリッド後方互換版) ▼▼▼ ---
                if action == 'run_sub_scenario':
                    # --- 1. パス解決と変数準備 (鉄則1: 現行の安全なパス解決を完全維持) ---
                    processed_step_for_path = _substitute_variables(step, variables)
                    relative_sub_path = processed_step_for_path.get("parameters", {}).get("file")
                    if not relative_sub_path:
                        raise ValueError("run_sub_scenario アクションに 'file' パラメータが指定されていません。")
                    base_dir = Path(scenario_filepath).parent if scenario_filepath and Path(scenario_filepath).is_file() else Path.cwd()
                    sub_scenario_path = (base_dir / relative_sub_path).resolve()
                    if not sub_scenario_path.is_file():
                        raise FileNotFoundError(f"サブシナリオファイルが見つかりません: '{sub_scenario_path}' (元指定: '{relative_sub_path}')")

                    parameters = _substitute_variables(step.get("parameters", {}), variables)
                    sub_variables_to_pass = parameters.get("variables", {})
                    output_variable = processed_step_for_path.get("output_variable")
                    sub_scenario_steps, _ = read_yaml_file(str(sub_scenario_path))

                    try:
                        with open(str(sub_scenario_path), 'r', encoding='utf-8-sig') as f:
                            sub_scenario_text_content = f.read()
                    except Exception:
                        sub_scenario_text_content = f"# FAILED TO READ SUB-SCENARIO TEXT: {str(sub_scenario_path)}\n"

                    # --- 2. 退避処理 (scenario_path および カスタムアクションモジュール) ---
                    original_scenario_path = variables.get('scenario_path')
                    original_custom_mod = variables.get('__custom_actions_module__')
                    original_loaded_path = variables.get('__loaded_scenario_path__')

                    # 鉄則2: output_variable の有無でメモリ空間の分離(サンドボックス化)を切り替え
                    if output_variable:
                        import copy
                        try:
                            scoped_variables = copy.deepcopy(variables)
                        except Exception:
                            # SafeBrowserSession等は__deepcopy__を持つが、念のためフォールバック
                            scoped_variables = variables.copy()
                    else:
                        # レガシー互換モード: 浅い結合ベースで親空間へマージする準備
                        scoped_variables = variables.copy()

                    scoped_variables.update(sub_variables_to_pass)
                    scoped_variables['scenario_path'] = str(sub_scenario_path)

                    # 鉄則3: 子階層に同名.pyが存在する場合のみ、親のモジュール情報をリセットして再ロードさせる
                    sub_py_filepath = sub_scenario_path.with_suffix('.py')
                    has_sub_py = sub_py_filepath.is_file()
                    if has_sub_py:
                        scoped_variables.pop('__custom_actions_module__', None)
                        scoped_variables.pop('__loaded_scenario_path__', None)

                    calling_info = {"name": step_name, "index": i, "main_file": scenario_filepath}

                    # --- 3. 呼び出しとエラーハンドリング ---
                    try:
                        sub_result = run_rpa_scenario(
                            sub_scenario_steps, window, scoped_variables, action_map,
                            is_sub_scenario=True,
                            full_scenario_text=sub_scenario_text_content,
                            execution_trace=execution_trace,
                            scenario_filepath=str(sub_scenario_path),
                            log_root_path=log_root_path,
                            sub_scenario_filepath=str(sub_scenario_path),
                            calling_step_info=calling_info,
                            loaded_scenarios_cache=loaded_scenarios_cache,
                            debug_agent=debug_agent,
                            ignored_exceptions=ignored_exceptions
                        )
                        returned_vars, execution_trace = sub_result

                        # --- 4. 結果の反映 (新旧モード自動分岐) ---
                        if output_variable:
                            # 【新アーキテクチャモード】親変数は汚染せず、返却エンベロープのみを抽出して格納
                            envelope = (returned_vars.get(output_variable)
                                or returned_vars.get("export_result")
                                or returned_vars.get("sub_result_envelope")
                            )
                            variables[output_variable] = envelope
                            if window:
                                window[log_key].print(f"    └ [サンドボックス完了] 変数 '{output_variable}' にサブシナリオ結果を格納しました。")
                        else:
                            # 【レガシー互換モード】従来通りサブシナリオの全変数を親空間に反映
                            variables.update(returned_vars)
                            if window:
                                window[log_key].print(f"    └ [レガシーモード: 変数共有] サブシナリオ '{relative_sub_path}' の変数を親空間にマージしました。")

                        continue

                    except Exception as sub_error:
                        ignore_error = parameters.get("ignore_error", False)

                        if ignore_error:
                            error_msg = f"⚠️ サブシナリオ '{relative_sub_path}' でエラーが発生しましたが、設定により続行します。\n詳細: {sub_error}"
                            if window:
                                window[log_key].print(error_msg)

                            ignored_exceptions.append({
                                "stepIndex": i,
                                "stepName": step_name,
                                "action": "run_sub_scenario",
                                "targetSubScenario": relative_sub_path,
                                "errorDetail": str(sub_error)
                            })

                            error_status_var = parameters.get("error_status_variable")
                            if error_status_var:
                                variables[error_status_var] = "Error"

                            error_msg_var = parameters.get("error_message_variable")
                            if error_msg_var:
                                variables[error_msg_var] = str(sub_error)

                            continue
                        else:
                            raise sub_error

                    finally:
                        # 鉄則1 & 鉄則3: 正常・異常・ignore_errorのいずれでも親コンテキストを確実に復元・浄化
                        if original_scenario_path is not None:
                            variables['scenario_path'] = original_scenario_path
                        else:
                            variables.pop('scenario_path', None)

                        if original_custom_mod is not None:
                            variables['__custom_actions_module__'] = original_custom_mod
                        else:
                            variables.pop('__custom_actions_module__', None)

                        if original_loaded_path is not None:
                            variables['__loaded_scenario_path__'] = original_loaded_path
                        else:
                            variables.pop('__loaded_scenario_path__', None)
                # --- ▲▲▲ run_sub_scenario ブロックここまで ▲▲▲ ---

                # --- ▼▼▼ if アクション処理ブロック (置き換え) ▼▼▼ ---
                elif action == 'if':
                    parameters = _substitute_variables(step.get("parameters", {}), variables)
                    condition_str = parameters.get("condition", "False")
                    then_steps = step.get("parameters", {}).get("then_steps")
                    else_steps = step.get("parameters", {}).get("else_steps")
                    result = safe_eval_condition(condition_str) if evaluation_mode != 'eval' else eval(condition_str)
                    if window: window[log_key].print(f"{log_prefix}[{i+1}/{len(scenario_steps)}] 条件分岐({condition_str})を実行 → 結果: {result}")

                    steps_to_run = then_steps if result else else_steps
                    if steps_to_run: # 実行すべきステップがある場合のみ
                        # --- 呼び出しとエラーハンドリング ---
                        try:
                            sub_result = run_rpa_scenario( # 一時変数に格納
                                steps_to_run, window, variables, action_map,
                                is_sub_scenario=True, execution_trace=execution_trace,
                                scenario_filepath=scenario_filepath, log_root_path=log_root_path,
                                # ▼▼▼ 追加 ▼▼▼
                                loaded_scenarios_cache=loaded_scenarios_cache,
                                debug_agent=debug_agent,
                                ignored_exceptions=ignored_exceptions # ▼ 追加
                            )
                            variables, execution_trace = sub_result # 正常終了時のみ代入
                            continue # ★正常終了した場合のみ continue★

                        except Exception as if_sub_error:
                            # エラーならそのまま raise
                            raise if_sub_error
                        # --- 呼び出しとエラーハンドリングここまで ---
                    else: # 実行するステップがない場合
                         continue # 次のステップへ
                # --- ▲▲▲ if ブロックここまで ▲▲▲ ---
                
                # --- ▼▼▼ for アクション処理ブロック (フェイルソフト対応版) ▼▼▼ ---
                elif action == 'for':
                    parameters = _substitute_variables(step.get("parameters", {}), variables)
                    do_steps = step.get("parameters", {}).get("do_steps", [])
                    loop_error_occurred = False # ループ内でエラーが発生したか

                    # ▼▼▼ フェイルソフト設定の取得  ▼▼▼
                    continue_on_error = parameters.get("continue_on_error", False)
                    # ▲▲▲

                    if "count" in parameters:
                        count = int(parameters["count"])
                        for loop_index in range(count):
                            # --- 呼び出しとエラーハンドリング ---
                            try:
                                sub_result = run_rpa_scenario( # 一時変数に格納
                                    do_steps, window, variables, action_map,
                                    is_sub_scenario=True, execution_trace=execution_trace,
                                    scenario_filepath=scenario_filepath, log_root_path=log_root_path,
                                    # ▼▼▼ 追加 ▼▼▼
                                    loaded_scenarios_cache=loaded_scenarios_cache,
                                    debug_agent=debug_agent,
                                    ignored_exceptions=ignored_exceptions # ▼ 追加
                                )
                                variables, execution_trace = sub_result # 正常終了時のみ代入
                            except Exception as for_sub_error:
                                #loop_error_occurred = True
                                #raise for_sub_error # エラー発生したら raise してループ中断
                                #フェールソフト実装に移行した為、無効化する
                                # ▼▼▼ フェイルソフト実装箇所 ▼▼▼
                                if continue_on_error:
                                    if window: window[log_key].print(f"⚠️ ループ(count) {loop_index+1}回目でエラーが発生しましたが、スキップして継続します: {for_sub_error}")
                                    loop_error_occurred = True # フラグは立てるが停止しない

                                    # ▼▼▼ 追加: フェイルソフトの記憶 ▼▼▼
                                    ignored_exceptions.append({
                                        "stepIndex": i,
                                        "stepName": step_name,
                                        "action": "for (count)",
                                        "loopIndex": loop_index,
                                        "errorDetail": str(for_sub_error)
                                    })
                                    # ▲▲▲

                                    continue
                                else:
                                    loop_error_occurred = True
                                    raise for_sub_error
                                # ▲▲▲

                            # --- 呼び出しとエラーハンドリングここまで ---
                    elif "each" in parameters:
                        item_list = parameters["each"]
                        loop_variable_name = parameters.get("loop_variable", "item")
                        if not isinstance(item_list, list): raise TypeError("for eachループの対象はリストである必要があります。")
                        temp_variables = variables.copy() # ループ外の変数を保持
                        for loop_index, item in enumerate(item_list):
                            loop_vars = temp_variables.copy() # 各反復の開始時点の変数をコピー
                            loop_vars[loop_variable_name] = item
                            # --- 呼び出しとエラーハンドリング ---
                            try:
                                sub_result = run_rpa_scenario( # 一時変数に格納
                                    do_steps, window, loop_vars, action_map,
                                    is_sub_scenario=True, execution_trace=execution_trace,
                                    scenario_filepath=scenario_filepath, log_root_path=log_root_path,
                                    # ▼▼▼ 追加 ▼▼▼
                                    loaded_scenarios_cache=loaded_scenarios_cache,
                                    debug_agent=debug_agent,
                                    ignored_exceptions=ignored_exceptions # ▼ 追加
                                )
                                # ★重要: 戻り値で temp_variables を更新する★
                                temp_variables, execution_trace = sub_result
                            except Exception as for_each_sub_error:
                                #loop_error_occurred = True
                                #raise for_each_sub_error # エラー発生したら raise してループ中断
                                #フェールソフト実装に移行した為、無効化する
                                # ▼▼▼ フェイルソフト実装箇所 ▼▼▼
                                if continue_on_error:
                                    error_detail = str(for_each_sub_error)
                                    if window: window[log_key].print(f"⚠️ ループ(each) {loop_index+1}件目でエラーが発生しましたが、スキップして継続します: {error_detail}")
                                    loop_error_occurred = True

                                    # ▼▼▼ 追加: フェイルソフトの記憶 ▼▼▼
                                    ignored_exceptions.append({
                                        "stepIndex": i,
                                        "stepName": step_name,
                                        "action": "for (each)",
                                        "loopItem": str(item)[:100], # 長すぎるデータの場合に備えて切り詰め
                                        "errorDetail": error_detail
                                    })
                                    # ▲▲▲

                                    continue # 次の行へ
                                else:
                                    loop_error_occurred = True
                                    raise for_each_sub_error
                                # ▲▲▲

                            # --- 呼び出しとエラーハンドリングここまで ---
                        # ループが正常に完了した場合のみ、最終的な変数を反映
                        if not loop_error_occurred or continue_on_error:
                            variables = temp_variables

                    # ループ全体がエラーなく完了、または継続設定なら continue
                    if not loop_error_occurred or continue_on_error:
                        continue
                # --- ▲▲▲ for ブロックここまで ▲▲▲ ---
                
                # --- ▼▼▼ while アクション処理ブロック (置き換え) ▼▼▼ ---
                elif action == 'while':
                    do_steps = step.get("parameters", {}).get("do_steps", [])
                    # ▼▼▼ フェイルソフト設定の取得 ▼▼▼
                    continue_on_error = parameters.get("continue_on_error", False)
                    # ▲▲▲
                    max_iterations = 1000 # 無限ループ防止
                    iteration_count = 0
                    loop_error_occurred = False # ループ内でエラーが発生したか

                    while iteration_count < max_iterations:
                        # ループ毎にパラメータを再評価
                        parameters = _substitute_variables(step.get("parameters", {}), variables)
                        condition_str = parameters.get("condition", "False")
                        result = safe_eval_condition(condition_str) if evaluation_mode != 'eval' else eval(condition_str)

                        if not result: break # 条件が False になったらループ終了

                        iteration_count += 1
                        # --- 呼び出しとエラーハンドリング ---
                        try:
                            sub_result = run_rpa_scenario( # 一時変数に格納
                                do_steps, window, variables, action_map,
                                is_sub_scenario=True, execution_trace=execution_trace,
                                scenario_filepath=scenario_filepath, log_root_path=log_root_path,
                                # ▼▼▼ 追加 ▼▼▼
                                loaded_scenarios_cache=loaded_scenarios_cache,
                                debug_agent=debug_agent,
                                ignored_exceptions=ignored_exceptions # ▼ 追加
                            )
                            variables, execution_trace = sub_result # 正常終了時のみ代入
                        except Exception as while_sub_error:
                            # loop_error_occurred = True
                            # raise while_sub_error # エラー発生したら raise してループ中断
                            #フェールソフト実装に移行した為、無効化する
                            # ▼▼▼ フェイルソフト実装箇所 ▼▼▼
                            if continue_on_error:
                                error_msg = f"⚠️ whileループ {iteration_count}回目でエラーが発生しましたが、設定により継続します: {while_sub_error}"
                                if window: window[log_key].print(error_msg)
                                loop_error_occurred = True
                                # エラーでもループは抜けない（次回の条件判定へ）
                                continue 
                            else:
                                loop_error_occurred = True
                                raise while_sub_error
                            # ▲▲▲
                        # --- 呼び出しとエラーハンドリングここまで ---

                    if iteration_count >= max_iterations: print(f"警告: whileループが最大反復回数({max_iterations}回)に達しました。")

                    # ループ全体がエラーなく完了した場合のみ continue
                    if not loop_error_occurred:
                        continue
                # --- ▲▲▲ while ブロックここまで ▲▲▲ ---

                # --- ▼▼▼ run_sequence アクション処理ブロック (置き換え) ▼▼▼ ---
                elif action == 'run_sequence':
                    parameters = _substitute_variables(step.get("parameters", {}), variables)
                    sequence_data = parameters.get("from_json")
                    if not sequence_data:
                        if window: window[log_key].print(f"{log_prefix}    └─ ActionSequenceが空のためスキップしました。")
                        continue

                    sub_steps = None
                    if isinstance(sequence_data, str):
                        try: sub_steps = json.loads(sequence_data)
                        except json.JSONDecodeError as json_err: raise ValueError(f"run_sequenceのfrom_jsonパラメータのJSON解析に失敗: {json_err}") from json_err
                    elif isinstance(sequence_data, list):
                        sub_steps = sequence_data
                    else:
                        raise TypeError(f"ActionSequenceはJSON文字列またはリストである必要がありますが、{type(sequence_data)}が渡されました。")

                    # --- 呼び出しとエラーハンドリング ---
                    try:
                        sub_result = run_rpa_scenario( # 一時変数に格納
                            sub_steps, window, variables, action_map,
                            is_sub_scenario=True, execution_trace=execution_trace,
                            scenario_filepath=scenario_filepath, log_root_path=log_root_path,
                            # ▼▼▼ 追加 ▼▼▼
                            loaded_scenarios_cache=loaded_scenarios_cache,
                            debug_agent=debug_agent,
                            ignored_exceptions=ignored_exceptions # ▼ 追加
                        )
                        variables, execution_trace = sub_result # 正常終了時のみ代入
                        continue # ★正常終了した場合のみ continue★
                    except Exception as seq_sub_error:
                        # エラーならそのまま raise
                        raise seq_sub_error
                    # --- 呼び出しとエラーハンドリングここまで ---
                # --- ▲▲▲ run_sequence ブロックここまで ▲▲▲ ---

                processed_step = _substitute_variables(step, variables)
                step_name = processed_step.get("step_name", f"無名ステップ {i+1}")
                action_to_run = processed_step.get("action")
                parameters = processed_step.get("parameters", {})
                if window: window[log_key].print(f"[{i+1}/{len(scenario_steps)}] 実行中: {step_name}")
                if action_to_run not in action_map: raise ValueError(f"未知のアクションです: '{action_to_run}'")
                
                output_variable = processed_step.get("output_variable")

                # ▼▼▼ 追加: 実行前にカスタムアクションのソースコードを事前抽出する ▼▼▼
                extracted_action_code = ""
                try:
                    if action_to_run in ["run_custom_action", "run_custom_web_logic"]:
                        func_target = parameters.get("function_name") or parameters.get("logic_name")
                        
                        # 1. 現在の変数空間から取得
                        mod = variables.get('__custom_actions_module__')
                        
                        # 2. サブシナリオ等で未所持、または該当関数がない場合、sys.modules を走査して関数を探す
                        target_func = None
                        if mod and hasattr(mod, func_target):
                            target_func = getattr(mod, func_target)
                        elif custom_actions and hasattr(custom_actions, func_target):
                            target_func = getattr(custom_actions, func_target)
                        else:
                            # ロード済みモジュール群（2_main, 0_orchestration等）から該当関数を徹底探索
                            for m_name, m_obj in list(sys.modules.items()):
                                if m_obj and hasattr(m_obj, func_target):
                                    attr = getattr(m_obj, func_target)
                                    if callable(attr):
                                        target_func = attr
                                        break

                        if target_func:
                            import inspect
                            extracted_action_code = inspect.getsource(target_func)
                        else:
                            extracted_action_code = f"# 関数 '{func_target}' はロード済みモジュールから検出できませんでした"

                except Exception as ex:
                    extracted_action_code = f"# ソースコードの抽出に失敗しました: {ex}"
                # ▲▲▲ ---------------------------------------------------- ▲▲▲

                result = action_map[action_to_run](parameters, variables, window)
                
                # ▼▼▼ 追加：Result Envelopeの失敗(ok: False)を検知して警告リストへ追加 ▼▼▼
                # これにより、システムがクラッシュしなくても「業務上の失敗」として完走ログに記録される
                if isinstance(result, dict) and result.get("ok") is False:
                    exception_record = {
                        "stepIndex": i,
                        "stepName": step_name,
                        "action": action_to_run,
                        "type": "BusinessLogicError", # 業務ロジック由来のエラーとして区分
                        "errorDetail": result.get("message", "Unknown Business Logic Error")
                    }
                    if current_scenario_rel_path:
                        exception_record["targetSubScenario"] = current_scenario_rel_path
                    if i in step_to_block_map:
                        exception_record["functionBlockId"] = step_to_block_map[i]
                    # ★修正: 事前抽出したPythonコードがあれば格納する
                    if extracted_action_code:
                        exception_record["failedActionCode"] = extracted_action_code
                    elif "failedActionCode" in result:
                        exception_record["failedActionCode"] = result["failedActionCode"]
                    
                    ignored_exceptions.append(exception_record)

                final_step_result = result

                trace_item = {
                    "stepIndex": i,
                    "stepName": step_name,
                    "action": action_to_run,
                    "inputParameters": _sanitize_variables(parameters), # 元に戻す
                    "output_variable": output_variable,
                    "result_summary": str(_sanitize_variables(result))[:200]
                }
                # ★追加: トレースバック自体にもコードを含めておくことで、診断の材料にする
                if extracted_action_code and isinstance(result, dict) and result.get("ok") is False:
                    trace_item["failedActionCode"] = extracted_action_code

                execution_trace.append(trace_item)

                if window: window[log_key].print(f"  [OK] ステップ '{step_name}' 正常に完了。")
                if output_variable: 
                    variables[output_variable] = result
                    if window: window[log_key].print(f"    └ 変数 '{output_variable}' に結果を保存しました。")
            
            # --- ▼▼▼ メインの except ブロック (最終修正版 v11 - インデックス修正) ▼▼▼ ---
            except Exception as e:

                # --- 1. エラーチェーンの構築 (変更なし) ---
                current_context = {
                    "sub_scenario_filepath": sub_scenario_filepath,
                    "failed_step_name": step_name,
                    "failed_step_index": i,
                    "executedAction": step.get("action"),
                    "failedActionCode": extracted_action_code, # ★修正: 事前抽出したコードを流し込む
                    "calling_step_info": calling_step_info,
                    "original_traceback": traceback.format_exc(),
                    "original_exception": e,
                    "variables_at_error": variables.copy(),
                    "trace_at_error": list(execution_trace),
                    # ▼▼▼ [追加] 実行中のシナリオ本文をコンテキストに含める ▼▼▼
                    "scenario_text_at_error": full_scenario_text
                }
                chain = getattr(e, '_error_context_chain', [])
                chain.append(current_context) # 末尾に追加

                # --- 2. サブシナリオならチェーンを付与して再raise (変更なし) ---
                if is_sub_scenario:
                     e._error_context_chain = chain
                     raise e

                # --- 3. メインシナリオでの最終捕捉とログ生成 ---
                else:
                    # --- ★★★ ログファイルパス関連の変数を最初に定義 ★★★ ---
                    timestamp_str = time.strftime("%Y%m%d_%H%M%S")
                    log_timestamp = int(time.time())
                    
                    current_main_scenario_filepath = scenario_filepath if scenario_filepath else ""
                    scenario_name = Path(current_main_scenario_filepath).stem if current_main_scenario_filepath else "untitled"
                    
                    # --- ▼▼▼ 診断スナップショット機構 (v1.1) ID同期プロトコル ▼▼▼ ---
                    # スナップショット側でIDが予約されていればそれを消費（pop）して採用する
                    log_id_candidate = variables.pop("pending_error_log_id", None)
                    if log_id_candidate:
                        current_log_id = log_id_candidate
                        short_id = current_log_id[:8]
                    # --- ▲▲▲ ---------------------------------------------- ▲▲▲ ---

                    # 業務ID・業務名による統一識別ラベルを取得
                    biz_id, biz_name, biz_label = _extract_business_label(variables, fallback_name=scenario_name)
                    log_filename = f"{timestamp_str}_{biz_label}_error_{short_id}.json"
                    log_filepath = error_dir / log_filename
                    # --- ★★★ ------------------------------------ ★★★ ---

                    final_chain = chain # 最終チェーン (先頭が最深部)

                    # --- 3a. 最深部のエラー情報を特定 ---
                    if not final_chain: # フォールバック
                        deepest_context = current_context
                    else:
                        # ★★★ 先頭要素 [0] が最深部 ★★★
                        deepest_context = final_chain[0]
                        # ★★★ --------------------- ★★★

                    original_exception = deepest_context.get('original_exception', e)
                    # failedStepReference は最深部の情報を使う
                    log_failed_step_name = deepest_context.get("failed_step_name", "N/A")
                    log_failed_step_index = deepest_context.get("failed_step_index", -1)
                    log_raw_error_message = f"{type(original_exception).__name__}: {original_exception}\n{deepest_context.get('original_traceback', '')}"
                    log_variable_state = deepest_context.get("variables_at_error", variables)
                    log_execution_trace = deepest_context.get("trace_at_error", list(execution_trace))
                    log_executed_action = deepest_context.get("executedAction", "UNKNOWN")
                    log_failed_action_code = deepest_context.get("failedActionCode", "") # ★追加

                    # --- 3b. errorOrigin, FunctionBlockId, failingSubBlockId の決定 ---
                    log_error_origin = None
                    # FunctionBlockId は、メインで捕捉したステップ(i)のものをデフォルトとする
                    log_function_block_id = step_to_block_map.get(i, "UNKNOWN")
                    log_failing_sub_block_id = None

                    # チェーンが2つ以上あればサブシナリオ由来のエラー
                    if len(final_chain) >= 2:
                        # ★★★ 呼び出し元は先頭から2番目 [1] ★★★
                        caller_context = final_chain[1]
                        # ★★★ -------------------------- ★★★
                        origin_sub_filepath_str = deepest_context.get("sub_scenario_filepath") # エラー発生ファイル (C)
                        origin_caller_filepath_str = caller_context.get("sub_scenario_filepath") # 呼び出し元ファイル (B or A)
                        if not origin_caller_filepath_str:
                            origin_caller_filepath_str = current_main_scenario_filepath # Aのパス

                        log_error_origin = { # errorOrigin を組み立て
                            "type": "sub_scenario",
                            "mainScenarioFile": Path(origin_caller_filepath_str).name if origin_caller_filepath_str else "N/A",
                            "subScenarioFile": Path(origin_sub_filepath_str).name if origin_sub_filepath_str else "N/A",
                            "callingStepName": caller_context.get("failed_step_name", "N/A"),
                            "callingStepIndex": caller_context.get("failed_step_index", -1)
                        }
                        # FunctionBlockId は、メインシナリオでサブを呼び出したステップ(i)のものを使う
                        log_function_block_id = step_to_block_map.get(i, "UNKNOWN")

                        # --- failingSubBlockId を特定 ---
                        if origin_sub_filepath_str and log_failed_step_index != -1:
                            try:
                                # エラーが発生したサブシナリオの絶対パスを特定 (呼び出し元基準)
                                base_dir_for_sub = Path(origin_caller_filepath_str).parent if origin_caller_filepath_str and Path(origin_caller_filepath_str).is_file() else Path.cwd()
                                sub_error_file_path = (base_dir_for_sub / origin_sub_filepath_str).resolve()
                                if sub_error_file_path.is_file():
                                     sub_step_map = parse_yaml_for_function_blocks(str(sub_error_file_path))
                                     log_failing_sub_block_id = sub_step_map.get(log_failed_step_index, "UNKNOWN_IN_SUB")
                                else: log_failing_sub_block_id = "SUB_FILE_NOT_FOUND_FOR_PARSE"
                            except Exception as parse_err:
                                print(f"[WARN] Failed to parse sub-scenario for block ID ({origin_sub_filepath_str}): {parse_err}")
                                log_failing_sub_block_id = "SUB_PARSE_ERROR"

                    # --- 3c. ログ出力 (GUI) ---
                    if window:
                       window[log_key].print(f"  [NG] ステップ '{log_failed_step_name}' (Index: {log_failed_step_index}) でエラーが発生しました。")
                       window[log_key].print(f"     エラー内容: {type(original_exception).__name__}: {original_exception}")

                    # --- 3d. executionTrace の調整 ---
                    final_trace = []
                    temp_trace = list(log_execution_trace) # Use trace snapshot from the deepest context
                    try:
                        # Use fail info from deepest context
                        fail_idx_in_deepest = deepest_context.get("failed_step_index", -1)
                        fail_name_in_deepest = deepest_context.get("failed_step_name", None)
                        for trace_item in temp_trace:
                            final_trace.append(trace_item)
                            # Check against the actual failing step info
                            if trace_item.get("stepIndex") == fail_idx_in_deepest and trace_item.get("stepName") == fail_name_in_deepest:
                                break # Stop after adding the failing step
                    except Exception as trace_err:
                        print(f"[WARN] Failed to adjust executionTrace: {trace_err}")
                        final_trace = temp_trace # Log the unadjusted trace on error

                    # ▼▼▼ [追加] ログ辞書作成の直前に、このブロックを挿入 ▼▼▼現在はデッドコード
                    # --- 3d. 全シナリオの定義情報を集約 ---
                    scenario_definitions = {}
                    
                    # 1. メインシナリオ(A)の情報を追加
                    if scenario_filepath:
                         scenario_definitions[Path(scenario_filepath).name] = full_scenario_text
                    
                    # 2. エラーチェーンからサブシナリオ(B, C...)の情報を追加
                    for context in final_chain:
                        sub_path_str = context.get("sub_scenario_filepath")
                        sub_text = context.get("scenario_text_at_error") # (修正3で追加したキー)
                        if sub_path_str and sub_text:
                            file_name = Path(sub_path_str).name
                            # 既に登録済みの、より深い階層の定義を上書きしない
                            if file_name not in scenario_definitions:
                                scenario_definitions[file_name] = sub_text
                    # --- ▲▲▲ [追加ここまで] ▲▲▲現在はデッドコードここまで

                    # ====================================================================
                    # ▼▼▼ 1. エラー時JSONログ保存直前のサニタイズ処理 ▼▼▼
                    # ====================================================================
                    extra_keywords = []
                    def extract_sensitive_keywords(data):
                        if isinstance(data, dict):
                            for k, v in data.items():
                                if str(k).strip() == "SensitiveKeywords" and isinstance(v, str):
                                    extra_keywords.extend([kw.strip() for kw in v.split(",") if kw.strip()])
                                else:
                                    extract_sensitive_keywords(v)
                        elif isinstance(data, list):
                            for item in data:
                                extract_sensitive_keywords(item)

                    # 変数空間全体から L4の SensitiveKeywords を抽出
                    extract_sensitive_keywords(variables)

                    from src.sanitizer import DataSanitizer
                    sanitizer = DataSanitizer(additional_keywords=extra_keywords)

                    # 実行トレースと変数空間をサニタイズ
                    sanitized_execution_trace = sanitizer.sanitize_data(final_trace)
                    sanitized_variables = sanitizer.sanitize_data(log_variable_state)
                    # ====================================================================

                    # ▼ [変更] パッケージ (.zip) の出力先パスを事前計算
                    dse_target_dir = variables.get("__dse_triage_dir__")
                    if dse_target_dir:
                        package_out_dir = Path(dse_target_dir)
                        mode_msg = "DSE連携用ディレクトリ"
                    else:
                        package_out_dir = base_log_dir / "triage_packages"
                        mode_msg = "ローカルログディレクトリ"

                    package_name = f"triage_{timestamp_str}_{biz_label}_{short_id}"
                    expected_zip_path = package_out_dir / f"{package_name}.zip"

                    mcp_log = {
                        # 1. メタ情報 (ログの概要)
                        "logId": current_log_id,
                        "timestamp": log_timestamp,
                        "businessId": biz_id,
                        "businessName": biz_name,
                        "robotId": biz_label,
                        "scenarioName": scenario_name,
                        "testResultStatus": "PENDING",
                        "packageZipPath": str(expected_zip_path.absolute()), # ★ 最初からセット！
                        "schemaVersion": "4.2",
                        "sourceSystem": {"systemType": "Auto-Pilot", "version": "2.1"},

                        # 2. エラー概要 (何が起きたか)
                        "errorClassification": "UNCLASSIFIED",
                        "FunctionBlockId": log_function_block_id,
                        **({"failingSubBlockId": log_failing_sub_block_id} if log_failing_sub_block_id else {}),
                        "failedStepReference": {"stepName": log_failed_step_name, "stepIndex": log_failed_step_index},
                        **({"errorOrigin": log_error_origin} if log_error_origin else {}),
                        "executedAction": log_executed_action,
                        "failedActionCode": log_failed_action_code, # ★追加: エラー原因のPythonコードをログ直下に出力
                        "inputParameters": sanitizer.sanitize_data(_substitute_variables(step.get("parameters", {}), variables)),

                        # 3. 状態 (エラー発生時の変数)
                        "variableState": sanitized_variables,

                        # --- ▼▼▼ スナップショット機構 (v1.1) メタデータの格納 ▼▼▼ ---
                        "artifacts": list(variables.get("error_artifacts", [])),
                        # --- ▲▲▲ -------------------------------------- ▲▲▲ ---
                        
                        # 4. 手動入力フィールド (分析・対応用)
                        "manualClassification": "", "rootCauseSummary": "", "impactDescription": "",
                        "resolutionType": "CodePatch", "patchCodeDiff": "", "patchDescription": "",
                        "fixTimeMinutes": 0, "resolvedEnvironment": {},
                        "debugNotes": "", "reproducibility": "Unknown", "verificationSteps": "", "urgency": "Medium",

                        # 5. 詳細データ
                        "rawErrorMessage": log_raw_error_message,
                        "scenarioDefinitions": loaded_scenarios_cache.copy(),
                        "executionTrace": sanitized_execution_trace
                    }

                    # ▼ [変更] 完成したJSONを1度だけファイルへ書き込み
                    try:
                        with open(log_filepath, 'w', encoding='utf-8') as f:
                            json.dump(mcp_log, f, ensure_ascii=False, indent=2)
                        if window: window[log_key].print(f"     詳細なMCPエラーログを '{log_filepath}' に出力しました。")
                    except Exception as write_err:
                         print(f"[ERROR] Failed to write error log file '{log_filepath}': {write_err}")
                         if window: window[log_key].print(f"     [ERROR] エラーログファイルの書き込みに失敗しました: {write_err}")

                    # ============================================================
                    # Triage Package の生成
                    # ============================================================
                    try:
                        execution_log_path = getattr(window, 'log_filepath', None)

                        from src.triage_packager import TriagePackager
                        packager = TriagePackager(package_out_dir)

                        # --- ▼▼▼ 実行時アーティファクト(スナップショット等)の抽出 ▼▼▼ ---
                        exec_artifacts = []
                        for artifact_dict in variables.get("error_artifacts", []):
                            if "screenshot" in artifact_dict and artifact_dict["screenshot"]:
                                exec_artifacts.append(artifact_dict["screenshot"])
                            if "dom_snapshot" in artifact_dict and artifact_dict["dom_snapshot"]:
                                exec_artifacts.append(artifact_dict["dom_snapshot"])
                        # --- ▲▲▲ ------------------------------------------------ ▲▲▲ ---

                        # ▼ [変更] パッケージ(.zip)を生成 (引数で timestamp_str を渡す)
                        zip_path = packager.create_package(
                            log_id=current_log_id,
                            scenario_name=scenario_name,
                            error_json_path=log_filepath,
                            execution_log_path=execution_log_path,
                            l4_artifacts=[],               # L4の意図・データファイル群
                            execution_artifacts=exec_artifacts, # L1/L3の実行時証跡群
                            timestamp_str=timestamp_str, # ★ ここで時刻を同期！
                            business_label=biz_label
                        )

                        if window: 
                            window[log_key].print(f"     [INFO] ユニオンパッケージを{mode_msg}に出力しました:")
                            window[log_key].print(f"     └ {zip_path}")

                    except Exception as pkg_err:
                        if window: window[log_key].print(f"     [WARN] ユニオンパッケージの出力に失敗しました: {pkg_err}")

                    error_occurred = True
                    break # ループ中断
            # --- ▲▲▲ メインの except ブロックここまで ▲▲▲ ---

    finally:
        if not is_sub_scenario:
            if error_occurred:
                if window: window[log_key].print("--- RPAシナリオ異常終了 ---")
            
            elif not error_occurred:
                if window: window[log_key].print("--- RPAシナリオ実行完了(完走) ---")

                # 1. ステータスの確定
                if len(ignored_exceptions) == 0:
                    final_test_status = "PASS"
                else:
                    final_test_status = "COMPLETED_WITH_WARNINGS"

                timestamp_str = time.strftime("%Y%m%d_%H%M%S")
                scenario_name = Path(scenario_filepath).stem if scenario_filepath else "untitled"
                
                biz_id, biz_name, biz_label = _extract_business_label(variables, fallback_name=scenario_name)
                log_filename = f"{timestamp_str}_{biz_label}_completed_{short_id}.json"
                log_filepath = completed_dir / log_filename

                # 2. パッケージ (.zip) の出力先パスを事前計算
                dse_target_dir = variables.get("__dse_triage_dir__")
                if dse_target_dir:
                    package_out_dir = Path(dse_target_dir)
                    mode_msg = "DSE連携用ディレクトリ"
                else:
                    folder_name = "success_packages" if final_test_status == "PASS" else "warning_packages"
                    package_out_dir = base_log_dir / folder_name
                    mode_msg = f"ローカル{('成功' if final_test_status == 'PASS' else '警告')}ログディレクトリ"

                package_name = f"triage_{timestamp_str}_{biz_label}_{short_id}"
                expected_zip_path = package_out_dir / f"{package_name}.zip"

                # 3. サニタイズ処理
                extra_keywords = []
                def extract_sensitive_keywords(data):
                    if isinstance(data, dict):
                        for k, v in data.items():
                            if str(k).strip() == "SensitiveKeywords" and isinstance(v, str):
                                extra_keywords.extend([kw.strip() for kw in v.split(",") if kw.strip()])
                            else:
                                extract_sensitive_keywords(v)
                    elif isinstance(data, list):
                        for item in data:
                            extract_sensitive_keywords(item)

                extract_sensitive_keywords(variables)

                from src.sanitizer import DataSanitizer
                sanitizer = DataSanitizer(additional_keywords=extra_keywords)

                sanitized_execution_trace = sanitizer.sanitize_data(list(execution_trace))
                sanitized_variables = sanitizer.sanitize_data(variables)

                # 最終結果サマリ（global_final_result を最優先し、前回実行の FINAL_RESULT 混入を防止）
                outcome_raw = None
                if isinstance(variables.get("global_final_result"), dict):
                    outcome_raw = variables["global_final_result"].get("message")
                if outcome_raw is None:
                    outcome_raw = final_step_result
                if outcome_raw is None:
                    outcome_raw = f"実行完了 ({final_test_status})"
                sanitized_outcome_str = str(sanitizer.sanitize_data(outcome_raw))[:200]

                # 4. 最初から packageZipPath をセットした完全な JSON 辞書を構築
                completed_log = {
                    "logId": current_log_id,
                    "timestamp": int(time.time()),
                    "businessId": biz_id,
                    "businessName": biz_name,
                    "robotId": biz_label,
                    "scenarioName": scenario_name,
                    "testResultStatus": final_test_status,
                    "packageZipPath": str(expected_zip_path.absolute()), # ★ 最初からセット！
                    "schemaVersion": "4.2", 
                    "sourceSystem": {"systemType": "Auto-Pilot", "version": "2.1"},
                    "actualOutcomeSummary": f"シナリオが完走しました。最終結果: {sanitized_outcome_str}",
                    "generatedArtifacts": [], 
                    "finalVariableStates": sanitized_variables,
                    "ignoredExceptions": ignored_exceptions,
                    "fullScenario": full_scenario_text,
                    "scenarioDefinitions": loaded_scenarios_cache.copy(),
                    "executionTrace": sanitized_execution_trace
                }

                # 5. 完成版 JSON をディスクへ書き出し (1回で完了)
                try:
                    with open(log_filepath, 'w', encoding='utf-8') as f:
                        json.dump(completed_log, f, ensure_ascii=False, indent=2)
                except Exception as e:
                    print(f"[ERROR] JSONログの保存に失敗: {e}")

                # 6. その完全版 JSON を梱包して Zip パッケージを作成
                if final_test_status in ["PASS", "COMPLETED_WITH_WARNINGS"]:
                    try:
                        execution_log_path = getattr(window, 'log_filepath', None)

                        from src.triage_packager import TriagePackager
                        packager = TriagePackager(package_out_dir)

                        # --- ▼▼▼ 実行時アーティファクト(スナップショット等)の抽出 ▼▼▼ ---
                        exec_artifacts = []
                        for artifact_dict in variables.get("error_artifacts", []):
                            if "screenshot" in artifact_dict and artifact_dict["screenshot"]:
                                exec_artifacts.append(artifact_dict["screenshot"])
                            if "dom_snapshot" in artifact_dict and artifact_dict["dom_snapshot"]:
                                exec_artifacts.append(artifact_dict["dom_snapshot"])
                        # --- ▲▲▲ ------------------------------------------------ ▲▲▲ ---

                        # ▼ [変更] パッケージ(.zip)を生成 (l4とexecutionを分離)
                        zip_path = packager.create_package(
                            log_id=current_log_id,
                            scenario_name=scenario_name,
                            error_json_path=log_filepath,
                            execution_log_path=execution_log_path,
                            l4_artifacts=[],               # L4の意図・データファイル群
                            execution_artifacts=exec_artifacts, # L1/L3の実行時証跡群
                            timestamp_str=timestamp_str,
                            business_label=biz_label
                        )

                        if window:
                            window[log_key].print(f"     [INFO] 完走証跡パッケージを{mode_msg}に出力しました:")
                            window[log_key].print(f"     └ {zip_path}")

                    except Exception as pkg_err:
                        if window: window[log_key].print(f"     [WARN] 証跡パッケージの出力に失敗しました: {pkg_err}")

                if window: window[log_key].print(f"     完走ログを '{log_filepath}' に出力しました。")

            # GUI結果表示エリアへの更新処理
            if window and hasattr(window, 'set_widget_value'):
                if error_occurred:
                    summary = "【実行結果】 ❌ 異常終了 (ERROR)\n"
                    summary += "致命的なエラーが発生し、途中で停止しました。ログを確認してください。"
                else:
                    summary = f"【実行結果】 ✨ 実行完了 ({final_test_status})\n"
                    if final_test_status == "PASS":
                        summary += "✅ 全てのステップが正常に完了しました。"
                    else:
                        summary += f"⚠️ {len(ignored_exceptions)} 件の警告（フェイルソフト）を検知しました。\n"
                        summary += "詳細は完了ログ(JSON)を確認してください。"
                
                window.set_widget_value("-FINAL_RESULT-", summary)

    return variables, execution_trace

def pick_element_selector_wx(url, frame):
    """
    Playwright Codegenを起動し、記録された単一のアクションから
    セレクタ文字列だけを抽出してクリップボードにコピーする。
    """
    frame.log_print("要素ピッカーを起動します... ブラウザで目的の要素を一度だけクリックし、ブラウザを閉じてください。")
    temp_filepath = None
    try:
        with tempfile.NamedTemporaryFile(mode="w+", delete=False, suffix=".py", encoding="utf-8") as temp_f:
            temp_filepath = temp_f.name
        
        subprocess.run(["playwright", "codegen", url, "--output", temp_filepath], check=True)
        
        with open(temp_filepath, "r", encoding="utf-8") as f:
            recorded_code = f.read()

        if not recorded_code or "page." not in recorded_code:
            frame.log_print("操作は記録されませんでした。")
            wx.CallAfter(wx.MessageBox, "操作が記録されませんでした。", "情報", wx.OK | wx.ICON_INFORMATION)
            return

        match = re.search(r"(page\..*?)\.(?:click|fill|press|check|select_option)", recorded_code)
        
        if match:
            selector_chain = match.group(1)
            pyperclip.copy(selector_chain)
            message = f"セレクタをクリップボードにコピーしました:\n\n{selector_chain}"
            frame.log_print(f"✅ {message}")
            wx.CallAfter(wx.MessageBox, message, "セレクタ取得成功", wx.OK | wx.ICON_INFORMATION)
        else:
            message = "記録されたコードからセレクタを抽出できませんでした。"
            frame.log_print(f"❌ {message}")
            wx.CallAfter(wx.MessageBox, message, "エラー", wx.OK | wx.ICON_ERROR)

    except Exception as e:
        wx.CallAfter(wx.MessageBox, f"要素ピッカーの実行中にエラーが発生しました:\n{e}", "エラー", wx.OK | wx.ICON_ERROR)
    finally:
        if temp_filepath and os.path.exists(temp_filepath):
            os.remove(temp_filepath)

# グローバルなACTION_MAPは開発者モードでのみ直接使われる
ACTION_MAP = load_plugins_and_get_actions()

if __name__ == "__main__":
    # このファイルは直接実行するのではなく、ライブラリとして使われることを想定
    print("このスクリプトはRPAエンジンのライブラリです。")
    print("実行するには generic_launcher.py を使用してください。")