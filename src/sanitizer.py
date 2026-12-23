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

import re
import csv
import json
import openpyxl
from urllib.parse import urlparse, parse_qs, urlencode, urlunparse # 追加: URL解析用

# ============================================================
# 機密情報の検知ルール定義
# ============================================================

# デフォルトの機密キーワード（キー名やヘッダー名に含まれるかチェック）
DEFAULT_SENSITIVE_KEYWORDS = ["password", "pw", "pass", "token", "apikey", "secret", "credential"]

# 追加: 連続数字ルールから除外する安全な数値キーの初期候補
SAFE_NUMERIC_KEYS = {
    "timestamp", "time", "date", "stepindex", "fixtimeminutes", "timeout",
    "businessid", "business_id"  # ★追加
}

# 個人情報(PII)を値のフォーマットから自動検知するための正規表現パターン
PII_PATTERNS = [
    # メールアドレス
    re.compile(r"^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+$"),
    # クレジットカード番号 (ハイフンあり/なしの14〜16桁)
    re.compile(r"^(?:4[0-9]{12}(?:[0-9]{3})?|5[1-5][0-9]{14}|3[47][0-9]{13}|3(?:0[0-5]|[68][0-9])[0-9]{11}|6(?:011|5[0-9]{2})[0-9]{12}|(?:2131|1800|35\d{3})\d{11})$"),
    # 電話番号 (ハイフンありの簡易的な番号)
    re.compile(r"^0\d{1,4}-\d{1,4}-\d{4}$"),
    # 連続する数字 (マイナンバーや口座番号などを想定、10桁以上の連続数字をブロック)
    re.compile(r"^\d{10,}$")
]

class DataSanitizer:
    """
    データ構造(JSON/メモリ上変数)およびL4アーティファクト(Excel, CSV)から機密情報を検知し、
    ******** にマスキング（浄化）する統合サニタイズエンジン。
    """
    def __init__(self, additional_keywords=None):
        """
        :param additional_keywords: L4制御シート(Settings)等から動的に渡される業務固有の機密キーワード
                                   (例: "ID, CaseID, CustomerCode" や ["ID", "CaseID"])
        """
        self.sensitive_keywords = set(DEFAULT_SENSITIVE_KEYWORDS)
        
        if additional_keywords:
            if isinstance(additional_keywords, str):
                keywords = [k.strip().lower() for k in additional_keywords.split(",") if k.strip()]
                self.sensitive_keywords.update(keywords)
            elif isinstance(additional_keywords, (list, set, tuple)):
                self.sensitive_keywords.update([str(k).strip().lower() for k in additional_keywords if str(k).strip()])

    # ============================================================
    # 判定ロジック (脳)
    # ============================================================
    def _is_sensitive_key(self, key_str: str) -> bool:
        """キー名やヘッダー名が機密情報に該当するか判定する（第1層・第2層）"""
        if not isinstance(key_str, str):
            return False
        
        # 1. 明示的マーカー検知 (EDDP規約: * または [SECRET] で始まる)
        if key_str.startswith("*") or key_str.upper().startswith("[SECRET]"):
            return True
            
        # 2. キーワード検知（デフォルトキーワード + L4追加キーワード）
        key_lower = key_str.lower()
        if any(kw in key_lower for kw in self.sensitive_keywords):
            return True
            
        return False

    def _is_sensitive_value(self, value_str: str, current_key: str = None) -> bool:
        """値そのもののフォーマット(PII等)が機密情報に該当するか判定する (完全一致)"""
        if value_str is None or str(value_str).strip() == "":
            return False
            
        value_str = str(value_str).strip()
        
        # 連続数字の過剰マスク抑制
        key_lower = str(current_key).lower() if current_key else ""
        is_safe_numeric = any(safe_key == key_lower for safe_key in SAFE_NUMERIC_KEYS)

        for pattern in PII_PATTERNS:
            # 連続数字パターンの場合のみ、安全キーならスキップ
            if pattern.pattern == r"^\d{10,}$" and is_safe_numeric:
                continue
            if pattern.match(value_str):
                return True
        return False

    def _sanitize_string_partials(self, text: str) -> str:
        """文字列内に埋め込まれたPIIやURL内の機密トークンを部分置換する"""
        if not text or not isinstance(text, str):
            return text

        # 1. URLのクエリパラメータを解析して部分置換
        if "http://" in text or "https://" in text:
            try:
                parsed = urlparse(text)
                if parsed.query:
                    query_dict = parse_qs(parsed.query, keep_blank_values=True)
                    sanitized_query = {}
                    for k, v_list in query_dict.items():
                        # クエリキー自体が機密ワード(token, SAMLRequest等)か判定
                        if self._is_sensitive_key(k) or k.lower() in ["samlrequest", "samlresponse", "access_token", "auth_token"]:
                            sanitized_query[k] = ["********"] * len(v_list)
                        else:
                            sanitized_query[k] = v_list
                    
                    # URLを再構築
                    new_query = urlencode(sanitized_query, doseq=True)
                    parsed = parsed._replace(query=new_query)
                    text = urlunparse(parsed)
            except Exception:
                pass # 解析失敗時は元のテキストのままフォールバック

        # 2. 文章中のメールアドレスの部分置換 (PII_PATTERNSの1つ目を流用・汎用化)
        email_pattern = r"([a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+)"
        text = re.sub(email_pattern, "[REDACTED_EMAIL]", text)

        return text

    # ============================================================
    # フォーマットアダプター (手足)
    # ============================================================
    def sanitize_data(self, data, current_key=None):
        """
        メモリ上の変数やJSON（辞書やリスト）を再帰的に走査し、マスキングしたコピーを返す。
        （元のデータは破壊しない）
        """
        # キー名による判定（第1層・第2層）
        if self._is_sensitive_key(current_key):
            return "********"

        # スカラー値（文字列、数値等）の判定
        if isinstance(data, (str, int, float, bool, type(None))):
            if data is None:
                return data
                
            # 1. 修正: current_key を渡して、連続数字の例外処理を有効にする
            if self._is_sensitive_value(str(data), current_key):
                return "********"
                
            # 2. 修正: 完全一致マスクをすり抜けた文字列に対し、部分置換を適用する
            if isinstance(data, str):
                return self._sanitize_string_partials(data)
                
            return data

        # 辞書の再帰処理
        if isinstance(data, dict):
            safe_dict = {}
            
            # 第3層: スマート判定（セレクタ名等のアクション引数に機密ワードが含まれる場合、入力値も隠す）
            is_sensitive_context = False
            # 操作対象となり得る引数（selector, target, element等）を走査
            for selector_key in ["selector", "target", "element", "locator"]:
                if selector_key in data and isinstance(data[selector_key], str):
                    if self._is_sensitive_key(data[selector_key]):
                        is_sensitive_context = True
                        break
                    
            for k, v in data.items():
                if isinstance(k, str):
                    # スマート判定にヒットした場合、入力用パラメータのキー名に関わらず値を伏字化
                    if is_sensitive_context and k in ["text_to_type", "value", "input_text", "text"]:
                        safe_dict[k] = "********"
                    else:
                        safe_dict[k] = self.sanitize_data(v, current_key=k)
                else:
                    safe_dict[k] = self.sanitize_data(v)
            return safe_dict

        # リストの再帰処理
        if isinstance(data, list):
            return [self.sanitize_data(item, current_key=current_key) for item in data]

        # SafeBrowserSession 等の特殊オブジェクト表現の保持
        if hasattr(data, '__class__'):
            cls_name = data.__class__.__name__
            forbidden_keywords = ['Page', 'Browser', 'Playwright', 'BrowserContext', 'ElementHandle', 'Frame', 'Locator']
            if any(kw in cls_name for kw in forbidden_keywords):
                return f"<{cls_name} Object (Saved safely)>"
            return f"<{cls_name} object>"

        return f"<{type(data).__name__} object>"

    def sanitize_excel(self, filepath):
        """
        Excelファイルを読み込み、機密データをマスキングして上書き保存する。
        """
        try:
            wb = openpyxl.load_workbook(filepath)
            changed = False

            for sheet_name in wb.sheetnames:
                ws = wb[sheet_name]
                sensitive_col_indices = set()

                for row in ws.iter_rows():
                    for cell in row:
                        if cell.value is None or str(cell.value).strip() == "":
                            continue
                            
                        cell_val_str = str(cell.value)

                        # 1. PII（個人情報）フォーマットの直接検知
                        if self._is_sensitive_value(cell_val_str):
                            cell.value = "********"
                            changed = True
                            continue

                        # 2. 既に「機密列」として判定済みの列のデータか？
                        if cell.column - 1 in sensitive_col_indices:
                            cell.value = "********"
                            changed = True
                            continue

                        # 3. セル自体が「機密キー（ヘッダー名や項目名）」である場合
                        if self._is_sensitive_key(cell_val_str):
                            # 横並び表のヘッダーだと仮定し、この列を今後のマスキング対象に登録
                            sensitive_col_indices.add(cell.column - 1)
                            
                            # 縦並び（Settings等）だと仮定し、「右隣のセル」をチェックしてマスキング
                            right_cell = ws.cell(row=cell.row, column=cell.column + 1)
                            if right_cell.value is not None and str(right_cell.value).strip() != "":
                                right_cell.value = "********"
                                changed = True

            if changed:
                wb.save(filepath)
                return True
            return False

        except Exception as e:
            print(f"[Sanitizer] Excelサニタイズ中にエラーが発生しました ({filepath}): {e}")
            return False

    def sanitize_csv(self, filepath, encoding="utf-8-sig"):
        """
        CSVファイルを読み込み、機密データをマスキングして上書き保存する。
        """
        try:
            with open(filepath, 'r', encoding=encoding, newline='') as f:
                reader = csv.reader(f)
                rows = list(reader)

            if not rows:
                return False

            headers = rows[0]
            sensitive_col_indices = set()
            
            for idx, header in enumerate(headers):
                if self._is_sensitive_key(str(header)):
                    sensitive_col_indices.add(idx)

            changed = False
            for row in rows[1:]:
                for col_idx in range(len(row)):
                    cell_val = row[col_idx]
                    if cell_val.strip() != "":
                        if col_idx in sensitive_col_indices or self._is_sensitive_value(cell_val):
                            row[col_idx] = "********"
                            changed = True

            if changed:
                with open(filepath, 'w', encoding=encoding, newline='') as f:
                    writer = csv.writer(f)
                    writer.writerows(rows)
                return True

            return False

        except Exception as e:
            print(f"[Sanitizer] CSVサニタイズ中にエラーが発生しました ({filepath}): {e}")
            return False

    def sanitize_json_file(self, filepath, encoding="utf-8"):
        """
        JSONファイルを読み込み、機密データをマスキングして上書き保存する。
        """
        try:
            with open(filepath, 'r', encoding=encoding) as f:
                data = json.load(f)

            safe_data = self.sanitize_data(data)

            with open(filepath, 'w', encoding=encoding) as f:
                json.dump(safe_data, f, ensure_ascii=False, indent=2)
            return True
            
        except Exception as e:
            print(f"[Sanitizer] JSONファイルサニタイズ中にエラーが発生しました ({filepath}): {e}")
            return False