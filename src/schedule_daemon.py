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

import threading
import time
import json
import subprocess
import sys
from pathlib import Path
from datetime import datetime, timedelta

class ScheduleDaemon:
    """スケジュールを監視し、指定時刻にRPAをバックグラウンド実行する心臓部"""
    
    def __init__(self, schedules_json_path, log_callback=None):
        self.json_path = Path(schedules_json_path)
        self.log_callback = log_callback
        self.is_running = False
        self._thread = None
        self.executed_tasks = {}

    def start(self):
        if self.is_running: return
        self.is_running = True
        self._thread = threading.Thread(target=self._monitor_loop, daemon=True)
        self._thread.start()
        self._log("🟢 監視デーモンを起動しました。")

    def stop(self):
        self.is_running = False
        if self._thread:
            self._thread.join(timeout=2.0)
        self._log("🔴 監視デーモンを停止しました。")

    def _log(self, message):
        now = datetime.now()
        timestamp = now.strftime('%Y-%m-%d %H:%M:%S')
        date_str = now.strftime('%Y%m%d')
        log_msg = f"[{timestamp}] {message}"

        if self.log_callback:
            self.log_callback(log_msg)
        else:
            try:
                print(log_msg, flush=True)
            except UnicodeEncodeError:
                enc = sys.stdout.encoding or 'cp932'
                print(log_msg.encode(enc, errors='replace').decode(enc), flush=True)

        try:
            log_dir = self.json_path.parent / "logs" / "daemon"
            log_dir.mkdir(parents=True, exist_ok=True)
            log_file = log_dir / f"daemon_{date_str}.log"
            with open(log_file, "a", encoding="utf-8") as f:
                f.write(log_msg + "\n")
        except Exception as e:
            print(f"❌ ログ書き込み失敗: {e}", flush=True)

    def _is_time_to_run(self, target_str, now_dt):
        current_time_str = now_dt.strftime("%H:%M")
        
        # 1. 毎週 (W:Mon 09:00)
        if target_str.startswith("W:"):
            parts = target_str[2:].split(" ")
            if len(parts) == 2:
                target_day, target_hm = parts
                eng_day = now_dt.strftime("%a")
                return eng_day == target_day and current_time_str == target_hm
                
        # 2. 毎月 (M:01 09:00 または M:EOM 09:00)
        elif target_str.startswith("M:"):
            parts = target_str[2:].split(" ")
            if len(parts) == 2:
                target_date, target_hm = parts
                if target_date == "EOM":
                    is_eom = (now_dt + timedelta(days=1)).day == 1
                    return is_eom and current_time_str == target_hm
                else:
                    return now_dt.strftime("%d") == target_date and current_time_str == target_hm
                    
        # 3. 指定日1回きり (O:2026-10-15 09:00)
        elif target_str.startswith("O:"):
            parts = target_str[2:].split(" ")
            if len(parts) == 2:
                target_date, target_hm = parts
                return now_dt.strftime("%Y-%m-%d") == target_date and current_time_str == target_hm
                
        # 4. 毎日 (例: 09:00)
        else:
            return current_time_str == target_str
            
        return False

    def _monitor_loop(self):
        while self.is_running:
            now = datetime.now()
            today_str = now.strftime("%Y-%m-%d")

            if not self.json_path.exists():
                time.sleep(10)
                continue

            try:
                with open(self.json_path, 'r', encoding='utf-8') as f:
                    schedules = json.load(f)
            except Exception as e:
                self._log(f"⚠️ JSONの読み込みに失敗しました: {e}")
                time.sleep(10)
                continue

            for task in schedules:
                if not task.get("enabled", False):
                    continue
                
                task_id = task.get("id")
                target_time = task.get("time")

                if self._is_time_to_run(target_time, now):
                    execution_key = f"{task_id}_{target_time}"
                    
                    if self.executed_tasks.get(execution_key) != today_str:
                        self._log(f"⚡ [{task_id}] 予定時刻到達。バックグラウンド実行をキックします。")
                        self.executed_tasks[execution_key] = today_str
                        self._kick_headless_rpa(task)

                        if target_time.startswith("O:"):
                            self._disable_task_in_json(task_id)

            time.sleep(10)

    def _disable_task_in_json(self, task_id):
        try:
            with open(self.json_path, 'r', encoding='utf-8') as f:
                schedules = json.load(f)
            
            updated = False
            for t in schedules:
                if t.get("id") == task_id:
                    t["enabled"] = False
                    updated = True
                    break
            
            if updated:
                with open(self.json_path, 'w', encoding='utf-8') as f:
                    json.dump(schedules, f, indent=2, ensure_ascii=False)
                self._log(f"📌 [{task_id}] 指定日タスク実行完了に伴い、自動的に有効状態をOFFにしました。")
        except Exception as e:
            self._log(f"⚠️ タスクの自動OFF更新に失敗しました: {e}")

    def _show_toast_notification(self, task_id, status, message):
        ps_script = f"""
        Add-Type -AssemblyName System.Windows.Forms
        $notify = New-Object System.Windows.Forms.NotifyIcon
        $notify.Icon = [System.Drawing.SystemIcons]::Information
        $notify.Visible = $True
        $notify.ShowBalloonTip(5000, 'EDDP タスク{status}', '【{task_id}】{message}', 'Info')
        Start-Sleep -Seconds 5
        $notify.Dispose()
        """
        try:
            CREATE_NO_WINDOW = 0x08000000
            subprocess.Popen(
                ["powershell", "-WindowStyle", "Hidden", "-Command", ps_script],
                creationflags=CREATE_NO_WINDOW,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL
            )
        except Exception as e:
            self._log(f"通知の表示に失敗しました: {e}")

    def _kick_headless_rpa(self, task):
        job_data = {
            "task_id": task.get("id"),
            "scenario_path": task.get("scenario_path"),
            "input_variables": { "excel_path": task.get("excel_path", "") }
        }
        
        job_json_path = self.json_path.parent / "jobs" / f"temp_job_{task.get('id')}.json"
        job_json_path.parent.mkdir(parents=True, exist_ok=True)
        with open(job_json_path, 'w', encoding='utf-8') as f:
            json.dump(job_data, f, ensure_ascii=False, indent=4)

        self._show_toast_notification(task.get('id'), "開始", "バックグラウンドで処理を開始しました。")

        executable = sys.executable
        is_frozen = getattr(sys, 'frozen', False)

        if not is_frozen and "python.exe" in executable.lower():
            executable = executable.lower().replace("python.exe", "pythonw.exe")

        if is_frozen:
            cmd = [str(executable), "--run-headless", str(job_json_path)]
        else:
            base_dir = Path(__file__).resolve().parent
            script_path = base_dir / "generic_launcher.py"
            if not script_path.exists():
                script_path = base_dir.parent / "generic_launcher.py"
            cmd = [str(executable), str(script_path), "--run-headless", str(job_json_path)]

        timeout_min = task.get("timeout_minutes", 60)

        try:
            CREATE_NO_WINDOW = 0x08000000
            process = subprocess.Popen(
                cmd,
                creationflags=CREATE_NO_WINDOW,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL
            )
            self._log(f"🚀 [{task.get('id')}] ジョブを投入しました。(Watchdog: {timeout_min}分)")

            def watchdog_monitor(p, t_id, t_min, s_path):
                try:
                    exit_code = p.wait(timeout=t_min * 60)
                    
                    if exit_code == 0:
                        res = self._get_latest_completed_log_info(s_path)
                        
                        if res:
                            status = res["status"]
                            count = res["warnings"]
                            fpath = res["filepath"]
                            zip_path = res["package_zip_path"]
                            
                            self._log(f"✅ [{t_id}] 実行完了ステータス: {status}")
                            if status == "COMPLETED_WITH_WARNINGS":
                                self._log(f"   └ ⚠️ {count} 件の警告（フェイルソフト）を検知しました。")
                            else:
                                self._log(f"   └ ✨ 全てのステップが正常に完了しました。")
                            
                            self._log(f"   └ 📄 JSONログパス: {fpath}")
                            if zip_path:
                                self._log(f"   └ 📦 証憑パッケージ(.zip): {zip_path}")
                            
                            notify_msg = f"ステータス: {status} (警告: {count}件)"
                            self._show_toast_notification(t_id, "完了", notify_msg)
                        else:
                            self._log(f"✅ [{t_id}] ジョブは終了しましたが、詳細ログ(JSON)を検出できませんでした。")
                            self._show_toast_notification(t_id, "完了", "処理が終了しました。")
                    else:
                        self._log(f"⚠️ [{t_id}] ジョブがエラー終了しました。(コード: {exit_code})")
                        self._show_toast_notification(t_id, "エラー", "処理中にエラーが発生しました。ログを確認してください。")

                except subprocess.TimeoutExpired:
                    p.kill()
                    self._log(f"🚨 [{t_id}] Watchdog発動: 制限時間（{t_min}分）を超過したため強制終了しました。")
                    self._show_toast_notification(t_id, "タイムアウト", f"制限時間({t_min}分)を超え、強制終了しました。")

            w_thread = threading.Thread(
                target=watchdog_monitor, 
                args=(process, task.get('id'), timeout_min, task.get('scenario_path')), 
                daemon=True
            )
            w_thread.start()

        except Exception as e:
            self._log(f"❌ [{task.get('id')}] ジョブの投入に失敗: {e}")
            self._show_toast_notification(task.get('id'), "起動失敗", "タスクの起動に失敗しました。")
    
    def _get_latest_completed_log_info(self, scenario_path):
        import json
        try:
            scenario_name = Path(scenario_path).stem
            log_dir = self.json_path.parent / "logs" / "completed_logs"
            # ※ _schedule_panel.py 側では self.project_root / "logs" / "completed_logs" になります
            if not log_dir.exists():
                return None

            log_files = sorted(
                log_dir.glob("*_completed_*.json"),
                key=lambda p: p.stat().st_mtime,
                reverse=True
            )
            if not log_files:
                return None

            # ファイル名ではなく JSON 内部の scenarioName で自タスクの最新ログを特定
            for candidate in log_files:
                with open(candidate, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                if data.get("scenarioName") in (scenario_name, None):
                    return {
                        "status": data.get("testResultStatus", "UNKNOWN"),
                        "warnings": len(data.get("ignoredExceptions", [])),
                        "filepath": str(candidate.absolute()),
                        "package_zip_path": data.get("packageZipPath", "")
                    }
            return None
        except Exception as e:
            self._log(f"⚠️ 完了ログの解析中にエラーが発生しました: {e}")
            # ※ _schedule_panel.py 側では self._write_to_daemon_log(...) になります
            return None