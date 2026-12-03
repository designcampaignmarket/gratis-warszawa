import json, os, re, requests
os.makedirs('out23', exist_ok=True)
S = requests.Session(); S.headers.update({'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36', 'Accept-Language': 'pl-PL,pl'})
rep = {}
for u in ['https://marketdino.pl/', 'https://marketdino.pl/gazetki', 'https://marketdino.pl/gazetka', 'https://www.marketdino.pl/gazetki-promocyjne', 'https://marketdino.pl/sitemap.xml', 'https://marketdino.pl/robots.txt']:
    try:
        r = S.get(u, timeout=40); fn = 'out23/' + re.sub(r'\W', '_', u)[:80] + '.html'
        rep[u] = [r.status_code, r.url, len(r.text), sorted(set(re.findall(r'https?://[^"\'\s<>]+(?:pdf|gazet|leaflet|publitas|issuu|flipbook)[^"\'\s<>]*', r.text, re.I)))[:60]]
    except Exception as e:
        rep[u] = str(e)
# browser: capture network requests on gazetki page
try:
    from playwright.sync_api import sync_playwright
    reqs = []
    with sync_playwright() as p:
        b = p.chromium.launch(); pg = b.new_page(locale='pl-PL')
        pg.on('response', lambda r: reqs.append([r.status, r.url, r.headers.get('content-type', '')]))
        pg.goto('https://marketdino.pl/gazetki', wait_until='networkidle', timeout=90000)
        pg.wait_for_timeout(4000)
        h=pg.content(); rep['rendered_len']=len(h); rep['rendered_links']=sorted(set(re.findall(r'https?://[^"\'\s<>]+', h)))[:400]
        rep['links'] = pg.eval_on_selector_all('a', 'els => els.map(e => [e.href, e.innerText.slice(0,80)])')[:300]
        b.close()
    rep['reqs'] = [r for r in reqs if not re.search(r'\.(woff2?|css|svg|png|ico)(\?|$)', r[1])][:300]
except Exception as e:
    rep['pw'] = repr(e)
json.dump(rep, open('out23/report.json', 'w'), ensure_ascii=False, indent=1)

print(json.dumps(rep, ensure_ascii=False)[:60000])
