import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'services/phone-console'))
import managed_calls
import aliyun_calls
from aliyun_cli import AliyunCliError, build_command, extract_field, parse_json

CALL_ID = '12345678-1234-5678-1234-567812345678'


class IsolatedDbTest(unittest.TestCase):
    """Same fixture pattern as test_phone_managed: patch the sqlite path."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = patch.object(managed_calls, 'DB', Path(self.temp.name) / 'calls.sqlite3')
        self.db.start()

    def tearDown(self):
        self.db.stop()
        self.temp.cleanup()


class CommandTest(unittest.TestCase):
    def test_flags_kebab_bool_and_none_drop(self):
        command = build_command('aliyun', 'dyvmsapi', 'smart-call',
                                {'called_number': '13800000000', 'action_code_break': True,
                                 'early_media_asr': False, 'voice_code': None}, dry_run=True)
        self.assertEqual(command[:3], ['aliyun', 'dyvmsapi', 'smart-call'])
        self.assertIn('--called-number', command)
        self.assertEqual(command[command.index('--action-code-break') + 1], 'true')
        self.assertEqual(command[command.index('--early-media-asr') + 1], 'false')
        self.assertNotIn('--voice-code', command)
        self.assertIn('--cli-dry-run', command)

    def test_parse_json_and_field_lookup(self):
        self.assertEqual(parse_json('{"Data":{"CallId":"c1"}}'), {'Data': {'CallId': 'c1'}})
        self.assertIsNone(parse_json('DRY-RUN MODE: no json here'))
        self.assertIsNone(parse_json(''))
        self.assertEqual(extract_field({'Data': {'CallId': 'c1'}}, ('call_id', 'CallId')), 'c1')
        self.assertIsNone(extract_field({'x': 1}, ('call_id',)))


class DialTest(IsolatedDbTest):

    def test_validation_matches_managed_contract(self):
        status, body = aliyun_calls.dial('13800000000', 'not-a-uuid', {'13800000000'})
        self.assertEqual(status, 400)
        status, body = aliyun_calls.dial('10086', CALL_ID, {'13800000000'})
        self.assertEqual(status, 400)
        status, body = aliyun_calls.dial('13900000000', CALL_ID, {'13800000000'})
        self.assertEqual(status, 400)

    @patch.dict(os.environ, {'PV_ALIYUN_ENTERPRISE_ID': '1', 'PV_ALIYUN_SHOW_NUMBER': 'x',
                             'PV_ALIYUN_VOICE_CODE': 'vc', 'PV_ALIYUN_DRY_RUN': '1'})
    def test_dial_success_records_low_latency_params(self):
        captured = {}

        def fake_run(product, api, params, binary='aliyun', dry_run=False, timeout=20.0):
            captured.update(product=product, api=api, params=params, dry_run=dry_run)
            return {'Data': {'CallId': 'call-xyz'}}

        with patch.object(aliyun_calls, 'run_cli', fake_run):
            status, record = aliyun_calls.dial('13800000000', CALL_ID, {'13800000000'})
        self.assertEqual(status, 202)
        self.assertEqual((captured['product'], captured['api']), ('dyvmsapi', 'smart-call'))
        self.assertTrue(captured['dry_run'])
        self.assertTrue(captured['params']['action_code_break'])
        self.assertEqual(captured['params']['action_code_time_break'], aliyun_calls.BARGE_IN_MS)
        self.assertTrue(captured['params']['early_media_asr'])
        self.assertEqual(captured['params']['dynamic_id'], CALL_ID)
        self.assertEqual(record['state'], 'dialing')

    @patch.dict(os.environ, {'PV_ALIYUN_DRY_RUN': '1'})
    def test_dial_cli_failure_is_uncertain_never_redial(self):
        def failing_run(*args, **kwargs):
            raise AliyunCliError('boom')

        with patch.object(aliyun_calls, 'run_cli', failing_run):
            status, record = aliyun_calls.dial('13800000000', CALL_ID, {'13800000000'})
        self.assertEqual(status, 202)
        self.assertEqual(record['state'], 'uncertain')
        # The same request id never originates a second call (200 = existing record).
        with patch.object(aliyun_calls, 'run_cli', failing_run):
            status, record = aliyun_calls.dial('13800000000', CALL_ID, {'13800000000'})
        self.assertEqual(status, 200)
        self.assertEqual(record['state'], 'uncertain')
        # A different number under the same request id is rejected outright.
        status, body = aliyun_calls.dial('13900000000', CALL_ID, {'13800000000', '13900000000'})
        self.assertEqual(status, 409)

    @patch.dict(os.environ, {'PV_ALIYUN_DRY_RUN': '1'})
    def test_retry_same_request_id_returns_existing(self):
        with patch.object(aliyun_calls, 'run_cli', lambda *a, **k: {'Data': {'CallId': 'c'}}):
            aliyun_calls.dial('13800000000', CALL_ID, {'13800000000'})
            status, record = aliyun_calls.dial('13800000000', CALL_ID, {'13800000000'})
        self.assertEqual(status, 200)
        self.assertEqual(record['state'], 'dialing')

    def test_hangup_only_touches_own_call(self):
        status, body = aliyun_calls.hang_up(CALL_ID)
        self.assertEqual(status, 404)
        with patch.object(aliyun_calls, 'run_cli', lambda *a, **k: None), \
             patch.dict(os.environ, {'PV_ALIYUN_DRY_RUN': '1'}):
            aliyun_calls.dial('13800000000', CALL_ID, {'13800000000'})
        status, body = aliyun_calls.hang_up(CALL_ID)
        self.assertEqual(status, 200)
        self.assertEqual(aliyun_calls.get(CALL_ID)['state'], 'ended')


class MonitorTest(IsolatedDbTest):

    @patch.dict(os.environ, {'PV_ALIYUN_DRY_RUN': '1'})
    def test_dry_run_call_completes_without_provider(self):
        with patch.object(aliyun_calls, 'run_cli', lambda *a, **k: {'Data': {'CallId': 'c'}}):
            aliyun_calls.dial('13800000000', CALL_ID, {'13800000000'})
        with patch.object(aliyun_calls, 'run_cli', lambda *a, **k: {'state': 'connected'}):
            aliyun_calls.monitor_once()
        self.assertEqual(aliyun_calls.get(CALL_ID)['state'], 'ended')

    @patch.dict(os.environ, {'PV_ALIYUN_DRY_RUN': '0'})
    def test_provider_error_fails_closed(self):
        def fail(*args, **kwargs):
            raise AliyunCliError('provider down')

        import managed_calls
        now = __import__('time').time()
        with managed_calls.connect() as db:
            db.execute('INSERT INTO calls VALUES(?,?,?,?,?,?)',
                       (CALL_ID, '13800000000', 'dialing', 'provider:call-9', now, now))
        with patch.object(aliyun_calls, 'run_cli', fail):
            aliyun_calls.monitor_once()
        self.assertEqual(aliyun_calls.get(CALL_ID)['state'], 'dialing')

    @patch.dict(os.environ, {'PV_ALIYUN_DRY_RUN': '0'})
    def test_provider_state_maps(self):
        import managed_calls
        now = __import__('time').time()
        with managed_calls.connect() as db:
            db.execute('INSERT INTO calls VALUES(?,?,?,?,?,?)',
                       (CALL_ID, '13800000000', 'dialing', 'provider:call-9', now, now))
        with patch.object(aliyun_calls, 'run_cli', lambda *a, **k: {'state': 'answered'}):
            aliyun_calls.monitor_once()
        self.assertEqual(aliyun_calls.get(CALL_ID)['state'], 'connected')


class BackendSelectionTest(unittest.TestCase):
    def _server(self, backend):
        import importlib
        os.environ['PHONE_DIAL_BACKEND'] = backend
        sys.modules.pop('server', None)
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'services/phone-console'))
        module = importlib.import_module('server')
        return module

    def test_default_backend_is_asterisk(self):
        module = self._server('asterisk')
        self.assertIs(module.dial_backend(), module.managed_calls)
        self.assertEqual(module.DIAL_BACKEND, 'asterisk')

    def test_aliyun_backend_selected(self):
        module = self._server('aliyun_sip')
        import aliyun_calls
        self.assertIs(module.dial_backend(), aliyun_calls)

    def test_both_backends_share_dial_contract(self):
        import inspect
        module = self._server('asterisk')
        managed = module.managed_calls
        for name in ('dial', 'get', 'active'):
            self.assertTrue(hasattr(aliyun_calls, name), name)
        self.assertEqual(len(inspect.signature(managed.dial).parameters), 4)
        self.assertLessEqual(len(inspect.signature(aliyun_calls.dial).parameters), 4)




@unittest.skipIf(not shutil.which(os.getenv('PV_ALIYUN_CLI', 'aliyun')), 'aliyun CLI 未安装')
class RealCliDryRunTest(IsolatedDbTest):
    """Real `aliyun dyvmsapi --cli-dry-run`: full command construction, no API call, no credentials."""

    def test_real_smart_call_dry_run_dial_to_ended(self):
        with patch.dict(os.environ, {
            'PV_ALIYUN_DRY_RUN': '1', 'PV_ALIYUN_ENTERPRISE_ID': '1100000123',
            'PV_ALIYUN_SHOW_NUMBER': '50000000000', 'PV_ALIYUN_VOICE_CODE': 'vc-e2e',
        }):
            status, record = aliyun_calls.dial('13800000000', CALL_ID, {'13800000000'})
            self.assertEqual(status, 202)
            self.assertEqual(record['state'], 'dialing')
            aliyun_calls.monitor_once()
            self.assertEqual(aliyun_calls.get(CALL_ID)['state'], 'ended')

    def test_real_configure_sip_exten_dry_run(self):
        with patch.dict(os.environ, {
            'PV_ALIYUN_DRY_RUN': '1', 'PV_ALIYUN_ENTERPRISE_ID': '1100000123',
            'PV_ALIYUN_EXTEN_NUMBER': '8001', 'PV_ALIYUN_EXTEN_PASSWORD': 'x' * 12,
            'PV_ALIYUN_AREA_CODE': '021', 'PV_ALIYUN_EXTEN_TYPE': '1',
        }):
            response = aliyun_calls.configure_sip_exten()
            self.assertTrue(response is None or isinstance(response, dict))


if __name__ == '__main__':
    unittest.main()


class MonitorLifecycleRegressionTest(IsolatedDbTest):
    """审查发现的 P1 回归：connected 轮询、挂断竞态、未知状态、60s 兜底。"""

    def insert(self, state, reason, created_offset=0):
        import managed_calls
        import time as _time
        now = _time.time() - created_offset
        with managed_calls.connect() as db:
            db.execute('INSERT INTO calls VALUES(?,?,?,?,?,?)',
                       (CALL_ID, '13800000000', state, reason, now, now))

    def test_connected_call_polls_to_ended(self):
        self.insert('connected', 'provider:call-9')
        with patch.dict(os.environ, {'PV_ALIYUN_DRY_RUN': '0'}), \
             patch.object(aliyun_calls, 'run_cli', lambda *a, **k: {'state': 'finished'}):
            aliyun_calls.monitor_once()
        self.assertEqual(aliyun_calls.get(CALL_ID)['state'], 'ended')

    def test_hangup_during_provider_query_never_resurrects(self):
        self.insert('dialing', 'provider:call-9')
        real_run = aliyun_calls.run_cli

        def hangup_mid_query(*args, **kwargs):
            aliyun_calls.hang_up(CALL_ID)          # 查询期间操作员挂断
            return {'state': 'answered'}           # provider 说已接通

        with patch.dict(os.environ, {'PV_ALIYUN_DRY_RUN': '0'}), \
             patch.object(aliyun_calls, 'run_cli', hangup_mid_query):
            aliyun_calls.monitor_once()
        self.assertEqual(aliyun_calls.get(CALL_ID)['state'], 'ended')  # 不复活为 connected

    def test_unknown_provider_state_fails_not_stuck(self):
        self.insert('dialing', 'provider:call-9')
        with patch.dict(os.environ, {'PV_ALIYUN_DRY_RUN': '0'}), \
             patch.object(aliyun_calls, 'run_cli', lambda *a, **k: {'state': 'busy'}):
            aliyun_calls.monitor_once()
        record = aliyun_calls.get(CALL_ID)
        self.assertEqual(record['state'], 'failed')
        self.assertIn('unknown_state', record['reason'])

    def test_uncertain_without_provider_id_times_out(self):
        self.insert('uncertain', 'aliyun_result_unknown', created_offset=70)
        with patch.dict(os.environ, {'PV_ALIYUN_DRY_RUN': '0'}):
            aliyun_calls.monitor_once()
        record = aliyun_calls.get(CALL_ID)
        self.assertEqual(record['state'], 'failed')
        self.assertEqual(record['reason'], 'aliyun_stale')

    def test_dial_busy_when_active(self):
        self.insert('dialing', 'provider:call-9')
        with patch.dict(os.environ, {'PV_ALIYUN_DRY_RUN': '1'}):
            status, body = aliyun_calls.dial('13800000001', CALL_ID[:-1] + '2', {'13800000001'})
        self.assertEqual(status, 409)
