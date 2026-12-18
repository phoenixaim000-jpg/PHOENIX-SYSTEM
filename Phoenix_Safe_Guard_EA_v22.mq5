#property copyright "PHOENIX FX AI EA"
#property version   "2.20"
#property strict

#include <Trade\Trade.mqh>

enum ENUM_MARKET_REGIME
{
   REGIME_UNKNOWN = 0,
   REGIME_LONG_TREND,
   REGIME_SHORT_TREND,
   REGIME_BIG_RANGE,
   REGIME_SMALL_RANGE,
   REGIME_BUBBLE,
   REGIME_CRASH,
   REGIME_BOTTOM,
   REGIME_TOP
};

input group "=== 監視・レジーム設定 ==="
input ENUM_TIMEFRAMES InpRegimeTF          = PERIOD_H1;     // レジーム監視足
input int             InpEmaFast           = 20;            // 短期EMA
input int             InpEmaSlow           = 100;           // 長期EMA
input int             InpAdxPeriod         = 14;            // ADX期間
input double          InpAdxTrendMin       = 25.0;          // トレンド判定ADX閾値
input int             InpAtrPeriod         = 14;            // ATR期間
input double          InpBubbleZScore      = 3.0;           // バブル検知Zスコア
input double          InpCrashZScore       = -3.0;          // 急落検知Zスコア

input group "=== ボトム/トップ反転検知設定 ==="
input int             InpRsiPeriod         = 14;            // RSI期間
input double          InpRsiOversold       = 30.0;          // RSI売られすぎ閾値(BOTTOM)
input double          InpRsiOverbought     = 70.0;          // RSI買われすぎ閾値(TOP)
input int             InpReversalLookback  = 24;            // 天井/底打ち判定ルックバック本数
input double          InpBottomRiskMult    = 0.65;          // ボトム反発時のリスク倍率
input double          InpTopRiskMult       = 0.65;          // トップ反転時のリスク倍率

input group "=== バブル時・利確優先設定 ==="
input bool            InpBubbleTakeProfit  = true;          // バブル時に含み益ポジションを優先利確
input double          InpBubbleMinProfit   = 0.0;           // 利確対象とする最低含み益(口座通貨)
input bool            InpBubbleCloseAllPos = false;         // trueで合算プラス時に一括利確

input group "=== 安全ナンピン(分割追加)設定 ==="
input bool            InpEnableAveraging   = true;          // ナンピン有効化
input int             InpMaxAveragingAdd   = 2;             // 追加ナンピン最大回数(初回除く)
input double          InpAvgLotScale       = 1.0;           // 追加ロット倍率(等倍=1.0)
input double          InpMinAvgAtrMult     = 1.2;           // ナンピン最小間隔(ATR倍率)
input int             InpMinAvgPoints      = 250;           // ナンピン最低値幅(points)
input double          InpMaxAvgFloatingPct = 4.0;           // ナンピン許可する最大含み損率(%)

input group "=== 資金・安全ガード ==="
input ulong           InpMagicNumber       = 20261218;      // マジックナンバー
input double          InpBaseLot           = 0.01;          // 基準ロット
input double          InpMaxSpreadPoints   = 40.0;          // 最大許容スプレッド(points)
input double          InpMaxDailyLossPct   = 3.0;           // 日次最大損失率(%)
input double          InpMaxTotalDDPct     = 10.0;          // 最大ドローダウン停止率(%)
input int             InpCooldownMinutes   = 60;            // 連敗後クールダウン(分)
input int             InpMaxConsecLosses   = 3;             // 許容連敗数

CTrade trade;

int h_ema_fast = INVALID_HANDLE;
int h_ema_slow = INVALID_HANDLE;
int h_adx      = INVALID_HANDLE;
int h_atr      = INVALID_HANDLE;
int h_rsi      = INVALID_HANDLE;

double g_peak_equity = 0.0;
double g_day_start_equity = 0.0;
int    g_current_day = -1;
int    g_consec_losses = 0;
datetime g_cooldown_until = 0;

double CalcReturnZScore(int lookback = 24)
{
   double closes[];
   ArraySetAsSeries(closes, true);
   int copied = CopyClose(_Symbol, InpRegimeTF, 0, lookback + 2, closes);
   if(copied < lookback + 2) return 0.0;

   double rets[];
   ArrayResize(rets, lookback);
   double sum = 0.0;
   for(int i = 0; i < lookback; i++)
   {
      double prev = closes[i + 1];
      rets[i] = (prev != 0.0) ? (closes[i] - prev) / prev : 0.0;
      sum += rets[i];
   }
   double mean = sum / lookback;
   double sq_sum = 0.0;
   for(int i = 0; i < lookback; i++)
   {
      double d = rets[i] - mean;
      sq_sum += d * d;
   }
   double std = MathSqrt(sq_sum / lookback);
   if(std <= 1e-9) return 0.0;
   return (rets[0] - mean) / std;
}

bool IsBottomReversal(double z_score)
{
   double rsi[];
   ArraySetAsSeries(rsi, true);
   if(CopyBuffer(h_rsi, 0, 0, 3, rsi) < 3) return false;

   double lows[], closes[], opens[];
   ArraySetAsSeries(lows, true);
   ArraySetAsSeries(closes, true);
   ArraySetAsSeries(opens, true);

   int need = InpReversalLookback + 2;
   if(CopyLow(_Symbol, InpRegimeTF, 0, need, lows) < need) return false;
   if(CopyClose(_Symbol, InpRegimeTF, 0, need, closes) < need) return false;
   if(CopyOpen(_Symbol, InpRegimeTF, 0, need, opens) < need) return false;

   double min_prev_low = lows[1];
   for(int i = 2; i < need; i++)
      if(lows[i] < min_prev_low) min_prev_low = lows[i];

   bool swept_low    = (lows[0] <= min_prev_low);
   bool bullish_bar  = (closes[0] > opens[0]);
   bool rsi_turn     = (rsi[1] <= InpRsiOversold && rsi[0] > rsi[1]);
   bool not_freefall = (z_score > InpCrashZScore * 1.15);

   return (swept_low && bullish_bar && rsi_turn && not_freefall);
}

bool IsTopReversal(double z_score)
{
   double rsi[];
   ArraySetAsSeries(rsi, true);
   if(CopyBuffer(h_rsi, 0, 0, 3, rsi) < 3) return false;

   double highs[], closes[], opens[];
   ArraySetAsSeries(highs, true);
   ArraySetAsSeries(closes, true);
   ArraySetAsSeries(opens, true);

   int need = InpReversalLookback + 2;
   if(CopyHigh(_Symbol, InpRegimeTF, 0, need, highs) < need) return false;
   if(CopyClose(_Symbol, InpRegimeTF, 0, need, closes) < need) return false;
   if(CopyOpen(_Symbol, InpRegimeTF, 0, need, opens) < need) return false;

   double max_prev_high = highs[1];
   for(int i = 2; i < need; i++)
      if(highs[i] > max_prev_high) max_prev_high = highs[i];

   bool swept_high   = (highs[0] >= max_prev_high);
   bool bearish_bar  = (closes[0] < opens[0]);
   bool rsi_turn     = (rsi[1] >= InpRsiOverbought && rsi[0] < rsi[1]);
   bool not_meltup   = (z_score < InpBubbleZScore * 1.15);

   return (swept_high && bearish_bar && rsi_turn && not_meltup);
}

ENUM_MARKET_REGIME DetectRegime(double &out_risk_mult)
{
   double ema_f[], ema_s[], adx_val[], atr_val[];
   ArraySetAsSeries(ema_f, true);
   ArraySetAsSeries(ema_s, true);
   ArraySetAsSeries(adx_val, true);
   ArraySetAsSeries(atr_val, true);

   if(CopyBuffer(h_ema_fast, 0, 0, 3, ema_f) < 3 ||
      CopyBuffer(h_ema_slow, 0, 0, 3, ema_s) < 3 ||
      CopyBuffer(h_adx, 0, 0, 2, adx_val) < 2 ||
      CopyBuffer(h_atr, 0, 0, 30, atr_val) < 30)
   {
      out_risk_mult = 0.0;
      return REGIME_UNKNOWN;
   }

   double z = CalcReturnZScore(24);
   if(z <= InpCrashZScore)
   {
      out_risk_mult = 0.0;
      return REGIME_CRASH;
   }
   if(z >= InpBubbleZScore)
   {
      out_risk_mult = 0.0; // バブル時は新規エントリー抑制・利確優先
      return REGIME_BUBBLE;
   }
   if(IsBottomReversal(z))
   {
      out_risk_mult = InpBottomRiskMult;
      return REGIME_BOTTOM;
   }
   if(IsTopReversal(z))
   {
      out_risk_mult = InpTopRiskMult;
      return REGIME_TOP;
   }

   double atr_sum = 0.0;
   for(int i = 0; i < 30; i++) atr_sum += atr_val[i];
   double atr_avg = atr_sum / 30.0;
   double atr_ratio = (atr_avg > 0.0) ? (atr_val[0] / atr_avg) : 1.0;

   double slope_fast = ema_f[0] - ema_f[2];
   if(adx_val[0] >= InpAdxTrendMin)
   {
      if(ema_f[0] > ema_s[0] && slope_fast > 0.0)
      {
         out_risk_mult = 0.9;
         return REGIME_LONG_TREND;
      }
      if(ema_f[0] < ema_s[0] && slope_fast < 0.0)
      {
         out_risk_mult = 0.9;
         return REGIME_SHORT_TREND;
      }
   }

   if(atr_ratio >= 1.25)
   {
      out_risk_mult = 0.6;
      return REGIME_BIG_RANGE;
   }
   out_risk_mult = 0.3;
   return REGIME_SMALL_RANGE;
}

void ExecuteBubbleProfitTaking()
{
   if(!InpBubbleTakeProfit) return;

   double sum_profit = 0.0;
   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0) continue;
      if(PositionGetString(POSITION_SYMBOL) != _Symbol) continue;
      if((ulong)PositionGetInteger(POSITION_MAGIC) != InpMagicNumber) continue;

      double p = PositionGetDouble(POSITION_PROFIT) + PositionGetDouble(POSITION_SWAP);
      sum_profit += p;

      if(!InpBubbleCloseAllPos && p > InpBubbleMinProfit)
      {
         trade.PositionClose(ticket);
      }
   }

   if(InpBubbleCloseAllPos && sum_profit > InpBubbleMinProfit)
   {
      for(int i = PositionsTotal() - 1; i >= 0; i--)
      {
         ulong ticket = PositionGetTicket(i);
         if(ticket == 0) continue;
         if(PositionGetString(POSITION_SYMBOL) != _Symbol) continue;
         if((ulong)PositionGetInteger(POSITION_MAGIC) != InpMagicNumber) continue;
         trade.PositionClose(ticket);
      }
   }
}

void UpdateEquityGuards()
{
   double eq = AccountInfoDouble(ACCOUNT_EQUITY);
   if(g_peak_equity <= 0.0 || eq > g_peak_equity)
      g_peak_equity = eq;

   MqlDateTime dt;
   TimeCurrent(dt);
   if(dt.day_of_year != g_current_day)
   {
      g_current_day = dt.day_of_year;
      g_day_start_equity = eq;
   }
}

bool IsAccountSafe(string &out_reason)
{
   UpdateEquityGuards();
   double eq = AccountInfoDouble(ACCOUNT_EQUITY);

   if(g_peak_equity > 0.0)
   {
      double dd_pct = (g_peak_equity - eq) / g_peak_equity * 100.0;
      if(dd_pct >= InpMaxTotalDDPct)
      {
         out_reason = StringFormat("最大DD到達(%.2f%%)", dd_pct);
         return false;
      }
   }

   if(g_day_start_equity > 0.0)
   {
      double day_loss_pct = (g_day_start_equity - eq) / g_day_start_equity * 100.0;
      if(day_loss_pct >= InpMaxDailyLossPct)
      {
         out_reason = StringFormat("日次損失上限到達(%.2f%%)", day_loss_pct);
         return false;
      }
   }

   if(TimeCurrent() < g_cooldown_until)
   {
      out_reason = "連敗クールダウン中";
      return false;
   }

   long spread = SymbolInfoInteger(_Symbol, SYMBOL_SPREAD);
   if((double)spread > InpMaxSpreadPoints)
   {
      out_reason = StringFormat("スプレッド過大(%lld > %.1f)", spread, InpMaxSpreadPoints);
      return false;
   }

   return true;
}

double NormalizeLot(double raw_lot)
{
   double min_lot = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN);
   double max_lot = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MAX);
   double step    = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP);
   double lot = MathMax(min_lot, MathMin(max_lot, raw_lot));
   lot = MathFloor(lot / step) * step;
   return NormalizeDouble(lot, 2);
}

int CountOurPositions(ENUM_POSITION_TYPE &out_dir, double &out_worst_price, double &out_total_profit)
{
   int count = 0;
   out_total_profit = 0.0;
   out_worst_price = 0.0;
   bool has_dir = false;

   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0) continue;
      if(PositionGetString(POSITION_SYMBOL) != _Symbol) continue;
      if((ulong)PositionGetInteger(POSITION_MAGIC) != InpMagicNumber) continue;

      ENUM_POSITION_TYPE type = (ENUM_POSITION_TYPE)PositionGetInteger(POSITION_TYPE);
      double price = PositionGetDouble(POSITION_PRICE_OPEN);
      double profit = PositionGetDouble(POSITION_PROFIT) + PositionGetDouble(POSITION_SWAP);

      if(!has_dir)
      {
         out_dir = type;
         out_worst_price = price;
         has_dir = true;
      }
      else if(type == out_dir)
      {
         if(type == POSITION_TYPE_BUY && price < out_worst_price) out_worst_price = price;
         if(type == POSITION_TYPE_SELL && price > out_worst_price) out_worst_price = price;
      }

      out_total_profit += profit;
      count++;
   }
   return count;
}

bool CanAddAveraging(ENUM_MARKET_REGIME regime, int pos_count, ENUM_POSITION_TYPE dir,
                     double worst_price, double total_profit)
{
   if(!InpEnableAveraging || pos_count <= 0) return false;
   if((pos_count - 1) >= InpMaxAveragingAdd) return false;

   // CRASH / BUBBLE / TOP / SMALL_RANGE ではナンピン禁止
   if(regime == REGIME_CRASH || regime == REGIME_BUBBLE ||
      regime == REGIME_TOP || regime == REGIME_SMALL_RANGE || regime == REGIME_UNKNOWN)
      return false;

   double eq = AccountInfoDouble(ACCOUNT_EQUITY);
   if(eq > 0.0 && total_profit < 0.0)
   {
      double floating_loss_pct = (-total_profit / eq) * 100.0;
      if(floating_loss_pct >= InpMaxAvgFloatingPct) return false;
   }

   double atr_buf[];
   ArraySetAsSeries(atr_buf, true);
   double atr_val = (CopyBuffer(h_atr, 0, 0, 1, atr_buf) == 1) ? atr_buf[0] : 0.0;
   double min_dist = MathMax(InpMinAvgPoints * _Point, atr_val * InpMinAvgAtrMult);

   if(dir == POSITION_TYPE_BUY)
   {
      if(regime == REGIME_SHORT_TREND) return false;
      double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
      return ((worst_price - bid) >= min_dist);
   }
   else
   {
      if(regime != REGIME_BIG_RANGE && regime != REGIME_SHORT_TREND) return false;
      double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      return ((ask - worst_price) >= min_dist);
   }
}

int OnInit()
{
   trade.SetExpertMagicNumber(InpMagicNumber);
   h_ema_fast = iMA(_Symbol, InpRegimeTF, InpEmaFast, 0, MODE_EMA, PRICE_CLOSE);
   h_ema_slow = iMA(_Symbol, InpRegimeTF, InpEmaSlow, 0, MODE_EMA, PRICE_CLOSE);
   h_adx      = iADX(_Symbol, InpRegimeTF, InpAdxPeriod);
   h_atr      = iATR(_Symbol, InpRegimeTF, InpAtrPeriod);
   h_rsi      = iRSI(_Symbol, InpRegimeTF, InpRsiPeriod, PRICE_CLOSE);

   if(h_ema_fast == INVALID_HANDLE || h_ema_slow == INVALID_HANDLE ||
      h_adx == INVALID_HANDLE || h_atr == INVALID_HANDLE || h_rsi == INVALID_HANDLE)
      return INIT_FAILED;

   UpdateEquityGuards();
   return INIT_SUCCEEDED;
}

void OnDeinit(const int reason)
{
   if(h_ema_fast != INVALID_HANDLE) IndicatorRelease(h_ema_fast);
   if(h_ema_slow != INVALID_HANDLE) IndicatorRelease(h_ema_slow);
   if(h_adx      != INVALID_HANDLE) IndicatorRelease(h_adx);
   if(h_atr      != INVALID_HANDLE) IndicatorRelease(h_atr);
   if(h_rsi      != INVALID_HANDLE) IndicatorRelease(h_rsi);
}

void OnTick()
{
   string guard_reason = "";
   if(!IsAccountSafe(guard_reason))
   {
      Comment(StringFormat("PHOENIX SAFE HOLD: %s", guard_reason));
      return;
   }

   double regime_mult = 0.0;
   ENUM_MARKET_REGIME regime = DetectRegime(regime_mult);

   // バブル時は利確優先を実行し、新規エントリーは行わない
   if(regime == REGIME_BUBBLE)
   {
      ExecuteBubbleProfitTaking();
      Comment("PHOENIX BUBBLE: 利確優先モード（新規停止）");
      return;
   }

   double base_lot = NormalizeLot(InpBaseLot * regime_mult);
   ENUM_POSITION_TYPE pos_dir = POSITION_TYPE_BUY;
   double worst_price = 0.0;
   double total_profit = 0.0;
   int pos_count = CountOurPositions(pos_dir, worst_price, total_profit);

   Comment(StringFormat("PHOENIX v2.2 | Regime=%d | Pos=%d | Lot=%.2f", (int)regime, pos_count, base_lot));

   if(regime == REGIME_CRASH || regime == REGIME_UNKNOWN || base_lot <= 0.0)
      return;

   double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
   double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);

   if(pos_count > 0)
   {
      if(CanAddAveraging(regime, pos_count, pos_dir, worst_price, total_profit))
      {
         double add_lot = NormalizeLot(base_lot * InpAvgLotScale);
         if(pos_dir == POSITION_TYPE_BUY)
            trade.Buy(add_lot, _Symbol, ask, ask - 300 * _Point, ask + 600 * _Point, "PHOENIX_AVG_BUY");
         else
            trade.Sell(add_lot, _Symbol, bid, bid + 300 * _Point, bid - 600 * _Point, "PHOENIX_AVG_SELL");
      }
      return;
   }

   if(regime == REGIME_LONG_TREND || regime == REGIME_BOTTOM)
   {
      trade.Buy(base_lot, _Symbol, ask, ask - 300 * _Point, ask + 600 * _Point, "PHOENIX_ENTRY_BUY");
   }
   else if(regime == REGIME_SHORT_TREND || regime == REGIME_TOP)
   {
      trade.Sell(base_lot, _Symbol, bid, bid + 300 * _Point, bid - 600 * _Point, "PHOENIX_ENTRY_SELL");
   }
}
