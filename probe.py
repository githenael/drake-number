import sys,time; sys.path.insert(0,"src")
from drake_number import musicbrainz as mb
c=mb.Client()
A={"21 Savage":None,"Dua Lipa":None,"Skepta":None,"Snoop Dogg":None}
d=mb.shipped()
for m,a in d.artists.items():
    if a["name"] in A and a["read"]: A[a["name"]]=m
def run(fetch,key):
    data=mb.Collaborations(); cr=mb.Crawler(data,c); t=time.time(); n=c.requests; page=0; tot=0
    while True:
        r=fetch(page*100); recs=r.get("recordings",[]); 
        for x in recs: cr.add_song(x)
        tot=r.get(key,0); page+=1
        if page*100>=tot or not recs: break
    return data,tot,c.requests-n,time.time()-t
for name,m in A.items():
    s=run(lambda o:c.fetch("recording",query=f"arid:{m} AND isrc:* AND video:false",limit=100,offset=o),"count")
    print(name,"search",s[1],"songs",s[2],"requests",round(s[3]),"s",len(s[0].pairs),"pairs",flush=True)
    b=run(lambda o:c.fetch("recording",artist=m,inc="artist-credits+isrcs",limit=100,offset=o),"recording-count")
    print(name,"browse",b[1],"songs",b[2],"requests",round(b[3]),"s",len(b[0].pairs),"pairs",flush=True)
    miss=set(b[0].pairs)-set(s[0].pairs); extra=set(s[0].pairs)-set(b[0].pairs); same=[k for k in b[0].pairs if k in s[0].pairs]
    print("  missing",len(miss),[b[0].pairs[k]["song"] for k in miss][:4],"extra",len(extra),"same song",sum(b[0].pairs[k]==s[0].pairs[k] for k in same),"/",len(same),flush=True)
