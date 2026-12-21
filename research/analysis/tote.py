import numpy as np
from scipy.optimize import least_squares
from fit import load, sim
def truth(P, dt, Ct=3000, Rtr=0.4, Tr=20.0, x0=None):
    Cp,Cw=500,4396; Rpw,Rpt,Rwt,ts=0.4,3.0,2.0,10
    x=np.array(x0 if x0 is not None else [Tr]*4,float); out=np.empty((len(P),4))
    for k,u in enumerate(P):
        for _ in range(2):
            h=dt/2; Tp,Tw,Ts,Tt=x
            d=np.array([(u-(Tp-Tw)/Rpw-(Tp-Tt)/Rpt)/Cp,((Tp-Tw)/Rpw-(Tw-Tt)/Rwt)/Cw,(Tw-Ts)/ts,((Tw-Tt)/Rwt+(Tp-Tt)/Rpt-(Tt-Tr)/Rtr)/Ct])
            x=x+h*d
        out[k]=x
    return out
if __name__=="__main__":
    t,T,P=load("session_5")
    for Ct,Rtr,label in [(3000,0.4,"fast tote (tau~15 min)"),(12000,0.4,"heavy tote (tau~1 h)"),(3000,1.0,"well-insulated tote")]:
        X=truth(P,1.0,Ct,Rtr); y=X[:,2]
        # fit SOPDT to 1 h session-5-like data
        best=None
        for th in (0,5,10,15,20):
            f=lambda p: sim(P,1,p[0],[p[1],p[2]],th,20.0,None)-y
            r=least_squares(f,[1.3,170,6000],x_scale=[1,100,1000])
            if best is None or r.cost<best[1].cost: best=(th,r)
        th,r=best; K,t1,t2=r.x
        rms_train=np.sqrt(np.mean(r.fun**2))
        # true steady gain
        # long test: 20 min full power then constant hold power that truth needs for 50C (computed by steady state)
        # compute truth steady K by long sim at 20 W
        Xs=truth(np.full(200000,20.0),2.0,Ct,Rtr); Ktrue=(Xs[-1,2]-20)/20
        Ph=30/Ktrue  # watts to hold 50 in truth
        n=10*3600; Pl=np.r_[np.full(1200,180.0),np.full(n-1200,Ph)]
        Xl=truth(Pl,1.0,Ct,Rtr); ys=sim(Pl,1,K,[t1,t2],th,20.0,None)
        e=ys-Xl[:,2]
        print(f"{label}: fit K={K:.3f} t1={t1:.0f} t2={t2:.0f} th={th} train RMS {rms_train:.3f} | true K={Ktrue:.3f}")
        for h in (1,2,4,10): i=h*3600-1; print(f"   after {h:2d} h: truth {Xl[i,2]:.2f}  sopdt {ys[i]:.2f}  err {e[i]:+.2f}   tote {Xl[i,3]:.1f}")
        print(f"   hold power at 50C: truth {Ph:.1f} W, sopdt {30/K:.1f} W ({(30/K-Ph)/Ph*100:+.0f}%)")
        # ramp: power needed to ramp 50->30 at 0.5C/h, feedforward from sopdt vs truth: compare steady-ish requirement at 40C
        print(f"   tote rise above room at 50C steady: {(Xs[-1,3]-20)/ (Xs[-1,2]-20)*30:.1f} C")
