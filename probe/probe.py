import json, os, re, requests
S=requests.Session(); S.headers.update({'User-Agent':'Mozilla/5.0 (X11; Linux x86_64) GratisWarszawa-probe','Accept-Language':'pl-PL'})
os.makedirs('out14',exist_ok=True); rep={}
base='https://gazetka.rossmann.pl/gazetka-rossmann-26-listopada-2-grudnia-xgogk84mezoo/'
for u in ['https://gazetka.rossmann.pl/','https://www.rossmann.pl/gazetka/nowa-gazetka','https://www.rossmann.pl/gazetka', base]:
    try:
        r=S.get(u,timeout=30); h=r.text
        rep[u]={'status':r.status_code,'final':r.url,'len':len(h),'slugs':sorted(set(re.findall(r'gazetka\.rossmann\.pl/([a-z0-9\-]+)/',h)))[:30],
                'cf':'challenge' in h.lower(), 'title':(re.search(r'<title>([^<]*)',h) or [None,None])[1]}
    except Exception as e: rep[u]={'err':str(e)}
sp=S.get(base+'spreads.json',timeout=30).json()
rep['spreads_type']=type(sp).__name__
rep['spreads_sample']=json.dumps(sp)[:1500]
hs={}
for pg in ['1','2-3','4-5','6-7','8-9','10-11','12-13']:
    r=S.get(base+f'page/{pg}/hotspots_data.json',timeout=30)
    try: hs[pg]=r.json()
    except Exception: hs[pg]={'status':r.status_code,'text':r.text[:200]}
rep['hotspots_sample']=json.dumps(hs.get('2-3'),ensure_ascii=False)[:3000]
alltxt=json.dumps(hs,ensure_ascii=False)
rep['gratis']=[m.group(0) for m in re.finditer(r'.{0,150}(gratis|\d\s?\+\s?\d|za 1 z).{0,150}',alltxt,re.I)][:25]
json.dump(rep,open('out14/report.json','w'),ensure_ascii=False,indent=1)
