"""Політика економії трафіку й пріоритетів завантаження шрифтів."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_preload_covers_only_the_public_theme_first_screen_fonts():
    """Аудит 2 (D8): публічна тема одна («Сталь») — вона вантажить лише Onest і IBM Plex Mono. Preload IBM Plex Sans 400
    (29,5 КБ) і Tektur ×2 (20,8 КБ) для колишнього перемикання тем був марним, а #themeFontPreload з порожнім href давав
    попередження консолі. Лишаються підмножини Onest першого екрана; регресія CI run 46889935859 (Onest 700/800-latin
    без preload → відкладений зсув 0.00688) теж покрита."""
    import re
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    faces = (ROOT / "web" / "css" / "fonts.css").read_text(encoding="utf-8")
    fonts = re.findall(r'<link rel="preload" href="fonts/([^"?]+)(?:\?v=[0-9a-f]{12})?" as="font"', html)
    # 11.12.2026 «Суцільна типографіка» (PR 130): --st-face = Onest, заголовки першого екрана (h1, .hero__stats b) — Onest 800;
    # Tektur прибрано з preload першого екрана, 800-cyrillic додано, щоб LCP (h1) не перемальовувався після пізнього шрифту
    assert fonts == ["Onest-400-cyrillic.woff2", "Onest-700-cyrillic.woff2", "Onest-800-cyrillic.woff2"], fonts
    assert "--st-face:'Onest'" in (ROOT / "web" / "css" / "site.css").read_text(encoding="utf-8")   # preload і шрифт заголовка не розходяться
    for subset in fonts:
        assert html.index(f'href="fonts/{subset}') < html.index('rel="stylesheet"'), subset
        assert (ROOT / "web" / "fonts" / subset).is_file() and subset in faces, subset
    assert 'themeFontPreload' not in html and 'themeFontPreload' not in (ROOT / "web" / "js" / "site.js").read_text(encoding="utf-8")
    assert not re.search(r'<link[^>]*rel="preload"(?![^>]*href=)[^>]*>', html), 'preload без href'
    for variant in ("IBMPlexSans-400-cyrillic.woff2", "Tektur-var-cyrillic.woff2"):
        assert variant in faces and (ROOT / "web" / "fonts" / variant).is_file()      # «Графіт» і лого живі, лише без preload
    # 13.12 (аудит фронтенду, Ф4б): IBM Plex Sans 400/500/600 — один змінний файл; вага 600 — з того самого файла діапазоном
    assert re.search(r"font-family:'IBM Plex Sans';font-style:normal;font-weight:400 600;[^}]*IBMPlexSans-400-cyrillic\.woff2", faces)


def test_save_data_does_not_fetch_autoplay_videos(browser, server):
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    try:
        pg = ctx.new_page()
        pg.add_init_script("""Object.defineProperty(navigator, 'connection', {
          configurable: true, value: {saveData: true, effectiveType: '4g'}
        })""")
        pg.goto(server["base"] + "/", wait_until="networkidle")
        pg.wait_for_timeout(1250)
        assert pg.evaluate("document.documentElement.dataset.quality") == "reduced"
        assert pg.evaluate("document.getElementById('heroVideo').currentSrc") == ""
        assert pg.evaluate("document.getElementById('logoAnim').currentSrc") == ""
        assert pg.evaluate("!document.querySelector('#masshtab').classList.contains('is-pinned')")
        assert pg.locator("#cine figure img").count() == 6
        pg.evaluate("document.getElementById('jobs').scrollIntoView({behavior: 'instant'})")
        pg.wait_for_timeout(700)
        assert pg.evaluate("[...document.querySelectorAll('#jobs video')].every(v => !v.currentSrc)")
        pg.evaluate("document.getElementById('reel').scrollIntoView({behavior: 'instant'})")
        pg.wait_for_timeout(700)
        assert pg.evaluate("[...document.querySelectorAll('#reel video')].every(v => !v.currentSrc)")
        assert pg.locator("#park .unit").count() == 32
    finally:
        ctx.close()


def test_two_logical_cores_use_posters_and_never_fetch_autoplay_media(browser, server):
    """Low-core profile is a real production budget, not a CI inconvenience."""
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    try:
        page = ctx.new_page()
        requests = []
        page.on("request", lambda req: requests.append(req.url) if req.resource_type == "media" else None)
        page.add_init_script("""Object.defineProperty(navigator, 'hardwareConcurrency', {
          configurable: true, value: 2
        });""")
        page.goto(server["base"] + "/", wait_until="networkidle")
        page.wait_for_timeout(1250)
        assert page.evaluate("document.documentElement.dataset.quality") == "reduced"
        assert page.evaluate("!document.getElementById('heroVideo').currentSrc")
        assert page.evaluate("!document.getElementById('logoAnim').currentSrc")
        assert page.evaluate("!document.getElementById('masshtab').classList.contains('is-pinned')")
        assert not requests, requests
        assert page.locator("#park .unit").count() == 32
        assert page.locator("#cine .cine__ch").count() == 6
    finally:
        ctx.close()


def test_hero_video_starts_after_lcp_without_waiting_for_the_load_event(browser, server):
    """Виміряно 12.12 (лабораторний мобільний профіль у CI): LCP 1,3–1,4 с, а перший кадр відео героя — 4,2–4,8 с:
    кліп чекав подію load, яку тримає будь-який повільний ресурс сторінки. Тепер — одразу після LCP у найближчий простій.
    Тут подія load штучно не настає (зображення лого першого екрана не віддається), а кліп мусить почати вантажитись."""
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    held = []
    try:
        pg = ctx.new_page()
        pg.route("**/media/logo/plainbud-logo.webp*", lambda route: held.append(route))   # відповідь не прийде, доки не відпустимо
        pg.goto(server["base"] + "/", wait_until="domcontentloaded")
        started = False
        for _ in range(50):                                                    # до 10 с; стан, а не годинник
            state = pg.evaluate("[document.readyState, document.getElementById('heroVideo').dataset.ready || '']")
            if state[1] == '1':
                started = True
                break
            pg.wait_for_timeout(200)
        assert held, "зображення лого не запитувалось — умова тесту не створена"
        assert started and state[0] != "complete", state                       # кліп під'єднано, а load ще не настав
    finally:
        for route in held:
            try:
                route.abort()
            except Exception:  # noqa: BLE001 — сторінка вже закрита
                pass
        ctx.close()
