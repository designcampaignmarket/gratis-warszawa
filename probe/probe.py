import json, os, re, requests
S=requests.Session(); S.headers.update({'User-Agent':'Mozilla/5.0 (X11; Linux x86_64) GratisWarszawa-probe','Accept-Language':'pl-PL'})
os.makedirs('out19',exist_ok=True); rep={}
h=S.get('https://stokrotka.pl/oferta/gazetki-promocyjne/',timeout=40).text
txt=re.sub(r'\s+',' ',re.sub(r'<[^>]+>',' | ',re.sub(r'(?s)<script.*?</script>|<style.*?</style>','',h)))
rep['list_text']=txt[txt.find('Gazetki promocyjne'):][:3000]
blocks=[]
for m in re.finditer(r'href="(https://stokrotka.pl/oferta/gazetki-promocyjne/(?!download)[^"]+-\d+\.html)"',h):
    blocks.append([m.group(1), re.sub(r'\s+',' ',re.sub(r'<[^>]+>',' ',h[m.start():m.start()+1200]))[:300]])
rep['blocks']=blocks[:20]
import pymupdf
res={}
for slug in ['supermarket-1479','market-1478','hity-na-start-1483']:
    r=S.get(f'https://stokrotka.pl/oferta/gazetki-promocyjne/download-file,{slug}.html',timeout=90)
    info={'status':r.status_code,'ctype':r.headers.get('content-type'),'len':len(r.content),'final':r.url}
    if r.content[:4]==b'%PDF':
        doc=pymupdf.open(stream=r.content,filetype='pdf'); info['pages']=len(doc)
        t=' '.join(p.get_text() for p in doc); info['textlen']=len(t)
        info['sample']=re.sub(r'\s+',' ',doc[1].get_text() if len(doc)>1 else t)[:1500]
        info['hits']=[m.group(0) for m in re.finditer(r'.{0,100}(gratis|\d\s?\+\s?\d|za 1 z|[-–]\s?\d{2}\s?%).{0,100}',re.sub(r'\s+',' ',t),re.I)][:25]
        info['blocks_p2']=[[round(b[0]),round(b[1]),round(b[2]),round(b[3]),re.sub(r'\s+',' ',b[4])[:120]] for b in (doc[1].get_text('blocks') if len(doc)>1 else [])][:60]
    res[slug]=info
rep['pdfs']=res
json.dump(rep,open('out19/report.json','w'),ensure_ascii=False,indent=1)
