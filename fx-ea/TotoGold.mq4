//+------------------------------------------------------------------+
//| TotoGold.mq4  v0.5 (ゴールドの1時間足・順張り専用)                |
//| 方針: 負けを小さく固定し、相場の状態に合った単純な手法だけを動かす |
//|  - 1回の損失を資金の一定割合に固定して枚数を決める                 |
//|  - 日次・全体の損失上限、スプレッド、連敗、週末の安全装置          |
//|  - 判断は足の確定時だけ(検証と本番の差を小さくするため)            |
//|  - マーチンゲール、損切りなしの買い増しは実装しない                |
//| 利益を保証するものではない。必ずデモ口座で確かめてから使うこと。   |
//+------------------------------------------------------------------+
#property strict
#property version   "1.06"
#property description "Risk-first EA: regime filter + trend breakout / range reversion"

//---- 資金管理
input double RiskPercent        = 0.5;   // 1回の損失の上限(資金に対する%)
input double MaxDailyLossPct    = 2.0;   // 1日の損失の上限(%)。超えたらその日は新規なし
input double MaxTotalDDPct      = 15.0;  // 最高額からの下落の上限(%)。超えたら全決済して停止
input double MaxLots            = 100.0; // 1回の枚数の上限(損失の割合で決めた枚数が優先。これは保険)
input bool   SkipIfBelowMinLot  = true;  // 最小枚数でも損失上限を超えるときは見送る
//---- 安全装置
input int    MaxSpreadPoints    = 0;     // これより広いスプレッドでは新規なし(ポイント)。0 で使わない
input double MaxSpreadAtrPct    = 10.0;  // スプレッドが値動きの幅(ATR)のこの%を超えたら新規なし。0 で使わない
input int    SlippagePoints     = 20;    // 許す約定のずれ(ポイント)
input int    MaxConsecLosses    = 4;     // 連敗がこの回数に達したら休む
input int    PauseHoursAfterLosses = 24; // 連敗後に休む時間
input int    StartHour          = 2;     // 新規を許す開始時刻(サーバー時間)
input int    EndHour            = 22;    // 新規を許す終了時刻(サーバー時間)
input int    FridayStopHour     = 18;    // 金曜はこの時刻以降、新規なし
input bool   CloseAllOnFriday   = false; // 金曜の停止時刻に全決済する
//---- 相場の判定(上位足の ADX)
input ENUM_TIMEFRAMES RegimeTF  = PERIOD_H4;
input int    AdxPeriod          = 14;
input double AdxTrendMin        = 25.0;  // これ以上ならトレンド
input double AdxRangeMax        = 20.0;  // これ以下ならもみ合い
//---- 手法A: トレンド追随(高値・安値の更新)
input bool   UseTrend           = true;
input int    BreakoutBars       = 20;    // 何本の高値・安値を抜けたら入るか
input int    TrendEmaPeriod     = 200;   // 方向の確認に使う移動平均
input double TrendSlAtr         = 2.0;   // 損切り幅(ATR の何倍)
input double TrendTrailAtr      = 3.0;   // 追いかける損切り幅(ATR の何倍)
input int    TrendExitBars      = 10;    // 逆側の何本抜けで手じまうか
//---- 手法B: もみ合いでの逆張り
input bool   UseRange           = false; // 1時間足の検証で負けが続いたため、既定では使わない
input int    BandPeriod         = 20;
input double BandDev            = 2.0;
input int    RsiPeriod          = 14;
input double RsiLow             = 30.0;
input double RsiHigh            = 70.0;
input double RangeSlAtr         = 1.5;
input int    RangeMaxBars       = 24;    // この本数を超えたら時間切れで手じまう
//---- 共通
input int    AtrPeriod          = 14;
input int    MagicBase          = 272100;
input bool   WriteLog           = true;

#define MAGIC_TREND (MagicBase+1)
#define MAGIC_RANGE (MagicBase+2)

datetime g_lastBar   = 0;
int      g_dayKey    = -1;
double   g_dayStartEq= 0;
double   g_peakEq    = 0;
bool     g_halted    = false;
string   g_prefix;

//+------------------------------------------------------------------+
int OnInit()
{
   g_prefix = "TGD_" + Symbol() + "_" + IntegerToString(MagicBase) + "_";
   if(RiskPercent <= 0 || RiskPercent > 2.0)
   {
      Print("RiskPercent は 0 より大きく 2.0 以下にしてください。");
      return(INIT_PARAMETERS_INCORRECT);
   }
   if(Period() != PERIOD_H1) Print("注意: この EA は1時間足(H1)での検証にもとづいています。いまのチャートは別の時間足です。");
   if(StringFind(Symbol(), "GOLD") < 0 && StringFind(Symbol(), "XAU") < 0) Print("注意: この EA はゴールドでの検証にもとづいています。ほかの銘柄では負けています。");
   if(AdxRangeMax > AdxTrendMin)
   {
      Print("AdxRangeMax は AdxTrendMin 以下にしてください。");
      return(INIT_PARAMETERS_INCORRECT);
   }
   g_peakEq = AccountEquity();
   g_dayStartEq = AccountEquity();
   if(!IsTesting())
   {
      if(GlobalVariableCheck(g_prefix + "peak"))   g_peakEq = MathMax(g_peakEq, GlobalVariableGet(g_prefix + "peak"));
      if(GlobalVariableCheck(g_prefix + "halted")) g_halted = (GlobalVariableGet(g_prefix + "halted") > 0.5);
      if(GlobalVariableCheck(g_prefix + "dayKey") && GlobalVariableCheck(g_prefix + "dayEq"))
      {
         g_dayKey = (int)GlobalVariableGet(g_prefix + "dayKey");
         g_dayStartEq = GlobalVariableGet(g_prefix + "dayEq");
      }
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

   // 判断は、新しい足ができたとき(=前の足が確定したとき)だけ
   if(Time[0] == g_lastBar) return;
   g_lastBar = Time[0];
   if(Bars < MathMax(TrendEmaPeriod, BreakoutBars) + 20) return;

   ManagePositions();

   if(CloseAllOnFriday && DayOfWeek() == 5 && Hour() >= FridayStopHour)
   {
      CloseAll("friday");
      return;
   }

   string why = "";
   if(!EntryAllowed(why)) return;

   int regime = Regime();
   if(UseTrend && regime == 1  && CountPositions(MAGIC_TREND) == 0 && !Paused(MAGIC_TREND)) TryTrend();
   if(UseRange && regime == -1 && CountPositions(MAGIC_RANGE) == 0 && !Paused(MAGIC_RANGE)) TryRange();
}

//+------------------------------------------------------------------+
//| 資金の記録と、全体の損失上限                                      |
//+------------------------------------------------------------------+
void UpdateEquityStats()
{
   double eq = AccountEquity();
   int key = Year() * 1000 + DayOfYear();
   if(key != g_dayKey)
   {
      g_dayKey = key;
      g_dayStartEq = eq;
      if(!IsTesting())
      {
         GlobalVariableSet(g_prefix + "dayKey", key);
         GlobalVariableSet(g_prefix + "dayEq", eq);
      }
   }
   if(eq > g_peakEq)
   {
      g_peakEq = eq;
      if(!IsTesting()) GlobalVariableSet(g_prefix + "peak", g_peakEq);
   }
   if(!g_halted && g_peakEq > 0 && (g_peakEq - eq) / g_peakEq * 100.0 >= MaxTotalDDPct)
   {
      g_halted = true;
      if(!IsTesting()) GlobalVariableSet(g_prefix + "halted", 1);
      Log("HALT", -1, 0, 0, 0, "total drawdown limit");
      CloseAll("halt");
      Alert("TotoGold: 下落の上限に達したため、全決済して停止しました。");
   }
}

bool EntryAllowed(string &why)
{
   if(!IsTradeAllowed())                         { why = "trade not allowed"; return(false); }
   double spread = (Ask - Bid) / Point;
   if(MaxSpreadPoints > 0 && spread > MaxSpreadPoints) { why = "spread"; return(false); }
   if(MaxSpreadAtrPct > 0)
   {
      double atrNow = iATR(NULL, 0, AtrPeriod, 1);
      if(atrNow > 0 && (Ask - Bid) > atrNow * MaxSpreadAtrPct / 100.0) { why = "spread vs atr"; return(false); }
   }
   int h = Hour();
   if(StartHour <= EndHour) { if(h < StartHour || h >= EndHour) { why = "hours"; return(false); } }
   else                     { if(h < StartHour && h >= EndHour) { why = "hours"; return(false); } }
   if(DayOfWeek() == 5 && h >= FridayStopHour)   { why = "friday"; return(false); }
   if(DayOfWeek() == 0 || DayOfWeek() == 6)      { why = "weekend"; return(false); }
   if(g_dayStartEq > 0 && (g_dayStartEq - AccountEquity()) / g_dayStartEq * 100.0 >= MaxDailyLossPct)
                                                 { why = "daily loss"; return(false); }
   return(true);
}

// 1: トレンド / -1: もみ合い / 0: どちらでもない(何もしない)
int Regime()
{
   double adx = iADX(NULL, RegimeTF, AdxPeriod, PRICE_CLOSE, MODE_MAIN, 1);
   if(adx >= AdxTrendMin) return(1);
   if(adx <= AdxRangeMax) return(-1);
   return(0);
}

//+------------------------------------------------------------------+
//| 手法A: トレンド追随                                               |
//+------------------------------------------------------------------+
void TryTrend()
{
   double atr = iATR(NULL, 0, AtrPeriod, 1);
   if(atr <= 0) return;
   double hi = High[iHighest(NULL, 0, MODE_HIGH, BreakoutBars, 2)];
   double lo = Low[iLowest(NULL, 0, MODE_LOW, BreakoutBars, 2)];
   double ema1 = iMA(NULL, 0, TrendEmaPeriod, 0, MODE_EMA, PRICE_CLOSE, 1);
   double ema2 = iMA(NULL, 0, TrendEmaPeriod, 0, MODE_EMA, PRICE_CLOSE, 11);
   double slDist = TrendSlAtr * atr;

   if(Close[1] > hi && Close[1] > ema1 && ema1 > ema2)
      OpenPosition(OP_BUY, slDist, 0, MAGIC_TREND, "TG trend");
   else if(Close[1] < lo && Close[1] < ema1 && ema1 < ema2)
      OpenPosition(OP_SELL, slDist, 0, MAGIC_TREND, "TG trend");
}

//+------------------------------------------------------------------+
//| 手法B: もみ合いでの逆張り                                         |
//+------------------------------------------------------------------+
void TryRange()
{
   double atr = iATR(NULL, 0, AtrPeriod, 1);
   if(atr <= 0) return;
   double up  = iBands(NULL, 0, BandPeriod, BandDev, 0, PRICE_CLOSE, MODE_UPPER, 1);
   double dn  = iBands(NULL, 0, BandPeriod, BandDev, 0, PRICE_CLOSE, MODE_LOWER, 1);
   double mid = iBands(NULL, 0, BandPeriod, BandDev, 0, PRICE_CLOSE, MODE_MAIN, 1);
   double rsi = iRSI(NULL, 0, RsiPeriod, PRICE_CLOSE, 1);
   double slDist = RangeSlAtr * atr;

   if(Close[1] < dn && rsi < RsiLow)
      OpenPosition(OP_BUY, slDist, mid, MAGIC_RANGE, "TG range");
   else if(Close[1] > up && rsi > RsiHigh)
      OpenPosition(OP_SELL, slDist, mid, MAGIC_RANGE, "TG range");
}

//+------------------------------------------------------------------+
//| 持っているポジションの管理(足の確定ごと)                          |
//+------------------------------------------------------------------+
void ManagePositions()
{
   double atr = iATR(NULL, 0, AtrPeriod, 1);
   for(int i = OrdersTotal() - 1; i >= 0; i--)
   {
      if(!OrderSelect(i, SELECT_BY_POS, MODE_TRADES)) continue;
      if(OrderSymbol() != Symbol()) continue;
      int magic = OrderMagicNumber();
      if(magic != MAGIC_TREND && magic != MAGIC_RANGE) continue;
      int type = OrderType();
      if(type != OP_BUY && type != OP_SELL) continue;
      int ticket = OrderTicket();

      if(magic == MAGIC_TREND)
      {
         // 逆側の抜けで手じまい
         double exHi = High[iHighest(NULL, 0, MODE_HIGH, TrendExitBars, 2)];
         double exLo = Low[iLowest(NULL, 0, MODE_LOW, TrendExitBars, 2)];
         if((type == OP_BUY && Close[1] < exLo) || (type == OP_SELL && Close[1] > exHi))
         {
            ClosePosition(ticket, "trend exit");
            continue;
         }
         // 損切りを有利な方向にだけ動かす
         if(atr > 0)
         {
            double minDist = MarketInfo(Symbol(), MODE_STOPLEVEL) * Point;
            double sl = OrderStopLoss();
            if(type == OP_BUY)
            {
               double ns = NormalizeDouble(Close[1] - TrendTrailAtr * atr, Digits);
               if(ns > sl + Point && Bid - ns > minDist)
                  if(!OrderModify(ticket, OrderOpenPrice(), ns, OrderTakeProfit(), 0, clrNONE))
                     Print("損切りの変更に失敗: ", GetLastError());
            }
            else
            {
               double ns2 = NormalizeDouble(Close[1] + TrendTrailAtr * atr, Digits);
               if((sl == 0 || ns2 < sl - Point) && ns2 - Ask > minDist)
                  if(!OrderModify(ticket, OrderOpenPrice(), ns2, OrderTakeProfit(), 0, clrNONE))
                     Print("損切りの変更に失敗: ", GetLastError());
            }
         }
      }
      else
      {
         // 時間切れ
         int held = iBarShift(NULL, 0, OrderOpenTime(), false);
         if(held >= RangeMaxBars) { ClosePosition(ticket, "range timeout"); continue; }
         // もみ合いが終わったら手じまい
         if(Regime() == 1) { ClosePosition(ticket, "regime changed"); continue; }
      }
   }
}

//+------------------------------------------------------------------+
//| 枚数の計算: 損切りにかかったときの損失 = 資金 × RiskPercent        |
//+------------------------------------------------------------------+
double CalcLots(double slDist)
{
   double tickValue = MarketInfo(Symbol(), MODE_TICKVALUE);
   double tickSize  = MarketInfo(Symbol(), MODE_TICKSIZE);
   double step      = MarketInfo(Symbol(), MODE_LOTSTEP);
   double minLot    = MarketInfo(Symbol(), MODE_MINLOT);
   double maxLot    = MathMin(MarketInfo(Symbol(), MODE_MAXLOT), MaxLots);
   if(tickValue <= 0 || tickSize <= 0 || step <= 0 || slDist <= 0) return(0);

   double riskMoney  = AccountEquity() * RiskPercent / 100.0;
   double lossPerLot = slDist / tickSize * tickValue;
   if(lossPerLot <= 0) return(0);
   double lots = MathFloor(riskMoney / lossPerLot / step) * step;
   if(lots < minLot)
   {
      if(SkipIfBelowMinLot) return(0);
      lots = minLot;
   }
   if(lots > maxLot) lots = maxLot;
   return(NormalizeDouble(lots, 2));
}

//+------------------------------------------------------------------+
//| 注文: 成行で入ってから損切り・利確を付ける。付かなければ決済する   |
//+------------------------------------------------------------------+
bool OpenPosition(int type, double slDist, double tpPrice, int magic, string comment)
{
   double minDist = MarketInfo(Symbol(), MODE_STOPLEVEL) * Point;
   if(slDist <= minDist + (Ask - Bid)) return(false);
   double lots = CalcLots(slDist);
   if(lots <= 0) { Log("SKIP", type, 0, 0, 0, "lot below minimum for risk"); return(false); }
   if(AccountFreeMarginCheck(Symbol(), type, lots) <= 0) { Log("SKIP", type, lots, 0, 0, "margin"); return(false); }

   RefreshRates();
   double price = (type == OP_BUY) ? Ask : Bid;
   int ticket = OrderSend(Symbol(), type, lots, price, SlippagePoints, 0, 0, comment, magic, 0, clrNONE);
   if(ticket < 0)
   {
      Log("ERROR", type, lots, price, 0, "OrderSend " + IntegerToString(GetLastError()));
      return(false);
   }
   if(!OrderSelect(ticket, SELECT_BY_TICKET)) return(false);
   double open = OrderOpenPrice();
   double sl = (type == OP_BUY) ? open - slDist : open + slDist;
   double tp = tpPrice;
   // 利確が近すぎる・逆側にあるときは、利確なしにする(時間切れと判定の変化で手じまう)
   if(tp > 0)
   {
      if(type == OP_BUY  && tp - open < minDist + Point) tp = 0;
      if(type == OP_SELL && open - tp < minDist + Point) tp = 0;
   }
   sl = NormalizeDouble(sl, Digits);
   tp = NormalizeDouble(tp, Digits);

   bool ok = false;
   for(int k = 0; k < 3 && !ok; k++)
   {
      ok = OrderModify(ticket, open, sl, tp, 0, clrNONE);
      if(!ok) { Sleep(300); RefreshRates(); }
   }
   if(!ok)
   {
      Log("ERROR", type, lots, open, sl, "no stop loss set; closing " + IntegerToString(GetLastError()));
      ClosePosition(ticket, "no SL");
      return(false);
   }
   Log("OPEN", type, lots, open, sl, comment);
   return(true);
}

bool ClosePosition(int ticket, string reason)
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
   if(ok) Log("CLOSE", type, lots, 0, 0, reason);
   else   Log("ERROR", type, lots, 0, 0, "OrderClose " + IntegerToString(GetLastError()));
   return(ok);
}

void CloseAll(string reason)
{
   for(int i = OrdersTotal() - 1; i >= 0; i--)
   {
      if(!OrderSelect(i, SELECT_BY_POS, MODE_TRADES)) continue;
      if(OrderSymbol() != Symbol()) continue;
      int magic = OrderMagicNumber();
      if(magic != MAGIC_TREND && magic != MAGIC_RANGE) continue;
      if(OrderType() != OP_BUY && OrderType() != OP_SELL) continue;
      ClosePosition(OrderTicket(), reason);
   }
}

int CountPositions(int magic)
{
   int n = 0;
   for(int i = OrdersTotal() - 1; i >= 0; i--)
   {
      if(!OrderSelect(i, SELECT_BY_POS, MODE_TRADES)) continue;
      if(OrderSymbol() == Symbol() && OrderMagicNumber() == magic) n++;
   }
   return(n);
}

//+------------------------------------------------------------------+
//| 連敗したら休む                                                    |
//+------------------------------------------------------------------+
bool Paused(int magic)
{
   if(MaxConsecLosses <= 0) return(false);
   int losses = 0;
   datetime lastClose = 0;
   // 決済の新しい順にたどる(履歴は決済時刻の順に並んでいる前提)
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

//+------------------------------------------------------------------+
//| 記録(MQL4/Files、検証時は tester/files に CSV で残す)             |
//+------------------------------------------------------------------+
void Log(string ev, int type, double lots, double price, double sl, string note)
{
   if(!WriteLog) return;
   string name = "TotoGold_" + Symbol() + "_" + IntegerToString(MagicBase) + ".csv";
   int h = FileOpen(name, FILE_CSV | FILE_READ | FILE_WRITE | FILE_SHARE_READ, ',');
   if(h == INVALID_HANDLE) return;
   FileSeek(h, 0, SEEK_END);
   FileWrite(h, TimeToString(TimeCurrent(), TIME_DATE | TIME_MINUTES), ev, (type == OP_BUY ? "buy" : (type == OP_SELL ? "sell" : "")),
             DoubleToString(lots, 2), DoubleToString(price, Digits), DoubleToString(sl, Digits),
             DoubleToString(AccountEquity(), 2), DoubleToString((Ask - Bid) / Point, 0), note);
   FileClose(h);
}
//+------------------------------------------------------------------+
