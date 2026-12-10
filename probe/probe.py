import json, re, sys, collections
sys.path.insert(0, '.')
import requests
from bs4 import BeautifulSoup
from src.adapters.aldi import parse_offers_html
h = requests.get('https://www.aldi.pl/oferty.html', headers={'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) Chrome/120'}, timeout=60).text
s = BeautifulSoup(h, 'html.parser')
tiles = s.select('.product-tile')
print('LEN', len(h), 'tiles', len(tiles))
promos = collections.Counter(t.select_one('.tag__promo').get_text(' ', strip=True) for t in tiles if t.select_one('.tag__promo'))
print('PROMOS', promos.most_common(40))
ids = collections.Counter()
for t in tiles:
    sec = t
    while sec is not None and not (sec.get('id') and len(sec.get('id')) > 8): sec = sec.parent
    ids[sec.get('id') if sec is not None else None] += 1
print('SECIDS', ids.most_common(30))
o, r = parse_offers_html(h, 'https://www.aldi.pl/oferty.html')
print('OFFERS', [(x.product_name_pl, x.promo.label, str(x.valid_to)) for x in o])
print('REVIEW', r[:5])
for a in s.select('a[href*="oferty"]')[:60]: print('A', a.get('href'))
