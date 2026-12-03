import json, re, requests, pymupdf
S = requests.Session(); S.headers.update({'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36', 'Accept': 'application/json'})
rep = {}
L = S.get('https://api.marketdino.pl/api/v1/promo_news/promo-news/', timeout=30).json()['results']
rep['list'] = [[x['id'], x['name'], x['promo_news_type'], x['active_from'], x['active_to'], (x.get('pdf') or {}).get('file'), len(x.get('pages') or []), sum(len(p.get('hotspots') or []) for p in x.get('pages') or [])] for x in L]
x = next((x for x in L if x['name'].lower().startswith('gazetka')), max(L, key=lambda x: len(x.get('pages') or [])))
rep['page_keys'] = list(x['pages'][0].keys()); rep['hs'] = x['pages'][2]['hotspots'][:4]
doc = pymupdf.open(stream=S.get(x['pdf']['file'], timeout=180).content, filetype='pdf')
rep['npages'] = len(doc); tot = 0; samp = {}
for i, p in enumerate(doc, 1):
    t = p.get_text(); tot += len(t)
    if re.search(r'gratis|1\s*zł|[-–]\s?[5-9]\d\s?%', t, re.I) and len(samp) < 5:
        samp[i] = {'wh': [p.rect.width, p.rect.height], 'blocks': [[round(b[0]), round(b[1]), round(b[2]), round(b[3]), b[4][:140]] for b in p.get_text('blocks')][:70],
                   'hot': [[h['product']['name'] if h.get('product') else None, (h.get('product') or {}).get('price'), round(h['x_position'], 1), round(h['y_position'], 1)] for h in x['pages'][i-1]['hotspots']]}
rep['chars'] = tot; rep['samp'] = samp
print('REPORT' + json.dumps(rep, ensure_ascii=False))
