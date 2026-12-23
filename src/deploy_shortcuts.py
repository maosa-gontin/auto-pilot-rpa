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
import sys
import importlib
from pathlib import Path
import traceback
import ast # <<< ast をインポート

try:
    from win32com.client import Dispatch
except ImportError:
    print("エラー: pypiwin32ライブラリが必要です。\n"
          "コマンドプロンプトで pip install pypiwin32 を実行してください。")
    sys.exit(1)

# --- ▼▼▼ パス解決ブロックを修正 ▼▼▼ ---
def get_base_path():
    """実行環境 (.py or .exe) に応じて基準パスを取得する"""
    if getattr(sys, 'frozen', False):
        # .exe として実行されている場合、exeファイルのあるディレクトリが基準
        return Path(sys.executable).parent.resolve()
    else:
        # .py として実行されている場合、スクリプトのあるディレクトリが基準
        return Path(__file__).parent.resolve()

BASE_PATH = get_base_path() # スクリプト実行時 or EXE実行時の基準パスを取得
# --- ▲▲▲ ---

# --- ▼▼▼ ASTを使って表示名を取得する関数を追加 ▼▼▼ ---
def get_display_name_from_panel_file(file_path: Path) -> str | None:
    """GUIパネルファイル (.py) をASTで解析し、register_panel() の表示名を抽出する"""
    try:
        source_code = file_path.read_text(encoding='utf-8')
        tree = ast.parse(source_code)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == 'register_panel':
                # 関数内の return 文を探す
                return_node = next((n for n in node.body if isinstance(n, ast.Return)), None)
                # return 文があり、その値がタプル形式かチェック
                if return_node and isinstance(return_node.value, ast.Tuple):
                    # タプルの最初の要素 (表示名のはず) を評価して返す
                    # ast.literal_eval で安全に評価
                    display_name_node = return_node.value.elts[0]
                    return ast.literal_eval(display_name_node)
        return None # register_panel または return 文が見つからない
    except Exception as e:
        print(f"  - 警告: {file_path.name} のAST解析中にエラー: {e}")
        return None
# --- ▲▲▲ ---

def create_panel_shortcuts(output_dir="."):
    """
    gui_panelsフォルダ内のパネル定義を読み込み、
    各パネルに対応するショートカットを指定ディレクトリに生成する。
    """
    messages = ["ショートカットの生成を開始します..."]
    error_occurred = False

    try:
        # --- 1. パス情報の取得 (変更なし) ---
        launcher_exe_path = BASE_PATH / "generic_launcher.exe"
        gui_panels_path = BASE_PATH / "gui_panels"
        output_path = Path(output_dir).resolve()

        if not launcher_exe_path.exists():
            # エラーメッセージを修正
            raise FileNotFoundError(f"{launcher_exe_path.name} が見つかりません。実行ファイル ({os.path.basename(sys.executable)}) と同じ階層に配置してください。")
        if not gui_panels_path.is_dir():
            # エラーメッセージを修正
            raise FileNotFoundError(f"gui_panels フォルダが見つかりません。実行ファイル ({os.path.basename(sys.executable)}) と同じ階層に配置してください。")
        if not output_path.exists():
             output_path.mkdir(parents=True, exist_ok=True)
             messages.append(f"出力フォルダを作成しました: {output_path}")

        # --- ASTを使うため sys.path への追加は不要 ---
        # if str(gui_panels_path) not in sys.path: # <- 削除
        #     sys.path.insert(0, str(gui_panels_path)) # <- 削除

        # --- 2. gui_panelsフォルダからパネル情報を取得 ---
        shell = Dispatch('WScript.Shell')
        panel_count = 0
        for py_file in gui_panels_path.glob("*.py"):
            if py_file.name == "__init__.py":
                continue

            module_name = py_file.stem
            try:
                # --- ▼▼▼ ここを修正 ▼▼▼ ---
                # importlibを使わずにASTで表示名を取得
                display_name = get_display_name_from_panel_file(py_file)
                # --- ▲▲▲ ---

                if display_name: # 表示名が取得できた場合のみ処理
                    # --- 3. ショートカットを作成 ---
                    safe_shortcut_name = display_name.replace(" ", "_").replace(":", "").replace("\\", "").replace("/", "")
                    shortcut_filepath = output_path / f"{safe_shortcut_name}.lnk"

                    shortcut = shell.CreateShortCut(str(shortcut_filepath))
                    shortcut.TargetPath = str(launcher_exe_path)
                    shortcut.Arguments = f'--panel {module_name}' # モジュール名はファイル名から取得
                    # --- ▼▼▼ WorkingDirectory を BASE_PATH に修正 ▼▼▼ ---
                    shortcut.WorkingDirectory = str(BASE_PATH)
                    # --- ▲▲▲ ---
                    shortcut.save()

                    messages.append(f"  - ショートカットを作成しました: {safe_shortcut_name}.lnk (-> {module_name})")
                    panel_count += 1
                else:
                    messages.append(f"  - 情報: {py_file.name} から表示名を取得できませんでした (register_panel未定義 or 解析エラー)。スキップします。")

            # --- ▼▼▼ エラーハンドリングを修正 ▼▼▼ ---
            # ast.literal_eval で失敗する場合など、個別のファイル処理中のエラーを捕捉
            except (SyntaxError, ValueError, AttributeError, TypeError) as e_inner:
                 messages.append(f"  - エラー: {py_file.name} の処理中にエラーが発生しました: {type(e_inner).__name__}: {e_inner}")
                 error_occurred = True
            except Exception as e_unexpected: # その他の予期せぬエラー
                 messages.append(f"  - エラー: {py_file.name} の処理中に予期せぬエラーが発生しました: {e_unexpected}")
                 error_occurred = True
            # --- ▲▲▲ ---

        # (以降の完了メッセージ部分は変更なし)
        if panel_count > 0:
            messages.append(f"\n{panel_count}個のショートカットの生成が完了しました。")
            messages.append(f"出力先: {output_path}")
        else:
             # エラーがあった場合でも「見つからなかった」旨を表示
             if not error_occurred:
                 messages.append("\n有効なGUIパネルが見つからなかったため、ショートカットは生成されませんでした。")
             else:
                 messages.append("\nエラーが発生したため、有効なショートカットは生成されませんでした。")
        return "\n".join(messages), "成功" if not error_occurred else "一部エラー"

    # (tryブロックの外側のエラーハンドリングは変更なし)
    except Exception as e_outer:
        error_details = traceback.format_exc()
        messages.append(f"\n致命的なエラーが発生しました: {e_outer}\n\n詳細:\n{error_details}")
        return "\n".join(messages), "エラー"

if __name__ == "__main__":
    # 出力先ディレクトリをコマンドライン引数から受け取る (任意)
    output_directory = sys.argv[1] if len(sys.argv) > 1 else "."

    # wxPythonがなくても動作するように、結果はコンソールに出力する
    final_message, title = create_panel_shortcuts(output_directory)
    print("--- ショートカット生成結果 ---")
    print(f"ステータス: {title}")
    print(final_message)
    print("----------------------------")
    if title == "エラー":
        sys.exit(1)