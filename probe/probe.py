import json, os, re, asyncio
from playwright.async_api import async_playwright
os.makedirs('out8',exist_ok=True); rep={}
async def visit(ctx, url, key, shots=True):
    pg=await ctx.new_page(); reqs=[]
    pg.on('response', lambda r: reqs.append([r.status, r.request.resource_type, r.url.split('?')[0], r.headers.get('content-type','')]))
    try:
        await pg.goto(url, wait_until='networkidle', timeout=90000); await pg.wait_for_timeout(5000)
        rep[key]={'url':pg.url,'title':await pg.title(),'text':(await pg.inner_text('body'))[:2500],
                  'links':(await pg.eval_on_selector_all('a','els=>els.map(e=>[e.innerText.trim().slice(0,60),e.getAttribute("href")]).filter(x=>x[1])'))[:80],
                  'reqs':[r for r in reqs if r[1] in ('xhr','fetch','image','document') and not re.search(r'google|cookielaw|linkedin|onetrust|facebook|doubleclick',r[2])][:120]}
        if shots: await pg.screenshot(path=f'out8/{key}.png')
    except Exception as e: rep[key]={'err':str(e)}
    await pg.close()
async def main():
    async with async_playwright() as p:
        b=await p.chromium.launch(); ctx=await b.new_context(locale='pl-PL', viewport={'width':1280,'height':1600})
        await visit(ctx,'https://www.auchan.pl/pl/gazetka/gazetka-30-lat-hipermarket-auchan-2611','leaf')
        await visit(ctx,'https://auchanpromocje.pl/','promo')
        await visit(ctx,'https://zakupy.auchan.pl/shop-in-shop/gazetka-produkty-online','shop')
        await b.close()
asyncio.run(main())
json.dump(rep,open('out8/report.json','w'),ensure_ascii=False,indent=1)
