import json, os, re, time, requests
from urllib.parse import urljoin
S=requests.Session(); S.headers.update({'User-Agent':'Mozilla/5.0 (X11; Linux x86_64) GratisWarszawa-probe','Accept-Language':'pl-PL'})
os.makedirs('out4',exist_ok=True); rep={}
base='https://www.auchan.pl/pl/gazetki'
h=S.get(base,timeout=40).text
srcs=[urljoin(base,s) for s in re.findall(r'<script[^>]+src="([^"]+)"',h)]+[urljoin(base,s) for s in re.findall(r'<link[^>]+href="([^"]+\.js)"',h)]
rep['srcs']=srcs
found={}
for s in srcs[:15]:
    try: js=S.get(s,timeout=60).text
    except Exception as e: found[s]=str(e); continue
    urls=sorted(set(re.findall(r'["\'`](https?://[^"\'`\s]{6,200})["\'`]',js)))
    paths=sorted(set(re.findall(r'["\'`](/[a-zA-Z0-9_\-/{}.:]*(?:api|gazet|leaflet|newspaper|catalog|flyer|promo)[a-zA-Z0-9_\-/{}.:]*)["\'`]',js,re.I)))
    ctx=[m.group(0) for m in re.finditer(r'.{0,120}(gazetk|leaflet|newspaper).{0,160}',js,re.I)][:30]
    found[s]={'len':len(js),'urls':urls[:120],'paths':paths[:120],'ctx':ctx}
    # chunks
    for c in sorted(set(re.findall(r'["\'](js/[a-zA-Z0-9_.\-]+\.js)["\']',js)))[:0]: pass
rep['found']=found
json.dump(rep,open('out4/report.json','w'),ensure_ascii=False,indent=1)
