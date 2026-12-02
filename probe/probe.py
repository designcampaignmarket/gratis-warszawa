import json, os, sys, traceback
sys.path.insert(0, '.')
os.makedirs('out21', exist_ok=True)
os.environ['GRATIS_IMG_DIR'] = 'out21/img'
import yaml
from src.adapters.stokrotka import StokrotkaAdapter, PDF
cfg = next(s for s in yaml.safe_load(open('config/sources.yaml'))['stores'] if s['id'] == 'stokrotka')
cfg = {**cfg, **cfg.get('options', {})}
rep = {}
try:
    a = StokrotkaAdapter(cfg)
    r = a.fetch()
    rep['status'] = r.status; rep['err'] = r.error_summary; rep['leaflets'] = r.leaflets
    rep['offers'] = [{'name': o.product_name_pl, 'pack': o.pack_size, 'promo': o.promo.label, 'vf': str(o.valid_from),
                      'vt': str(o.valid_to), 'page': o.page_number, 'leaf': o.leaflet_id, 'img': o.image_url,
                      'ev': o.evidence_text[:160]} for o in r.offers]
    rep['review'] = r.review
    import pymupdf
    pdf = a.session.get(PDF.format(slug='supermarket-1479')).content
    doc = pymupdf.open(stream=pdf, filetype='pdf')
    fx = {}
    for n in (6, 10, 42, 60):
        p = doc[n - 1]
        fx[n] = {'blocks': [[round(b[0], 1), round(b[1], 1), round(b[2], 1), round(b[3], 1), b[4]] for b in p.get_text('blocks') if b[6] == 0],
                 'words': [[round(w[0], 1), round(w[1], 1), round(w[2], 1), round(w[3], 1), w[4]] for w in p.get_text('words')]}
    json.dump(fx, open('out21/fixture.json', 'w'), ensure_ascii=False)
except Exception:
    rep['trace'] = traceback.format_exc()
json.dump(rep, open('out21/report.json', 'w'), ensure_ascii=False, indent=1, default=str)
