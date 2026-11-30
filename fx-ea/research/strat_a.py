import sys,numpy as np,pandas as pd
from eng import *
def run(d,spread=0.20,BO=20,EMA=200,SL=2.0,TR=3.0,EX=10,ADXMIN=25.0,h0=2,h1=22,fri=18,pause=(4,24),use_adx=True,intrabar=True,start=None,end=None):
    h4=resample(d,'4h'); h4['adx']=adx(h4)
    A=htf_last_closed(d,h4,'adx')
    o,h,l,c=[d[k].values for k in 'ohlc']; at=atr(d); em=ema(c,EMA); idx=d.index
    hh=pd.Series(h).rolling(BO).max().values; ll=pd.Series(l).rolling(BO).min().values
    xh=pd.Series(h).rolling(EX).max().values; xl=pd.Series(l).rolling(EX).min().values
    pos=None; trades=[]; lossrun=0; pause_until=None
    for i in range(max(EMA+12,BO+3),len(d)):
        t=idx[i]
        # 持っているポジションの管理(足の始値の時点。前の足までの情報で判断)
        if pos:
            c1=c[i-1]
            if (pos['dir']==1 and c1<xl[i-2]) or (pos['dir']==-1 and c1>xh[i-2]):
                px=o[i] if pos['dir']==1 else o[i]+spread
                pos['exit']=px; pos['why']='opp'; pos['xt']=t
            else:
                ns=c1-TR*at[i-1] if pos['dir']==1 else c1+TR*at[i-1]
                if pos['dir']==1 and ns>pos['sl']: pos['sl']=ns
                if pos['dir']==-1 and ns<pos['sl']: pos['sl']=ns
                # 損切りの判定
                if pos['dir']==1:
                    hit = (l[i]<=pos['sl']) if intrabar else (o[i]<=pos['sl'])
                    if hit: pos['exit']=min(pos['sl'],o[i]) if intrabar else pos['sl']; pos['why']='sl'; pos['xt']=t
                else:
                    hit = (h[i]+spread>=pos['sl']) if intrabar else (o[i]+spread>=pos['sl'])
                    if hit: pos['exit']=max(pos['sl'],o[i]+spread) if intrabar else pos['sl']; pos['why']='sl'; pos['xt']=t
            if 'exit' in pos:
                pos['R']=pos['dir']*(pos['exit']-pos['entry'])/pos['risk']; trades.append(pos)
                if pos['R']<0:
                    lossrun+=1
                    if lossrun>=pause[0]: pause_until=t+pd.Timedelta(hours=pause[1])
                else: lossrun=0
                pos=None
                if trades[-1]['why']=='sl' and intrabar: continue   # 同じ足の中で損切りになった場合、その足では入り直さない
        if pos: continue
        if start is not None and t<start: continue
        if end is not None and t>=end: continue
        if t.hour<h0 or t.hour>=h1: continue
        if t.dayofweek==4 and t.hour>=fri: continue
        if pause_until is not None and t<pause_until: continue
        if use_adx and not (A[i]>=ADXMIN): continue
        c1=c[i-1]; a=at[i-1]
        if not np.isfinite(a) or a<=0: continue
        d_=0
        if c1>hh[i-2] and c1>em[i-1] and em[i-1]>em[i-11]: d_=1
        elif c1<ll[i-2] and c1<em[i-1] and em[i-1]<em[i-11]: d_=-1
        if d_==0: continue
        entry=o[i]+spread if d_==1 else o[i]
        risk=SL*a
        pos=dict(dir=d_,entry=entry,sl=entry-d_*risk,risk=risk,t=t)
        if pause_until is not None and t>=pause_until: lossrun=0; pause_until=None
    return pd.DataFrame(trades)
def summ(T,name=''):
    if len(T)==0: return f'{name:28s} n=0'
    R=T['R'].values; w=R[R>0].sum(); ls=-R[R<=0].sum(); cum=np.cumsum(R); dd=(np.maximum.accumulate(cum)-cum).max()
    m=R.mean(); t=m/(R.std()/len(R)**0.5) if R.std()>0 else 0
    return f'{name:28s} n={len(R):3d} win={100*(R>0).mean():4.1f}% sumR={R.sum():+7.1f} avgR={m:+.3f} PF={(w/ls if ls>0 else 9.99):4.2f} maxDD={dd:5.1f}R t={t:+.2f}'
if __name__=='__main__':
    d=load(sys.argv[1])
    for ib in (False,True):
        T=run(d,start=pd.Timestamp('2024-07-01'),intrabar=ib)
        print(summ(T,'A '+('足の中も判定' if ib else '始値のみ(テスター相当)')))
        print('   buy %+.1f/%d  sell %+.1f/%d'%(T[T.dir==1].R.sum(),(T.dir==1).sum(),T[T.dir==-1].R.sum(),(T.dir==-1).sum()))
        T['hy']=T['t'].dt.year.astype(str)+'H'+((T['t'].dt.month-1)//6+1).astype(str)
        print('   ',' '.join(f"{k}:{v.R.sum():+.1f}/{len(v)}" for k,v in T.groupby('hy')))
