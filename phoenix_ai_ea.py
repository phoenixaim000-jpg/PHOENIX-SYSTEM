"""
PHOENIX AI EA - Multi-Asset Volatility & Weekend Crypto Switching Trading Bot
Target: Prioritizes assets with higher momentum/volatility expansion than GOLD (XAU/USD) on weekdays,
        and automatically switches to 24/7 crypto pairs (e.g., BTC/USDT, ETH/USDT, SOL/USDT) on weekends.
"""

import time
import datetime
import logging
import numpy as np
import pandas as pd

# 外部取引所・ブローカー連携用ライブラリ（実運用時は ccxt や MetaTrader5 をインポートして使用）
# import ccxt
# import MetaTrader5 as mt5

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler()]
)

class PhoenixAIEA:
    def __init__(self, risk_per_trade: float = 0.02, check_interval_sec: int = 60):
        self.risk_per_trade = risk_per_trade
        self.check_interval_sec = check_interval_sec
        
        # 平日監視対象（GOLDを基準とし、それ以上の伸び幅＝ATR比率・モメンタムを持つ銘柄を優先）
        self.weekday_benchmark = "XAU/USD"
        self.weekday_candidates = ["XAU/USD", "NAS100", "US30", "BTC/USDT", "SOL/USDT", "GBP/JPY"]
        
        # 土日監視対象（24時間365日取引可能な暗号資産ペア）
        self.weekend_candidates = ["BTC/USDT", "ETH/USDT", "SOL/USDT"]
        
        self.active_positions = {}

    def is_weekend(self, now_utc: datetime.datetime) -> bool:
        """
        FX・貴金属市場がクローズする週末判定（UTC基準：金曜22:00 〜 日曜22:00）
        """
        weekday = now_utc.weekday()  # 0:月曜 ... 4:金曜, 5:土曜, 6:日曜
        hour = now_utc.hour
        if weekday == 4 and hour >= 22:
            return True
        if weekday == 5:
            return True
        if weekday == 6 and hour < 22:
            return True
        return False

    def fetch_ohlcv(self, symbol: str, timeframe: str = "15m", limit: int = 100) -> pd.DataFrame:
        """
        価格データ（OHLCV）を取得するインターフェース。
        ※実運用時は ccxt (Binance/Bybit等) や MetaTrader5 API のデータ取得処理に置き換えてください。
        """
        # シミュレーション用のダミーデータ生成（動作確認用）
        np.random.seed(int(time.time()) % 10000 + sum(ord(c) for c in symbol))
        base_price = 2650.0 if "XAU" in symbol else (95000.0 if "BTC" in symbol else 200.0)
        volatility = 0.004 if "XAU" in symbol else 0.008
        
        returns = np.random.normal(0.0002, volatility, limit)
        close = base_price * np.cumprod(1 + returns)
        high = close * (1 + np.abs(np.random.normal(0, volatility * 0.6, limit)))
        low = close * (1 - np.abs(np.random.normal(0, volatility * 0.6, limit)))
        open_p = np.roll(close, 1)
        open_p[0] = base_price
        volume = np.random.uniform(100, 5000, limit)
        
        return pd.DataFrame({
            "open": open_p,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume
        })

    def calculate_expansion_score(self, df: pd.DataFrame) -> dict:
        """
        伸び幅（ボラティリティ拡大率・トレンド強度・モメンタム）をAIスコア化
        """
        # 1. ATR (Average True Range) による正規化ボラティリティ（伸び幅比率 %）
        tr1 = df["high"] - df["low"]
        tr2 = (df["high"] - df["close"].shift(1)).abs()
        tr3 = (df["low"] - df["close"].shift(1)).abs()
        tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
        atr_14 = tr.rolling(14).mean().iloc[-1]
        current_price = df["close"].iloc[-1]
        atr_pct = (atr_14 / current_price) * 100  # 価格に対する平均値幅（%）

        # 2. 短期・中期EMAによるトレンド方向と乖離率
        ema_fast = df["close"].ewm(span=9, adjust=False).mean().iloc[-1]
        ema_slow = df["close"].ewm(span=21, adjust=False).mean().iloc[-1]
        trend_strength = abs(ema_fast - ema_slow) / atr_14 if atr_14 > 0 else 0

        # 3. 直近ローソク足のモメンタム（伸び幅の加速率）
        recent_move_pct = abs(df["close"].iloc[-1] - df["close"].iloc[-5]) / df["close"].iloc[-5] * 100

        # 総合伸び幅スコア（ATR% × トレンド強度 + 直近加速率）
        expansion_score = (atr_pct * 10.0) * (1.0 + trend_strength) + (recent_move_pct * 5.0)
        
        signal = "HOLD"
        if ema_fast > ema_slow and df["close"].iloc[-1] > ema_fast:
            signal = "BUY"
        elif ema_fast < ema_slow and df["close"].iloc[-1] < ema_fast:
            signal = "SELL"

        return {
            "price": current_price,
            "atr_pct": atr_pct,
            "trend_strength": trend_strength,
            "recent_move_pct": recent_move_pct,
            "expansion_score": expansion_score,
            "signal": signal,
            "atr_value": atr_14
        }

    def select_best_asset(self, is_weekend_mode: bool) -> tuple:
        """
        市場状況に応じて最も伸び幅が期待できる通貨・銘柄を自動選定
        """
        if is_weekend_mode:
            logging.info("【週末モード稼働】土日取引可能な仮想通貨ペア（BTC/USDT等）から最適銘柄を選定します。")
            candidates = self.weekend_candidates
            scores = {}
            for sym in candidates:
                df = self.fetch_ohlcv(sym)
                scores[sym] = self.calculate_expansion_score(df)
            
            best_sym = max(scores, key=lambda s: scores[s]["expansion_score"])
            return best_sym, scores[best_sym]

        else:
            logging.info("【平日モード稼働】GOLD(XAU/USD)の伸び幅を基準に、上回る銘柄があれば優先選択します。")
            gold_df = self.fetch_ohlcv(self.weekday_benchmark)
            gold_metrics = self.calculate_expansion_score(gold_df)
            gold_score = gold_metrics["expansion_score"]
            
            best_sym = self.weekday_benchmark
            best_metrics = gold_metrics

            for sym in self.weekday_candidates:
                if sym == self.weekday_benchmark:
                    continue
                df = self.fetch_ohlcv(sym)
                metrics = self.calculate_expansion_score(df)
                
                # GOLD以上の伸び幅スコア（1.1倍以上の優位性）がある場合のみ優先切り替え
                if metrics["expansion_score"] > gold_score * 1.10 and metrics["signal"] != "HOLD":
                    if metrics["expansion_score"] > best_metrics["expansion_score"]:
                        best_sym = sym
                        best_metrics = metrics

            if best_sym != self.weekday_benchmark:
                logging.info(f"★ GOLD以上の伸び幅を検知！優先銘柄を [{best_sym}] に切り替えました (Score: {best_metrics['expansion_score']:.2f} vs GOLD: {gold_score:.2f})")
            else:
                logging.info(f"★ 基準銘柄 [{self.weekday_benchmark}] を維持します (Score: {gold_score:.2f})")

            return best_sym, best_metrics

    def execute_trade(self, symbol: str, metrics: dict):
        """
        ATRベースの動的ストップロス(SL)・テイクプロフィット(TP)を設定してエントリー判定
        """
        signal = metrics["signal"]
        price = metrics["price"]
        atr = metrics["atr_value"]

        if signal == "HOLD":
            logging.info(f"[{symbol}] 明確なトレンド発生待ち（HOLD）")
            return

        # 伸び幅を最大限に取るリスクリワード比 1 : 2.5 設定
        if signal == "BUY":
            sl = price - (atr * 1.5)
            tp = price + (atr * 3.75)
        else:
            sl = price + (atr * 1.5)
            tp = price - (atr * 3.75)

        logging.info(
            f"【エントリー実行シグナル】銘柄: {symbol} | 方向: {signal} | "
            f"現在値: {price:.4f} | SL: {sl:.4f} | TP: {tp:.4f} | 伸び幅スコア: {metrics['expansion_score']:.2f}"
        )
        # ※実運用時はここに取引所API（ccxt.create_order や mt5.order_send）を実装

    def run_once(self):
        now_utc = datetime.datetime.now(datetime.timezone.utc)
        weekend = self.is_weekend(now_utc)
        target_symbol, metrics = self.select_best_asset(weekend)
        self.execute_trade(target_symbol, metrics)

    def start(self, max_cycles: int = None):
        logging.info("=== PHOENIX AI EA 起動 ===")
        cycle = 0
        try:
            while True:
                self.run_once()
                cycle += 1
                if max_cycles and cycle >= max_cycles:
                    break
                time.sleep(self.check_interval_sec)
        except KeyboardInterrupt:
            logging.info("=== PHOENIX AI EA 停止 ===")

if __name__ == "__main__":
    # テスト実行（1回のみスキャンして結果を表示。連続稼働時は max_cycles=None に変更）
    ea = PhoenixAIEA(risk_per_trade=0.02, check_interval_sec=60)
    ea.start(max_cycles=1)
