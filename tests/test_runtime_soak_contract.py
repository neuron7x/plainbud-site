"""Contract tests for a synthetic 30-minute soak — not a field-performance claim."""
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / 'config' / 'runtime-soak-budgets.json'


def test_soak_duration_and_budgets_cannot_be_diluted():
    cfg = json.loads(CONFIG.read_text())
    assert cfg['soak']['minimum_duration_s'] >= 1800
    assert cfg['soak']['minimum_accepted'] >= 3000
    assert cfg['budgets']['maximum_p99_lead_ms'] <= 2000
    assert cfg['budgets']['maximum_rss_kib'] <= 262144
    assert cfg['budgets']['maximum_rss_growth_kib_per_process'] <= 65536
    assert cfg['budgets']['maximum_tree_vm_rss_sum_kib'] <= 393216
    assert cfg['budgets']['maximum_delivery_descendants'] <= 8
    assert cfg['budgets']['maximum_pending_outbox'] <= 128
    assert cfg['budgets']['maximum_failed_deliveries'] == 0
    assert cfg['budgets']['minimum_backup_checkpoints'] >= 2


def test_soak_mode_refuses_tiny_duration_without_creating_evidence(tmp_path):
    report = tmp_path / 'forbidden.json'
    proc = subprocess.run(
        [sys.executable, str(ROOT / 'tools/runtime_soak.py'),
         '--profile', 'soak', '--duration-s', '8', '--report', str(report)],
        text=True, capture_output=True, timeout=10, check=False, cwd=ROOT)
    assert proc.returncode == 2 and 'below locked test budget' in proc.stderr
    assert not report.exists()


def test_short_smoke_real_socket_fault_recovery_and_hmac(tmp_path):
    report = tmp_path / 'smoke.json'
    proc = subprocess.run(
        [sys.executable, str(ROOT / 'tools/runtime_soak.py'),
         '--profile', 'smoke', '--duration-s', '10', '--report', str(report)],
        text=True, capture_output=True, timeout=50, check=False, cwd=ROOT)
    assert report.is_file(), proc.stdout + proc.stderr
    result = json.loads(report.read_text())
    assert proc.returncode == 0, result
    assert result['status'] == 'PASS' and result['violations'] == []
    assert result['accepted_leads'] >= 24
    assert result['process_crash_and_restart'] is True
    assert result['outbox']['delivered'] == result['accepted_leads']
    assert result['outbox']['failed'] == 0
    assert result['crm']['invalid_hmac'] == 0
    assert result['crm']['invalid_payloads'] == 0
    assert result['crm']['unexpected_transport_aborts'] == 0
    assert result['resource_scope'] == 'sampled_server_plus_descendants_sum_vm_rss_not_cgroup_peak'
    assert result['tree_vm_rss_sum_peak_kib'] >= result['rss_peak_kib']
    assert result['observed_child_processes_peak'] <= 8
    assert 0 <= result['crm']['expected_crash_aborts'] <= 4
    assert result['backup_checkpoints'] >= 2
    assert result['field_inp'] == 'NOT_MEASURED'
    import subprocess as _subprocess
    verified = _subprocess.run([
        sys.executable, str(ROOT / 'tools/verify_soak_evidence.py'), '--report', str(report),
        '--expected-head', result['source_sha']
    ], cwd=ROOT, capture_output=True, text=True, timeout=10)
    assert verified.returncode == 0, verified.stdout + verified.stderr
    assert '0671234567' not in report.read_text() and 'local-test-only-secret' not in report.read_text()


def test_crm_rejects_complete_invalid_hmac_and_signed_invalid_payload():
    """A fully received wrong HMAC must remain a hard failure."""
    import hashlib
    import hmac
    import urllib.error
    import urllib.request
    from tools.runtime_soak import SECRET, SyntheticCRM

    crm = SyntheticCRM()
    try:
        bad = urllib.request.Request(crm.url, b'{"id":1}',
                                     {'X-PBT-Signature': '0' * 64}, method='POST')
        try:
            urllib.request.urlopen(bad, timeout=3)
            assert False, 'wrong HMAC accepted'
        except urllib.error.HTTPError as exc:
            assert exc.code == 403
        malformed = b'{"id":true}'
        signed = hmac.new(SECRET, malformed, hashlib.sha256).hexdigest()
        bad_id = urllib.request.Request(crm.url, malformed,
                                        {'X-PBT-Signature': signed}, method='POST')
        try:
            urllib.request.urlopen(bad_id, timeout=3)
            assert False, 'invalid signed payload accepted'
        except urllib.error.HTTPError as exc:
            assert exc.code == 422
        result = crm.snapshot()
        assert result['invalid_hmac'] == 1 and result['invalid_payloads'] == 1
        assert result['observed_distinct_leads'] == 0
        assert result['expected_crash_aborts'] == 0
        assert result['unexpected_transport_aborts'] == 0
    finally:
        crm.stop()


def test_a_request_to_another_path_is_foreign_and_never_counted_as_our_bad_hmac():
    """CI 12.12 (прогін 48976483020): короткий прогін впав на hmac_failed, хоча зміна була лише в тесті зірочки. Сервер під
    виміром знає лише адресу з випадковим маркером; запит на інший шлях — сторонній процес на тому самому порту
    (повтор доставки з іншого тесту). Він рахується окремо як foreign_requests, а невірний HMAC на нашій адресі
    лишається жорсткою відмовою (тест вище)."""
    import urllib.error
    import urllib.request
    from tools.runtime_soak import SyntheticCRM

    crm = SyntheticCRM()
    try:
        assert crm.url.rsplit('/', 1)[-1] != 'hook' and len(crm.url.rsplit('/', 1)[-1]) == 16, crm.url
        stranger = urllib.request.Request(crm.url.rsplit('/', 1)[0], b'{"id":7}', {'X-PBT-Signature': 'a' * 64}, method='POST')
        try:
            urllib.request.urlopen(stranger, timeout=3)
            assert False, 'foreign request accepted'
        except urllib.error.HTTPError as exc:
            assert exc.code == 404, exc.code
        result = crm.snapshot()
        assert result['foreign_requests'] == 1 and result['invalid_hmac'] == 0 and result['http_status_counts'] == {}, result
    finally:
        crm.stop()


def test_crm_incomplete_transport_fails_closed_and_is_separate_from_hmac():
    """Truncation outside kill is a failure; during kill it is measured and bounded."""
    import socket
    from tools.runtime_soak import SyntheticCRM

    crm = SyntheticCRM()

    def send_partial():
        with socket.create_connection(crm.server.server_address, timeout=3) as sock:
            sock.settimeout(3)
            sock.sendall(
                b'POST ' + getattr(crm, 'hook_path', '/hook').encode() + b' HTTP/1.1\r\nHost: 127.0.0.1\r\n'   # випадковий шлях гачка (PR 163)
                b'Content-Length: 200\r\nX-PBT-Signature: '
                + b'0' * 64 + b'\r\nConnection: close\r\n\r\n{"id":1}'
            )
            sock.shutdown(socket.SHUT_WR)
            assert b' 400 ' in sock.recv(1024)

    try:
        send_partial()
        with crm.lock:
            crm.crash_window = True
        try:
            send_partial()
        finally:
            with crm.lock:
                crm.crash_window = False
        result = crm.snapshot()
        assert result['unexpected_transport_aborts'] == 1
        assert result['expected_crash_aborts'] == 1
        assert result['invalid_hmac'] == 0
        assert result['invalid_payloads'] == 0
        assert result['observed_distinct_leads'] == 0
    finally:
        crm.stop()


def test_proc_tree_census_sees_child_of_nonleader_thread():
    """A worker-spawned process must be counted even when /task/<pid>/children is empty."""
    import os
    from types import SimpleNamespace
    import threading
    import time
    from tools.runtime_soak import resources

    spawned = []
    ready = threading.Event()

    def launch_child():
        child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(3)'],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        spawned.append(child)
        ready.set()
        child.wait(timeout=5)

    worker = threading.Thread(target=launch_child, daemon=True)
    worker.start()
    assert ready.wait(2)
    try:
        captured = None
        for _ in range(30):
            seen = resources(SimpleNamespace(pid=os.getpid()))
            if seen['ChildCount'] >= 1 and seen['ChildRSSSum'] > 0:
                captured = seen
                break
            time.sleep(.03)
        assert captured, 'child was invisible to process-tree RSS accounting'
        assert captured['VmRSS'] > 0 and captured['Threads'] >= 2
        assert captured['ChildRSSSum'] > 0
    finally:
        for child in spawned:
            if child.poll() is None:
                child.kill()
            child.wait(timeout=5)
        worker.join(timeout=5)


def test_soak_workflow_can_measure_real_main_sha_not_only_a_pr():
    workflow = (ROOT / '.github/workflows/runtime-soak.yml').read_text()
    assert "  pull_request:\n    branches: [main]" in workflow
    assert "  push:\n    branches: [main]" in workflow
    assert "  workflow_dispatch:\n" in workflow
    assert "PBT_HEAD_SHA: ${{ github.event.pull_request.head.sha || github.sha }}" in workflow
    assert "ref: ${{ github.event.pull_request.head.sha || github.sha }}" in workflow
    assert 'report["source_sha"] == os.environ["PBT_HEAD_SHA"]' in workflow
    assert '--expected-head "$PBT_HEAD_SHA"' in workflow
    assert 'd["source_sha"]=="${{ github.event.pull_request.head.sha }}"' not in workflow


def test_soak_workflow_preserves_1800s_and_readonly_permissions():
    """13.12 (аудит CI №2): обсяг — tools/soak_scope.py; повні 1800 с лишаються для push у main і для PR, що чіпає вимірюване."""
    workflow = (ROOT / '.github/workflows/runtime-soak.yml').read_text()
    assert 'contents: read' in workflow
    assert '--profile "$SOAK_PROFILE" --duration-s "$SOAK_DURATION"' in workflow
    assert 'python tools/soak_scope.py --event "$PBT_EVENT" --base "$PBT_BASE_SHA" --head HEAD --github-env "$GITHUB_ENV"' in workflow
    assert 'timeout-minutes: 45' in workflow
    assert 'if: always()' in workflow
    assert 'ref: ${{ github.event.pull_request.head.sha || github.sha }}' in workflow
