# -*- coding: utf-8 -*-
"""
================================================================================
PROJECT: CASH-CRYPTO-FX-EXCHANGE-INFRA-SYSTEM
FILE NAME: cash_crypto_fx_exchange_infra_system.py
AUTHOR: 天野浩友 (Hirotomo Amano)
VERSION: 1.0.0 (Infrastructure-Aware Cash <-> Crypto FX System)
================================================================================

【概要】
現金（例: JPY / USD）と仮想通貨・暗号資産（例: BTC / ETH / USDT）の双方向両替
（現金→仮想通貨 / 仮想通貨→現金）および FX レンジ・スプレッド評価を統合した、
インフラ耐性（APIレイテンシ・レート鮮度・キュー滞留・フェイルセーフ）を考慮した
システム設計・シミュレーションモジュールです。

※本コードはシステムアーキテクチャ・両替計算・インフラ監視ロジックの
  設計・検証用モデルであり、実際の金融取引や資金決済・交換業の許認可や
  特定の実在取引所への接続保証を行うものではありません。
================================================================================
"""

from dataclasses import dataclass, field, asdict
from datetime import datetime
from typing import Dict, List, Optional
import json


@dataclass
class InfrastructureHealth:
    """両替・FXシステムを支えるインフラ監視メトリクス"""
    price_feed_latency_ms: float = 28.0       # 価格フィード取得遅延 (ms)
    order_queue_depth: int = 4                # 注文キュー滞留件数
    rate_age_seconds: float = 0.8             # レート鮮度（経過秒数）
    failover_ready: bool = True               # バックアップ経路・フェイルセーフ準備状態

    def evaluate_status(self) -> Dict[str, object]:
        issues: List[str] = []
        if self.price_feed_latency_ms > 150.0:
            issues.append(f"高レイテンシ検知 ({self.price_feed_latency_ms}ms > 150ms)")
        if self.order_queue_depth > 50:
            issues.append(f"注文キュー過負荷 ({self.order_queue_depth}件 > 50件)")
        if self.rate_age_seconds > 5.0:
            issues.append(f"レート鮮度低下 ({self.rate_age_seconds}秒 > 5.0秒)")
        if not self.failover_ready:
            issues.append("フェイルセーフ経路未準備")

        safe_to_execute = len(issues) == 0 and self.failover_ready
        return {
            "safe_to_execute": safe_to_execute,
            "mode": "NORMAL_LOW_LATENCY" if safe_to_execute else "SAFE_HOLD_FAILOVER",
            "issues": issues,
        }


@dataclass
class CashCryptoFxEngine:
    """
    現金 <-> 仮想通貨 の双方向両替＋FX換算エンジン
    """
    jpy_per_usd: float = 152.50               # 為替基準 (USD/JPY)
    btc_jpy_mid: float = 14800000.0           # 仮想通貨基準価格 (BTC/JPY)
    spread_bps: float = 15.0                  # 両替・執行スプレッド (15 bps = 0.15%)
    slippage_buffer_bps: float = 5.0          # インフラ遅延・変動吸収バッファ (5 bps)
    infra: InfrastructureHealth = field(default_factory=InfrastructureHealth)
    execution_log: List[Dict[str, object]] = field(default_factory=list)

    def _effective_rate_multiplier(self, direction: str) -> float:
        total_cost_ratio = (self.spread_bps + self.slippage_buffer_bps) / 10000.0
        if direction == "CASH_TO_CRYPTO":
            # 現金を出して仮想通貨を受け取る際は、実質取得量がわずかに減る方向へ調整
            return 1.0 / (1.0 + total_cost_ratio)
        elif direction == "CRYPTO_TO_CASH":
            # 仮想通貨を出して現金を受け取る際は、手数料・バッファを差し引く
            return 1.0 - total_cost_ratio
        raise ValueError(f"未対応の変換方向です: {direction}")

    def exchange_cash_to_crypto(self, cash_jpy: float) -> Dict[str, object]:
        """現金（JPY）→ 仮想通貨（BTC相当）両替"""
        health = self.infra.evaluate_status()
        if not health["safe_to_execute"]:
            return {
                "status": "HOLD_INFRA_GUARD",
                "direction": "CASH_TO_CRYPTO",
                "infra": health,
            }
        if cash_jpy <= 0:
            return {"status": "ERROR", "reason": "両替金額は0より大きく指定してください"}

        mult = self._effective_rate_multiplier("CASH_TO_CRYPTO")
        effective_btc_jpy = self.btc_jpy_mid / mult
        crypto_btc = round(cash_jpy / effective_btc_jpy, 8)
        fx_usd_equiv = round(cash_jpy / self.jpy_per_usd, 2)

        record = {
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "status": "SIMULATED_EXECUTED",
            "direction": "CASH_TO_CRYPTO",
            "input_cash_jpy": cash_jpy,
            "fx_usd_equivalent": fx_usd_equiv,
            "output_crypto_btc": crypto_btc,
            "applied_btc_jpy": round(effective_btc_jpy, 2),
            "infra_mode": health["mode"],
        }
        self.execution_log.append(record)
        return record

    def exchange_crypto_to_cash(self, crypto_btc: float) -> Dict[str, object]:
        """仮想通貨（BTC相当）→ 現金（JPY）両替"""
        health = self.infra.evaluate_status()
        if not health["safe_to_execute"]:
            return {
                "status": "HOLD_INFRA_GUARD",
                "direction": "CRYPTO_TO_CASH",
                "infra": health,
            }
        if crypto_btc <= 0:
            return {"status": "ERROR", "reason": "仮想通貨数量は0より大きく指定してください"}

        mult = self._effective_rate_multiplier("CRYPTO_TO_CASH")
        output_cash_jpy = round(crypto_btc * self.btc_jpy_mid * mult, 2)
        fx_usd_equiv = round(output_cash_jpy / self.jpy_per_usd, 2)

        record = {
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "status": "SIMULATED_EXECUTED",
            "direction": "CRYPTO_TO_CASH",
            "input_crypto_btc": crypto_btc,
            "output_cash_jpy": output_cash_jpy,
            "fx_usd_equivalent": fx_usd_equiv,
            "applied_btc_jpy": round(self.btc_jpy_mid * mult, 2),
            "infra_mode": health["mode"],
        }
        self.execution_log.append(record)
        return record


def run_demo() -> None:
    engine = CashCryptoFxEngine(
        jpy_per_usd=152.50,
        btc_jpy_mid=14800000.0,
        spread_bps=15.0,
        slippage_buffer_bps=5.0,
        infra=InfrastructureHealth(
            price_feed_latency_ms=26.5,
            order_queue_depth=3,
            rate_age_seconds=0.6,
            failover_ready=True,
        ),
    )

    c2c = engine.exchange_cash_to_crypto(152500.0)
    to_cash = engine.exchange_crypto_to_cash(0.01)

    print(json.dumps({
        "cash_to_crypto": c2c,
        "crypto_to_cash": to_cash,
        "infra_check": engine.infra.evaluate_status(),
    }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    run_demo()
# -*- coding: utf-8 -*-
"""
================================================================================
PROJECT: CASH-CRYPTO-FX-EXCHANGE-INFRA-SYSTEM + NFT LAYER (1)
FILE NAME: cash_crypto_fx_nft_system.py
AUTHOR: 天野浩友 (Hirotomo Amano)
VERSION: 1.1.0 (Added NFT Layer 1: Mint, Transfer, Metadata & Infra Guard)
================================================================================

【概要】
既存の現金⇄仮想通貨両替・FXインフラシステム（`cash_crypto_fx_exchange_infra_system.py`）に、
NFTレイヤー1（`NftPass` / `NftLayer1Manager`）を追加した統合モジュールです。
- NFTの発行（Mint）、保有者間の移転（Transfer）、メタデータ管理
- 両替・ポイント/COIN連携時のNFTパス付与・特典フラグ管理
- インフラ健全性チェック（`InfrastructureHealth`）との連動による安全ガード

※本コードはアプリ・デジタルアセット・インフラロジックの設計・検証用モデルであり、
  実際の金融商品取引や暗号資産・NFT関連法規・ブロックチェーンノード運用の
  許認可や実稼働を代替するものではありません。
================================================================================
"""

from dataclasses import dataclass, field, asdict
from datetime import datetime
from typing import Dict, List, Optional
import hashlib
import json

from cash_crypto_fx_exchange_infra_system import CashCryptoFxEngine, InfrastructureHealth


@dataclass
class NftTokenAsset:
    """NFT（レイヤー1）トークンモデル"""
    token_id: str
    collection_name: str
    owner: str
    tier: str                         # 例: "STANDARD_PASS", "PROSPERITY_BADGE", "VIP_ACCESS"
    metadata: Dict[str, object] = field(default_factory=dict)
    minted_at: str = field(default_factory=lambda: datetime.now().strftime("%Y-%m-%d %H:%M:%S"))


class NftLayer1Manager:
    """
    NFTレイヤー1管理クラス:
    - 新規NFTの発行（Mint）
    - 所有権の移転（Transfer）
    - メタデータ更新・照会
    - インフラ状態に応じた安全実行制御
    """

    def __init__(self, default_collection: str = "MOVA-ZOMBIE-NFT-L1"):
        self.default_collection = default_collection
        self.tokens: Dict[str, NftTokenAsset] = {}
        self.history: List[Dict[str, object]] = []
        self._seq: int = 0

    def _generate_token_id(self, owner: str, tier: str) -> str:
        self._seq += 1
        raw = f"{self.default_collection}:{self._seq}:{owner}:{tier}:{datetime.now().isoformat()}"
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:10].upper()
        return f"NFT-L1-{self._seq:04d}-{digest}"

    def mint_nft(
        self,
        owner: str,
        tier: str = "PROSPERITY_BADGE",
        metadata: Optional[Dict[str, object]] = None,
        infra_health: Optional[InfrastructureHealth] = None,
    ) -> Dict[str, object]:
        """インフラ健全性を確認したうえでNFTを発行"""
        if infra_health is not None:
            status = infra_health.evaluate_status()
            if not status["safe_to_execute"]:
                return {
                    "status": "HOLD_INFRA_GUARD",
                    "action": "MINT_NFT",
                    "infra": status,
                }

        token_id = self._generate_token_id(owner=owner, tier=tier)
        asset = NftTokenAsset(
            token_id=token_id,
            collection_name=self.default_collection,
            owner=owner,
            tier=tier,
            metadata=metadata or {"description": "1. NFTレイヤー1 発行アセット"},
        )
        self.tokens[token_id] = asset
        event = {
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "action": "MINT_NFT",
            "token_id": token_id,
            "owner": owner,
            "tier": tier,
        }
        self.history.append(event)
        return {"status": "SIMULATED_MINTED", "asset": asdict(asset)}

    def transfer_nft(
        self,
        token_id: str,
        from_owner: str,
        to_owner: str,
        infra_health: Optional[InfrastructureHealth] = None,
    ) -> Dict[str, object]:
        """保有者を確認してNFTを移転"""
        if infra_health is not None:
            status = infra_health.evaluate_status()
            if not status["safe_to_execute"]:
                return {
                    "status": "HOLD_INFRA_GUARD",
                    "action": "TRANSFER_NFT",
                    "token_id": token_id,
                    "infra": status,
                }

        asset = self.tokens.get(token_id)
        if asset is None:
            return {"status": "ERROR", "reason": f"NFTが見つかりません: {token_id}"}
        if asset.owner != from_owner:
            return {"status": "ERROR", "reason": "現在の保有者と送信元が一致しません"}
        if not to_owner.strip():
            return {"status": "ERROR", "reason": "移転先オーナーを指定してください"}

        asset.owner = to_owner
        event = {
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "action": "TRANSFER_NFT",
            "token_id": token_id,
            "from": from_owner,
            "to": to_owner,
        }
        self.history.append(event)
        return {"status": "SIMULATED_TRANSFERRED", "asset": asdict(asset)}

    def update_metadata(self, token_id: str, extra_metadata: Dict[str, object]) -> Dict[str, object]:
        """NFTメタデータを更新"""
        asset = self.tokens.get(token_id)
        if asset is None:
            return {"status": "ERROR", "reason": f"NFTが見つかりません: {token_id}"}
        asset.metadata.update(extra_metadata)
        event = {
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "action": "UPDATE_METADATA",
            "token_id": token_id,
            "updated_keys": list(extra_metadata.keys()),
        }
        self.history.append(event)
        return {"status": "SIMULATED_METADATA_UPDATED", "asset": asdict(asset)}

    def list_by_owner(self, owner: str) -> List[Dict[str, object]]:
        return [asdict(t) for t in self.tokens.values() if t.owner == owner]


def run_nft_layer1_demo() -> None:
    fx_engine = CashCryptoFxEngine(
        jpy_per_usd=152.50,
        btc_jpy_mid=14800000.0,
        spread_bps=15.0,
        slippage_buffer_bps=5.0,
        infra=InfrastructureHealth(
            price_feed_latency_ms=25.0,
            order_queue_depth=2,
            rate_age_seconds=0.5,
            failover_ready=True,
        ),
    )
    nft_mgr = NftLayer1Manager(default_collection="MOVA-ZOMBIE-NFT-L1")

    # 1. 現金→仮想通貨両替の実行と連動NFT(1)の発行
    fx_result = fx_engine.exchange_cash_to_crypto(152500.0)
    mint_result = nft_mgr.mint_nft(
        owner="USER_ALPHA",
        tier="PROSPERITY_BADGE",
        metadata={
            "source_tx_direction": fx_result.get("direction"),
            "fx_usd_equivalent": fx_result.get("fx_usd_equivalent"),
            "layer": 1,
        },
        infra_health=fx_engine.infra,
    )
    token_id = mint_result["asset"]["token_id"]

    # 2. メタデータ更新と所有権移転
    meta_result = nft_mgr.update_metadata(token_id, {"perk": "L1_ACCESS_ACTIVE", "edition": "1"})
    transfer_result = nft_mgr.transfer_nft(
        token_id=token_id,
        from_owner="USER_ALPHA",
        to_owner="USER_BETA",
        infra_health=fx_engine.infra,
    )

    print(json.dumps({
        "fx_exchange": fx_result,
        "nft_1_mint": mint_result,
        "nft_1_metadata_update": meta_result,
        "nft_1_transfer": transfer_result,
        "user_beta_nfts": nft_mgr.list_by_owner("USER_BETA"),
    }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    run_nft_layer1_demo()