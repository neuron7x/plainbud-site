#!/usr/bin/env python3
"""Стик циклу відео сайту: перехід «останній кадр → перший» має бути не різкішим за звичайний перехід між сусідніми
кадрами цього самого кліпу (15.12: на main SSIM стику 0,34 на першому екрані при ≈ 0,95 між сусідами — видимий
стрибок кожні 17 с). Міра — SSIM (FFmpeg ssim, усі площини); норма — медіана SSIM сусідніх кадрів у 8 рівномірних
точках кліпу; стик проходить, якщо SSIM_стику ≥ RATIO × норма.

  python3 tools/seam_check.py [файл.mp4 …]   (типово — усі кліпи, що крутяться циклом на сторінці)
"""
import json
from pathlib import Path
import statistics
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
VIDEO = ROOT / 'web' / 'media' / 'video'
LOOPED = ('hero-wide', 'hero-wide-720', 'hero-tall', 'job-voda', 'job-zemlia', 'job-trans', 'job-lis', 'job-demont',
          'proof-amph', 'proof-long', 'proof-trailer', 'proof-night', 'proof-winter', 'proof-sunset')
RATIO = 0.9


def frames(path):
    out = subprocess.run(['ffprobe', '-v', 'error', '-count_frames', '-select_streams', 'v:0', '-show_entries',
                          'stream=nb_read_frames', '-of', 'csv=p=0', str(path)], capture_output=True, text=True, check=True)
    return int(out.stdout.strip())


def ssim(path, i, j):
    graph = (f"[0:v]select='eq(n\\,{i})',setpts=PTS-STARTPTS[a];[1:v]select='eq(n\\,{j})',setpts=PTS-STARTPTS[b];"
             '[a][b]ssim=stats_file=-')
    out = subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-threads', '1', '-i', str(path), '-i', str(path),
                          '-filter_complex', graph, '-frames:v', '1', '-f', 'null', '-'], capture_output=True, text=True, check=True)
    line = [x for x in out.stdout.splitlines() if 'All:' in x]
    return float(line[0].split('All:')[1].split()[0])


def measure(path):
    n = frames(path)
    pts = [round(k * (n - 2) / 7) for k in range(8)]
    norm = statistics.median(ssim(path, p, p + 1) for p in pts)
    seam = ssim(path, n - 1, 0)
    return {'file': path.name, 'frames': n, 'seam': round(seam, 4), 'neighbours_median': round(norm, 4),
            'ok': seam >= RATIO * norm}


def main(argv):
    paths = [Path(a) for a in argv] or [VIDEO / f'{n}.mp4' for n in LOOPED]
    rows = [measure(p) for p in paths]
    print(json.dumps(rows, ensure_ascii=False, indent=1))
    return 0 if all(r['ok'] for r in rows) else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
