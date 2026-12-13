"""Self-falsification: a healthy synthetic evidence graph and adversarial mutations."""
import copy
import hashlib
import io
import json
from pathlib import Path
import struct
import subprocess
import sys
import zipfile
import zlib
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import media_budget
from tools import meta_evidence_gate as gate

HEAD = 'a' * 40
BASE = 'b' * 40
ZIP_ROLES = None


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def pack(files):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w', zipfile.ZIP_DEFLATED) as z:
        for path, data in files.items():
            z.writestr(path, data)
    return stream.getvalue()


ROOT = Path(__file__).resolve().parents[1]
SOURCE_LOCKS = {name: (ROOT / name).read_bytes() for name in gate.supply_chain.LOCKS}
EVIDENCE_POLICY = json.loads((ROOT / 'config/evidence-policy.json').read_text())
REQUIRED_TESTS = json.loads((ROOT / 'config/required-tests.json').read_text())
VISUAL_POLICY = media_budget.parse_budget((ROOT / 'config/visual-budgets.json').read_text(encoding='utf-8'))
MEDIA_REPORT = media_budget.audit_media(ROOT / 'web' / 'media', VISUAL_POLICY)


def junit(n, role=None, drop=None, extra=()):
    names = list(extra)
    for rule in REQUIRED_TESTS['required'].get(role, ()):
        cls, name = rule['id'].split('::')
        if rule['id'] != drop:
            names += [(cls, f'{name}[{i}]') for i in range(max(rule['min_cases'], 1))]
    names += [('T', f'case_{i}') for i in range(max(n - len(names), 0))]
    cases = ''.join(f'<testcase classname="{c}" name="{m}" />' for c, m in names)
    return (f'<testsuites><testsuite tests="{len(names)}" errors="0" failures="0" skipped="0">'
            f'{cases}</testsuite></testsuites>').encode()


CATALOG_RAW = (ROOT / 'config/mutation-catalog.json').read_bytes()
CATALOG = json.loads(CATALOG_RAW)['mutants']


def verify(meta, directory, policy, head=HEAD, base=BASE, evidence_policy=None):
    with patch.object(gate, 'media_report_at', return_value=MEDIA_REPORT, create=True):
        return gate.verify_manifest(meta, directory, policy, head, base, evidence_policy or EVIDENCE_POLICY,
                                    REQUIRED_TESTS, CATALOG_RAW, source_locks=SOURCE_LOCKS)


def png():
    def chunk(kind, data):
        return struct.pack('>I', len(data))+kind+data+struct.pack('>I', zlib.crc32(kind+data)&0xffffffff)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB',1,1,8,6,0,0,0))
            + chunk(b'IDAT', zlib.compress(b'\x00\xff\x00\x00\xff')) + chunk(b'IEND',b''))


@pytest.fixture
def state(tmp_path):
    return build_state(tmp_path)


def _jobs(role):
    names = EVIDENCE_POLICY['required_jobs'][role] + EVIDENCE_POLICY['required_jobs_pull_request_only'].get(role, [])
    return {name: {'id': 1000 + i, 'status': 'completed', 'conclusion': 'success'} for i, name in enumerate(names)}


def build_state(tmp_path, HEAD=HEAD, BASE=BASE, extra_release_cases=(), extra_mutation_verdicts=None, catalog_raw=None, event='pull_request', pr=14, media_report=None):
    # A synthetic fixture does not claim to be an actual GitHub workflow run.
    CATALOG_RAW_ = catalog_raw or CATALOG_RAW
    CATALOG_ = json.loads(CATALOG_RAW_)['mutants']
    policy = {'soak':{'minimum_duration_s':1800,'minimum_accepted':3000},
              'budgets':{'maximum_p99_lead_ms':2000,'maximum_rss_kib':262144,
                         'maximum_rss_growth_kib_per_process':65536,'maximum_thread_count':96,
                         'maximum_pending_outbox':128,'maximum_drain_s':60,
                         'maximum_failed_deliveries':0,'minimum_backup_checkpoints':2,
                         'maximum_tree_vm_rss_sum_kib':393216,'maximum_delivery_descendants':8}}
    n=3000
    soak={'schema':'pbt-soak-evidence-v1','source_sha':HEAD,'profile':'soak','status':'PASS','violations':[],
          'scope':'synthetic_local_http_sqlite_not_production','field_inp':'NOT_MEASURED',
          'limits':policy['budgets'],'accepted_leads':n,'observed_duration_s':1800.001,
          'api_latency_samples_ms':[1.]*n,'api_p50_ms':1.,'api_p95_ms':1.,'api_p99_ms':1.,'api_max_ms':1.,
          'rss_sample_epochs_kib':[[30000]*90,[30100]*90],
          'child_rss_sample_epochs_kib':[[3000]*90,[4000]*90],
          'child_process_sample_epochs':[[1]*90,[1]*90],
          'rss_peak_kib':30100,'rss_growth_max_kib':0,
          'tree_vm_rss_sum_peak_kib':34100,'observed_child_processes_peak':1,
          'resource_scope':'sampled_server_plus_descendants_sum_vm_rss_not_cgroup_peak',
          'threads_peak':4,'pending_outbox_peak':2,'drain_elapsed_s':1.,
          'outbox':{'leads':n,'pending':0,'delivered':n,'failed':0},
          'final_sqlite_integrity':'ok','process_crash_and_restart':True,
          'backup_checkpoints':2,'idempotent_replays':1,
          'crm':{'observed_distinct_leads':n,'total_webhook_attempts':n+20,
                 'invalid_hmac':0,'invalid_payloads':0,'unexpected_transport_aborts':0,
                 'expected_crash_aborts':0,'http_status_counts':{'200':n+17,'408':1,'429':1,'503':1}}}
    raw_html={name:(name+'<html></html>').encode() for name in
              ('dist/plainbud-site.html','dist/plainbud-site.artifact.html','dist/artifact/index.html')}
    sha_lines=''.join(sha(data)+'  '+name+'\n' for name,data in raw_html.items()).encode()
    shots={}; captures=[]; raw_png=png()
    for i in range(32):
        name=f'{i:02d}.png'; shots['shots/'+name]=raw_png
        captures.append({'filename':name,'bytes':len(raw_png),'sha256':sha(raw_png),
                         'height':1,'width':1})
    manifest=json.dumps({'revision':HEAD,'failures':[],'captures':captures}).encode()
    media=json.dumps(MEDIA_REPORT if media_report is None else media_report).encode()
    visual_receipt=json.dumps({'expected_head_sha':HEAD,'ok':True,'failures':[],
                                'screenshot_count':32,'evidence':{
                                'shots_manifest':{'bytes':len(manifest),'sha256':sha(manifest)},
                                'media_report':{'bytes':len(media),'sha256':sha(media)}}}).encode()
    mobile={'schema_version':3,'execution_sha':HEAD,'branch_head_sha':HEAD,'event_sha':'e'*40,'field_vitals_verified':False,'inp_ms':None,
            'kind':'synthetic_chromium_lab_not_field_data',
            'themes':{theme:{'raw':[{'lcp_ms':1200,'cls':0.01,'switch_unprompted_shift_sum':0.0,
                                      'observers':{'largest-contentful-paint':'registered',
                                                   'layout-shift':'registered'}}]*3,
                              'p75_lcp_ms':1200,'p75_cls':0.01,'synthetic_budget_met':True} for theme in ('sky','precision')}}
    def audit_receipt(lock_name):
        source = SOURCE_LOCKS[lock_name]
        expected = gate.security_receipt.required_packages(source)
        output = json.dumps({'dependencies': [
            {'name': name, 'version': str(version), 'vulns': []} for name, version in expected.items()
        ], 'fixes': []})
        return {'schema': 'pbt-osv-audit-receipt-v2', 'head_sha': HEAD,
                'outcome': 'success', 'baseline_outcome': 'success', 'validation_errors': [],
                'require_hashes': True, 'no_deps': True, 'disable_pip': True, 'service': 'OSV',
                'input': lock_name, 'requirements_match_head_blob': True,
                'requirements_sha256': sha(source), 'action_commit': gate.security_receipt.ACTION_COMMIT,
                'scanner_version': '9.9', 'dependency_count': len(expected),
                'scanner_output': output, 'scanner_output_sha256': sha(output.encode())}

    osv = audit_receipt('requirements.txt')
    osv_sast = audit_receipt('requirements-sast.txt')
    static={'head_sha':HEAD,'status':'PASS','findings':[],'files_scanned':6,
            'scanned_roots':['server','ops']}
    mutation={'head_sha':HEAD,'status':'PASS','catalog_sha256':sha(CATALOG_RAW_),
              'results':[{'id':m['id'],'verdict':(extra_mutation_verdicts or {}).get(m['id'],m.get('expected','KILLED'))} for m in CATALOG_]}
    bom = gate.supply_chain.sbom(ROOT)
    bom['metadata']['component']['version'] = HEAD
    sast={'sast.json':json.dumps({'status':'PASS','open':[],'stale_waivers':[],'files_scanned':30,'loc':100}).encode(),
          'provenance.json':json.dumps({'schema': 'pbt-provenance-v1', 'head_sha':HEAD,
              'signed':False, 'slsa_level':'none_claimed',
              'locks_sha256': {name: sha(raw) for name, raw in SOURCE_LOCKS.items()}}).encode(),
          'sbom.json':json.dumps(bom).encode()}
    contents={
        'mutation':{'mutation-ledger.json':json.dumps(mutation).encode()},'sast':sast,
        'release':{'artifacts/full-junit.xml':junit(390,'release',extra=extra_release_cases),
                   'artifacts/offline-bundles.sha256':sha_lines,**raw_html},
        'baseline':{'base-junit.xml':junit(191),'base-commit.txt':(BASE+'\n').encode()},
        'http':{'http-junit.xml':junit(160,'http')},
        'visual':{'shots/manifest.json':manifest,'media-budget.json':media,
                  'evidence-verification.json':visual_receipt,**shots},
        'static':{'scoped-static.json':json.dumps(static).encode()},
        'osv':{'osv-receipt.json':json.dumps(osv).encode(),
               'osv-sast-receipt.json':json.dumps(osv_sast).encode()},
        'soak':{'soak-evidence.json':json.dumps(soak).encode()},
        'mobile':{'dual-theme-mobile.json':json.dumps(mobile).encode()},
    }
    runs={x:{'id':i+1,'head_sha':HEAD,'event':'pull_request','status':'completed',
             'conclusion':'success','attempt':1,'pull_requests':[14],'jobs':_jobs(x)} for i,x in enumerate(sorted(gate.WORKFLOWS))}
    artifacts={}
    for i,(role,owner) in enumerate(gate.ARTIFACT_TO_WORKFLOW.items()):
        path=tmp_path/(role+'.zip');path.write_bytes(pack(contents[role]))
        artifacts[role]={'id':100+i,'run_id':runs[owner]['id'],
                         'filename':role+'.zip','sha256':sha(path.read_bytes())}
    meta={'schema':'pbt-exact-head-evidence-matrix-v2','repository':'neuron7x/plainbud-site','head_sha':HEAD,'base_sha':BASE,
          'target':{'kind':'pull_request','pr_number':14,'ref':'refs/pull/14/head'},'runs':runs,'artifacts':artifacts}
    return meta,policy,tmp_path,contents


def test_complete_matrix_accepts_consistent_evidence(state):
    meta,policy,directory,_=state
    result=verify(meta,directory,policy)
    assert result['status']=='PASS'
    assert result['junit_tests']['baseline']==191 and result['junit_tests']['release']>=390
    assert result['policy_digest']==gate.policy_digest(policy,EVIDENCE_POLICY,REQUIRED_TESTS)
    assert result['target']['pr_number']==14
    assert result['verified_png']==32 and result['soak']['accepted']==3000
    expected = {name: len(gate.security_receipt.required_packages(raw)) for name, raw in SOURCE_LOCKS.items()}
    assert result['mutation']['KILLED']==len(CATALOG)-1 and result['mutation']['UNTESTABLE']==1
    assert result['sast']['components'] == sum(expected.values())
    assert result['osv_dependencies_by_lock'] == expected


def test_media_receipt_accepts_source_inventory_and_rejects_wrong_file_digest(state):
    meta, policy, directory, contents = state
    try:
        accepted = verify(meta, directory, policy)
    except gate.Rejected as exc:
        pytest.fail(f"Budget-valid source media should pass: {exc}")
    assert accepted['status'] == 'PASS'

    visual = contents['visual']
    media_report = json.loads(visual['media-budget.json'])
    media_report['files'][0]['sha256'] = '0' * 64
    changed = json.dumps(media_report).encode()
    visual['media-budget.json'] = changed
    receipt = json.loads(visual['evidence-verification.json'])
    receipt['evidence']['media_report'] = {'bytes': len(changed), 'sha256': sha(changed)}
    visual['evidence-verification.json'] = json.dumps(receipt).encode()
    archive = pack(visual)
    (directory / 'visual.zip').write_bytes(archive)
    meta['artifacts']['visual']['sha256'] = sha(archive)
    with pytest.raises(gate.Rejected, match='media_report'):
        verify(meta, directory, policy)


@pytest.mark.parametrize('mutation', [
    'receipt_schema', 'baseline_failure', 'validation_errors', 'wrong_lock',
    'wrong_lock_digest', 'unverified_blob', 'disable_pip_false', 'wrong_action',
    'scanner_version_missing', 'duplicate_dependency', 'unknown_dependency', 'version_drift',
    'boolean_dependency_count', 'receipt_not_object',
    'missing_sast_receipt', 'failed_sast_receipt', 'wrong_sast_lock',
    'missing_sbom_component', 'duplicate_sbom_component', 'invalid_sbom_hash', 'missing_sbom_hash',
    'provenance_locks_missing', 'provenance_schema', 'provenance_not_object',
])
def test_security_graph_rejects_incomplete_or_inconsistent_receipts(state, mutation):
    meta, policy, directory, contents = state
    role = 'osv'
    receipt = json.loads(contents['osv']['osv-receipt.json'])
    if mutation == 'receipt_schema': receipt['schema'] = 'unknown'
    elif mutation == 'baseline_failure': receipt['baseline_outcome'] = 'failure'
    elif mutation == 'validation_errors': receipt['validation_errors'] = ['scanner_coverage_mismatch']
    elif mutation == 'wrong_lock': receipt['input'] = 'other.txt'
    elif mutation == 'wrong_lock_digest': receipt['requirements_sha256'] = '0' * 64
    elif mutation == 'unverified_blob': receipt['requirements_match_head_blob'] = False
    elif mutation == 'disable_pip_false': receipt['disable_pip'] = False
    elif mutation == 'wrong_action': receipt['action_commit'] = '0' * 40
    elif mutation == 'scanner_version_missing': receipt['scanner_version'] = None
    elif mutation == 'boolean_dependency_count': receipt['dependency_count'] = True
    elif mutation == 'receipt_not_object': receipt = []
    elif mutation in ('duplicate_dependency', 'unknown_dependency', 'version_drift'):
        output = json.loads(receipt['scanner_output'])
        if mutation == 'duplicate_dependency':
            output['dependencies'].append(copy.deepcopy(output['dependencies'][0]))
        elif mutation == 'unknown_dependency':
            output['dependencies'][0]['name'] = 'unscanned-package'
        else:
            output['dependencies'][0]['version'] = '999999'
        receipt['scanner_output'] = json.dumps(output)
        receipt['scanner_output_sha256'] = sha(receipt['scanner_output'].encode())
        receipt['dependency_count'] = len(output['dependencies'])
    elif mutation == 'missing_sast_receipt':
        contents['osv'].pop('osv-sast-receipt.json', None)
    elif mutation in ('failed_sast_receipt', 'wrong_sast_lock'):
        other = json.loads(contents['osv'].get('osv-sast-receipt.json', contents['osv']['osv-receipt.json']))
        if mutation == 'failed_sast_receipt': other['outcome'] = 'failure'
        else: other['input'] = 'requirements.txt'
        contents['osv']['osv-sast-receipt.json'] = json.dumps(other).encode()
    elif 'sbom' in mutation:
        role = 'sast'
        bom = json.loads(contents[role]['sbom.json'])
        if mutation == 'missing_sbom_component': bom['components'].pop()
        elif mutation == 'duplicate_sbom_component': bom['components'].append(copy.deepcopy(bom['components'][0]))
        elif mutation == 'missing_sbom_hash':
            next(item for item in bom['components'] if len(item['hashes']) > 1)['hashes'].pop()
        else: bom['components'][0]['hashes'] = [{'alg': 'SHA-256', 'content': 'invalid'}]
        contents[role]['sbom.json'] = json.dumps(bom).encode()
    elif mutation.startswith('provenance'):
        role = 'sast'
        provenance = json.loads(contents[role]['provenance.json'])
        if mutation == 'provenance_locks_missing': provenance['locks_sha256'] = {}
        elif mutation == 'provenance_not_object': provenance = []
        else: provenance['schema'] = 'unknown'
        contents[role]['provenance.json'] = json.dumps(provenance).encode()
    contents['osv']['osv-receipt.json'] = json.dumps(receipt).encode()
    path = directory / (role + '.zip')
    path.write_bytes(pack(contents[role]))
    meta['artifacts'][role]['sha256'] = sha(path.read_bytes())
    with pytest.raises((gate.Rejected, ValueError, KeyError)):
        verify(meta, directory, policy)


@pytest.mark.parametrize('raw', [
    b'{"outcome":"failure","outcome":"success"}',
    b'{"dependencies":[{"name":"a","vulns":[{"id":"TEST"}],"vulns":[]}]}',
])
def test_duplicate_json_members_are_not_evidence(raw):
    with pytest.raises(gate.Rejected, match='duplicate_json_key'):
        gate.json_bytes(raw)


def test_security_lock_inputs_come_from_measured_git_blobs_not_current_worktree(tmp_path):
    def git(*args):
        return subprocess.run(['git', '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                               '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null', *args],
                              cwd=tmp_path, check=True, capture_output=True, timeout=10).stdout

    git('init', '-q', '--template=')
    for name, raw in SOURCE_LOCKS.items():
        (tmp_path / name).write_bytes(raw)
    git('add', '--', *SOURCE_LOCKS)
    git('commit', '-qm', 'synthetic measured locks')
    measured = git('rev-parse', 'HEAD').decode().strip()
    assert gate.lock_sources_at(tmp_path, measured) == SOURCE_LOCKS

    # Both an unstaged replacement and a later committed version must leave the
    # earlier evidence revision's independent comparison bytes unchanged.
    (tmp_path / 'requirements.txt').write_bytes(b'untrusted replacement\n')
    assert gate.lock_sources_at(tmp_path, measured) == SOURCE_LOCKS
    git('add', '--', 'requirements.txt')
    git('commit', '-qm', 'different current locks')
    assert gate.lock_sources_at(tmp_path, measured) == SOURCE_LOCKS
    (tmp_path / 'requirements-sast.txt').unlink()
    assert gate.lock_sources_at(tmp_path, measured) == SOURCE_LOCKS
    with pytest.raises(gate.Rejected, match='source_lock_unavailable'):
        gate.lock_sources_at(tmp_path, '0' * 40)


def test_security_receipts_cannot_choose_their_own_lock_bytes(state):
    meta, policy, directory, _ = state
    changed = {**SOURCE_LOCKS, 'requirements.txt': SOURCE_LOCKS['requirements.txt'] + b'\n# different source\n'}
    with pytest.raises(gate.Rejected, match='content_sha256'):
        gate.verify_manifest(meta, directory, policy, HEAD, BASE, EVIDENCE_POLICY, REQUIRED_TESTS,
                             CATALOG_RAW, source_locks=changed)


@pytest.mark.parametrize('mutant',[
    'stale_head','run_cancelled','run_reused','missing_role','artifact_wrong_run',
    'artifact_reused','zip_tampered','junit_falsified','latency_forged',
    'tree_rss_forged','child_rss_missing','outbox_lost','hmac_failure',
    'field_inp_forged','visual_crc_corruption','osv_outcome',
    'historic_pr8_v1_schema','unsupported_event','pr_number_on_main_target','required_test_removed',
    'required_test_skipped','mobile_lcp_over_budget_coherent_summary','mobile_cls_over_budget_coherent_summary',
    'mobile_legacy_observer_schema','mobile_cls_observer_missing','mobile_cls_observer_failed',
    'mobile_invalid_artifact_shape','mobile_invalid_sample_shape',
    'mobile_forged_budget_flag','mobile_late_switch_shift','mobile_wrong_execution_sha','mobile_event_sha_as_execution',
    'wrong_source_revision_all_artifacts','junit_utf16_doctype','soak_coherent_over_latency_budget',
    'mutant_survived_but_status_pass','mutation_catalog_diluted','mutation_other_revision','sast_open_finding','sast_scanned_nothing',
    'sbom_other_revision','provenance_other_revision','png_bad_crc_with_matching_manifest',
    'mutation_invented_rows','mutation_slice','mutation_other_catalog','mutation_killed_untestable_swap',
    'required_job_never_completed','required_job_failed_but_run_success','required_job_missing',
    'fork_same_sha','run_of_another_pull_request','osv_vulnerability_with_success','osv_empty_output',
])
def test_forged_success_is_rejected(state,mutant):
    meta,policy,directory,contents=state
    meta=copy.deepcopy(meta)
    contents=copy.deepcopy(contents)
    def rewrite(role):
        path=directory/(role+'.zip');path.write_bytes(pack(contents[role]))
        meta['artifacts'][role]['sha256']=sha(path.read_bytes())
    if mutant=='stale_head':meta['runs']['soak']['head_sha']='c'*40
    elif mutant=='run_cancelled':meta['runs']['full']['conclusion']='cancelled'
    elif mutant=='run_reused':meta['runs']['visual']['id']=meta['runs']['security']['id']
    elif mutant=='missing_role':del meta['artifacts']['mobile']
    elif mutant=='artifact_wrong_run':meta['artifacts']['osv']['run_id']=99
    elif mutant=='artifact_reused':meta['artifacts']['osv']['id']=meta['artifacts']['static']['id']
    elif mutant=='zip_tampered':(directory/'http.zip').write_bytes(b'corrupt'+(directory/'http.zip').read_bytes())
    elif mutant=='junit_falsified':
        contents['http']['http-junit.xml']=b'<testsuites><testsuite tests="0" failures="0" errors="0" skipped="0"/></testsuites>'
        rewrite('http')
    elif mutant in ('latency_forged','tree_rss_forged','child_rss_missing','outbox_lost','hmac_failure'):
        d=json.loads(contents['soak']['soak-evidence.json'])
        if mutant=='latency_forged':d['api_p99_ms']=0.
        if mutant=='tree_rss_forged':d['tree_vm_rss_sum_peak_kib']=30000
        if mutant=='child_rss_missing':d['child_rss_sample_epochs_kib'][0].pop()
        if mutant=='outbox_lost':d['outbox']['delivered']-=1
        if mutant=='hmac_failure':d['crm']['invalid_hmac']+=1
        contents['soak']['soak-evidence.json']=json.dumps(d).encode();rewrite('soak')
    elif mutant=='field_inp_forged':
        d=json.loads(contents['mobile']['dual-theme-mobile.json']);d['field_vitals_verified']=True
        contents['mobile']['dual-theme-mobile.json']=json.dumps(d).encode();rewrite('mobile')
    elif mutant=='visual_crc_corruption':
        png_file=contents['visual']['shots/00.png'];contents['visual']['shots/00.png']=png_file[:-5]+b'bad!!'
        rewrite('visual')
    elif mutant=='osv_outcome':
        d=json.loads(contents['osv']['osv-receipt.json']);d['outcome']='failure'
        contents['osv']['osv-receipt.json']=json.dumps(d).encode();rewrite('osv')
    elif mutant=='required_job_never_completed':
        name=EVIDENCE_POLICY['required_jobs']['soak'][0];meta['runs']['soak']['jobs'][name].update(status='in_progress',conclusion=None)
    elif mutant=='required_job_failed_but_run_success':
        name=EVIDENCE_POLICY['required_jobs']['full'][-1];meta['runs']['full']['jobs'][name]['conclusion']='skipped'
    elif mutant=='required_job_missing':
        del meta['runs']['security']['jobs'][EVIDENCE_POLICY['required_jobs']['security'][2]]
    elif mutant=='fork_same_sha':meta['repository']='attacker/plainbud-site'
    elif mutant=='run_of_another_pull_request':meta['runs']['soak']['pull_requests']=[99]
    elif mutant in ('osv_vulnerability_with_success','osv_empty_output'):
        d=json.loads(contents['osv']['osv-receipt.json'])
        out={'dependencies':[{'name':'a','version':'1','vulns':[{'id':'CVE-1'}]}]} if mutant=='osv_vulnerability_with_success' else {'dependencies':[]}
        d['scanner_output']=json.dumps(out);d['scanner_output_sha256']=sha(d['scanner_output'].encode())
        contents['osv']['osv-receipt.json']=json.dumps(d).encode();rewrite('osv')
    elif mutant=='png_bad_crc_with_matching_manifest':
        # Every digest in the chain is recomputed by the forger: only the CRC walk can catch this.
        raw=bytearray(contents['visual']['shots/00.png']);raw[-20]^=0xff;raw=bytes(raw)
        contents['visual']['shots/00.png']=raw
        manifest_doc=json.loads(contents['visual']['shots/manifest.json'])
        manifest_doc['captures'][0]['sha256']=sha(raw)
        manifest_raw=json.dumps(manifest_doc).encode()
        contents['visual']['shots/manifest.json']=manifest_raw
        receipt=json.loads(contents['visual']['evidence-verification.json'])
        receipt['evidence']['shots_manifest']={'bytes':len(manifest_raw),'sha256':sha(manifest_raw)}
        contents['visual']['evidence-verification.json']=json.dumps(receipt).encode();rewrite('visual')
    elif mutant=='soak_coherent_over_latency_budget':
        d=json.loads(contents['soak']['soak-evidence.json']);v=float(policy['budgets']['maximum_p99_lead_ms']+1)
        d['api_latency_samples_ms']=[v]*d['accepted_leads']
        d.update(api_p50_ms=v,api_p95_ms=v,api_p99_ms=v,api_max_ms=v)
        contents['soak']['soak-evidence.json']=json.dumps(d).encode();rewrite('soak')
    elif mutant.startswith('mutant_survived') or mutant.startswith('mutation_'):
        d=json.loads(contents['mutation']['mutation-ledger.json'])
        if mutant=='mutant_survived_but_status_pass':d['results'][0]['verdict']='SURVIVED'
        if mutant=='mutation_catalog_diluted':d['results']=d['results'][:5]
        if mutant=='mutation_invented_rows':d['results']=[{'id':f'X{i}','verdict':'KILLED'} for i in range(60)]
        if mutant=='mutation_slice':d['results']=d['results'][:-1]
        if mutant=='mutation_other_catalog':d['catalog_sha256']='0'*64
        if mutant=='mutation_killed_untestable_swap':d['results'][0]['verdict']='UNTESTABLE'
        if mutant=='mutation_other_revision':d['head_sha']='c'*40
        contents['mutation']['mutation-ledger.json']=json.dumps(d).encode();rewrite('mutation')
    elif mutant.startswith('sast_') or mutant.startswith('sbom_') or mutant.startswith('provenance_'):
        name={'sast':'sast.json','sbom':'sbom.json','prov':'provenance.json'}[mutant[:4].rstrip('_')]
        d=json.loads(contents['sast'][name])
        if mutant=='sast_open_finding':d['open']=[{'id':'x'}]
        if mutant=='sast_scanned_nothing':d['files_scanned']=0
        if mutant=='sbom_other_revision':d['metadata']['component']['version']='c'*40
        if mutant=='provenance_other_revision':d['head_sha']='c'*40
        contents['sast'][name]=json.dumps(d).encode();rewrite('sast')
    elif mutant=='junit_utf16_doctype':
        raw=contents['release']['artifacts/full-junit.xml'].decode()
        contents['release']['artifacts/full-junit.xml']=('<!DOCTYPE x>'+raw).encode('utf-16');rewrite('release')
    elif mutant=='historic_pr8_v1_schema':
        meta['schema']='pbt-exact-head-evidence-matrix-v1';meta['pr_number']=8;meta['draft']=True
    elif mutant=='unsupported_event':meta['target']['kind']='schedule'
    elif mutant=='pr_number_on_main_target':meta['target']={'kind':'push','pr_number':14,'ref':'refs/heads/main'}
    elif mutant=='required_test_removed':
        # Total count stays far above the minimum: only identity can catch this.
        contents['release']['artifacts/full-junit.xml']=junit(2000,'release',
            'tests.test_data_integrity::test_process_death_at_each_acceptance_cutpoint')
        rewrite('release')
    elif mutant=='required_test_skipped':
        raw=contents['release']['artifacts/full-junit.xml'].decode()
        raw=raw.replace('name="test_process_death_at_each_acceptance_cutpoint[0]" />',
                        'name="test_process_death_at_each_acceptance_cutpoint[0]"><skipped/></testcase>')
        contents['release']['artifacts/full-junit.xml']=raw.encode();rewrite('release')
    elif mutant.startswith('mobile_'):
        d=json.loads(contents['mobile']['dual-theme-mobile.json']);m=d['themes']['sky']
        if mutant=='mobile_invalid_artifact_shape':d=[]
        if mutant=='mobile_invalid_sample_shape':m['raw'][0]=[]
        if mutant=='mobile_legacy_observer_schema':d['schema_version']=2
        if mutant=='mobile_cls_observer_missing':del m['raw'][0]['observers']
        if mutant=='mobile_cls_observer_failed':
            m['raw'][0]['observers']['layout-shift']='registration_failed'
        if mutant=='mobile_lcp_over_budget_coherent_summary':
            m['raw']=[{**x,'lcp_ms':2700} for x in m['raw']];m['p75_lcp_ms']=2700
        if mutant=='mobile_cls_over_budget_coherent_summary':
            m['raw']=[{**x,'cls':0.2} for x in m['raw']];m['p75_cls']=0.2
        if mutant=='mobile_forged_budget_flag':
            m['raw']=[{**x,'lcp_ms':9000} for x in m['raw']];m['p75_lcp_ms']=9000;m['synthetic_budget_met']=True
        if mutant=='mobile_late_switch_shift':
            m['raw']=[{**x,'switch_unprompted_shift_sum':0.2} for x in m['raw']]
        if mutant=='mobile_wrong_execution_sha':d['execution_sha']='c'*40
        if mutant=='mobile_event_sha_as_execution':d['execution_sha']=d['event_sha']
        contents['mobile']['dual-theme-mobile.json']=json.dumps(d).encode();rewrite('mobile')
    elif mutant=='wrong_source_revision_all_artifacts':
        for role,member_name,key in (('soak','soak-evidence.json','source_sha'),('static','scoped-static.json','head_sha'),
                                     ('osv','osv-receipt.json','head_sha')):
            d=json.loads(contents[role][member_name]);d[key]='c'*40
            contents[role][member_name]=json.dumps(d).encode();rewrite(role)
    with pytest.raises((gate.Rejected,ValueError,KeyError)):
        verify(meta,directory,policy)


def test_baseline_job_is_required_for_pull_requests_and_not_for_main(state):
    meta,policy,directory,_=state
    meta=copy.deepcopy(meta)
    del meta['runs']['full']['jobs']['Independent exact-main make gate (no main mutation)']
    with pytest.raises(gate.Rejected,match='required_job_missing_full'):
        verify(meta,directory,policy)


def test_main_target_uses_push_receipts_and_needs_no_baseline(state):
    meta,policy,directory,_=state
    meta=copy.deepcopy(meta)
    meta['target']={'kind':'push','pr_number':None,'ref':'refs/heads/main'}
    del meta['artifacts']['baseline']
    for run in meta['runs'].values():
        run['event']='push'
        run['jobs'].pop('Independent exact-main make gate (no main mutation)',None)
    meta['runs']['soak']['event']='workflow_dispatch'
    assert verify(meta,directory,policy)['status']=='PASS'


@pytest.mark.parametrize('state_on_provider', ['missing', 'in_progress', 'skipped', 'failure'])
def test_pull_request_requires_successful_negative_control_job(state, state_on_provider):
    meta, policy, directory, _ = state
    meta = copy.deepcopy(meta)
    job_name = 'Negative control on base for selected PR tests'
    jobs = meta['runs']['full']['jobs']
    assert job_name in jobs
    if state_on_provider == 'missing':
        del jobs[job_name]
        reason = 'required_job_missing_full'
    else:
        jobs[job_name].update(
            status='in_progress' if state_on_provider == 'in_progress' else 'completed',
            conclusion=None if state_on_provider == 'in_progress' else state_on_provider,
        )
        reason = 'required_job_not_successful_full'
    with pytest.raises(gate.Rejected, match=reason):
        verify(meta, directory, policy)


def test_main_target_does_not_require_the_negative_control_job(state):
    meta, policy, directory, _ = state
    meta = copy.deepcopy(meta)
    required_in_pr = EVIDENCE_POLICY['required_jobs_pull_request_only']['full']
    assert 'Negative control on base for selected PR tests' in required_in_pr
    meta['target'] = {'kind': 'push', 'pr_number': None, 'ref': 'refs/heads/main'}
    del meta['artifacts']['baseline']
    for run in meta['runs'].values():
        run['event'] = 'push'
        for name in required_in_pr:
            run['jobs'].pop(name, None)
    meta['runs']['soak']['event'] = 'workflow_dispatch'
    assert verify(meta, directory, policy)['status'] == 'PASS'


def test_pull_request_receipts_never_certify_main(state):
    meta,policy,directory,_=state
    meta=copy.deepcopy(meta)
    meta['target']={'kind':'push','pr_number':None,'ref':'refs/heads/main'}
    del meta['artifacts']['baseline']
    with pytest.raises(gate.Rejected,match='receipt_from_other_target_event'):
        verify(meta,directory,policy)


def test_main_receipts_never_certify_a_pull_request(state):
    meta,policy,directory,_=state
    meta=copy.deepcopy(meta)
    for run in meta['runs'].values():
        run['event']='push'
    with pytest.raises(gate.Rejected,match='receipt_from_other_target_event'):
        verify(meta,directory,policy)


def test_required_inventory_names_tests_that_really_exist():
    """A typo here would make the gate reject everything, or an empty rule certify nothing."""
    for rules in REQUIRED_TESTS['required'].values():
        for rule in rules:
            module,name=rule['id'].split('::')
            source=(ROOT/(module.replace('.','/')+'.py')).read_text(encoding='utf-8')
            assert f'def {name}(' in source,rule['id']
            assert rule['min_cases']>=1,rule['id']


def _single_junit_zip(case_rows):
    """Small XML JUnit fixture with internally consistent totals (negative-control input)."""
    rows = ''.join(case_rows)
    data = (f'<testsuites><testsuite tests="{len(case_rows)}" errors="0" failures="0" skipped="0">'
            f'{rows}</testsuite></testsuites>').encode('utf-8')
    return pack({'junit.xml': data})


def test_distinct_parameterized_junit_identities_meet_required_case_minimum():
    test_id = 'tests.test_data_integrity::test_process_death_at_each_acceptance_cutpoint'
    classname, function = test_id.split('::', 1)
    archive = _single_junit_zip([
        f'<testcase classname="{classname}" name="{function}[{i}]" />'
        for i in range(6)
    ])
    with zipfile.ZipFile(io.BytesIO(archive)) as z:
        assert gate.junit(z, 'junit.xml', 6, [{'id': test_id, 'min_cases': 6}]) == 6


def test_duplicate_parameterized_junit_identity_must_not_inflate_required_minimum():
    test_id = 'tests.test_data_integrity::test_process_death_at_each_acceptance_cutpoint'
    classname, function = test_id.split('::', 1)
    archive = _single_junit_zip([
        f'<testcase classname="{classname}" name="{function}[0]" />'
        for _ in range(6)
    ])
    with zipfile.ZipFile(io.BytesIO(archive)) as z:
        with pytest.raises(gate.Rejected, match='duplicate_junit_testcase_identity'):
            gate.junit(z, 'junit.xml', 6, [{'id': test_id, 'min_cases': 6}])


@pytest.mark.parametrize('missing', ['classname', 'name'])
def test_junit_without_complete_case_identity_is_rejected(missing):
    test_id = 'tests.test_data_integrity::test_process_death_at_each_acceptance_cutpoint'
    classname, function = test_id.split('::', 1)
    rows = [f'<testcase classname="{classname}" name="{function}[{i}]" />'
            for i in range(6)]
    rows[0] = rows[0].replace(f' {missing}="' + (classname if missing == 'classname' else function + '[0]') + '"', '')
    archive = _single_junit_zip(rows)
    with zipfile.ZipFile(io.BytesIO(archive)) as z:
        with pytest.raises(gate.Rejected, match='junit_testcase_identity_missing'):
            gate.junit(z, 'junit.xml', 6, [{'id': test_id, 'min_cases': 6}])


# ─── Обсяг витримки (аудит CI 13.12 №2, рецензія PR 189): smoke доводить PR лише тоді, коли сам перевіряльник, перерахувавши
#     зміни base..head, бачить, що витримка їх не міряє; main — завжди повні 1800 с; повна витримка приймається скрізь. ───
PAGES_ONLY = ['web/css/site.css', 'docs/MAP.md']


def _scoped(meta, directory, policy, changed):
    import inspect
    assert 'changed_paths' in inspect.signature(gate.verify_manifest).parameters, 'перевіряльник не рахує обсяг змін'
    with patch.object(gate, 'media_report_at', return_value=MEDIA_REPORT, create=True):
        return gate.verify_manifest(meta, directory, policy, HEAD, BASE, EVIDENCE_POLICY, REQUIRED_TESTS, CATALOG_RAW,
                                    source_locks=SOURCE_LOCKS, changed_paths=changed)


def _with_smoke(state, *, duration=8.2, n=24):
    meta, policy, directory, contents = copy.deepcopy(state[0]), copy.deepcopy(state[1]), state[2], copy.deepcopy(state[3])
    assert hasattr(gate, 'SOAK_FLOORS'), 'перевіряльник не знає профілю smoke'
    policy['smoke'] = {'minimum_duration_s': 8, 'minimum_accepted': 24}
    d = json.loads(contents['soak']['soak-evidence.json'])
    d.update(profile='smoke', accepted_leads=n, observed_duration_s=duration, api_latency_samples_ms=[1.] * n,
             rss_sample_epochs_kib=[[30000] * 2, [30100] * 2], child_rss_sample_epochs_kib=[[0] * 2, [0] * 2],
             child_process_sample_epochs=[[0] * 2, [0] * 2], rss_peak_kib=30100, rss_growth_max_kib=0,
             tree_vm_rss_sum_peak_kib=30100, observed_child_processes_peak=0,
             outbox={'leads': n, 'pending': 0, 'delivered': n, 'failed': 0})
    d['crm'].update(observed_distinct_leads=n, total_webhook_attempts=n, http_status_counts={'200': n})
    contents['soak']['soak-evidence.json'] = json.dumps(d).encode()
    path = directory / 'soak.zip'; path.write_bytes(pack(contents['soak']))
    meta['artifacts']['soak']['sha256'] = sha(path.read_bytes())
    return meta, policy, directory


def test_a_short_soak_certifies_a_pull_request_only_when_the_verifier_itself_finds_nothing_it_measures(state):
    meta, policy, directory = _with_smoke(state)
    result = _scoped(meta, directory, policy, PAGES_ONLY)
    assert result['status'] == 'PASS' and result['soak']['profile'] == 'smoke'
    for changed in (PAGES_ONLY + ['server/app.py'], ['requirements.txt'], ['web/js/data.js'], None):   # None — переліку немає
        with pytest.raises(gate.Rejected, match='soak_head_profile'):
            _scoped(meta, directory, policy, changed)


def test_main_is_never_certified_by_a_short_soak(state):
    def to_main(meta):
        meta = copy.deepcopy(meta)
        meta['target'] = {'kind': 'push', 'pr_number': None, 'ref': EVIDENCE_POLICY['main_ref']}
        del meta['artifacts']['baseline']
        for run in meta['runs'].values():
            run['event'] = 'push'
            run['jobs'].pop('Independent exact-main make gate (no main mutation)', None)
        return meta
    full_meta, full_policy, full_dir, _ = state                     # контроль: та сама ціль main з повною витримкою — PASS
    assert _scoped(to_main(full_meta), full_dir, full_policy, PAGES_ONLY)['status'] == 'PASS'
    meta, policy, directory = _with_smoke(state)
    with pytest.raises(gate.Rejected, match='soak_head_profile'):
        _scoped(to_main(meta), directory, policy, PAGES_ONLY)


def test_a_full_soak_still_certifies_a_pull_request_that_only_needed_the_short_one(state):
    meta, policy, directory, _ = state
    assert _scoped(meta, directory, policy, PAGES_ONLY)['soak']['profile'] == 'soak'


@pytest.mark.parametrize('duration,n,budget', [(7.9, 24, 1), (8.2, 23, 1)], ids=['short', 'few'])
def test_a_diluted_budget_cannot_lower_the_short_soak_floor(state, duration, n, budget):
    meta, policy, directory = _with_smoke(state, duration=duration, n=n)
    policy['smoke'] = {'minimum_duration_s': budget, 'minimum_accepted': budget}
    with pytest.raises(gate.Rejected):
        _scoped(meta, directory, policy, PAGES_ONLY)


def test_scope_comes_from_git_and_an_unknown_range_demands_the_full_soak():
    assert hasattr(gate, 'soak_profile'), 'перевіряльник не рахує обсяг сам'
    assert gate.soak_profile('pull_request', '0' * 40, '1' * 40) == 'soak'          # git не знає таких комітів — повна
    assert gate.soak_profile('push', BASE, HEAD, PAGES_ONLY) == 'soak'
    assert gate.soak_profile('pull_request', BASE, HEAD, PAGES_ONLY) == 'smoke'
