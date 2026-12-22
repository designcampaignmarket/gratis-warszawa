import json, re, sys, gzip
sys.path.insert(0, '.')
d = json.load(open('.cache/auchan.json'))
e = d.get('entries', d)
out = {}
for k, c in e.items():
    if not isinstance(c, dict) or 'boxes' not in c: continue
    if any(re.search(r'^\d\s*\+\s*\d\W?$|[5-9]\d\s*%', b[4]) for b in c['boxes']):
        out[k] = c
s = json.dumps(out, ensure_ascii=False)
import base64
print('B64LEN', len(s))
print('DATA' + base64.b64encode(gzip.compress(s.encode())).decode())
