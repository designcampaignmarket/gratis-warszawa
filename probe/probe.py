import json, re, requests
from playwright.sync_api import sync_playwright
rep = {}
with sync_playwright() as p:
    b = p.chromium.launch(); pg = b.new_page(locale='pl-PL')
    got = []
    def on(r):
        if 'api.marketdino.pl/api' in r.url:
            try: got.append([r.url, r.text()[:4000]])
            except Exception as e: got.append([r.url, repr(e)])
    pg.on('response', on)
    for u in ['https://marketdino.pl/gazetki/lista/standard', 'https://marketdino.pl/gazetka/374', 'https://marketdino.pl/gazetka/374/strony']:
        try:
            pg.goto(u, wait_until='networkidle', timeout=90000); pg.wait_for_timeout(3000)
            rep[u] = pg.inner_text('body')[:2500]
        except Exception as e: rep[u] = repr(e)
    b.close()
rep['api'] = got[:40]
print('REPORT' + json.dumps(rep, ensure_ascii=False))
