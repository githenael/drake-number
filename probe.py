import time, requests
H={"User-Agent":"SixDegreesOfDrake/0.1 (https://github.com/githenael/drake-number)"}
def go(**p):
    for i in range(6):
        time.sleep(1.2)
        try:
            t=time.time(); r=requests.get("https://musicbrainz.org/ws/2/recording",params={**p,"fmt":"json"},headers=H,timeout=30)
            if r.status_code in(503,502,429): print("  busy",r.status_code); time.sleep(4); continue
            j=r.json(); print("OUT",p,r.status_code,"count",j.get("count",j.get("recording-count")),"got",len(j.get("recordings",[])),round(time.time()-t,1),"s",j.get("error","")[:200],flush=True); return j
        except Exception as e: print("  err",type(e).__name__); time.sleep(5)
    return {}
D="9fff2f8a-21e6-47de-a2b8-7f449929d43f"
for q in (f"arid:{D}",f"arid:{D} AND isrc:*",f"arid:{D} AND isrc:[* TO *]",f"arid:{D} AND isrc:?*",f"arid:{D} AND isrc:* AND video:false",f"arid:{D} AND video:false",f"arid:{D} AND status:official AND NOT video:true"):
    j=go(query=q,limit=100,offset=0)
    R=j.get("recordings",[]); print("   with isrcs",sum(bool(r.get("isrcs")) for r in R),"multi",sum(len(r["artist-credit"])>1 for r in R),"keys",sorted(R[0]) if R else "")
j=go(query=f"arid:{D} AND isrc:*",limit=100,offset=100)
j=go(query=f"arid:{D} AND isrc:* AND video:false",limit=100,offset=200)
go(artist=D,inc="artist-credits+isrcs",limit=100)
