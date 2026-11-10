"""Aliyun SIP call backend: same state machine as managed_calls, aliyun CLI origination.

States stay identical (queued/dialing/connected/uncertain/ended/failed) so the
console UI, /api/call polling and event delivery keep working unchanged. The
media bridge (aliyun voice channel -> LiveKit room) is documented in
docs/ALIYUN_SIP.md; hangup is callback-driven because smart-call exposes no
direct hangup API, so hang_up here only ends the local lifecycle.
"""
import os
import re
import time
import uuid

from aliyun_cli import AliyunCliError, extract_field, run_cli
from managed_calls import LOCK, active, connect, get, transition

# Codec mask 5 = alaw,ulaw (G.711); jitt_buffer=1 enables RTP de-jitter.
SIP_CODEC_ALAW_ULAW = 5
BARGE_IN_MS = int(os.getenv('PV_ALIYUN_BARGE_IN_MS', '300'))  # 全双工打断：累计说话 300ms 即打断


def smart_call_params(number, call_id):
    return {
        'called_number': number,
        'called_show_number': os.getenv('PV_ALIYUN_SHOW_NUMBER') or None,
        'voice_code': os.getenv('PV_ALIYUN_VOICE_CODE') or None,
        # Low-latency duplex knobs: allow interruption, early-media ASR.
        'action_code_break': True,
        'action_code_time_break': BARGE_IN_MS,
        'early_media_asr': True,
        # Echoed in callbacks so events can be correlated with this call id.
        'dynamic_id': call_id,
    }


def dry_run_enabled():
    return os.getenv('PV_ALIYUN_DRY_RUN', '') in ('1', 'true', 'True')


def configure_sip_exten(exten_number=None, password=None, area_code=None, exten_type=None):
    """One-shot SIP handset provisioning through `aliyun dyvmsapi clink-create-exten`."""
    params = {
        'enterprise_id': os.getenv('PV_ALIYUN_ENTERPRISE_ID') or None,
        'exten_number': exten_number or os.getenv('PV_ALIYUN_EXTEN_NUMBER') or None,
        'password': password or os.getenv('PV_ALIYUN_EXTEN_PASSWORD') or None,
        'area_code': area_code or os.getenv('PV_ALIYUN_AREA_CODE', '021'),
        'type': exten_type or os.getenv('PV_ALIYUN_EXTEN_TYPE', '1'),
        'allow': SIP_CODEC_ALAW_ULAW,
        'is_direct': 1,
        'jitt_buffer': 1,
    }
    return run_cli('dyvmsapi', 'clink-create-exten', params, dry_run=dry_run_enabled())


def list_sip_extens(limit=50):
    return run_cli('dyvmsapi', 'clink-list-extens',
                   {'enterprise_id': os.getenv('PV_ALIYUN_ENTERPRISE_ID') or None,
                    'limit': min(max(limit, 10), 100)}, dry_run=dry_run_enabled())


def dial(number, call_id, allowed, snapshot=None):
    if not re.fullmatch(r'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}', str(call_id)):
        return 400, {'error': '无效的拨号请求编号'}
    if number not in allowed or not re.fullmatch(r'1[0-9]{10}', str(number)):
        return 400, {'error': '号码不在允许名单中'}
    with LOCK:
        previous = get(call_id)
        if previous:
            if previous['number'] != number:
                return 409, {'error': '请求编号与号码不一致'}
            return 200, previous  # A retry can never originate a second call.
        if active():
            return 409, {'error': '线路忙，请等待当前电话结束'}
        now = time.time()
        with connect() as db:
            db.execute('INSERT INTO calls VALUES(?,?,?,?,?,?)', (call_id, number, 'queued', 'submitted', now, now))
            transition(db, call_id, 'queued', 'submitted')
        try:
            response = run_cli('dyvmsapi', 'smart-call', smart_call_params(number, call_id),
                               binary=os.getenv('PV_ALIYUN_CLI', 'aliyun'), dry_run=dry_run_enabled())
        except AliyunCliError:
            # The request may still have been accepted; never redial on top of it.
            with connect() as db:
                transition(db, call_id, 'uncertain', 'aliyun_result_unknown')
            return 202, get(call_id)
        provider_id = extract_field(response, ('call_id', 'CallId', 'callId'))
        with connect() as db:
            transition(db, call_id, 'dialing', 'submitted' if not dry_run_enabled() else 'dry_run')
        if provider_id:
            with connect() as db:
                db.execute('UPDATE calls SET reason=? WHERE id=?', ('provider:' + provider_id, call_id))
        return 202, get(call_id)


def active_call_id():
    """First active call id, for console UI paths that carry no request id."""
    with LOCK, connect() as db:
        row = db.execute(
            "SELECT id FROM calls WHERE state IN ('queued','dialing','connected','uncertain') "
            'ORDER BY created DESC LIMIT 1').fetchone()
        return row['id'] if row else None


def hang_up(call_id):
    """smart-call has no hangup API; callback-driven end marks the lifecycle here."""
    with LOCK:
        record = get(call_id)
        if not record:
            return 404, {'error': '通话不存在'}
        if record['state'] in ('queued', 'dialing', 'connected', 'uncertain'):
            with connect() as db:
                transition(db, call_id, 'ended', 'hangup_requested')
        return 200, {'ok': True}


def monitor_once():
    """Poll aliyun call detail for active calls; provider errors never imply ended."""
    with LOCK, connect() as db:
        pending = db.execute(
            "SELECT * FROM calls WHERE state IN ('queued','dialing','connected','uncertain')").fetchall()
    for record in pending:
        if record['state'] == 'queued' and time.time() - record['created'] > 20:
            with LOCK, connect() as db:
                transition(db, record['id'], 'failed', 'not_submitted')
            continue
        if record['state'] == 'queued':
            continue
        if time.time() - record['created'] > 60:
            # Ringing/submit never confirmed (or uncertain without a provider id):
            # free the line instead of blocking forever.
            with LOCK, connect() as db:
                transition(db, record['id'], 'failed', 'aliyun_stale')
            continue
        if dry_run_enabled():
            # Dry runs never reach a provider; complete the lifecycle locally.
            with LOCK, connect() as db:
                transition(db, record['id'], 'ended', 'dry_run_complete')
            continue
        provider_id = (record['reason'] or '').removeprefix('provider:')
        if not provider_id or provider_id.startswith('aliyun_') or record['reason'] == 'hangup_requested':
            continue  # Nothing provider-side to correlate for this record.
        try:
            detail = run_cli('dyvmsapi', 'query-call-detail-by-call-id',
                             {'call_id': provider_id, 'callee_number': record['number'], 'task_id': record['id']},
                             binary=os.getenv('PV_ALIYUN_CLI', 'aliyun'),
                             dry_run=dry_run_enabled())
        except AliyunCliError:
            continue  # Fail closed: an unavailable provider is not an ended call.
        state = (extract_field(detail, ('state', 'Status', 'call_state')) or '').lower()
        mapped = {'connected': 'connected', 'answered': 'connected', 'ringing': 'dialing',
                  'ended': 'ended', 'finished': 'ended', 'failed': 'failed'}.get(state)
        if mapped is None:
            # Unknown provider state: never leave a record active on guesses.
            with LOCK, connect() as db:
                transition(db, record['id'], 'failed', 'aliyun_unknown_state:' + state[:24])
            continue
        with LOCK, connect() as db:
            current = db.execute('SELECT state FROM calls WHERE id=?', (record['id'],)).fetchone()
        # Re-read under LOCK: hang_up may have ended this call while the provider answered.
        if not current or current['state'] not in ('queued', 'dialing', 'connected', 'uncertain'):
            continue
        if mapped != current['state']:
            with LOCK, connect() as db:
                transition(db, record['id'], mapped, 'aliyun_' + state)


def start_monitor():
    import threading

    def run():
        while True:
            try:
                monitor_once()
            except Exception:
                pass  # Next loop rechecks; never infer success from errors.
            time.sleep(5)

    threading.Thread(target=run, daemon=True, name='aliyun-call-status').start()
