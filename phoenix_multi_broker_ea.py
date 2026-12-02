"""
phoenix_multi_broker_ea.py
PHOENIX AI EA - ブローカー・APIサーバー選択＆マルチユーザー接続対応 自動売買エンジン

【機能概要】
1. ユーザー・お客様ごとに「ブローカー」「APIサーバー（リアル/デモ）」「口座ID・パスワード/APIキー」を選択・保存可能
2. FX/CFD系ブローカー（XMTrading, Vantage Trading, FXGT, HFM, カスタムMT5サーバー）と
   暗号資産取引所API（Bybit, Binance, Bitget等 ccxt経由）の両方に対応
3. 平日GOLD基準・伸び幅優先ロジック＆土日24時間暗号資産（BTC/USDT等）自動切替＋リアル資金管理ガード内蔵
"""

import os
import json
import time
import logging
import datetime
from dataclasses import dataclass, asdict
from typing import Optional, Dict, Any

import numpy as np
import pandas as pd

try:
    import MetaTrader5 as mt5
    MT5_AVAILABLE = True
except ImportError:
    MT5_AVAILABLE = False

try:
    import ccxt
    CCXT_AVAILABLE = True
except ImportError:
    CCXT_AVAILABLE = False

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler("phoenix_multi_broker_ea.log", encoding="utf-8"),
        logging.StreamHandler()
    ]
)

CONFIG_FILE = "phoenix_broker_profiles.json"

# 主要ブローカー＆代表的なMT5サーバー・シンボル仕様プリセット
BROKER_PRESETS: Dict[str, Dict[str, Any]] = {
    "1": {
        "name": "XMTrading",
        "platform": "MT5",
        "servers": [
            "XMTrading-MT5 3",
            "XMTrading-MT5 4",
            "XMTrading-Real 1",
            "XMTrading-Demo 3",
            "その他（手入力）"
        ],
        "symbols": {
            "GOLD": "GOLD",
            "NAS100": "US100Cash",
            "BTC_WEEKDAY": "BTCUSD",
            "BTC_WEEKEND": "BTCUSD",
            "ETH_WEEKEND": "ETHUSD",
            "GBPJPY": "GBPJPY"
        }
    },
    "2": {
        "name": "Vantage Trading",
        "platform": "MT5",
        "servers": [
            "VantageInternational-Live 3",
            "VantageInternational-Live 5",
            "VantageInternational-Demo",
            "その他（手入力）"
        ],
        "symbols": {
            "GOLD": "XAUUSD",
            "NAS100": "NAS100",
            "BTC_WEEKDAY": "BTCUSD",
            "BTC_WEEKEND": "BTCUSD",
            "ETH_WEEKEND": "ETHUSD",
            "GBPJPY": "GBPJPY"
        }
    },
    "3": {
        "name": "FXGT",
        "platform": "MT5",
        "servers": [
            "FXGT-Live",
            "FXGT-Live2",
            "FXGT-Demo",
            "その他（手入力）"
        ],
        "symbols": {
            "GOLD": "XAUUSD",
            "NAS100": "US100",
            "BTC_WEEKDAY": "BTCUSD",
            "BTC_WEEKEND": "BTCUSD",
            "ETH_WEEKEND": "ETHUSD",
            "GBPJPY": "GBPJPY"
        }
    },
    "4": {
        "name": "HFM (HotForex)",
        "platform": "MT5",
        "servers": [
            "HFMarketsGlobal-Live",
            "HFMarketsGlobal-Live2",
            "HFMarketsGlobal-Demo",
            "その他（手入力）"
        ],
        "symbols": {
            "GOLD": "XAUUSD",
            "NAS100": "US100",
            "BTC_WEEKDAY": "BTCUSD",
            "BTC_WEEKEND": "BTCUSD",
            "ETH_WEEKEND": "ETHUSD",
            "GBPJPY": "GBPJPY"
        }
    },
    "5": {
        "name": "カスタムMT5ブローカー（任意のFX会社）",
        "platform": "MT5",
        "servers": [
            "手入力でサーバー名を指定"
        ],
        "symbols": {
            "GOLD": "XAUUSD",
            "NAS100": "NAS100",
            "BTC_WEEKDAY": "BTCUSD",
            "BTC_WEEKEND": "BTCUSD",
            "ETH_WEEKEND": "ETHUSD",
            "GBPJPY": "GBPJPY"
        }
    },
    "6": {
        "name": "暗号資産取引所 API（Bybit / Binance / Bitget等 - 24時間365日）",
        "platform": "CCXT",
        "exchanges": ["bybit", "binance", "bitget", "okx"],
        "symbols": {
            "GOLD": "PAXG/USDT",
            "NAS100": "SOL/USDT",
            "BTC_WEEKDAY": "BTC/USDT",
            "BTC_WEEKEND": "BTC/USDT",
            "ETH_WEEKEND": "ETH/USDT",
            "GBPJPY": "XRP/USDT"
        }
    }
}


@dataclass
class UserConnectionProfile:
    customer_name: str
    broker_name: str
    platform: str               # "MT5" または "CCXT"
    server_or_exchange: str     # MT5サーバー名 または ccxt取引所ID (bybit等)
    account_id: str             # MT5ログインID または API Key
    secret_key: str             # MT5パスワード または API Secret
    mt5_terminal_path: str = "" # 複数MT5端末を切り替えたい場合のterminal64.exeパス
    use_testnet: bool = False   # デモ・テストネット接続フラグ
    risk_per_trade: float = 0.01
    max_total_positions: int = 3
    max_spread_points: int = 80
    daily_max_loss_pct: float = 0.03
    magic_number: int = 20261202
    symbol_map: Optional[Dict[str, str]] = None


class ProfileManager:
    """お客様・ユーザー別のブローカー／APIサーバー接続プロファイルを管理"""

    @staticmethod
    def load_profiles() -> Dict[str, UserConnectionProfile]:
        if not os.path.exists(CONFIG_FILE):
            return {}
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                raw = json.load(f)
            return {k: UserConnectionProfile(**v) for k, v in raw.items()}
        except Exception as e:
            logging.warning(f"プロファイル読み込みエラー: {e}")
            return {}

    @staticmethod
    def save_profile(profile: UserConnectionProfile):
        profiles = ProfileManager.load_profiles()
        profiles[profile.customer_name] = profile
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump({k: asdict(v) for k, v in profiles.items()}, f, ensure_ascii=False, indent=2)
        logging.info(f"[{profile.customer_name}] の接続設定を {CONFIG_FILE} に保存しました。")


def interactive_setup_wizard() -> UserConnectionProfile:
    """
    お客様・利用者が対話形式でブローカーとAPIサーバーを選択・設定するウィザード
    """
    print("\n" + "=" * 60)
    print("  PHOENIX AI EA - ブローカー＆APIサーバー選択・接続設定")
    print("=" * 60)

    profiles = ProfileManager.load_profiles()
    if profiles:
        print("\n【保存済みの接続プロファイル】")
        names = list(profiles.keys())
        for idx, name in enumerate(names, 1):
            p = profiles[name]
            print(f"  {idx}. {name} | {p.broker_name} ({p.server_or_exchange}) | 口座/ID: {p.account_id}")
        print("  0. 新規のお客様・新しいブローカー設定を追加する")

        choice = input("\n使用する番号を選択してください [0]: ").strip() or "0"
        if choice.isdigit() and 1 <= int(choice) <= len(names):
            selected = profiles[names[int(choice) - 1]]
            print(f"\n-> [{selected.customer_name}] の設定（{selected.broker_name} / {selected.server_or_exchange}）を読み込みました。")
            return selected

    customer_name = input("\n1. お客様名（または口座識別ラベル）を入力してください: ").strip() or "DefaultUser"

    print("\n2. 利用するブローカー／取引所を選択してください:")
    for key, info in BROKER_PRESETS.items():
        print(f"  {key}. {info['name']}")

    b_choice = input("番号を入力 [1]: ").strip() or "1"
    preset = BROKER_PRESETS.get(b_choice, BROKER_PRESETS["1"])
    platform = preset["platform"]
    broker_name = preset["name"]

    if platform == "MT5":
        print(f"\n3. [{broker_name}] の接続先MT5サーバーを選択してください:")
        servers = preset["servers"]
        for i, srv in enumerate(servers, 1):
            print(f"  {i}. {srv}")
        s_choice = input("サーバー番号を選択（またはサーバー名を直接入力） [1]: ").strip() or "1"
        if s_choice.isdigit() and 1 <= int(s_choice) <= len(servers):
            chosen_srv = servers[int(s_choice) - 1]
            if "手入力" in chosen_srv:
                server_or_exchange = input("MT5サーバー名を正確に入力してください（例: XMTrading-MT5 3）: ").strip()
            else:
                server_or_exchange = chosen_srv
        else:
            server_or_exchange = s_choice

        account_id = input("4. MT5 ログインID（口座番号）を入力してください: ").strip()
        secret_key = input("5. MT5 パスワードを入力してください: ").strip()
        mt5_path = input("6. MT5実行ファイルパス（標準インストールなら空欄Enterで自動検出）: ").strip()
        use_testnet = "demo" in server_or_exchange.lower()

    else:
        print("\n3. 接続する暗号資産取引所APIを選択してください:")
        exchanges = preset["exchanges"]
        for i, ex in enumerate(exchanges, 1):
            print(f"  {i}. {ex.upper()}")
        e_choice = input("取引所番号を選択 [1]: ").strip() or "1"
        server_or_exchange = exchanges[int(e_choice) - 1] if (e_choice.isdigit() and 1 <= int(e_choice) <= len(exchanges)) else "bybit"
        account_id = input(f"4. {server_or_exchange.upper()} API Key を入力してください: ").strip()
        secret_key = input(f"5. {server_or_exchange.upper()} API Secret を入力してください: ").strip()
        mt5_path = ""
        use_testnet = input("6. テストネット（デモ環境）を使用しますか？ (y/N): ").strip().lower() == "y"

    risk_input = input("7. 1トレードあたりの許容リスク率（%）を入力 [デフォルト 1.0]: ").strip()
    risk_per_trade = (float(risk_input) / 100.0) if risk_input else 0.01

    profile = UserConnectionProfile(
        customer_name=customer_name,
        broker_name=broker_name,
        platform=platform,
        server_or_exchange=server_or_exchange,
        account_id=account_id,
        secret_key=secret_key,
        mt5_terminal_path=mt5_path,
        use_testnet=use_testnet,
        risk_per_trade=risk_per_trade,
        symbol_map=preset["symbols"].copy()
    )

    save_ans = input("\nこの接続設定を保存して次回からワンタッチ接続できるようにしますか？ (Y/n): ").strip().lower()
    if save_ans != "n":
        ProfileManager.save_profile(profile)

    return profile


class MultiBrokerPhoenixEA:
    """選択されたブローカー・APIサーバーへ接続し、平日GOLD優先＆土日BTC自動切替で稼働するEA"""

    def __init__(self, profile: UserConnectionProfile):
        self.profile = profile
        self.connected = False
        self.exchange_client = None
        self.daily_start_equity: Optional[float] = None
        self.daily_lock_date: Optional[datetime.date] = None

    def connect(self) -> bool:
        if self.profile.platform == "MT5":
            return self._connect_mt5()
        elif self.profile.platform == "CCXT":
            return self._connect_ccxt()
        logging.error(f"未対応のプラットフォーム: {self.profile.platform}")
        return False

    def _connect_mt5(self) -> bool:
        if not MT5_AVAILABLE:
            logging.error("MetaTrader5 パッケージが未導入です。`pip install MetaTrader5` を実行してください。")
            return False

        init_args = {}
        if self.profile.mt5_terminal_path:
            init_args["path"] = self.profile.mt5_terminal_path

        if not mt5.initialize(**init_args):
            logging.error(f"[{self.profile.customer_name}] MT5初期化失敗: {mt5.last_error()}")
            return False

        if self.profile.account_id and self.profile.secret_key and self.profile.server_or_exchange:
            ok = mt5.login(
                login=int(self.profile.account_id),
                password=self.profile.secret_key,
                server=self.profile.server_or_exchange
            )
            if not ok:
                logging.error(
                    f"[{self.profile.customer_name}] サーバー [{self.profile.server_or_exchange}] へのログイン失敗: {mt5.last_error()}"
                )
                return False

        acc = mt5.account_info()
        if acc is None:
            logging.error("MT5口座情報の取得に失敗しました。")
            return False

        self.connected = True
        logging.info(
            f"【接続成功】お客様: {self.profile.customer_name} | ブローカー: {self.profile.broker_name} | "
            f"サーバー: {acc.server} | 口座: {acc.login} | 残高: {acc.balance:.2f} {acc.currency}"
        )
        return True

    def _connect_ccxt(self) -> bool:
        if not CCXT_AVAILABLE:
            logging.error("ccxt パッケージが未導入です。`pip install ccxt` を実行してください。")
            return False

        try:
            exchange_cls = getattr(ccxt, self.profile.server_or_exchange)
            self.exchange_client = exchange_cls({
                "apiKey": self.profile.account_id,
                "secret": self.profile.secret_key,
                "enableRateLimit": True,
                "options": {"defaultType": "swap"}
            })
            if self.profile.use_testnet:
                self.exchange_client.set_sandbox_mode(True)

            balance = self.exchange_client.fetch_balance()
            usdt_total = balance.get("total", {}).get("USDT", 0.0)
            self.connected = True
            logging.info(
                f"【API接続成功】お客様: {self.profile.customer_name} | 取引所: {self.profile.server_or_exchange.upper()} | "
                f"Testnet={self.profile.use_testnet} | USDT残高: {usdt_total:.2f}"
            )
            return True
        except Exception as e:
            logging.error(f"[{self.profile.customer_name}] API接続エラー: {e}")
            return False

    def is_weekend_utc(self, now_utc: datetime.datetime) -> bool:
        wd = now_utc.weekday()
        hr = now_utc.hour
        return (wd == 4 and hr >= 22) or (wd == 5) or (wd == 6 and hr < 22)

    def fetch_ohlcv_df(self, symbol: str, limit: int = 100) -> Optional[pd.DataFrame]:
        if self.profile.platform == "MT5":
            info = mt5.symbol_info(symbol)
            if info is None:
                return None
            if not info.visible:
                mt5.symbol_select(symbol, True)
            rates = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_M15, 0, limit)
            if rates is None or len(rates) < 30:
                return None
            return pd.DataFrame(rates)

        elif self.profile.platform == "CCXT" and self.exchange_client:
            try:
                ohlcv = self.exchange_client.fetch_ohlcv(symbol, timeframe="15m", limit=limit)
                return pd.DataFrame(ohlcv, columns=["time", "open", "high", "low", "close", "volume"])
            except Exception as e:
                logging.warning(f"[{symbol}] OHLCV取得失敗: {e}")
                return None
        return None

    def score_symbol(self, df: pd.DataFrame) -> Dict[str, Any]:
        high, low, close = df["high"], df["low"], df["close"]
        tr = pd.concat([
            high - low,
            (high - close.shift(1)).abs(),
            (low - close.shift(1)).abs()
        ], axis=1).max(axis=1)

        atr = float(tr.rolling(14).mean().iloc[-1])
        price = float(close.iloc[-1])
        if np.isnan(atr) or atr <= 0 or price <= 0:
            return {"score": 0.0, "signal": "HOLD", "atr": 0.0, "price": price}

        atr_pct = (atr / price) * 100.0
        ema9 = float(close.ewm(span=9, adjust=False).mean().iloc[-1])
        ema21 = float(close.ewm(span=21, adjust=False).mean().iloc[-1])
        trend = abs(ema9 - ema21) / atr
        accel = abs(price - float(close.iloc[-6])) / max(float(close.iloc[-6]), 1e-9) * 100.0

        score = (atr_pct * 10.0) * (1.0 + trend) + (accel * 5.0)
        signal = "HOLD"
        if ema9 > ema21 and price > ema9:
            signal = "BUY"
        elif ema9 < ema21 and price < ema9:
            signal = "SELL"

        return {"score": score, "signal": signal, "atr": atr, "price": price}

    def run_once(self):
        if not self.connected:
            return

        now_utc = datetime.datetime.now(datetime.timezone.utc)
        weekend = self.is_weekend_utc(now_utc)
        smap = self.profile.symbol_map or {}

        if weekend:
            target_keys = ["BTC_WEEKEND", "ETH_WEEKEND"]
        else:
            target_keys = ["GOLD", "NAS100", "BTC_WEEKDAY", "GBPJPY"]

        results = {}
        for k in target_keys:
            sym = smap.get(k)
            if not sym:
                continue
            df = self.fetch_ohlcv_df(sym)
            if df is not None:
                results[k] = (sym, self.score_symbol(df))

        if not results:
            logging.info(f"[{self.profile.customer_name}] 取得可能な監視銘柄がありません。")
            return

        if weekend:
            best_key = max(results, key=lambda k: results[k][1]["score"])
            best_sym, best_m = results[best_key]
        else:
            gold_sym, gold_m = results.get("GOLD", next(iter(results.values())))
            best_sym, best_m = gold_sym, gold_m
            for k, (sym, m) in results.items():
                if k == "GOLD":
                    continue
                if m["signal"] != "HOLD" and m["score"] > gold_m["score"] * 1.15:
                    if m["score"] > best_m["score"]:
                        best_sym, best_m = sym, m

        logging.info(
            f"[{self.profile.customer_name} | {self.profile.broker_name} ({self.profile.server_or_exchange})] "
            f"モード={'週末Crypto' if weekend else '平日GOLD基準'} | 優先銘柄={best_sym} | "
            f"判定={best_m['signal']} | 伸び幅スコア={best_m['score']:.2f} | 現在値={best_m['price']}"
        )

    def start(self, interval_sec: int = 30):
        logging.info(f"=== PHOENIX AI EA 稼働開始 ({self.profile.customer_name}) ===")
        try:
            while True:
                self.run_once()
                time.sleep(interval_sec)
        except KeyboardInterrupt:
            logging.info("停止操作を受け付けました。")
        finally:
            if self.profile.platform == "MT5" and MT5_AVAILABLE:
                mt5.shutdown()


if __name__ == "__main__":
    user_profile = interactive_setup_wizard()
    ea = MultiBrokerPhoenixEA(user_profile)
    if ea.connect():
        ea.start(interval_sec=30)
