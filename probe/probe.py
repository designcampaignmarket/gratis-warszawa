import json, os, re, io, time, base64
import requests
from PIL import Image, ImageOps
import pytesseract
S=requests.Session(); S.headers['User-Agent']='Mozilla/5.0 GratisWarszawa-probe'
os.makedirs('out2/img',exist_ok=True)
rep={}
def get(u): time.sleep(0.5); return S.get(u,timeout=40)
h=get('https://www.biedronka.pl/pl/press,id,j3mfoewm8,title,codziennie-niskie-ceny-p-oferta-od-30-11').text
uuid=re.search(r"galleryLeaflet\.init\(\s*['\"]([0-9a-f-]{36})",h).group(1)
d=get(f'https://leaflet-api.prod.biedronka.cloud/api/leaflets/{uuid}?ctx=web').json()
imgs=[x['image'] for x in d['images_mobile']]
hits=[]
for i,u in enumerate(imgs,1):
    b=get(u).content; im=Image.open(io.BytesIO(b)).convert('L')
    im2=ImageOps.autocontrast(im.resize((im.width*2,im.height*2)))
    t=pytesseract.image_to_string(im2,lang='pol+eng',config='--psm 11')
    f=t.lower()
    if re.search(r'grat[i1l]s|\d\s*\+\s*\d', f):
        hits.append({'page':i,'snip':[m.group(0) for m in re.finditer(r'.{0,40}(grat[i1l]s|\d\s*\+\s*\d).{0,40}',f.replace('\n',' '))][:6]})
        Image.open(io.BytesIO(b)).convert('RGB').save(f'out2/img/p{i}.jpg',quality=70)
rep['n_pages']=len(imgs); rep['hits']=hits
# GitHub Models test
tok=os.environ.get('GITHUB_TOKEN')
tests={}
for model in ['openai/gpt-4.1-mini','openai/gpt-4o-mini','openai/gpt-4.1']:
    if not hits: break
    p=hits[0]['page']; b=open(f'out2/img/p{p}.jpg','rb').read()
    body={'model':model,'messages':[{'role':'user','content':[{'type':'text','text':'Wypisz wszystkie promocje typu N+M GRATIS na tej stronie gazetki jako JSON: lista obiektów {nazwa, gramatura, promocja, cena_regularna_za_szt, warunki, daty}. Tylko to, co widać.'},{'type':'image_url','image_url':{'url':'data:image/jpeg;base64,'+base64.b64encode(b).decode()}}]}],'temperature':0}
    try:
        r=requests.post('https://models.github.ai/inference/chat/completions',headers={'Authorization':f'Bearer {tok}','Content-Type':'application/json'},json=body,timeout=120)
        tests[model]={'status':r.status_code,'body':r.text[:3000],'ratelimit':{k:v for k,v in r.headers.items() if 'ratelimit' in k.lower()}}
    except Exception as e: tests[model]={'err':str(e)}
rep['models']=tests
json.dump(rep,open('out2/report.json','w'),ensure_ascii=False,indent=1)
