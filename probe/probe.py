import json, os, re, time, requests
S=requests.Session(); S.headers.update({'User-Agent':'Mozilla/5.0 (X11; Linux x86_64) GratisWarszawa-probe','Accept-Language':'pl-PL'})
os.makedirs('out3',exist_ok=True); rep={}
def get(u):
    time.sleep(0.7)
    try:
        r=S.get(u,timeout=40); return r
    except Exception as e: return e
for u in ['https://www.auchan.pl/pl/gazetki','https://www.auchan.pl/pl/gazetki-promocyjne','https://www.auchan.pl/','https://zakupy.auchan.pl/','https://www.auchan.pl/pl/promocje']:
    r=get(u)
    if isinstance(r,Exception): rep[u]={'err':str(r)}; continue
    h=r.text; fn='out3/'+re.sub(r'\W+','_',u)[-60:]+'.html'; open(fn,'w').write(h)
    rep[u]={'status':r.status_code,'final':r.url,'len':len(h),
      'hosts':sorted(set(re.findall(r'https?://([a-z0-9.-]+)',h)))[:80],
      'gazetka_links':sorted(set(re.findall(r'href="([^"]*(?:gazetk|leaflet|flyer|katalog)[^"]*)"',h,re.I)))[:60],
      'pdf':sorted(set(re.findall(r'https?://[^"\' ]+\.pdf',h)))[:20],
      'iframes':re.findall(r'<iframe[^>]+src="([^"]+)"',h)[:10],
      'gratis':[m.group(0) for m in re.finditer(r'.{0,80}(gratis|\d\s?\+\s?\d).{0,80}',re.sub(r'<[^>]+>',' ',h),re.I)][:15],
      'next_data':'__NEXT_DATA__' in h, 'nuxt':'__NUXT__' in h}
json.dump(rep,open('out3/report.json','w'),ensure_ascii=False,indent=1)
