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

import socket
import json
import struct

def send_message(sock, data):
    """ソケットにメッセージを送信する（ヘッダー付き）"""
    try:
        # データをJSON文字列に変換し、UTF-8でエンコード
        json_data = json.dumps(data)
        message_bytes = json_data.encode('utf-8')
        
        # メッセージの長さを4バイトのヘッダーとして作成
        header = struct.pack('!I', len(message_bytes))
        
        # ヘッダーとメッセージ本体を送信
        sock.sendall(header + message_bytes)
    except (ConnectionResetError, BrokenPipeError):
        # 接続が切断された場合は何もしない
        pass
    except Exception as e:
        print(f"ソケット送信エラー: {e}")

def receive_message(sock):
    """ソケットからメッセージを受信する（ヘッダー付き）"""
    # 最初に4バイトのヘッダーを受信
    header_bytes = sock.recv(4)
    if not header_bytes:
        return None # 接続が閉じた
        
    # ヘッダーを解析してメッセージの長さを取得
    message_length = struct.unpack('!I', header_bytes)[0]
    
    # メッセージ本体をすべて受信するまでループ
    message_bytes = b''
    while len(message_bytes) < message_length:
        chunk = sock.recv(message_length - len(message_bytes))
        if not chunk:
            return None # 接続が予期せず閉じた
        message_bytes += chunk
        
    # 受信したバイト列をデコードし、JSONを解析して返す
    return json.loads(message_bytes.decode('utf-8'))