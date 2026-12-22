import asyncio, sys
sys.path.insert(0, '.')
from src.adapters.auchan import AuchanAdapter
a = AuchanAdapter({'id': 'auchan'})
L = asyncio.run(a._collect(8))
for l in L: print('LF', l['url'], l['valid_from'], l['valid_to'], len(l.get('pages', [])), '|', l['title'][:100])
