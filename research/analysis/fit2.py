import numpy as np
from scipy.optimize import least_squares
from fit import load, sim
t,T,P=load("session_5"); print("first P>0 at", t[np.argmax(P>0)])
dt=1.0; Ta5=20.62
def fo(p): K,tau,th=p; return sim(P,dt,K,[tau],th,Ta5,None)-T
def so(p): K,t1,t2,th=p; return sim(P,dt,K,[t1,t2],th,Ta5,None)-T
r1=least_squares(fo,[1.4,7000,120],bounds=([0.2,500,0],[5,50000,600]),x_scale=[1,1000,10])
r2=None;best=None
for th in range(0,121,10):
    def so_t(p): K,t1,t2=p; return sim(P,dt,K,[t1,t2],th,Ta5,None)-T
    r=least_squares(so_t,[1.4,150,7000],bounds=([0.2,5,500],[5,3000,50000]),x_scale=[1,100,1000])
    if best is None or r.cost<best[1].cost: best=(th,r)
th,r2=best
def rep(name,res,pars):
    e=res.fun; J=res.jac; 
    try:
        cov=np.linalg.inv(J.T@J)*np.sum(e**2)/(len(e)-len(pars)); sd=np.sqrt(np.diag(cov))
    except Exception: sd=[np.nan]*len(pars)
    print(name,"RMSE %.3f max %.3f"%(np.sqrt(np.mean(e**2)),np.abs(e).max()),[f"{p:.4g}±{s:.2g}" for p,s in zip(pars,sd)])
rep("FOPDT S5 [K,tau,theta]",r1,r1.x)
rep(f"SOPDT S5 theta={th} [K,t1,t2]",r2,r2.x)
np.save("s5_so.npy",np.r_[r2.x,th]); np.save("s5_fo.npy",r1.x)
# residual check on the cooling part
e=r2.fun; w=t>1500; print("SOPDT residual mean after 1500s %.3f, before %.3f"%(e[w].mean(),e[~w].mean()))
