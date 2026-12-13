"""Встановлення геоданих на хост (ops/geo/install.py): звірка SHA-256, ідемпотентність, маніфест останнім."""
import hashlib
import json

import pytest

import ops.geo.install as I


def _release(tmp_path, files):
    manifest = {'schema': 'pbt-geo-manifest-v1', 'osm': {'timestamp': 't', 'license': 'ODbL'},
                'files': {n: {'bytes': len(b), 'sha256': hashlib.sha256(b).hexdigest()} for n, b in files.items()}}
    calls = []

    def fetch(tag, name, dest):
        calls.append(name)
        dest.write_bytes(json.dumps(manifest).encode() if name == 'manifest.json' else served[name])
    served = dict(files)
    return manifest, served, calls, fetch


def test_install_verifies_hashes_is_idempotent_and_writes_the_manifest_last(tmp_path):
    files = {n: n.encode() * 3 for n in I.FILES}
    manifest, served, calls, fetch = _release(tmp_path, files)
    target = tmp_path / 'geo'
    assert {'restrictions.json', 'admin.json'} <= set(I.FILES)                                   # шари даних — частина релізу
    assert I.install('geo-x', target, fetch) == [*files, 'manifest.json']
    assert calls[0] == 'manifest.json' and (target / 'ukraine.pmtiles').read_bytes() == files['ukraine.pmtiles']
    del calls[:]
    assert I.install('geo-x', target, fetch) == [] and calls == ['manifest.json']          # повтор: лише маніфест, нуль замін
    assert not list(target.glob('*.part'))


def test_install_refuses_a_tampered_file_and_keeps_the_old_data(tmp_path):
    files = {n: n.encode() for n in I.FILES}
    manifest, served, calls, fetch = _release(tmp_path, files)
    target = tmp_path / 'geo'
    I.install('geo-x', target, fetch)
    before = (target / 'manifest.json').read_bytes()
    manifest['files']['valhalla_tiles.tar'] = {'bytes': 3, 'sha256': hashlib.sha256(b'new').hexdigest()}   # новий реліз…
    manifest['osm']['timestamp'] = 't2'
    served['valhalla_tiles.tar'] = b'bad'                                                                  # …але файл підмінено
    with pytest.raises(ValueError, match='sha256 mismatch'):
        I.install('geo-y', target, fetch)
    assert (target / 'valhalla_tiles.tar').read_bytes() == b'valhalla_tiles.tar' and (target / 'manifest.json').read_bytes() == before
    assert not list(target.glob('*.part'))
    assert 'admin.json' in manifest['files']
    manifest['files'].pop('admin.json')                                                           # реліз без шару меж — неповний
    with pytest.raises(ValueError, match='incomplete'):
        I.install('geo-z', target, fetch)


def test_install_takes_the_road_attribute_layer_when_the_release_names_it_and_older_releases_still_install(tmp_path):
    """roads.sqlite з'явився після релізу geo-20261210-13: реліз, що його називає, ставить шар із тією самою звіркою SHA-256;
    старіший реліз без нього лишається придатним — сервер тоді показує лише категорію рушія."""
    old = {n: n.encode() for n in I.FILES}
    _, _, _, fetch = _release(tmp_path, old)
    assert I.install('geo-old', tmp_path / 'a', fetch) == [*old, 'manifest.json'] and not (tmp_path / 'a' / 'roads.sqlite').exists()
    new = {**old, 'roads.sqlite': b'layer'}
    manifest, served, calls, fetch = _release(tmp_path, new)
    assert I.install('geo-new', tmp_path / 'b', fetch) == [*new, 'manifest.json']
    assert (tmp_path / 'b' / 'roads.sqlite').read_bytes() == b'layer'
    served['roads.sqlite'] = b'tampered'
    manifest['files']['roads.sqlite'] = {'bytes': 5, 'sha256': manifest['files']['roads.sqlite']['sha256'][::-1]}
    with pytest.raises(ValueError, match='roads.sqlite: sha256 mismatch'):
        I.install('geo-bad', tmp_path / 'b', fetch)
    assert (tmp_path / 'b' / 'roads.sqlite').read_bytes() == b'layer' and not list((tmp_path / 'b').glob('*.part'))


def test_installing_a_release_without_the_layer_removes_the_layer_of_another_release(tmp_path):
    """Старіший реліз поверх новішого: roads.sqlite іншої збірки поруч із цим графом давав би теги не з того релізу."""
    old = {n: n.encode() for n in I.FILES}
    new = {**{n: n.encode() * 2 for n in I.FILES}, 'roads.sqlite': b'layer'}
    target = tmp_path / 'geo'
    I.install('geo-new', target, _release(tmp_path, new)[3])
    assert (target / 'roads.sqlite').is_file()
    changed = I.install('geo-old', target, _release(tmp_path, old)[3])
    assert not (target / 'roads.sqlite').exists() and changed == [*old, '-roads.sqlite', 'manifest.json'], changed
    assert I.install('geo-old', target, _release(tmp_path, old)[3]) == []                       # повтор — нуль змін


def test_public_release_download_needs_no_gh_and_names_only_this_repository(tmp_path):
    """Сервер без gh (режим --system): файл релізу — потоком з адреси github.com/<repo>/releases/download/<tag>/<name>."""
    import io
    assert hasattr(I, 'url_fetch') and hasattr(I, 'latest_tag_public'), 'режиму без gh немає'
    seen = []

    class Body(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            self.close()

    def opener(url, timeout):
        seen.append((url, timeout))
        if 'api.github.com' in url:
            return Body(json.dumps([{'tag_name': 'v1'}, {'tag_name': 'geo-20261212-30'}, {'tag_name': 'geo-20261211-28'}]).encode())
        return Body(b'x' * (3 << 20))
    I.url_fetch('geo-20261212-30', 'places.json', tmp_path / 'p.part', opener=opener)
    assert (tmp_path / 'p.part').read_bytes() == b'x' * (3 << 20)
    assert seen[0][0] == 'https://github.com/neuron7x/plainbud-site/releases/download/geo-20261212-30/places.json'
    assert I.latest_tag_public(opener=opener) == 'geo-20261212-30'
    assert I.SYSTEM_DIR.as_posix() == '/var/lib/pbt-site/geo'
