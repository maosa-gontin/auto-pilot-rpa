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
import time
import json
import re
import uuid
import functools
import logging
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

# --------------------------------------------------------------------
# --- ▼▼▼ 診断スナップショット機構 (v1.1) 定数・共通ユーティリティ ▼▼▼ ---
# --------------------------------------------------------------------
logger = logging.getLogger("autopilot.web_plugin")

SNAPSHOT_TIMEOUT_MS = 3000          # 各ヘルパーのハードタイムアウト
DEFAULT_MAX_SNAPSHOTS = 5           # 同一実行内の取得上限 (サーキットブレーカー)
MAX_DOM_CHARS = 2_000_000           # DOM保存の最大文字数
MAX_TEXT_NODE_LEN = 1000            # テキストノード1件あたりの最大長

_DEFAULT_SENSITIVE_KEYWORDS = (
    "password", "passwd", "pw", "token", "secret", 
    "apikey", "api_key", "credential",
)

def _resolve_sensitive_keywords():
    """rpa_tool.SENSITIVE_KEYWORDS を単一の情報源として参照する"""
    try:
        from src.rpa_tool import SENSITIVE_KEYWORDS
        keywords = tuple(str(k).lower() for k in SENSITIVE_KEYWORDS if k)
        return keywords or _DEFAULT_SENSITIVE_KEYWORDS
    except Exception:
        return _DEFAULT_SENSITIVE_KEYWORDS

def _envelope(ok, status, message, data=None, error=None, artifacts=None):
    """EDDP Result Envelope を生成する"""
    return {
        "ok": ok,
        "status": status,
        "message": message,
        "data": data or {},
        "error": error,
        "artifacts": artifacts or {},
    }

def _safe_int(value, default):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default

def _sanitize_token(text):
    """ファイル名に使える文字(英数字・ハイフン・アンダースコア) のみ残す"""
    return "".join(c if (c.isalnum() or c in ("-", "_")) else "" for c in str(text))

# --- ▼▼▼ ヘルパー: _extract_page_safely ▼▼▼ ---
def _extract_page_safely(variables, parameters=None):
    """SafeBrowserSession / dict / None から Page オブジェクトを安全に取り出す"""
    candidates = []
    if isinstance(parameters, dict):
        candidates.extend([parameters.get("page_ref"), parameters.get("browser_ref")])
    if isinstance(variables, dict):
        candidates.extend([variables.get("browser"), variables.get("browser_session"), variables.get("global_browser")])

    for target in candidates:
        if target is None:
            continue
            
        # SafeBrowserSession の場合は隠蔽されている_data を参照
        data = getattr(target, "_data", target)
        if not isinstance(data, dict):
            continue
            
        page = data.get("page")
        if page is None:
            continue
            
        try:
            # ページの生存確認 (既にクローズされている場合は除外)
            if hasattr(page, "is_closed") and not page.is_closed():
                return page
        except Exception:
            continue
            
    return None

# --- ▼▼▼ ヘルパー: _take_safe_screenshot ▼▼▼ ---
def _take_safe_screenshot(page, file_path, timeout=SNAPSHOT_TIMEOUT_MS):
    """ビューポート優先で安全に撮影する (失敗しても例外を伝播させない)"""
    try:
        # フルページスクロールによるハングを避け、ビューポートのみ撮影
        page.screenshot(path=file_path, full_page=False, timeout=timeout)
        return True
    except Exception as e:
        logger.warning("[snapshot] スクリーンショット取得に失敗しました: %s", e)
        return False

# --- ▼▼▼ ヘルパー: DOM抽出JS と サニタイザ ▼▼▼ ---
_DOM_EXTRACTOR_JS = r"""
({ timeoutMs, maxTextLen, keywords }) => {
    const deadline = performance.now() + timeoutMs;
    const check = () => {
        if (performance.now() > deadline) throw new Error('AUTOPILOT_DOM_TIMEOUT');
    };

    const isSensitive = (s) => !!s && keywords.some(k => String(s).toLowerCase().includes(k));
    const clone = document.documentElement.cloneNode(true);

    // 1. iframe 内部の展開 (マスキング対象に含めるため最初に実施)
    const origIframes = document.querySelectorAll('iframe');
    const clonedIframes = clone.querySelectorAll('iframe');

    origIframes.forEach((orig, i) => {
        check();
        const target = clonedIframes[i];
        if (!target) return;
        try {
            const doc = orig.contentDocument || (orig.contentWindow && orig.contentWindow.document);
            if (doc && doc.body) {
                const box = document.createElement('div');
                box.setAttribute('data-autopilot-iframe-src', orig.src || 'inline');
                box.innerHTML = doc.body.innerHTML;
                target.replaceWith(box);
            } else {
                target.setAttribute('data-autopilot-blocked', 'unavailable');
            }
        } catch (e) {
            // クロスオリジン等で取得不可の場合はフォールバック属性を付与
            target.setAttribute('data-autopilot-blocked', 'cross-origin');
        }
    });

    // 2. ノイズタグの除去 (トークン削減)
    ['script', 'style', 'noscript', 'svg'].forEach(sel => 
        clone.querySelectorAll(sel).forEach(el => { check(); el.remove(); })
    );

    // 3. 機密情報のマスキング (SENSITIVE_KEYWORDS 準拠)
    clone.querySelectorAll('input').forEach(el => {
        check();
        const type = (el.getAttribute('type') || '').toLowerCase();
        if (type === 'password' || isSensitive(el.getAttribute('name')) || isSensitive(el.getAttribute('id')) || isSensitive(el.getAttribute('autocomplete'))) {
            el.setAttribute('value', '***');
        }
    });

    clone.querySelectorAll('meta[name]').forEach(el => {
        if (isSensitive(el.getAttribute('name'))) el.setAttribute('content', '***');
    });

    clone.querySelectorAll('*').forEach(el => {
        check();
        Array.from(el.attributes).forEach(attr => {
            if (attr.name.startsWith('data-') && isSensitive(attr.name)) {
                el.setAttribute(attr.name, '***');
            }
        });
    });

    // 4. テキスト長制限
    const walker = document.createTreeWalker(clone, NodeFilter.SHOW_TEXT);
    let node;
    while ((node = walker.nextNode())) {
        check();
        if (node.nodeValue && node.nodeValue.length > maxTextLen) {
            node.nodeValue = node.nodeValue.slice(0, maxTextLen) + '... [truncated]';
        }
    }

    return '<!DOCTYPE html>\n' + clone.outerHTML;
}
"""

def _sanitize_html_fallback(raw_html, keywords):
    """page.content() フォールバック時にも機密情報を必ずマスクする"""
    kw = "|".join(re.escape(k) for k in keywords)
    html = re.sub(r"<(script|style|noscript)\b[^>]*>.*?</\1\s*>", "", raw_html, flags=re.I | re.S)
    
    # Raw文字列(r"...")を使うことで、エスケープシーケンスの問題を解消します
    value_re = re.compile(r"(\b(?:value|content)\s*=\s*)(\"[^\"]*\"|'[^']*'|[^\s>]+)", re.I)
    sensitive_tag_re = re.compile(r"type\s*=\s*['\"]?password" + r"|(?:name|id|autocomplete)\s*=\s*['\"]?[^'\"\s>]*(?:" + kw + r")", re.I)

    def _mask_tag(match):
        tag = match.group(0)
        if sensitive_tag_re.search(tag):
            # Raw文字列を使用して \1 をキャプチャグループとして正しく参照
            tag = value_re.sub(r'\1"***"', tag)
        return tag

    html = re.sub(r"<(?:input|meta)\b[^>]*>", _mask_tag, html, flags=re.I)
    html = re.sub(r"(\bdata-[\w-]*(?:" + kw + r")[\w-]*\s*=\s*)(\"[^\"]*\"|'[^']*'|[^\s>]+)", r'\1"***"', html, flags=re.I)
    return html

def _extract_rich_dom_snapshot(page, file_path, timeout=SNAPSHOT_TIMEOUT_MS):
    """軽量化・機密マスク・iframe展開済みのDOMを安全に保存する"""
    keywords = _resolve_sensitive_keywords()
    try:
        os.makedirs(os.path.dirname(file_path), exist_ok=True)
        html_content = page.evaluate(_DOM_EXTRACTOR_JS, {
            "timeoutMs": timeout,
            "maxTextLen": MAX_TEXT_NODE_LEN,
            "keywords": list(keywords),
        })
    except Exception as e:
        logger.warning("[snapshot] リッチDOM抽出に失敗。フォールバックへ移行: %s", e)
        try:
            html_content = _sanitize_html_fallback(page.content(), keywords)
        except Exception as e2:
            logger.warning("[snapshot] DOMフォールバック取得にも失敗しました: %s", e2)
            return False

    if not isinstance(html_content, str) or not html_content:
        return False

    if len(html_content) > MAX_DOM_CHARS:
        html_content = html_content[:MAX_DOM_CHARS] + "\n<!-- autopilot: truncated -->"

    try:
        # with により即座にクローズし、ファイルロックを残さない
        with open(file_path, "w", encoding="utf-8", errors="replace") as f:
            f.write(html_content)
        return True
    except Exception as e:
        logger.warning("[snapshot] DOMファイルの書き込みに失敗しました: %s", e)
        return False

# --- ▼▼▼ 統括関数: capture_failure_snapshot ▼▼▼ ---
def capture_failure_snapshot(variables, parameters=None, action_name="unknown", exc=None):
    """EDDP Architect v3.2 準拠の診断スナップショット統括関数(最外周フェイルソフト)"""
    try:
        return _capture_failure_snapshot_impl(variables, parameters, action_name, exc)
    except Exception as e:
        logger.warning("[snapshot] 統括処理で予期しない例外が発生しました: %s", e)
        return _envelope(False, "FAILED", "スナップショット処理が内部例外で中断されました", error=str(e))

def _capture_failure_snapshot_impl(variables, parameters, action_name, exc):
    if not isinstance(variables, dict):
        return _envelope(False, "SKIPPED", "variables が辞書ではないためスキップしました")

    # 0. 同一例外の二重取得を抑止
    if exc is not None and getattr(exc, "_autopilot_snapshot_taken", False):
        return _envelope(False, "SKIPPED_DUPLICATE", "この例外のスナップショットは取得済みです")

    # 1. サーキットブレーカー (同一実行内の取得上限)
    max_snapshots = _safe_int(variables.get("max_snapshots"), DEFAULT_MAX_SNAPSHOTS)
    current_count = _safe_int(variables.get("snapshot_count"), 0)
    
    if current_count >= max_snapshots:
        if not variables.get("_snapshot_limit_warned"):
            logger.warning("[snapshot] 上限数 (%d回)に達したため以降の取得を停止します", max_snapshots)
            variables["_snapshot_limit_warned"] = True
        return _envelope(False, "SKIPPED_LIMIT_REACHED", f"スナップショット上限数 ({max_snapshots}回) に達したためスキップしました")

    # 2. ページ参照の安全抽出
    page = _extract_page_safely(variables, parameters)
    if page is None:
        return _envelope(False, "SKIPPED", "有効なブラウザページ参照が見つからないためスナップショットをスキップしました")

    variables["snapshot_count"] = current_count + 1

    # 3. 保存先ディレクトリの解決
    scenario_path = variables.get("scenario_path") or ""
    scenario_name = _sanitize_token(os.path.splitext(os.path.basename(scenario_path))[0]) if scenario_path else "scenario"
    log_root = variables.get("log_root_path")
    
    if log_root:
        error_log_dir = os.path.join(log_root, "error_snapshots")
    else:
        base_dir = os.path.dirname(os.path.abspath(scenario_path)) if scenario_path else os.getcwd()
        error_log_dir = os.path.join(base_dir, "logs", "error_snapshots")

    # 4. タイムスタンプと short_id (MCPエラーログ v4.1 と同期)
    ts = variables.get("error_timestamp_str") or time.strftime("%Y%m%d_%H%M%S")
    log_id = str(variables.get("current_error_log_id") or variables.get("pending_error_log_id") or "")
    if not log_id:
        log_id = uuid.uuid4().hex
        variables["pending_error_log_id"] = log_id  # rpa_tool.py がログIDとして採用

    short_id = log_id[-8:]
    base_filename = f"{ts}_{scenario_name}_{short_id}_snap"

    os.makedirs(error_log_dir, exist_ok=True)
    png_path = os.path.abspath(os.path.join(error_log_dir, f"{base_filename}.png"))
    html_path = os.path.abspath(os.path.join(error_log_dir, f"{base_filename}.html"))

    seq = 2
    while os.path.exists(png_path) or os.path.exists(html_path):
        png_path = os.path.abspath(os.path.join(error_log_dir, f"{base_filename}_{seq}.png"))
        html_path = os.path.abspath(os.path.join(error_log_dir, f"{base_filename}_{seq}.html"))
        seq += 1

    # 5. 2つのヘルパーを独立に呼び出し
    png_ok = _take_safe_screenshot(page, png_path)
    dom_ok = _extract_rich_dom_snapshot(page, html_path)

    artifacts = {}
    if png_ok:
        artifacts["screenshot"] = png_path
    if dom_ok:
        artifacts["dom_snapshot"] = html_path

    if not artifacts:
        return _envelope(False, "FAILED", "スクリーンショット・DOMともに取得に失敗しました", error="SNAPSHOT_CAPTURE_FAILED")

    artifacts.update({
        "action_name": action_name,
        "short_id": short_id,
        "timestamp_str": ts,
        "sequence": variables["snapshot_count"],
    })

    # 6. variables への登録
    variables["last_web_snapshot"] = artifacts
    variables.setdefault("error_artifacts", []).append(artifacts)

    if exc is not None:
        try:
            exc._autopilot_snapshot_taken = True
        except Exception:
            pass

    status = "SUCCESS" if (png_ok and dom_ok) else "PARTIAL"
    return _envelope(True, status, f"診断スナップショットを保存しました (PNG: {png_ok}, DOM: {dom_ok})", 
                     data={"screenshot_path": artifacts.get("screenshot"), "dom_path": artifacts.get("dom_snapshot")},
                     artifacts=artifacts)

# --- ▼▼▼ デコレータ: @auto_snapshot_on_error ▼▼▼ ---
def auto_snapshot_on_error(action_func):
    """Webアクション失敗時にスクリーンショットとDOMを自動取得するデコレータ"""
    @functools.wraps(action_func)
    def wrapper(parameters, variables, window, *args, **kwargs):
        action_name = None
        if isinstance(parameters, dict):
            action_name = parameters.get("action")
        action_name = action_name or action_func.__name__

        try:
            result = action_func(parameters, variables, window, *args, **kwargs)
        except Exception as exc:
            # 元の例外を維持したままスナップショットを撮影
            capture_failure_snapshot(variables, parameters, action_name=action_name, exc=exc)
            # 上位(rpa_tool.py のフェイルソフト機構) へ委ねる
            raise

        if isinstance(result, dict) and result.get("ok") is False:
            capture_failure_snapshot(variables, parameters, action_name=action_name)

        return result
    return wrapper
# --------------------------------------------------------------------
# --- ▲▲▲ 診断スナップショット機構 追加ここまで ▲▲▲ ---
# --------------------------------------------------------------------

# ▼▼▼ 【核心】不死身のブラウザセッションクラス ▼▼▼
class SafeBrowserSession:
    """
    エンジンの deepcopy (サンドボックス化) からブラウザを守るための防護クラス。
    辞書のように振る舞いますが、コピーされても中身の実体（通信ソケット）を維持します。
    """
    def __init__(self, data):
        self._data = data  # ここに実体(dict)を隠し持つ

    def __getitem__(self, key):
        # session["page"] のようにアクセスされたら、隠し持った辞書から返す
        # これにより、既存のアクションコードはそのまま動く
        return self._data[key]

    def get(self, key, default=None):
        # .get() メソッドもサポート
        return self._data.get(key, default)

    def __contains__(self, key):
        # "page" in session のような判定をサポート
        return key in self._data

    def __setitem__(self, key, value):
        self._data[key] = value

    def __deepcopy__(self, memo):
        # ★ここが魔法の防壁★
        # copy.deepcopy() された時、中身をコピーせず「自分自身」をそのまま返す。
        # これにより、OSとの接続（ソケット）が切断されるのを防ぐ。
        return self

    def items(self):
        return self._data.items()
# ▲▲▲ ------------------------------------------ ▲▲▲

def _get_locator(page, selector):
    """
    セレクタ文字列を解析し、適切なLocatorオブジェクトを返す。
    'page.'で始まる場合はPlaywrightのAPIとして評価する。
    """
    if isinstance(selector, str) and selector.strip().startswith("page."):
        try:
            return eval(selector, {"page": page})
        except Exception as e:
            raise ValueError(f"Playwrightロケータの評価中にエラーが発生しました: '{selector}'. 詳細: {e}")

    parts = [s.strip() for s in str(selector).split(">>")]
    if len(parts) == 1:
        return page.locator(str(selector))
    
    locator = page.frame_locator(parts[0])
    for i in range(1, len(parts) - 1):
        locator = locator.frame_locator(parts[i])
    return locator.locator(parts[-1])

@auto_snapshot_on_error
def _start_browser(parameters, variables, window):
    """
    新しいWebブラウザを起動し、操作の準備をします。
    - parameters:
        - headless: (任意) `true`にすると、ブラウザを画面表示せずに実行します。
        - profile_name: (任意) `profiles`フォルダ内の指定プロファイルを使用して起動します。
        - device: (任意) `iPhone 13`などPlaywrightが定義するデバイス名を指定します。
        - basic_auth_user: (任意) ベーシック認証（アクセス時のログインポップアップ）を突破するためのユーザー名。
        - basic_auth_pass: (任意) ベーシック認証を突破するためのパスワード。
    戻り値: 後続のWeb操作アクションで使用するブラウザセッションオブジェクト。
    @example_instruction:
        - "「ブラウザを起動する」"
        - "「画面を表示せずに、`iPhone 13`としてブラウザを起動する」"
    """
    # ... (関数の実装は変更なし) ...
    p = sync_playwright().start()
    scale_factor = float(parameters.get("device_scale_factor", 1))
    device_name = parameters.get("device")
    context_options = {}
    if device_name:
        device_config = p.devices.get(device_name, {})
        unsupported_keys = ['default_browser_type']
        for key in unsupported_keys:
            if key in device_config:
                del device_config[key]
        context_options = {**device_config}
    else:
        viewport_param = parameters.get("viewport")
        if isinstance(viewport_param, str):
            viewport = json.loads(viewport_param.replace("'", '"'))
        else:
            viewport = viewport_param
        if viewport: context_options["viewport"] = viewport
    context_options["device_scale_factor"] = scale_factor

    # ★追加1: SSL証明書エラーを無視する設定
    context_options["ignore_https_errors"] = True

    # ▼▼▼ 今回ここを追加・修正 ▼▼▼
    # YAMLから「ベーシック認証専用」のパラメータとして受け取る
    basic_user = parameters.get("basic_auth_user")
    basic_pass = parameters.get("basic_auth_pass")

    # 変数が存在する場合のみコンテキストに設定する
    if basic_user and basic_pass:
        # ※Playwrightに渡す辞書のキーは仕様上 "username" と "password" 固定にする必要があります
        context_options["http_credentials"] = {
            "username": str(basic_user),
            "password": str(basic_pass)
        }
    # ▲▲▲ 追加・修正ここまで ▲▲▲

    launch_options = {"headless": parameters.get("headless", False)}

    # ★追加2: 起動引数に証明書エラー無視を追加
    launch_options["args"] = ["--ignore-certificate-errors"]

    profile_name = parameters.get("profile_name")
    if profile_name:
        user_data_dir = os.path.join("profiles", profile_name)
        context = p.chromium.launch_persistent_context(user_data_dir, channel="chrome", **{**launch_options, **context_options})
        page = context.pages[0] if context.pages else context.new_page()
        #return {"playwright": p, "browser": context, "page": page, "is_persistent": True}
        # ★修正1: プロファイル使用時も SafeBrowserSession で包む
        return SafeBrowserSession({
            "playwright": p, 
            "browser": context, 
            "page": page, 
            "is_persistent": True
        })
    # ★変更: ここに channel="chrome" を追加 (システムChromeを利用)
    browser = p.chromium.launch(channel="chrome", **launch_options)
    context = browser.new_context(**context_options)
    #return {"playwright": p, "browser": browser, "page": context.new_page(), "is_persistent": False}
    # ★修正2: 変数名を関数のローカル変数(p, browser, context, page)に合わせる
    # ▼▼▼ ここを修正：page変数に代入してからリターンに渡す ▼▼▼
    page = context.new_page()
    return SafeBrowserSession({
        "playwright": p,        # playwright ではなく p
        "browser": browser,
        "context": context,
        "page": page,
        "is_persistent": False  # 直接 False でOK
    })

"""
def _close_browser(parameters, variables, window):
    ""
    起動したブラウザを終了します。
    - parameters:
        - browser_ref: (必須) `start_browser`が返したブラウザセッションオブジェクト。
    @example_instruction:
        - "「変数`browser_session`に保存されたブラウザを閉じる」"
    ""
    session = parameters.get("browser_ref")
    session["browser"].close()
    if not session.get("is_persistent", False): session["playwright"].stop()
"""

@auto_snapshot_on_error
def _close_browser(parameters, variables, window):
    """
    起動したブラウザを終了します。（診断機能付き修正版）
    
    起動したブラウザを終了します。
    - parameters:
        - browser_ref: (必須) `start_browser`が返したブラウザセッションオブジェクト。
    @example_instruction:
        - "「変数`browser_session`に保存されたブラウザを閉じる」"
    """
    # {{ browser }} が展開された結果を受け取る
    session = parameters.get("browser_ref")

    # ▼▼▼ 防護壁：変数が None (破壊済み) の場合はログを出して安全に終了 ▼▼▼
    if session is None:
        if window: 
            window["-LOG-"].print("  [WARN] ブラウザ終了スキップ: 変数'browser_ref'が None です。すでに消失しています。")
        return # ここで関数を抜けるので、下の行でエラーになりません
    # ▲▲▲ -------------------------------------------------------- ▲▲▲

    # 既存の処理（session がある場合のみ実行される）
    try:
        if "browser" in session:
            session["browser"].close()
        
        # ★修正: is_persistent の条件を撤廃し、必ず Playwright のバックグラウンドプロセスを停止する
        if "playwright" in session and session["playwright"]:
            session["playwright"].stop()

        #if not session.get("is_persistent", False): 
        #    if "playwright" in session:
        #        session["playwright"].stop()
                
    except Exception as e:
        # 万が一閉じるときにエラーになっても、RPA自体は止めない
        if window: window["-LOG-"].print(f"  [WARN] ブラウザ終了時にエラーが発生しましたが無視します: {e}")

@auto_snapshot_on_error
def _navigate_to(parameters, variables, window):
    """
    指定されたURLにページを移動します。
    - parameters:
        - page_ref: (必須) ブラウザセッションオブジェクト。
        - url: (必須) 移動先のURL。
        - timeout: (任意) タイムアウト判定までの秒数(単位:ミリ秒)[デフォルト:30000]。
    @example_instruction:
        - "「`https://www.google.com/`にアクセスする」"
        - "「変数`target_url`のページに移動する」"
    """
    page = parameters.get("page_ref")["page"]
    page.goto(parameters.get("url"), wait_until="domcontentloaded", timeout=parameters.get("timeout", 30000))

@auto_snapshot_on_error
def _click_element(parameters, variables, window):
    """
    指定された要素をクリックします。
    - parameters:
        - page_ref: (必須) ブラウザセッションオブジェクト。
        - selector: (必須) クリック対象の要素セレクタ。
        - timeout: (任意) タイムアウト判定までの秒数(単位:ミリ秒)[デフォルト:5000]。
    @example_instruction:
        - "「`ログインボタン`をクリックする」"
        - "「`次へ`と書かれたリンクをクリックする」"
    """
    page = parameters.get("page_ref")["page"]
    _get_locator(page, parameters.get("selector")).first.click(timeout=parameters.get("timeout", 5000), force=parameters.get("force", False))

@auto_snapshot_on_error
def _type_text(parameters, variables, window):
    """
    指定された要素に文字列を入力します。
    - parameters:
        - page_ref: (必須) ブラウザセッションオブジェクト。
        - selector: (必須) 入力対象の要素セレクタ。
        - text_to_type: (必須) 入力したい文字列。
    @example_instruction:
        - "「`ユーザーID入力欄`に、変数`user_id`の値を入力する」"
        - "「`検索ボックス`に、`RPAとは`という文字を入力する」"
    """
    page = parameters.get("page_ref")["page"]
    _get_locator(page, parameters.get("selector")).first.fill(str(parameters.get("text_to_type")))

@auto_snapshot_on_error
def _type_text_humanlike(parameters, variables, window):
    """
    指定された要素に、人間のように一文字ずつ文字列を入力します。
    - parameters:
        - page_ref: (必須) ブラウザセッションオブジェクト。
        - selector: (必須) 入力対象の要素セレクタ。
        - text_to_type: (必須) 入力したい文字列。
        - delay: (任意) 各文字の入力間の待機時間（ミリ秒）。
    @example_instruction:
        - "「`パスワード入力欄`に、変数`password`の値を人間のように入力する」"
    """
    page = parameters.get("page_ref")["page"]
    selector = parameters.get("selector")
    text = str(parameters.get("text_to_type"))
    delay = int(parameters.get("delay", 50))
    _get_locator(page, selector).first.press_sequentially(text, delay=delay)

@auto_snapshot_on_error
def _press_key(parameters, variables, window):
    """
    指定要素にキーボードのキーを押す操作をシミュレートします。
    - parameters:
        - page_ref: (必須) ブラウザセッションオブジェクト。
        - selector: (必須) 操作対象の要素セレクタ。
        - key: (必須) 押下するキーの名前(例: `Enter`, `ArrowDown`)。
    @example_instruction:
        - "「`検索ボックス`で`Enter`キーを押す」"
    """
    page = parameters.get("page_ref")["page"]
    _get_locator(page, parameters.get("selector")).first.press(parameters.get("key"))

@auto_snapshot_on_error
def _get_text(parameters, variables, window):
    """
    指定要素から表示テキストを取得します。
    - parameters:
        - page_ref: (必須) ブラウザセッションオブジェクト。
        - selector: (必須) テキストを取得したい要素のセレクタ。
        - timeout: (任意) タイムアウト判定までの秒数(単位:ミリ秒)[デフォルト:5000]。
    戻り値: 取得したテキスト文字列。
    @example_instruction:
        - "「`エラーメッセージ`要素からテキストを取得し、変数`error_message`に保存する」"
    """
    page = parameters.get("page_ref")["page"]
    return _get_locator(page, parameters.get("selector")).first.inner_text(timeout=parameters.get("timeout", 5000))

@auto_snapshot_on_error
def _get_attribute(parameters, variables, window):
    """
    指定要素の特定のHTML属性の値を取得します。
    - parameters:
        - page_ref: (必須) ブラウザセッションオブジェクト。
        - selector: (必須) 属性を取得したい要素のセレクタ。
        - attribute_name: (必須) 取得したい属性の名前(例: `href`)。
        - timeout: (任意) タイムアウト判定までの秒数(単位:ミリ秒)[デフォルト:5000]。
    戻り値: 取得した属性値の文字列。
    @example_instruction:
        - "「`製品リンク`要素の`href`属性を取得し、変数`product_url`に保存する」"
    """
    page = parameters.get("page_ref")["page"]
    return _get_locator(page, parameters.get("selector")).first.get_attribute(
        name=parameters.get("attribute_name"),
        timeout=parameters.get("timeout", 5000)
    )

@auto_snapshot_on_error
def _take_screenshot(parameters, variables, window):
    """
    現在のブラウザ表示内容のスクリーンショットを撮影し保存します。
    - parameters:
        - page_ref: (必須) ブラウザセッションオブジェクト。
        - filepath: (必須) 保存する画像ファイルのパス。
        - full_page: (任意) `true`にするとページ全体を撮影します。
    @example_instruction:
        - "「`output/result.png`という名前でスクリーンショットを撮る」"
        - "「変数`filepath`のパスに、ページ全体のスクリーンショットを保存する」"
    """
    page = parameters.get("page_ref")["page"]
    filepath = parameters.get("filepath")
    if dir_name := os.path.dirname(filepath): os.makedirs(dir_name, exist_ok=True)
    page.screenshot(path=filepath, full_page=parameters.get("full_page", False))

@auto_snapshot_on_error
def _scroll_page(parameters, variables, window):
    """
    ページを指定された方向に段階的にスクロールします。
    - parameters:
        - page_ref: (必須) ブラウザセッションオブジェクト。
        - direction: (任意) スクロール方向 (`top` or `bottom`)。
    @example_instruction:
        - "「ページの一番下までスクロールする」"
    """
    page = parameters.get("page_ref")["page"]
    args = {
        "direction": parameters.get("direction", "bottom"),
        "stepRatio": float(parameters.get("step_ratio", 0.5)),
        "delayMs": int(parameters.get("delay_ms", 300))
    }
    js_code = """
    async args => {
        const { direction, stepRatio, delayMs } = args;
        const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
        
        // document.body が描画されるまで最大5秒待機（遷移直後の null 対策）
        let retry = 0;
        while (!document.body && retry < 50) {
            await delay(100);
            retry++;
        }
        
        const getScrollHeight = () => {
            return Math.max(
                document.body ? document.body.scrollHeight : 0,
                document.documentElement ? document.documentElement.scrollHeight : 0
            );
        };

        const vh = window.innerHeight;
        if (direction === 'bottom') {
            let pageHeight = getScrollHeight();
            let cs = 0;
            while (cs < pageHeight) {
                window.scrollBy(0, vh * stepRatio);
                cs += vh * stepRatio;
                await delay(delayMs);
                // 遅延ロードでページが伸びた場合にも対応
                pageHeight = getScrollHeight();
            }
            window.scrollTo(0, getScrollHeight());
        } else if (direction === 'top') {
            let cs = window.scrollY;
            while (cs > 0) {
                window.scrollBy(0, -vh * stepRatio);
                cs -= vh * stepRatio;
                await delay(delayMs);
            }
            window.scrollTo(0, 0);
        }
    }
    """
    page.evaluate(js_code, args)
    time.sleep(1.5)

@auto_snapshot_on_error
def _wait(parameters, variables, window):
    """
    指定された秒数だけ、処理を一時停止します。
    - parameters:
        - seconds: (必須) 待機する秒数。
    @example_instruction:
        - "「3秒間待機する」"
    """
    time.sleep(float(parameters.get("seconds", 1)))

@auto_snapshot_on_error
def _wait_for_load_state(parameters, variables, window):
    """
    ページの読み込み状態が特定になるまで待機します。
    タイムアウトした場合はシステム例外を発生させず、Falseを返します。
    - parameters:
        - page_ref: (必須) ブラウザセッションオブジェクト。
        - state: (任意) 待機状態 (`load`, `domcontentloaded`, `networkidle`など)。
        - timeout: (任意) タイムアウト判定までの秒数(単位:ミリ秒)[デフォルト:30000]。
    戻り値: 完了すれば `True`、タイムアウトすれば `False` を返します。
    @example_instruction:
        - "「ページの読み込みが完了するまで待機する」"
    """
    page = parameters.get("page_ref")["page"]
    timeout = float(parameters.get("timeout", 30000))
    state = parameters.get("state", "networkidle")
    try:
        page.wait_for_load_state(state=state, timeout=timeout)
        return True
    except PlaywrightTimeoutError:
        return False

@auto_snapshot_on_error
def _wait_for_element_visible(parameters, variables, window):
    """
    指定された要素が画面に表示されるまで待機します。
    タイムアウトした場合はシステム例外を発生させず、Falseを返します。
    - parameters:
        - page_ref: (必須) ブラウザセッションオブジェクト。
        - selector: (必須) 待機対象の要素セレクタ。
        - timeout: (任意) タイムアウト判定までの秒数(単位:ミリ秒)[デフォルト:10000]。
    戻り値: 表示されれば `True`、タイムアウトすれば `False` を返します。
    @example_instruction:
        - "「`ログイン完了メッセージ`が表示されるまで待機する」"
    """
    page = parameters.get("page_ref")["page"]
    timeout = float(parameters.get("timeout", 10000))
    
    try:
        # 指定時間、要素が visible になるまで（iframeのロード等も含め）待機する
        _get_locator(page, parameters.get("selector")).first.wait_for(state='visible', timeout=timeout)
        return True  # 無事に見つかった場合は True を返す
        
    except PlaywrightTimeoutError:
        # タイムアウトした場合はクラッシュさせず、False を返す
        return False

@auto_snapshot_on_error    
def _check_element(parameters, variables, window):
    """
    チェックボックスやラジオボタンにチェックを入れます。
    - parameters:
        - page_ref: (必須) ブラウザセッションオブジェクト。
        - selector: (必須) チェック対象の要素セレクタ。
    @example_instruction:
        - "「`利用規約に同意する`チェックボックスにチェックを入れる」"
    """
    page = parameters.get("page_ref")["page"]
    _get_locator(page, parameters.get("selector")).first.check()

@auto_snapshot_on_error
def _select_option(parameters, variables, window):
    """
    ドロップダウンリストから特定の選択肢を選びます。
    - parameters:
        - page_ref: (必須) ブラウザセッションオブジェクト。
        - selector: (必須) ドロップダウンリストのセレクタ。
        - value: (任意) 選択したいoptionタグのvalue属性値。
        - label: (任意) 選択したいoptionタグの表示テキスト（表示名）。
        - timeout: (任意) 選択完了までの待機時間（ミリ秒）[デフォルト: 30000]。
    @example_instruction:
        - "「`都道府県ドロップダウン`から`13`（東京都）をvalueで選択する」"
        - "「`部門ドロップダウン`から`366:Ｓｈｕｃａ Ｌ`をlabelで選択する」"
    """
    page = parameters.get("page_ref")["page"]
    locator = _get_locator(page, parameters.get("selector")).first
    timeout = float(parameters.get("timeout", 30000))

    # 1. label パラメータが明示されている場合
    if "label" in parameters and parameters.get("label") is not None:
        return locator.select_option(label=str(parameters.get("label")), timeout=timeout)

    # 2. value パラメータが明示されている場合
    if "value" in parameters and parameters.get("value") is not None:
        target_val = str(parameters.get("value"))
        try:
            return locator.select_option(value=target_val, timeout=timeout)
        except Exception:
            # value一致で見つからなかった場合、表示名(label)として再試行する安全策
            return locator.select_option(label=target_val, timeout=timeout)

    raise ValueError("select_option には 'value' または 'label' パラメータのいずれかを指定してください。")

@auto_snapshot_on_error
def _element_exists(parameters, variables, window):
    """
    指定セレクタに一致する要素が1つ以上存在するか確認します。
    - parameters:
        - page_ref: (必須) ブラウザセッションオブジェクト。
        - selector: (必須) 存在を確認したい要素のセレクタ。
    戻り値: 要素が存在すれば`True`、なければ`False`を返します。
    @example_instruction:
        - "「`エラー表示`要素が存在するか確認し、結果を変数`has_error`に保存する」"
    """
    page = parameters.get("page_ref")["page"]
    return _get_locator(page, parameters.get("selector")).count() > 0

@auto_snapshot_on_error
def _is_element_visible(parameters, variables, window):
    """
    指定要素が画面上で表示されているか確認します。
    - parameters:
        - page_ref: (必須) ブラウザセッションオブジェクト。
        - selector: (必須) 確認したい要素のセレクタ。
    戻り値: 表示されていれば`True`、なければ`False`を返します。
    @example_instruction:
        - "「`ログアウトボタン`が表示されているか確認し、結果を変数`is_logged_in`に保存する」"
    """
    page = parameters.get("page_ref")["page"]
    locator = _get_locator(page, parameters.get("selector"))
    return locator.count() > 0 and locator.first.is_visible()

@auto_snapshot_on_error
def _execute_script(parameters, variables, window):
    """
    ブラウザ上でJavaScriptコードを実行します。
    YAMLで 'args' が指定されている場合、JavaScript側でも変数 args として利用可能です。
    """
    page = parameters.get("page_ref")["page"]
    script = parameters.get("script")
    
    # ★追加: 引数を受け取る処理
    args = parameters.get("args")
    
    # ★変更: スクリプトを「関数」として包んで実行する
    # これにより "return" が使えるようになり、"args" も渡せるようになります。
    if args is not None:
        # 引数がある場合: args => { script } の形で実行し、第二引数にargsを渡す
        return page.evaluate(f"args => {{ {script} }}", args)
    else:
        # 引数がない場合: () => { script } の形で実行
        return page.evaluate(f"() => {{ {script} }}")

@auto_snapshot_on_error    
def _tap_element(parameters, variables, window):
    """
    要素に対してタッチ操作の「タップ」を実行します。
    - parameters:
        - page_ref: (必須) ブラウザセッションオブジェクト。
        - selector: (必須) タップ対象の要素セレクタ。
        - timeout: (任意) タイムアウト判定までの秒数(単位:ミリ秒)[デフォルト:5000]。
    @example_instruction:
        - "「`メニューボタン`をタップする」"
    """
    page = parameters.get("page_ref")["page"]
    _get_locator(page, parameters.get("selector")).first.tap(timeout=parameters.get("timeout", 5000))

@auto_snapshot_on_error
def _hover_element(parameters, variables, window):
    """
    指定された要素の上にマウスカーソルを移動させます（ホバー）。
    - parameters:
        - page_ref: (必須) ブラウザセッションオブジェクト。
        - selector: (必須) ホバー対象の要素セレクタ。
        - timeout: (任意) タイムアウト判定までの秒数(単位:ミリ秒)[デフォルト:5000]。
    @example_instruction:
        - "「`製品カテゴリ`メニューにマウスカーソルを合わせる」"
    """
    page = parameters.get("page_ref")["page"]
    _get_locator(page, parameters.get("selector")).first.hover(timeout=parameters.get("timeout", 5000))

@auto_snapshot_on_error
def _set_viewport_size(parameters, variables, window):
    """
    ブラウザの表示領域のサイズを動的に変更します。
    - parameters:
        - page_ref: (必須) ブラウザセッションオブジェクト。
        - size: (必須) `{"width": 1280, "height": 720}` の形式で指定。
    @example_instruction:
        - "「画面サイズを幅`1920`、高さ`1080`に変更する」"
    """
    page = parameters.get("page_ref")["page"]
    size_param = parameters.get("size")
    if isinstance(size_param, str): size = json.loads(size_param.replace("'", '"'))
    else: size = size_param
    page.set_viewport_size(size)
    time.sleep(1)

@auto_snapshot_on_error
def _wait_for_element_detached(parameters, variables, window):
    """
    指定された要素がページから削除されるまで待機します。
    タイムアウトした場合はシステム例外を発生させず、Falseを返します。
    - parameters:
        - page_ref: (必須) ブラウザセッションオブジェクト。
        - selector: (必須) 待機対象の要素セレクタ。
        - timeout: (任意) タイムアウト判定までの秒数(単位:ミリ秒)[デフォルト:5000]。
    戻り値: 削除されれば `True`、消えずにタイムアウトすれば `False` を返します。
    @example_instruction:
        - "「`ローディング画面`が消えるまで待機する」"
    """
    page = parameters.get("page_ref")["page"]
    timeout = float(parameters.get("timeout", 5000))
    try:
        _get_locator(page, parameters.get("selector")).first.wait_for(state='detached', timeout=timeout)
        return True
    except PlaywrightTimeoutError:
        return False

@auto_snapshot_on_error
def _wait_for_element_attached(parameters, variables, window):
    """
    指定された要素がDOMツリーに追加されるまで待機します。
    タイムアウトした場合はシステム例外を発生させず、Falseを返します。
    - parameters:
        - page_ref: (必須) ブラウザセッションオブジェクト。
        - selector: (必須) 待機対象の要素セレクタ。
        - timeout: (任意) タイムアウト判定までの秒数(単位:ミリ秒)[デフォルト:10000]。
    戻り値: 追加されれば `True`、タイムアウトすれば `False` を返します。
    @example_instruction:
        - "「`検索結果リスト`がDOMに追加されるまで待機する」"
    """
    page = parameters.get("page_ref")["page"]
    timeout = float(parameters.get("timeout", 10000))
    try:
        _get_locator(page, parameters.get("selector")).first.wait_for(state='attached', timeout=timeout)
        return True
    except PlaywrightTimeoutError:
        return False

@auto_snapshot_on_error
def _get_title(parameters, variables, window):
    """
    現在のページのタイトルを取得します。
    - parameters:
        - page_ref: (必須) ブラウザセッションオブジェクト。
    戻り値: ページのタイトル文字列。
    @example_instruction:
        - "「現在のページのタイトルを取得し、変数`page_title`に保存する」"
    """
    page = parameters.get("page_ref")["page"]
    try:
        page.wait_for_load_state('domcontentloaded', timeout=15000)
    except PlaywrightTimeoutError:
        print('警告: ページの読み込み待機がタイムアウトしましたが、タイトル取得を試みます。')
    return page.title()

@auto_snapshot_on_error
def _get_current_url(parameters, variables, window):
    """
    現在のページのURLを取得します。
    - parameters:
        - page_ref: (必須) ブラウザセッションオブジェクト。
    戻り値: 現在のページのURL文字列。
    @example_instruction:
        - "「現在のページのURLを取得し、変数`current_url`に保存する」"
    """
    page = parameters.get("page_ref")["page"]
    return page.url

@auto_snapshot_on_error
def _text_matches(parameters, variables, window):
    """
    指定要素のテキストが、期待した文字列と一致するか確認します。
    対象要素が存在しない場合のタイムアウト時は、システム例外を発生させず、Falseを返します。
    - parameters:
        - page_ref: (必須) ブラウザセッションオブジェクト。
        - selector: (必須) テキストを比較したい要素のセレクタ。
        - expected_text: (必須) 比較対象の文字列。
    戻り値: テキストが一致すれば `True`、要素がない、または一致しなければ `False` を返します。
    @example_instruction:
        - "「`ステータス表示`要素のテキストが`完了`と一致するか確認する」"
    """
    page = parameters.get("page_ref")["page"]
    expected = str(parameters.get("expected_text"))
    try:
        actual = _get_locator(page, parameters.get("selector")).first.text_content(timeout=3000)
        return actual is not None and actual.strip() == expected
    except PlaywrightTimeoutError:
        return False

@auto_snapshot_on_error
def _attribute_equals(parameters, variables, window):
    """
    指定要素の属性値が、期待した値と一致するか確認します。
    対象要素が存在しない場合のタイムアウト時は、システム例外を発生させず、Falseを返します。
    - parameters:
        - page_ref: (必須) ブラウザセッションオブジェクト。
        - selector: (必須) 属性を比較したい要素のセレクタ。
        - attribute_name: (必須) 取得したい属性の名前(例: `class`)。
        - expected_value: (必須) 比較対象の値。
    戻り値: 属性値が一致すれば `True`、要素がない、または一致しなければ `False` を返します。
    @example_instruction:
        - "「`カートボタン`要素の`class`属性が`disabled`と一致するか確認する」"
    """
    page = parameters.get("page_ref")["page"]
    expected = str(parameters.get("expected_value"))
    try:
        actual = _get_locator(page, parameters.get("selector")).first.get_attribute(parameters.get("attribute_name"), timeout=3000)
        return actual is not None and actual == expected
    except PlaywrightTimeoutError:
        return False

@auto_snapshot_on_error
def _is_checked(parameters, variables, window):
    """
    指定要素（チェックボックスなど）がチェックされているか確認します。
    対象要素が存在しない場合のタイムアウト時は、システム例外を発生させず、Falseを返します。
    - parameters:
        - page_ref: (必須) ブラウザセッションオブジェクト。
        - selector: (必須) 確認したい要素のセレクタ。
    戻り値: チェックされていれば `True`、要素がない、または未チェックなら `False` を返します。
    @example_instruction:
        - "「`メルマガ登録`チェックボックスがチェックされているか確認する」"
    """
    page = parameters.get("page_ref")["page"]
    try:
        return _get_locator(page, parameters.get("selector")).first.is_checked(timeout=3000)
    except PlaywrightTimeoutError:
        return False

# --- ▼▼▼ 新規追加: クリックしてダウンロード ▼▼▼ ---
@auto_snapshot_on_error
def _click_and_download(parameters, variables, window):
    """
    指定要素をクリックし、発生したダウンロードイベントを捕捉して保存します。
    タイムアウトを指定することで、生成に時間がかかるファイルのダウンロード開始を待機できます。
    - parameters:
        - page_ref: (必須) ブラウザセッションオブジェクト。
        - selector: (必須) クリックするダウンロードボタンのセレクタ。
        - save_path: (必須) ファイルの保存先パス（ファイル名含む）。
        - timeout: (任意) ダウンロード開始までの待機時間（ミリ秒）。デフォルトは30000(30秒)。
    戻り値: 保存されたファイルのパス。
    @example_instruction:
        - "「`CSVダウンロード`ボタンをクリックして、`C:/downloads/data.csv`に保存する」"
        - "「`帳票出力`ボタンをクリックし、`report.pdf`として保存する（タイムアウト: 300000）」"
    """
    page = parameters.get("page_ref")["page"]
    selector = parameters.get("selector")
    save_path = parameters.get("save_path")
    # YAMLからtimeoutを取得 (デフォルト30000ms)
    timeout = float(parameters.get("timeout", 30000))
    
    # 保存先ディレクトリが存在しない場合は作成
    if os.path.dirname(save_path):
        os.makedirs(os.path.dirname(save_path), exist_ok=True)

    # ダウンロードイベントを待ち受けながらクリックを実行
    try:
        # expect_downloadにtimeoutを渡すことで、イベント発生を待機
        with page.expect_download(timeout=timeout) as download_info:
            # クリック自体も、要素が表示されるまで指定時間待機する
            _get_locator(page, selector).first.click(timeout=timeout)
            
        download = download_info.value
        download.save_as(save_path)
        return save_path

    except PlaywrightTimeoutError:
        raise TimeoutError(f"ダウンロードの開始を {timeout}ms 待機しましたが、タイムアウトしました。")
    except Exception as e:
        raise RuntimeError(f"ダウンロード処理中にエラーが発生しました: {e}")

# --- ▼▼▼ 新規追加: ファイルアップロード (将来用) ▼▼▼ ---
@auto_snapshot_on_error
def _upload_file(parameters, variables, window):
    """
    input[type='file']要素に対してファイルをアップロードします。
    OSのダイアログ操作は不要で、バックグラウンドで処理されます。
    - parameters:
        - page_ref: (必須) ブラウザセッションオブジェクト。
        - selector: (必須) アップロード要素（inputタグ）のセレクタ。
        - filepaths: (必須) アップロードするファイルのパス（文字列またはリスト）。
    @example_instruction:
        - "「`ファイル選択`ボタンに、変数`upload_csv_path`のファイルをセットする」"
    """
    page = parameters.get("page_ref")["page"]
    selector = parameters.get("selector")
    filepaths = parameters.get("filepaths")
    if not filepaths: raise ValueError("filepaths is required")
    _get_locator(page, selector).first.set_input_files(filepaths)

# --- ▼▼▼ 新規追加: ダイアログ自動承諾 (将来用) ▼▼▼ ---
@auto_snapshot_on_error
def _handle_next_dialog(parameters, variables, window):
    """
    次に表示されるダイアログ（Alert/Confirm）を自動的に承諾(OK)または拒否(Cancel)するよう予約します。
    このステップは、ダイアログが表示される操作の *直前* に実行してください。
    - parameters:
        - page_ref: (必須) ブラウザセッションオブジェクト。
        - action: (任意) `accept` (OK) または `dismiss` (Cancel)。デフォルトは `accept`。
    @example_instruction:
        - "「次に表示される確認ダイアログを自動的にOKするよう設定する」"
        - "「次の確認メッセージをキャンセルする」"
    """
    page = parameters.get("page_ref")["page"]
    action = parameters.get("action", "accept")
    def handle_dialog(dialog):
        if action == "accept": dialog.accept()
        else: dialog.dismiss()
    page.once("dialog", handle_dialog)

@auto_snapshot_on_error
def _plugin_close_window(parameters, variables, window):
    """
    対象のウィンドウ(タブ・ポップアップ)をブラウザ機能で安全に閉じます。
    画面内のUI要素には依存せず、Playwrightの標準機能を用いて直接クローズします。
    - parameters:
        - page_ref: (必須) 対象となるPlaywrightのPage/ブラウザセッションオブジェクト。
    戻り値: クローズ処理が正常に実行されれば `True`、例外が発生した場合は `False` を返します。
    @example_instruction:
        - "「`ポップアップ画面`ウィンドウを安全に閉じる」"
    """
    try:
        # 他のWebプラグインアクションと同様に、parametersからページオブジェクトを取得
        page = parameters.get("page_ref")["page"]
        
        if page and not page.is_closed():
            page.close()
            # windowはロガーなので、こちらを使ってログを出力します
            if window:
                window.print("  [INFO] ウィンドウ（タブ）を正常に閉じました。")
            return True
        else:
            if window:
                window.print("  [INFO] ウィンドウは既に閉じられているか、存在しません。")
            return False
            
    except Exception as e:
        if window:
            window.print(f"  [ERROR] ウィンドウのクローズ処理中に例外が発生しました: {e}")
        return False

@auto_snapshot_on_error
def _click_and_wait_for_popup(parameters, variables, window):
    """
    指定要素をクリックし、新しく開いた別ウィンドウ（タブやポップアップ）を捕捉します。
    捕捉した新しい画面は、システムで安全に扱える独立したブラウザセッションオブジェクトとして返却されます。
    
    【アーキテクチャガイド：ブラウザオブジェクトの切り替えとパイプライン処理】
    このアクションの最大の目的は、複数ウィンドウをまたぐ処理をPythonコード(L1)に頼らず、
    YAML(L3)だけで直列のパイプラインとして美しく記述することです。
    
    [実装パターン(一例)]
    1. 本アクションで親画面(browser)の要素をクリックし、戻り値(new_popup_browser)を受け取る。
    2. 以降のステップの `page_ref` に `new_popup_browser` を指定することで、
       ロボットの操作視点（フォーカス）を親画面からポップアップへ完全に切り替えて要素を操作する。
    3. 操作が完了したら、`plugin_close_window` アクションに `new_popup_browser` を渡して
       確実にタブを破棄し、メモリリークを防ぐ。
    4. 親画面の操作を再開したい場合は、単に後続ステップの `page_ref` に
       元の親画面の変数（`{{ browser }}`）を再び指定するだけでよい（専用の切り替えアクションは不要）。
       
    - parameters:
        - page_ref: (必須) クリック操作を行う元のブラウザセッションオブジェクト。
        - selector: (必須) クリック対象（別窓を開くトリガーとなるリンクやボタン）のセレクタ。
        - timeout: (任意) ポップアップが開くまでの待機時間（ミリ秒）。デフォルトは10000(10秒)。
    戻り値: 新しく開いた画面（ポップアップ）のセッションオブジェクト。
    
    @example_instruction:
        - "「`詳細リンク`をクリックして、新しく開いた画面を変数`popup_browser`に保存する」"
        - "「親画面の変数`browser`を使って`[別窓で開く]`ボタンをクリックし、戻り値を`new_window`に格納する。以降のステップでは`page_ref`に`new_window`を指定してポップアップ内を操作し、最後に閉じる」"
    """
    page = parameters.get("page_ref")["page"]
    selector = parameters.get("selector")
    timeout = float(parameters.get("timeout", 10000))

    try:
        # 新しいウィンドウ（ポップアップ）が開くイベントを待ち受けながら、要素をクリック
        with page.expect_popup(timeout=timeout) as popup_info:
            _get_locator(page, selector).first.click(timeout=timeout)
            
        # 開いた新しい画面を取得
        popup_page = popup_info.value
        popup_page.wait_for_load_state()

        # 親セッションから browser, context, playwright などの接続基盤情報をそのまま引き継ぐ
        parent_session = parameters.get("page_ref")
        parent_data = getattr(parent_session, "_data", parent_session)

        new_data = dict(parent_data) if isinstance(parent_data, dict) else {}
        new_data["page"] = popup_page  # page のみ新しいタブに差し替え

        SafeSessionClass = type(parent_session)
        return SafeSessionClass(new_data)

    except PlaywrightTimeoutError:
        raise TimeoutError(f"要素 '{selector}' をクリック後、新しいウィンドウが開くのを {timeout}ms 待機しましたがタイムアウトしました。")
    except Exception as e:
        raise RuntimeError(f"ポップアップ画面の捕捉中にエラーが発生しました: {e}")

# web_plugin.py

@auto_snapshot_on_error
def _run_custom_web_logic(parameters, variables, window):
    import sys
    import importlib.util
    from pathlib import Path

    # --- [1] 脱衣：カスタムロジックが期待する「生辞書」をセット ---
    # SafeBrowserSession オブジェクトを一時的に退避し、中身の _data をセットする
    
    # 1. variables['browser'] の処理
    orig_browser = variables.get("browser")
    if hasattr(orig_browser, "_data"):
        variables["browser"] = orig_browser._data
        
    # 2. parameters['page_ref'] の処理（サブシナリオ用）
    orig_page_ref = parameters.get("page_ref")
    if hasattr(orig_page_ref, "_data"):
        parameters["page_ref"] = orig_page_ref._data

    # 3. parameters['browser_ref'] の処理（一応念のため）
    orig_browser_ref = parameters.get("browser_ref")
    if hasattr(orig_browser_ref, "_data"):
        parameters["browser_ref"] = orig_browser_ref._data

    try:
        logic_name = parameters.get("logic_name")
        target_path = variables.get('__loaded_scenario_path__') or variables.get('scenario_path')
        py_path = Path(target_path).with_suffix('.py')

        if "dynamic_web_custom" in sys.modules:
            del sys.modules["dynamic_web_custom"]

        spec = importlib.util.spec_from_file_location("dynamic_web_custom", py_path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        logic_func = getattr(module, logic_name)

        try:
            # 実行：この瞬間、variables['browser'] 等は「生辞書」なので成功する
            result = logic_func(parameters, variables, window)
            
            # ★追加: 業務エラー(ok: False)で返ってきた場合、関数コードを抽出してEnvelopeに付与
            if isinstance(result, dict) and result.get("ok") is False:
                try:
                    import inspect
                    result["failedActionCode"] = inspect.getsource(logic_func)
                except Exception:
                    pass
            return result
            
        except Exception as e:
            # ★追加: カスタムWebロジック内で未捕捉の例外が起きた場合の防衛とコード取得
            failed_code = ""
            try:
                import inspect
                failed_code = inspect.getsource(logic_func)
            except Exception:
                pass
            
            error_msg = f"Webカスタムロジック '{logic_name}' の実行中に例外が発生しました: {e}"
            return {
                "ok": False,
                "status": "CUSTOM_WEB_LOGIC_ERROR",
                "message": error_msg,
                "data": {},
                "error": error_msg,
                "artifacts": {},
                "failedActionCode": failed_code # ★取得したソースコードを格納
            }

    finally:
        # --- [2] 着衣：サンドボックス破壊を防ぐため、必ず防護服に戻す ---
        if orig_browser:
            variables["browser"] = orig_browser
        if orig_page_ref:
            parameters["page_ref"] = orig_page_ref
        if orig_browser_ref:
            parameters["browser_ref"] = orig_browser_ref

def register_actions():
    return {
        "start_browser": _start_browser, "close_browser": _close_browser, "navigate_to": _navigate_to,
        "wait": _wait, "wait_for_load_state": _wait_for_load_state, "wait_for_element_detached": _wait_for_element_detached,
        "wait_for_element_visible": _wait_for_element_visible, "wait_for_element_attached": _wait_for_element_attached,
        "click_element": _click_element, "type_text": _type_text, "press_key": _press_key,
        "check_element": _check_element, "select_option": _select_option, "scroll_page": _scroll_page,
        "set_viewport_size": _set_viewport_size, "tap_element": _tap_element, "hover_element": _hover_element,
        "get_text": _get_text, "get_attribute": _get_attribute, "get_title": _get_title, "get_current_url": _get_current_url,
        "element_exists": _element_exists, "is_element_visible": _is_element_visible, "text_matches": _text_matches,
        "attribute_equals": _attribute_equals, "is_checked": _is_checked,
        "execute_script": _execute_script, "take_screenshot": _take_screenshot,
        "type_text_humanlike": _type_text_humanlike,

        # 追加機能の登録
        "click_and_download": _click_and_download,
        "upload_file": _upload_file,
        "handle_next_dialog": _handle_next_dialog,
        "run_custom_web_logic": _run_custom_web_logic,   
        "plugin_close_window":_plugin_close_window,             # ← これを追加  
        "click_and_wait_for_popup":_click_and_wait_for_popup   # ← これを追加  
    }