"""tools/media_publish.py: сторінка бере відео з R2 лише після того, як кожен файл за публічною адресою збігся до байта
і віддає Range; будь-яка розбіжність — config/media.json не змінюється. Сховище й мережа — підставні."""
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _mod():
    assert (ROOT / 'tools' / 'media_publish.py').is_file(), 'немає tools/media_publish.py'
    import importlib.util
    spec = importlib.util.spec_from_file_location('media_publish', ROOT / 'tools' / 'media_publish.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _tree(tmp_path, url='https://plainbud.example'):
    for d, names in (('video', ['a.mp4', 'a.webm']), ('cine', ['c.mp4'])):
        (tmp_path / 'web/media' / d).mkdir(parents=True)
        for n in names:
            (tmp_path / 'web/media' / d / n).write_bytes((d + n).encode() * 50)
    (tmp_path / 'config').mkdir()
    (tmp_path / 'config/business.json').write_text(json.dumps({'url': url}), encoding='utf-8')
    (tmp_path / 'config/media.json').write_text(json.dumps({'_doc': 'x', 'origin': None}, indent=1) + '\n', encoding='utf-8')
    return tmp_path


class Store:
    """Сховище R2 (copy) і публічна адреса (get) поверх словника; псування — за ключем."""
    def __init__(self, origin, corrupt=None, no_range=False):
        self.objects, self.origin, self.corrupt, self.no_range = {}, origin, corrupt, no_range

    def copy(self, src, dst):
        self.objects[dst.split('/', 1)[1]] = Path(src).read_bytes()

    def get(self, url, headers=None):
        key = url[len(self.origin) + 1:]
        if key not in self.objects:
            return 404, b''
        body = self.objects[key] + (b'!' if self.corrupt and key.endswith(self.corrupt) else b'')
        if headers and 'Range' in headers:
            return (200, body) if self.no_range else (206, body[:1])
        return 200, body


def test_every_file_is_verified_byte_for_byte_before_the_page_switches_to_r2(tmp_path):
    mp = _mod()
    root = _tree(tmp_path)
    store = Store('https://media.plainbud.example')
    prefix, done = mp.publish(root, 'r2:plainbud-media', store.origin, copy=store.copy, get=store.get)
    assert prefix.startswith('v/') and len(prefix) == 18
    assert sorted(done) == sorted(f'{prefix}/{k}' for k in ('video/a.mp4', 'video/a.webm', 'cine/c.mp4'))
    assert set(store.objects) == set(done)
    mp.write_config(root, store.origin, prefix[len('v/'):])
    media = json.loads((root / 'config/media.json').read_text(encoding='utf-8'))
    assert (media['origin'], media['set']) == (store.origin, prefix[len('v/'):])
    assert mp.media_origin.bases(root)['video'] == f'{store.origin}/{prefix}/video/'


def _refused(tmp_path, **store_kw):
    mp = _mod()
    root = _tree(tmp_path)
    before = (root / 'config/media.json').read_bytes()
    store = Store('https://media.plainbud.example', **store_kw)
    with pytest.raises(mp.PublishError):
        mp.publish(root, 'r2:plainbud-media', store.origin, copy=store.copy, get=store.get)
    assert (root / 'config/media.json').read_bytes() == before


def test_a_wrong_byte_in_the_store_stops_the_switch(tmp_path):
    _refused(tmp_path, corrupt='c.mp4')


def test_a_store_without_range_requests_stops_the_switch(tmp_path):
    _refused(tmp_path, no_range=True)


def test_an_origin_outside_the_own_domain_is_refused_and_the_config_kept(tmp_path):
    mp = _mod()
    root = _tree(tmp_path)
    before = (root / 'config/media.json').read_bytes()
    with pytest.raises(mp.media_origin.MediaOriginError):
        mp.write_config(root, 'https://media.someone-else.example', 'a' * 16)
    assert (root / 'config/media.json').read_bytes() == before
    store = Store('https://media.someone-else.example')
    with pytest.raises(mp.media_origin.MediaOriginError):
        mp.publish(root, 'r2:plainbud-media', store.origin, copy=store.copy, get=store.get)
    assert store.objects == {}                                           # відмова ДО вивантаження
