//+------------------------------------------------------------------+
//| TotoCombo.mq4  v0.31                                             |
//| 短期(5分足など)の押し目・戻りと、中期(1時間足)の押し目・戻りを   |
//| 1つの EA で動かす。どちらも上位足の流れの向きにだけ入る。          |
//|  - チャートは短期の足(既定は M5)に入れる                          |
//|  - 1回の損失を資金の一定割合に固定して枚数を決める                 |
//|  - スプレッドが損切り幅に対して大きいときは入らない                |
//|  - マーチンゲール、損切りなしの買い増しは実装しない                |
//| 利益を保証するものではない。必ずデモ口座で確かめてから使うこと。   |
//+------------------------------------------------------------------+
#property strict
#property version   "1.04"
#property description "Scalp pullback (M5) + mid-term pullback (H1), both with higher-timeframe trend"

//---- 資金管理
input double RiskScalpPct       = 0.25;  // 短期: 1回の損失の上限(資金に対する%)
input double RiskMidPct         = 0.5;   // 中期: 1回の損失の上限(資金に対する%)
input double MaxDailyLossPct    = 2.0;   // 1日の損失の上限(%)。超えたらその日は新規なし
input double MaxTotalDDPct      = 15.0;  // 最高額からの下落の上限(%)。超えたら全決済して停止
input double MaxLots            = 100.0; // 1回の枚数の上限(保険)
//---- 安全装置
input double MinSlSpreadMult    = 5.0;   // 損切り幅がスプレッドのこの倍数より小さいときは入らない
input int    SlippagePoints     = 20;    // 許す約定のずれ(ポイント)
input int    MaxConsecLosses    = 5;     // 連敗がこの回数に達したら、その手法を休む
input int    PauseHoursAfterLosses = 12; // 連敗後に休む時間
input int    FridayStopHour     = 20;    // 金曜はこの時刻以降、新規なし(サーバー時間)
//---- 短期(スキャルピング)
input bool   UseScalp           = true;
input ENUM_TIMEFRAMES ScalpTF   = PERIOD_M5;
input int    ScalpStartHour     = 3;     // 新規を許す開始時刻(サーバー時間)
input int    ScalpEndHour       = 22;    // 新規を許す終了時刻(サーバー時間)
input int    ScalpMaxPerDay     = 12;    // 1日の新規の上限
input int    ScalpBandPeriod    = 20;
input double ScalpBandDev       = 2.0;
input int    ScalpRsiPeriod     = 7;
input double ScalpRsiLow        = 25.0;
input double ScalpRsiHigh       = 75.0;
input double ScalpSlAtr         = 1.5;   // 損切り幅(短期足の ATR の何倍)
input double ScalpMinReward     = 0.6;   // 利確までの距離が損切り幅のこの倍数に満たなければ入らない
input int    ScalpMaxBars       = 18;    // この本数を超えたら時間切れで手じまう
//---- 中期(1時間足)
input bool   UseMid             = true;
input double MidAdxMin          = 20.0;  // 4時間足の ADX がこれ以上のときだけ
input int    MidPullEma         = 20;    // 押し目・戻りを測る移動平均(1時間足)
input double MidSlAtr           = 1.0;   // 損切り幅の下限(1時間足の ATR の何倍)
input double MidTpR             = 3.0;   // 利確(損切り幅の何倍)
input double MidTrailAtr        = 2.5;   // 含み益が損切り幅を超えたら、この幅で追いかける
//---- 共通
input int    TrendFastEma       = 50;    // 流れの向き: 上位足の短いほうの移動平均
input int    TrendSlowEma       = 200;   // 流れの向き: 上位足の長いほうの移動平均
input int    AtrPeriod          = 14;
input int    MagicBase          = 271900;
input bool   WriteLog           = true;

#define MAGIC_SCALP (MagicBase+1)
#define MAGIC_MID   (MagicBase+2)

datetime g_lastScalpBar = 0, g_lastMidBar = 0;
int      g_dayKey = -1, g_scalpToday = 0;
double   g_dayStartEq = 0, g_peakEq = 0;
bool     g_halted = false;
string   g_prefix;

//+------------------------------------------------------------------+
int OnInit()
{
   g_prefix = "TC_" + Symbol() + "_" + IntegerToString(MagicBase) + "_";
   if(RiskScalpPct <= 0 || RiskScalpPct > 1.0 || RiskMidPct <= 0 || RiskMidPct > 2.0)
   {
      Print("損失の上限(%)が範囲外です。短期は 1.0 以下、中期は 2.0 以下にしてください。");
      return(INIT_PARAMETERS_INCORRECT);
   }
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

   datetime sb = iTime(NULL, ScalpTF, 0);
   datetime mb = iTime(NULL, PERIOD_H1, 0);
   bool newScalp = (sb != g_lastScalpBar);
   bool newMid   = (mb != g_lastMidBar);
   if(!newScalp && !newMid) return;
   g_lastScalpBar = sb;
   g_lastMidBar = mb;

   if(iBars(NULL, PERIOD_H4) < TrendSlowEma + 20 || iBars(NULL, PERIOD_H1) < TrendSlowEma + 20) return;
   // 短期足のデータは、短期を使うときだけ必要(中期だけの検証で、短期足のデータが無い期間を止めないため)
   bool scalpReady = (iBars(NULL, ScalpTF) >= 100);

   if(newScalp) ManageScalp();
   if(newMid)   ManageMid();

   if(!CommonEntryAllowed()) return;

   if(UseScalp && scalpReady && newScalp && CountPositions(MAGIC_SCALP) == 0 && !Paused(MAGIC_SCALP)) TryScalp();
   if(UseMid   && newMid   && CountPositions(MAGIC_MID)   == 0 && !Paused(MAGIC_MID))   TryMid();
}

//+------------------------------------------------------------------+
void UpdateEquityStats()
{
   double eq = AccountEquity();
   int key = Year() * 1000 + DayOfYear();
   if(key != g_dayKey) { g_dayKey = key; g_dayStartEq = eq; g_scalpToday = 0; }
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
      Alert("TotoCombo: 下落の上限に達したため、全決済して停止しました。");
   }
}

bool CommonEntryAllowed()
{
   if(!IsTradeAllowed()) return(false);
   int dow = DayOfWeek();
   if(dow == 0 || dow == 6) return(false);
   if(dow == 5 && Hour() >= FridayStopHour) return(false);
   if(g_dayStartEq > 0 && (g_dayStartEq - AccountEquity()) / g_dayStartEq * 100.0 >= MaxDailyLossPct) return(false);
   return(true);
}

// 上位足の流れの向き: 1 = 上、-1 = 下、0 = はっきりしない
int TrendDir(ENUM_TIMEFRAMES tf)
{
   double f = iMA(NULL, tf, TrendFastEma, 0, MODE_EMA, PRICE_CLOSE, 1);
   double s = iMA(NULL, tf, TrendSlowEma, 0, MODE_EMA, PRICE_CLOSE, 1);
   double c = iClose(NULL, tf, 1);
   if(f > s && c > s) return(1);
   if(f < s && c < s) return(-1);
   return(0);
}

//+------------------------------------------------------------------+
//| 短期: 1時間足の流れの向きに、短期足の行きすぎた押し・戻りで入る    |
//+------------------------------------------------------------------+
void TryScalp()
{
   int h = Hour();
   if(h < ScalpStartHour || h >= ScalpEndHour) return;
   if(g_scalpToday >= ScalpMaxPerDay) return;
   int dir = TrendDir(PERIOD_H1);
   if(dir == 0) return;

   double atr = iATR(NULL, ScalpTF, AtrPeriod, 1);
   if(atr <= 0) return;
   double up  = iBands(NULL, ScalpTF, ScalpBandPeriod, ScalpBandDev, 0, PRICE_CLOSE, MODE_UPPER, 1);
   double dn  = iBands(NULL, ScalpTF, ScalpBandPeriod, ScalpBandDev, 0, PRICE_CLOSE, MODE_LOWER, 1);
   double mid = iBands(NULL, ScalpTF, ScalpBandPeriod, ScalpBandDev, 0, PRICE_CLOSE, MODE_MAIN, 1);
   double rsi = iRSI(NULL, ScalpTF, ScalpRsiPeriod, PRICE_CLOSE, 1);
   double c1  = iClose(NULL, ScalpTF, 1);
   double slDist = ScalpSlAtr * atr;

   if(dir == 1 && c1 < dn && rsi < ScalpRsiLow)
   {
      if(mid - Ask < ScalpMinReward * slDist) return;
      if(OpenPosition(OP_BUY, slDist, mid, RiskScalpPct, MAGIC_SCALP, "TC scalp")) g_scalpToday++;
   }
   else if(dir == -1 && c1 > up && rsi > ScalpRsiHigh)
   {
      if(Bid - mid < ScalpMinReward * slDist) return;
      if(OpenPosition(OP_SELL, slDist, mid, RiskScalpPct, MAGIC_SCALP, "TC scalp")) g_scalpToday++;
   }
}

void ManageScalp()
{
   for(int i = OrdersTotal() - 1; i >= 0; i--)
   {
      if(!OrderSelect(i, SELECT_BY_POS, MODE_TRADES)) continue;
      if(OrderSymbol() != Symbol() || OrderMagicNumber() != MAGIC_SCALP) continue;
      if(OrderType() != OP_BUY && OrderType() != OP_SELL) continue;
      int held = iBarShift(NULL, ScalpTF, OrderOpenTime(), false);
      if(held >= ScalpMaxBars) ClosePosition(OrderTicket(), "scalp timeout");
   }
}

//+------------------------------------------------------------------+
//| 中期: 4時間足の流れの向きに、1時間足の押し目・戻りで入る           |
//+------------------------------------------------------------------+
void TryMid()
{
   int dir = TrendDir(PERIOD_H4);
   if(dir == 0) return;
   if(iADX(NULL, PERIOD_H4, AtrPeriod, PRICE_CLOSE, MODE_MAIN, 1) < MidAdxMin) return;

   double atr = iATR(NULL, PERIOD_H1, AtrPeriod, 1);
   if(atr <= 0) return;
   double ema = iMA(NULL, PERIOD_H1, MidPullEma, 0, MODE_EMA, PRICE_CLOSE, 1);
   double o1 = iOpen(NULL, PERIOD_H1, 1), c1 = iClose(NULL, PERIOD_H1, 1);
   double lo3 = iLow(NULL, PERIOD_H1, iLowest(NULL, PERIOD_H1, MODE_LOW, 3, 1));
   double hi3 = iHigh(NULL, PERIOD_H1, iHighest(NULL, PERIOD_H1, MODE_HIGH, 3, 1));
   double lo5 = iLow(NULL, PERIOD_H1, iLowest(NULL, PERIOD_H1, MODE_LOW, 5, 1));
   double hi5 = iHigh(NULL, PERIOD_H1, iHighest(NULL, PERIOD_H1, MODE_HIGH, 5, 1));

   if(dir == 1 && lo3 < ema && c1 > ema && c1 > o1)
   {
      // 損切りは直近の安値の少し下。近すぎるときは ATR を下限にする
      double slDist = MathMax(Ask - (lo5 - 0.2 * atr), MidSlAtr * atr);
      OpenPosition(OP_BUY, slDist, Ask + MidTpR * slDist, RiskMidPct, MAGIC_MID, "TC mid");
   }
   else if(dir == -1 && hi3 > ema && c1 < ema && c1 < o1)
   {
      double slDist2 = MathMax((hi5 + 0.2 * atr) - Bid, MidSlAtr * atr);
      OpenPosition(OP_SELL, slDist2, Bid - MidTpR * slDist2, RiskMidPct, MAGIC_MID, "TC mid");
   }
}

void ManageMid()
{
   double atr = iATR(NULL, PERIOD_H1, AtrPeriod, 1);
   if(atr <= 0) return;
   double c1 = iClose(NULL, PERIOD_H1, 1);
   double minDist = MarketInfo(Symbol(), MODE_STOPLEVEL) * Point;
   for(int i = OrdersTotal() - 1; i >= 0; i--)
   {
      if(!OrderSelect(i, SELECT_BY_POS, MODE_TRADES)) continue;
      if(OrderSymbol() != Symbol() || OrderMagicNumber() != MAGIC_MID) continue;
      int type = OrderType();
      if(type != OP_BUY && type != OP_SELL) continue;
      int ticket = OrderTicket();
      double open = OrderOpenPrice(), sl = OrderStopLoss(), tp = OrderTakeProfit();

      // 流れが変わったら手じまい
      if((type == OP_BUY && TrendDir(PERIOD_H4) == -1) || (type == OP_SELL && TrendDir(PERIOD_H4) == 1))
      {
         ClosePosition(ticket, "mid trend flipped");
         continue;
      }
      // 含み益が出てきたら、損切りを有利な方向にだけ動かす
      if(type == OP_BUY)
      {
         double ns = NormalizeDouble(c1 - MidTrailAtr * atr, Digits);
         if(ns > open && ns > sl + Point && Bid - ns > minDist)
            if(!OrderModify(ticket, open, ns, tp, 0, clrNONE)) Print("損切りの変更に失敗: ", GetLastError());
      }
      else
      {
         double ns2 = NormalizeDouble(c1 + MidTrailAtr * atr, Digits);
         if(ns2 < open && (sl == 0 || ns2 < sl - Point) && ns2 - Ask > minDist)
            if(!OrderModify(ticket, open, ns2, tp, 0, clrNONE)) Print("損切りの変更に失敗: ", GetLastError());
      }
   }
}

//+------------------------------------------------------------------+
//| 枚数の計算: 損切りにかかったときの損失 = 資金 × riskPct            |
//+------------------------------------------------------------------+
double CalcLots(double slDist, double riskPct)
{
   double tickValue = MarketInfo(Symbol(), MODE_TICKVALUE);
   double tickSize  = MarketInfo(Symbol(), MODE_TICKSIZE);
   double step      = MarketInfo(Symbol(), MODE_LOTSTEP);
   double minLot    = MarketInfo(Symbol(), MODE_MINLOT);
   double maxLot    = MathMin(MarketInfo(Symbol(), MODE_MAXLOT), MaxLots);
   if(tickValue <= 0 || tickSize <= 0 || step <= 0 || slDist <= 0) return(0);
   double riskMoney  = AccountEquity() * riskPct / 100.0;
   double lossPerLot = slDist / tickSize * tickValue;
   if(lossPerLot <= 0) return(0);
   double lots = MathFloor(riskMoney / lossPerLot / step) * step;
   if(lots < minLot) return(0);          // 最小枚数でも損失の上限を超えるときは見送る
   if(lots > maxLot) lots = maxLot;
   return(NormalizeDouble(lots, 2));
}

//+------------------------------------------------------------------+
//| 注文: 成行で入ってから損切り・利確を付ける。付かなければ決済する   |
//+------------------------------------------------------------------+
bool OpenPosition(int type, double slDist, double tpPrice, double riskPct, int magic, string comment)
{
   RefreshRates();
   double spread = Ask - Bid;
   double minDist = MarketInfo(Symbol(), MODE_STOPLEVEL) * Point;
   if(slDist <= minDist + spread) return(false);
   if(MinSlSpreadMult > 0 && slDist < MinSlSpreadMult * spread) { Log("SKIP", type, 0, 0, 0, comment + ": spread too large for stop"); return(false); }
   double lots = CalcLots(slDist, riskPct);
   if(lots <= 0) { Log("SKIP", type, 0, 0, 0, comment + ": lot below minimum for risk"); return(false); }
   if(AccountFreeMarginCheck(Symbol(), type, lots) <= 0) { Log("SKIP", type, lots, 0, 0, comment + ": margin"); return(false); }

   double price = (type == OP_BUY) ? Ask : Bid;
   int ticket = OrderSend(Symbol(), type, lots, price, SlippagePoints, 0, 0, comment, magic, 0, clrNONE);
   if(ticket < 0)
   {
      Log("ERROR", type, lots, price, 0, comment + ": OrderSend " + IntegerToString(GetLastError()));
      return(false);
   }
   if(!OrderSelect(ticket, SELECT_BY_TICKET)) return(false);
   double open = OrderOpenPrice();
   double sl = (type == OP_BUY) ? open - slDist : open + slDist;
   double tp = tpPrice;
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
      Log("ERROR", type, lots, open, sl, comment + ": no stop loss set; closing " + IntegerToString(GetLastError()));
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
      if(magic != MAGIC_SCALP && magic != MAGIC_MID) continue;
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

void Log(string ev, int type, double lots, double price, double sl, string note)
{
   if(!WriteLog) return;
   string name = "TotoCombo_" + Symbol() + "_" + IntegerToString(MagicBase) + ".csv";
   int h = FileOpen(name, FILE_CSV | FILE_READ | FILE_WRITE | FILE_SHARE_READ, ',');
   if(h == INVALID_HANDLE) return;
   FileSeek(h, 0, SEEK_END);
   FileWrite(h, TimeToString(TimeCurrent(), TIME_DATE | TIME_MINUTES), ev, (type == OP_BUY ? "buy" : (type == OP_SELL ? "sell" : "")),
             DoubleToString(lots, 2), DoubleToString(price, Digits), DoubleToString(sl, Digits),
             DoubleToString(AccountEquity(), 2), DoubleToString((Ask - Bid) / Point, 0), note);
   FileClose(h);
}
//+------------------------------------------------------------------+
