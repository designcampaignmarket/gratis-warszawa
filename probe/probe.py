import json, os, re, sys, io, time
import requests
from PIL import Image
import pytesseract
S=requests.Session(); S.headers['User-Agent']='Mozilla/5.0 GratisWarszawa-probe'
os.makedirs('out/img',exist_ok=True)
rep={}
def get(u,**k):
    time.sleep(0.7); return S.get(u,timeout=40,**k)
g=get('https://www.biedronka.pl/pl/gazetki').text
presses=list(dict.fromkeys(re.findall(r'(press(?:adult)?,id,[a-z0-9]+,title,[a-z0-9-]+)',g)))
rep['presses']=presses
# category pages
cats={}
for p in ['/pl/owoce-warzywa','/pl/mieso-ryby','/pl/swieta','/pl/nowe-produkty','/pl/nowa-oferta','/pl/oferta-z-karta-moja-biedronka','/pl/piwny-kacik','/pl']:
    try:
        r=get('https://www.biedronka.pl'+p); h=r.text
        txt=re.sub(r'<[^>]+>',' ',re.sub(r'(?s)<script.*?</script>|<style.*?</style>','',h)); txt=re.sub(r'\s+',' ',txt)
        cats[p]={'status':r.status_code,'len':len(h),'gratis':[m.group(0) for m in re.finditer(r'.{0,120}(gratis|\d\s?\+\s?\d).{0,120}',txt,re.I)][:20],
                 'classes':sorted(set(re.findall(r'class="([a-z0-9_ -]*product[a-z0-9_ -]*)"',h)))[:30]}
        open('out/'+p.strip('/').replace('/','_')+'.html','w').write(h)
    except Exception as e: cats[p]={'err':str(e)}
rep['cats']=cats
leaf=[]
for p in presses[:12]:
    h=get('https://www.biedronka.pl/pl/'+p).text
    m=re.search(r"galleryLeaflet\.init\(\s*['\"]([0-9a-f-]{36})",h)
    title=re.search(r'<title>([^<]+)',h)
    if not m: leaf.append({'p':p,'uuid':None}); continue
    d=get(f'https://leaflet-api.prod.biedronka.cloud/api/leaflets/{m.group(1)}?ctx=web').json()
    leaf.append({'p':p,'title':title.group(1) if title else None,'uuid':m.group(1),'n_mobile':len(d.get('images_mobile') or []),'keys':list(d.keys()),'first_mobile':(d.get('images_mobile') or [{}])[0].get('image'),'desktop0':(d.get('images_desktop') or [{}])[0]})
rep['leaflets']=leaf
# OCR experiments on main leaflet: pick the one with most pages among first leaflets
main=max([l for l in leaf if l.get('uuid')], key=lambda l:l['n_mobile'])
d=get(f"https://leaflet-api.prod.biedronka.cloud/api/leaflets/{main['uuid']}?ctx=web").json()
rep['main']=main['p']
ocr=[]
for i,x in enumerate((d.get('images_mobile') or [])[:6]):
    u=x['image']; base=u.split('?')[0]
    variants={'orig':u,'nofmt':base,'wid2000':base+'?wid=2000','png2400':base+'?fmt=png&wid=2400'}
    sizes={}
    best=None
    for k,v in variants.items():
        try:
            r=get(v); im=Image.open(io.BytesIO(r.content)); sizes[k]=[r.status_code,im.size,len(r.content)]
            if best is None or im.size[0]>best[1].size[0]: best=(k,im)
        except Exception as e: sizes[k]=str(e)[:100]
    k,im=best
    im.convert('RGB').save(f'out/img/p{i+1}.jpg',quality=80)
    g2=im.convert('L')
    t11=pytesseract.image_to_string(g2,lang='pol+eng',config='--psm 11')
    t3=pytesseract.image_to_string(g2,lang='pol+eng',config='--psm 3')
    ocr.append({'page':i+1,'sizes':sizes,'used':k,'psm11':t11[:3000],'psm3':t3[:3000]})
rep['ocr']=ocr
json.dump(rep,open('out/report.json','w'),ensure_ascii=False,indent=1)
print('done')
