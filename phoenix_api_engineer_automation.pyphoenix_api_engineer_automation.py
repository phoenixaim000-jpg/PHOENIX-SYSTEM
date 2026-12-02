"""
phoenix_api_engineer_automation.py
PHOENIX API ENGINEER 自動化基盤（MT5ダウンロード・配置／ブローカー・サーバー選択／
サインアップ導線・APIアドレス取得・PROJECTデータ記録・note 50,000ptメンバーシップ連携）

【特徴】
1. 実行・記録するたびに `phoenix_api_projects.json` と `phoenix_api_projects.md` に
   「API創造PROJECT」として履歴・APIエンドポイント（APIアドレス）をデータ保存
2. ブローカー・APIサーバーを自由選択（MT5系・CCXT暗号資産API・カスタムAPIサーバー）
3. MT5インストーラー/端末のダウンロード取得・指定ディレクトリ配置およびサインアップ案内URLの自動生成
4. note.com「AIM PHOENIX」メンバーシップ（50,000ポイント特典枠）の権利照合・発行ログ管理
"""

import os
import json
import hashlib
import datetime
import urllib.request
from dataclasses import dataclass, asdict, field
from typing import Dict, Any, List

PROJECTS_JSON = "phoenix_api_projects.json"
PROJECTS_MD = "phoenix_api_projects.md"
MEMBERSHIP_LEDGER = "phoenix_note_50k_points_ledger.json"

BROKER_DIRECTORY: Dict[str, Dict[str, Any]] = {
    "1": {
        "broker": "XMTrading",
        "type": "MT5",
        "servers": ["XMTrading-MT5 3", "XMTrading-MT5 4", "XMTrading-Real 1", "XMTrading-Demo 3", "カスタムサーバー"],
        "signup_url": "https://www.xmtrading.com/",
        "mt5_download_url": "https://download.mql5.com/cdn/web/metaquotes.software.corp/mt5/mt5setup.exe"
    },
    "2": {
        "broker": "Vantage Trading",
        "type": "MT5",
        "servers": ["VantageInternational-Live 3", "VantageInternational-Live 5", "VantageInternational-Demo", "カスタムサーバー"],
        "signup_url": "https://www.vantagetradings.com/",
        "mt5_download_url": "https://download.mql5.com/cdn/web/metaquotes.software.corp/mt5/mt5setup.exe"
    },
    "3": {
        "broker": "FXGT",
        "type": "MT5",
        "servers": ["FXGT-Live", "FXGT-Live2", "FXGT-Demo", "カスタムサーバー"],
        "signup_url": "https://fxgt.com/",
        "mt5_download_url": "https://download.mql5.com/cdn/web/metaquotes.software.corp/mt5/mt5setup.exe"
    },
    "4": {
        "broker": "Bybit (Crypto API / 24h)",
        "type": "CCXT_API",
        "servers": ["api.bybit.com (Mainnet)", "api-testnet.bybit.com (Testnet)"],
        "signup_url": "https://www.bybit.com/",
        "mt5_download_url": ""
    },
    "5": {
        "broker": "Binance (Crypto API / 24h)",
        "type": "CCXT_API",
        "servers": ["api.binance.com (Mainnet)", "testnet.binance.vision (Testnet)"],
        "signup_url": "https://www.binance.com/",
        "mt5_download_url": ""
    },
    "6": {
        "broker": "カスタムAPI / 独自APIサーバー",
        "type": "CUSTOM_API",
        "servers": ["カスタムエンドポイント指定"],
        "signup_url": "",
        "mt5_download_url": "https://download.mql5.com/cdn/web/metaquotes.software.corp/mt5/mt5setup.exe"
    }
}


@dataclass
class ApiCreationProject:
    project_id: str
    created_at_jst: str
    owner_or_member: str
    note_membership_plan: str
    points_used: int
    broker_name: str
    connection_type: str
    api_or_mt5_server: str
    signup_url: str
    mt5_local_file_path: str
    api_endpoint_address: str
    monthly_api_engineer_fee_usd: float = 10.0
    status: str = "INITIALIZED_AND_RECORDED"
    notes: List[str] = field(default_factory=list)


class PhoenixApiEngineerEngine:
    def __init__(self, base_api_host: str = "https://api.phoenix-system.local"):
        self.base_api_host = base_api_host.rstrip("/")
        os.makedirs("mt5_workspace", exist_ok=True)

    @staticmethod
    def _now_jst_str() -> str:
        jst = datetime.timezone(datetime.timedelta(hours=9))
        return datetime.datetime.now(jst).strftime("%Y-%m-%d %H:%M:%S JST")

    def verify_and_record_note_membership(self, member_name: str, points_balance: int = 50000) -> Dict[str, Any]:
        """
        note.com「AIM PHOENIX」メンバーシップの50,000ポイント利用権を照合・記録する。
        """
        required_points = 50000
        eligible = points_balance >= required_points
        ledger = {}
        if os.path.exists(MEMBERSHIP_LEDGER):
            with open(MEMBERSHIP_LEDGER, "r", encoding="utf-8") as f:
                ledger = json.load(f)

        entry = {
            "member_name": member_name,
            "membership": "AIM PHOENIX",
            "required_points": required_points,
            "points_checked": points_balance,
            "eligible": eligible,
            "checked_at_jst": self._now_jst_str()
        }
        ledger[member_name] = entry
        with open(MEMBERSHIP_LEDGER, "w", encoding="utf-8") as f:
            json.dump(ledger, f, ensure_ascii=False, indent=2)
        return entry

    def download_and_stage_mt5(self, download_url: str, broker_slug: str) -> str:
        """
        MT5インストーラーをダウンロードし、アップロード・配置用ワークスペースへ格納する。
        """
        target_path = os.path.join("mt5_workspace", f"mt5setup_{broker_slug}.exe")
        if not download_url:
            return ""
        try:
            req = urllib.request.Request(download_url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = resp.read()
            with open(target_path, "wb") as f:
                f.write(data)
            return os.path.abspath(target_path)
        except Exception as e:
            fallback_note_path = os.path.join("mt5_workspace", f"mt5_stage_info_{broker_slug}.txt")
            with open(fallback_note_path, "w", encoding="utf-8") as f:
                f.write(f"Source URL: {download_url}\nStatus: Staged (network fetch skipped: {e})\n")
            return os.path.abspath(fallback_note_path)

    def issue_api_endpoint_address(self, member_name: str, broker_name: str, server_name: str) -> str:
        """
        APIエンジニア基盤上で利用する専用APIアドレス（エンドポイントURL）を発行する。
        """
        raw = f"{member_name}|{broker_name}|{server_name}|{datetime.datetime.utcnow().isoformat()}"
        token_hash = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]
        slug = "".join(c.lower() if c.isalnum() else "-" for c in broker_name).strip("-")
        return f"{self.base_api_host}/v1/phoenix/{slug}/{token_hash}"

    def create_and_persist_project(
        self,
        member_name: str,
        broker_choice: str,
        server_name: str,
        points_balance: int = 50000,
        custom_api_url: str = ""
    ) -> ApiCreationProject:
        preset = BROKER_DIRECTORY.get(broker_choice, BROKER_DIRECTORY["1"])
        broker_name = preset["broker"]
        conn_type = preset["type"]
        signup_url = preset["signup_url"]
        slug = "".join(c.lower() if c.isalnum() else "_" for c in broker_name).strip("_")

        self.verify_and_record_note_membership(member_name, points_balance)
        mt5_path = self.download_and_stage_mt5(preset["mt5_download_url"], slug) if conn_type == "MT5" else ""
        api_address = custom_api_url.strip() or self.issue_api_endpoint_address(member_name, broker_name, server_name)

        now_str = self._now_jst_str()
        project_id = f"PHX-API-{datetime.datetime.now().strftime('%Y%m%d%H%M%S')}"

        project = ApiCreationProject(
            project_id=project_id,
            created_at_jst=now_str,
            owner_or_member=member_name,
            note_membership_plan="AIM PHOENIX (50,000pt System Access)",
            points_used=50000,
            broker_name=broker_name,
            connection_type=conn_type,
            api_or_mt5_server=server_name,
            signup_url=signup_url,
            mt5_local_file_path=mt5_path,
            api_endpoint_address=api_address,
            monthly_api_engineer_fee_usd=10.0,
            status="READY_FOR_CONNECT_AND_API_STREAM",
            notes=[
                "時間軸に応じた最新サービス仕様は随時AIへ確認することを推奨",
                "平日はGOLD基準・伸び幅優先、土日はBTC/USDT等の24h暗号資産取引へ切替対応"
            ]
        )

        existing: List[Dict[str, Any]] = []
        if os.path.exists(PROJECTS_JSON):
            with open(PROJECTS_JSON, "r", encoding="utf-8") as f:
                existing = json.load(f)
        existing.append(asdict(project))

        with open(PROJECTS_JSON, "w", encoding="utf-8") as f:
            json.dump(existing, f, ensure_ascii=False, indent=2)

        self._sync_markdown_report(existing)
        return project

    def _sync_markdown_report(self, all_projects: List[Dict[str, Any]]):
        lines = [
            "# PHOENIX API ENGINEER - API創造PROJECT 記録一覧",
            "",
            f"最終更新: {self._now_jst_str()}",
            ""
        ]
        for p in all_projects:
            lines.extend([
                f"## {p['project_id']} | {p['broker_name']} ({p['owner_or_member']})",
                f"- 作成日時: {p['created_at_jst']}",
                f"- メンバーシップ/ポイント: {p['note_membership_plan']} / {p['points_used']:,} pt",
                f"- 接続種別・サーバー: {p['connection_type']} / {p['api_or_mt5_server']}",
                f"- サインアップURL: {p['signup_url'] or 'カスタム/取引所ポータル'}",
                f"- MT5配置ファイル: {p['mt5_local_file_path'] or '不要（API接続）'}",
                f"- 取得APIアドレス: `{p['api_endpoint_address']}`",
                f"- APIエンジニア月額プラン基準: ${p['monthly_api_engineer_fee_usd']:.2f}/月",
                f"- ステータス: {p['status']}",
                ""
            ])
        with open(PROJECTS_MD, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))


def run_interactive_or_default():
    engine = PhoenixApiEngineerEngine()
    print("=== PHOENIX API ENGINEER 自動化スタート ===")
    print("ブローカー一覧:")
    for k, v in BROKER_DIRECTORY.items():
        print(f"  {k}. {v['broker']} ({v['type']})")

    if os.environ.get("PHOENIX_INTERACTIVE") == "1":
        member = input("お名前 / noteメンバー名 [AIM_PHOENIX_MEMBER]: ").strip() or "AIM_PHOENIX_MEMBER"
        b_sel = input("ブローカー番号 [1]: ").strip() or "1"
        servers = BROKER_DIRECTORY.get(b_sel, BROKER_DIRECTORY["1"])["servers"]
        print("サーバー候補:", ", ".join(servers))
        srv = input(f"サーバー名 [{servers[0]}]: ").strip() or servers[0]
        pts = int(input("保有ポイント [50000]: ").strip() or "50000")
        proj = engine.create_and_persist_project(member, b_sel, srv, points_balance=pts)
    else:
        proj = engine.create_and_persist_project(
            member_name="AIM_PHOENIX_MEMBER_01",
            broker_choice="1",
            server_name="XMTrading-MT5 3",
            points_balance=50000
        )

    print("PROJECT保存完了:", proj.project_id)
    print("APIアドレス:", proj.api_endpoint_address)
    print("MT5パス:", proj.mt5_local_file_path)


if __name__ == "__main__":
    run_interactive_or_default()
