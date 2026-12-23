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

import pyttsx3

def speak_text(parameters, variables, window):
    """
    指定されたテキスト文字列を、PCのスピーカーから音声で読み上げます。
    - parameters:
        - text: (必須) 読み上げたいテキスト。
    戻り値: 読み上げが成功したことを示すメッセージ文字列。
    @example_instruction:
        - "「処理が完了しました、と音声で読み上げる」"
        - "「変数`notification_message`の内容を読み上げる」"
    """
    text_to_speak = parameters.get("text", "")
    if not text_to_speak: return "Text was empty."
    engine = pyttsx3.init()
    engine.setProperty('rate', 180); engine.setProperty('volume', 1.0)
    engine.say(text_to_speak)
    engine.runAndWait()
    return f"Successfully spoke: {text_to_speak[:20]}..."

def register_actions():
    return {"speak_text": speak_text}