import io, json, gzip, os, re, time, requests, pytesseract, numpy as np, easyocr
from PIL import Image
os.makedirs('out24', exist_ok=True)
S = requests.Session(); S.headers.update({'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) Chrome/120', 'Accept': 'application/json'})
L = S.get('https://api.marketdino.pl/api/v1/promo_news/promo-news/', timeout=30).json()['results']
R = easyocr.Reader(['pl', 'en'], gpu=False, verbose=False)
out = {'list': L, 'pages': {}}
t0 = time.time()
for x in L:
    for pg in x['pages']:
        if time.time() - t0 > 40 * 60: break
        u = pg['file']['file']
        b = None
        for k in range(5):
            try:
                b = S.get(u, timeout=60).content; break
            except Exception as e:
                print('retry', k, u, e); time.sleep(5 * (k + 1))
        if b is None: continue
        time.sleep(0.7)
        im = Image.open(io.BytesIO(b)).convert('RGB')
        t = pytesseract.image_to_string(im.convert('L'), lang='pol+eng', config='--psm 11').lower()
        rec = {'leaf': x['id'], 'no': pg['no'], 'w': im.width, 'h': im.height, 'tess': t[:3000]}
        if re.search(r'gr?at[i1l]s|\d\s*\+\s*\d|%|zł|zl', t):
            rec['boxes'] = [[float(q[0][0]), float(q[0][1]), float(q[2][0]), float(q[2][1]), s, float(c)] for q, s, c in R.readtext(np.array(im))]
        out['pages'][u] = rec
        if pg['no'] in (2, 5, 9): im.save(f"out24/{x['id']}_{pg['no']}.jpg", quality=70)
json.dump(out, gzip.open('out24/dino.json.gz', 'wt'), ensure_ascii=False)
print('done', len(out['pages']), time.time() - t0)
