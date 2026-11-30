# Właścicielka (pełnoletnia) wyraźnie zgodziła się 30.11.2026 na potwierdzanie bramki wiekowej Auchan w jej imieniu.
import json, os, re, asyncio, io, requests
from PIL import Image
import pytesseract
from playwright.async_api import async_playwright
os.makedirs('out10',exist_ok=True); rep={}
async def main():
    async with async_playwright() as p:
        b=await p.chromium.launch(); ctx=await b.new_context(locale='pl-PL', viewport={'width':1280,'height':1800})
        pg=await ctx.new_page()
        await pg.goto('https://www.auchan.pl/pl/gazetki', wait_until='networkidle', timeout=90000); await pg.wait_for_timeout(3000)
        rep['list']=await pg.eval_on_selector_all('a[href*="/pl/gazetka/"]','els=>els.map(e=>[e.getAttribute("href"), (e.closest("div,li,article")||e).innerText.replace(/\\s+/g," ").slice(0,200)])')
        await pg.goto('https://www.auchan.pl/pl/gazetka/gazetka-30-lat-supermarket-auchan-2611', wait_until='networkidle', timeout=90000)
        await pg.wait_for_timeout(2500)
        try: await pg.locator('button:has-text("Kontynuuj bez akceptacji")').first.click(timeout=4000)
        except Exception: pass
        await pg.keyboard.press('Escape'); await pg.wait_for_timeout(800)
        await pg.get_by_role('button', name=re.compile('^\\s*TAK\\s*$', re.I)).first.click(timeout=10000)
        await pg.wait_for_timeout(4000)
        txt=await pg.inner_text('body'); m=re.search(r'(\d+)\s*/\s*(\d+)',txt); total=int(m.group(2)) if m else 0
        urls=[]
        for i in range(total+2):
            for u in await pg.eval_on_selector_all('img','els=>els.filter(e=>e.naturalWidth>800).map(e=>(e.currentSrc||e.src))'):
                if 'cms-content' in u and u not in urls: urls.append(u)
            try: await pg.get_by_role('button', name='Następny obraz').first.click(timeout=4000); await pg.wait_for_timeout(900)
            except Exception: break
        rep['total']=total; rep['urls']=urls
        await b.close()
asyncio.run(main())
hits=[]
for i,u in enumerate(rep['urls'],1):
    im=Image.open(io.BytesIO(requests.get(u,timeout=60).content)).convert('RGB')
    t=pytesseract.image_to_string(im.convert('L'),lang='pol+eng',config='--psm 11').lower()
    if re.search(r'gr?at[i1l]s',t):
        hits.append([i,u,[m.group(0) for m in re.finditer(r'.{0,30}gr?at[i1l]s.{0,30}',t.replace('\n',' '))][:4]])
        if len(hits)<=6:
            im.thumbnail((1200,1800)); im.save(f'out10/p{i}.jpg',quality=80)
rep['hits']=hits
json.dump(rep,open('out10/report.json','w'),ensure_ascii=False,indent=1)
