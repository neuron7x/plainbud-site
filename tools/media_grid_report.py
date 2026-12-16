#!/usr/bin/env python3
"""Звіт сітки кодування (tools/media_grid.py) → Markdown для PR: таблиця VMAF/SSIM/розмір на кожну роздільність і
кандидат на ціль PI (VMAF ≥ 95 середнє, 1-й перцентиль ≥ 90) з найменшим бітрейтом у кожному кодеку.

    media_grid_report.py --in DIR --run N --artifacts URL --out FILE.md
"""
import argparse
import json
from pathlib import Path
import sys

TARGET_MEAN, TARGET_P1, TARGET_CAMBI = 95.0, 90.0, 3.0


def best(rows, prefix):
    ok = [r for r in rows if r['name'].startswith(prefix) and 'vmaf_mean' in r
          and r['vmaf_mean'] >= TARGET_MEAN and r['vmaf_p1'] >= TARGET_P1 and r.get('cambi_max', 0) <= TARGET_CAMBI]
    return min(ok, key=lambda r: r['mbps']) if ok else None


def render(reports, run, artifacts):
    out = [f'# Сітка кодування відео сайту — прогін {run}', '',
           'Еталон — 4K-майстер (Real-ESRGAN, грейд OCIO) → ціль, zscale lanczos, 10 біт, без втрат. VMAF v0.6.1 і SSIM '
           'по кадрах; «p1» — 1-й перцентиль VMAF (найгірші 1 % кадрів — рух води й листя). Ціль PI: VMAF ≥ 95, p1 ≥ 90.',
           f'Стоп-кадри 1:1 (еталон, «було», кожен кандидат, «720 оригінал без SR») — артефакти прогону: {artifacts}', '']
    for rep in sorted(reports, key=lambda r: r['clip']):
        for s in rep['sizes']:
            rows = s['rows']
            gone = f" · **стоп-кадрів не вийшло: {', '.join(s['stills_missing'])}**" if s.get('stills_missing') else ''
            out += [f"## {rep['clip']} · {s['size']} · {s['frames']} кадрів · стоп-кадри {s['stills']}{gone}", '',
                    '| кандидат | VMAF сер. | p1 | мін | VMAF-NEG | SSIM | CAMBI сер./макс | GOP | стик | Мбіт/с | МБ |',
                    '|---|---|---|---|---|---|---|---|---|---|---|']
            for r in rows:
                if 'vmaf_mean' not in r:
                    out.append(f"| {r['name']} | — | — | — | — | — | {r.get('note', '')} |")
                    continue
                mark = ' ✓' if r['vmaf_mean'] >= TARGET_MEAN and r['vmaf_p1'] >= TARGET_P1 and r.get('cambi_max', 0) <= TARGET_CAMBI else ''
                out.append(f"| {r['name']}{mark} | {r['vmaf_mean']} | {r['vmaf_p1']} | {r['vmaf_min']} | {r.get('vmaf_neg_mean', '—')} | "
                           f"{r['ssim_mean']} | {r.get('cambi_mean', '—')}/{r.get('cambi_max', '—')} | {r.get('gop_ratio_min', '—')} | "
                           f"{r.get('seam_ratio', '—')} | {r['mbps']} | {r['bytes'] / 1e6:.2f} |")
            picks = [(p, best(rows, p)) for p in ('x264', 'av1', 'vp9')]
            out += ['', 'Найменший бітрейт, що досягає цілі: ' + '; '.join(
                f"{p} → {b['name']} ({b['mbps']} Мбіт/с, VMAF {b['vmaf_mean']}/p1 {b['vmaf_p1']})" if b else f'{p} → не досягнуто'
                for p, b in picks), '']
    return '\n'.join(out) + '\n'


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    a.add_argument('--in', dest='inp', type=Path, required=True)
    a.add_argument('--run', required=True)
    a.add_argument('--artifacts', required=True)
    a.add_argument('--out', type=Path, required=True)
    o = a.parse_args(argv)
    reports = [json.loads(p.read_text(encoding='utf-8')) for p in sorted(o.inp.glob('*/*.json'))
               if not p.name.endswith('.vmaf.json')]
    if not reports:
        sys.exit('звітів сітки немає — прогін не дав даних')
    o.out.parent.mkdir(parents=True, exist_ok=True)
    o.out.write_text(render(reports, o.run, o.artifacts), encoding='utf-8')
    return 0


if __name__ == '__main__':
    sys.exit(main())
