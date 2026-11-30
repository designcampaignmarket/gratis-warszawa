import json, os, re, requests
S=requests.Session(); S.headers.update({'User-Agent':'Mozilla/5.0 (X11; Linux x86_64) GratisWarszawa-probe'})
os.makedirs('out5',exist_ok=True)
js=S.get('https://www.auchan.pl/assets/js/app.06b0243f.js',timeout=60).text
pats=[r'tract',r'baseURL',r'VUE_APP',r'apiUrl|api_url|API_URL',r'/v\d/',r'\.get\(["\'`]',r'fetch\(',r'axios',r'leaflet\w*[:=]',r'gazet']
out={}
for p in pats:
    out[p]=[m.group(0) for m in re.finditer(r'.{0,140}(?:'+p+r').{0,200}',js,re.I)][:25]
# chunk files referenced
out['chunks']=sorted(set(re.findall(r'assets/js/[a-zA-Z0-9_.\-]+\.js',js)))[:200]
out['chunkmap']=[m.group(0)[:600] for m in re.finditer(r'"assets/js/"\+.{0,600}',js)][:3]
json.dump(out,open('out5/report.json','w'),ensure_ascii=False,indent=1)
