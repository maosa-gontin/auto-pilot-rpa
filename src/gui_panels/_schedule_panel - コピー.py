# Copyright (C) 2026 森下 真夫 (Masao Morishita)
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.
#
# SPDX-License-Identifier: GPL-3.0-or-later

import wx
import wx.adv  # カレンダー(DatePickerCtrl)用
import json
import os
import subprocess
import sys
from pathlib import Path
import threading
import time

# 分離したデーモン本体をインポート
from src.schedule_daemon import ScheduleDaemon

def register_panel():
    return "スケジュール管理", (SchedulePanel, "EDDP スケジュール管理システム")

class SchedulePanel(wx.Panel):
    def __init__(self, parent):
        super().__init__(parent)
        self.parent = parent
        self.project_root = self._get_project_root()
        self.schedule_file = self.project_root / "schedules.json"
        self.tasks = []
        self.widgets = {}
        
        self._init_ui()
        self.load_schedules()
        self.check_daemon_status()

        # 画面構築後に親ウィジェットの非表示制御とサイズ調整を実行
        wx.CallAfter(self._adjust_parent_window_and_ui)

    def _get_project_root(self):
        if getattr(sys, 'frozen', False):
            return Path(sys.executable).parent
        return Path(__file__).resolve().parent.parent.parent

    def _adjust_parent_window_and_ui(self):
        """親ランチャーの不要部品を隠し、ウィンドウサイズを横広・大きめにリサイズする"""
        launcher = self.GetTopLevelParent()
        if not launcher:
            return

        # 1. 不要な親共通パーツを非表示
        if hasattr(launcher, 'main_panel'):
            ms = launcher.main_panel.GetSizer()
            if ms:
                if hasattr(launcher, 'common_area_sizer'): ms.Hide(launcher.common_area_sizer, recursive=True)
                if hasattr(launcher, 'bottom_button_area'): ms.Hide(launcher.bottom_button_area, recursive=True)

        if hasattr(launcher, 'scenario_box'): launcher.scenario_box.Hide()
        if hasattr(launcher, 'action_button'): launcher.action_button.Hide()
        if hasattr(launcher, 'close_button'): launcher.close_button.Hide()

        # 2. 大枠のウィンドウ（フレーム）サイズを横幅ゆったりサイズに変更
        launcher.SetSize((850, 780))
        launcher.SetMinSize((800, 700))

        # 3. 再レイアウト
        if hasattr(launcher, 'main_panel'):
            launcher.main_panel.Layout()
        launcher.Layout()
        launcher.Refresh()

    def _init_ui(self):
        main_sizer = wx.BoxSizer(wx.VERTICAL)

        # 1. デーモン制御エリア
        daemon_box = wx.StaticBox(self, label="⏲️ スケジュール監視デーモン設定")
        daemon_sizer = wx.StaticBoxSizer(daemon_box, wx.HORIZONTAL)
        
        self.status_label = wx.StaticText(self, label="状態: 確認中...")
        self.chk_show_console = wx.CheckBox(self, label="コンソールを表示 (不安な時用)")
        self.btn_toggle_daemon = wx.Button(self, label="デーモンを起動")
        
        daemon_sizer.Add(self.status_label, 1, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 10)
        daemon_sizer.Add(self.chk_show_console, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 15)
        daemon_sizer.Add(self.btn_toggle_daemon, 0, wx.ALL, 5)
        main_sizer.Add(daemon_sizer, 0, wx.EXPAND | wx.ALL, 10)

        # 2. メインコンテンツ（左右分割）
        content_sizer = wx.BoxSizer(wx.HORIZONTAL)

        # 左側: タスク一覧リスト (幅360px)
        left_sizer = wx.BoxSizer(wx.VERTICAL)
        left_sizer.Add(wx.StaticText(self, label="登録済みタスク:"), 0, wx.BOTTOM, 5)
        self.task_listbox = wx.ListBox(self, size=(360, -1))
        left_sizer.Add(self.task_listbox, 1, wx.EXPAND)
        
        # 追加 / 削除 ボタン
        btn_list_sizer1 = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_add = wx.Button(self, label="＋追加")
        self.btn_del = wx.Button(self, label="－削除")
        btn_list_sizer1.Add(self.btn_add, 1, wx.RIGHT, 2)
        btn_list_sizer1.Add(self.btn_del, 1, wx.LEFT, 2)
        left_sizer.Add(btn_list_sizer1, 0, wx.EXPAND | wx.TOP, 5)

        # 順序変更ボタン (▲ 上へ / ▼ 下へ)
        btn_list_sizer2 = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_move_up = wx.Button(self, label="▲ 上へ")
        self.btn_move_down = wx.Button(self, label="▼ 下へ")
        btn_list_sizer2.Add(self.btn_move_up, 1, wx.RIGHT, 2)
        btn_list_sizer2.Add(self.btn_move_down, 1, wx.LEFT, 2)
        left_sizer.Add(btn_list_sizer2, 0, wx.EXPAND | wx.TOP, 3)
        
        content_sizer.Add(left_sizer, 0, wx.EXPAND | wx.ALL, 10)

        # 右側: タスク詳細設定
        right_box = wx.StaticBox(self, label="📋 タスク詳細設定")
        right_sizer = wx.StaticBoxSizer(right_box, wx.VERTICAL)

        grid = wx.FlexGridSizer(rows=7, cols=2, vgap=10, hgap=10)
        grid.AddGrowableCol(1) # 2列目を伸縮させる

        # 1段目: タスクID
        grid.Add(wx.StaticText(self, label="タスクID:"), 0, wx.ALIGN_CENTER_VERTICAL)
        self.txt_id = wx.TextCtrl(self)
        grid.Add(self.txt_id, 1, wx.EXPAND)

        # 2段目: 有効状態
        grid.Add(wx.StaticText(self, label="有効状態:"), 0, wx.ALIGN_CENTER_VERTICAL)
        self.chk_enabled = wx.CheckBox(self, label="このスケジュールを有効にする")
        grid.Add(self.chk_enabled, 0)

        # 3段目: 実行頻度 ＋ 条件選択ウィジェット
        grid.Add(wx.StaticText(self, label="実行頻度:"), 0, wx.ALIGN_CENTER_VERTICAL)
        self.freq_sizer = wx.BoxSizer(wx.HORIZONTAL)
        
        self.choice_freq = wx.Choice(self, choices=["毎日", "毎週", "毎月", "指定日"])
        self.choice_freq.SetSelection(0)
        self.choice_freq.Bind(wx.EVT_CHOICE, self.on_freq_change)
        self.freq_sizer.Add(self.choice_freq, 0, wx.RIGHT | wx.ALIGN_CENTER_VERTICAL, 5)

        # 頻度選択別の専用入力部品
        self.choice_dow = wx.Choice(self, choices=["月曜", "火曜", "水曜", "木曜", "金曜", "土曜", "日曜"])
        self.choice_dow.SetSelection(0)
        self.freq_sizer.Add(self.choice_dow, 0, wx.RIGHT | wx.ALIGN_CENTER_VERTICAL, 5)

        m_choices = [f"{i}日" for i in range(1, 32)] + ["末日"]
        self.choice_mday = wx.Choice(self, choices=m_choices)
        self.choice_mday.SetSelection(0)
        self.freq_sizer.Add(self.choice_mday, 0, wx.RIGHT | wx.ALIGN_CENTER_VERTICAL, 5)

        self.date_picker = wx.adv.DatePickerCtrl(self, style=wx.adv.DP_DROPDOWN | wx.adv.DP_SHOWCENTURY)
        self.freq_sizer.Add(self.date_picker, 0, wx.RIGHT | wx.ALIGN_CENTER_VERTICAL, 5)

        # ★ 重要: 初期状態（毎日）では条件ウィジェットをSizerレベルで隠し、詰める
        self.freq_sizer.Show(self.choice_dow, False)
        self.freq_sizer.Show(self.choice_mday, False)
        self.freq_sizer.Show(self.date_picker, False)

        grid.Add(self.freq_sizer, 1, wx.EXPAND)

        # 4段目: 実行時刻 (HH:MM)
        grid.Add(wx.StaticText(self, label="実行時刻 (HH:MM):"), 0, wx.ALIGN_CENTER_VERTICAL)
        self.txt_time = wx.TextCtrl(self, value="09:00", size=(80, -1))

        # ★追加: フォーカスが外れた時に自動整形するイベント
        self.txt_time.Bind(wx.EVT_KILL_FOCUS, self.on_time_kill_focus)

        grid.Add(self.txt_time, 0)

        # 5段目: L1 シナリオ ＋ フォルダボタン
        grid.Add(wx.StaticText(self, label="L1 シナリオ (.yaml):"), 0, wx.ALIGN_CENTER_VERTICAL)
        scenario_sizer = wx.BoxSizer(wx.HORIZONTAL)
        self.pick_scenario = wx.FilePickerCtrl(self, wildcard="YAML files (*.yaml)|*.yaml")
        self.btn_open_scenario_dir = wx.Button(self, label="📁", size=(35, -1))
        scenario_sizer.Add(self.pick_scenario, 1, wx.EXPAND | wx.RIGHT, 5)
        scenario_sizer.Add(self.btn_open_scenario_dir, 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(scenario_sizer, 1, wx.EXPAND)

        # 6段目: L4 制御シート ＋ フォルダボタン
        grid.Add(wx.StaticText(self, label="L4 制御シート (.xlsx):"), 0, wx.ALIGN_CENTER_VERTICAL)
        excel_sizer = wx.BoxSizer(wx.HORIZONTAL)
        self.pick_excel = wx.FilePickerCtrl(self, wildcard="Excel files (*.xlsx)|*.xlsx")
        self.btn_open_excel_dir = wx.Button(self, label="📁", size=(35, -1))
        excel_sizer.Add(self.pick_excel, 1, wx.EXPAND | wx.RIGHT, 5)
        excel_sizer.Add(self.btn_open_excel_dir, 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(excel_sizer, 1, wx.EXPAND)

        # 7段目: Watchdog
        grid.Add(wx.StaticText(self, label="Watchdog (分):"), 0, wx.ALIGN_CENTER_VERTICAL)
        self.num_timeout = wx.SpinCtrl(self, value="60", min=1, max=1440)
        grid.Add(self.num_timeout, 0)

        right_sizer.Add(grid, 1, wx.EXPAND | wx.ALL, 10)

        # 操作ボタンエリア
        action_sizer = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_run_now = wx.Button(self, label="▶️ 今すぐ実行")
        self.btn_kill_task = wx.Button(self, label="⏹️ 強制停止")
        self.btn_run_now.SetBackgroundColour(wx.Colour(200, 230, 255))
        self.btn_kill_task.SetBackgroundColour(wx.Colour(255, 200, 200))
        action_sizer.Add(self.btn_run_now, 1, wx.RIGHT, 5)
        action_sizer.Add(self.btn_kill_task, 1, wx.LEFT, 5)
        right_sizer.Add(action_sizer, 0, wx.EXPAND | wx.ALL, 10)

        content_sizer.Add(right_sizer, 1, wx.EXPAND | wx.ALL, 10)
        main_sizer.Add(content_sizer, 1, wx.EXPAND)

        # 保存ボタン
        self.btn_save = wx.Button(self, label="schedules.json に保存", size=(-1, 40))
        self.btn_save.SetBackgroundColour(wx.Colour(200, 230, 200))
        main_sizer.Add(self.btn_save, 0, wx.EXPAND | wx.ALL, 10)

        # 履歴ログエリア
        log_box = wx.StaticBox(self, label="🕒 最近の実行履歴 (デーモンログ)")
        log_sizer = wx.StaticBoxSizer(log_box, wx.VERTICAL)
        
        header_sizer = wx.BoxSizer(wx.HORIZONTAL)
        header_sizer.AddStretchSpacer()
        self.btn_open_daemon_dir = wx.Button(self, label="📁 フォルダ")
        header_sizer.Add(self.btn_open_daemon_dir, 0, wx.RIGHT | wx.ALIGN_CENTER_VERTICAL, 5)
        self.btn_open_daemon_log = wx.Button(self, label="📄 今日のログ")
        header_sizer.Add(self.btn_open_daemon_log, 0, wx.ALIGN_CENTER_VERTICAL, 2)
        log_sizer.Add(header_sizer, 0, wx.EXPAND | wx.BOTTOM, 2)

        self.txt_daemon_log = wx.TextCtrl(self, style=wx.TE_MULTILINE | wx.TE_READONLY | wx.HSCROLL, size=(-1, 120))
        self.txt_daemon_log.SetBackgroundColour(wx.Colour(245, 245, 245))
        font = wx.Font(9, wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL)
        self.txt_daemon_log.SetFont(font)
        
        log_sizer.Add(self.txt_daemon_log, 1, wx.EXPAND | wx.ALL, 5)
        main_sizer.Add(log_sizer, 0, wx.EXPAND | wx.ALL, 10)

        self.SetSizer(main_sizer)

        # イベント割り当て
        self.log_update_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self.update_daemon_log_display, self.log_update_timer)
        self.log_update_timer.Start(5000)

        self.task_listbox.Bind(wx.EVT_LISTBOX, self.on_task_selected)
        self.btn_add.Bind(wx.EVT_BUTTON, self.on_add_task)
        self.btn_del.Bind(wx.EVT_BUTTON, self.on_delete_task)
        
        self.btn_move_up.Bind(wx.EVT_BUTTON, self.on_move_up)
        self.btn_move_down.Bind(wx.EVT_BUTTON, self.on_move_down)

        self.btn_save.Bind(wx.EVT_BUTTON, self.on_save)
        self.btn_toggle_daemon.Bind(wx.EVT_BUTTON, self.on_toggle_daemon)

        self.btn_run_now.Bind(wx.EVT_BUTTON, self.on_run_now)
        self.btn_kill_task.Bind(wx.EVT_BUTTON, self.on_kill_task)

        self.btn_open_scenario_dir.Bind(wx.EVT_BUTTON, self.on_open_scenario_dir)
        self.btn_open_excel_dir.Bind(wx.EVT_BUTTON, self.on_open_excel_dir)
        self.btn_open_daemon_dir.Bind(wx.EVT_BUTTON, self.on_open_daemon_dir)
        self.btn_open_daemon_log.Bind(wx.EVT_BUTTON, self.on_open_daemon_log)

    def load_schedules(self):
        if self.schedule_file.exists():
            with open(self.schedule_file, "r", encoding="utf-8") as f:
                self.tasks = json.load(f)
        self._refresh_listbox()

    def _refresh_listbox(self, select_index=0):
        self.task_listbox.Clear()
        for t in self.tasks:
            status = "ON" if t.get("enabled") else "OFF"
            raw_time = t.get('time', '')
            display_time = raw_time
            if raw_time.startswith("W:"): display_time = f"[週次] {raw_time[2:]}"
            elif raw_time.startswith("M:"): display_time = f"[月次] {raw_time[2:]}"
            elif raw_time.startswith("O:"): display_time = f"[指定日] {raw_time[2:]}"
            else: display_time = f"[毎日] {raw_time}"
            
            self.task_listbox.Append(f"[{status}] {display_time} - {t.get('id')}")
            
        if self.tasks:
            if select_index >= len(self.tasks):
                select_index = len(self.tasks) - 1
            if select_index < 0:
                select_index = 0
            self.task_listbox.SetSelection(select_index)
            self.on_task_selected(None)

    # ★ Sizerレベルで正しく表示・非表示を制御して詰める
    def on_freq_change(self, event):
        sel = self.choice_freq.GetStringSelection()
        
        # 1. Sizerレベルで非表示・再配置フラグを設定
        self.freq_sizer.Show(self.choice_dow, False)
        self.freq_sizer.Show(self.choice_mday, False)
        self.freq_sizer.Show(self.date_picker, False)

        if sel == "毎週":
            self.freq_sizer.Show(self.choice_dow, True)
        elif sel == "毎月":
            self.freq_sizer.Show(self.choice_mday, True)
        elif sel == "指定日":
            self.freq_sizer.Show(self.date_picker, True)

        # 2. ★ 画面全体のレイアウト再計算と強制描画更新 (コレで即座に透明人間が消えます)
        self.freq_sizer.Layout()
        self.GetSizer().Layout()
        self.Layout()
        self.Refresh() # 画面の再描画を強制実行

    # ★ リスト選択時もSizerレベルでレイアウト再計算を行う
    def on_task_selected(self, event):
        idx = self.task_listbox.GetSelection()
        if idx == wx.NOT_FOUND or idx >= len(self.tasks): return
        task = self.tasks[idx]
        self.txt_id.SetValue(task.get("id", ""))
        self.chk_enabled.SetValue(task.get("enabled", True))
        
        raw_time = task.get("time", "09:00")
        
        self.freq_sizer.Show(self.choice_dow, False)
        self.freq_sizer.Show(self.choice_mday, False)
        self.freq_sizer.Show(self.date_picker, False)

        if raw_time.startswith("W:"):
            self.choice_freq.SetStringSelection("毎週")
            self.freq_sizer.Show(self.choice_dow, True)
            try:
                day_str, time_str = raw_time[2:].split(" ")
                dow_map = {"Mon": "月曜", "Tue": "火曜", "Wed": "水曜", "Thu": "木曜", "Fri": "金曜", "Sat": "土曜", "Sun": "日曜"}
                self.choice_dow.SetStringSelection(dow_map.get(day_str, "月曜"))
                self.txt_time.SetValue(time_str)
            except Exception:
                self.txt_time.SetValue("09:00")

        elif raw_time.startswith("M:"):
            self.choice_freq.SetStringSelection("毎月")
            self.freq_sizer.Show(self.choice_mday, True)
            try:
                day_str, time_str = raw_time[2:].split(" ")
                if day_str == "EOM":
                    self.choice_mday.SetStringSelection("末日")
                else:
                    self.choice_mday.SetStringSelection(f"{int(day_str)}日")
                self.txt_time.SetValue(time_str)
            except Exception:
                self.txt_time.SetValue("09:00")

        elif raw_time.startswith("O:"):
            self.choice_freq.SetStringSelection("指定日")
            self.freq_sizer.Show(self.date_picker, True)
            try:
                date_str, time_str = raw_time[2:].split(" ")
                y, m, d = map(int, date_str.split("-"))
                dt = wx.DateTime()
                dt.Set(d, m - 1, y)
                self.date_picker.SetValue(dt)
                self.txt_time.SetValue(time_str)
            except Exception:
                self.txt_time.SetValue("09:00")

        else:
            self.choice_freq.SetStringSelection("毎日")
            self.txt_time.SetValue(raw_time)

        self.pick_scenario.SetPath(task.get("scenario_path", ""))
        self.pick_excel.SetPath(task.get("excel_path", ""))
        self.num_timeout.SetValue(task.get("timeout_minutes", 60))
        
        self.freq_sizer.Layout()
        self.Layout()

    def on_add_task(self, event):
        self.tasks.append({
            "id": f"new_task_{len(self.tasks)+1}",
            "enabled": True,
            "time": "09:00",
            "scenario_path": "",
            "excel_path": "",
            "timeout_minutes": 60
        })
        self._refresh_listbox(len(self.tasks)-1)

    def on_delete_task(self, event):
        idx = self.task_listbox.GetSelection()
        if idx != wx.NOT_FOUND:
            del self.tasks[idx]
            self._refresh_listbox(0 if not self.tasks else idx-1)

    def on_move_up(self, event):
        idx = self.task_listbox.GetSelection()
        if idx == wx.NOT_FOUND or idx <= 0:
            return
        
        self.tasks[idx], self.tasks[idx - 1] = self.tasks[idx - 1], self.tasks[idx]
        self._refresh_listbox(idx - 1)

    def on_move_down(self, event):
        idx = self.task_listbox.GetSelection()
        if idx == wx.NOT_FOUND or idx >= len(self.tasks) - 1:
            return
        
        self.tasks[idx], self.tasks[idx + 1] = self.tasks[idx + 1], self.tasks[idx]
        self._refresh_listbox(idx + 1)

    def on_time_kill_focus(self, event):
        """入力欄からフォーカスが外れた瞬間に自動整形する"""
        raw_time = self.txt_time.GetValue()
        parsed = self._parse_flexible_time(raw_time)
        if parsed:
            self.txt_time.SetValue(parsed)
        event.Skip()

    def _parse_flexible_time(self, raw_str):
        """コロンなし数字や全角入力を HH:MM によしなに変換する"""
        s = raw_str.strip().replace("：", ":") # 全角コロン対応
        if not s: return None
        
        if ":" in s:
            parts = s.split(":")
            if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                h, m = int(parts[0]), int(parts[1])
                if 0 <= h <= 23 and 0 <= m <= 59:
                    return f"{h:02d}:{m:02d}"
        elif s.isdigit():
            if len(s) <= 2:   # 例: "9" -> "09:00", "14" -> "14:00"
                h = int(s)
                if 0 <= h <= 23: return f"{h:02d}:00"
            elif len(s) == 3: # 例: "930" -> "09:30"
                h, m = int(s[0]), int(s[1:])
                if 0 <= h <= 23 and 0 <= m <= 59: return f"{h:02d}:{m:02d}"
            elif len(s) == 4: # 例: "1430" -> "14:30", "0900" -> "09:00"
                h, m = int(s[:2]), int(s[2:])
                if 0 <= h <= 23 and 0 <= m <= 59: return f"{h:02d}:{m:02d}"
        return None

    def on_save(self, event):
        idx = self.task_listbox.GetSelection()
        if idx == wx.NOT_FOUND: return

        task_id = self.txt_id.GetValue()

        raw_time = self.txt_time.GetValue()
        formatted_time = self._parse_flexible_time(raw_time)
        
        if not formatted_time:
            wx.MessageBox("時刻の形式が正しくありません。\n例: 9, 930, 0900, 14:30", "入力エラー", wx.OK | wx.ICON_ERROR)
            return
            
        self.txt_time.SetValue(formatted_time)

        freq = self.choice_freq.GetStringSelection()
        time_str = ""

        if freq == "毎日":
            time_str = formatted_time

        elif freq == "毎週":
            dow_sel = self.choice_dow.GetStringSelection()
            dow_map = {"月曜": "Mon", "火曜": "Tue", "水曜": "Wed", "木曜": "Thu", "金曜": "Fri", "土曜": "Sat", "日曜": "Sun"}
            eng_day = dow_map.get(dow_sel, "Mon")
            time_str = f"W:{eng_day} {formatted_time}"

        elif freq == "毎月":
            mday_sel = self.choice_mday.GetStringSelection()
            if mday_sel == "末日":
                time_str = f"M:EOM {formatted_time}"
            else:
                day_num = mday_sel.replace("日", "").zfill(2)
                time_str = f"M:{day_num} {formatted_time}"

        elif freq == "指定日":
            wx_dt = self.date_picker.GetValue()
            date_str = f"{wx_dt.GetYear()}-{wx_dt.GetMonth()+1:02d}-{wx_dt.GetDay():02d}"
            time_str = f"O:{date_str} {formatted_time}"

        scenario_path = self.pick_scenario.GetPath()
        excel_path = self.pick_excel.GetPath()

        self.tasks[idx] = {
            "id": task_id,
            "enabled": self.chk_enabled.GetValue(),
            "time": time_str,
            "scenario_path": scenario_path,
            "excel_path": excel_path,
            "timeout_minutes": self.num_timeout.GetValue()
        }
        
        try:
            with open(self.schedule_file, "w", encoding="utf-8") as f:
                json.dump(self.tasks, f, indent=2, ensure_ascii=False)
            
            job_dir = self.project_root / "jobs"
            job_dir.mkdir(parents=True, exist_ok=True)

            job_data = {
                "task_id": task_id,
                "scenario_path": scenario_path,
                "input_variables": { "excel_path": excel_path }
            }

            job_json_path = job_dir / f"temp_job_{task_id}.json"
            with open(job_json_path, 'w', encoding='utf-8') as f:
                json.dump(job_data, f, ensure_ascii=False, indent=4)

            self._refresh_listbox(idx)
            wx.MessageBox(f"保存完了！", "完了", wx.OK | wx.ICON_INFORMATION)
        except Exception as e:
            wx.MessageBox(f"保存失敗: {e}", "エラー", wx.OK | wx.ICON_ERROR)

    def check_daemon_status(self):
        pid_file = self.project_root / "daemon.pid"
        is_running = False
        if pid_file.exists():
            try:
                with open(pid_file, "r") as f:
                    pid = int(f.read().strip())
                output = subprocess.check_output(f'tasklist /FI "PID eq {pid}"', shell=True).decode('cp932')
                if str(pid) in output:
                    is_running = True
                else:
                    pid_file.unlink()
            except Exception:
                pass

        if is_running:
            self.status_label.SetLabel("状態: 🟢 稼働中 (常駐プロセス)")
            self.status_label.SetForegroundColour(wx.Colour(0, 150, 0))
            self.btn_toggle_daemon.SetLabel("デーモンを停止")
            self.chk_show_console.Disable()
        else:
            self.status_label.SetLabel("状態: 🔴 停止中")
            self.status_label.SetForegroundColour(wx.Colour(200, 0, 0))
            self.btn_toggle_daemon.SetLabel("デーモンを起動")
            self.chk_show_console.Enable()

    def on_toggle_daemon(self, event):
        pid_file = self.project_root / "daemon.pid"
        DETACHED_PROCESS = 0x00000008
        CREATE_NEW_PROCESS_GROUP = 0x00000200
        CREATE_NO_WINDOW = 0x08000000
        CREATE_NEW_CONSOLE = 0x00000010
        
        if "起動" in self.btn_toggle_daemon.GetLabel():
            executable = sys.executable
            is_frozen = getattr(sys, 'frozen', False)

            if not is_frozen and "python.exe" in executable.lower():
                if not self.chk_show_console.GetValue():
                    executable = executable.lower().replace("python.exe", "pythonw.exe")

            if is_frozen:
                cmd = [str(executable), "--run-daemon"]
            else:
                launcher_script = self.project_root / "src" / "generic_launcher.py"
                cmd = [str(executable), str(launcher_script), "--run-daemon"]

            try:
                if self.chk_show_console.GetValue():
                    subprocess.Popen(
                        cmd, 
                        creationflags=CREATE_NEW_CONSOLE | CREATE_NEW_PROCESS_GROUP,
                        cwd=str(self.project_root),
                        close_fds=True
                    )
                    wx.MessageBox("【安心モード】コンソールを表示して起動しました。", "情報")
                else:
                    subprocess.Popen(
                        cmd, 
                        creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        stdin=subprocess.DEVNULL,
                        cwd=str(self.project_root),
                        close_fds=True,
                        shell=False
                    )
                    wx.MessageBox("【完全ステルスモード】バックグラウンドで起動しました。", "情報")
                
                wx.CallLater(2000, self.check_daemon_status)

            except Exception as e:
                wx.MessageBox(f"デーモンの起動に失敗しました:\n{e}", "エラー")
        else:
            if pid_file.exists():
                try:
                    with open(pid_file, "r") as f:
                        pid = int(f.read().strip())
                    subprocess.run(['taskkill', '/F', '/T', '/PID', str(pid)], 
                                   creationflags=CREATE_NO_WINDOW, 
                                   capture_output=True)
                    if pid_file.exists(): pid_file.unlink()
                    
                    # ▼▼▼ この1行を追加 ▼▼▼
                    self._write_to_daemon_log("🔴 監視デーモンを停止しました。(GUIからの操作)")

                    wx.MessageBox("監視デーモンを停止しました。", "情報")
                except Exception as e:
                    wx.MessageBox(f"停止処理に失敗しました:\n{e}", "エラー")
            
            self.check_daemon_status()
            self.Layout()

    def update_daemon_log_display(self, event):
        import datetime
        today_str = datetime.datetime.now().strftime("%Y%m%d")
        log_path = self.project_root / "logs" / "daemon" / f"daemon_{today_str}.log"

        if not log_path.exists():
            self.txt_daemon_log.SetValue("本日のログはまだありません。")
            return

        try:
            with open(log_path, "r", encoding="utf-8") as f:
                lines = f.readlines()
                last_lines = lines[-10:]
                new_content = "".join(last_lines)
                if self.txt_daemon_log.GetValue() != new_content:
                    self.txt_daemon_log.SetValue(new_content)
                    self.txt_daemon_log.SetInsertionPointEnd()
        except Exception as e:
            self.txt_daemon_log.SetValue(f"ログ読み込み失敗: {e}")

    def on_run_now(self, event):
        task_id = self.txt_id.GetValue()
        scenario_path = self.pick_scenario.GetPath()
        timeout_min = self.num_timeout.GetValue()
        excel_path = self.pick_excel.GetPath()
        
        if not task_id or not scenario_path:
            wx.MessageBox("タスクIDとシナリオパスを設定してください。", "エラー", wx.OK | wx.ICON_ERROR)
            return

        job_dir = self.project_root / "jobs"
        job_dir.mkdir(parents=True, exist_ok=True)
        job_json_path = job_dir / f"temp_job_{task_id}.json"
        
        job_data = {
            "task_id": task_id,
            "scenario_path": scenario_path,
            "input_variables": { "excel_path": excel_path }
        }

        with open(job_json_path, 'w', encoding='utf-8') as f:
            json.dump(job_data, f, ensure_ascii=False, indent=4)

        executable = sys.executable
        is_frozen = getattr(sys, 'frozen', False)
        if not is_frozen and "python.exe" in executable.lower():
            executable = executable.lower().replace("python.exe", "pythonw.exe")

        if is_frozen:
            cmd = [str(executable), "--run-headless", str(job_json_path)]
        else:
            launcher_script = self.project_root / "src" / "generic_launcher.py"
            cmd = [str(executable), str(launcher_script), "--run-headless", str(job_json_path)]

        try:
            DETACHED_PROCESS = 0x00000008
            CREATE_NEW_PROCESS_GROUP = 0x00000200
            CREATE_NO_WINDOW = 0x08000000

            custom_env = os.environ.copy()
            custom_env.pop("_MEIPASS2", None)

            process = subprocess.Popen(
                cmd,
                creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL,
                cwd=str(self.project_root),
                close_fds=True,
                shell=False,
                env=custom_env
            )
            
            self._write_to_daemon_log(f"⚡ [{task_id}] ユーザー操作により【今すぐ実行】がキックされました。(Watchdog: {timeout_min}分)")
            self._show_toast_notification(task_id, "開始", "手動実行を開始しました。")

            def manual_execution_monitor(p, t_id, t_min, s_path):
                try:
                    exit_code = p.wait(timeout=t_min * 60)
                    if exit_code == 0:
                        res = self._get_latest_completed_log_info(s_path)
                        if res:
                            status = res.get("status", "UNKNOWN")
                            count = res.get("warnings", 0)
                            fpath = res.get("filepath", "")
                            zip_path = res.get("package_zip_path", "")
                            
                            self._write_to_daemon_log(f"✅ [{t_id}] 手動実行完了ステータス: {status}")
                            if status == "COMPLETED_WITH_WARNINGS":
                                self._write_to_daemon_log(f"   └ ⚠️ {count} 件の警告（フェイルソフト）を検知しました。")
                            else:
                                self._write_to_daemon_log(f"   └ ✨ 全てのステップが正常に完了しました。")
                            
                            if fpath:
                                self._write_to_daemon_log(f"   └ 📄 JSONログパス: {fpath}")
                            if zip_path:
                                self._write_to_daemon_log(f"   └ 📦 証憑パッケージ(.zip): {zip_path}")
                                
                            self._show_toast_notification(t_id, "完了", f"ステータス: {status} (警告: {count}件)")
                        else:
                            self._write_to_daemon_log(f"✅ [{t_id}] 手動実行が正常に完了しました。")
                            self._show_toast_notification(t_id, "完了", "手動実行が正常に終了しました。")
                    else:
                        self._write_to_daemon_log(f"⚠️ [{t_id}] 手動実行がエラー終了しました。(コード: {exit_code})")
                        self._show_toast_notification(t_id, "エラー", "手動実行中にエラーが発生しました。")
                except subprocess.TimeoutExpired:
                    p.kill()
                    self._write_to_daemon_log(f"🚨 [{task_id}] 手動実行タイムアウト: {t_min}分を超過したため強制終了しました。")
                    self._show_toast_notification(task_id, "タイムアウト", f"{t_min}分を超過したため強制終了しました。")
                except Exception as e:
                    self._write_to_daemon_log(f"❌ [{t_id}] 監視中に予期せぬエラー: {e}")

            monitor_thread = threading.Thread(
                target=manual_execution_monitor, 
                args=(process, task_id, timeout_min, scenario_path),
                daemon=True
            )
            monitor_thread.start()

            wx.MessageBox(f"タスク [{task_id}] をバックグラウンドで開始しました。\n完了・失敗は履歴ログに表示されます。", "今すぐ実行")

        except Exception as e:
            wx.MessageBox(f"実行に失敗しました:\n{e}", "エラー", wx.ICON_ERROR)

    def _get_latest_completed_log_info(self, scenario_path):
        import json
        try:
            scenario_name = Path(scenario_path).stem
            log_dir = self.project_root / "logs" / "completed_logs"
            if not log_dir.exists(): return None

            log_files = sorted(
                log_dir.glob(f"*_{scenario_name}_completed_*.json"),
                key=lambda p: p.stat().st_mtime,
                reverse=True
            )
            if not log_files: return None

            latest_file = log_files[0]
            with open(latest_file, 'r', encoding='utf-8') as f:
                data = json.load(f)
                return {
                    "status": data.get("testResultStatus", "UNKNOWN"),
                    "warnings": len(data.get("ignoredExceptions", [])),
                    "filepath": str(latest_file.absolute()),
                    "package_zip_path": data.get("packageZipPath", "")
                }
        except Exception as e:
            self._write_to_daemon_log(f"⚠️ 完了ログの解析中にエラーが発生しました: {e}")
            return None

    def _show_toast_notification(self, task_id, status, message):
        ps_script = f"""
        Add-Type -AssemblyName System.Windows.Forms
        $notify = New-Object System.Windows.Forms.NotifyIcon
        $notify.Icon = [System.Drawing.SystemIcons]::Information
        $notify.Visible = $True
        $notify.ShowBalloonTip(5000, 'EDDP 手動実行{status}', '【{task_id}】{message}', 'Info')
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
        except Exception:
            pass

    def on_kill_task(self, event):
        task_id = self.txt_id.GetValue()
        if not task_id: return

        confirm = wx.MessageBox(f"タスク [{task_id}] の裏方プロセスを強制終了しますか？\n※他のタスクには影響しません。", "確認", wx.YES_NO | wx.ICON_WARNING)
        if confirm != wx.YES: return

        try:
            CREATE_NO_WINDOW = 0x08000000
            cmd = f'wmic process where "commandline like \'%temp_job_{task_id}.json%\'" get processid'
            output = subprocess.check_output(cmd, shell=True, creationflags=CREATE_NO_WINDOW).decode()
            
            killed_count = 0
            for line in output.splitlines():
                line = line.strip()
                if line.isdigit():
                    pid = line
                    subprocess.run(
                        ['taskkill', '/F', '/T', '/PID', pid],
                        creationflags=CREATE_NO_WINDOW,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL
                    )
                    killed_count += 1

            if killed_count > 0:
                self._write_to_daemon_log(f"🚨 [{task_id}] ユーザー操作により強制停止（プロセスKill）されました。")
                wx.MessageBox(f"タスク [{task_id}] のプロセスを強制終了しました。", "完了")
            else:
                wx.MessageBox(f"タスク [{task_id}] は現在裏で実行されていません。", "情報")

        except Exception as e:
            wx.MessageBox(f"強制終了処理に失敗しました:\n{e}", "エラー")

    def _write_to_daemon_log(self, message):
        import datetime
        now = datetime.datetime.now()
        date_str = now.strftime('%Y%m%d')
        timestamp = now.strftime('%Y-%m-%d %H:%M:%S')
        log_msg = f"[{timestamp}] {message}\n"
        
        log_file = self.project_root / "logs" / "daemon" / f"daemon_{date_str}.log"
        try:
            with open(log_file, "a", encoding="utf-8") as f:
                f.write(log_msg)
        except Exception:
            pass

    def on_open_scenario_dir(self, event):
        self._open_explorer_for_path(self.pick_scenario.GetPath())

    def on_open_excel_dir(self, event):
        self._open_explorer_for_path(self.pick_excel.GetPath())

    def _open_explorer_for_path(self, path_str):
        if not path_str:
            wx.MessageBox("パスが設定されていません。", "情報", wx.OK | wx.ICON_INFORMATION)
            return
            
        target_path = Path(path_str)
        dir_path = target_path.parent if target_path.is_file() else target_path
        
        if dir_path.exists() and dir_path.is_dir():
            try:
                os.startfile(str(dir_path))
            except Exception as e:
                wx.MessageBox(f"フォルダを開けませんでした:\n{e}", "エラー", wx.OK | wx.ICON_ERROR)
        else:
            wx.MessageBox(f"指定されたフォルダが存在しません:\n{dir_path}", "エラー", wx.OK | wx.ICON_ERROR)

    def _get_latest_completed_log_info(self, scenario_path):
        import json
        try:
            scenario_name = Path(scenario_path).stem
            log_dir = self.project_root / "logs" / "completed_logs"
            if not log_dir.exists(): return None

            log_files = sorted(
                log_dir.glob(f"*_{scenario_name}_completed_*.json"),
                key=lambda p: p.stat().st_mtime,
                reverse=True
            )
            if not log_files: return None

            latest_file = log_files[0]
            with open(latest_file, 'r', encoding='utf-8') as f:
                data = json.load(f)
                return {
                    "status": data.get("testResultStatus", "UNKNOWN"),
                    "warnings": len(data.get("ignoredExceptions", [])),
                    "filepath": str(latest_file.absolute()),
                    # ★ 修正: JSON内の実際のキー名 "packageZipPath" を指定して取得する
                    "package_zip_path": data.get("packageZipPath", "")
                }
        except Exception as e:
            self._write_to_daemon_log(f"⚠️ 完了ログの解析中にエラーが発生しました: {e}")
            return None
        
    def on_open_daemon_log(self, event):
        import datetime
        today_str = datetime.datetime.now().strftime("%Y%m%d")
        log_path = self.project_root / "logs" / "daemon" / f"daemon_{today_str}.log"

        if log_path.exists():
            try:
                os.startfile(str(log_path))
            except Exception as e:
                wx.MessageBox(f"ログファイルを開けませんでした:\n{e}", "エラー", wx.OK | wx.ICON_ERROR)
        else:
            wx.MessageBox(f"本日のログファイルがまだ存在しません:\n{log_path}", "情報", wx.OK | wx.ICON_INFORMATION)

    def on_open_daemon_dir(self, event):
        log_dir = self.project_root / "logs" / "daemon"
        if log_dir.exists() and log_dir.is_dir():
            try:
                os.startfile(str(log_dir))
            except Exception as e:
                wx.MessageBox(f"フォルダを開けませんでした:\n{e}", "エラー", wx.OK | wx.ICON_ERROR)
        else:
            wx.MessageBox(f"ログフォルダがまだ存在しません:\n{log_dir}", "情報", wx.OK | wx.ICON_INFORMATION)