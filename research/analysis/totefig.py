import numpy as np, matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
from scipy.optimize import least_squares
from fit import load, sim
from tote import truth
from tote2 import sim2, sim3
t,T,P=load("session_5"); Ct,Rtr=12000,0.4
X=truth(P,1.0,Ct,Rtr)
n=10*3600; Pl=np.r_[np.full(1200,180.0),np.full(n-1200,19.9)]; Xl=truth(Pl,1.0,Ct,Rtr)
f=lambda p: sim(P,1,p[0],[p[1],p[2]],15,20.0,None)-X[:,2]; a=least_squares(f,[1.3,170,6000],x_scale=[1,100,1000]).x
y1=sim(Pl,1,a[0],[a[1],a[2]],15,20.0,None)
g=lambda p: sim2(P,X[:,3],p[0],p[1],p[2],10,p[3])-X[:,2]; b=least_squares(g,[1.3,170,6000,0.5],bounds=([0.2,5,500,0],[5,3000,50000,1.5]),x_scale=[1,100,1000,0.1]).x
y2=sim2(Pl,Xl[:,3],b[0],b[1],b[2],10,b[3])
B,O,G,INK,MUTE="#257de0","#f47230","#00b894","#191919","#666666"
plt.rcParams.update({"font.size":11,"axes.spines.top":False,"axes.spines.right":False,"axes.edgecolor":MUTE,"xtick.color":MUTE,"ytick.color":MUTE,"axes.grid":True,"grid.color":"#e6e6e6"})
h=np.arange(n)/3600
fig,ax=plt.subplots(2,1,figsize=(9,6.5),sharex=True,gridspec_kw={"height_ratios":[3,1.4]})
ax[0].axvspan(0,len(P)/3600,color="#f2f2f2",lw=0); ax[0].text(0.05,44.6,"models fit\non 1 h of\nsession-5-\nstyle data",color=MUTE,fontsize=9)
ax[0].plot(h,Xl[:,2],color=INK,lw=2.2,label="'True' bath (physics model with a slow tote)")
ax[0].plot(h,y1,color=O,lw=2,ls="--",label="Data model, heater only (like today's B2)")
ax[0].plot(h,y2,color=B,lw=2,label="Data model, heater + measured tote air")
ax[0].set_ylabel("Probe temperature (°C)"); ax[0].legend(frameon=False,loc="upper right"); ax[0].set_ylim(44,57)
ax[0].set_title("Fit on 1 hour, the heater-only model looks perfect, then drifts 4.5 °C low by hour 10",loc="left",fontsize=11.5,color=INK)
ax[1].plot(h,Xl[:,3],color=G,lw=2); ax[1].set_ylabel("Tote air (°C)"); ax[1].set_xlabel("Hours (20 min full power, then constant 19.9 W)")
fig.tight_layout(); fig.savefig("../../docs/models/figures/tote_effect_sim.png",dpi=130)
