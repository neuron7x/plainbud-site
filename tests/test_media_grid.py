"""Сітка кодування відео (tools/media_grid.py, media_grid_report.py; workflow media): ті самі фрагменти, що на сайті,
ціль PI у звіті, і жоден майстер/ключ не потрапляє в артефакт чи журнал."""
import importlib.util
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent.parent


def _load(rel):
    path = ROOT / rel
    assert path.is_file(), f'{rel} відсутній'
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return mod


def test_grid_clips_are_exactly_the_site_fragments_of_the_restored_masters():
    grid, media = _load('tools/media_grid.py'), _load('tools/media.py')
    for clip, (master, original, start, end, sizes) in grid.CLIPS.items():
        assert media.FIELD_SOURCES[master][0] == original
        parts = media.BUILDS[sizes[0][2]][0]
        assert parts == [(master, start, end, parts[0][3])], clip       # той самий майстер і проміжок, що в media.py
        for w, h, current in sizes:
            if current:
                assert media.BUILDS[current][1] == f'{w}:{h}', (clip, current)


def test_report_marks_the_cheapest_candidate_that_meets_the_owner_target():
    rep = _load('tools/media_grid_report.py')
    rows = [{'name': 'x264-16', 'vmaf_mean': 97.1, 'vmaf_p1': 93.0, 'vmaf_min': 90.1, 'ssim_mean': .99, 'mbps': 9.0, 'bytes': 19e6},
            {'name': 'x264-19', 'vmaf_mean': 95.4, 'vmaf_p1': 91.0, 'vmaf_min': 88.0, 'ssim_mean': .98, 'mbps': 6.0, 'bytes': 12e6},
            {'name': 'x264-22', 'vmaf_mean': 93.9, 'vmaf_p1': 86.0, 'vmaf_min': 80.0, 'ssim_mean': .97, 'mbps': 4.0, 'bytes': 8e6},
            {'name': 'av1-34', 'vmaf_mean': 96.0, 'vmaf_p1': 89.9, 'vmaf_min': 85.0, 'ssim_mean': .98, 'mbps': 2.0, 'bytes': 4e6}]
    assert rep.best(rows, 'x264')['name'] == 'x264-19'
    assert rep.best(rows, 'av1') is None                                  # p1 89,9 < 90 — ціль не досягнута
    banded = [{**rows[1], 'name': 'x264-19', 'cambi_max': 4.2}]
    assert rep.best(banded, 'x264') is None                               # смуги CAMBI > 3 — ціль не досягнута
    md = rep.render([{'clip': 'hero-wide', 'sizes': [{'size': '1920x1080', 'frames': 504, 'stills': [1, 2, 3], 'rows': rows}]}], '1', 'URL')
    assert '| x264-19 ✓ |' in md and '| x264-22 |' in md and 'av1 → не досягнуто' in md


def test_workflow_keeps_key_and_masters_out_of_logs_and_artifacts():
    path = ROOT / '.github/workflows/media.yml'
    assert path.is_file(), 'workflow media відсутній'
    wf = path.read_text(encoding='utf-8')
    assert 'workflow_dispatch' in wf and 'pull_request' not in wf and 'push:' not in wf      # лише ручний запуск
    assert re.search(r'sha256sum -c', wf) and 'FFMPEG_SHA256: cf32b67a' in wf and 'ARCHIVE_SHA256: 01dbd5fa' in wf
    assert 'echo "$MEDIA_KEY"' not in wf and 'rm -f /tmp/m/.k /tmp/masters-1.tar.gpg' in wf and 'rm -rf /tmp/m' in wf
    assert "-name '*.mp4' -o -name '*.mkv' -o -name '*.webm'" in wf and 'path: /tmp/out' in wf
    assert 'gh pr merge' not in wf                                        # звіт — без автозлиття, рішення за PI


def test_grid_measures_banding_neg_and_keyframe_pulse():
    src = (ROOT / 'tools/media_grid.py').read_text(encoding='utf-8')
    for needle in ('vmaf_v0.6.1neg', 'name=cambi', 'def temporal(', "'gop_ratio_min'", "'seam_ratio'"):
        assert needle in src, needle


def test_failed_stills_are_reported_not_silent_and_actions_does_not_open_prs():
    rep = _load('tools/media_grid_report.py')
    md = rep.render([{'clip': 'job-trans', 'sizes': [{'size': '1280x720', 'frames': 180, 'stills': [10], 'stills_missing': ['f10-еталон'],
                                                       'rows': []}]}], '1', 'URL')
    assert 'стоп-кадрів не вийшло: f10-еталон' in md
    wf = (ROOT / '.github/workflows/media.yml').read_text(encoding='utf-8')
    assert 'gh pr create' not in wf                     # репозиторій забороняє Actions відкривати PR — не послаблюємо
    src = (ROOT / 'tools/media_grid.py').read_text(encoding='utf-8')
    assert 'format=yuvj420p' in src and 'stills_missing' in src


def test_vmaf_pairs_frames_by_index_not_by_container_timestamps():
    src = (ROOT / 'tools/media_grid.py').read_text(encoding='utf-8')
    assert src.count('settb=1/30,setpts=N') == 2 and 'setpts=PTS-STARTPTS[d]' not in src
    assert "'-fps_mode', 'passthrough'" in src


def test_original_720_still_is_scaled_to_target_and_alignment_gated():
    src = (ROOT / 'tools/media_grid.py').read_text(encoding='utf-8')
    assert "f'scale={w}:{h}:flags=lanczos'" in src and 'ALIGN_MIN = 0.7' in src and 'img_ssim(shot, ref_shot) < ALIGN_MIN' in src
    assert 'if w <= 1280 and h <= 1280' not in src        # оригінал — для кожної роздільності, у координатах цілі


def test_owner_preview_shows_both_loop_variants_with_the_seam_and_stays_phone_sized():
    pv = _load('tools/media_preview.py')
    assert pv.MAX_BYTES == 15_000_000 and pv.LOOP_B <= 10 and pv.AFTER > 0 and set(pv.CLIPS) == {'wide', 'tall'}
    src = (ROOT / 'tools/media_preview.py').read_text(encoding='utf-8')
    for needle in ('А: як зараз', 'плавний стик, 25 fps', 'Оригінал без SR', '← стик циклу', "'+faststart'", "'yuv420p'"):
        assert needle in src, needle
    wf = (ROOT / '.github/workflows/media.yml').read_text(encoding='utf-8')
    assert 'if: inputs.preview' in wf and "if: ${{ !inputs.preview && !inputs.final }}" in wf


def test_final_gates_follow_the_owner_order_and_color_difference_is_ciede2000():
    fin = _load('tools/media_final.py')
    # Sharma, Wu, Dalal (2005), табл. 1, пари 1 і 3
    assert round(fin.de2000((50, 2.6772, -79.7751), (50, 0, -82.7485)), 4) == 2.0425
    assert round(fin.de2000((50, -1.3802, -84.2814), (50, 0, -82.7485)), 4) == 1.0
    assert (fin.TARGET_NEG, fin.TARGET_P1, fin.DIP, fin.TARGET_CAMBI, fin.MOBILE_BUDGET) == (93.0, 88.0, 3.0, 3.0, 7_100_000)
    assert fin.FADE_S <= 0.5 and fin.FPS == 30
    assert fin.passes({'neg_mean': 94, 'neg_p1': 89, 'neg_min': 91.5, 'cambi_max': 2.9})
    for bad in ({'neg_p1': 87.9}, {'neg_min': 90.9}, {'cambi_max': 3.1}, {'neg_mean': 92.9}):
        assert not fin.passes({**{'neg_mean': 94, 'neg_p1': 89, 'neg_min': 91.5, 'cambi_max': 2.9}, **bad}), bad
    src = (ROOT / 'tools/media_final.py').read_text(encoding='utf-8')
    for gate in ("'1_стик'", "'2_без_пульсації'", "'3_якість'", "'4_колір'", "'5_рух'", "'6_доставка'", 'keyint=', 'scenecut=0', "'hvc1'"):
        assert gate in src, gate
    wf = (ROOT / '.github/workflows/media.yml').read_text(encoding='utf-8')
    assert 'if: inputs.final' in wf and '--smoke' in wf and wf.index('--smoke') < wf.index('--out /tmp/final')   # smoke — перед прогоном
    assert "vmaf_v0.6.1neg\\\\:name=neg" in src                           # одне екранування, як у media_grid (не \\\\\\\\:)
