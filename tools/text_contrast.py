#!/usr/bin/env python3
"""Контраст тексту за пікселями (WCAG 1.4.3), там, де axe пасує: градієнти, фото, відео-постери, напівпрозорі шари.

axe-core на темі з градієнтами повертає «incomplete» (на синій темі 15 рішень проти 628 «не визначено») — його
«0 порушень» тоді нічого не доводить. Тут: два знімки в'юпорта — як є і з прозорим текстом (лише фон); для кожного
видимого елемента з власним текстом колір тексту (обчислений, непрозорий) порівнюється з пікселями фону в його
рамці; береться 10-й перцентиль контрасту (найгірші 10 % фону). Текст із background-clip:text (градієнтні
заголовки) міряється за пікселями самих гліфів: різниця знімків дає маску гліфів, колір — медіана в масці.

  python3 tools/text_contrast.py --base http://127.0.0.1:4180 [--min 4.5] [--out report.json]
Вихід 1, якщо хоч один елемент < --min. Використовується тестом tests/test_text_contrast_pixels.py.
"""
import argparse
import io
import json
import sys

import numpy as np
from PIL import Image

HIDE = """*{color:transparent!important;-webkit-text-fill-color:transparent!important;text-shadow:none!important;
caret-color:transparent!important;text-decoration-color:transparent!important}"""
NODES = r"""() => { const out = [];
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_ELEMENT);
  for (let el = walker.currentNode; el; el = walker.nextNode()) {
    if (!(el instanceof HTMLElement) || el.closest('[aria-hidden="true"],svg,video,canvas,select,option')) continue;
    const own = [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim().length > 1);
    if (!own) continue;
    const cs = getComputedStyle(el); if (cs.visibility !== 'visible' || +cs.opacity < .99) continue;
    const r = el.getBoundingClientRect(); if (r.width < 4 || r.height < 6 || r.bottom <= 0 || r.top >= innerHeight || r.right <= 0 || r.left >= innerWidth) continue;
    let o = 1; for (let p = el; p; p = p.parentElement) o *= +getComputedStyle(p).opacity; if (o < .99) continue;
    if (r.top < 0 || r.left < 0 || r.bottom > innerHeight || r.right > innerWidth) continue;          // лише цілком у в'юпорті
    const pts = [[.5, .5], [.1, .3], [.9, .3], [.1, .7], [.9, .7]].map(([fx, fy]) => document.elementFromPoint(r.left + fx * r.width, r.top + fy * r.height));
    if (pts.some(h => !h || !(h === el || el.contains(h) || h.contains(el)))) continue;              // частково під шапкою/панеллю — не міряємо
    const clip = (cs.webkitBackgroundClip || cs.backgroundClip) === 'text';
    out.push({sel: el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') + (el.className && typeof el.className === 'string' ? '.' + el.className.trim().split(/\s+/).join('.') : ''),
      text: el.textContent.trim().slice(0, 40), color: cs.color, fill: cs.webkitTextFillColor, clip,
      size: parseFloat(cs.fontSize), weight: +cs.fontWeight,
      box: [Math.max(0, r.left), Math.max(0, r.top), Math.min(innerWidth, r.right), Math.min(innerHeight, r.bottom)]}); }
  return out; }"""


def lin(c):
    c = np.asarray(c, dtype=np.float64) / 255
    return np.where(c <= .04045, c / 12.92, ((c + .055) / 1.055) ** 2.4)


def L(rgb):
    v = lin(rgb)
    return .2126 * v[..., 0] + .7152 * v[..., 1] + .0722 * v[..., 2]


def ratio(a, b):
    hi, lo = np.maximum(a, b), np.minimum(a, b)
    return (hi + .05) / (lo + .05)


def parse(css):
    import re
    m = re.match(r'rgba?\(([\d.]+),\s*([\d.]+),\s*([\d.]+)(?:,\s*([\d.]+))?\)', css or '')
    return None if not m else ([float(m.group(i)) for i in (1, 2, 3)], float(m.group(4) or 1))


def measure_view(pg, dpr):
    nodes = pg.evaluate(NODES)
    a = np.asarray(Image.open(io.BytesIO(pg.screenshot())).convert('RGB'))
    h = pg.add_style_tag(content=HIDE)
    pg.wait_for_timeout(60)
    b = np.asarray(Image.open(io.BytesIO(pg.screenshot())).convert('RGB'))
    h.evaluate('n => n.remove()')
    res = []
    for n in nodes:
        x0, y0, x1, y1 = (int(round(v * dpr)) for v in n['box'])
        if x1 - x0 < 2 or y1 - y0 < 2:
            continue
        bg, fg_img = b[y0:y1, x0:x1].reshape(-1, 3), a[y0:y1, x0:x1].reshape(-1, 3)
        diff = np.abs(fg_img.astype(int) - bg.astype(int)).sum(1) > 60       # пікселі гліфів
        if diff.sum() >= 8:
            bg = bg[diff]                                                      # фон саме під гліфами
        if n['clip']:
            if diff.sum() < 8:
                continue
            fg = L(np.median(fg_img[diff], 0))
        else:
            c = parse(n['fill'] if n['fill'] and parse(n['fill']) and parse(n['fill'])[1] > 0 else n['color'])
            if not c or c[1] < .99:
                continue
            fg = L(c[0])
        r = ratio(fg, L(bg))
        res.append({**{k: n[k] for k in ('sel', 'text', 'size', 'weight', 'clip')}, 'p10': round(float(np.percentile(r, 10)), 2),
                    'min': round(float(r.min()), 2)})
    return res


def run(base, sections, views, threshold, browser=None):
    """browser — уже відкритий браузер Playwright (фікстура тестів); без нього запускається власний."""
    if browser is not None:
        return _run(browser, base, sections, views, threshold)
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        br = p.chromium.launch()
        try:
            return _run(br, base, sections, views, threshold)
        finally:
            br.close()


def _run(br, base, sections, views, threshold):
    report = []
    for name, (w, hgt, dpr, mob) in views.items():
        c = br.new_context(viewport={'width': w, 'height': hgt}, device_scale_factor=dpr, is_mobile=mob, has_touch=mob,
                           reduced_motion='reduce', bypass_csp=True)   # лише для вимірювального шару стилю
        pg = c.new_page()
        pg.goto(base + '/', wait_until='networkidle')
        for s in sections:
            if not pg.locator('#' + s).count():
                continue
            pg.evaluate(f"document.getElementById('{s}').scrollIntoView({{behavior:'instant'}})")
            pg.wait_for_timeout(500)
            for r in measure_view(pg, dpr):
                report.append({'view': name, 'section': s, **r})
        c.close()
    bad = [r for r in report if r['p10'] < threshold]
    return report, bad


SECTIONS = ['hero', 'roboty', 'tekhnika', 'cina', 'materialy', 'dokaz', 'geo', 'zapyt']
VIEWS = {'desktop': (1440, 900, 1, False), 'phone': (390, 844, 2, True)}

if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--base', required=True)
    ap.add_argument('--min', type=float, default=4.5)
    ap.add_argument('--out')
    a = ap.parse_args()
    rep, bad = run(a.base, SECTIONS, VIEWS, a.min)
    if a.out:
        open(a.out, 'w', encoding='utf-8').write(json.dumps({'measured': len(rep), 'below': bad, 'all': rep}, ensure_ascii=False, indent=1))
    print(f'виміряно {len(rep)} текстових елементів; нижче {a.min}: {len(bad)}')
    for r in sorted(bad, key=lambda r: r['p10'])[:40]:
        print(f"{r['p10']:>5}  {r['view']:<7} {r['section']:<9} {r['sel'][:60]:<60} «{r['text']}»")
    sys.exit(1 if bad else 0)
