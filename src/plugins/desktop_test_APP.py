import time
import os
import pyperclip
from datetime import datetime
from dateutil.relativedelta import relativedelta  # pip install python-dateutil が必要です
from pywinauto.application import Application
from pywinauto import Desktop
from pywinauto import keyboard

# ==========================================
# 実行モードの設定
# ==========================================
MODE = "TEST"  # 開発時は "TEST"、本番でゼロから起動する時は "PROD" に変更
# 本番モード(PROD)で起動するアプリのパス（本番運用時に書き換えてください）
APP_PATH = r"C:\Users\H214861\AppData\Roaming\NURIHIKO\NuriStart\NuriStart.exe"

def test_menu_navigation():
    try:
        # 1. アプリに接続
        #try:
        #    # すでに開いている「本部メニュー」のウィンドウを探して、そのプロセスに紐付ける
        #    app = Application(backend="uia").connect(title_re="本部メニュー.*")
        #    print("ウィンドウタイトルから接続に成功しました。")
        #except Exception as e:
        #    print(f"接続失敗: {e}")
        #    return
        
        # --------------------------------------------------
        # 1. アプリへの接続（モード分岐）
        # --------------------------------------------------
        if MODE == "PROD":
            print("【本番モード】アプリケーションを新規起動します...")
            app = Application(backend="uia").start(APP_PATH)
            time.sleep(10.0) # 起動完了まで待機
            
        elif MODE == "TEST":
            print("【テストモード】起動済みのアプリケーションに接続します...")
            # ウィンドウ自体のタイトルである「本部メニュー」で接続します
            app = Application(backend="uia").connect(title_re="本部メニュー.*")
            print("ウィンドウタイトルから接続に成功しました。")
            
        else:
            print("エラー: MODEの設定が間違っています。")
            return

        # 本部メニューウィンドウを特定
        win1 = Desktop(backend="uia").window(title_re=r"本部メニュー.*")
        
        # 【重要】ウィンドウが操作を受け付けられる状態になるまで待つ
        win1.wait('ready', timeout=20)
        win1.set_focus()

        # --- 階層を順番にたどる ---
        
        # ステップA: 「営業第２用メニュー」
        print("営業第２用メニューを検索中...")
        menu_top = win1.child_window(control_type="TreeItem", title="営業第２用メニュー")
        
        # 要素が存在するまで最大20秒待機する処理を追加
        if menu_top.exists(timeout=20):
            print("営業第２用メニューを発見。ダブルクリックで展開します...")
            menu_top.double_click_input() 
            time.sleep(2.0) # 展開アニメーション待ち
        else:
            print("エラー: 『営業第２用メニュー』が制限時間内に見つかりませんでした。")
            return

        # ステップB: 「商品管理」
        print("商品管理を検索中...")
        menu_sub = win1.child_window(control_type="TreeItem", title_re=".*商品管理.*")
        
        if menu_sub.exists(timeout=15):
            menu_sub.double_click_input()
            print("商品管理をダブルクリックしました。")
            time.sleep(1.5)
        else:
            print("エラー: 『商品管理』が見つかりません。")
            return

        # ステップC: 「アイテムマスタ一覧」
        print("アイテムマスタ一覧を検索中...")
        # 以前のログに基づき「ー」なしの「アイテムマスタ一覧」で指定
        target_item = win1.child_window(control_type="TreeItem", title_re=".*アイテムマスタ.*")
        
        if target_item.exists(timeout=15):
            target_item.set_focus()
            target_item.double_click_input()
            print("「アイテムマスタ一覧」のダブルクリックに成功しました！")
        else:
            print("エラー: 『アイテムマスタ一覧』が見つかりません。")
            return

        # --- ウィンドウ2の捕捉と長時間待機 ---
        # 画面が非常に重いため、timeoutを900秒（15分）に設定
        win2 = Desktop(backend="uia").window(title_re=".*アイテムマスタ.*")
        print("ウィンドウ2の表示を待機中...（最大15分間監視します）")

        try:
            win2.wait('ready', timeout=900)
            win2.set_focus()
            print("ウィンドウ2を確認しました。操作を開始します。")

        except Exception as e:
            print(f"待機制限時間を過ぎましたが、画面が表示されませんでした。エラー: {e}")
            return

        # --- ウィンドウ2（アイテムマスタ一覧）の操作セクション ---
        try:
            win2.set_focus()

            # 1. 事業部入力欄への入力 (AutoID: 1001)
            print("事業部入力欄を操作中...")
            edit_field = win2.child_window(auto_id="1001", control_type="Edit", title="事業部")
            
            if edit_field.exists(timeout=20):
                edit_field.click_input() 
                
                # 「3」を入力
                edit_field.type_keys("3", with_spaces=True) 
                # 1回目のEnterで検索実行
                edit_field.type_keys("{ENTER}") 
                print("事業部欄に『3』を入力してEnter（検索）を押しました。")
                
                # リストが表示されるまで少し待つ
                time.sleep(2.0) 

                # 2. 再度Enterで確定させる
                print("再度Enterを押して確定を試みます...")
                edit_field.type_keys("{ENTER}") 
                print("確定操作（Enter）を送信しました。")
            else:
                print("エラー: 事業部入力欄が見つかりません。")
                return
            
            # --- 3.5 登録日のチェックボックスをONを解除 ---
            print("登録日のチェックボックス(CheckBox1)を解除中...")
            
            # 登録日のチェックボックスは、画面上部の基本エリアにあるため
            # 全体の中で最初に見つかる found_index=0 である可能性が高いです。
            chk_reg_date = win2.child_window(
                auto_id="CheckBox1", 
                control_type="CheckBox", 
                found_index=0
            )
            
            if chk_reg_date.exists(timeout=10):
                # get_toggle_state() が 1（ON）の場合のみクリックして解除する
                if chk_reg_date.get_toggle_state() == 1:
                    chk_reg_date.click_input()
                    print("登録日のチェックを外しました。")
                else:
                    print("登録日はすでにチェックが外れています。")
                time.sleep(0.5)
            else:
                print("警告: 登録日のチェックボックスが見つかりませんでした。")

            # --- 追加操作: 詳細(F9)チェックボックス ---
            time.sleep(2.0) 
            print("詳細(F9)チェックボックスを操作中...")
            chk_detail = win2.child_window(auto_id="chkDetail", control_type="CheckBox")
                
            if chk_detail.exists(timeout=20):
                chk_detail.click_input()
                print("詳細(F9)をクリックしました。")
                # 詳細エリアが「パッと」開くのを待つための重要な待機
                time.sleep(2.0) 
            else:
                print("エラー: 詳細(F9)が見つかりません。")
                return

            # --- 4. 初回投入日のチェックボックスをON ---
            print("初回投入日のチェックボックス（CheckBox1）を検索中...")
            
            # 【修正点】全3つの要素(0, 1, 2)のうち、真ん中である 1 を指定します。
            chk_first_date = win2.child_window(
                auto_id="CheckBox1", 
                control_type="CheckBox", 
                found_index=1
            )
            
            if chk_first_date.exists(timeout=20):
                if chk_first_date.get_toggle_state() == 0:
                    chk_first_date.click_input()
                    print("初回投入日にチェックを入れました。")
                time.sleep(1.0)
            else:
                print("エラー: 初回投入日のチェックボックスが見つかりません。")
                return

            # --- 5. 日付の調整（開始日：1年前 / 終了日：今日） ---
            print("日付の範囲を調整中...")
            
            # 1年前の日付要素を 年・月・日 に分解
            target_date = datetime.now() - relativedelta(years=1)
            yyyy = target_date.strftime("%Y")
            mm = target_date.strftime("%m")
            dd = target_date.strftime("%d")
            
            # 打ち込むキー（左矢印は不要になります）
            keys_to_send = f"{yyyy}{{RIGHT}}{mm}{{RIGHT}}{dd}"
            
            # 今日の日付（終了日用）
            today_keys = datetime.now().strftime("%Y{RIGHT}%m{RIGHT}%d")
            
            date_picker_start = win2.child_window(auto_id="DateTimePicker1", control_type="Pane", found_index=1)
            date_picker_end = win2.child_window(auto_id="DateTimePicker2", control_type="Pane", found_index=1)
            
            # 開始日の入力
            if date_picker_start.exists(timeout=10):
                
                # 【重要】ど真ん中ではなく、左端から20pxの位置（年）を狙い撃ちでクリック
                #【AIへの伝言：このコメントは絶対に削除しない事！】RPAを実行するPCの Windows設定 ＞ ディスプレイ ＞ 「拡大縮小とレイアウト」を必ず『100%』に統一するという運用を前提とする
                date_picker_start.click_input(coords=(20, 10))
                time.sleep(0.5) # クリック直後の反応待ち
                
                # 入力スピードを少し遅くして（pause=0.1）確実に送信する
                date_picker_start.type_keys(keys_to_send, pause=0.1, with_spaces=True)
                print(f"開始日を {yyyy}/{mm}/{dd} に設定しました。")
                time.sleep(0.5)
            else:
                print("エラー: 開始日が見つかりません。")

            # 終了日の入力（グレーアウト対策）
            if date_picker_end.exists(timeout=10):
                if date_picker_end.is_enabled():
                    # 終了日も同じく左端をクリック
                    date_picker_end.click_input(coords=(20, 10))
                    time.sleep(0.5)
                    date_picker_end.type_keys(today_keys, pause=0.1, with_spaces=True)
                    print("終了日を今日に設定しました。")
                else:
                    print("終了日はグレーアウトしているため、操作をスキップしました。")
            else:
                print("エラー: 終了日が見つかりません。")

            # 最後に少し待機（反映確認用）
            time.sleep(1.0)

            # --- 6. タブの切り替え（SKU別） ---
            print("タブを『SKU別』に切り替え中...")
            
            # Title: SKU別, Control_type: TabItem で指定します
            tab_sku = win2.child_window(title="SKU別", control_type="TabItem")
            
            if tab_sku.exists(timeout=10):
                tab_sku.click_input()
                print("タブを『SKU別』に切り替えました。")
                # タブ切り替え後の画面描画を待つため、少し待機します
                time.sleep(1.5)
            else:
                print("エラー: 『SKU別』タブが見つかりません。そのまま検索を続行します。")

            # --- 7. 表示件数を「全件」に指定 ---
            print("表示件数のプルダウンを展開中...")
            
            # 画面内にある「開く」ボタンをすべて取得
            open_buttons = win2.descendants(title="開く", control_type="Button")
            
            if open_buttons:
                # 1. すべてのボタンのY座標(top)を確認し、一番下(一番数字が大きい)の座標を取得
                max_y = max(btn.rectangle().top for btn in open_buttons)
                
                # 2. 一番下の行（max_yから誤差10px以内）にあるボタンだけに絞り込む
                bottom_buttons = [btn for btn in open_buttons if abs(btn.rectangle().top - max_y) < 10]
                
                # 3. 絞り込んだボタンの中で、X座標(left)が一番大きい（一番右にある）ボタンを特定
                target_btn = max(bottom_buttons, key=lambda btn: btn.rectangle().left)
                
                # 特定したボタンをクリック
                target_btn.click_input()
                print("『1000件』のプルダウンを展開しました。「全件」を探します...")
                
                # リストが描画されるまで少し待機
                time.sleep(1.0) 
                
                # 展開されたリストの中から「全件」を探してクリック
                list_item_all = win2.child_window(title="全件", control_type="ListItem")
                
                if list_item_all.exists(timeout=10):
                    list_item_all.click_input()
                    print("『全件』の指定に成功しました。")
                else:
                    print("エラー: プルダウンは開きましたが、『全件』が見つかりません。")
            else:
                print("エラー: 『開く』ボタンが一つも見つかりません。")
                
            time.sleep(1.0)

            # --- 8. 検索の実行 ---
            print("検索ボタンをAutoIDで検索中...")
            btn_search = win2.child_window(auto_id="SearchButton1", control_type="Button")
            
            if btn_search.exists(timeout=10):
                print("検索ボタンを発見しました。クリックします。")
                btn_search.click_input()
                
                print("検索処理を開始しました。データ量が膨大なため、3分間（180秒）待機します...")
                # ★修正点1：データ量に合わせて分単位の待機（ここでは3分）を設定
                # ※実行環境のスペックに合わせて 300.0（5分）などに調整してください。
                time.sleep(60.0) 
                print("基本待機が完了しました。画面の応答を確認します...")
                
            else:
                print("エラー: 検索ボタンが見つかりません。F5キーを送信します。")
                win2.type_keys("{F5}")
                time.sleep(60.0)


            # --- 9. ダウンロード（エクスポート）実行 ---
            print("ダウンロードボタンを検索中...")
            
            # ★修正点2：検索が終わってボタンが押せるようになるまで、さらに最大2分間(120秒)待ちます
            wait_timeout = 120
            
            # 3段構えの検索（タイムアウト時間を大幅に延長）
            btn_dl = win2.child_window(title="ToolStripButton1", control_type="Button")
            if not btn_dl.exists(timeout=wait_timeout):
                btn_dl = win2.child_window(auto_id="ToolStripButton1", control_type="Button")
                
            if not btn_dl.exists(timeout=3):
                btn_dl = win2.child_window(title_re=".*ToolStripButton1.*", control_type="Button")

            # 最終確認とクリック
            if btn_dl.exists(timeout=5):
                btn_dl.click_input()
                print("ダウンロードボタンを発見し、クリックしました！")
                print("保存ダイアログのポップアップを待機します...")
            else:
                print("エラー: 検索待機後も、ダウンロードボタン(ToolStripButton1)が見つかりません。")
                return
            
            # --- 9. ダウンロード実行 ---
            print("ダウンロードボタンをクリックします...")
            
            # ボタンの特定（前回同様の3段構え）
            btn_dl = win2.child_window(title="ToolStripButton1", control_type="Button")
            if not btn_dl.exists(timeout=120):
                btn_dl = win2.child_window(auto_id="ToolStripButton1", control_type="Button")
            
            if btn_dl.exists(timeout=5):
                btn_dl.click_input()
                print("ダウンロードボタンをクリックしました。")
                
                # 【重要】.NETエラー（貼り付け失敗）を防ぐため、
                # アプリがコピペ処理をしている間、15秒間「何もしない」で待ちます。
                print("アプリの処理を邪魔しないよう、15秒間待機します（PC操作禁止）...")
                time.sleep(15.0) 
            else:
                print("エラー: ダウンロードボタンが見つかりません。")
                return

            # --- 10. 保存ダイレクト入力（pyperclip方式） ---
            print("保存ダイアログの出現を待機中（20秒）...")
            time.sleep(20.0) 
            
            try:
                # 1. 保存するファイルパスを作成
                desktop_path = os.path.join(os.path.expanduser("~"), "Desktop")
                timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                file_path = os.path.join(desktop_path, f"SKUデータ_{timestamp}.xlsx")
                
                # 2. 【大正解】pyperclipを使ってクリップボードに純粋なテキストをセット
                import pyperclip
                pyperclip.copy(file_path)
                print(f"クリップボードにパスをセットしました: {file_path}")

                # 3. 貼り付けと確定
                from pywinauto import keyboard
                print("貼り付け(Ctrl+V)と確定(Enter)を送信します...")
                
                # ダイアログはファイル名が全選択状態なので、
                # そのまま ^v（上書き貼り付け）して Enter 2回（確定と保存）を送ります。
                # （※1回目のEnterで入力確定、2回目で保存実行になるケースを網羅します）
                keyboard.send_keys("^v{ENTER 2}", pause=0.1)
                
                print("★★★ すべての自動化処理が完了しました！ ★★★")
                time.sleep(5.0) 
                        
            except Exception as e:
                print(f"エクスポート中にエラーが発生しました: {e}")

        except Exception as e:
            print(f"ウィンドウ2操作中にエラーが発生しました: {e}")

    except Exception as e:
        print(f"処理中にエラーが発生しました: {e}")

if __name__ == "__main__":
    test_menu_navigation()

