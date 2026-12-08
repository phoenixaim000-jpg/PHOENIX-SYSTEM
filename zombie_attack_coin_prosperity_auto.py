# -*- coding: utf-8 -*-
"""
================================================================================
FILE NAME: zombie_attack_coin_prosperity_auto.py
PROJECT: ZOMBIE ATTACK COIN & MULTI-TIER ARCHITECTURE ENGINE
AUTHOR: 天野浩友 (Hirotomo Amano)
================================================================================

【概要】
フロントエンド・バックエンド・クラウドエンド・出力エンドの4層連携と、
架空仮想通貨（例: ZOMBIE ATTACK COIN）およびポイント間の変換・使い道、
さらにインフラ稼働状況のモニタリングと自動制御（AUTO化）を統合した
シミュレーション／アプリケーション基盤モジュールです。

※本コードはアプリ内通貨・ポイント換算およびインフラ監視ロジックの
  設計・検証用モデルであり、実資金の金融取引や証券・ブローカー業務の
  許認可を代替するものではありません。
================================================================================
"""

from dataclasses import dataclass, field, asdict
from datetime import datetime
from typing import Dict, List
import json


@dataclass
class VirtualEconomyLedger:
    """ポイントと架空仮想通貨（ZOMBIE ATTACK COIN等）の変換・利用管理"""
    points_balance: float = 10000.0
    zombie_attack_coin: float = 250.0
    points_per_coin: float = 40.0   # 40 pt = 1 ZOMBIE ATTACK COIN（アプリ内換算レート例）
    usage_history: List[Dict[str, object]] = field(default_factory=list)

    def convert_points_to_coin(self, points_to_convert: float) -> Dict[str, object]:
        if points_to_convert <= 0 or points_to_convert > self.points_balance:
            return {"status": "ERROR", "reason": "変換ポイント数が不正または残高不足です"}
        coins_gained = round(points_to_convert / self.points_per_coin, 4)
        self.points_balance = round(self.points_balance - points_to_convert, 2)
        self.zombie_attack_coin = round(self.zombie_attack_coin + coins_gained, 4)
        record = {
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "action": "POINTS_TO_ZOMBIE_ATTACK_COIN",
            "points_spent": points_to_convert,
            "coins_received": coins_gained,
        }
        self.usage_history.append(record)
        return {"status": "OK", **record, "current_points": self.points_balance, "current_coin": self.zombie_attack_coin}

    def spend_coin_in_world(self, coins: float, purpose: str) -> Dict[str, object]:
        """架空仮想通貨の使い道（アイテム解放、スキン・アバター拡張、インフラ加速クレジット等）"""
        if coins <= 0 or coins > self.zombie_attack_coin:
            return {"status": "ERROR", "reason": "COIN残高不足です"}
        self.zombie_attack_coin = round(self.zombie_attack_coin - coins, 4)
        record = {
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "action": "SPEND_COIN",
            "coins_spent": coins,
            "purpose": purpose,
        }
        self.usage_history.append(record)
        return {"status": "OK", **record, "remaining_coin": self.zombie_attack_coin}


class FourTierProsperityAutoMonitor:
    """
    フロントエンド / バックエンド / クラウドエンド / 出力エンド の4層監視とAUTO調整
    """

    def __init__(self):
        self.tiers = {
            "frontend": {"latency_ms": 14.0, "healthy": True, "auto_mode": "SYNCED"},
            "backend": {"latency_ms": 22.0, "healthy": True, "auto_mode": "SYNCED"},
            "cloud_end": {"latency_ms": 35.0, "healthy": True, "auto_mode": "SYNCED"},
            "output_end": {"latency_ms": 18.0, "healthy": True, "auto_mode": "SYNCED"},
        }

    def run_prosperity_auto_cycle(self, load_factor: float = 0.65) -> Dict[str, object]:
        adjustments = []
        for tier_name, state in self.tiers.items():
            adjusted_latency = round(state["latency_ms"] * (0.85 + load_factor * 0.3), 2)
            state["latency_ms"] = adjusted_latency
            if adjusted_latency > 45.0:
                state["auto_mode"] = "AUTO_THROTTLE_AND_REBALANCE"
                adjustments.append(f"{tier_name}: 高負荷検知につき自動負荷分散を実行")
            else:
                state["auto_mode"] = "AUTO_OPTIMAL_FLOW"
                adjustments.append(f"{tier_name}: 安定稼働を維持（{adjusted_latency}ms）")

        prosperity_score = round(max(0.0, min(100.0, 100.0 - (load_factor * 18.0))), 1)
        return {
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "prosperity_index": prosperity_score,
            "tiers": self.tiers,
            "auto_actions": adjustments,
        }


def main() -> None:
    economy = VirtualEconomyLedger()
    monitor = FourTierProsperityAutoMonitor()

    conv = economy.convert_points_to_coin(400.0)
    spend = economy.spend_coin_in_world(5.0, "ZOMBIE ATTACK ステージ拡張＆アバター装備解放")
    infra = monitor.run_prosperity_auto_cycle(load_factor=0.55)

    print(json.dumps({
        "conversion": conv,
        "usage": spend,
        "infrastructure_prosperity_auto": infra,
    }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()