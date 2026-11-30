import warnings; warnings.filterwarnings('ignore')
import numpy as np,pandas as pd,sys
from eng import load
def swings(h,l,k):
    n=len(h); out=[]
    for i in range(k,n-k):
        if h[i]==h[i-k:i+k+1].max() and (h[i]>h[i+1:i+k+1]).all() : out.append((i,1,h[i]))
        elif l[i]==l[i-k:i+k+1].min() and (l[i]<l[i+1:i+k+1]).all(): out.append((i,-1,l[i]))
    # 交互になるように詰める
    z=[]
    for s in out:
        if z and z[-1][1]==s[1]:
            if (s[1]==1 and s[2]>z[-1][2]) or (s[1]==-1 and s[2]<z[-1][2]): z[-1]=s
        else: z.append(s)
    return z
def events(d,k,maxbars=300):
    """ロジック4: 天井T(0)・その前の押し安値P(100)。Pを終値で割ったあと、どこまで伸びて終わったか(T-L)/(T-P)。上向きは鏡写し"""
    h,l,c=d['h'].values,d['l'].values,d['c'].values; z=swings(h,l,k); ev=[]
    for a in range(1,len(z)):
        iP,tP,P=z[a-1]; iT,tT,T=z[a]
        if tT==1 and tP==-1: sgn=-1      # 天井からの下げ
        elif tT==-1 and tP==1: sgn=1     # 底からの上げ
        else: continue
        w=abs(T-P)
        if w<=0: continue
        # T のあと、P を終値で抜ける最初の足
        brk=None
        for j in range(iT+1,min(iT+maxbars,len(c))):
            if (sgn==-1 and h[j]>T) or (sgn==1 and l[j]<T): break      # 先に天井(底)を更新したら不成立
            if (sgn==-1 and c[j]<P) or (sgn==1 and c[j]>P): brk=j; break
        if brk is None: continue
        # 伸びの終わり方 D1: P の内側へ終値で戻るまでの最大の伸び
        ext1=None; best=c[brk]
        for j in range(brk,min(brk+maxbars,len(c))):
            best=min(best,l[j]) if sgn==-1 else max(best,h[j])
            if j>brk and ((sgn==-1 and c[j]>P) or (sgn==1 and c[j]<P)): break
        ext1=abs(T-best)/w
        # D2: 抜けたあと最初にできた波の端(前後 k 本)
        ext2=None
        for s in z:
            if s[0]>brk and s[1]==sgn*1 and ((sgn==-1 and s[1]==-1) or (sgn==1 and s[1]==1)):
                ext2=abs(T-s[2])/w; break
        ev.append((sgn,ext1,ext2))
    return ev
FIB=[1.618,2.0,2.618]; W=0.04; LO,HI=1.15,3.2
def cluster(x):
    x=np.array([v for v in x if v is not None and LO<=v<=HI])
    if len(x)<50: return None
    near=sum(((x>=f-W)&(x<=f+W)).sum() for f in FIB)
    # 比べる相手: 同じ幅の窓を 1.2〜3.1 にびっしり置いたときの平均(局所の密度で補正)
    grid=np.arange(LO+W,HI-W,0.01)
    # 局所の密度: フィボの水準ごとに、両隣(±0.08〜±0.20)の密度から期待値を出す
    exp=0
    for f in FIB:
        side=((x>=f-0.20)&(x<f-0.08)).sum()+((x>f+0.08)&(x<=f+0.20)).sum()
        exp+=side*(2*W)/(2*0.12)
    z=(near-exp)/max(1e-9,np.sqrt(exp))
    return len(x),near,exp,z
for name,f in (('ゴールド H1','gold_h1.csv'),('ゴールド M5','gold_m5.csv'),('ドル円 H1','usdjpy_h1.csv')):
    d=load(f)
    for k in (3,5,8):
        ev=events(d,k)
        for lab,col in (('戻るまでの最大',1),('最初の波の端',2)):
            r=cluster([e[col] for e in ev])
            if r: print(f'{name} 波の区切り{k:2d} {lab}: 対象 {r[0]:4d} 件 / フィボ近辺 {r[1]:3d} 件 / 何もなければ {r[2]:5.1f} 件 / z={r[3]:+.2f}')
# 全部まとめて、伸びの分布そのもの(0.1 刻み)
d=load('gold_h1.csv'); allx=[]
for k in (3,5,8): allx+=[e[2] for e in events(d,k) if e[2] is not None]
x=np.array(allx); x=x[(x>=1.0)&(x<3.3)]
hist,edges=np.histogram(x,bins=np.arange(1.0,3.31,0.1))
print('ゴールド H1・最初の波の端: 伸びの分布(0.1 刻み)'); print(' '.join(f'{edges[i]:.1f}:{hist[i]}' for i in range(len(hist))))
