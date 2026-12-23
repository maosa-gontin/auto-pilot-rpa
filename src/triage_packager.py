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

import shutil
import zipfile
import os
from pathlib import Path
from datetime import datetime

# 統合サニタイズエンジンをインポート
from src.sanitizer import DataSanitizer

class TriagePackager:
    """
    エラー発生時に、DSE(自己修復エンジン)へ引き渡すための「Tri-Union Triage Package」を生成するクラス。
    L4アーティファクト(Excel, CSV, JSON等)を動的に収集・サニタイズし、エラーログと共にセキュアにZIP化する。
    """
    def __init__(self, output_dir, additional_sensitive_keywords=None):
        """
        :param output_dir: ユニオンパッケージを出力するベースディレクトリ (ローカル or DSE待ち受けフォルダ)
        :param additional_sensitive_keywords: 業務固有の機密キーワード (L4 Settings等から取得し動的拡張)
        """
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        
        # サニタイザーの初期化 (追加のキーワードを注入)
        self.sanitizer = DataSanitizer(additional_keywords=additional_sensitive_keywords)

    def create_package(self, log_id, scenario_name, error_json_path, execution_log_path, 
                       l4_artifacts=None, execution_artifacts=None, timestamp_str=None,
                       business_label=None):
        """
        :param log_id: エラーログ/完走ログのUUID
        :param scenario_name: カセット名（シナリオ名）
        :param error_json_path: 構造化JSONログのパス
        :param execution_log_path: テキストログのパス
        :param l4_artifacts: 収集対象のL4ファイルパスの集合 (Excel, CSV等)
        :param execution_artifacts: 実行層(L1/L3)で生成された証跡パスの集合 (PNG, HTML等)
        :param timestamp_str: 呼び出し元で確定したタイムスタンプ
        :param business_label: 統一識別ラベル ([BusinessID]_BusinessName 等)。省略時は scenario_name
        """
        label = business_label or scenario_name
        package_name = f"triage_{timestamp_str}_{label}_{log_id[:8]}"
        
        package_folder = self.output_dir / package_name
        package_folder.mkdir(parents=True, exist_ok=True)

        package_files = []

        # ============================================================
        # 1. 構造化JSON (ExecutionTrace) と 2. テキストログ (Console Stdout)
        # ============================================================
        for path_str, out_name in [(error_json_path, "execution_trace.json"), 
                                   (execution_log_path, "console_stdout.log")]:
            if path_str and Path(path_str).is_file():
                dest = package_folder / out_name
                shutil.copy2(path_str, dest)
                package_files.append(dest)

        # ============================================================
        # 3. L4アーティファクト群 (動的拡張子判定 & サニタイズ)
        # ============================================================
        if l4_artifacts:
            for file_path in l4_artifacts:
                ep_path = Path(file_path)
                if ep_path.is_file():
                    dest_file = package_folder / ep_path.name
                    
                    # 名前重複の回避 (万が一同じファイル名で別パスのものが収集された場合)
                    counter = 1
                    while dest_file.exists():
                        dest_file = package_folder / f"{ep_path.stem}_{counter}{ep_path.suffix}"
                        counter += 1
                        
                    # ① まず原本をコピー（非破壊の原則：お客様の元ファイルは絶対に変更しない）
                    shutil.copy2(ep_path, dest_file)
                    
                    # ② 拡張子を動的に判定して、コピー先のファイルにサニタイズ処理を適用
                    ext = dest_file.suffix.lower()
                    if ext == ".xlsx":
                        self.sanitizer.sanitize_excel(dest_file)
                    elif ext == ".csv":
                        self.sanitizer.sanitize_csv(dest_file)
                    elif ext == ".json":
                        self.sanitizer.sanitize_json_file(dest_file)
                    # ※ .yml 等、サニタイズが未定義の形式はマスキングせずそのまま含める

                    package_files.append(dest_file)

        # ============================================================
        # 4. 実行時アーティファクト群 (L1/L3証跡のフラット梱包)
        # ============================================================
        if execution_artifacts:
            for file_path in execution_artifacts:
                if not file_path: continue
                ep_path = Path(file_path)
                
                if ep_path.is_file():
                    dest_file = package_folder / ep_path.name
                    
                    counter = 1
                    while dest_file.exists():
                        dest_file = package_folder / f"{ep_path.stem}_{counter}{ep_path.suffix}"
                        counter += 1
                        
                    try:
                        shutil.copy2(ep_path, dest_file)
                        package_files.append(dest_file)
                    except Exception as e:
                        print(f"[WARN] Failed to copy execution artifact '{ep_path}': {e}")

        # ============================================================
        # 5. ZIP化 と 6. クリーンアップ
        # ============================================================
        zip_path = self.output_dir / f"{package_name}.zip"
        
        with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zipf:
            for file_path in package_files:
                zipf.write(file_path, arcname=file_path.name)
                
        shutil.rmtree(package_folder, ignore_errors=True)

        return str(zip_path)