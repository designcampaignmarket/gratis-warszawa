import json, os, re, asyncio
from playwright.async_api import async_playwright
os.makedirs('out7',exist_ok=True); rep={}
async def main():
    async with async_playwright() as p:
        b=await p.chromium.launch()
        ctx=await b.new_context(locale='pl-PL', viewport={'width':1280,'height':1600})
        pg=await ctx.new_page()
        reqs=[]
        pg.on('response', lambda r: reqs.append([r.status, r.request.resource_type, r.url.split('?')[0]]))
        await pg.goto('https://www.auchan.pl/pl/gazetki', wait_until='networkidle', timeout=90000)
        await pg.wait_for_timeout(4000)
        rep['title']=await pg.title()
        rep['text']=(await pg.inner_text('body'))[:4000]
        rep['links']=await pg.eval_on_selector_all('a', 'els=>els.map(e=>[e.innerText.trim().slice(0,80), e.getAttribute("href")]).filter(x=>x[1])')
        rep['reqs_list']=[r for r in reqs if r[1] in ('xhr','fetch','document')]
        await pg.screenshot(path='out7/list.png', full_page=False)
        # open first leaflet-like link
        cand=[h for t,h in rep['links'] if h and re.search(r'gazetk|tract|leaflet', h, re.I) and h.rstrip('/')!='/pl/gazetki']
        rep['cand']=cand[:20]
        if cand:
            reqs.clear()
            u=cand[0] if cand[0].startswith('http') else 'https://www.auchan.pl'+cand[0]
            await pg.goto(u, wait_until='networkidle', timeout=90000); await pg.wait_for_timeout(5000)
            rep['leaflet_url']=u
            rep['leaflet_text']=(await pg.inner_text('body'))[:3000]
            rep['leaflet_reqs']=[r for r in reqs if r[1] in ('xhr','fetch','image','document')][:150]
            await pg.screenshot(path='out7/leaflet.png', full_page=False)
        await b.close()
asyncio.run(main())
json.dump(rep,open('out7/report.json','w'),ensure_ascii=False,indent=1)
