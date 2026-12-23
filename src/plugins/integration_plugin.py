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
import json
import base64
import requests
import pypdf
import mimetypes

def _get_env_variable(parameters, variables, window):
    """
    環境変数から値を取得する。
    - parameters:
        - name: (必須) 環境変数名
        - default: (任意) デフォルト値
    @example_instruction:
        - "「`API_KEY`という名前の環境変数を取得し、変数`api_key`に保存する」"
    """
    var_name = parameters.get("name")
    if not var_name:
        raise ValueError("`name`パラメータは必須です。")
    return os.environ.get(var_name, parameters.get("default"))

def _send_request(parameters, variables, window):
    """
    指定されたURLにHTTPリクエストを送信し、応答を返す。
    - parameters:
        - url: (必須) リクエスト先のURL
        - method: (任意) HTTPメソッド (GET, POSTなど)。
        - headers: (任意) リクエストヘッダー (辞書形式)
        - json_data: (任意) POSTで送信するJSONデータ (辞書形式)
    @example_instruction:
        - "「天気予報APIにGETリクエストを送信し、結果を変数`weather_data`に保存する」"
    """
    # ... (関数の実装は変更なし) ...
    url = parameters.get("url")
    if not url:
        raise ValueError("`url`パラメータは必須です。")

    method = parameters.get("method", "POST").upper()
    headers = parameters.get("headers", {})
    json_data = parameters.get("json_data", {})

    response = requests.request(
        method=method,
        url=url,
        headers=headers,
        json=json_data
    )
    response.raise_for_status()
    return response.json()


def _get_json_value(parameters, variables, window):
    """
    JSON形式のデータから、指定されたパスの値を取得する。
    - parameters:
        - data: (必須) JSONデータ（辞書またはリスト）
        - path: (必須) 取得したい値へのパス (ドット区切り)
    @example_instruction:
        - "「変数`weather_data`の中から、`forecasts.0.temperature`のパスの値を取得し、変数`today_temp`に保存する」"
    """
    # ... (関数の実装は変更なし) ...
    data = parameters.get("data")
    path = parameters.get("path")
    if data is None or path is None:
        raise ValueError("`data`と`path`パラメータは必須です。")

    keys = path.split('.')
    current_value = data
    try:
        for key in keys:
            if isinstance(current_value, list) and key.isdigit():
                current_value = current_value[int(key)]
            elif isinstance(current_value, dict):
                current_value = current_value[key]
            else:
                raise KeyError(f"パスの途中でキー '{key}' が見つかりません。")
        return current_value
    except (KeyError, IndexError, TypeError) as e:
        raise ValueError(f"指定されたパス '{path}' で値の取得に失敗しました。詳細: {e}")


def _load_file_as_base64(parameters, variables, window):
    """
    ファイルを読み込み、Base64エンコードされた文字列として返す。
    - parameters:
        - filepath: (必須) ファイルのパス
    @example_instruction:
        - "「`image.png`をBase64形式で読み込み、変数`encoded_image`に保存する」"
    """
    filepath = parameters.get("filepath")
    if not filepath:
        raise ValueError("`filepath`パラメータは必須です。")
    try:
        with open(filepath, "rb") as f:
            encoded_bytes = base64.b64encode(f.read())
            return encoded_bytes.decode('utf-8')
    except FileNotFoundError:
        raise FileNotFoundError(f"指定されたファイルが見つかりません: {filepath}")

def _extract_text_from_pdf(parameters, variables, window):
    """
    PDFファイルからテキストを抽出して返す。
    - parameters:
        - filepath: (必須) PDFファイルのパス
    @example_instruction:
        - "「`invoice.pdf`からテキストを抽出し、変数`pdf_content`に保存する」"
    """
    filepath = parameters.get("filepath")
    if not filepath:
        raise ValueError("`filepath`パラメータは必須です。")
    try:
        reader = pypdf.PdfReader(filepath)
        text = ""
        for page in reader.pages:
            text += page.extract_text() + "\n"
        return text
    except FileNotFoundError:
        raise FileNotFoundError(f"指定されたファイルが見つかりません: {filepath}")

def _get_mime_type(parameters, variables, window):
    """
    ファイルパスからMIMEタイプを推測して返す。
    - parameters:
        - filepath: (必須) ファイルのパス
    @example_instruction:
        - "「変数`attachment_path`のファイルのMIMEタイプを取得し、変数`mime_type`に保存する」"
    """
    filepath = parameters.get("filepath")
    if not filepath:
        raise ValueError("`filepath`パラメータは必須です。")
    mime_type, _ = mimetypes.guess_type(filepath)
    return mime_type or "application/octet-stream"

def register_actions():
    return {
        "get_env_variable": _get_env_variable,
        "send_request": _send_request,
        "get_json_value": _get_json_value,
        "load_file_as_base64": _load_file_as_base64,
        "extract_text_from_pdf": _extract_text_from_pdf,
        "get_mime_type": _get_mime_type,
    }