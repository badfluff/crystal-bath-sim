import numpy as np
from scipy.optimize import least_squares
from fit import load, sim
K,t1,t2,th=np.load("s5_so.npy")
for n in ["Log_2026-07-14_00-52-41","session_2","pid_logs1"]:
    tv,Tv,Pv=load(n)
    def f(p):
        Kk,Ta=p; return sim(Pv,1,Kk,[t1,t2],th,Ta,None)+(Tv[0]-Ta)*np.exp(-np.arange(len(Tv))/t2)-Tv
    r=least_squares(f,[K,Tv[0]]); e=r.fun
    def g(p):
        Kk,Ta,a,b=p; return sim(Pv,1,Kk,[a,b],th,Ta,None)+(Tv[0]-Ta)*np.exp(-np.arange(len(Tv))/b)-Tv
    r2=least_squares(g,[K,Tv[0],t1,t2],bounds=([0.2,0,5,500],[5,40,3000,50000]),x_scale=[1,1,100,1000])
    # initial heating slope at full power
    w=(Pv>170); 
    print(n,"K,Ta free: K=%.3f Ta=%.2f RMSE %.3f | all free K=%.3f Ta=%.2f t1=%.0f t2=%.0f RMSE %.3f"%(*r.x,np.sqrt(np.mean(e**2)),*r2.x,np.sqrt(np.mean(r2.fun**2))))
    # steepest 5-min slope during full power
    best=0
    for a in range(0,len(Tv)-300,30):
        if Pv[a:a+300].min()>170: best=max(best,(Tv[a+300]-Tv[a])/5)
    print("   max 5-min full-power slope %.2f C/min"%best)
