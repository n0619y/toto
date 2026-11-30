import warnings; warnings.filterwarnings('ignore')
import numpy as np,pandas as pd,itertools
from eng import *; from strat_a import run,summ
g=load('gold_h1.csv'); u=load('usdjpy_h1.csv'); S=pd.Timestamp('2024-07-01')
print(summ(run(g,start=S),'基準(ゴールド)'))
print(summ(run(u,start=S,spread=0.020),'基準(ドル円)'))
print('--- 1つずつ動かす(ゴールド)')
for k,vals in dict(BO=[10,15,20,30,40,55],SL=[1.5,2.0,2.5,3.0],TR=[2.0,3.0,4.0,5.0],EX=[5,10,15,20],ADXMIN=[15,20,25,30,35],EMA=[100,200,300]).items():
    print(f' {k:7s}',' | '.join(f"{v}: {run(g,start=S,**{k:v}).R.sum():+.0f}R/{len(run(g,start=S,**{k:v}))}" for v in vals))
print(summ(run(g,start=S,use_adx=False),' ADX の条件なし'))
print(summ(run(g,start=S,h0=0,h1=24,fri=24),' 時間帯の制限なし'))
print('--- 費用')
for sp in (0.2,0.3,0.4,0.6): print(summ(run(g,start=S,spread=sp),f' スプレッド {sp}'))
print('--- 全部の組み合わせ(BO×SL×TR×EX×ADX = 4×3×3×3×3 = 324 通り)')
res=[]
for BO,SL,TR,EX,AD in itertools.product([15,20,30,40],[1.5,2.0,2.5],[2.0,3.0,4.0],[5,10,20],[20,25,30]):
    T=run(g,start=S,BO=BO,SL=SL,TR=TR,EX=EX,ADXMIN=AD)
    half=pd.Timestamp('2025-09-15'); a=T[T.t<half].R.sum(); b=T[T.t>=half].R.sum()
    res.append((BO,SL,TR,EX,AD,len(T),T.R.sum(),T.R.mean(),a,b))
R=pd.DataFrame(res,columns='BO SL TR EX AD n sum avg first second'.split())
print(' プラスの組み合わせ: %d / %d'%((R['sum']>0).sum(),len(R)), ' 前半・後半ともプラス: %d'%(((R['first']>0)&(R['second']>0)).sum()))
print(' 合計Rの分布: 最小 %.0f / 25%% %.0f / 中央 %.0f / 75%% %.0f / 最大 %.0f'%tuple(np.percentile(R['sum'],[0,25,50,75,100])))
print(' 1回あたりRの中央値 %.3f、基準の設定の順位 %d 位 / %d'%(R['avg'].median(), (R['sum']>R[(R.BO==20)&(R.SL==2.0)&(R.TR==3.0)&(R.EX==10)&(R.AD==25)]['sum'].iloc[0]).sum()+1,len(R)))
print(' BO 別の平均合計R:',R.groupby('BO')['sum'].mean().round(1).to_dict(),' AD 別:',R.groupby('AD')['sum'].mean().round(1).to_dict())
# ドル円で同じ格子
res=[]
for BO,SL,TR,EX,AD in itertools.product([15,20,30,40],[1.5,2.0,2.5],[2.0,3.0,4.0],[5,10,20],[20,25,30]):
    T=run(u,start=S,spread=0.020,BO=BO,SL=SL,TR=TR,EX=EX,ADXMIN=AD); res.append(T.R.sum())
print(' (比較)ドル円で同じ 324 通り: プラス %d、中央値 %.0fR'%(sum(1 for x in res if x>0),np.median(res)))
