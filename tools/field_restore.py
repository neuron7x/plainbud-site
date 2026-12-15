#!/usr/bin/env python3
"""Відновлення всіх кадрів польових фрагментів ПЛЕЙНБУД на CUDA."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile

import numpy as np
import torch
from torch.nn import functional as F

from media import BUILDS, FIELD_COLOR, FIELD_SOURCES, digest, loop_parts
from sr import WEIGHTS, load

WEAK_WEIGHT = 0.38
PREFILTER = ('colorspace=all=bt709:range=tv:format=yuv420p,'
             'hqdn3d=0.47:0.57:1.55:1.65,scale=in_color_matrix=bt709:out_range=pc,format=rgb24')
PRESET = {'field-water-wide': 0.72, 'field-water-tall': 0.72,
          'field-earth': 0.85, 'field-trailer': 0.78}
SLOTS = ('hero-wide', 'hero-tall', 'job-zemlia', 'job-trans')
CUTS = {loop_parts(BUILDS[slot][0])[0][0]: loop_parts(BUILDS[slot][0])[0][1:3] for slot in SLOTS}   # з хвостом стику (LOOP_TAIL)
FFMPEG = ['ffmpeg', '-nostdin', '-v', 'error', '-threads', '2']


@torch.inference_mode()
def restore_frame(model, frame, width, height, strength):
    rgb = np.frombuffer(frame, dtype=np.uint8).reshape(1, height, width, 3).copy()
    source = torch.from_numpy(rgb).to(device='cuda', dtype=torch.float16).permute(0, 3, 1, 2) / 255
    restored = F.avg_pool2d(model(source), 2).float()
    baseline = F.interpolate(source.float(), scale_factor=2, mode='bicubic', align_corners=False)
    # Обмежена різниця з джерелом зберігає контури й кольори техніки.
    output = baseline + strength * (restored - baseline).clamp(-0.13, 0.13)
    return (output.clamp(0, 1) * 255).round().byte().permute(0, 2, 3, 1).cpu().numpy().tobytes()


def restore(model, name, field_dir, out_dir):
    filename, source_sha, (width, height) = FIELD_SOURCES[name]
    source = field_dir / filename
    if digest(source) != source_sha:
        raise ValueError(f'{source}: не збігається SHA-256')
    start, end = CUTS[name]
    count = round((end - start) * 30)
    source_byte_count = width * height * 3
    strength = PRESET[name]
    target = out_dir / f'{name}.mp4'
    with tempfile.TemporaryDirectory(prefix=f'.{name}-', dir=out_dir) as staging:
        rendered = Path(staging) / target.name
        decode_cmd = FFMPEG + ['-ss', str(start), '-i', str(source), '-map', '0:v:0', '-filter_threads', '1',
                               '-vf', PREFILTER + ',fps=30', '-fps_mode', 'passthrough', '-frames:v', str(count),
                               '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-']
        encode_cmd = FFMPEG + ['-f', 'rawvideo', '-pixel_format', 'rgb24', '-video_size', f'{width*2}x{height*2}',
                               '-framerate', '30', '-i', '-', '-an', '-filter_threads', '1',
                               '-vf', 'scale=out_color_matrix=bt709:out_range=tv,format=yuv420p',
                               '-c:v', 'libx264', '-threads', '3', '-preset', 'veryfast', '-crf', '10',
                               '-movflags', '+faststart', *FIELD_COLOR, str(rendered)]
        with subprocess.Popen(decode_cmd, stdout=subprocess.PIPE) as decoder, subprocess.Popen(encode_cmd, stdin=subprocess.PIPE) as encoder:
            for index in range(count):
                frame = decoder.stdout.read(source_byte_count)
                if len(frame) != source_byte_count:
                    raise ValueError(f'{name}: декодовано {index}/{count} кадрів')
                encoder.stdin.write(restore_frame(model, frame, width, height, strength))
                if (index + 1) % 120 == 0:
                    print(f'{name}: {index + 1}/{count}', flush=True)
            encoder.stdin.close()
            encoded = encoder.wait()
            decoded = decoder.wait()
            if encoded or decoded:
                raise ValueError(f'{name}: збій FFmpeg')
        rendered.replace(target)
    return {'source': filename, 'source_sha256': source_sha, 'start': start, 'end': end, 'frames': count,
            'width': width*2, 'height': height*2, 'model_blend': strength, 'bytes': target.stat().st_size,
            'file': target.name, 'sha256': digest(target)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--field-dir', required=True, type=Path)
    parser.add_argument('--out-dir', required=True, type=Path)
    args = parser.parse_args()
    if not torch.cuda.is_available():
        parser.error('немає CUDA')
    args.out_dir.mkdir(parents=True, exist_ok=True)
    model = load(WEAK_WEIGHT).to(memory_format=torch.channels_last)
    manifest = {'weights_sha256': WEIGHTS, 'weak_weight': WEAK_WEIGHT, 'prefilter': PREFILTER, 'clips': {}}
    for name in CUTS:
        print(f'{name}: відновлення', flush=True)
        manifest['clips'][name] = restore(model, name, args.field_dir, args.out_dir)
        print(f'{name}: {manifest["clips"][name]["frames"]} кадрів готово', flush=True)
    temporary_manifest = args.out_dir / '.manifest.json'
    temporary_manifest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary_manifest.replace(args.out_dir / 'manifest.json')


if __name__ == '__main__':
    main()
