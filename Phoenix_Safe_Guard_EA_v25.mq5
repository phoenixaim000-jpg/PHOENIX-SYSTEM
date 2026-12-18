#property copyright "PHOENIX FX AI EA"
#property version   "2.50"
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

input group "=== ATR自動計算 (SL / TP / ナンピン幅) ==="
input double          InpSlAtrMult         = 1.5;           // SL倍率 (ATR * 倍率)
input double          InpTpAtrMult         = 3.0;           // TP倍率 (ATR * 倍率)
input double          InpMinAvgAtrMult     = 1.2;           // ナンピン最小間隔 (ATR * 倍率)
input int             InpMinAvgPoints      = 250;           // ナンピン最低値幅下限(points)
input double          InpMinSlAtrMult      = 0.5;           // ストップレベル補正時の最低SL倍率

input group "=== ATRトレーリングSL設定 ==="
input bool            InpEnableTrailing    = true;          // トレーリングSL有効化
input double          InpTrailStartAtrMult = 1.5;           // トレーリング開始の含み益(ATR倍率)
input double          InpTrailStepAtrMult  = 1.0;           // 追従させるSL距離(ATR倍率)
input int             InpTrailMinStepPts   = 50;            // 再発注を抑える最低更新幅(points)

input group "=== 複数建玉 一括利確・合算損切 ==="
input bool            InpEnableBasketTP    = true;          // 加重平均建値+ATRで一括利確
input bool            InpBasketTpOnlyMulti = true;          // true: 2建玉以上で適用 / false: 1建玉でも適用
input double          InpBasketTpAtrMult   = 1.0;           // 一括利確のATR倍率
input bool            InpEnableBasketSL    = true;          // 合算最大損失カット有効化
input double          InpBasketMaxLossPct  = 6.0;           // 合算最大損失率(% / 有効証拠金基準, 0で無効)
input double          InpBasketMaxLossMoney= 0.0;           // 合算最大損失額(口座通貨, 0で無効)
input bool            InpStopAfterBasketSL = true;          // 合算損切後にクールダウン発動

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
input double          InpMaxAvgFloatingPct = 4.0;           // ナンピン許可する最大含み損率(%)

input group "=== 資金・安全ガード ==="
input ulong           InpMagicNumber       = 20261218;      // マジックナンバー
input double          InpBaseLot           = 0.01;          // 基準ロット
input double          InpMaxSpreadPoints   = 40.0;          // 最大許容スプレッド(points)
input double          InpMaxDailyLossPct   = 3.0;           // 日次最大損失率(%)
input double          InpMaxTotalDDPct     = 10.0;          // 最大ドローダウン停止率(%)
input int             InpCooldownMinutes   = 60;            // 連敗/損切後クールダウン(分)
input int             InpMaxConsecLosses   = 3;             // 許容連敗数

CTrade trade;

int h_ema_fast = INVALID_HANDLE;
int h_ema_slow = INVALID_HANDLE;
int h_adx      = INVALID_HANDLE;
int h_atr      = INVALID_HANDLE;
int h_rsi      = INVALID_HANDLE;

double   g_peak_equity = 0.0;
double   g_day_start_equity = 0.0;
int      g_current_day = -1;
int      g_consec_losses = 0;
datetime g_cooldown_until = 0;

struct BasketStats
{
   int                count;
   ENUM_POSITION_TYPE dir;
   double             total_volume;
   double             weighted_avg_price;
   double             worst_price;
   double             total_profit;
};

bool GetCurrentAtr(double &out_atr)
{
   double atr_buf[];
   ArraySetAsSeries(atr_buf, true);
   if(CopyBuffer(h_atr, 0, 0, 1, atr_buf) != 1) return false;
   if(atr_buf[0] <= 0.0 || !MathIsValidNumber(atr_buf[0])) return false;
   out_atr = atr_buf[0];
   return true;
}

double CalcStopDistance(double atr, double mult)
{
   double dist = atr * MathMax(0.1, mult);
   long stops_level = SymbolInfoInteger(_Symbol, SYMBOL_TRADE_STOPS_LEVEL);
   double min_broker_dist = (double)stops_level * _Point;
   double min_safe_dist = MathMax(min_broker_dist, atr * InpMinSlAtrMult);
   return MathMax(dist, min_safe_dist);
}

void UpdateAtrTrailingStop(double atr)
{
   if(!InpEnableTrailing) return;

   int digits = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
   double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);

   double start_dist = atr * MathMax(0.1, InpTrailStartAtrMult);
   double step_dist  = CalcStopDistance(atr, InpTrailStepAtrMult);
   double min_move   = MathMax(InpTrailMinStepPts * _Point, _Point);

   long stops_level = SymbolInfoInteger(_Symbol, SYMBOL_TRADE_STOPS_LEVEL);
   double broker_min_dist = (double)stops_level * _Point;

   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0) continue;
      if(PositionGetString(POSITION_SYMBOL) != _Symbol) continue;
      if((ulong)PositionGetInteger(POSITION_MAGIC) != InpMagicNumber) continue;

      ENUM_POSITION_TYPE type = (ENUM_POSITION_TYPE)PositionGetInteger(POSITION_TYPE);
      double open_price = PositionGetDouble(POSITION_PRICE_OPEN);
      double cur_sl     = PositionGetDouble(POSITION_SL);
      double cur_tp     = PositionGetDouble(POSITION_TP);

      if(type == POSITION_TYPE_BUY)
      {
         if((bid - open_price) < start_dist) continue;

         double candidate_sl = bid - step_dist;
         double max_allowed_sl = bid - broker_min_dist;
         if(broker_min_dist > 0.0 && candidate_sl >= max_allowed_sl)
            candidate_sl = max_allowed_sl - _Point;

         candidate_sl = NormalizeDouble(candidate_sl, digits);
         if(candidate_sl <= open_price) continue; // 建値以上への引き上げに限定

         if(cur_sl <= 0.0 || (candidate_sl - cur_sl) >= min_move)
         {
            if(trade.PositionModify(ticket, candidate_sl, cur_tp))
               PrintFormat("[TRAIL BUY] ticket=%I64u SL %.5f -> %.5f", ticket, cur_sl, candidate_sl);
         }
      }
      else if(type == POSITION_TYPE_SELL)
      {
         if((open_price - ask) < start_dist) continue;

         double candidate_sl = ask + step_dist;
         double min_allowed_sl = ask + broker_min_dist;
         if(broker_min_dist > 0.0 && candidate_sl <= min_allowed_sl)
            candidate_sl = min_allowed_sl + _Point;

         candidate_sl = NormalizeDouble(candidate_sl, digits);
         if(candidate_sl >= open_price) continue; // 建値以下への引き下げに限定

         if(cur_sl <= 0.0 || (cur_sl - candidate_sl) >= min_move)
         {
            if(trade.PositionModify(ticket, candidate_sl, cur_tp))
               PrintFormat("[TRAIL SELL] ticket=%I64u SL %.5f -> %.5f", ticket, cur_sl, candidate_sl);
         }
      }
   }
}

bool OpenAtrOrder(ENUM_ORDER_TYPE order_type, double lot, double atr, const string comment)
{
   double sl_dist = CalcStopDistance(atr, InpSlAtrMult);
   double tp_dist = CalcStopDistance(atr, InpTpAtrMult);
   int digits = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);

   if(order_type == ORDER_TYPE_BUY)
   {
      double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      double sl = NormalizeDouble(ask - sl_dist, digits);
      double tp = NormalizeDouble(ask + tp_dist, digits);
      return trade.Buy(lot, _Symbol, ask, sl, tp, comment);
   }
   else if(order_type == ORDER_TYPE_SELL)
   {
      double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
      double sl = NormalizeDouble(bid + sl_dist, digits);
      double tp = NormalizeDouble(bid - tp_dist, digits);
      return trade.Sell(lot, _Symbol, bid, sl, tp, comment);
   }
   return false;
}

void GetBasketStats(BasketStats &stats)
{
   stats.count = 0;
   stats.dir = POSITION_TYPE_BUY;
   stats.total_volume = 0.0;
   stats.weighted_avg_price = 0.0;
   stats.worst_price = 0.0;
   stats.total_profit = 0.0;

   double notional_sum = 0.0;
   bool has_dir = false;

   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0) continue;
      if(PositionGetString(POSITION_SYMBOL) != _Symbol) continue;
      if((ulong)PositionGetInteger(POSITION_MAGIC) != InpMagicNumber) continue;

      ENUM_POSITION_TYPE type = (ENUM_POSITION_TYPE)PositionGetInteger(POSITION_TYPE);
      double vol   = PositionGetDouble(POSITION_VOLUME);
      double price = PositionGetDouble(POSITION_PRICE_OPEN);
      double pnl   = PositionGetDouble(POSITION_PROFIT) + PositionGetDouble(POSITION_SWAP);

      if(!has_dir)
      {
         stats.dir = type;
         stats.worst_price = price;
         has_dir = true;
      }
      else if(type == stats.dir)
      {
         if(type == POSITION_TYPE_BUY && price < stats.worst_price) stats.worst_price = price;
         if(type == POSITION_TYPE_SELL && price > stats.worst_price) stats.worst_price = price;
      }

      notional_sum += price * vol;
      stats.total_volume += vol;
      stats.total_profit += pnl;
      stats.count++;
   }

   if(stats.total_volume > 0.0)
      stats.weighted_avg_price = notional_sum / stats.total_volume;
}

bool CloseAllOurPositions(const string reason)
{
   bool any_closed = false;
   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0) continue;
      if(PositionGetString(POSITION_SYMBOL) != _Symbol) continue;
      if((ulong)PositionGetInteger(POSITION_MAGIC) != InpMagicNumber) continue;

      if(trade.PositionClose(ticket))
         any_closed = true;
   }
   if(any_closed)
      PrintFormat("[BASKET EXIT] %s", reason);
   return any_closed;
}

bool EvaluateBasketExits(const BasketStats &stats, double atr)
{
   if(stats.count <= 0) return false;

   double equity = AccountInfoDouble(ACCOUNT_EQUITY);

   if(InpEnableBasketSL && stats.total_profit < 0.0)
   {
      double loss = -stats.total_profit;
      bool hit_pct = (InpBasketMaxLossPct > 0.0 && equity > 0.0 &&
                      (loss / equity * 100.0) >= InpBasketMaxLossPct);
      bool hit_money = (InpBasketMaxLossMoney > 0.0 && loss >= InpBasketMaxLossMoney);

      if(hit_pct || hit_money)
      {
         if(InpStopAfterBasketSL)
            g_cooldown_until = TimeCurrent() + InpCooldownMinutes * 60;
         CloseAllOurPositions(StringFormat("合算最大損失カット (PnL=%.2f)", stats.total_profit));
         return true;
      }
   }

   if(InpEnableBasketTP && stats.weighted_avg_price > 0.0)
   {
      bool eligible_count = (!InpBasketTpOnlyMulti || stats.count >= 2);
      if(eligible_count)
      {
         double tp_dist = atr * MathMax(0.1, InpBasketTpAtrMult);
         double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
         double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);

         bool hit_tp = false;
         if(stats.dir == POSITION_TYPE_BUY && bid >= stats.weighted_avg_price + tp_dist)
            hit_tp = true;
         else if(stats.dir == POSITION_TYPE_SELL && ask <= stats.weighted_avg_price - tp_dist)
            hit_tp = true;

         if(hit_tp)
         {
            CloseAllOurPositions(StringFormat("加重平均一括利確 (Avg=%.5f, ATR*%.2f, PnL=%.2f)",
                                              stats.weighted_avg_price, InpBasketTpAtrMult, stats.total_profit));
            return true;
         }
      }
   }

   return false;
}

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
      out_risk_mult = 0.0;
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
         trade.PositionClose(ticket);
   }

   if(InpBubbleCloseAllPos && sum_profit > InpBubbleMinProfit)
      CloseAllOurPositions("バブル合算利確");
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
      out_reason = "クールダウン中";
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

bool CanAddAveraging(ENUM_MARKET_REGIME regime, const BasketStats &stats, double atr)
{
   if(!InpEnableAveraging || stats.count <= 0) return false;
   if((stats.count - 1) >= InpMaxAveragingAdd) return false;

   if(regime == REGIME_CRASH || regime == REGIME_BUBBLE ||
      regime == REGIME_TOP || regime == REGIME_SMALL_RANGE || regime == REGIME_UNKNOWN)
      return false;

   double eq = AccountInfoDouble(ACCOUNT_EQUITY);
   if(eq > 0.0 && stats.total_profit < 0.0)
   {
      double floating_loss_pct = (-stats.total_profit / eq) * 100.0;
      if(floating_loss_pct >= InpMaxAvgFloatingPct) return false;
   }

   double min_dist = MathMax(InpMinAvgPoints * _Point, atr * InpMinAvgAtrMult);

   if(stats.dir == POSITION_TYPE_BUY)
   {
      if(regime == REGIME_SHORT_TREND) return false;
      double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
      return ((stats.worst_price - bid) >= min_dist);
   }
   else
   {
      if(regime != REGIME_BIG_RANGE && regime != REGIME_SHORT_TREND) return fal