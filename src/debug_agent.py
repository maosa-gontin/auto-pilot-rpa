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

# src/debug_agent.py
import socket
import time
from src import ipc_socket

class EDDPPassiveAgent:
    """
    IDEからの制御コマンドを受け取り、実行エンジンをコントロールする
    持続的接続（Persistent Connection）エージェント
    """
    def __init__(self, port, host='127.0.0.1'):
        self.port = port
        self.host = host
        self.conn = None
        self.is_connected = False

    def connect_and_handshake(self):
        """IDEのDebuggerControllerへ接続し、主従関係を確立する"""
        try:
            self.conn = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.conn.connect((self.host, self.port))
            self.is_connected = True
            
            # 1. こちらから「接続準備完了」を挨拶 (プロトコル是正の反映)
            ipc_socket.send_message(self.conn, {"status": "READY", "version": "1.0"})
            
            # 2. IDEからの「ACK（承認）」を待つ
            response = ipc_socket.receive_message(self.conn)
            if response and response.get("command") == "ACK":
                print("[DebugAgent] Handshake complete. Waiting for IDE commands...")
                return True
            else:
                print("[DebugAgent] Handshake failed.")
                return False
                
        except Exception as e:
            print(f"[DebugAgent] 接続エラー: {e}")
            self.is_connected = False
            return False

    def wait_for_scenario(self):
        """IDEから最新のシナリオが注入されるのを待つ"""
        if not self.is_connected: return None
        
        while True:
            msg = ipc_socket.receive_message(self.conn)
            if not msg: break
            
            if msg.get("command") == "LOAD_SCENARIO":
                return msg.get("steps", [])
                
    def send_status(self, status_name, payload=None):
        """PAUSEDやLOGなどの状態をIDEへ報告する"""
        if not self.is_connected: return
        data = {"status": status_name}
        if payload: data.update(payload)
        ipc_socket.send_message(self.conn, data)

    def wait_for_resume(self):
        """IDEから CONTINUE コマンドが来るまでブロックして待機する"""
        if not self.is_connected: return
        
        while True:
            msg = ipc_socket.receive_message(self.conn)
            if not msg: break
            
            if msg.get("command") == "CONTINUE":
                break