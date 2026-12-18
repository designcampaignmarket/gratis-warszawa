import asyncio, json, sys
sys.path.insert(0, '.')
from playwright.async_api import async_playwright
from src.adapters.auchan import AuchanAdapter, LIST_URL
async def raw():
    async with async_playwright() as p:
        b = await p.chromium.launch(); pg = await (await b.new_context(locale='pl-PL', viewport={'width': 1280, 'height': 1800})).new_page()
        await pg.goto(LIST_URL, wait_until='networkidle', timeout=90000); await pg.wait_for_timeout(2500)
        print('TITLE', await pg.title(), pg.url)
        links = await pg.eval_on_selector_all('a', 'els=>els.map(e=>e.getAttribute("href")).filter(h=>h&&h.includes("gazet"))')
        print('LINKS', sorted(set(links))[:80])
        print('BODY', (await pg.inner_text('body'))[:3000].replace('\n', ' | '))
        await b.close()
asyncio.run(raw())
a = AuchanAdapter({'id': 'auchan'})
L = asyncio.run(a._collect(8))
for l in L: print('LF', l['url'], l['valid_from'], l['valid_to'], len(l.get('pages', [])), l['title'][:80])
