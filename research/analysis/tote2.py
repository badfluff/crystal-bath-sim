import numpy as np
from scipy.optimize import least_squares
from fit import load
from tote import truth
def sim2(P,Tt,K,t1,t2,th,a,Tr=20.0):
    # two-input: heater watts and measured tote air. "ambient" seen by water = Tr + a*(Tt-Tr)
    x1=x2=0.0; d=int(th); out=np.empty(len(P)); e1=np.exp(-1/t1); e2=np.exp(-1/t2)
    for k in range(len(P)):
        u=P[k-d] if k>=d else 0.0
        amb=a*(Tt[k]-Tr)
        x1=K*u+(x1-K*u)*e1; x2=(x1+amb)+(x2-x1-amb)*e2; out[k]=Tr+x2
    return out
def sim3(P,K,t1,t2,t3,al,th,Tr=20.0,n0=0):
    x1=x2=x3=0.0; d=int(th); out=np.empty(len(P))
    for k in range(len(P)):
        u=P[k-d] if k>=d else 0.0
        x1+= (K*u-x1)/t1; x2+=(x1+x3-x2)/t2; x3+=(al*x2-x3)/t3; out[k]=Tr+x2
    return out
t,T,P=load("session_5")
Ct,Rtr=12000,0.4
X=truth(P,1.0,Ct,Rtr)
Ktrue=None
n=10*3600; Ph=19.9; Pl=np.r_[np.full(1200,180.0),np.full(n-1200,Ph)]; Xl=truth(Pl,1.0,Ct,Rtr)
# approach 1: fit 2-input on 1 h data
f=lambda p: sim2(P,X[:,3],p[0],p[1],p[2],10,p[3])-X[:,2]
r=least_squares(f,[1.3,170,6000,0.5],bounds=([0.2,5,500,0],[5,3000,50000,1.5]),x_scale=[1,100,1000,0.1])
ys=sim2(Pl,Xl[:,3],*r.x[:3],10,r.x[3]); e=ys-Xl[:,2]
print("2-input (heater + measured tote air), fit on 1 h:",np.round(r.x,3),"train RMS %.3f"%np.sqrt(np.mean(r.fun**2)))
print("   10 h test: RMS %.3f max %.3f"%(np.sqrt(np.mean(e**2)),np.abs(e).max()))
# approach 2: 3-state latent fit; on 1 h only vs on a long run (1 h session5 + 6 h of steps)
Plong=np.r_[P, np.full(3*3600,25.0), np.full(3*3600,10.0)]; Xlg=truth(Plong,1.0,Ct,Rtr)
for name,(Pi,Xi) in {"1 h data":(P,X),"7.5 h data":(Plong,Xlg)}.items():
    g=lambda p: sim3(Pi,p[0],p[1],p[2],p[3],p[4],10)-Xi[:,2]
    r=least_squares(g,[1.3,170,6000,3000,0.2],bounds=([0.2,5,500,60,0],[5,3000,50000,50000,0.9]),x_scale=[1,100,1000,1000,0.1])
    ys=sim3(Pl,*r.x,10); e=ys-Xl[:,2]
    print(f"3-state latent tote fit on {name}: K={r.x[0]:.3f} t1={r.x[1]:.0f} t2={r.x[2]:.0f} t3={r.x[3]:.0f} alpha={r.x[4]:.2f} steadyK={r.x[0]/(1-r.x[4]):.3f}")
    print("   10 h test: RMS %.3f max %.3f"%(np.sqrt(np.mean(e**2)),np.abs(e).max()))
