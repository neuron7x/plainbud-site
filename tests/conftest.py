"""Фікстури: ізольований сервер (власна БД, високі ліміти) + браузер Playwright."""
import os, re, socket, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path
import pytest
from playwright.sync_api import sync_playwright
from portown import owns_port

ROOT = Path(__file__).resolve().parent.parent


def _free_port():
    s = socket.socket(); s.bind(('127.0.0.1', 0)); p = s.getsockname()[1]; s.close(); return p


# Що тести задають самі, хоч би що було в оточенні машини: файла .env немає, рушій карти — порт, де ніхто не слухає
# (типовий 4181 на хості займе справжній Valhalla), git без конфігу користувача й системи (підпис комітів, гаки, шаблони).
PINNED = {'PBT_ENV_FILE': os.devnull, 'GEO_ENGINE_URL': 'http://127.0.0.1:9', 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1'}


def server_env_names():
    """Усі змінні оточення, які читає сервер: ENV('X') і os.environ.get('X') у server/*.py. Список береться з коду,
    тож нова змінна сервера потрапляє під ізоляцію сама (інші форми читання забороняє tests/test_ambient_isolation.py)."""
    names = set()
    for source in sorted((ROOT / 'server').glob('*.py')):
        names.update(re.findall(r"(?:\bENV|\bos\.environ\.get)\(\s*'([A-Z][A-Z0-9_]*)'", source.read_text(encoding='utf-8')))
    return names


def isolate(environ):
    """Прибрати з оточення все, що читає сервер, і поставити PINNED. Сервери тестів успадковують os.environ, тож без
    цього ключ ANTHROPIC_API_KEY із оболонки вів тест у справжній API, ALLOWED_ORIGINS чи RATE_* міняли вердикти, а
    заданий іззовні PBT_DATA_DIR спрямовував журнал і сіль тестів у стан живого сайту (аудит 12.12).
    Стан сервера (журнал, сіль IP) — у власному тимчасовому каталозі сесії, не в репозиторному data/."""
    for name in server_env_names():
        environ.pop(name, None)
    for name in [k for k in environ if k.startswith('GIT_CONFIG')]:           # і конфіг git з оточення: GIT_CONFIG_COUNT/KEY_n/VALUE_n, _PARAMETERS
        environ.pop(name)
    environ.update(PINNED)
    environ['PBT_DATA_DIR'] = tempfile.mkdtemp(prefix='pbt-test-data-')


def pytest_configure(config):
    isolate(os.environ)


def pytest_collection_modifyitems(config, items):
    """Лабораторні виміри (функція з атрибутом LAB = True) — лише наодинці: `make perf` (PBT_LAB=1) бере тільки їх,
    паралельний прогін їх виключає — сусідні браузери крадуть ЦП (INP 104 мс наодинці проти 216–336 мс у -n 4).
    Атрибут, а не мітка чи префікс: стара база (red_on_base) не знає нової мітки й падала б на зборі."""
    lab = lambda i: getattr(getattr(i, 'function', None), 'LAB', False)
    if os.environ.get('PBT_LAB') == '1':
        keep = [i for i in items if lab(i)]
    elif getattr(config.option, 'numprocesses', None) or os.environ.get('PYTEST_XDIST_WORKER'):
        keep = [i for i in items if not lab(i)]
    else:
        return
    gone = [i for i in items if i not in keep]
    if gone:
        config.hook.pytest_deselected(items=gone)
        items[:] = keep


@pytest.fixture(scope='session')
def server(tmp_path_factory):
    port = _free_port()
    db = tmp_path_factory.mktemp('db') / 'leads.db'
    data_dir = tmp_path_factory.mktemp('data')        # журнал і сіль тестового сервера — не в репозиторний data/
    env = {**os.environ, 'PORT': str(port), 'HOST': '127.0.0.1', 'LEAD_DB': str(db), 'PBT_DATA_DIR': str(data_dir),
           'RATE_ANY_10MIN': '10000', 'RATE_LEAD_10MIN': '10000', 'RATE_LEAD_DAY': '10000',
           'TELEGRAM_BOT_TOKEN': '', 'LEAD_WEBHOOK_URL': '', 'TRUST_PROXY': '1'}   # як у розгортанні (ops/systemd)
    proc = subprocess.Popen([sys.executable, str(ROOT / 'server' / 'app.py')], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f'http://127.0.0.1:{port}'
    for _ in range(100):
        try:
            with urllib.request.urlopen(base + '/api/health', timeout=.5) as r:
                r.read()                                 # до EOF (Т6)
            if owns_port(proc.pid, port):                # відповів наш процес, не сусід на тому самому порту (Т7)
                break
        except Exception:
            pass
        if proc.poll() is not None:
            raise RuntimeError(f'тестовий сервер не стартував (rc={proc.returncode}): порт {port} зайнято?')
        time.sleep(.1)
    else:
        proc.kill(); proc.wait(5)
        raise RuntimeError(f'тестовий сервер не відповів із власного порту {port} за 10 с')
    yield {'base': base, 'db': db, 'data': data_dir}
    proc.terminate(); proc.wait(5)


@pytest.fixture(scope='session')
def pw():
    with sync_playwright() as p:
        yield p


@pytest.fixture(scope='session')
def browser(pw):
    b = pw.chromium.launch()
    yield b
    b.close()


@pytest.fixture
def page_factory(browser, server):
    ctxs = []

    def make(w=1440, h=900, mobile=False, reduced=False, path='/', bypass_csp=False, dpr=None, cores=8, init_script=None):
        c = browser.new_context(viewport={'width': w, 'height': h}, is_mobile=mobile, has_touch=mobile, bypass_csp=bypass_csp,
                                device_scale_factor=dpr or (2 if mobile else 1), reduced_motion='reduce' if reduced else 'no-preference')
        # CI runners commonly expose 2 vCPUs; video E2E requires an explicit
        # full-capability browser. Dedicated media-policy tests cover 2 cores
        # and Save-Data separately instead of weakening the production fallback.
        c.add_init_script(
            "Object.defineProperty(navigator, 'hardwareConcurrency', "
            "{configurable: true, value: %d});" % cores
        )
        if init_script is not None:
            c.add_init_script(init_script)
        ctxs.append(c)
        pg = c.new_page()
        pg.errors = []
        pg.on('pageerror', lambda e: pg.errors.append(f'pageerror: {e}'))
        pg.on('console', lambda m: pg.errors.append(f'console: {m.text}') if m.type == 'error' else None)
        pg.on('response', lambda r: pg.errors.append(f'{r.status} {r.url}') if r.status >= 400 and '/api/lead' not in r.url else None)
        pg.on('requestfailed', lambda r: pg.errors.append(f'failed {r.url}') if 'media/video' not in r.url and 'media/cine' not in r.url else None)   # скасоване завантаження петлі при зміні кадру — норма
        pg.goto(server['base'] + path, wait_until='networkidle')
        pg.wait_for_timeout(600)
        return pg
    yield make
    for c in ctxs:
        c.close()


def inject_css(page, css):
    """Тестовий CSS без вбудованого <style>: CSP сайту — style-src 'self' без 'unsafe-inline', тож add_style_tag блокується.
    Сконструйована таблиця (CSSOM, adoptedStyleSheets) під style-src не підпадає і стає після таблиць документа —
    перекриття те саме, що в доданого в кінець <style>."""
    page.evaluate("""css => { const s = new CSSStyleSheet(); s.replaceSync(css);
        document.adoptedStyleSheets = [...document.adoptedStyleSheets, s]; }""", css)


def use_theme(page, theme):
    """Тема сторінки без публічного перемикача (рішення власника 02.12.2026: «Сталь/Графіт» прибрано з шапки й меню).
    Службовий ключ 'pbt-theme-preview' → передмалювальний скрипт до CSS (той самий шлях без мерехтіння). Старий публічний
    ключ 'pbt-theme' скрипт ігнорує й видаляє, тож відвідувач, що колись обрав «Графіт», не застрягає в ньому. Якщо тема вже така — сторінку не перезавантажуємо (стан тесту не губиться)."""
    assert theme in ('sky', 'precision'), theme
    page.evaluate("t => { try { localStorage.setItem('pbt-theme-preview', t); } catch (_) {} }", theme)
    if page.evaluate("document.documentElement.dataset.theme") != theme:
        page.reload(wait_until='networkidle')
        page.wait_for_timeout(600)
    assert page.evaluate("document.documentElement.dataset.theme") == theme, theme
