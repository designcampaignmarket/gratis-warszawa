import asyncio, re
from playwright.async_api import async_playwright
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'
async def run(ua, url):
    async with async_playwright() as p:
        b = await p.chromium.launch()
        ctx = await b.new_context(locale='pl-PL', viewport={'width': 1280, 'height': 1800}, **({'user_agent': ua} if ua else {}))
        pg = await ctx.new_page()
        resp = await pg.goto(url, wait_until='domcontentloaded', timeout=90000)
        print('STATUS', ua is not None, url, resp.status if resp else None)
        for t in (3, 8, 15):
            await pg.wait_for_timeout(t * 1000)
            h = await pg.content(); body = await pg.inner_text('body')
            links = await pg.eval_on_selector_all('a', 'els=>els.map(e=>e.getAttribute("href")).filter(h=>h&&h.includes("gazet"))')
            print('T', t, len(h), len(body), len(links), body[:400].replace('\n', ' | '))
        print('HTML', h[:1500].replace('\n', ' '))
        print('LINKS', sorted(set(links))[:40])
        await b.close()
asyncio.run(run(None, 'https://www.auchan.pl/pl/gazetki'))
asyncio.run(run(UA, 'https://www.auchan.pl/pl/gazetki'))
