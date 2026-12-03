import json, re, requests
S = requests.Session(); S.headers.update({'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36', 'Accept': 'application/json'})
rep = {}
cands = ['promo_news/', 'promo_news/374/', 'promo-news/', 'promo-news/374/', 'promo_news/374/pages/', 'promo_news/pages/?promo_news=374',
         'leaflets/', 'leaflets/374/', 'promo_news/?type=standard', 'promo_news/promo_news/', 'promo_news/promo_news/374/',
         'promo_news/promo_news_pages/?promo_news=374', 'promo_news/hotspots/?promo_news=374', 'dino_content/promo_news/', 'dino_content/promo_news/374/']
for c in cands:
    u = 'https://api.marketdino.pl/api/v1/' + c
    try:
        r = S.get(u, timeout=30); rep[u] = [r.status_code, r.text[:1500]]
    except Exception as e: rep[u] = repr(e)
h = requests.get('https://marketdino.pl/gazetka/374', headers={'User-Agent': S.headers['User-Agent']}, timeout=40).text
rep['api_paths_in_html'] = sorted(set(re.findall(r'/api/v1/[a-z_\-/]+', h)))
i = h.find('promo_news_pages'); rep['ctx'] = h[max(0, i-3000):i+1500] if i >= 0 else None
for js in sorted(set(re.findall(r'/_nuxt/[A-Za-z0-9_-]+\.js', h)))[:80]:
    t = requests.get('https://marketdino.pl' + js, timeout=30).text
    for m in set(re.findall(r'["`/](?:api/v1/)?(promo[_-]news[a-z_/\-${}.]*)', t)): rep.setdefault('js', []).append(m)
print('REPORT' + json.dumps(rep, ensure_ascii=False))
