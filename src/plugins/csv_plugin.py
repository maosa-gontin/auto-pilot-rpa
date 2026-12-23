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

import csv

def _read_csv_column(parameters, variables, window):
    """
    指定されたCSVファイルの特定の1列から全データを読み込み、リストとして返します。
    - parameters:
        - filepath: (必須) 読み込むCSVファイルのパス。
        - column_name: (必須) 読み込みたい列のヘッダー名（1行目の値）。
        - encoding: (任意) ファイルの文字コード（デフォルト: utf-8）。
    戻り値: 指定列の全データを格納したリスト。
    @example_instruction:
        - "「`data.csv`ファイルの`顧客名`列を読み込み、変数`customer_list`に保存する」"
    """
    filepath = parameters.get("filepath"); column_name = parameters.get("column_name"); encoding = parameters.get("encoding", "utf-8")
    with open(filepath, 'r', encoding=encoding, newline='') as f:
        reader = csv.reader(f)
        header = next(reader)
        target_index = header.index(column_name)
        return [row[target_index] for row in reader if len(row) > target_index]

def _append_csv_row(parameters, variables, window):
    """
    指定されたCSVファイルの末尾に、新しい行としてデータを追記します。
    - parameters:
        - filepath: (必須) 書き込むCSVファイルのパス。
        - data_to_write: (必須) 追記したい行データ（リスト形式）。
        - encoding: (任意) ファイルの文字コード（デフォルト: utf-8）。
    @example_instruction:
        - "「`output.csv`ファイルに、変数`new_data_row`の内容を追記する」"
    """
    filepath = parameters.get("filepath"); data_to_write = parameters.get("data_to_write", []); encoding = parameters.get("encoding", "utf-8")
    with open(filepath, 'a', encoding=encoding, newline='') as f:
        csv.writer(f).writerow(data_to_write)

def register_actions():
    return {
        "read_csv_column": _read_csv_column, "append_csv_row": _append_csv_row,
    }