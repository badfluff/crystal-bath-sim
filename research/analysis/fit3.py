import numpy as np, json
from scipy.optimize import least_squares
from fit import load, sim
K,t1,t2,th=np.load("s5_so.npy")
# finer theta check
t,T,P=load("session_5")
for thx in (0,5,10,15,20,30):
    def f(p): return sim(P,1,p[0],[p[1],p[2]],thx,20.62,None)-T
    r=least_squares(f,[K,t1,t2],x_scale=[1,100,1000]); print("theta",thx,"RMSE %.4f"%np.sqrt(np.mean(r.fun**2)),np.round(r.x,3))
t4,T4,P4=load("session_4")
def s4_fixed(p):
    Ta,x1=p; return sim(P4,1,K,[t1,t2],th,Ta,[x1,T4[0]-Ta])-T4
r=least_squares(s4_fixed,[22,30]); e=r.fun
print("S4 predicted with S5 dynamics: Ta=%.2f x1=%.2f RMSE %.3f max %.3f"%(r.x[0],r.x[1],np.sqrt(np.mean(e**2)),np.abs(e).max()))
def s4_free(p):
    Kk,a,b,Ta,x1=p; return sim(P4,1,Kk,[a,b],th,Ta,[x1,T4[0]-Ta])-T4
r=least_squares(s4_free,[K,t1,t2,22,30],bounds=([0.2,5,500,5,0],[5,3000,50000,45,80]),x_scale=[1,100,1000,1,1]); e=r.fun
print("S4 own fit [K,t1,t2,Ta,x1]",np.round(r.x,3),"RMSE %.3f"%np.sqrt(np.mean(e**2)))
# fixed Ta=20.62 with tau2 free only
def s4_tau(p):
    b,x1,Ta=p; return sim(P4,1,K,[t1,b],th,Ta,[x1,T4[0]-Ta])-T4
for Ta in (18,20.6,23,26):
    def g(p): return sim(P4,1,K,[t1,p[0]],th,Ta,[p[1],T4[0]-Ta])-T4
    r=least_squares(g,[6000,30],x_scale=[1000,1]); print(" S4 Ta fixed %.1f -> tau2 %.0f s RMSE %.3f"%(Ta,r.x[0],np.sqrt(np.mean(r.fun**2))))
# validation runs, starting at rest
for n in ["Log_2026-07-14_00-52-41","session_2","pid_logs1"]:
    tv,Tv,Pv=load(n); 
    print(n,"first 60s T range",Tv[:60].min(),Tv[:60].max(),"P first60 mean",Pv[:60].mean())
    yp=sim(Pv,1,K,[t1,t2],th,Tv[0],None); e=yp-Tv
    def ta(p): return sim(Pv,1,K,[t1,t2],th,p[0],[0,Tv[0]-p[0]] if False else None)-Tv
    print("   Ta=T0 (%.2f): RMSE %.3f max %.3f, peak meas %.2f sim %.2f"%(Tv[0],np.sqrt(np.mean(e**2)),np.abs(e).max(),Tv.max(),yp.max()))
    def h(p): return sim(Pv,1,K,[t1,t2],th,p[0],[0,0])+ (Tv[0]-p[0])*np.exp(-np.arange(len(Tv))/t2) - Tv
    r=least_squares(h,[Tv[0]]); print("   Ta fitted %.2f: RMSE %.3f max %.3f"%(r.x[0],np.sqrt(np.mean(r.fun**2)),np.abs(r.fun).max()))
