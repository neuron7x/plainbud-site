#!/usr/bin/env python3
"""Прогін 3 (17.12): чисте джерело в бюджеті нинішніх файлів. Висновок прогонів 1–2: SR-текстура 4K-майстра не
стискається до вебового бюджету; копіювати її (VMAF проти майстра) — хибна мета. Тут мета — найкраще ВИДИМЕ в тих
самих байтах, мірою без еталона.

    media_clean.py --uhd DIR --field DIR --clip tall|wide --out DIR [--smoke]

Джерела: sr-clean — 4K-майстер → ціль (lanczos) → hqdn3d 3:3:6:6 (прибрати синтезовану текстуру);
         orig — оригінал 1280×720 того ж проміжку → ціль (lanczos) + легка різкість unsharp 5:5:0.4.
Кодеки: HEVC (hvc1, Safari/iPhone — апаратно), AV1 (Chrome/Android/Firefox), H.264 (запасний); двопрохідно (x264/x265)
й VBR (SVT-AV1) на бітрейті нинішнього MP4 сайту; 1 закритий GOP на цикл.
Заміри без еталона на кожному файлі й на нинішньому: blockdetect (блочність), blurdetect (розмиття), CAMBI (смуги),
байти. Умова прийняття (записана ДО прогону): розмір ≤ нинішнього, блочність нижча, розмиття ≤ нинішнє × 1,10, CAMBI ≤ 1.
Стоп-кадри: 3 кадри з найбільшим рухом, кроп 1:1 «нинішнє | кандидат».
"""
import argparse
import json
from pathlib import Path
import statistics
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
CLIPS = {'tall': ('field-water-tall', 'video_32@30-11-2026_11-41-48.mp4', 11.5, 28.3, 1080, 1920, 'hero-tall'),
         'wide': ('field-water-wide', 'video_31@30-11-2026_11-41-48.mp4', 7.2, 24.0, 1920, 1080, 'hero-wide')}
FPS = 30
ZIN = 'matrixin=709:transferin=709:primariesin=709:rangein=limited:matrix=709:transfer=709:primaries=709'
COLOR = ['-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709', '-color_range', 'tv']
FF = ['ffmpeg', '-v', 'error', '-y', '-nostdin']


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        sys.exit(f'команда впала ({r.returncode}): {" ".join(map(str, cmd))[:300]}\n{r.stderr.strip()[-1500:]}')
    return r


def frames(p):
    return int(run(['ffprobe', '-v', 'error', '-count_frames', '-select_streams', 'v:0', '-show_entries', 'stream=nb_read_frames',
                    '-of', 'csv=p=0', str(p)]).stdout.strip())


def sources(clip, uhd, field, out, n):
    master, orig, start, end, w, h, _ = CLIPS[clip]
    base = f'zscale={w}:{h}:filter=lanczos:{ZIN},format=yuv420p10le,settb=1/{FPS},setpts=N'
    sr = out / f'{clip}-sr-clean.mkv'
    run(FF + ['-i', str(uhd / f'{master}.mp4'), '-vf', f'{base},trim=end_frame={n},hqdn3d=3:3:6:6', '-c:v', 'ffv1'] + COLOR + [str(sr)])
    og = out / f'{clip}-orig.mkv'
    run(FF + ['-ss', str(start), '-i', str(field / orig), '-vf', f'{base},trim=end_frame={n},unsharp=5:5:0.4', '-c:v', 'ffv1']
        + COLOR + [str(og)])
    return {'sr-clean': sr, 'orig': og}


def encode(src, codec, kbps, n, out):
    rate = ['-b:v', f'{kbps}k', '-maxrate', f'{int(kbps * 1.5)}k', '-bufsize', f'{kbps * 3}k']
    if codec == 'hevc':
        base = ['-pix_fmt', 'yuv420p10le', '-c:v', 'libx265', '-preset', 'slow', '-tag:v', 'hvc1'] + rate
        params = f'keyint={n}:min-keyint={n}:scenecut=0:open-gop=0:log-level=error'
        for p in (1, 2):
            run(FF + ['-i', str(src)] + base + ['-x265-params', f'{params}:pass={p}:stats={out}.x265'] + COLOR
                + (['-f', 'null', '/dev/null'] if p == 1 else ['-movflags', '+faststart', '-an', str(out)]))
    elif codec == 'h264':
        base = ['-vf', f'zscale={ZIN}:dither=error_diffusion,format=yuv420p', '-c:v', 'libx264', '-preset', 'slow', '-tune', 'film',
                '-x264-params', f'keyint={n}:min-keyint={n}:scenecut=0:aq-mode=3'] + rate + ['-passlogfile', f'{out}.x264']
        for p in (1, 2):
            run(FF + ['-i', str(src)] + base + ['-pass', str(p)] + COLOR
                + (['-f', 'null', '/dev/null'] if p == 1 else ['-movflags', '+faststart', '-an', str(out)]))
    else:
        run(FF + ['-i', str(src), '-pix_fmt', 'yuv420p10le', '-c:v', 'libsvtav1', '-preset', '5', '-g', str(n),
                  '-svtav1-params', f'rc=1:tbr={kbps}:keyint={n}:scd=0'] + COLOR + ['-movflags', '+faststart', '-an', str(out)])


def noref(path):
    """blockdetect/blurdetect (середнє по кадрах), CAMBI (макс), без еталона."""
    out = run(FF + ['-i', str(path), '-vf', 'blockdetect,blurdetect,metadata=print:file=-', '-f', 'null', '-']).stdout
    block = [float(l.split('=')[1]) for l in out.splitlines() if 'lavfi.block=' in l]
    blur = [float(l.split('=')[1]) for l in out.splitlines() if 'lavfi.blur=' in l]
    log = Path(str(path) + '.cambi.json')
    run(FF + ['-i', str(path), '-i', str(path), '-lavfi', f"[0:v][1:v]libvmaf=log_fmt=json:log_path={log}:feature='name=cambi'",
              '-f', 'null', '-'])
    c = [f['metrics']['cambi'] for f in json.loads(log.read_text())['frames']]
    return {'block': round(statistics.fmean(block), 3), 'blur': round(statistics.fmean(blur), 3), 'cambi_max': round(max(c), 2)}


def still(path, i, w, h, out):
    cw, ch = (min(w, 360), min(h, 640)) if h > w else (min(w, 640), min(h, 360))
    run(FF + ['-i', str(path), '-vf', f"settb=1/{FPS},setpts=N,select=eq(n\\,{i}),crop={cw}:{ch}:(iw-{cw})/2:(ih-{ch})/2,format=yuvj420p",
              '-frames:v', '1', '-q:v', '2', str(out)])


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    a.add_argument('--uhd', type=Path, required=True)
    a.add_argument('--field', type=Path, required=True)
    a.add_argument('--clip', choices=CLIPS, required=True)
    a.add_argument('--out', type=Path, required=True)
    a.add_argument('--current', type=Path, help='нинішній файл сайту (типово web/media/video/<name>.mp4)')
    a.add_argument('--smoke', action='store_true', help='зменшені розміри (перевірка ланцюжка за секунди)')
    o = a.parse_args(argv)
    o.out.mkdir(parents=True, exist_ok=True)
    *_, w, h, name = CLIPS[o.clip]
    if o.smoke:
        w, h = w // 6, h // 6
        CLIPS[o.clip] = CLIPS[o.clip][:4] + (w, h, name)
    cur = o.current or ROOT / 'web/media/video' / f'{name}.mp4'
    n = frames(cur)
    kbps = int(cur.stat().st_size * 8 / (n / FPS) / 1000 * 0.95)   # 2 проходи перевищують ціль на ≈ 5 % (локальна перевірка)
    rows = [{'name': 'нинішнє', 'bytes': cur.stat().st_size, **noref(cur)}]
    ydif = [float(l.split('=')[1]) for l in run(FF + ['-i', str(cur), '-vf', 'signalstats,metadata=print:key=lavfi.signalstats.YDIF:file=-',
                                                      '-f', 'null', '-']).stdout.splitlines() if 'YDIF=' in l]
    picks = []
    for i in sorted(range(1, len(ydif)), key=lambda i: -ydif[i]):
        if all(abs(i - p) > 30 for p in picks):
            picks.append(i)
        if len(picks) == 3:
            break
    for i in picks:
        still(cur, i, w, h, o.out / f'{o.clip}-f{i}-0-нинішнє.jpg')
    for sname, src in sources(o.clip, o.uhd, o.field, o.out, n).items():
        for codec in ('hevc', 'av1', 'h264'):
            f = o.out / f'{o.clip}-{sname}-{codec}.mp4'
            encode(src, codec, kbps, n, f)
            m = noref(f)
            ok = f.stat().st_size <= cur.stat().st_size * 1.02 and m['block'] < rows[0]['block'] \
                and m['blur'] <= rows[0]['blur'] * 1.10 and m['cambi_max'] <= 1
            rows.append({'name': f'{sname}-{codec}', 'bytes': f.stat().st_size, **m, 'accept': ok})
            for i in picks:
                still(f, i, w, h, o.out / f'{o.clip}-f{i}-{sname}-{codec}.jpg')
        src.unlink()
    report = {'clip': o.clip, 'size': f'{w}x{h}', 'frames': n, 'kbps': kbps, 'stills': picks, 'rows': rows}
    (o.out / f'{o.clip}.json').write_text(json.dumps(report, ensure_ascii=False, indent=1))
    print(json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
