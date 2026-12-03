import json, re, requests, pymupdf
S = requests.Session(); S.headers.update({'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36', 'Accept': 'application/json'})
rep = {}
for c in ['promo_news/promo-news/', 'promo_news/promo-news/374/', 'promo_news/promo-news/?promo_news_type=standard']:
    u = 'https://api.marketdino.pl/api/v1/' + c
    r = S.get(u, timeout=30); rep[u] = [r.status_code, r.text[:3000]]
try:
    d = S.get('https://api.marketdino.pl/api/v1/promo_news/promo-news/374/', timeout=30).json()
    rep['keys'] = list(d.keys()); pdf = d.get('pdf', {}).get('file') or d.get('pdf', {}).get('url')
    rep['pages_n'] = len(d.get('pages', [])); rep['hot_sample'] = d['pages'][1]['hotspots'][:3] if len(d.get('pages', [])) > 1 else None
    rep['pdf'] = pdf
    doc = pymupdf.open(stream=S.get(pdf, timeout=120).content, filetype='pdf')
    rep['npages'] = len(doc)
    tot = 0; samp = {}
    for i, p in enumerate(doc, 1):
        t = p.get_text(); tot += len(t)
        if re.search(r'gratis|1\s*zł|[-–]\s?[5-9]\d\s?%', t, re.I) and len(samp) < 6:
            samp[i] = [[round(b[0]), round(b[1]), round(b[2]), round(b[3]), b[4][:120]] for b in p.get_text('blocks')][:80]
    rep['chars'] = tot; rep['samp'] = samp
except Exception as e:
    rep['err'] = repr(e)
print('REPORT' + json.dumps(rep, ensure_ascii=False))
