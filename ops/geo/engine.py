#!/usr/bin/env python3
"""Локальний рушій маршрутів: Valhalla (pyvalhalla) за 127.0.0.1 — лише для server/geo.py, не для мережі.

    engine.py --tiles <GEO_DIR>/valhalla_tiles.tar [--port 4181] [--parallel 2]

POST /route | /isochrone | /locate з JSON-запитом Valhalla → JSON-відповідь. Помилка запиту (немає шляху, точка поза
дорогами) → 400; будь-що інше → 500. Паралельність обмежена семафором: комп'ютер спільний, CRM у пріоритеті."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import sys
import threading
import time
import urllib.request

try:                                                      # запуск скриптом (systemd) — поруч; тести — як пакет
    from notify import notify
except ImportError:
    from ops.geo.notify import notify

ACTIONS = ('route', 'isochrone', 'locate', 'trace_attributes')
MAX_BODY = 512 * 1024             # trace_attributes несе форму маршруту (polyline6): 1000 км ≈ 100–200 КБ [оцінка]


TRACE_MAX_M = 400_000             # межа trace рушія; edge_walk Valhalla допускає 5× = 2000 км — уся Україна (найдовше ≈ 1700 км)
TRACE_MAX_SHAPE = 100_000         # точок форми: Полтава → Ужгород ≈ 1170 км уміщується з запасом


def tune(config):
    """Межі trace під лист маршруту (аудит 13.12): типові 200 км (edge_walk — 1000 км) і 16 000 точок обривали лист довгих
    маршрутів — Полтава → Ужгород 1170 км давав «Path distance exceeds the max distance limit: 1000000 meters»."""
    trace = config['service_limits']['trace']
    trace['max_distance'] = float(max(trace.get('max_distance', 0), TRACE_MAX_M))
    trace['max_shape'] = int(max(trace.get('max_shape', 0), TRACE_MAX_SHAPE))
    return config


def make_handler(actor_for_thread, gate):
    class H(BaseHTTPRequestHandler):
        timeout = 15

        def _send(self, code, body):
            raw = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode('utf-8')
            self.send_response(code); self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(raw))); self.end_headers(); self.wfile.write(raw)

        def do_GET(self):
            return self._send(200, {'ok': True}) if self.path == '/status' else self._send(404, {'error': 'not_found'})

        def do_POST(self):
            action = self.path.strip('/')
            n = int(self.headers.get('Content-Length') or 0)
            if action not in ACTIONS or not 0 < n <= MAX_BODY:
                return self._send(404 if action not in ACTIONS else 413, {'error': 'request'})
            try:
                req = json.loads(self.rfile.read(n))
            except ValueError:
                return self._send(400, {'error': 'json'})
            if not gate.acquire(timeout=3):              # фасад сайту чекає ≤ 8 с на весь запит: довше чекати слот — рахувати покинуте
                return self._send(503, {'error': 'busy'})
            try:
                out = getattr(actor_for_thread(), action)(req)
            except RuntimeError as e:                     # valhalla: «No path could be found», «No suitable edges near location»
                return self._send(400, {'error': str(e)[:200]})
            except Exception as e:  # noqa: BLE001
                return self._send(500, {'error': type(e).__name__})
            finally:
                gate.release()
            return self._send(200, out if isinstance(out, (dict, list)) else str(out).encode('utf-8'))

        def log_message(self, *a):                        # запити несуть координати — у журнал не пишемо
            pass
    return H


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--tiles', required=True)
    ap.add_argument('--port', type=int, default=4181)
    ap.add_argument('--parallel', type=int, default=2)
    a = ap.parse_args(argv)
    import valhalla
    config = tune(valhalla.get_config(tile_extract=a.tiles, tile_dir='', verbose=False))
    local = threading.local()

    def actor():
        if not hasattr(local, 'actor'):
            local.actor = valhalla.Actor(config)
        return local.actor
    actor().status()                                      # зламаний граф — відмова на старті, не на першому кліку
    ThreadingHTTPServer.request_queue_size = 64          # черга прийому: сайт пускає до GEO_PARALLEL=12 запитів разом, типові 5 — мало
    httpd = ThreadingHTTPServer(('127.0.0.1', a.port), make_handler(actor, threading.BoundedSemaphore(a.parallel)))
    httpd.daemon_threads = True
    print(f'geo engine on 127.0.0.1:{a.port}, pyvalhalla {valhalla.__version__}', flush=True)
    threading.Thread(target=watchdog, args=(a.port,), daemon=True).start()
    httpd.serve_forever()


def watchdog(port, every=20):
    """Живість — через той самий HTTP-шлях, яким ходить сайт: справжній запит locate до власного сервера. Завис сервер
    чи рушій — пінг не йде, systemd (WatchdogSec) перезапускає юніт. Restart=on-failure ловить лише падіння процесу."""
    body = json.dumps({'locations': [{'lat': 49.5883, 'lon': 34.5514}], 'costing': 'auto'}).encode()
    notify('READY=1')
    while True:
        try:
            req = urllib.request.Request(f'http://127.0.0.1:{port}/locate', body, {'content-type': 'application/json'})
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=10) as r:
                if r.status == 200:
                    notify('WATCHDOG=1')
        except Exception:  # noqa: BLE001 — немає пінгу = сигнал для systemd, не виняток тут
            pass
        time.sleep(every)


if __name__ == '__main__':
    sys.exit(main())
