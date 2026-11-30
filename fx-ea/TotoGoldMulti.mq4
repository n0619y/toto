//+------------------------------------------------------------------+
//| TotoGoldMulti.mq4  v0.6                                          |
//| ゴールド用。4つの手法を1つの EA で動かす。手法ごとにオン・オフと   |
//| 損失の上限を決められ、口座全体の安全装置は共通。                   |
//|  A. 順張り   : 1時間足の高値・安値の終値抜け(4時間足の ADX が強い) |
//|  B. 逆張り   : 1時間足の行きすぎ(4時間足の ADX が弱い)             |
//|  C. 押し目   : 4時間足の流れの向きに、1時間足の押し目・戻り         |
//|  D. ゾーン   : 上位足の戻り高値・押し安値のゾーン + 5分足の反転確認 |
//| チャート: A〜C だけなら H1 でも M5 でもよい。D を使うなら M5。     |
//| マーチンゲール、損切りなしの買い増しは実装しない。                 |
//| 利益を保証するものではない。必ずデモ口座で確かめてから使うこと。   |
//+------------------------------------------------------------------+
#property strict
#property version   "1.07"
#property description "Gold: trend breakout / range reversion / pullback / structure zone, with shared risk guards"

//---- 口座全体の安全装置
input double MaxDailyLossPct    = 2.0;   // 1日の損失の上限(%)。超えたらその日は新規なし
input double MaxTotalDDPct      = 15.0;  // 最高額からの下落の上限(%)。超えたら全決済して停止
input double MaxOpenRiskPct     = 1.5;   // 同時に持つポジションの損失見込みの合計の上限(%)
input double MaxLots            = 100.0; // 1回の枚数の上限(保険)
input double MaxSpreadAtrPct    = 10.0;  // スプレッドが1時間足の ATR のこの%を超えたら新規なし
input int    SlippagePoints     = 20;
input int    FridayStopHour     = 18;    // 金曜はこの時刻以降、新規なし(サーバー時間)
input int    MaxConsecLosses    = 4;     // 手法ごと: 連敗がこの回数に達したら休む
input int    PauseHoursAfterLosses = 24;
input int    AtrPeriod          = 14;
input int    MagicBase          = 272200;
input bool   WriteLog           = true;
//---- A. 順張り(検証: ゴールド 212 回で +0.16R/回)
input bool   UseTrend           = true;
input double RiskTrendPct       = 0.5;
input int    TrendStartHour     = 2;
input int    TrendEndHour       = 22;
input double AdxTrendMin        = 25.0;  // 4時間足の ADX がこれ以上
input int    BreakoutBars       = 20;
input int    TrendEmaPeriod     = 200;
input double TrendSlAtr         = 2.0;
input double TrendTrailAtr      = 3.0;
input int    TrendExitBars      = 10;
//---- B. 逆張り(検証: ゴールド 32 回で +0.22R/回。回数が少ない)
input bool   UseRange           = true;
input double RiskRangePct       = 0.25;
input double AdxRangeMax        = 20.0;  // 4時間足の ADX がこれ以下
input int    BandPeriod         = 20;
input double BandDev            = 2.0;
input int    RsiPeriod          = 14;
input double RsiLow             = 30.0;
input double RsiHigh            = 70.0;
input double RangeSlAtr         = 1.5;
input int    RangeMaxBars       = 24;
//---- C. 押し目(検証: ゴールド 251 回で +0.08R/回。偶然と区別できない)
input bool   UsePullback        = true;
input double RiskPullbackPct    = 0.25;
input double PullAdxMin         = 20.0;
input int    PullFastEma        = 50;
input int    PullSlowEma        = 200;
input int    PullEma            = 20;
input double PullSlAtr          = 1.0;
input double PullTpR            = 3.0;
input double PullTrailAtr       = 2.5;
//---- D. ゾーン(検証: ゴールド 29 回で −0.23R/回。既定はオフ)
input bool   UseZone            = false;
input double RiskZonePct        = 0.25;
input ENUM_TIMEFRAMES ZoneTrendTF = PERIOD_H4;
input ENUM_TIMEFRAMES ZoneTF    = PERIOD_H1;
input ENUM_TIMEFRAMES ZoneEntryTF = PERIOD_M5;
input int    ZoneTrendSwing     = 5;
input int    ZoneSwing          = 5;
input int    ZoneEntrySwing     = 3;
input double MaxZoneAtr         = 1.5;
input int    ZoneWaitBars       = 12;
input int    ZoneMaxSetupBars   = 288;
input int    ZonePendingBars    = 6;
input double ZoneMinRR          = 1.5;
input double ZoneMinSlSpreadMult= 5.0;
input double ZoneSlBufferSpreads= 2.0;
input double ZoneTp1R           = 1.0;
input bool   ZoneOnePerZone     = true;  // 同じゾーンで損切りになったら、そのゾーンではもう入らない

#define MAGIC_TREND (MagicBase+1)
#define MAGIC_RANGE (MagicBase+2)
#define MAGIC_PULL  (MagicBase+3)
#define MAGIC_ZONE  (MagicBase+4)
#define TF1 PERIOD_H1
#define TF4 PERIOD_H4

datetime g_lastH1 = 0, g_lastEntry = 0, g_lastZoneBar = 0;
int      g_dayKey = -1;
double   g_dayStartEq = 0, g_peakEq = 0;
bool     g_halted = false, g_zoneUsable = true;
string   g_prefix;
// D. ゾーンの状態
int      g_zDir = 0;
bool     g_zOk = false;
double   g_zOuter = 0, g_zInner = 0, g_zTarget = 0;
datetime g_zId = 0, g_zTouch = 0, g_zActedRef = 0, g_zPendingTime = 0, g_zBlockedId = 0;
int      g_zPending = -1;

//+------------------------------------------------------------------+
int OnInit()
{
   g_prefix = "TGM_" + Symbol() + "_" + IntegerToString(MagicBase) + "_";
   if(RiskTrendPct > 2.0 || RiskRangePct > 2.0 || RiskPullbackPct > 2.0 || RiskZonePct > 2.0 ||
      RiskTrendPct < 0 || RiskRangePct < 0 || RiskPullbackPct < 0 || RiskZonePct < 0)
   {
      Print("手法ごとの損失の上限(%)は 0〜2.0 にしてください。");
      return(INIT_PARAMETERS_INCORRECT);
   }
   if(StringFind(Symbol(), "GOLD") < 0 && StringFind(Symbol(), "XAU") < 0)
      Print("注意: この EA はゴールドでの検証にもとづいています。ほかの銘柄では負けています。");
   g_zoneUsable = (Period() <= ZoneEntryTF);
   if(UseZone && !g_zoneUsable)
      Print("注意: 手法D(ゾーン)は、チャートを M5 以下にしたときだけ動きます。いまは動きません。");
   g_peakEq = AccountEquity();
   g_dayStartEq = AccountEquity();
   if(!IsTesting())
   {
      if(GlobalVariableCheck(g_prefix + "peak"))   g_peakEq = MathMax(g_peakEq, GlobalVariableGet(g_prefix + "peak"));
      if(GlobalVariableCheck(g_prefix + "halted")) g_halted = (GlobalVariableGet(g_prefix + "halted") > 0.5);
   }
   if(g_halted) Print("停止中です。再開するには、グローバル変数 ", g_prefix, "halted を削除してください。");
   return(INIT_SUCCEEDED);
}

void OnDeinit(const int reason) { }

//+------------------------------------------------------------------+
void OnTick()
{
   UpdateEquityStats();
   if(g_halted) return;

   if(UseZone && g_zoneUsable) ZoneManagePosition();

   // 1時間足の手法(A・B・C)
   datetime h1 = iTime(NULL, TF1, 0);
   if(h1 != g_lastH1)
   {
      g_lastH1 = h1;
      if(iBars(NULL, TF1) > MathMax(TrendEmaPeriod, PullSlowEma) + 20 && iBars(NULL, TF4) > PullSlowEma + 20)
      {
         TrendManage();
         RangeManage();
         PullManage();
         if(CommonEntryAllowed())
         {
            if(UseTrend    && Count(MAGIC_TREND) == 0 && !Paused(MAGIC_TREND)) TrendTry();
            if(UseRange    && Count(MAGIC_RANGE) == 0 && !Paused(MAGIC_RANGE)) RangeTry();
            if(UsePullback && Count(MAGIC_PULL)  == 0 && !Paused(MAGIC_PULL))  PullTry();
         }
      }
   }

   // 5分足の手法(D)
   if(UseZone && g_zoneUsable)
   {
      datetime eb = iTime(NULL, ZoneEntryTF, 0);
      if(eb != g_lastEntry)
      {
         g_lastEntry = eb;
         if(iBars(NULL, ZoneTrendTF) > 120 && iBars(NULL, ZoneTF) > 200 && iBars(NULL, ZoneEntryTF) > 100)
         {
            datetime zb = iTime(NULL, ZoneTF, 0);
            if(zb != g_lastZoneBar) { g_lastZoneBar = zb; ZoneUpdateStructure(); }
            ZoneManagePending();
            if(g_zOk && g_zDir != 0 && Count(MAGIC_ZONE) == 0 && CommonEntryAllowed() && !Paused(MAGIC_ZONE)) ZoneEvaluate();
         }
      }
   }
}

//+------------------------------------------------------------------+
//| 口座全体の安全装置                                                |
//+------------------------------------------------------------------+
void UpdateEquityStats()
{
   double eq = AccountEquity();
   int key = Year() * 1000 + DayOfYear();
   if(key != g_dayKey) { g_dayKey = key; g_dayStartEq = eq; }
   if(eq > g_peakEq)
   {
      g_peakEq = eq;
      if(!IsTesting()) GlobalVariableSet(g_prefix + "peak", g_peakEq);
   }
   if(!g_halted && g_peakEq > 0 && (g_peakEq - eq) / g_peakEq * 100.0 >= MaxTotalDDPct)
   {
      g_halted = true;
      if(!IsTesting()) GlobalVariableSet(g_prefix + "halted", 1);
      Log("HALT", "", 0, 0, 0, 0, "total drawdown limit");
      CloseAll("halt");
      Alert("TotoGoldMulti: 下落の上限に達したため、全決済して停止しました。");
   }
}

bool IsMine(int magic) { return(magic >= MAGIC_TREND && magic <= MAGIC_ZONE); }

bool CommonEntryAllowed()
{
   if(!IsTradeAllowed()) return(false);
   int dow = DayOfWeek();
   if(dow == 0 || dow == 6) return(false);
   if(dow == 5 && Hour() >= FridayStopHour) return(false);
   if(g_dayStartEq > 0 && (g_dayStartEq - AccountEquity()) / g_dayStartEq * 100.0 >= MaxDailyLossPct) return(false);
   if(MaxSpreadAtrPct > 0)
   {
      double atr = iATR(NULL, TF1, AtrPeriod, 1);
      if(atr > 0 && (Ask - Bid) > atr * MaxSpreadAtrPct / 100.0) return(false);
   }
   return(true);
}

// いま持っているポジションが、すべて損切りにかかった場合の損失の合計(資金に対する%)
double OpenRiskPct()
{
   double tickValue = MarketInfo(Symbol(), MODE_TICKVALUE), tickSize = MarketInfo(Symbol(), MODE_TICKSIZE);
   if(tickValue <= 0 || tickSize <= 0 || AccountEquity() <= 0) return(0);
   double sum = 0;
   for(int i = OrdersTotal() - 1; i >= 0; i--)
   {
      if(!OrderSelect(i, SELECT_BY_POS, MODE_TRADES)) continue;
      if(OrderSymbol() != Symbol() || !IsMine(OrderMagicNumber())) continue;
      double sl = OrderStopLoss(), op = OrderOpenPrice();
      if(sl == 0) continue;
      int t = OrderType();
      bool buy = (t == OP_BUY || t == OP_BUYLIMIT || t == OP_BUYSTOP);
      double d = buy ? (op - sl) : (sl - op);
      if(d > 0) sum += d / tickSize * tickValue * OrderLots();
   }
   return(sum / AccountEquity() * 100.0);
}

double CalcLots(double slDist, double riskPct)
{
   double tickValue = MarketInfo(Symbol(), MODE_TICKVALUE), tickSize = MarketInfo(Symbol(), MODE_TICKSIZE);
   double step = MarketInfo(Symbol(), MODE_LOTSTEP), minLot = MarketInfo(Symbol(), MODE_MINLOT);
   double maxLot = MathMin(MarketInfo(Symbol(), MODE_MAXLOT), MaxLots);
   if(tickValue <= 0 || tickSize <= 0 || step <= 0 || slDist <= 0 || riskPct <= 0) return(0);
   if(OpenRiskPct() + riskPct > MaxOpenRiskPct + 0.0001) return(0);   // 合計の上限を超えるなら見送る
   double lossPerLot = slDist / tickSize * tickValue;
   if(lossPerLot <= 0) return(0);
   double lots = MathFloor(AccountEquity() * riskPct / 100.0 / lossPerLot / step) * step;
   if(lots < minLot) return(0);
   if(lots > maxLot) lots = maxLot;
   return(NormalizeDouble(lots, 2));
}

int Count(int magic)
{
   int n = 0;
   for(int i = OrdersTotal() - 1; i >= 0; i--)
   {
      if(!OrderSelect(i, SELECT_BY_POS, MODE_TRADES)) continue;
      if(OrderSymbol() == Symbol() && OrderMagicNumber() == magic) n++;
   }
   return(n);
}

bool Paused(int magic)
{
   if(MaxConsecLosses <= 0) return(false);
   int losses = 0;
   datetime lastClose = 0;
   for(int i = OrdersHistoryTotal() - 1; i >= 0; i--)
   {
      if(!OrderSelect(i, SELECT_BY_POS, MODE_HISTORY)) continue;
      if(OrderSymbol() != Symbol() || OrderMagicNumber() != magic) continue;
      if(OrderType() != OP_BUY && OrderType() != OP_SELL) continue;
      double pl = OrderProfit() + OrderSwap() + OrderCommission();
      if(pl >= 0) break;
      if(lastClose == 0) lastClose = OrderCloseTime();
      losses++;
      if(losses >= MaxConsecLosses) break;
   }
   if(losses < MaxConsecLosses) return(false);
   return(TimeCurrent() - lastClose < PauseHoursAfterLosses * 3600);
}

// 成行で入ってから損切り・利確を付ける。付かなければ決済する
int OpenMarket(int type, double slDist, double tpPrice, double riskPct, int magic, string tag)
{
   RefreshRates();
   double spread = Ask - Bid;
   double minDist = MarketInfo(Symbol(), MODE_STOPLEVEL) * Point;
   if(slDist <= minDist + spread) return(-1);
   double lots = CalcLots(slDist, riskPct);
   if(lots <= 0) { Log("SKIP", tag, type, 0, 0, 0, "lot zero (min lot or open-risk cap)"); return(-1); }
   if(AccountFreeMarginCheck(Symbol(), type, lots) <= 0) { Log("SKIP", tag, type, lots, 0, 0, "margin"); return(-1); }
   double price = (type == OP_BUY) ? Ask : Bid;
   int ticket = OrderSend(Symbol(), type, lots, price, SlippagePoints, 0, 0, "TGM " + tag, magic, 0, clrNONE);
   if(ticket < 0) { Log("ERROR", tag, type, lots, price, 0, "OrderSend " + IntegerToString(GetLastError())); return(-1); }
   if(!OrderSelect(ticket, SELECT_BY_TICKET)) return(-1);
   double open = OrderOpenPrice();
   double sl = NormalizeDouble((type == OP_BUY) ? open - slDist : open + slDist, Digits);
   double tp = tpPrice;
   if(tp > 0)
   {
      if(type == OP_BUY  && tp - open < minDist + Point) tp = 0;
      if(type == OP_SELL && open - tp < minDist + Point) tp = 0;
   }
   tp = NormalizeDouble(tp, Digits);
   bool ok = false;
   for(int k = 0; k < 3 && !ok; k++)
   {
      ok = OrderModify(ticket, open, sl, tp, 0, clrNONE);
      if(!ok) { Sleep(300); RefreshRates(); }
   }
   if(!ok) { Log("ERROR", tag, type, lots, open, sl, "no stop loss set; closing"); ClosePosition(ticket, tag, "no SL"); return(-1); }
   Log("OPEN", tag, type, lots, open, sl, "");
   return(ticket);
}

bool ClosePosition(int ticket, string tag, string reason)
{
   if(!OrderSelect(ticket, SELECT_BY_TICKET)) return(false);
   if(OrderCloseTime() != 0) return(true);
   int type = OrderType();
   double lots = OrderLots();
   bool ok = false;
   for(int k = 0; k < 3 && !ok; k++)
   {
      RefreshRates();
      double price = (type == OP_BUY) ? Bid : Ask;
      ok = OrderClose(ticket, lots, price, SlippagePoints, clrNONE);
      if(!ok) Sleep(300);
   }
   Log(ok ? "CLOSE" : "ERROR", tag, type, lots, 0, 0, reason);
   return(ok);
}

void CloseAll(string reason)
{
   for(int i = OrdersTotal() - 1; i >= 0; i--)
   {
      if(!OrderSelect(i, SELECT_BY_POS, MODE_TRADES)) continue;
      if(OrderSymbol() != Symbol() || !IsMine(OrderMagicNumber())) continue;
      if(OrderType() == OP_BUY || OrderType() == OP_SELL) ClosePosition(OrderTicket(), "all", reason);
      else if(!OrderDelete(OrderTicket())) Print("指値の取り消しに失敗: ", GetLastError());
   }
   g_zPending = -1;
}

// 損切りを有利な方向にだけ動かす
void TrailTo(int ticket, int type, double newSl)
{
   if(!OrderSelect(ticket, SELECT_BY_TICKET)) return;
   double minDist = MarketInfo(Symbol(), MODE_STOPLEVEL) * Point, sl = OrderStopLoss();
   newSl = NormalizeDouble(newSl, Digits);
   if(type == OP_BUY)
   {
      if(newSl > sl + Point && Bid - newSl > minDist)
         if(!OrderModify(ticket, OrderOpenPrice(), newSl, OrderTakeProfit(), 0, clrNONE)) Print("損切りの変更に失敗: ", GetLastError());
   }
   else
   {
      if((sl == 0 || newSl < sl - Point) && newSl - Ask > minDist)
         if(!OrderModify(ticket, OrderOpenPrice(), newSl, OrderTakeProfit(), 0, clrNONE)) Print("損切りの変更に失敗: ", GetLastError());
   }
}

double HH(ENUM_TIMEFRAMES tf, int n, int from) { return(iHigh(NULL, tf, iHighest(NULL, tf, MODE_HIGH, n, from))); }
double LL(ENUM_TIMEFRAMES tf, int n, int from) { return(iLow(NULL, tf, iLowest(NULL, tf, MODE_LOW, n, from))); }

//+------------------------------------------------------------------+
//| A. 順張り                                                         |
//+------------------------------------------------------------------+
void TrendTry()
{
   int h = Hour();
   if(h < TrendStartHour || h >= TrendEndHour) return;
   if(iADX(NULL, TF4, AtrPeriod, PRICE_CLOSE, MODE_MAIN, 1) < AdxTrendMin) return;
   double atr = iATR(NULL, TF1, AtrPeriod, 1);
   if(atr <= 0) return;
   double c1 = iClose(NULL, TF1, 1);
   double ema1 = iMA(NULL, TF1, TrendEmaPeriod, 0, MODE_EMA, PRICE_CLOSE, 1);
   double ema2 = iMA(NULL, TF1, TrendEmaPeriod, 0, MODE_EMA, PRICE_CLOSE, 11);
   if(c1 > HH(TF1, BreakoutBars, 2) && c1 > ema1 && ema1 > ema2)      OpenMarket(OP_BUY,  TrendSlAtr * atr, 0, RiskTrendPct, MAGIC_TREND, "trend");
   else if(c1 < LL(TF1, BreakoutBars, 2) && c1 < ema1 && ema1 < ema2) OpenMarket(OP_SELL, TrendSlAtr * atr, 0, RiskTrendPct, MAGIC_TREND, "trend");
}

void TrendManage()
{
   double atr = iATR(NULL, TF1, AtrPeriod, 1), c1 = iClose(NULL, TF1, 1);
   for(int i = OrdersTotal() - 1; i >= 0; i--)
   {
      if(!OrderSelect(i, SELECT_BY_POS, MODE_TRADES)) continue;
      if(OrderSymbol() != Symbol() || OrderMagicNumber() != MAGIC_TREND) continue;
      int type = OrderType(), ticket = OrderTicket();
      if(type != OP_BUY && type != OP_SELL) continue;
      if((type == OP_BUY && c1 < LL(TF1, TrendExitBars, 2)) || (type == OP_SELL && c1 > HH(TF1, TrendExitBars, 2)))
      {
         ClosePosition(ticket, "trend", "opposite breakout");
         continue;
      }
      if(atr > 0) TrailTo(ticket, type, (type == OP_BUY) ? c1 - TrendTrailAtr * atr : c1 + TrendTrailAtr * atr);
   }
}

//+------------------------------------------------------------------+
//| B. 逆張り                                                         |
//+------------------------------------------------------------------+
void RangeTry()
{
   if(iADX(NULL, TF4, AtrPeriod, PRICE_CLOSE, MODE_MAIN, 1) > AdxRangeMax) return;
   double atr = iATR(NULL, TF1, AtrPeriod, 1);
   if(atr <= 0) return;
   double up  = iBands(NULL, TF1, BandPeriod, BandDev, 0, PRICE_CLOSE, MODE_UPPER, 1);
   double dn  = iBands(NULL, TF1, BandPeriod, BandDev, 0, PRICE_CLOSE, MODE_LOWER, 1);
   double mid = iBands(NULL, TF1, BandPeriod, BandDev, 0, PRICE_CLOSE, MODE_MAIN, 1);
   double rsi = iRSI(NULL, TF1, RsiPeriod, PRICE_CLOSE, 1), c1 = iClose(NULL, TF1, 1);
   if(c1 < dn && rsi < RsiLow)       OpenMarket(OP_BUY,  RangeSlAtr * atr, mid, RiskRangePct, MAGIC_RANGE, "range");
   else if(c1 > up && rsi > RsiHigh) OpenMarket(OP_SELL, RangeSlAtr * atr, mid, RiskRangePct, MAGIC_RANGE, "range");
}

void RangeManage()
{
   bool trending = (iADX(NULL, TF4, AtrPeriod, PRICE_CLOSE, MODE_MAIN, 1) >= AdxTrendMin);
   for(int i = OrdersTotal() - 1; i >= 0; i--)
   {
      if(!OrderSelect(i, SELECT_BY_POS, MODE_TRADES)) continue;
      if(OrderSymbol() != Symbol() || OrderMagicNumber() != MAGIC_RANGE) continue;
      if(OrderType() != OP_BUY && OrderType() != OP_SELL) continue;
      int ticket = OrderTicket();
      if(iBarShift(NULL, TF1, OrderOpenTime(), false) >= RangeMaxBars) { ClosePosition(ticket, "range", "timeout"); continue; }
      if(trending) ClosePosition(ticket, "range", "regime changed");
   }
}

//+------------------------------------------------------------------+
//| C. 押し目                                                         |
//+------------------------------------------------------------------+
int PullDir()
{
   double f = iMA(NULL, TF4, PullFastEma, 0, MODE_EMA, PRICE_CLOSE, 1);
   double s = iMA(NULL, TF4, PullSlowEma, 0, MODE_EMA, PRICE_CLOSE, 1);
   double c = iClose(NULL, TF4, 1);
   if(f > s && c > s) return(1);
   if(f < s && c < s) return(-1);
   return(0);
}

void PullTry()
{
   int dir = PullDir();
   if(dir == 0) return;
   if(iADX(NULL, TF4, AtrPeriod, PRICE_CLOSE, MODE_MAIN, 1) < PullAdxMin) return;
   double atr = iATR(NULL, TF1, AtrPeriod, 1);
   if(atr <= 0) return;
   double ema = iMA(NULL, TF1, PullEma, 0, MODE_EMA, PRICE_CLOSE, 1);
   double o1 = iOpen(NULL, TF1, 1), c1 = iClose(NULL, TF1, 1);
   RefreshRates();
   if(dir == 1 && LL(TF1, 3, 1) < ema && c1 > ema && c1 > o1)
   {
      double d = MathMax(Ask - (LL(TF1, 5, 1) - 0.2 * atr), PullSlAtr * atr);
      OpenMarket(OP_BUY, d, Ask + PullTpR * d, RiskPullbackPct, MAGIC_PULL, "pull");
   }
   else if(dir == -1 && HH(TF1, 3, 1) > ema && c1 < ema && c1 < o1)
   {
      double d2 = MathMax((HH(TF1, 5, 1) + 0.2 * atr) - Bid, PullSlAtr * atr);
      OpenMarket(OP_SELL, d2, Bid - PullTpR * d2, RiskPullbackPct, MAGIC_PULL, "pull");
   }
}

void PullManage()
{
   double atr = iATR(NULL, TF1, AtrPeriod, 1), c1 = iClose(NULL, TF1, 1);
   int dir = PullDir();
   for(int i = OrdersTotal() - 1; i >= 0; i--)
   {
      if(!OrderSelect(i, SELECT_BY_POS, MODE_TRADES)) continue;
      if(OrderSymbol() != Symbol() || OrderMagicNumber() != MAGIC_PULL) continue;
      int type = OrderType(), ticket = OrderTicket();
      if(type != OP_BUY && type != OP_SELL) continue;
      double open = OrderOpenPrice();
      if((type == OP_BUY && dir == -1) || (type == OP_SELL && dir == 1)) { ClosePosition(ticket, "pull", "trend flipped"); continue; }
      if(atr <= 0) continue;
      // 損切りが建値より有利になる場合だけ追いかける
      double ns = (type == OP_BUY) ? c1 - PullTrailAtr * atr : c1 + PullTrailAtr * atr;
      if((type == OP_BUY && ns > open) || (type == OP_SELL && ns < open)) TrailTo(ticket, type, ns);
   }
}

//+------------------------------------------------------------------+
//| D. ゾーン                                                         |
//+------------------------------------------------------------------+
bool IsSwing(ENUM_TIMEFRAMES tf, int i, int k, int type)
{
   if(i - k < 1) return(false);
   if(type == 1)
   {
      double h = iHigh(NULL, tf, i);
      for(int j = 1; j <= k; j++) { if(iHigh(NULL, tf, i + j) > h) return(false); if(iHigh(NULL, tf, i - j) >= h) return(false); }
      return(true);
   }
   double l = iLow(NULL, tf, i);
   for(int m = 1; m <= k; m++) { if(iLow(NULL, tf, i + m) < l) return(false); if(iLow(NULL, tf, i - m) <= l) return(false); }
   return(true);
}

int GetSwings(ENUM_TIMEFRAMES tf, int k, int lookback, double &sp[], int &si[], int &st[], int maxN)
{
   ArrayResize(sp, maxN); ArrayResize(si, maxN); ArrayResize(st, maxN);
   int n = 0, lim = MathMin(lookback, iBars(NULL, tf) - k - 2);
   for(int i = k + 1; i <= lim && n < maxN; i++)
   {
      int t = 0;
      if(IsSwing(tf, i, k, 1)) t = 1; else if(IsSwing(tf, i, k, -1)) t = -1;
      if(t == 0) continue;
      double p = (t == 1) ? iHigh(NULL, tf, i) : iLow(NULL, tf, i);
      if(n > 0 && st[n - 1] == t)
      {
         if((t == 1 && p > sp[n - 1]) || (t == -1 && p < sp[n - 1])) { sp[n - 1] = p; si[n - 1] = i; }
         continue;
      }
      sp[n] = p; si[n] = i; st[n] = t; n++;
   }
   return(n);
}

void ZoneUpdateStructure()
{
   double sp[]; int si[]; int st[];
   int n = GetSwings(ZoneTrendTF, ZoneTrendSwing, 400, sp, si, st, 10);
   double h1 = 0, h2 = 0, l1 = 0, l2 = 0;
   for(int i = 0; i < n; i++)
   {
      if(st[i] == 1) { if(h1 == 0) h1 = sp[i]; else if(h2 == 0) h2 = sp[i]; }
      else           { if(l1 == 0) l1 = sp[i]; else if(l2 == 0) l2 = sp[i]; }
   }
   int dir = 0;
   if(h1 > 0 && h2 > 0 && l1 > 0 && l2 > 0)
   {
      if(h1 > h2 && l1 > l2) dir = 1;
      if(h1 < h2 && l1 < l2) dir = -1;
   }
   bool ok = false;
   double outer = 0, inner = 0, target = 0;
   datetime id = 0;
   if(dir != 0)
   {
      n = GetSwings(ZoneTF, ZoneSwing, 500, sp, si, st, 14);
      double atr = iATR(NULL, ZoneTF, AtrPeriod, 1);
      for(int a = 0; a + 2 < n && atr > 0; a++)
      {
         if(st[a] != dir) continue;
         bool renewed = (dir == -1) ? (sp[a] < sp[a + 2]) : (sp[a] > sp[a + 2]);
         if(!renewed) continue;
         int idx = si[a + 1];
         outer = sp[a + 1];
         inner = outer;
         for(int j = MathMax(1, idx - ZoneSwing); j <= idx + ZoneSwing; j++)
            inner = (dir == -1) ? MathMin(inner, iLow(NULL, ZoneTF, j)) : MathMax(inner, iHigh(NULL, ZoneTF, j));
         double w = MathAbs(outer - inner);
         if(w > MaxZoneAtr * atr) w = MaxZoneAtr * atr;
         if(w < 0.2 * atr)        w = 0.2 * atr;
         inner = (dir == -1) ? outer - w : outer + w;
         target = sp[a];
         ok = true;
         for(int c = idx - 1; c >= 1; c--)
         {
            double cl = iClose(NULL, ZoneTF, c);
            if((dir == -1 && cl > outer) || (dir == 1 && cl < outer)) { ok = false; break; }
         }
         id = iTime(NULL, ZoneTF, idx);
         break;
      }
   }
   if(dir != g_zDir || id != g_zId || ok != g_zOk)
   {
      g_zTouch = 0; g_zActedRef = 0;
      ZoneCancelPending("structure changed");
   }
   g_zDir = dir; g_zOk = ok; g_zOuter = outer; g_zInner = inner; g_zTarget = target; g_zId = id;
}

void ZoneEvaluate()
{
   int dir = g_zDir;
   if(ZoneOnePerZone && g_zBlockedId == g_zId) return;
   if(g_zTouch == 0)
   {
      bool touched = (dir == -1) ? (iHigh(NULL, ZoneEntryTF, 1) >= g_zInner) : (iLow(NULL, ZoneEntryTF, 1) <= g_zInner);
      if(!touched) return;
      g_zTouch = iTime(NULL, ZoneEntryTF, 1);
      g_zActedRef = 0;
   }
   int tb = iBarShift(NULL, ZoneEntryTF, g_zTouch, false);
   if(tb > ZoneMaxSetupBars) { g_zTouch = 0; g_zActedRef = 0; return; }
   if(tb < ZoneWaitBars) return;

   double ext = (dir == -1) ? HH(ZoneEntryTF, tb, 1) : LL(ZoneEntryTF, tb, 1);
   double ref = 0; datetime refTime = 0;
   for(int i = ZoneEntrySwing + 1; i <= tb; i++)
   {
      if(IsSwing(ZoneEntryTF, i, ZoneEntrySwing, dir))
      {
         ref = (dir == 1) ? iHigh(NULL, ZoneEntryTF, i) : iLow(NULL, ZoneEntryTF, i);
         refTime = iTime(NULL, ZoneEntryTF, i);
         break;
      }
   }
   if(ref == 0 || refTime == g_zActedRef) return;
   double c1 = iClose(NULL, ZoneEntryTF, 1);
   if((dir == -1 && c1 >= ref) || (dir == 1 && c1 <= ref)) return;
   g_zActedRef = refTime;

   double m1 = iMA(NULL, ZoneEntryTF, 20, 0, MODE_SMA, PRICE_CLOSE, 1), m4 = iMA(NULL, ZoneEntryTF, 20, 0, MODE_SMA, PRICE_CLOSE, 4);
   if((dir == -1 && m1 > m4) || (dir == 1 && m1 < m4)) return;

   RefreshRates();
   double spread = Ask - Bid, entry = NormalizeDouble(ref, Digits);
   double sl = NormalizeDouble((dir == -1) ? ext + ZoneSlBufferSpreads * spread : ext - ZoneSlBufferSpreads * spread, Digits);
   double risk = MathAbs(sl - entry);
   double reward = (dir == -1) ? (entry - g_zTarget) : (g_zTarget - entry);
   if(risk <= 0 || risk < ZoneMinSlSpreadMult * spread || reward < ZoneMinRR * risk) return;
   double lots = CalcLots(risk, RiskZonePct);
   if(lots <= 0) return;
   double minDist = MarketInfo(Symbol(), MODE_STOPLEVEL) * Point, tp = NormalizeDouble(g_zTarget, Digits);
   int type = (dir == -1) ? OP_SELLLIMIT : OP_BUYLIMIT;
   bool far = (dir == -1) ? (entry - Bid > minDist + Point) : (Ask - entry > minDist + Point);
   if(!far) return;   // 水準が近すぎて指値を置けないときは見送る
   int ticket = OrderSend(Symbol(), type, lots, entry, SlippagePoints, sl, tp, "TGM zone", MAGIC_ZONE, 0, clrNONE);
   if(ticket < 0) { Log("ERROR", "zone", type, lots, entry, sl, "OrderSend " + IntegerToString(GetLastError())); return; }
   g_zPending = ticket;
   g_zPendingTime = iTime(NULL, ZoneEntryTF, 0);
   Log("PLACE", "zone", type, lots, entry, sl, "target " + DoubleToString(tp, Digits));
}

void ZoneManagePending()
{
   if(g_zPending < 0) return;
   if(!OrderSelect(g_zPending, SELECT_BY_TICKET) || OrderCloseTime() != 0 || OrderType() <= OP_SELL) { g_zPending = -1; return; }
   if(iBarShift(NULL, ZoneEntryTF, g_zPendingTime, false) >= ZonePendingBars) ZoneCancelPending("not filled in time");
}

void ZoneCancelPending(string reason)
{
   if(g_zPending < 0) return;
   if(OrderSelect(g_zPending, SELECT_BY_TICKET) && OrderCloseTime() == 0 && OrderType() > OP_SELL)
      if(OrderDelete(g_zPending)) Log("CANCEL", "zone", -1, 0, 0, 0, reason);
   g_zPending = -1;
}

// 半分利確して建値へ。損切りで終わったゾーンには印を付ける
void ZoneManagePosition()
{
   for(int i = OrdersTotal() - 1; i >= 0; i--)
   {
      if(!OrderSelect(i, SELECT_BY_POS, MODE_TRADES)) continue;
      if(OrderSymbol() != Symbol() || OrderMagicNumber() != MAGIC_ZONE) continue;
      int type = OrderType();
      if(type != OP_BUY && type != OP_SELL) continue;
      int ticket = OrderTicket();
      double open = OrderOpenPrice(), sl = OrderStopLoss(), tp = OrderTakeProfit(), lots = OrderLots();
      if(sl == 0) continue;
      bool atRisk = (type == OP_BUY) ? (sl < open - Point) : (sl > open + Point);
      if(!atRisk) continue;
      g_zBlockedId = g_zId;   // このゾーンで1回入った。建値に移れば解除する
      double risk = MathAbs(open - sl);
      RefreshRates();
      double gain = (type == OP_BUY) ? (Bid - open) : (open - Ask);
      if(gain < ZoneTp1R * risk) continue;
      if(!OrderModify(ticket, open, NormalizeDouble(open, Digits), tp, 0, clrNONE)) { Print("建値への移動に失敗: ", GetLastError()); continue; }
      g_zBlockedId = 0;
      double step = MarketInfo(Symbol(), MODE_LOTSTEP), minLot = MarketInfo(Symbol(), MODE_MINLOT);
      double half = MathFloor(lots / 2.0 / step) * step;
      if(half >= minLot && lots - half >= minLot)
      {
         double price = (type == OP_BUY) ? Bid : Ask;
         if(OrderClose(ticket, NormalizeDouble(half, 2), price, SlippagePoints, clrNONE)) Log("PARTIAL", "zone", type, half, price, 0, "half closed");
      }
   }
}

//+------------------------------------------------------------------+
void Log(string ev, string tag, int type, double lots, double price, double sl, string note)
{
   if(!WriteLog) return;
   string name = "TotoGoldMulti_" + Symbol() + "_" + IntegerToString(MagicBase) + ".csv";
   int h = FileOpen(name, FILE_CSV | FILE_READ | FILE_WRITE | FILE_SHARE_READ, ',');
   if(h == INVALID_HANDLE) return;
   FileSeek(h, 0, SEEK_END);
   string side = (type == OP_BUY || type == OP_BUYLIMIT) ? "buy" : ((type == OP_SELL || type == OP_SELLLIMIT) ? "sell" : "");
   FileWrite(h, TimeToString(TimeCurrent(), TIME_DATE | TIME_MINUTES), ev, tag, side, DoubleToString(lots, 2),
             DoubleToString(price, Digits), DoubleToString(sl, Digits), DoubleToString(AccountEquity(), 2),
             DoubleToString(OpenRiskPct(), 2), note);
   FileClose(h);
}
//+------------------------------------------------------------------+
