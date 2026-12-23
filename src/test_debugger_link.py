# src/test_debugger_link.py
import threading
import time
import socket
from src import ipc_socket
from src.debug_agent import EDDPPassiveAgent

def simulated_launcher_thread(port):
    """【体】ランチャーの実行エンジン(Slave)の動きをシミュレート"""
    print("\n--- [Launcher] 実行プロセス起動 ---")
    agent = EDDPPassiveAgent(port=port)
    
    # 1. IDEへ接続して主従関係を結ぶ
    if not agent.connect_and_handshake():
        return
    
    # 2. IDEからシナリオをもらう (受動的)
    steps = agent.wait_for_scenario()
    
    # 3. シナリオ実行のシミュレート
    for step in steps:
        print(f"  [Launcher] 実行中: {step['step_name']}")
        time.sleep(1) # 処理時間のシミュレート
        
        # ブレークポイント判定
        if step.get("debug", {}).get("breakpoint"):
            print(f"  [Launcher] ⛔ ブレークポイント到達！ IDEへ報告して停止します。")
            agent.send_status("PAUSED", {"step_id": step.get("step_id"), "variableState": {"TargetLocation": "神戸"}})
            # IDEが許可を出すまでここでピタッと止まる
            agent.wait_for_resume()
            
    print("  [Launcher] 全ステップ完了。DONEを送信。")
    agent.send_status("DONE")
    agent.close()

def run_ide_simulator():
    """【脳】開発用IDE(Master)の動きをシミュレート"""
    server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server_sock.bind(('127.0.0.1', 0))
    server_sock.listen(1)
    port = server_sock.getsockname()[1]
    
    print(f"=== [IDE Simulator] 起動 (Port: {port}) ===")
    
    # ランチャー(別プロセス相当)を起動
    threading.Thread(target=simulated_launcher_thread, args=(port,), daemon=True).start()
    
    print("--- [IDE] ランチャーからの接続を待機中... ---")
    conn, addr = server_sock.accept()
    with conn:
        print(f"--- [IDE] ランチャーが接続しました: {addr} ---")
        
        # 1. ハンドシェイク受信
        msg = ipc_socket.receive_message(conn)
        if msg and msg.get("status") == "READY":
            print("[IDE] READYを受信。ACK(承認)を返します。")
            ipc_socket.send_message(conn, {"command": "ACK"})
        
        time.sleep(0.5)
        
        # 2. シナリオを一方的に転送
        print("[IDE] シナリオ(LOAD_SCENARIO)をランチャーへ注入します...")
        ipc_socket.send_message(conn, {
            "command": "LOAD_SCENARIO",
            "steps": [
                {"step_name": "ステップ1: Excel読み込み", "step_id": "id1"},
                {"step_name": "ステップ2: データ加工", "step_id": "id2", "debug": {"breakpoint": True}},
                {"step_name": "ステップ3: S3アップロード", "step_id": "id3"}
            ]
        })
        
        # 3. イベントループ (IDEの核)
        while True:
            msg = ipc_socket.receive_message(conn)
            if not msg: break
                
            status = msg.get("status")
            if status == "PAUSED":
                print(f"\n[IDE] 🚨 ランチャーが一時停止しました (Step: {msg.get('step_id')})")
                print(f"[IDE] 取得した変数データ: {msg.get('variableState')}")
                print("[IDE] (ユーザーが画面を確認中...) 2秒後に CONTINUE を送信します...")
                time.sleep(2)
                ipc_socket.send_message(conn, {"command": "CONTINUE"})
                
            elif status == "DONE":
                print("\n=== [IDE] 全処理の正常完了を確認しました ===")
                break

if __name__ == "__main__":
    run_ide_simulator()