"""Preregistered exploratory fixed-rule test, July-Dec 2024; no fitting.
Prior known periods: 2024 H1, 2025, 2026. Four established contracts,
not a point-in-time market-wide universe. No claim of independent confirmation.
Compression: prior 6h range <= 2.5 prior ATR14; close outside prior 6h
range by 0.1 ATR, volume >= prior 24h median. Entry next 5m open.
Compare 6h and 24h holding, same 1 ATR stop and 1.5 ATR target,
plus 24h cost gate (round-trip stress cost <= 0.2 ATR).
Funding actual, 7/12 bps per side all-in normal/stress.
"""
import numpy as np
import pandas as pd
import concurrent.futures as cf
import urllib.request as u
import io, zipfile, hashlib, json
SYMS=['BTCUSDT','ETHUSDT','SOLUSDT','XRPUSDT']
MONTHS=pd.period_range('2024-06','2024-12',freq='M').astype(str).tolist()
ROOT='https://data.binance.vision/data/futures/um/monthly'
def fetch(task):
    s,m,k=task
    tag='5m' if k=='bar' else 'fundingRate'
    folder=f'klines/{s}/5m' if k=='bar' else f'fundingRate/{s}'
    url=f'{ROOT}/{folder}/{s}-{tag}-{m}.zip'
    for attempt in range(3):
        try:
            raw=u.urlopen(url,timeout=40).read()
            checksum=u.urlopen(url+'.CHECKSUM',timeout=40).read().split()[0].decode()
            assert hashlib.sha256(raw).hexdigest()==checksum
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                return task,pd.read_csv(z.open(z.namelist()[0]))
        except Exception:
            if attempt==2: raise
def simulate(s,b,f):
    t,o,h,l,c=[b[x].to_numpy() for x in ['open_time','open','high','low','close']]
    assert np.all(np.diff(t)==300000)
    a=b.copy()
    a['bucket']=a.open_time//3600000
    a=a.groupby('bucket').agg(t=('open_time','first'),o=('open','first'),h=('high','max'),l=('low','min'),c=('close','last'),v=('volume','sum'),n=('open_time','size'))
    assert (a.n==12).all()
    atr=pd.concat([a.h-a.l,(a.h-a.c.shift()).abs(),(a.l-a.c.shift()).abs()],axis=1).max(axis=1).rolling(14).mean().shift()
    hi=a.h.shift().rolling(6).max();lo=a.l.shift().rolling(6).min()
    common=(hi-lo<=2.5*atr)&(a.v>=a.v.shift().rolling(24).median())
    direction=np.where(common&(a.c>hi+.1*atr),1,np.where(common&(a.c<lo-.1*atr),-1,0))
    ft=f.calc_time.to_numpy();fr=f.last_funding_rate.to_numpy()
    rows=[]
    for name,H,gate in [('6h',72,False),('24h',288,False),('24h_cost',288,True)]:
        free=0
        for i in np.flatnonzero(direction):
            e=(i+1)*12
            if e<free or e+H>len(t):continue
            date=pd.to_datetime(t[e],unit='ms',utc=True)
            if date.month<7 or date.month!=pd.to_datetime(t[e+H-1],unit='ms',utc=True).month:continue
            d=direction[i];r=atr.iloc[i];p=o[e]
            if not np.isfinite(r) or r<=0 or (gate and .0024*p/r>.2):continue
            for j in range(e,e+H):
                gross=d*(c[j]-p)
                if (p-l[j] if d==1 else h[j]-p)>=r:
                    gross=min(-r,d*(o[j]-p));break
                if (h[j]-p if d==1 else p-l[j])>=1.5*r:
                    gross=1.5*r;break
            aa,bb=np.searchsorted(ft,[t[e],t[j]],side='right')
            funding=d*sum(rate*o[np.searchsorted(t,ts,side='right')-1] for ts,rate in zip(ft[aa:bb],fr[aa:bb]))
            turn=2*p+d*gross
            rows.append(dict(symbol=s,variant=name,time=int(t[e]),exit=int(t[j]+300000),month=date.strftime('%Y-%m'),net=(gross-funding-.0007*turn)/r,stress=(gross-funding-.0012*turn)/r))
            free=j+1
    return rows
with cf.ThreadPoolExecutor(8) as pool:
    data=dict(pool.map(fetch,[(s,m,k) for s in SYMS for m in MONTHS for k in ['bar','fund']]))
rows=[]
for s in SYMS:
    b,f=[pd.concat([data[s,m,k] for m in MONTHS],ignore_index=True) for k in ['bar','fund']]
    print('COVERAGE',s,len(b),len(f))
    rows+=simulate(s,b,f)
df=pd.DataFrame(rows)
for m in MONTHS[1:]:
    for variant in ['6h','24h','24h_cost']:
        g=df[(df.month==m)&(df.variant==variant)].sort_values('exit')
        v=g.net.to_numpy();n=len(v);w=int((v>0).sum());eq=np.r_[0,np.cumsum(v)]
        day=g.groupby(g.time//86400000).net.agg(['sum','count'])
        other=g[g.time//86400000!=day['sum'].idxmax()] if n else g
        rng=np.random.default_rng(42)
        wins=g.assign(win=g.net>0).groupby(g.time//86400000).win.agg(['sum','count']).to_numpy()
        boot=wins[rng.integers(0,len(wins),(2000,len(wins)))].sum(axis=1) if n else None
        print('RESULT',json.dumps(dict(month=m,variant=variant,n=n,wins=w,wr=w/n if n else None,net_R=float(v.sum()),stress_R=float(g.stress.sum()),pf=float(v[v>0].sum()/-v[v<0].sum()) if (v<0).any() else None,expectancy=float(v.mean()) if n else None,realized_RR=float(v[v>0].mean()/-v[v<0].mean()) if 0<w<n else None,dd_R=float((np.maximum.accumulate(eq)-eq).max()),days=len(day),top_day_share=float(day['count'].max()/n) if n else None,same_entry_share=float(g.time.duplicated(keep=False).mean()) if n else None,without_best_day_R=float(other.net.sum()),day_bootstrap_lower95=float(np.quantile(boot[:,0]/boot[:,1],.025)) if n else None)),flush=True)
for row in rows:print('TRADE',json.dumps(row))
