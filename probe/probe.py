import json, re, sys
sys.path.insert(0, '.')
from src.extract import OBox, auchan_offers_from_boxes
d = json.load(open('.cache/auchan.json'))
e = d.get('entries', d)
print('ENTRIES', len(e))
n = 0
for k, c in e.items():
    if not isinstance(c, dict) or 'boxes' not in c: continue
    boxes = [OBox(*b) for b in c['boxes']]
    hits = [b.text for b in boxes if re.search(r'gratis|\d\s*\+\s*\d|[5-9]\d\s*%|drugi|za\s*1\s*z', b.text, re.I)]
    t = auchan_offers_from_boxes(boxes, c['w'], c['h'])
    if hits or t:
        n += 1
        print('PAGE', k[:14], 'HITS', hits[:12], 'OFFERS', [(x['paid'], x['free'], x.get('discount_pct'), x['name']) for x in t])
print('PAGES_WITH_HITS', n)
