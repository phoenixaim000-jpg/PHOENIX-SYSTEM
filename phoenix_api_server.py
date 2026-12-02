import hashlib
import json
import os
import re
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

HOST = "127.0.0.1"
PORT = 8765
DATA_DIR = Path("./phoenix_workspace")
STATE_FILE = DATA_DIR / "phoenix_ledger.json"
PROJECTS_DIR = DATA_DIR / "projects"
UPLOADS_DIR = DATA_DIR / "mt5_uploads"


def init_workspace():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    if not STATE_FILE.exists():
        initial_state = {
            "membership": "AIM PHOENIX",
            "points": 50000,
            "api_engineer_plan_usd": 10,
            "projects": [],
            "roadmap": [
                "AIM PHOENIX 50,000pt 付与＆権限管理",
                "時間軸に応じた最新AI（画像・動画・音楽）＆NFT仕様照会",
                "APIサーバー・ブローカー選択＆MT5接続設定ファイル自動出力",
            ],
        }
        STATE_FILE.write_text(json.dumps(initial_state, ensure_ascii=False, indent=2), encoding="utf-8")


def load_state() -> dict:
    init_workspace()
    return json.loads(STATE_FILE.read_text(encoding="utf-8"))


def save_state(state: dict):
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def create_project_from_filename(
    filename: str,
    api_server: str,
    broker_name: str,
    broker_server: str,
    mt5_filename: str,
    point_cost: int = 500,
) -> dict:
    state = load_state()
    if state["points"] < point_cost:
        raise ValueError("ポイント残高が不足しています（AIM PHOENIX メンバーシップ残高を確認してください）。")

    safe_filename = Path(filename).name or "phoenix_api_project_v1.py"
    stem = Path(safe_filename).stem
    version_match = re.search(r"_(v\d+(?:\.\d+)?)$", stem, re.IGNORECASE)
    version = version_match.group(1) if version_match else "v1"
    clean_name = re.sub(r"_(v\d+(?:\.\d+)?)$", "", stem, flags=re.IGNORECASE)

    now = datetime.now()
    project_id = hashlib.sha256(f"{clean_name}:{version}:{now.isoformat()}".encode("utf-8")).hexdigest()[:12]
    base_url = api_server.rstrip("/")
    issued_api_address = f"{base_url}/v1/projects/{project_id}/{clean_name}"

    project_folder = PROJECTS_DIR / f"{clean_name}_{project_id}"
    project_folder.mkdir(parents=True, exist_ok=True)

    mt5_target = UPLOADS_DIR / Path(mt5_filename).name
    ai_check_prompt = (
        f"[{now.strftime('%Y-%m-%d')}] "
        f"ブローカー「{broker_name}」（サーバー: {broker_server}）、APIサーバー「{api_server}」、"
        f"および画像・動画・音楽生成AI／NFT連携の最新仕様・制限事項・推奨パラメータを教えてください。"
    )

    project_record = {
        "project_id": project_id,
        "source_filename": safe_filename,
        "project_name": clean_name,
        "version": version,
        "created_at": now.isoformat(timespec="seconds"),
        "api_address": issued_api_address,
        "api_server": api_server,
        "broker_name": broker_name,
        "broker_server": broker_server,
        "mt5_package_path": str(mt5_target.resolve()),
        "mt5_package_exists": mt5_target.exists(),
        "ai_check_prompt": ai_check_prompt,
        "output_dir": str(project_folder.resolve()),
    }

    # プロジェクトマニフェスト保存
    (project_folder / "project_manifest.json").write_text(
        json.dumps(project_record, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # MT5自動接続用設定ファイル(.ini)生成
    mt5_ini = (
        "[Common]\n"
        f"Server={broker_server}\n"
        "EnableNews=0\n"
        "[Experts]\n"
        "AllowLiveTrading=1\n"
        "AllowDllImport=1\n"
        "[PHOENIX_API]\n"
        f"ProjectId={project_id}\n"
        f"ProjectName={clean_name}\n"
        f"ApiAddress={issued_api_address}\n"
        f"ApiServer={api_server}\n"
    )
    (project_folder / "phoenix_mt5_autoconnect.ini").write_text(mt5_ini, encoding="utf-8")

    # ポイント消費と台帳更新
    state["points"] -= point_cost
    state["projects"].insert(0, project_record)
    save_state(state)

    return {"project": project_record, "remaining_points": state["points"]}


class PhoenixApiHandler(BaseHTTPRequestHandler):
    def _send_json(self, status: int, payload: dict):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self._send_json(200, {"ok": True})

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path in ("/", "/index.html"):
            html_path = Path(__file__).parent / "phoenix_dashboard.html"
            if html_path.exists():
                content = html_path.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)
            else:
                self._send_json(404, {"error": "phoenix_dashboard.html が同じフォルダに見つかりません。"})
            return

        if parsed.path == "/api/state":
            self._send_json(200, load_state())
            return

        self._send_json(404, {"error": "Not Found"})

    def do_POST(self):
        parsed = urlparse(self.path)
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            data = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError:
            self._send_json(400, {"error": "Invalid JSON"})
            return

        if parsed.path == "/api/projects/create":
            try:
                res = create_project_from_filename(
                    filename=data.get("filename", "phoenix_api_v1.py"),
                    api_server=data.get("api_server", "http://127.0.0.1:8765"),
                    broker_name=data.get("broker_name", "CustomBroker"),
                    broker_server=data.get("broker_server", "CustomBroker-Demo01"),
                    mt5_filename=data.get("mt5_filename", "mt5setup.exe"),
                    point_cost=int(data.get("point_cost", 500)),
                )
                self._send_json(200, res)
            except ValueError as e:
                self._send_json(400, {"error": str(e)})
            return

        if parsed.path == "/api/roadmap/add":
            node = str(data.get("node", "")).strip()
            if not node:
                self._send_json(400, {"error": "項目が空です。"})
                return
            state = load_state()
            state["roadmap"].append(node)
            save_state(state)
            self._send_json(200, {"roadmap": state["roadmap"]})
            return

        self._send_json(404, {"error": "Unknown endpoint"})


if __name__ == "__main__":
    init_workspace()
    print(f"PHOENIX API SERVER 起動: http://{HOST}:{PORT}")
    print(f"ワークスペース保存先: {DATA_DIR.resolve()}")
    server = ThreadingHTTPServer((HOST, PORT), PhoenixApiHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nサーバーを停止しました。")
        server.server_close()

python phoenix_api_server.py
