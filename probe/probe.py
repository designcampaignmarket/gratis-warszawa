# Właścicielka (pełnoletnia) wyraźnie zgodziła się 30.11.2026 na potwierdzanie bramki wiekowej Auchan w jej imieniu.
import json, os, re, asyncio
from playwright.async_api import async_playwright
os.makedirs('out9',exist_ok=True); rep={}
async def main():
    async with async_playwright() as p:
        b=await p.chromium.launch(); ctx=await b.new_context(locale='pl-PL', viewport={'width':1280,'height':1800})
        pg=await ctx.new_page(); reqs=[]
        pg.on('response', lambda r: reqs.append([r.status, r.request.resource_type, r.url.split('?')[0], r.headers.get('content-type','')]))
        await pg.goto('https://www.auchan.pl/pl/gazetka/gazetka-30-lat-hipermarket-auchan-2611', wait_until='networkidle', timeout=90000)
        await pg.wait_for_timeout(3000)
        # baner cookies: wybór najbardziej prywatnej opcji (odrzucenie niekoniecznych)
        for sel in ['button:has-text("Kontynuuj bez akceptacji")', 'button:has-text("Odrzucam wszystkie")', '#onetrust-reject-all-handler']:
            try:
                await pg.locator(sel).first.click(timeout=3000); rep['cookie']=sel; break
            except Exception: pass
        await pg.wait_for_timeout(1500)
        # zamknięcie reklamowego okna (popin)
        try:
            await pg.keyboard.press('Escape'); await pg.wait_for_timeout(500)
            await pg.locator('.v-dialog--active button[aria-label="Zamknij"], .v-dialog--active .close-button, button[aria-label="Zamknij"]:visible').first.click(timeout=3000)
            rep['popin']='closed'
        except Exception as e: rep['popin']=str(e)[:150]
        await pg.wait_for_timeout(1500)
        try:
            await pg.get_by_role('button', name=re.compile('^\\s*TAK\\s*$', re.I)).first.click(timeout=10000)
        except Exception as e: rep['click_err']=str(e)
        await pg.wait_for_timeout(8000)
        rep['text']=(await pg.inner_text('body'))[:3000]
        rep['imgs_dom']=(await pg.eval_on_selector_all('img','els=>els.map(e=>[e.naturalWidth,e.naturalHeight,(e.currentSrc||e.src).split("?")[0]])'))[:80]
        rep['iframes']=await pg.eval_on_selector_all('iframe','els=>els.map(e=>e.src.split("?")[0])')
        await pg.screenshot(path='out9/after_tak.png')
        # przewiń/przejdź kilka stron, by zobaczyć adresy kolejnych obrazów
        for _ in range(4):
            try:
                await pg.get_by_role('button', name='Następny obraz').first.click(timeout=5000); await pg.wait_for_timeout(2000)
            except Exception as e: rep['nav_err']=str(e)[:200]
        rep['imgs_after_nav']=(await pg.eval_on_selector_all('img','els=>els.map(e=>[e.naturalWidth,e.naturalHeight,(e.currentSrc||e.src).split("?")[0]]).filter(x=>x[0]>800)'))[:80]
        rep['buttons']=(await pg.eval_on_selector_all('button','els=>els.map(e=>(e.getAttribute("aria-label")||e.innerText||"").trim().slice(0,40)).filter(Boolean)'))[:60]
        rep['reqs']=[r for r in reqs if r[1] in ('xhr','fetch','image','document') and not re.search(r'google|cookielaw|linkedin|onetrust|facebook|doubleclick|\.svg$|logo',r[2])][:150]
        await b.close()
asyncio.run(main())
json.dump(rep,open('out9/report.json','w'),ensure_ascii=False,indent=1)
