import json, os, io, requests, numpy as np
from PIL import Image
import easyocr
os.makedirs('out11',exist_ok=True)
r=json.load(open('out10/report.json'))
R=easyocr.Reader(['pl','en'],gpu=False,verbose=False)
out={}
for i in (3,6):
    u=r['urls'][i-1]
    im=Image.open(io.BytesIO(requests.get(u,timeout=60).content)).convert('RGB')
    res=R.readtext(np.array(im))
    out[f'p{i}']={'w':im.width,'h':im.height,'boxes':[[[int(x) for x in b[0]]+[int(x) for x in b[2]],t,float(c)] for b,t,c in res]}
json.dump(out,open('out11/boxes.json','w'),ensure_ascii=False)
