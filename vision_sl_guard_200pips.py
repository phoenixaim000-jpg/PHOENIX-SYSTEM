from dataclasses import dataclass
from typing import Optional


@dataclass
class PositionState:
    symbol: str
    direction: str  # "LONG" または "SHORT"
    entry_price: float
    tp_price: float
    sl_price: float
    pip_size: float = 0.01  # 例: USD/JPY や XAU/USD の0.01単位（EUR/USD等は 0.0001）
    max_favorable_pips: float = 0.0
    is_open: bool = True


class VisionScalpSLGuard:
    """
    VISION FX AI EA 向け:
    - 200pips到達時の利確決済判定（連続発生も許容）
    - TP未達で押し戻される際のSL引き上げによるマイナス縮小ロジック
    """

    def __init__(
        self,
        force_tp_pips: float = 200.0,
        trail_trigger_pips: float = 120.0,  # SL引き上げを開始する含み益ライン
        lock_min_pips: float = 20.0,  # 最低限残したいプラス幅（マイナス縮小・建値超え）
        step_pips: float = 20.0,  # 伸びた分に応じてSLを詰める刻み幅
    ):
        self.force_tp_pips = force_tp_pips
        self.trail_trigger_pips = trail_trigger_pips
        self.lock_min_pips = lock_min_pips
        self.step_pips = step_pips

    def calc_pips(self, pos: PositionState, price: float) -> float:
        if pos.direction.upper() == "LONG":
            return (price - pos.entry_price) / pos.pip_size
        elif pos.direction.upper() == "SHORT":
            return (pos.entry_price - price) / pos.pip_size
        raise ValueError("direction は 'LONG' または 'SHORT' を指定してください")

    def pips_to_price(self, pos: PositionState, pips_from_entry: float) -> float:
        if pos.direction.upper() == "LONG":
            return pos.entry_price + (pips_from_entry * pos.pip_size)
        return pos.entry_price - (pips_from_entry * pos.pip_size)

    def update_and_check(
        self, pos: PositionState, current_price: float, regime: str = "RANGE"
    ) -> dict:
        """
        毎ティック／足更新時に呼び出し、SL調整と決済判定を行う。
        戻り値:
          action: "HOLD" | "SL_UPDATED" | "CLOSE_200PIPS" | "CLOSE_TP" | "CLOSE_SL"
        """
        if not pos.is_open:
            return {"action": "HOLD", "reason": "ポジションクローズ済み"}

        current_pips = self.calc_pips(pos, current_price)
        if current_pips > pos.max_favorable_pips:
            pos.max_favorable_pips = current_pips

        # 1. 200pips到達（または超過）時は利確決済
        if current_pips >= self.force_tp_pips:
            pos.is_open = False
            return {
                "action": "CLOSE_200PIPS",
                "regime": regime,
                "close_price": current_price,
                "pips": round(current_pips, 2),
                "reason": f"{regime}相場で {self.force_tp_pips} pips 到達につき利確決済",
            }

        # 2. 通常TP到達判定
        tp_hit = (
            current_price >= pos.tp_price
            if pos.direction.upper() == "LONG"
            else current_price <= pos.tp_price
        )
        if tp_hit:
            pos.is_open = False
            return {
                "action": "CLOSE_TP",
                "regime": regime,
                "close_price": current_price,
                "pips": round(current_pips, 2),
                "reason": "設定TP到達につき利確決済",
            }

        # 3. TPに届かず押し戻される前に、最大到達pipsに応じてSLを引き上げ（マイナス縮小）
        sl_updated = False
        if pos.max_favorable_pips >= self.trail_trigger_pips:
            # 例: 最大150pips伸びたら、少なくとも +20pips〜段階的にSLを引き上げる
            excess = max(0.0, pos.max_favorable_pips - self.trail_trigger_pips)
            steps = int(excess // self.step_pips)
            target_sl_pips = self.lock_min_pips + (steps * self.step_pips)
            # 200pips手前を超えないよう上限を制限
            target_sl_pips = min(target_sl_pips, self.force_tp_pips - 10.0)
            new_sl_price = self.pips_to_price(pos, target_sl_pips)

            if pos.direction.upper() == "LONG" and new_sl_price > pos.sl_price:
                pos.sl_price = round(new_sl_price, 5)
                sl_updated = True
            elif pos.direction.upper() == "SHORT" and new_sl_price < pos.sl_price:
                pos.sl_price = round(new_sl_price, 5)
                sl_updated = True

        # 4. 現在のSL到達判定
        sl_hit = (
            current_price <= pos.sl_price
            if pos.direction.upper() == "LONG"
            else current_price >= pos.sl_price
        )
        if sl_hit:
            pos.is_open = False
            final_pips = self.calc_pips(pos, pos.sl_price)
            return {
                "action": "CLOSE_SL",
                "regime": regime,
                "close_price": pos.sl_price,
                "pips": round(final_pips, 2),
                "reason": "調整済みSL到達（マイナス縮小・利益保護決済）",
            }

        if sl_updated:
            return {
                "action": "SL_UPDATED",
                "regime": regime,
                "new_sl": pos.sl_price,
                "current_pips": round(current_pips, 2),
                "max_pips": round(pos.max_favorable_pips, 2),
                "reason": "TP未達での逆行に備えSLを引き上げ",
            }

        return {
            "action": "HOLD",
            "regime": regime,
            "current_pips": round(current_pips, 2),
            "sl_price": pos.sl_price,
        }


# --- 動作確認用サンプル ---
if __name__ == "__main__":
    guard = VisionScalpSLGuard(
        force_tp_pips=200.0,
        trail_trigger_pips=120.0,
        lock_min_pips=20.0,
        step_pips=20.0,
    )

    # 例: エントリー150.00、初期TP=152.50(+250pips)、初期SL=149.00(-100pips)
    pos = PositionState(
        symbol="USDJPY",
        direction="LONG",
        entry_price=150.00,
        tp_price=152.50,
        sl_price=149.00,
        pip_size=0.01,
    )

    ticks = [
        (151.30, "LARGE_RANGE"),  # +130pips -> SLが +20pips (150.20) へ引き上げ
        (151.60, "BUBBLE"),  # +160pips -> SLが +40pips (150.40) へ引き上げ
        (150.35, "CRASH"),  # TP(250pips)未達で急落 -> 引き上げ済みのSL(150.40)手前〜到達でマイナス回避
    ]

    for price, regime in ticks:
        res = guard.update_and_check(pos, price, regime=regime)
        print(price, regime, "->", res)
        if not pos.is_open:
            break
