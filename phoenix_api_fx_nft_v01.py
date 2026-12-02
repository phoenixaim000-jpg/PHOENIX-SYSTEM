import hashlib
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path


def parse_project_from_filename(filepath: str) -> dict:
    """ファイル名からプロジェクト名・領域・バージョンを抽出してPROJECT情報を生成する。"""
    path = Path(filepath)
    stem = path.stem  # 拡張子を除いたファイル名

    # 例: phoenix_api_mt5_bridge_v1 -> プレフィックスやバージョンを整理
    version_match = re.search(r"_(v\d+(?:\.\d+)?)$", stem, re.IGNORECASE)
    version = version_match.group(1) if version_match else "v1"
    clean_name = re.sub(r"_(v\d+(?:\.\d+)?)$", "", stem, flags=re.IGNORECASE)

    project_id = hashlib.sha256(f"{clean_name}:{version}".encode("utf-8")).hexdigest()[:12]
    timestamp = datetime.now().isoformat(timespec="seconds")

    # 取得・管理するAPIアドレス（環境変数またはベースドメインから生成）
    base_api_url = os.getenv("PHOENIX_API_BASE_URL", "https://api.phoenix-engine.local").rstrip("/")
    api_endpoint = f"{base_api_url}/v1/projects/{project_id}/{clean_name}"

    return {
        "project_id": project_id,
        "source_file": path.name,
        "project_name": clean_name,
        "version": version,
        "created_at": timestamp,
        "api_address": api_endpoint,
        "membership_tier": "AIM PHOENIX",
        "initial_points": 50000,
        "api_engineer_plan_usd_monthly": 10,
    }


def prepare_mt5_and_broker_automation(
    project_info: dict,
    mt5_upload_path: str,
    api_server: str,
    broker_name: str,
    broker_server: str,
    output_dir: str = "./phoenix_projects",
) -> dict:
    """MT5アップロード確認、選択されたAPIサーバー/ブローカー設定、サインアップ/接続手順を出力する。"""
    out_path = Path(output_dir) / f"{project_info['project_name']}_{project_info['project_id']}"
    out_path.mkdir(parents=True, exist_ok=True)

    mt5_file = Path(mt5_upload_path)
    mt5_exists = mt5_file.exists()

    # 時間軸に応じた最新サービス確認プロンプトを自動生成
    ai_check_prompt = (
        f"[{datetime.now().strftime('%Y-%m-%d')}] "
        f"ブローカー「{broker_name}」（サーバー: {broker_server}）、APIサーバー「{api_server}」、"
        f"および画像・動画・音楽生成AI／NFT連携の最新仕様・注意点・推奨設定を教えてください。"
    )

    config = {
        "project": project_info,
        "mt5_package": {
            "uploaded_path": str(mt5_file.resolve()) if mt5_exists else mt5_upload_path,
            "file_detected": mt5_exists,
            "auto_deploy_ready": mt5_exists,
        },
        "connection": {
            "selected_api_server": api_server,
            "selected_broker": broker_name,
            "selected_broker_server": broker_server,
            "broker_signup_workflow": "generate_signup_link_and_kyc_checklist",
            "mt5_auto_connect": True,
            "issued_api_address": project_info["api_address"],
        },
        "time_sensitive_ai_check_prompt": ai_check_prompt,
    }

    config_file = out_path / "project_manifest.json"
    config_file.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")

    # MT5自動接続用の初期設定テンプレート（ini形式）を生成
    mt5_ini_content = (
        "[Common]\n"
        f"Server={broker_server}\n"
        "EnableNews=0\n"
        "[Experts]\n"
        "AllowLiveTrading=1\n"
        "AllowDllImport=1\n"
        "[PHOENIX_API]\n"
        f"ProjectId={project_info['project_id']}\n"
        f"ApiAddress={project_info['api_address']}\n"
        f"ApiServer={api_server}\n"
    )
    (out_path / "phoenix_mt5_autoconnect.ini").write_text(mt5_ini_content, encoding="utf-8")

    return config


if __name__ == "__main__":
    # 実行中のスクリプト自身のファイル名を起点にPROJECTを開始
    current_file = sys.argv[0] if sys.argv else "phoenix_system_api_v1.py"
    info = parse_project_from_filename(current_file)

    result = prepare_mt5_and_broker_automation(
        project_info=info,
        mt5_upload_path=os.getenv("MT5_UPLOAD_PATH", "./uploads/mt5setup.exe"),
        api_server=os.getenv("PHOENIX_API_SERVER", "https://api-jp-01.phoenix-system.example"),
        broker_name=os.getenv("PHOENIX_BROKER_NAME", "CustomBroker"),
        broker_server=os.getenv("PHOENIX_BROKER_SERVER", "CustomBroker-Demo01"),
    )

    print("PROJECT開始完了:")
    print(json.dumps(result, ensure_ascii=False, indent=2))
