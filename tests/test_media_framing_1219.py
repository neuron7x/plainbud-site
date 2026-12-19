"""Кадрування медіа (власник 19.12: «відео обрізане — має бути видно всю техніку»). Аудит: «Очищення водойм», «Ліс»,
«Демонтаж» — смуга 16:9 з вертикального кадру 576×1024 (відрізано 68 %: верх стріли, ківш, гак крана). Тепер вирізка 4:3
(tools/media.py JOB43), картки «Робіт» — 4:3.

Умови спростування: (1) кадр картки «Робіт» обрізається рамкою (object-fit: cover) більше ніж на 26 % по ширині або
4 % по висоті (горизонтальні 16:9 «Земляні роботи», «Перевезення» у 4:3 — 25 % по ширині, машина в центрі; вертикальні
вирізки 4:3 — 0 %); (2) файли трьох вертикальних вирізок не 4:3; (3) повернулись декоративні номери «01 / 06», «01»–«05»."""
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CROP = r"""() => [...document.querySelectorAll('#jobs .job figure')].map(f => {
  const m = f.querySelector('img'), r = f.getBoundingClientRect(), nw = m.naturalWidth, nh = m.naturalHeight;
  const sc = Math.max(r.width / nw, r.height / nh);
  return {src: m.getAttribute('src').split('/').pop().split('?')[0], x: 1 - r.width / (nw * sc), y: 1 - r.height / (nh * sc)};
})"""


def test_vertical_source_clips_are_cut_4_by_3():
    for n in ('job-voda', 'job-lis', 'job-demont'):
        wh = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height', '-of', 'csv=p=0',
                             str(ROOT / 'web' / 'media' / 'video' / f'{n}.mp4')], capture_output=True, text=True).stdout.strip()
        w, h = map(int, wh.split(','))
        assert abs(w / h - 4 / 3) < 0.01, (n, w, h)


def test_job_cards_show_the_whole_machine_frame(page_factory):
    for w, h, mob in ((390, 844, True), (1440, 900, False)):
        pg = page_factory(w=w, h=h, mobile=mob, reduced=True)
        pg.evaluate("document.querySelector('#jobs').scrollIntoView()")
        for _ in range(40):
            if pg.evaluate("[...document.querySelectorAll('#jobs .job figure img')].every(i => i.complete && i.naturalWidth)"):
                break
            pg.wait_for_timeout(100)
        got = pg.evaluate(CROP)
        assert len(got) == 5, got
        bad = [g for g in got if g['x'] > .26 or g['y'] > .04]
        assert bad == [], (w, bad)
        vert = {g['src']: round(g['x'], 3) for g in got if g['src'] in ('job-voda.webp', 'job-lis.webp', 'job-demont.webp')}
        assert vert and max(vert.values()) < .02, (w, vert)


def test_no_decorative_ordinal_numbers_remain(page_factory):
    pg = page_factory(w=1440, h=900, mobile=False, reduced=True)
    got = pg.evaluate("""() => ({job: document.querySelectorAll('.job__n').length, cine: document.querySelectorAll('.cine__n').length,
      rail: [...document.querySelectorAll('.track__stops a')].map(a => getComputedStyle(a, '::after').content).filter(c => /\\d/.test(c))})""")
    assert got == {'job': 0, 'cine': 0, 'rail': []}, got


def test_catalog_photo_frames_match_the_4_by_3_photos(page_factory):
    """Аудит 19.12: на телефоні рамка 16:9 (рейка) і 16:10 (≤559 px) зрізала 25 % / 17 % висоти всіх 32 фото парку (4:3).
    Спростування: будь-яке фото парку не 4:3, або рамка картки парку на 390/560/1440 відхиляється від 4:3 більше ніж на 1 %."""
    from PIL import Image
    for f in sorted((ROOT / 'web' / 'media' / 'park').glob('*.webp')):
        w, h = Image.open(f).size
        assert abs(w / h - 4 / 3) < 0.01, (f.name, w, h)
    for w, h, mob in ((390, 844, True), (560, 900, True), (1440, 900, False)):
        pg = page_factory(w=w, h=h, mobile=mob, reduced=True)
        ratios = pg.evaluate("[...document.querySelectorAll('#park .unit figure')].map(f => {const r = f.getBoundingClientRect(); return r.width / r.height})")
        assert ratios and all(abs(r / (4 / 3) - 1) < .01 for r in ratios), (w, sorted(set(round(r, 3) for r in ratios)))
