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

import subprocess
import socket
import threading
import json
import time
import os
from pathlib import Path
from src import ipc_socket

class EDDPDebuggerController:
    """
    EDDP IDEの心臓部となるデバッグ制御プラグイン。
    GUIを持たず、generic_launcher.pyとの通信と制御に特化する。
    """

    def __init__(self, port=50007):
        self.port = port
        self.launcher_process = None
        self.is_connected = False
        self.current_state = "IDLE"  # IDLE, RUNNING, PAUSED, DONE
        self.variable_snapshot = {}
        self.current_line = -1
        
        # 受信メッセージを溜めるキュー
        self.message_log = []
        
        # 通信スレッドの停止フラグ
        self._stop_event = threading.Event()

    def boot_launcher(self, panel_name, scenario_path, python_exe="python"):
        """
        generic_launcher.py をデバッグモードでサブプロセス起動する。
        """
        cmd = [
            python_exe, 
            "src/generic_launcher.py",
            "--panel", panel_name,
            "--scenario", scenario_path,
            "--debug-ipc", str(self.port)
        ]
        
        print(f"[Debugger] Launching: {' '.join(cmd)}")
        self.launcher_process = subprocess.Popen(cmd)
        self.current_state = "STARTING"
        
        # 接続待機スレッドを開始
        threading.Thread(target=self._wait_for_connection, daemon=True).start()

    def _wait_for_connection(self):
        """
        Launcherからの接続を待機するサーバー・ループ
        """
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(('127.0.0.1', self.port))
            s.listen(1)
            s.settimeout(1.0)
            
            print(f"[Debugger] Waiting for connection on port {self.port}...")
            
            while not self._stop_event.is_set():
                try:
                    conn, addr = s.accept()
                    with conn:
                        self.is_connected = True
                        print(f"[Debugger] Connected by {addr}")
                        self._listen_loop(conn)
                except socket.timeout:
                    if self.launcher_process and self.launcher_process.poll() is not None:
                        print("[Debugger] Launcher process terminated.")
                        break
                    continue

    def _listen_loop(self, conn):
        """
        Launcherから届くメッセージを解析して処理する
        """
        while not self._stop_event.is_set():
            data = ipc_socket.recv_ipc(conn)
            if not data:
                break
            
            msg_type = data.get("status")
            
            if msg_type == "CONNECTED":
                self.current_state = "CONNECTED"
            
            elif msg_type == "SCENARIO_REQUEST":
                # シナリオ配信（dev_gui.py からのサルベージ）
                # 本来はここでYAMLを読み込み、step_idを付与して返却する
                pass 

            elif msg_type == "PAUSED":
                self.current_state = "PAUSED"
                self.current_line = data.get("line_num", -1)
                self.variable_snapshot = data.get("variableState", {})
                print(f"[Debugger] PAUSED at line {self.current_line}")

            elif msg_type == "LOG":
                print(f"[Launcher Log] {data.get('content')}")
            
            elif msg_type == "DONE":
                self.current_state = "DONE"
                print("[Debugger] Execution Finished.")
                break

    def send_command(self, command_name):
        """
        STEP, CONTINUE, STOP などのコマンドを送信する
        """
        if not self.is_connected:
            return
        
        payload = {"command": command_name}
        # 注: 実際には接続中のソケットを保持して送る仕組みが必要
        print(f"[Debugger] Sending Command: {command_name}")
        # ipc_socket.send_ipc(conn, payload) のような処理

    def inject_breakpoint(self, yaml_path, line_index):
        """
        dev_gui.py からのサルベージ: YAMLの特定行にブレークポイントを動的挿入する
        """
        lines = Path(yaml_path).read_text(encoding="utf-8").splitlines()
        
        # 挿入ロジック（簡易版）
        # 本来はインデントを解析して `debug: breakpoint: true` を差し込む
        # ここに dev_gui.py の 1220行付近のロジックを移植する
        print(f"[Debugger] Breakpoint set at {yaml_path}:{line_index}")
        return lines # 修正後のリストを返す