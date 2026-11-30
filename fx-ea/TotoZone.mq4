//+------------------------------------------------------------------+
//| TotoZone.mq4  v0.4                                               |
//| 上位足の流れの向きに、戻り高値・押し安値のゾーンまで引きつけ、     |
//| 短い足で反転(押し安値・戻り高値の終値抜け)を確かめてから入る。     |
//|  1. 流れ: TrendTF(既定 H4)の高値・安値の切り上げ/切り下げ         |
//|  2. 場所: ZoneTF(既定 H1)で、最安値(最高値)をつけた波の起点       |
//|          =戻り高値(押し安値)と、その内側の節目のあいだ           |
//|  3. 待つ: ゾーンに触れてから WaitBars 本以上                       |
//|  4. 合図: EntryTF(既定 M5)の直近の押し安値(戻り高値)を終値で抜く  |
//|  5. 入口: 抜けた水準への戻りを指値で待つ                           |
//|  6. 損切り: 触れてからの高値(安値)の少し先                         |
//|  7. 利確: 損切り幅の Tp1R 倍で半分を利確して建値へ。               |
//|          残りは直近の安値(高値)=ZoneTF の波の終点                  |
//| チャートは EntryTF(M5)に入れる。                                  |
//| 利益を保証するものではない。必ずデモ口座で確かめてから使うこと。   |
//+------------------------------------------------------------------+
#property strict
#property version   "1.05"
#property description "Higher-timeframe structure zone + lower-timeframe reversal confirmation"

//---- 資金管理
input double RiskPercent        = 0.5;   // 1回の損失の上限(資金に対する%)
input double MaxDailyLossPct    = 2.0;   // 1日の損失の上限(%)。超えたらその日は新規なし
input double MaxTotalDDPct      = 15.0;  // 最高額からの下落の上限(%)。超えたら全決済して停止
input double MaxLots            = 100.0; // 1回の枚数の上限(保険)
//---- 時間足
input ENUM_TIMEFRAMES TrendTF   = PERIOD_H4;  // 流れを見る足
input ENUM_TIMEFRAMES ZoneTF    = PERIOD_H1;  // ゾーンを引く足
input ENUM_TIMEFRAMES EntryTF   = PERIOD_M5;  // 合図を見る足(チャートもこの足にする)
//---- 波の区切り(前後 N 本でいちばん高い・安い足を波の端とする)
input int    TrendSwing         = 5;
input int    ZoneSwing          = 5;
input int    EntrySwing         = 3;
//---- ゾーン
input double MaxZoneAtr         = 1.5;   // ゾーンの厚みの上限(ZoneTF の ATR の何倍)
//---- 合図と入口
input int    WaitBars           = 12;    // ゾーンに触れてから待つ本数(M5 で 12 本 = 1時間)
input int    MaxSetupBars       = 288;   // 触れてからこの本数を過ぎたら仕切り直す
input bool   UseMaFilter        = true;  // 合図のとき、短期の移動平均が逆向きに傾いていないこと
input int    MaPeriod           = 20;
input int    PendingBars        = 6;     // 指値をこの本数だけ待ち、約定しなければ取り消す
input double MinRR              = 1.5;   // 直近の安値(高値)までの距離が損切り幅のこの倍数に満たなければ見送る
input double MinSlSpreadMult    = 5.0;   // 損切り幅がスプレッドのこの倍数より小さいときは見送る
input double SlBufferSpreads    = 2.0;   // 損切りを高値(安値)から離す幅(スプレッドの何倍)
//---- 利確
input double Tp1R               = 1.0;   // 損切り幅のこの倍数で半分を利確し、損切りを建値へ移す
input bool   UsePartialClose    = true;
//---- 安全装置
input int    SlippagePoints     = 20;
input int    FridayStopHour     = 20;    // 金曜はこの時刻以降、新規なし(サーバー時間)
input int    AtrPeriod          = 14;
input int    MagicNumber        = 272001;
input bool   WriteLog           = true;

datetime g_lastEntryBar = 0, g_lastZoneBar = 0;
int      g_dir = 0;                 // 1 = 買い、-1 = 売り、0 = なし
bool     g_zoneOk = false;
double   g_outer = 0, g_inner = 0, g_target = 0;
datetime g_zoneId = 0, g_touch = 0, g_actedRef = 0, g_pendingTime = 0;
int      g_pendingTicket = -1;
int      g_dayKey = -1;
double   g_dayStartEq = 0, g_peakEq = 0;
bool     g_halted = false;
string   g_prefix;

//+------------------------------------------------------------------+
int OnInit()
{
   g_prefix = "TZ_" + Symbol() + "_" + IntegerToString(MagicNumber) + "_";
   if(RiskPercent <= 0 || RiskPercent > 2.0)
   {
      Print("RiskPercent は 0 より大きく 2.0 以下にしてください。");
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

   ManagePosition();

   datetime eb = iTime(NULL, EntryTF, 0);
   if(eb == g_lastEntryBar) return;
   g_lastEntryBar = eb;

   if(iBars(NULL, TrendTF) < 120 || iBars(NULL, ZoneTF) < 200 || iBars(NULL, EntryTF) < 100) return;

   datetime zb = iTime(NULL, ZoneTF, 0);
   if(zb != g_lastZoneBar)
   {
      g_lastZoneBar = zb;
      UpdateStructure();
   }

   ManagePending();
   if(!g_zoneOk || g_dir == 0) return;
   if(HasPositionOrPending()) return;
   if(!EntryAllowed()) return;
   EvaluateSetup();
}

//+------------------------------------------------------------------+
//| 波の端(スイング)                                                  |
//+------------------------------------------------------------------+
bool IsSwing(ENUM_TIMEFRAMES tf, int i, int k, int type)
{
   if(i - k < 1) return(false);
   if(type == 1)
   {
      double h = iHigh(NULL, tf, i);
      for(int j = 1; j <= k; j++)
      {
         if(iHigh(NULL, tf, i + j) > h) return(false);
         if(iHigh(NULL, tf, i - j) >= h) return(false);
      }
      return(true);
   }
   double l = iLow(NULL, tf, i);
   for(int m = 1; m <= k; m++)
   {
      if(iLow(NULL, tf, i + m) < l) return(false);
      if(iLow(NULL, tf, i - m) <= l) return(false);
   }
   return(true);
}

// 新しい順に、高値・安値が交互になるように集める。戻り値は個数
int GetSwings(ENUM_TIMEFRAMES tf, int k, int lookback, double &sp[], int &si[], int &st[], int maxN)
{
   ArrayResize(sp, maxN); ArrayResize(si, maxN); ArrayResize(st, maxN);
   int n = 0;
   int lim = MathMin(lookback, iBars(NULL, tf) - k - 2);
   for(int i = k + 1; i <= lim && n < maxN; i++)
   {
      int t = 0;
      if(IsSwing(tf, i, k, 1)) t = 1;
      else if(IsSwing(tf, i, k, -1)) t = -1;
      if(t == 0) continue;
      double p = (t == 1) ? iHigh(NULL, tf, i) : iLow(NULL, tf, i);
      if(n > 0 && st[n - 1] == t)
      {
         // 同じ種類が続いたら、より高い高値(より安い安値)を残す
         if((t == 1 && p > sp[n - 1]) || (t == -1 && p < sp[n - 1])) { sp[n - 1] = p; si[n - 1] = i; }
         continue;
      }
      sp[n] = p; si[n] = i; st[n] = t; n++;
   }
   return(n);
}

//+------------------------------------------------------------------+
//| 流れとゾーンの更新(ZoneTF の足が確定するたび)                     |
//+------------------------------------------------------------------+
void UpdateStructure()
{
   double sp[]; int si[]; int st[];

   // 1. 流れ: 直近2つの高値と安値がともに切り上げ(切り下げ)
   int n = GetSwings(TrendTF, TrendSwing, 400, sp, si, st, 10);
   double h1 = 0, h2 = 0, l1 = 0, l2 = 0;
   for(int i = 0; i < n; i++)
   {
      if(st[i] == 1)  { if(h1 == 0) h1 = sp[i]; else if(h2 == 0) h2 = sp[i]; }
      else            { if(l1 == 0) l1 = sp[i]; else if(l2 == 0) l2 = sp[i]; }
   }
   int dir = 0;
   if(h1 > 0 && h2 > 0 && l1 > 0 && l2 > 0)
   {
      if(h1 > h2 && l1 > l2) dir = 1;
      if(h1 < h2 && l1 < l2) dir = -1;
   }

   // 2. 場所: 流れの向きに高値(安値)を更新した波の起点
   bool ok = false;
   double outer = 0, inner = 0, target = 0;
   datetime id = 0;
   if(dir != 0)
   {
      n = GetSwings(ZoneTF, ZoneSwing, 500, sp, si, st, 14);
      double atr = iATR(NULL, ZoneTF, AtrPeriod, 1);
      for(int a = 0; a + 2 < n && atr > 0; a++)
      {
         if(dir == -1 && st[a] == -1 && sp[a] < sp[a + 2])
         {
            // 安値を更新した。起点は直前の高値 = 戻り高値
            int idx = si[a + 1];
            outer = sp[a + 1];
            inner = outer;
            for(int j = MathMax(1, idx - ZoneSwing); j <= idx + ZoneSwing; j++) inner = MathMin(inner, iLow(NULL, ZoneTF, j));
            if(outer - inner > MaxZoneAtr * atr) inner = outer - MaxZoneAtr * atr;
            if(outer - inner < 0.2 * atr)        inner = outer - 0.2 * atr;
            target = sp[a];
            ok = true;
            for(int c = idx - 1; c >= 1; c--) if(iClose(NULL, ZoneTF, c) > outer) { ok = false; break; }
            id = iTime(NULL, ZoneTF, idx);
            break;
         }
         if(dir == 1 && st[a] == 1 && sp[a] > sp[a + 2])
         {
            int idx2 = si[a + 1];
            outer = sp[a + 1];
            inner = outer;
            for(int j2 = MathMax(1, idx2 - ZoneSwing); j2 <= idx2 + ZoneSwing; j2++) inner = MathMax(inner, iHigh(NULL, ZoneTF, j2));
            if(inner - outer > MaxZoneAtr * atr) inner = outer + MaxZoneAtr * atr;
            if(inner - outer < 0.2 * atr)        inner = outer + 0.2 * atr;
            target = sp[a];
            ok = true;
            for(int c2 = idx2 - 1; c2 >= 1; c2--) if(iClose(NULL, ZoneTF, c2) < outer) { ok = false; break; }
            id = iTime(NULL, ZoneTF, idx2);
            break;
         }
      }
   }

   if(dir != g_dir || id != g_zoneId || ok != g_zoneOk)
   {
      // 流れかゾーンが変わったら、待ちの状態をやり直す
      g_touch = 0;
      g_actedRef = 0;
      CancelPending("structure changed");
   }
   g_dir = dir; g_zoneOk = ok; g_outer = outer; g_inner = inner; g_target = target; g_zoneId = id;
}

//+------------------------------------------------------------------+
//| 合図の判定(EntryTF の足が確定するたび)                            |
//+------------------------------------------------------------------+
void EvaluateSetup()
{
   int dir = g_dir;
   // ゾーンに触れたか
   if(g_touch == 0)
   {
      bool touched = (dir == -1) ? (iHigh(NULL, EntryTF, 1) >= g_inner) : (iLow(NULL, EntryTF, 1) <= g_inner);
      if(!touched) return;
      g_touch = iTime(NULL, EntryTF, 1);
      g_actedRef = 0;
   }
   int tb = iBarShift(NULL, EntryTF, g_touch, false);
   if(tb > MaxSetupBars) { g_touch = 0; g_actedRef = 0; return; }
   if(tb < WaitBars) return;

   // 触れてからの高値(売り)・安値(買い)
   double ext = (dir == -1) ? iHigh(NULL, EntryTF, iHighest(NULL, EntryTF, MODE_HIGH, tb, 1))
                            : iLow(NULL, EntryTF, iLowest(NULL, EntryTF, MODE_LOW, tb, 1));

   // 触れてからできた、いちばん新しい押し安値(売り)・戻り高値(買い)
   double ref = 0; datetime refTime = 0;
   for(int i = EntrySwing + 1; i <= tb; i++)
   {
      if(IsSwing(EntryTF, i, EntrySwing, dir))
      {
         ref = (dir == 1) ? iHigh(NULL, EntryTF, i) : iLow(NULL, EntryTF, i);
         refTime = iTime(NULL, EntryTF, i);
         break;
      }
   }
   if(ref == 0 || refTime == g_actedRef) return;

   double c1 = iClose(NULL, EntryTF, 1);
   bool broke = (dir == -1) ? (c1 < ref) : (c1 > ref);
   if(!broke) return;
   g_actedRef = refTime;   // 同じ水準では1回だけ判定する

   if(UseMaFilter)
   {
      double m1 = iMA(NULL, EntryTF, MaPeriod, 0, MODE_SMA, PRICE_CLOSE, 1);
      double m4 = iMA(NULL, EntryTF, MaPeriod, 0, MODE_SMA, PRICE_CLOSE, 4);
      if(dir == -1 && m1 > m4) { Log("SKIP", dir, 0, ref, 0, "ma still rising"); return; }
      if(dir == 1  && m1 < m4) { Log("SKIP", dir, 0, ref, 0, "ma still falling"); return; }
   }

   RefreshRates();
   double spread = Ask - Bid;
   double entry = NormalizeDouble(ref, Digits);
   double sl = (dir == -1) ? ext + SlBufferSpreads * spread : ext - SlBufferSpreads * spread;
   sl = NormalizeDouble(sl, Digits);
   double risk = MathAbs(sl - entry);
   double reward = (dir == -1) ? (entry - g_target) : (g_target - entry);
   if(risk <= 0) return;
   if(risk < MinSlSpreadMult * spread) { Log("SKIP", dir, 0, entry, sl, "stop too tight for spread"); return; }
   if(reward < MinRR * risk)           { Log("SKIP", dir, 0, entry, sl, "reward/risk too small"); return; }

   double lots = CalcLots(risk);
   if(lots <= 0) { Log("SKIP", dir, 0, entry, sl, "lot below minimum for risk"); return; }

   double minDist = MarketInfo(Symbol(), MODE_STOPLEVEL) * Point;
   double tp = NormalizeDouble(g_target, Digits);
   int ticket = -1;
   if(dir == -1)
   {
      if(entry - Bid > minDist + Point)
         ticket = OrderSend(Symbol(), OP_SELLLIMIT, lots, entry, SlippagePoints, sl, tp, "TZ sell", MagicNumber, 0, clrNONE);
      else if(Bid >= entry - minDist && sl - Bid > minDist + spread)
         ticket = SendMarket(OP_SELL, lots, sl, tp, "TZ sell");
   }
   else
   {
      if(Ask - entry > minDist + Point)
         ticket = OrderSend(Symbol(), OP_BUYLIMIT, lots, entry, SlippagePoints, sl, tp, "TZ buy", MagicNumber, 0, clrNONE);
      else if(Ask <= entry + minDist && Ask - sl > minDist + spread)
         ticket = SendMarket(OP_BUY, lots, sl, tp, "TZ buy");
   }
   if(ticket < 0) { Log("ERROR", dir, lots, entry, sl, "order failed " + IntegerToString(GetLastError())); return; }
   if(OrderSelect(ticket, SELECT_BY_TICKET) && OrderType() > OP_SELL)
   {
      g_pendingTicket = ticket;
      g_pendingTime = iTime(NULL, EntryTF, 0);
   }
   Log("PLACE", dir, lots, entry, sl, "target " + DoubleToString(tp, Digits));
}

// 成行で入ってから損切り・利確を付ける。付かなければ決済する
int SendMarket(int type, double lots, double sl, double tp, string comment)
{
   RefreshRates();
   double price = (type == OP_BUY) ? Ask : Bid;
   int ticket = OrderSend(Symbol(), type, lots, price, SlippagePoints, 0, 0, comment, MagicNumber, 0, clrNONE);
   if(ticket < 0) return(-1);
   bool ok = false;
   for(int k = 0; k < 3 && !ok; k++)
   {
      if(!OrderSelect(ticket, SELECT_BY_TICKET)) break;
      ok = OrderModify(ticket, OrderOpenPrice(), sl, tp, 0, clrNONE);
      if(!ok) { Sleep(300); RefreshRates(); }
   }
   if(!ok) { ClosePosition(ticket, "no SL"); return(-1); }
   return(ticket);
}

//+------------------------------------------------------------------+
//| 指値の管理                                                        |
//+------------------------------------------------------------------+
void ManagePending()
{
   if(g_pendingTicket < 0) return;
   if(!OrderSelect(g_pendingTicket, SELECT_BY_TICKET) || OrderCloseTime() != 0 || OrderType() <= OP_SELL)
   {
      g_pendingTicket = -1;   // 約定したか、もう無い
      return;
   }
   int waited = iBarShift(NULL, EntryTF, g_pendingTime, false);
   if(waited >= PendingBars) CancelPending("not filled in time");
}

void CancelPending(string reason)
{
   if(g_pendingTicket < 0) return;
   if(OrderSelect(g_pendingTicket, SELECT_BY_TICKET) && OrderCloseTime() == 0 && OrderType() > OP_SELL)
   {
      if(OrderDelete(g_pendingTicket)) Log("CANCEL", 0, 0, 0, 0, reason);
   }
   g_pendingTicket = -1;
}

bool HasPositionOrPending()
{
   for(int i = OrdersTotal() - 1; i >= 0; i--)
   {
      if(!OrderSelect(i, SELECT_BY_POS, MODE_TRADES)) continue;
      if(OrderSymbol() == Symbol() && OrderMagicNumber() == MagicNumber) return(true);
   }
   return(false);
}

//+------------------------------------------------------------------+
//| 持っているポジションの管理: 半分利確して建値へ                    |
//+------------------------------------------------------------------+
void ManagePosition()
{
   for(int i = OrdersTotal() - 1; i >= 0; i--)
   {
      if(!OrderSelect(i, SELECT_BY_POS, MODE_TRADES)) continue;
      if(OrderSymbol() != Symbol() || OrderMagicNumber() != MagicNumber) continue;
      int type = OrderType();
      if(type != OP_BUY && type != OP_SELL) continue;
      int ticket = OrderTicket();
      double open = OrderOpenPrice(), sl = OrderStopLoss(), tp = OrderTakeProfit(), lots = OrderLots();
      if(sl == 0) continue;
      // 損切りがまだ損の側にあるあいだだけ(建値に移したあとは何もしない)
      bool atRisk = (type == OP_BUY) ? (sl < open - Point) : (sl > open + Point);
      if(!atRisk) continue;
      double risk = MathAbs(open - sl);
      RefreshRates();
      double gain = (type == OP_BUY) ? (Bid - open) : (open - Ask);
      if(gain < Tp1R * risk) continue;

      // 先に損切りを建値へ移し、それから半分を利確する(順番を逆にすると、残りで同じ処理がもう一度走る)
      double be = NormalizeDouble(open, Digits);
      if(!OrderModify(ticket, open, be, tp, 0, clrNONE)) { Print("建値への移動に失敗: ", GetLastError()); continue; }
      Log("BE", (type == OP_BUY ? 1 : -1), lots, open, be, "moved stop to entry");
      if(UsePartialClose)
      {
         double step = MarketInfo(Symbol(), MODE_LOTSTEP), minLot = MarketInfo(Symbol(), MODE_MINLOT);
         double half = MathFloor(lots / 2.0 / step) * step;
         if(half >= minLot && lots - half >= minLot)
         {
            double price = (type == OP_BUY) ? Bid : Ask;
            if(OrderClose(ticket, NormalizeDouble(half, 2), price, SlippagePoints, clrNONE))
               Log("PARTIAL", (type == OP_BUY ? 1 : -1), half, price, 0, "half closed at TP1");
         }
      }
   }
}

//+------------------------------------------------------------------+
//| 資金管理と安全装置                                                |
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
      Log("HALT", 0, 0, 0, 0, "total drawdown limit");
      CancelPending("halt");
      CloseAll("halt");
      Alert("TotoZone: 下落の上限に達したため、全決済して停止しました。");
   }
}

bool EntryAllowed()
{
   if(!IsTradeAllowed()) return(false);
   int dow = DayOfWeek();
   if(dow == 0 || dow == 6) return(false);
   if(dow == 5 && Hour() >= FridayStopHour) return(false);
   if(g_dayStartEq > 0 && (g_dayStartEq - AccountEquity()) / g_dayStartEq * 100.0 >= MaxDailyLossPct) return(false);
   return(true);
}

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
   if(lots < minLot) return(0);
   if(lots > maxLot) lots = maxLot;
   return(NormalizeDouble(lots, 2));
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
   Log(ok ? "CLOSE" : "ERROR", (type == OP_BUY ? 1 : -1), lots, 0, 0, reason);
   return(ok);
}

void CloseAll(string reason)
{
   for(int i = OrdersTotal() - 1; i >= 0; i--)
   {
      if(!OrderSelect(i, SELECT_BY_POS, MODE_TRADES)) continue;
      if(OrderSymbol() != Symbol() || OrderMagicNumber() != MagicNumber) continue;
      if(OrderType() == OP_BUY || OrderType() == OP_SELL) ClosePosition(OrderTicket(), reason);
      else if(!OrderDelete(OrderTicket())) Print("指値の取り消しに失敗: ", GetLastError());
   }
}

void Log(string ev, int dir, double lots, double price, double sl, string note)
{
   if(!WriteLog) return;
   string name = "TotoZone_" + Symbol() + "_" + IntegerToString(MagicNumber) + ".csv";
   int h = FileOpen(name, FILE_CSV | FILE_READ | FILE_WRITE | FILE_SHARE_READ, ',');
   if(h == INVALID_HANDLE) return;
   FileSeek(h, 0, SEEK_END);
   FileWrite(h, TimeToString(TimeCurrent(), TIME_DATE | TIME_MINUTES), ev, (dir == 1 ? "buy" : (dir == -1 ? "sell" : "")),
             DoubleToString(lots, 2), DoubleToString(price, Digits), DoubleToString(sl, Digits),
             DoubleToString(g_outer, Digits), DoubleToString(g_inner, Digits), DoubleToString(g_target, Digits),
             DoubleToString(AccountEquity(), 2), note);
   FileClose(h);
}
//+------------------------------------------------------------------+
