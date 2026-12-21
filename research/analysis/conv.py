import pandas as pd, json, sys, os, numpy as np
src="../../data/logs/"; out="viewer/data/"
idx=[]
for f in sorted(os.listdir(src)):
    if not f.endswith(".csv"): continue
    d=pd.read_csv(src+f)
    t=pd.to_datetime(d.timestamp,format='mixed',utc=True)
    s=(t-t.iloc[0]).dt.total_seconds()
    o={"t":[round(x,2) for x in s],"T":d.temperature.round(4).tolist()}
    if "target" in d: o["target"]=d.target.tolist()
    pc="heating_power" if "heating_power" in d else ("heatingPower" if "heatingPower" in d else None)
    if pc: o["power"]=d[pc].round(4).tolist()
    for c in ["pterm","iterm","dterm"]:
        if c in d: o[c]=d[c].round(5).tolist()
    if "control_mode" in d: o["manual"]=(d.control_mode=="manual").astype(int).tolist()
    slug=f.replace(" ","_").replace(".csv","")
    json.dump(o,open(out+slug+".json","w"),separators=(",",":"))
    dt=float(np.median(np.diff(s)))
    idx.append({"file":f,"slug":slug,"start":t.iloc[0].isoformat(),"rows":len(d),"dur_min":round(s.iloc[-1]/60,1),"dt":round(dt,2),"Tmin":float(d.temperature.min()),"Tmax":float(d.temperature.max()),"has_power":bool(pc),"cols":list(d.columns)})
json.dump(idx,open(out+"index.json","w"),indent=0)
for i in idx: print(i["slug"],i["rows"],i["dur_min"],i["start"],i["cols"])
