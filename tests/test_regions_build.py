"""Сторінки областей (tools/regions_build.py): людина шукає «екскаватор Харків» — сторінка саме про Харківську область,
з телефоном. Без вигаданих міст (частина громад окупована чи прифронтова) і без «від Полтави» (власник 18.12)."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / 'tools' / 'regions_build.py'


def _tree(tmp_path):
    assert TOOL.is_file(), 'немає генератора сторінок областей'
    tree = tmp_path / 'tree'
    for rel in ('tools/regions_build.py', 'tools/contacts_build.py', 'tools/asset_version.py', 'data/regions.json',
                'config/business.json', 'data/catalog.json'):
        (tree / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / rel, tree / rel)
    shutil.copytree(ROOT / 'web', tree / 'web')
    return tree


def _run(tree, *args):
    return subprocess.run([sys.executable, '-s', 'tools/regions_build.py', *args], cwd=tree, capture_output=True, text=True)


def _edit(tree, rel, change):
    path = tree / rel
    data = json.loads(path.read_text(encoding='utf-8'))
    change(data)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')


def test_the_committed_pages_equal_the_generator_output():
    assert TOOL.is_file(), 'немає генератора сторінок областей'
    run = subprocess.run([sys.executable, str(TOOL), '--check'], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr


def test_every_region_of_the_business_has_an_honest_page_with_the_phone():
    assert (ROOT / 'data/regions.json').is_file(), 'немає переліку областей data/regions.json'
    business = json.loads((ROOT / 'config/business.json').read_text(encoding='utf-8'))
    data = json.loads((ROOT / 'data/regions.json').read_text(encoding='utf-8'))
    assert [r['oblast'] for r in data['regions']] == business['regions']
    phone = business['contacts']['phone']
    for r in data['regions']:
        page = ROOT / 'web' / 'oblast' / r['slug'] / 'index.html'
        assert page.is_file(), r['slug']
        html = page.read_text(encoding='utf-8')
        assert f'<h1>Оренда спецтехніки з оператором у {r["oblast"][:-1]}ій області</h1>' in html
        assert f'href="tel:{phone}"' in html and 'з ПДВ' in html
        assert f'Працюємо в {r["oblast"][:-1]}ій області' in html and 'по всій' not in html   # частина громад окупована
        assert ('noindex' in html) == (not r.get('works'))                        # без власного змісту — не в пошук
        assert 'км' not in re.sub(r'<[^>]+>', ' ', html) and 'від Полтави' not in html   # власник 18.12: не «доставка з Полтави»
    hub = (ROOT / 'web' / 'oblast' / 'index.html').read_text(encoding='utf-8')
    assert all(f'href="/oblast/{r["slug"]}/"' in hub for r in data['regions'])
    assert '<a href="oblast/">Області роботи</a>' in (ROOT / 'web' / 'index.html').read_text(encoding='utf-8')


def test_a_region_list_that_disagrees_with_the_business_fails_closed(tmp_path):
    tree = _tree(tmp_path)
    _edit(tree, 'config/business.json', lambda d: d['regions'].append('Одеська'))
    run = _run(tree, '--check')
    assert run.returncode == 1 and 'config/business.json' in run.stderr
    tree2 = _tree(tmp_path / 'b')
    _edit(tree2, 'data/regions.json', lambda d: d['regions'][3].update(slug='Kharkiv/../x'))      # slug лише [a-z]
    assert _run(tree2, '--check').returncode == 1


def test_a_domain_gives_each_region_page_its_canonical_and_the_sitemap_lists_them(tmp_path):
    tree = _tree(tmp_path)
    _edit(tree, 'config/business.json', lambda d: d.update(url='https://plainbud.example'))
    _edit(tree, 'data/regions.json', lambda d: d['regions'][3].update(works=['Очищення ставка амфібією, 2026']))
    assert _run(tree, '--check').returncode == 1                      # сторінки відстали від нового домену — помилка
    assert _run(tree, '--write').returncode == 0 and _run(tree, '--check').returncode == 0
    html = (tree / 'web/oblast/kharkivska/index.html').read_text(encoding='utf-8')
    assert re.findall(r'<link rel="canonical" href="([^"]+)">', html) == ['https://plainbud.example/oblast/kharkivska/']
    run = subprocess.run([sys.executable, '-s', 'tools/contacts_build.py', '--write'], cwd=tree, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    locs = re.findall(r'<loc>https://plainbud\.example([^<]+)</loc>', (tree / 'web/sitemap.xml').read_text(encoding='utf-8'))
    assert [x for x in locs if x.startswith('/oblast/')] == ['/oblast/', '/oblast/kharkivska/']   # решта — noindex
    assert 'noindex' not in html and '<h2>Роботи в області</h2>' in html and 'Очищення ставка амфібією, 2026' in html
    assert 'noindex' in (tree / 'web/oblast/kyivska/index.html').read_text(encoding='utf-8')


def test_a_region_page_is_served_and_wcag22aa_clean(page_factory):
    pg = page_factory(path='/oblast/kharkivska/', bypass_csp=True)
    assert pg.title().startswith('Оренда спецтехніки — Харківська область')
    pg.add_script_tag(path=str(ROOT / 'tests' / 'vendor' / 'axe.min.js'))
    res = pg.evaluate('axe.run(document, {runOnly: {type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]}})')
    bad = [(v['id'], v['impact'], [n['target'] for n in v['nodes']][:3]) for v in res['violations']]
    assert not bad, bad


def test_a_work_that_is_not_a_real_sentence_fails_closed(tmp_path):
    tree = _tree(tmp_path)
    _edit(tree, 'data/regions.json', lambda d: d['regions'][0].update(works=['так']))
    run = _run(tree, '--check')
    assert run.returncode == 1 and 'works' in run.stderr


def test_a_removed_region_leaves_no_page_and_no_empty_directory(tmp_path):
    """Директор 18.12 прибрав три області: сторінка й тека зникають (порожня тека дала б лістинг каталогу на сервері)."""
    tree = _tree(tmp_path)
    assert _run(tree, '--write').returncode == 0
    keep = json.loads((tree / 'data/regions.json').read_text(encoding='utf-8'))['regions']
    gone = keep[-1]['slug']
    _edit(tree, 'data/regions.json', lambda d: d.update(regions=d['regions'][:-1]))
    _edit(tree, 'config/business.json', lambda d: d.update(regions=d['regions'][:-1]))
    assert _run(tree, '--write').returncode == 0 and _run(tree, '--check').returncode == 0
    assert not (tree / 'web' / 'oblast' / gone).exists()
