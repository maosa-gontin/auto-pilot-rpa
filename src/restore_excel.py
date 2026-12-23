import json
import pandas as pd

# 読み込むJSONファイルのパス
json_file_path = r"C:\python\AutoPilot_template\generic_launcher\logs\completed_logs\20261028_173841_2_main_completed_42ff72a6.json"

# JSONファイルの読み込み
with open(json_file_path, 'r', encoding='utf-8') as f:
    log_data = json.load(f)

# ログ内の finalVariableStates から Excelデータを抽出
excel_data = log_data.get('finalVariableStates', {}).get('excel_data', {})

# ターゲットリスト（行データ）と設定情報を取得
target_list = excel_data.get('target_list', [])
settings = excel_data.get('settings', {})

# pandas DataFrameに変換
df_target = pd.DataFrame(target_list)

# 内部処理用の列（__excel_row_number__）が存在すれば除外して見やすくする
if '__excel_row_number__' in df_target.columns:
    df_target = df_target.drop(columns=['__excel_row_number__'])

df_settings = pd.DataFrame(list(settings.items()), columns=['Key', 'Value'])

# 新しいExcelファイルとして出力
output_path = r"C:\python\AutoPilot_template\Excel-Driven_Dispatcher_Pattern\scenarios\新タグ\1_control_sheet_restored.xlsx"
with pd.ExcelWriter(output_path, engine='openpyxl') as writer:
    # ターゲットリストを書き込み
    df_target.to_excel(writer, sheet_name='ExecutionList', index=False)
    # Settings情報を別シートに書き込み
    df_settings.to_excel(writer, sheet_name='Settings', index=False)

print(f"コントロールシートの復元が完了しました: {output_path}")