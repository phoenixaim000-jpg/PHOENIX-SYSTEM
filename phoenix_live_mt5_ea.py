"""
phoenix_live_mt5_ea.py
PHOENIX-SYSTEM 向け 現実稼働用 FX/GOLD/BTC 自動売買 EA コアエンジン（MetaTrader 5 実発注・資金管理・市場ガード対応）

※指定されたGitHubリポジトリ（PHOENIX-SYSTEM）のURLは直接取得できなかったため、
  シグナル判定や銘柄切替ロジックの外側にある「現実のFX EA運用で必須となる実発注・口座監視・
  スプレッド/スリッページ/市場クローズ/ロット計算/重複ポジション制御」を補完する実装です。
"""

import time
import logging
import datetime
from dataclasses import dataclass
from typing import Optional, Dict, Any

import numpy as np
import pandas as pd

try:
    import MetaTrader5 as mt5
    MT5_AVAILABLE = True
except ImportError:
    MT5_AVAILABLE = False

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler("phoenix_live_mt5_ea.log", encoding="utf-8"),
        logging.StreamHandler()
    ]
)


@dataclass
class RiskConfig:
    magic_number: int = 20261202
    risk_per_trade: float = 0.01        # 1トレードあたりの許容損失率（口座残高の1%）
    max_total_positions: int = 3        # 同時保有ポジション上限
    max_spread_points: int = 60         # 許容最大スプレッド（ポイント単位）
    slippage_points: int = 20           # 許容最大スリッページ
    min_lot: float = 0.01
    max_lot: float = 10.0
    daily_max_loss_pct: float = 0.03    # 日次最大ドローダウン制限（口座残高の3%で新規停止）
    loop_interval_sec: int = 15


class PhoenixLiveMT5EA:
    def __init__(self, config: RiskConfig):
        self.cfg = config
        self.connected = False
        self.daily_start_equity: Optional[float] = None
        self.daily_lock_date: Optional[datetime.date] = None

        # 平日ベンチマークと候補、週末（土日の暗号資産CFD等）候補
        self.weekday_benchmark = "XAUUSD"
        self.weekday_candidates = ["XAUUSD", "NAS100", "BTCUSD", "GBPJPY"]
        self.weekend_candidates = ["BTCUSD", "ETHUSD"]

    def connect_mt5(
        self,
        login: Optional[int] = None,
        password: Optional[str] = None,
        server: Optional[str] = None,
        path: Optional[str] = None
    ) -> bool:
        if not MT5_AVAILABLE:
            logging.error("MetaTrader5 ライブラリがインストールされていません。`pip install MetaTrader5` を実行してください。")
            return False

        init_kwargs: Dict[str, Any] = {}
        if path:
            init_kwargs["path"] = path

        if not mt5.initialize(**init_kwargs):
            logging.error(f"MT5 初期化失敗: {mt5.last_error()}")
            self.connected = False
            return False

        if login and password and server:
            authorized = mt5.login(login=login, password=password, server=server)
            if not authorized:
                logging.error(f"MT5 口座ログイン失敗: {mt5.last_error()}")
                self.connected = False
                return False

        account_info = mt5.account_info()
        if account_info is None:
            logging.error("MT5 口座情報の取得に失敗しました。")
            self.connected = False
            return False

        self.connected = True
        logging.info(
            f"MT5 接続完了 | 口座: {account_info.login} | ブローカー: {account_info.server} | "
            f"残高: {account_info.balance:.2f} {account_info.currency} | 有効証拠金: {account_info.equity:.2f}"
        )
        return True

    def ensure_symbol_ready(self, symbol: str) -> bool:
        info = mt5.symbol_info(symbol)
        if info is None:
            logging.warning(f"シンボル [{symbol}] がブローカーで見つかりません。")
            return False
        if not info.visible:
            if not mt5.symbol_select(symbol, True):
                logging.warning(f"シンボル [{symbol}] の気配値表示有効化に失敗しました。")
                return False
        return True

    def is_market_open_for_symbol(self, symbol: str) -> bool:
        """
        TICK取得とスプレッドチェックにより、実際に約定可能な状態かを検証する。
        """
        tick = mt5.symbol_info_tick(symbol)
        info = mt5.symbol_info(symbol)
        if tick is None or info is None or tick.bid <= 0 or tick.ask <= 0:
            return False

        now_ts = datetime.datetime.now(datetime.timezone.utc).timestamp()
        if abs(now_ts - tick.time) > 120:
            logging.debug(f"[{symbol}] 最終ティックが古く市場クローズまたは配信停止の可能性があります。")
            return False

        spread_points = (tick.ask - tick.bid) / info.point
        if spread_points > self.cfg.max_spread_points:
            logging.warning(
                f"[{symbol}] スプレッド過大のため見送り: {spread_points:.1f} pts > 上限 {self.cfg.max_spread_points} pts"
            )
            return False

        return True

    def is_weekend_utc(self, now_utc: datetime.datetime) -> bool:
        weekday = now_utc.weekday()  # 4=金, 5=土, 6=日
        hour = now_utc.hour
        if weekday == 4 and hour >= 22:
            return True
        if weekday == 5:
            return True
        if weekday == 6 and hour < 22:
            return True
        return False

    def check_daily_drawdown_lock(self) -> bool:
        """
        日次損失上限に達していないか確認。Trueなら新規エントリーを停止。
        """
        acc = mt5.account_info()
        if acc is None:
            return True

        today = datetime.datetime.now(datetime.timezone.utc).date()
        if self.daily_lock_date != today or self.daily_start_equity is None:
            self.daily_lock_date = today
            self.daily_start_equity = acc.equity

        drawdown_ratio = (self.daily_start_equity - acc.equity) / max(self.daily_start_equity, 1e-9)
        if drawdown_ratio >= self.cfg.daily_max_loss_pct:
            logging.error(
                f"日次損失上限（{self.cfg.daily_max_loss_pct * 100:.1f}%）到達のため新規発注をロック中。"
                f" 基準証拠金: {self.daily_start_equity:.2f} / 現在証拠金: {acc.equity:.2f}"
            )
            return True
        return False

    def fetch_rates_df(self, symbol: str, timeframe=None, count: int = 120) -> Optional[pd.DataFrame]:
        if timeframe is None:
            timeframe = mt5.TIMEFRAME_M15

        rates = mt5.copy_rates_from_pos(symbol, timeframe, 0, count)
        if rates is None or len(rates) < 30:
            logging.warning(f"[{symbol}] 十分なレートデータを取得できませんでした。")
            return None

        df = pd.DataFrame(rates)
        df["time"] = pd.to_datetime(df["time"], unit="s", utc=True)
        return df

    def evaluate_momentum_and_signal(self, df: pd.DataFrame) -> Dict[str, Any]:
        high = df["high"]
        low = df["low"]
        close = df["close"]

        tr = pd.concat([
            high - low,
            (high - close.shift(1)).abs(),
            (low - close.shift(1)).abs()
        ], axis=1).max(axis=1)

        atr = tr.rolling(14).mean().iloc[-1]
        price = float(close.iloc[-1])
        if pd.isna(atr) or atr <= 0 or price <= 0:
            return {"score": 0.0, "signal": "HOLD", "atr": 0.0, "price": price}

        atr_pct = (atr / price) * 100.0
        ema_fast = close.ewm(span=9, adjust=False).mean().iloc[-1]
        ema_slow = close.ewm(span=21, adjust=False).mean().iloc[-1]
        trend_strength = abs(ema_fast - ema_slow) / atr
        move_5bar_pct = abs(price - close.iloc[-6]) / max(float(close.iloc[-6]), 1e-9) * 100.0

        score = (atr_pct * 10.0) * (1.0 + trend_strength) + (move_5bar_pct * 5.0)

        signal = "HOLD"
        if ema_fast > ema_slow and price > ema_fast:
            signal = "BUY"
        elif ema_fast < ema_slow and price < ema_fast:
            signal = "SELL"

        return {
            "score": float(score),
            "signal": signal,
            "atr": float(atr),
            "price": price
        }

    def calculate_lot_size(self, symbol: str, sl_distance_price: float) -> float:
        """
        口座残高・許容リスク率・ストップロス幅・ブローカーのロット仕様から実ロットを計算
        """
        acc = mt5.account_info()
        info = mt5.symbol_info(symbol)
        if acc is None or info is None or sl_distance_price <= 0:
            return self.cfg.min_lot

        risk_money = acc.balance * self.cfg.risk_per_trade
        if info.trade_tick_size <= 0 or info.trade_tick_value <= 0:
            return self.cfg.min_lot

        value_per_price_unit_1lot = info.trade_tick_value / info.trade_tick_size
        loss_per_1lot = sl_distance_price * value_per_price_unit_1lot
        if loss_per_1lot <= 0:
            return self.cfg.min_lot

        raw_lot = risk_money / loss_per_1lot
        step = info.volume_step if info.volume_step > 0 else 0.01
        lot = np.floor(raw_lot / step) * step
        lot = max(info.volume_min, min(info.volume_max, lot))
        lot = max(self.cfg.min_lot, min(self.cfg.max_lot, lot))
        return round(float(lot), 4)

    def has_open_position_on_symbol(self, symbol: str) -> bool:
        positions = mt5.positions_get(symbol=symbol)
        if positions is None:
            return False
        return any(p.magic == self.cfg.magic_number for p in positions)

    def total_ea_positions_count(self) -> int:
        positions = mt5.positions_get()
        if positions is None:
            return 0
        return sum(1 for p in positions if p.magic == self.cfg.magic_number)

    def send_market_order(self, symbol: str, signal: str, atr: float) -> bool:
        if signal not in ("BUY", "SELL"):
            return False

        if self.has_open_position_on_symbol(symbol):
            logging.info(f"[{symbol}] 同一マジックナンバーの既存ポジション保有中のため新規エントリーを見送り。")
            return False

        if self.total_ea_positions_count() >= self.cfg.max_total_positions:
            logging.info(f"同時保有上限（{self.cfg.max_total_positions}件）に達しているため新規エントリーを見送り。")
            return False

        tick = mt5.symbol_info_tick(symbol)
        info = mt5.symbol_info(symbol)
        if tick is None or info is None:
            return False

        sl_distance = atr * 1.5
        tp_distance = atr * 3.75
        lot = self.calculate_lot_size(symbol, sl_distance)

        if signal == "BUY":
            order_type = mt5.ORDER_TYPE_BUY
            price = tick.ask
            sl = price - sl_distance
            tp = price + tp_distance
        else:
            order_type = mt5.ORDER_TYPE_SELL
            price = tick.bid
            sl = price + sl_distance
            tp = price - tp_distance

        digits = info.digits
        request = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": lot,
            "type": order_type,
            "price": round(float(price), digits),
            "sl": round(float(sl), digits),
            "tp": round(float(tp), digits),
            "deviation": self.cfg.slippage_points,
            "magic": self.cfg.magic_number,
            "comment": "PHOENIX_LIVE_EA",
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": mt5.ORDER_FILLING_IOC,
        }

        result = mt5.order_send(request)
        if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
            code = result.retcode if result else "None"
            comment = result.comment if result else str(mt5.last_error())
            logging.error(f"[{symbol}] 注文送信失敗 | retcode={code} | comment={comment}")
            return False

        logging.info(
            f"[{symbol}] 約定完了 | {signal} | Lot={lot} | Price={result.price} | "
            f"SL={request['sl']} | TP={request['tp']} | Ticket={result.order}"
        )
        return True

    def select_target_symbol(self, is_weekend: bool) -> Optional[tuple]:
        candidates = self.weekend_candidates if is_weekend else self.weekday_candidates
        available = []

        for sym in candidates:
            if not self.ensure_symbol_ready(sym):
                continue
            if not self.is_market_open_for_symbol(sym):
                continue
            df = self.fetch_rates_df(sym)
            if df is None:
                continue
            metrics = self.evaluate_momentum_and_signal(df)
            available.append((sym, metrics))

        if not available:
            return None

        if is_weekend:
            best_sym, best_m = max(available, key=lambda x: x[1]["score"])
            return best_sym, best_m

        gold_entry = next((item for item in available if item[0] == self.weekday_benchmark), None)
        best_sym, best_m = available[0]

        if gold_entry is not None:
            gold_sym, gold_m = gold_entry
            best_sym, best_m = gold_sym, gold_m
            for sym, m in available:
                if sym == gold_sym:
                    continue
                if m["signal"] != "HOLD" and m["score"] > gold_m["score"] * 1.15:
                    if m["score"] > best_m["score"]:
                        best_sym, best_m = sym, m
        else:
            best_sym, best_m = max(available, key=lambda x: x[1]["score"])

        return best_sym, best_m

    def run_cycle(self):
        if not self.connected:
            return
        if self.check_daily_drawdown_lock():
            return

        now_utc = datetime.datetime.now(datetime.timezone.utc)
        weekend = self.is_weekend_utc(now_utc)
        selection = self.select_target_symbol(weekend)

        if selection is None:
            logging.info("現在、取引条件を満たす稼働対象銘柄がありません。")
            return

        sym, metrics = selection
        logging.info(
            f"選定銘柄=[{sym}] (Weekend={weekend}) | Signal={metrics['signal']} | "
            f"Score={metrics['score']:.2f} | Price={metrics['price']}"
        )
        if metrics["signal"] != "HOLD":
            self.send_market_order(sym, metrics["signal"], metrics["atr"])

    def run_forever(self):
        logging.info("PHOENIX Live MT5 EA 監視ループ開始")
        try:
            while True:
                self.run_cycle()
                time.sleep(self.cfg.loop_interval_sec)
        except KeyboardInterrupt:
            logging.info("ユーザー操作により停止しました。")
        finally:
            if MT5_AVAILABLE:
                mt5.shutdown()
                logging.info("MT5 接続をクリーンシャットダウンしました。")


if __name__ == "__main__":
    cfg = RiskConfig(
        magic_number=20261202,
        risk_per_trade=0.01,
        max_total_positions=3,
        max_spread_points=60,
        slippage_points=20,
        daily_max_loss_pct=0.03,
        loop_interval_sec=15
    )
    ea = PhoenixLiveMT5EA(config=cfg)
    if ea.connect_mt5():
        ea.run_forever()
