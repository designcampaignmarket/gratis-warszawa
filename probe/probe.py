import json, os, re, requests
S=requests.Session(); S.headers.update({'User-Agent':'Mozilla/5.0 (X11; Linux x86_64) GratisWarszawa-probe','Accept-Language':'pl-PL'})
os.makedirs('out18',exist_ok=True); rep={}
for u in ['https://stokrotka.pl/oferta/gazetki-promocyjne/','https://stokrotka.pl/oferta/gazetki-promocyjne/supermarket-1479.html','https://stokrotka.pl/oferta/gazetki-promocyjne/hity-na-start-1483.html']:
    try:
        r=S.get(u,timeout=40); h=r.text
        open('out18/'+re.sub(r'\W+','_',u)[-50:]+'.html','w').write(h)
        rep[u]={'status':r.status_code,'len':len(h),
          'hosts':sorted(set(re.findall(r'https?://([a-z0-9.-]+)',h)))[:60],
          'pdf':sorted(set(re.findall(r'[^"\' ]+\.pdf',h)))[:20],
          'iframes':re.findall(r'<iframe[^>]+src="([^"]+)"',h)[:10],
          'imgs':sorted(set(re.findall(r'(?:src|data-src|href)="([^"]+\.(?:jpg|jpeg|png|webp))"',h)))[:40],
          'leaflet_links':sorted(set(re.findall(r'href="([^"]*gazetki-promocyjne/[^"]+)"',h)))[:40],
          'dates':re.findall(r'\d{1,2}[-.]\d{1,2}[-.]\d{4}\s*r?\.?\s*-\s*\d{1,2}[-.]\d{1,2}[-.]\d{4}',h)[:10],
          'gratis':[m.group(0) for m in re.finditer(r'.{0,100}(gratis|\d\s?\+\s?\d|za 1 z).{0,100}',re.sub(r'<[^>]+>',' ',h),re.I)][:10]}
    except Exception as e: rep[u]={'err':str(e)}
json.dump(rep,open('out18/report.json','w'),ensure_ascii=False,indent=1)
