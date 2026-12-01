import json, os, re, requests, io
from PIL import Image
import pytesseract
S=requests.Session(); S.headers.update({'User-Agent':'Mozilla/5.0 (X11; Linux x86_64) GratisWarszawa-probe'})
os.makedirs('out15',exist_ok=True); rep={}
base='https://gazetka.rossmann.pl/gazetka-rossmann-26-listopada-2-grudnia-xgogk84mezoo/'
h=S.get(base,timeout=30).text
txt=re.sub(r'\s+',' ',re.sub(r'<[^>]+>',' ',re.sub(r'(?s)<script.*?</script>|<style.*?</style>','',h)))
rep['html_text_len']=len(txt); rep['html_text_sample']=txt[:1500]
rep['html_gratis']=[m.group(0) for m in re.finditer(r'.{0,120}(gratis|\d\s?\+\s?\d|za 1 z|1 gr).{0,120}',txt,re.I)][:20]
sp=S.get(base+'spreads.json',timeout=30).json()
pages=[]
for s_ in sp:
    for p in s_['pages']: pages.append(p)
rep['n_pages']=len(pages); rep['page_keys']=list(pages[0].keys())
hits=[]
for i,p in enumerate(pages,1):
    u='https://view.publitas.com'+p['images']['at1600'] if p['images']['at1600'].startswith('/') else p['images']['at1600']
    try:
        im=Image.open(io.BytesIO(S.get(u,timeout=60).content)).convert('L')
    except Exception as e:
        rep.setdefault('img_err',[]).append([u,str(e)[:100]]); continue
    t=pytesseract.image_to_string(im,lang='pol+eng',config='--psm 11').lower().replace('\n',' ')
    m=[x.group(0) for x in re.finditer(r'.{0,50}(grat[i1l]s|\d\s?\+\s?\d|za\s*1\s*z|1\s*gr).{0,50}',t)]
    if m: hits.append([i,m[:6]])
    if i==1: rep['img_url_example']=u; rep['img_size']=im.size
rep['hits']=hits
json.dump(rep,open('out15/report.json','w'),ensure_ascii=False,indent=1)
