import asyncio
from playwright.async_api import async_playwright
async def run():
    async with async_playwright() as p:
        b = await p.chromium.launch()
        ctx = await b.new_context(locale='pl-PL', viewport={'width': 1280, 'height': 1800})
        pg = await ctx.new_page()
        pg.on('console', lambda m: print('CONSOLE', m.type, m.text[:300]))
        pg.on('pageerror', lambda e: print('PAGEERR', str(e)[:300]))
        pg.on('response', lambda r: print('RESP', r.status, r.url[:200]) if ('api' in r.url or r.status >= 400 or 'json' in (r.headers.get('content-type') or '')) else None)
        pg.on('requestfailed', lambda r: print('FAIL', r.url[:200], r.failure))
        await pg.goto('https://www.auchan.pl/pl/gazetki', wait_until='domcontentloaded', timeout=90000)
        await pg.wait_for_timeout(15000)
        print('BODYLEN', len(await pg.inner_text('body')))
        await b.close()
asyncio.run(run())
