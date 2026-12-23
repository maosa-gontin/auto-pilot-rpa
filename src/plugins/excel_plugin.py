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

import openpyxl
import os

def _read_excel_column(parameters, variables, window):
    """
    指定されたExcelファイルの特定の1列から全データを読み込み、リストとして返します。
    - parameters:
        - filepath: (必須) 読み込むExcelファイルのパス。
        - column_name: (必須) 読み込みたい列のヘッダー名（1行目の値）。
        - sheet_name: (任意) 操作対象のシート名。
    戻り値: 指定列の全セルの値を格納したリスト。
    @example_instruction:
        - "「`売上データ.xlsx`の`金額`列を読み込み、変数`sales_figures`に保存する」"
    """
    filepath = parameters.get("filepath"); column_name = parameters.get("column_name"); sheet_name = parameters.get("sheet_name", None)
    workbook = openpyxl.load_workbook(filepath, read_only=True)
    sheet = workbook[sheet_name] if sheet_name else workbook.active
    header = [cell.value for cell in sheet[1]]
    target_index = header.index(column_name)
    return [row[target_index].value for row in sheet.iter_rows(min_row=2)]

def _append_excel_row(parameters, variables, window):
    """
    指定されたExcelシートの最終行に、新しい行としてデータを追記します。
    - parameters:
        - filepath: (必須) 書き込むExcelファイルのパス。
        - data_to_write: (必須) 追記したい行データ（リスト形式）。
        - sheet_name: (任意) 操作対象のシート名。
    @example_instruction:
        - "「`集計結果.xlsx`の`Sheet1`に、変数`summary_data`を追記する」"
    """
    filepath = parameters.get("filepath"); data_to_write = parameters.get("data_to_write", []); sheet_name = parameters.get("sheet_name", None)
    workbook = openpyxl.load_workbook(filepath) if os.path.exists(filepath) else openpyxl.Workbook()
    sheet = workbook[sheet_name] if sheet_name and sheet_name in workbook.sheetnames else workbook.active
    if sheet_name and sheet.title != sheet_name: sheet.title = sheet_name
    sheet.append(data_to_write)
    workbook.save(filepath)

def _read_excel_rows(parameters, variables, window):
    """
    Excelシートの全行を読み込み、各行を一つの辞書としたリストを返します。
    - parameters:
        - filepath: (必須) 読み込むExcelファイルのパス。
        - sheet_name: (任意) 操作対象のシート名。
    戻り値: 各行のデータを格納した辞書のリスト。
    @example_instruction:
        - "「`顧客リスト.xlsx`の全データを読み込み、変数`customers`に保存する」"
    """
    filepath = parameters.get("filepath"); sheet_name = parameters.get("sheet_name", None)
    workbook = openpyxl.load_workbook(filepath, read_only=True)
    sheet = workbook[sheet_name] if sheet_name else workbook.active
    header = [cell.value for cell in sheet[1]]
    return [{header[i]: cell.value for i, cell in enumerate(row)} for row in sheet.iter_rows(min_row=2)]

def _update_excel_cell_by_key(parameters, variables, window):
    """
    指定された条件に一致する行を探し、特定の列の値を更新します。
    - parameters:
        - filepath: (必須) Excelファイルのパス。
        - sheet_name: (任意) シート名。省略時はアクティブシート。
        - lookup_col: (必須) 検索対象の列名（キーとなる列）。
        - lookup_val: (必須) 検索する値。
        - target_col: (必須) 書き込み対象の列名。
        - update_val: (必須) 書き込む値。
        - update_all: (任意) trueなら一致する全行を更新、falseなら最初の1行のみ更新。デフォルトはfalse。
    戻り値: 更新した行数を含むメッセージ。
    @example_instruction:
        - "「`list.xlsx`の`ID`が`101`である行の、`状態`列を`完了`に更新する」"
        - "「`店舗一覧.xlsx`の`エリア`が`東京`である全行の`担当者`を`佐藤`に変更する（全件更新: true）」"
    """
    filepath = parameters.get("filepath")
    sheet_name = parameters.get("sheet_name")
    lookup_col_name = parameters.get("lookup_col")
    lookup_value = parameters.get("lookup_val")
    target_col_name = parameters.get("target_col")
    update_value = parameters.get("update_val")
    # 文字列 "true" が渡ってきた場合なども考慮してブール値に変換
    update_all_param = parameters.get("update_all", False)
    update_all = str(update_all_param).lower() == "true" if isinstance(update_all_param, str) else bool(update_all_param)

    if not all([filepath, lookup_col_name, lookup_value, target_col_name]):
        raise ValueError("必須パラメータ(filepath, lookup_col, lookup_val, target_col)が不足しています。")

    try:
        wb = openpyxl.load_workbook(filepath)
        sheet = wb[sheet_name] if sheet_name and sheet_name in wb.sheetnames else wb.active
        
        # ヘッダー行(1行目)を取得して列番号を特定
        header = [cell.value for cell in sheet[1]]
        try:
            lookup_col_idx = header.index(lookup_col_name) # 0-based index
            target_col_idx = header.index(target_col_name) # 0-based index
        except ValueError as e:
            raise ValueError(f"指定された列名がヘッダーに見つかりません: {e}")

        updated_count = 0
        for row in sheet.iter_rows(min_row=2):
            cell_val = row[lookup_col_idx].value
            # 文字列として比較することで、数値・文字列の型不一致を防ぐ
            if str(cell_val) == str(lookup_value):
                row[target_col_idx].value = update_value
                updated_count += 1
                
                # update_all が False なら、1件見つかった時点で終了
                if not update_all:
                    break 

        if updated_count > 0:
            wb.save(filepath)
            return f"Updated {updated_count} row(s)."
        else:
            print(f"警告: 条件({lookup_col_name}={lookup_value})に一致する行が見つかりませんでした。")
            return "No rows updated."

    except Exception as e:
        raise RuntimeError(f"Excel更新中にエラーが発生しました: {e}")


def register_actions():
    return {
        "read_excel_column": _read_excel_column,
        "append_excel_row": _append_excel_row,
        "read_excel_rows": _read_excel_rows,
        "update_excel_cell_by_key": _update_excel_cell_by_key, # ← 追加
    }