import json,numpy as np
from scipy.optimize import least_squares
def load(n,dt=1.0):
    d=json.load(open(f"viewer/data/{n}.json")); t=np.array(d["t"]);T=np.array(d["T"]);P=np.array(d["power"])
    g=np.arange(0,t[-1],dt); Tg=np.interp(g,t,T); idx=np.searchsorted(t,g,side='right')-1; Pg=P[idx]*180.0
    return g,Tg,Pg
def sim(Pw,dt,K,taus,theta,Ta,x0):
    n=len(Pw); d=int(round(theta/dt)); u=np.concatenate([np.full(d,Pw[0] if x0 is not None else 0.0),Pw])[:n]
    x=np.array(x0 if x0 is not None else np.zeros(len(taus)),float); a=np.exp(-dt/np.array(taus)); y=np.empty(n)
    for k in range(n):
        y[k]=x[-1]; inp=K*u[k]
        for j in range(len(taus)):
            x[j]=inp+(x[j]-inp)*a[j]; inp=x[j]
    return Ta+y
if __name__=="__main__":
    # --- hand numbers
    t,T,P=load("session_5")
    r=lambda a,b: (np.interp(b,t,T)-np.interp(a,t,T))/((b-a)/60)
    print("S5 rest mean 0-90s",T[:90].mean(), "power on first full at",t[np.argmax(P>170)])
    for a in range(120,900,60): print(f"  slope {a}-{a+60}s: {r(a,a+60):.3f} C/min  T~{np.interp(a+30,t,T):.1f}")
    w=(t>400)&(t<800); p=np.polyfit(t[w],T[w],1); print("ramp fit slope C/min",p[0]*60,"intercept time at T=20.62:",(20.62-p[1])/p[0])
    w=(t>1700)&(t<2400); p=np.polyfit(t[w],T[w],1); print("S5 cooling 1700-2400 slope",p[0]*60,"mean T",T[w].mean(),"mean P W",P[w].mean())
    print("S5 power<1W from",t[np.argmax((t>1000)&(P<1))],"peak T",T.max(),"at",t[T.argmax()])
    t4,T4,P4=load("session_4")
    print("S4 off at",t4[np.argmax(P4==0)],"peak",T4.max(),"at",t4[T4.argmax()])
    for a in (600,1200,1800):
        w=(t4>a)&(t4<a+600); p=np.polyfit(t4[w],T4[w],1); print(f"  S4 slope {a}-{a+600}: {p[0]*60:.3f} C/min at T {T4[w].mean():.2f}")
