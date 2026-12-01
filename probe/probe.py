import json, os, re, requests
S=requests.Session(); S.headers.update({'User-Agent':'Mozilla/5.0 (X11; Linux x86_64) GratisWarszawa-probe'})
os.makedirs('out16',exist_ok=True); rep={}
base='https://gazetka.rossmann.pl/gazetka-rossmann-26-listopada-2-grudnia-xgogk84mezoo/'
sp=S.get(base+'spreads.json',timeout=30).json()
rep['spread_keys']=[list(s_.keys()) for s_ in sp][:3]
pages=[p for s_ in sp for p in s_['pages']]
rep['texts']=[[p.get('number'), (p.get('text') or '')[:1500] if isinstance(p.get('text'),str) else json.dumps(p.get('text'),ensure_ascii=False)[:1500]] for p in pages]
alltext=json.dumps(rep['texts'],ensure_ascii=False)
rep['gratis']=[m.group(0) for m in re.finditer(r'.{0,120}(gratis|\d\s?\+\s?\d|za 1 z|1 gr).{0,120}',alltext,re.I)][:20]
json.dump(rep,open('out16/report.json','w'),ensure_ascii=False,indent=1)
