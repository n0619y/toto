import numpy as np, pandas as pd
def load(f):
    d=pd.read_csv(f,header=None,names=['d','t','o','h','l','c','v'])
    d['ts']=pd.to_datetime(d['d']+' '+d['t'],format='%Y.%m.%d %H:%M'); return d.drop(columns=['d','t']).set_index('ts')
def ema(x,n):
    return pd.Series(x).ewm(span=n,adjust=False).mean().values
def atr(d,n=14):
    pc=d['c'].shift(1); tr=np.maximum(d['h']-d['l'],np.maximum((d['h']-pc).abs(),(d['l']-pc).abs()))
    return tr.rolling(n).mean().values          # MT4 の iATR は単純平均
def adx(d,n=14):
    # MT4 の iADX に合わせて、指数平滑(2/(n+1))で計算
    up=d['h'].diff(); dn=-d['l'].diff()
    pdm=np.where((up>dn)&(up>0),up,0.0); mdm=np.where((dn>up)&(dn>0),dn,0.0)
    pc=d['c'].shift(1); tr=np.maximum(d['h']-d['l'],np.maximum((d['h']-pc).abs(),(d['l']-pc).abs())).values
    with np.errstate(divide='ignore',invalid='ignore'):
        pdi=np.where(tr>0,100*pdm/tr,0); mdi=np.where(tr>0,100*mdm/tr,0)
    pdi=ema(np.nan_to_num(pdi),n); mdi=ema(np.nan_to_num(mdi),n)
    dx=np.where(pdi+mdi>0,100*np.abs(pdi-mdi)/(pdi+mdi),0)
    return ema(dx,n)
def resample(d,rule):
    r=d.resample(rule,label='left',closed='left').agg({'o':'first','h':'max','l':'min','c':'last','v':'sum'}).dropna()
    return r
def htf_last_closed(d,h,col):
    # 各 H1 バーの開始時点で、すでに確定している上位足の値
    end=h.index+ (h.index[1]-h.index[0])
    s=pd.Series(h[col].values,index=end)
    return s.reindex(d.index,method='ffill').values
