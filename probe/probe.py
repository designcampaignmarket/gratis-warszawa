import json, os, re, asyncio
from playwright.async_api import async_playwright
os.makedirs('out13',exist_ok=True); rep={}
async def visit(ctx, url, key):
    pg=await ctx.new_page(); reqs=[]
    pg.on('response', lambda r: reqs.append([r.status, r.request.resource_type, r.url.split('?')[0][:160], r.headers.get('content-type','')[:40]]))
    try:
        await pg.goto(url, wait_until='networkidle', timeout=90000); await pg.wait_for_timeout(4000)
        for sel in ['button:has-text("Odrzuć")','button:has-text("Odrzucam")','#onetrust-reject-all-handler','button:has-text("Tylko niezbędne")']:
            try: await pg.locator(sel).first.click(timeout=2000); break
            except Exception: pass
        await pg.mouse.wheel(0, 4000); await pg.wait_for_timeout(2500)
        t=await pg.inner_text('body')
        rep.setdefault('cards',{})[key]=(await pg.eval_on_selector_all('[class*=tile], [class*=Tile], [class*=product], article','els=>els.slice(0,6).map(e=>e.outerHTML.replace(/\\s+/g," ").slice(0,1500))'))
        rep[key]={'url':pg.url,'title':await pg.title(),'len':len(t),
          'gratis':[m.group(0) for m in re.finditer(r'.{0,90}(gratis|\d\s?\+\s?\d|za 1 z)',t.replace('\n',' | '),re.I)][:30],
          'links':sorted(set(h for h in await pg.eval_on_selector_all('a','els=>els.map(e=>e.getAttribute("href"))') if h and re.search(r'promoc|gazet|oferta|produkt',h)))[:60],
          'reqs':[r for r in reqs if r[1] in ('xhr','fetch','document')][:80], 'text':t[:1500]}
        await pg.screenshot(path=f'out13/{key}.png')
    except Exception as e: rep[key]={'err':str(e)}
    await pg.close()
async def main():
    async with async_playwright() as p:
        b=await p.chromium.launch(); ctx=await b.new_context(locale='pl-PL', viewport={'width':1280,'height':1800})
        await visit(ctx,'https://www.rossmann.pl/produkty?Statuses=haveMore&PageSize=96','havemore')
        await visit(ctx,'https://www.rossmann.pl/gazetka/nowa-gazetka','nowa')
        await b.close()
asyncio.run(main())
json.dump(rep,open('out13/report.json','w'),ensure_ascii=False,indent=1)
