import json, os, re, requests, pymupdf
S=requests.Session(); S.headers.update({'User-Agent':'Mozilla/5.0 (X11; Linux x86_64) GratisWarszawa-probe'})
os.makedirs('out20',exist_ok=True); out={}
r=S.get('https://stokrotka.pl/oferta/gazetki-promocyjne/download-file,supermarket-1479.html',timeout=120)
doc=pymupdf.open(stream=r.content,filetype='pdf')
for i,p in enumerate(doc,1):
    bl=p.get_text('blocks')
    txt=' '.join(b[4] for b in bl)
    if re.search(r'gratis|za\s*1\s*z|[-–]\s?[5-9]\d\s?%',txt,re.I):
        out[i]={'w':p.rect.width,'h':p.rect.height,'blocks':[[round(b[0],1),round(b[1],1),round(b[2],1),round(b[3],1),re.sub(r'\s+',' ',b[4]).strip()] for b in bl]}
json.dump(out,open('out20/blocks.json','w'),ensure_ascii=False)
