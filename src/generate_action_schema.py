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

import sys, json, inspect
from pathlib import Path
from collections import defaultdict
import importlib

# --- パス解決 ---
project_root = Path(__file__).parent
src_path = project_root / 'src'
if str(src_path) not in sys.path:
    sys.path.insert(0, str(src_path))
try:
    from rpa_tool import plugin_modules
except ImportError:
    print("エラー: rpa_tool.pyから'plugin_modules'をインポートできませんでした。"), sys.exit(1)

def parse_docstring(func: callable) -> dict:
    """関数のdocstringを解析し、構造化された辞書を返す"""
    doc = inspect.getdoc(func)
    if not doc: return {'description': f"{func.__name__}を実行します。", 'params': [], 'retval': 'なし', 'examples': []}
    
    lines = [line.strip() for line in doc.strip().split('\n')]
    description = lines[0]
    params, retval, examples = [], "なし", []
    current_section = None

    for line in lines[1:]:
        if line.startswith('- parameters:'): current_section = 'params'; continue
        if line.startswith('戻り値:'): current_section = 'retval'; retval = line.split(':', 1)[1].strip(); continue
        if line.startswith('@example_instruction:'): current_section = 'examples'; continue

        if current_section == 'params' and line.startswith('- '):
            try:
                part, desc = line[2:].split(':', 1)
                name = part.strip()
                req = "必須" if "(必須)" in desc else "任意"
                params.append({'name': name, 'req': req, 'desc': desc.strip()})
            except ValueError: continue
        elif current_section == 'examples' and line.startswith('-'):
            # 例文から前後の"`"や"「」"を削除して整形
            example_line = line[1:].strip()
            if example_line.startswith('"') and example_line.endswith('"'):
                example_line = example_line[1:-1]
            if example_line.startswith('「') and example_line.endswith('」'):
                example_line = example_line[1:-1]
            examples.append(example_line)

    return {'description': description, 'params': params, 'retval': retval, 'examples': examples}

def generate_html_documentation(actions_by_plugin: dict) -> str:
    # (この関数は変更なし)
    sidebar_links = ""; main_content = ""
    for plugin_name, actions in sorted(actions_by_plugin.items()):
        sidebar_links += f'<div><h3 class="font-semibold text-lg my-3 px-4">{plugin_name}</h3>\n'
        main_content += f'<section id="plugin-{plugin_name}" class="mb-12">\n<h2 class="text-3xl font-bold border-b pb-4 mb-8">プラグイン: {plugin_name}</h2>'
        for action_name, func in sorted(actions.items()):
            action_id = f"action-{plugin_name}-{action_name}"
            sidebar_links += f'<a href="#{action_id}" class="sidebar-link block pl-8 pr-4 py-2 text-sm rounded-md hover:bg-gray-700">{action_name}</a>\n'
            info = parse_docstring(func)
            main_content += f'<div id="{action_id}" class="mb-8 p-6 bg-white rounded-xl shadow-lg">\n'
            main_content += f'  <h4 class="text-2xl font-bold mb-4 text-gray-800">{action_name}</h4>\n'
            main_content += f'  <p class="mb-6 text-gray-600">{info["description"]}</p>\n'
            main_content += '  <h5 class="font-semibold mb-3">パラメータ</h5>\n'
            main_content += '  <div class="overflow-x-auto"><table class="w-full text-left border-collapse">\n'
            main_content += '    <thead class="bg-gray-100"><tr><th class="p-3 font-semibold">名前</th><th class="p-3 font-semibold">必須/任意</th><th class="p-3 font-semibold">説明</th></tr></thead>\n<tbody>'
            if info['params']:
                for i, p in enumerate(info['params']):
                    bg = "bg-white" if i % 2 == 0 else "bg-gray-50"
                    main_content += f'<tr class="{bg}"><td class="p-3 border-t"><code>{p["name"]}</code></td><td class="p-3 border-t">{p["req"]}</td><td class="p-3 border-t">{p["desc"]}</td></tr>\n'
            else:
                main_content += '<tr><td colspan="3" class="p-3 text-center text-gray-500 border-t">なし</td></tr>'
            main_content += '</tbody></table></div>\n'
            main_content += f'  <h5 class="font-semibold mt-6 mb-2">戻り値</h5>\n<p class="text-sm text-gray-700 bg-gray-50 p-3 rounded-md">{info["retval"]}</p>\n</div>\n'
        sidebar_links += '</div>'
        main_content += '</section>\n'
    template = f"""
<!DOCTYPE html><html lang="ja"><head><meta charset="UTF-8"><title>Auto-Pilot アクションリファレンス</title>
<script src="https://cdn.tailwindcss.com"></script><style>html{{scroll-behavior:smooth}} .sidebar-link.active{{background-color:#1d4ed8; color:white;}}</style>
</head><body class="bg-gray-100 text-gray-800">
<div class="flex"><aside class="w-1/4 h-screen sticky top-0 bg-gray-800 text-white p-6 overflow-y-auto">
<h1 class="text-2xl font-bold mb-6">アクションリファレンス</h1><nav>{sidebar_links}</nav></aside>
<main class="w-3/4 p-10">{main_content}</main></div>
<script>
document.addEventListener('DOMContentLoaded', () => {{
    const targets = document.querySelectorAll('div[id^="action-"]');
    const links = document.querySelectorAll('.sidebar-link');
    const observer = new IntersectionObserver(entries => {{
        entries.forEach(entry => {{
            if (entry.isIntersecting) {{
                const id = entry.target.id;
                links.forEach(link => {{
                    link.classList.toggle('active', link.getAttribute('href').substring(1) === id);
                }});
            }}
        }});
    }}, {{ rootMargin: '-50% 0px -50% 0px' }});
    targets.forEach(t => observer.observe(t));
}});
</script></body></html>
"""
    return template

def main():
    print("アクション辞書とリファレンスの自動生成を開始します...")
    actions_by_plugin = defaultdict(dict)
    all_schemas = []

    for module_name in plugin_modules:
        try:
            plugin_module = importlib.import_module(module_name)
            if hasattr(plugin_module, 'register_actions'):
                actions = plugin_module.register_actions()
                plugin_key = Path(plugin_module.__file__).stem
                actions_by_plugin[plugin_key].update(actions)
        except ImportError as e:
            print(f"警告: プラグイン '{module_name}' の読み込みに失敗しました: {e}")

    for plugin_name, actions in sorted(actions_by_plugin.items()):
        for action_name, func in sorted(actions.items()):
            action_info = parse_docstring(func)
            properties = {p['name']: {'type': 'any', 'description': p['desc']} for p in action_info['params']}
            required = [p['name'] for p in action_info['params'] if p['req'] == '必須']
            
            # ▼▼▼ 修正箇所 ▼▼▼
            # ▼▼▼ schema の定義をこの内容に修正 ▼▼▼
            schema = {
                "name": action_name,
                "description": action_info['description'],
                "parameters": {
                    "type": "object",
                    "properties": properties,
                    "required": required
                },
                "plugin_source": plugin_name,
                "example_instructions": action_info['examples'] # 例文リストを追加
            }
            # ▲▲▲
            all_schemas.append(schema)

    output_json_path = project_root / 'actions_dictionary.json'
    with open(output_json_path, 'w', encoding='utf-8') as f:
        json.dump(all_schemas, f, ensure_ascii=False, indent=2)
    print(f"\n✅ AI向けアクション辞書を生成しました: {output_json_path.resolve()}")

    output_html_path = project_root / 'actions_reference.html'
    html_doc = generate_html_documentation(actions_by_plugin)
    output_html_path.write_text(html_doc, encoding='utf-8')
    print(f"✅ デザインを改善したリファレンスを生成しました: {output_html_path.resolve()}")

if __name__ == '__main__':
    main()