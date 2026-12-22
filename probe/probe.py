import asyncio, hashlib, io, os, sys, requests
sys.path.insert(0, '.')
from PIL import Image
from src.adapters.auchan import AuchanAdapter
os.makedirs('out25', exist_ok=True)
want = {'c4bf65f1cf2', 'a92de77c88f', 'af6e259ee41', 'e3e2d6d2c2b', '5a4ee6fe9d6'}
L = asyncio.run(AuchanAdapter({'id': 'auchan'})._collect(8))
for l in L:
    for u in l.get('pages', []):
        h = hashlib.sha1(u.encode()).hexdigest()
        if h[:11] in want:
            im = Image.open(io.BytesIO(requests.get(u, timeout=60).content)).convert('RGB')
            im.thumbnail((1264, 1930)); im.save(f'out25/{h[:11]}.jpg', quality=75)
            print('SAVED', h[:11])
