#!/usr/bin/env python3
"""Перегляд для PI (телефон): цикл і кадрова частота — рішення власника, тож показуємо очима, а не таблицею.
Лише раннер GitHub (workflow media, preview=true). Для wide і tall — один MP4 (H.264, yuv420p, faststart, ≤ 15 МБ):
  А: як зараз — 16,8 с, 30 fps, і ще 3 с після стику (видно момент стику);
  Б: 9 с, плавний стик (останні 1 с джерела перетікають у початок), 25 fps, і 3 с після стику;
  оригінал без SR, 720p, 8 с.
Підписи — на кадрі (drawtext, DejaVu Sans), позначка «← стик» у мить стику.

    media_preview.py --uhd DIR --field DIR --out DIR
"""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

FONT = '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'
CLIPS = {   # назва: (майстер, оригінал, від, до, ширина, висота)
    'wide': ('field-water-wide', 'video_31@30-11-2026_11-41-48.mp4', 7.2, 24.0, 1280, 720),
    'tall': ('field-water-tall', 'video_32@30-11-2026_11-41-48.mp4', 11.5, 28.3, 720, 1280),
}
LOOP_B, FADE, AFTER, ORIG_S, MAX_BYTES = 9.0, 1.0, 3.0, 8.0, 15_000_000
FF = ['ffmpeg', '-v', 'error', '-y', '-nostdin']


def run(cmd):
    subprocess.run(cmd, check=True)


def label(td, name, text):
    p = Path(td) / f'{name}.txt'
    p.write_text(text, encoding='utf-8')
    return p


def text(p, y, enable=None, size=34):
    on = f":enable='{enable}'" if enable else ''
    return (f"drawtext=fontfile={FONT}:textfile={p}:fontsize={size}:fontcolor=white:box=1:boxcolor=black@0.55:boxborderw=12:"
            f"x=24:y={y}{on}")


def lossless(args, out):
    run(FF + args + ['-c:v', 'libx264', '-preset', 'veryfast', '-crf', '8', '-pix_fmt', 'yuv420p', '-an', str(out)])


def build(clip, uhd, field, out_dir):
    master, original, start, end, w, h = CLIPS[clip]
    full = end - start
    scale = f'scale={w}:{h}:flags=lanczos,setsar=1'
    with tempfile.TemporaryDirectory() as td:
        t = Path(td)
        la = label(td, 'a', f'А: як зараз, {full:.1f} с, 30 fps'.replace('.', ','))
        lb = label(td, 'b', f'Б: {LOOP_B:.0f} с, плавний стик, 25 fps')
        lo = label(td, 'o', 'Оригінал без SR, 720p')
        ls = label(td, 's', '← стик циклу')
        src = str(uhd / f'{master}.mp4')
        # А: повний цикл + перші AFTER с ще раз — стик видно.
        a = t / 'a.mp4'
        lossless(['-i', src, '-i', src, '-filter_complex',
                  f'[0:v]{scale},fps=30[x];[1:v]{scale},fps=30,trim=0:{AFTER},setpts=PTS-STARTPTS[y];[x][y]concat=n=2:v=1,'
                  f"{text(la, 24)},{text(ls, 84, f'between(t,{full - 0.6},{full + 0.8})')}"], a)
        # Б: LOOP_B с, останні FADE с джерела (LOOP_B..LOOP_B+FADE) перетікають у перші FADE с; 25 fps.
        b_loop = t / 'b_loop.mp4'
        lossless(['-i', src, '-filter_complex',
                  f'[0:v]{scale},trim=0:{LOOP_B + FADE},setpts=PTS-STARTPTS,split=3[s1][s2][s3];'
                  f'[s1]trim={LOOP_B}:{LOOP_B + FADE},setpts=PTS-STARTPTS[tail];[s2]trim=0:{FADE},setpts=PTS-STARTPTS[head];'
                  f'[s3]trim={FADE}:{LOOP_B},setpts=PTS-STARTPTS[rest];'
                  f'[tail][head]xfade=transition=fade:duration={FADE}:offset=0[seam];[seam][rest]concat=n=2:v=1,fps=25'], b_loop)
        b = t / 'b.mp4'
        lossless(['-i', str(b_loop), '-i', str(b_loop), '-filter_complex',
                  f'[1:v]trim=0:{AFTER},setpts=PTS-STARTPTS[y];[0:v][y]concat=n=2:v=1,fps=30,'
                  f"{text(lb, 24)},{text(ls, 84, f'between(t,{LOOP_B - 0.6},{LOOP_B + 0.8})')}"], b)
        o = t / 'o.mp4'
        lossless(['-ss', str(start), '-t', str(ORIG_S), '-i', str(field / original), '-vf', f'{scale},fps=30,{text(lo, 24)}'], o)
        lst = t / 'list.txt'
        lst.write_text(''.join(f"file '{p}'\n" for p in (a, b, o)))
        out = out_dir / f'preview-{clip}.mp4'
        dur = (full + AFTER) + (LOOP_B + AFTER) + ORIG_S
        kbps = int(MAX_BYTES * 8 * 0.92 / dur / 1000)
        base = FF + ['-f', 'concat', '-safe', '0', '-i', str(lst), '-c:v', 'libx264', '-preset', 'slow', '-b:v', f'{kbps}k',
                     '-maxrate', f'{int(kbps * 1.3)}k', '-bufsize', f'{kbps * 2}k', '-pix_fmt', 'yuv420p', '-profile:v', 'high',
                     '-passlogfile', str(t / 'p')]
        run(base + ['-pass', '1', '-an', '-f', 'null', '/dev/null'])
        run(base + ['-pass', '2', '-movflags', '+faststart', '-an', str(out)])
        size = out.stat().st_size
        if size > MAX_BYTES:
            sys.exit(f'{out.name}: {size} Б > {MAX_BYTES} — понад ліміт перегляду')
        print(f'{out.name}: {size / 1e6:.1f} МБ, {dur:.1f} с, {kbps} кбіт/с')


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    a.add_argument('--uhd', type=Path, required=True)
    a.add_argument('--field', type=Path, required=True)
    a.add_argument('--out', type=Path, required=True)
    o = a.parse_args(argv)
    o.out.mkdir(parents=True, exist_ok=True)
    for clip in CLIPS:
        build(clip, o.uhd, o.field, o.out)
    return 0


if __name__ == '__main__':
    sys.exit(main())
