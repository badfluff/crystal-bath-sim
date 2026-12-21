import numpy as np, matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
from fit import load, sim
K,t1,t2,th=np.load("s5_so.npy"); Kf,tf,thf=np.load("s5_fo.npy")
B,O,INK,MUTE="#257de0","#f47230","#191919","#666666"
plt.rcParams.update({"font.size":11,"axes.spines.top":False,"axes.spines.right":False,"axes.edgecolor":MUTE,"axes.labelcolor":INK,"xtick.color":MUTE,"ytick.color":MUTE,"axes.grid":True,"grid.color":"#e6e6e6","grid.linewidth":0.8})
out="../../docs/models/figures/"
t,T,P=load("session_5"); y2=sim(P,1,K,[t1,t2],th,20.62,None); y1=sim(P,1,Kf,[tf],thf,20.62,None)
print("S5 peak meas %.2f at %.0f, SOPDT %.2f at %.0f, FOPDT %.2f at %.0f"%(T.max(),t[T.argmax()],y2.max(),t[y2.argmax()],y1.max(),t[y1.argmax()]))
m=t/60
fig,ax=plt.subplots(3,1,figsize=(9,8.5),sharex=True,gridspec_kw={"height_ratios":[3,1.2,1.3]})
ax[0].plot(m,T,color=INK,lw=2.2,label="Measured (session 5)")
ax[0].plot(m,y2,color=B,lw=2,label="2-pole model (B2)")
ax[0].plot(m,y1,color=O,lw=2,ls="--",label="1-pole model (B1)")
ax[0].set_ylabel("Probe temperature (°C)"); ax[0].legend(frameon=False,loc="lower right")
ax[0].set_title("Session 5: the 2-pole model tracks the data within 0.11 °C; the 1-pole model misses by up to 1 °C",loc="left",fontsize=11.5,color=INK)
ax[1].plot(m,P,color=MUTE,lw=1.5,drawstyle="steps-post"); ax[1].set_ylabel("Heater (W)"); ax[1].set_ylim(-8,190)
ax[2].axhspan(-0.03125,0.03125,color="#eeeeee",lw=0); ax[2].plot(m,y2-T,color=B,lw=1.4,label="2-pole"); ax[2].plot(m,y1-T,color=O,lw=1.2,ls="--",label="1-pole")
ax[2].set_ylabel("Model − measured (°C)"); ax[2].set_xlabel("Minutes from start of log"); ax[2].text(0.62,0.82,"grey band = ± half a sensor step",transform=ax[2].transAxes,color=MUTE,fontsize=9)
fig.tight_layout(); fig.savefig(out+"b_fit_session5.png",dpi=130); plt.close()
# fig 2 session 4
t4,T4,P4=load("session_4"); y4=sim(P4,1,K,[t1,t2],th,23.57,[37.61,T4[0]-23.57])
fig,ax=plt.subplots(2,1,figsize=(9,5.5),sharex=True,gridspec_kw={"height_ratios":[3,1.2]})
ax[0].plot(t4/60,T4,color=INK,lw=2.2,label="Measured (session 4)"); ax[0].plot(t4/60,y4,color=B,lw=2,label="2-pole model, constants from session 5")
ax[0].set_ylabel("Probe temperature (°C)"); ax[0].legend(frameon=False)
ax[0].set_title("Session 4 cool-down, predicted with session 5's constants (only room temp and start state fitted)",loc="left",fontsize=11,color=INK)
ax[1].axhspan(-0.03125,0.03125,color="#eeeeee",lw=0); ax[1].plot(t4/60,y4-T4,color=B,lw=1.4); ax[1].set_ylabel("Model − meas. (°C)"); ax[1].set_xlabel("Minutes from start of log")
fig.tight_layout(); fig.savefig(out+"b_check_session4.png",dpi=130); plt.close()
# fig 3 heating rate rise
rate=np.gradient(np.convolve(T,np.ones(31)/31,mode="same"),t)*60
yr=np.gradient(y2,t)*60
w=(t>40)&(t<1000)
fig,ax=plt.subplots(figsize=(9,4))
ax.plot(t[w],rate[w],color=INK,lw=2,label="Measured rate (31 s smoothing)"); ax.plot(t[w],yr[w],color=B,lw=2,label="2-pole model")
ax.axvline(72,color=MUTE,lw=1,ls=":"); ax.text(80,1.0,"heater\nfirst on\n(72 s)",color=MUTE,fontsize=9)
ax.set_ylim(-0.1,2.35); ax.axhline(1.94,color=MUTE,lw=1,ls=":"); ax.text(560,2.17,"steady ramp 1.94 °C/min",color=MUTE,fontsize=9)
ax.set_xlabel("Seconds from start of log"); ax.set_ylabel("Heating rate (°C/min)")
ax.set_title("Session 5: after the heater turns on, the heating rate takes about 3 minutes to build up. That's the plate's lag",loc="left",fontsize=11,color=INK)
ax.legend(frameon=False,loc="lower right"); fig.tight_layout(); fig.savefig(out+"b_rate_buildup.png",dpi=130); plt.close()
