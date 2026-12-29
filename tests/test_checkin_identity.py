"""Offline, non-interactive safety tests for check-in identity and UI readiness."""
import contextlib
import importlib.util
import io
import os
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch
from xml.sax.saxutils import escape
import hashlib
import json
import struct
from types import ModuleType, SimpleNamespace


REPO_ROOT = Path(__file__).resolve().parents[1]
os.chdir(REPO_ROOT)
_EVIDENCE_TMP = tempfile.TemporaryDirectory(prefix='ncat-checkin-tests-')
os.environ['EVIDENCE_DIR'] = _EVIDENCE_TMP.name
_spec = importlib.util.spec_from_file_location('checkin_evidence_under_test', REPO_ROOT / 'scripts/checkin-evidence.py')
checkin = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(checkin)
checkin.EXPECTED_USER = 'synthetic-bot@bot.cue.im'
probe = checkin.p


def xml_node(resource_id, text='', extra=''):
    return f'<node resource-id="app:id/{resource_id}" text="{escape(text)}" {extra}/>'


def account_page(user_label, status='今日签到', extra=''):
    return ET.fromstring(
        '<hierarchy>'
        + xml_node('txt_user', user_label)
        + xml_node('txt_accelerate', status,
                   'enabled="true" visible-to-user="true" clickable="true" bounds="[20,20][250,80]"')
        + extra
        + '</hierarchy>'
    )


def signin_page(status='点击签到'):
    return ET.fromstring(
        '<hierarchy><node resource-id="app:id/btn_confirm_checkin" text="' + escape(status) + '" '
        'class="android.widget.Button" enabled="true" visible-to-user="true" '
        'clickable="true" bounds="[20,1000][220,1070]"/></hierarchy>'
    )


def login_page(account='', extra=''):
    return ET.fromstring(
        '<hierarchy>'
        + xml_node('txt_account', account)
        + xml_node('txt_pwd', '')
        + xml_node('btn_confirm', '登录', 'enabled="true" visible-to-user="true" bounds="[0,0][20,20]"')
        + extra
        + '</hierarchy>'
    )


class CheckinIdentityTests(unittest.TestCase):
    def setUp(self):
        checkin.USERNAME = checkin.EXPECTED_USER
        self.expected_hash = patch.object(checkin, 'EXPECTED_USER_SHA256', hashlib.sha256(checkin.EXPECTED_USER.casefold().encode()).hexdigest())
        self.expected_hash.start()
        self.addCleanup(self.expected_hash.stop)
        self.overlay = patch.object(checkin, 'dismiss_immersive_confirmation', return_value=False)
        self.overlay.start()
        self.addCleanup(self.overlay.stop)
        checkin.PASSWORD = 'mock-only-not-a-real-secret'
        checkin.AUTHENTICATED = False
        checkin.EXPECTED_ACCOUNT_VERIFIED_THIS_RUN = False
        checkin.LOGIN_USERNAME_VERIFIED_THIS_RUN = False
        checkin.OCR_LOGIN_FORM_PATH = None
        checkin.INITIAL_STATUS_AVAILABLE = False
        checkin.ATTEMPTED_SERVERS.clear()
        checkin.CURRENT_LINE_UNVERIFIED = False
        checkin.IDENTITY_BLOCKED = False
        checkin.CHECKIN_MODE = 'checkin'
        checkin.SUMMARY_MODE = 'checkin'
        checkin.SUMMARY_IDENTITY_STATUS = 'UNKNOWN'
        checkin.SUMMARY_TODAY_STATUS = 'NOT_READ'
        checkin.SUMMARY_ATTEMPTED_ROUTES.clear()
        checkin.ENTRY_CLICK_ATTEMPTED = False
        checkin.CONFIRM_CLICK_ATTEMPTED = False
        checkin.SUMMARY_RESULT_CODE = 'NOT_STARTED'
        checkin.APP_UI_MY_TAB_NAV_REASON = 'NOT_ATTEMPTED'
        checkin.PRIVATE_OCR_LAST_STATUS = 'NOT_RUN'
        checkin.APP_UI_PUBLIC_DIAGNOSTIC = 'UNAVAILABLE'

    def run_with_mock_app(self, mode, ui, state, summary_name):
        summary = Path(_EVIDENCE_TMP.name) / summary_name
        summary.write_text('', encoding='utf-8')
        env = {
            'NCAT_USERNAME': checkin.EXPECTED_USER,
            'NCAT_PASSWORD': 'mock-only-not-a-real-secret',
            'GITHUB_STEP_SUMMARY': str(summary),
        }
        if mode is not None:
            env['CHECKIN_MODE'] = mode
        with patch.dict(os.environ, env, clear=True), \
             patch.object(probe, 'adb') as adb, \
             patch.object(probe, 'node_tap') as tap, \
             patch.object(checkin, 'wait_for_account_ui', return_value=(ui, state)) as wait_ui, \
             patch.object(checkin, 'select_startup_route', return_value=False), \
             patch.object(checkin, 'open_settings_from_account') as settings, \
             patch.object(checkin, 'evidence') as evidence, \
             patch.object(checkin, 'capture_private_screenshot') as private_screenshot, \
             patch.object(checkin.time, 'sleep'):
            with contextlib.redirect_stdout(io.StringIO()):
                result = checkin.run()
            calls = {
                'adb': adb.call_count,
                'tap': tap.call_count,
                'wait': wait_ui.call_count,
                'settings': settings.call_count,
                'evidence': evidence.call_count,
                'private_screenshot': private_screenshot.call_count,
            }
        return result, summary.read_text(encoding='utf-8').splitlines(), calls

    def test_existing_session_needs_visible_email_or_stops(self):
        expected = account_page(checkin.EXPECTED_USER)
        nickname_only = account_page('文艺的雪糕')
        other_email = account_page('昵称', extra=xml_node('label_email', 'other@example.invalid'))
        mixed_emails = account_page(checkin.EXPECTED_USER, extra=xml_node('label_email', 'other@example.invalid'))

        self.assertEqual(checkin.classify_account_ui(expected), 'AUTHENTICATED_EXPECTED')
        self.assertTrue(checkin.authenticated_account_screen(expected))
        self.assertEqual(checkin.classify_account_ui(nickname_only), 'AUTHENTICATED_IDENTITY_UNVERIFIED')
        self.assertEqual(checkin.classify_account_ui(other_email), 'AUTHENTICATED_OTHER_ACCOUNT')
        self.assertEqual(checkin.classify_account_ui(mixed_emails), 'AUTHENTICATED_OTHER_ACCOUNT')

        checkin.AUTHENTICATED = True
        checkin.INITIAL_STATUS_AVAILABLE = True
        with patch.object(probe, 'node_tap') as tap, patch.object(probe, 'adb') as adb:
            with contextlib.redirect_stdout(io.StringIO()):
                result = checkin.attempt_on_server('精品3', nickname_only)
            self.assertEqual(result, 1)
            tap.assert_not_called()
            adb.assert_not_called()

    def test_fresh_login_input_can_bind_a_nickname_only_page_for_this_run(self):
        form = login_page()
        form_with_expected = login_page(checkin.EXPECTED_USER)
        nickname_page = account_page('文艺的雪糕')
        with patch.object(probe, 'node_tap') as tap, \
             patch.object(probe, 'send_text') as send_text, \
             patch.object(probe, 'adb') as adb, \
             patch.object(probe, 'read_ui', side_effect=[form_with_expected, form_with_expected, nickname_page]):
            ui, state = checkin.login_expected_account(form, 'LOGIN_FORM')

        self.assertIs(ui, nickname_page)
        self.assertEqual(state, 'AUTHENTICATED_EXPECTED')
        self.assertTrue(checkin.LOGIN_USERNAME_VERIFIED_THIS_RUN)
        self.assertTrue(checkin.EXPECTED_ACCOUNT_VERIFIED_THIS_RUN)
        typed_values = [call.args[0] for call in send_text.call_args_list]
        self.assertTrue(typed_values and typed_values[0] == checkin.EXPECTED_USER)
        self.assertEqual(len(typed_values), 2)
        self.assertTrue(any(call.args[0].get('resource-id', '').endswith(':id/btn_confirm') for call in tap.call_args_list))
        self.assertTrue(adb.called)

        # The verified-in-this-run identity survives a route returning only the nickname,
        # but never overrides a newly visible different email.
        self.assertTrue(checkin.authenticated_account_screen(nickname_page))
        other_email = account_page('文艺的雪糕', extra=xml_node('label_email', 'other@example.invalid'))
        self.assertEqual(checkin.classify_account_ui(other_email), 'AUTHENTICATED_OTHER_ACCOUNT')
        self.assertFalse(checkin.authenticated_account_screen(other_email))

    def test_other_email_after_login_stops_even_after_username_was_confirmed(self):
        form = login_page()
        form_with_expected = login_page(checkin.EXPECTED_USER)
        other_page = account_page('文艺的雪糕', extra=xml_node('label_email', 'other@example.invalid'))
        with patch.object(probe, 'node_tap'), \
             patch.object(probe, 'send_text'), \
             patch.object(probe, 'adb'), \
             patch.object(probe, 'read_ui', side_effect=[form_with_expected, form_with_expected, other_page]):
            ui, state = checkin.login_expected_account(form, 'LOGIN_FORM')

        self.assertIsNone(ui)
        self.assertEqual(state, 'AUTHENTICATED_OTHER_ACCOUNT')
        self.assertTrue(checkin.LOGIN_USERNAME_VERIFIED_THIS_RUN)
        self.assertFalse(checkin.EXPECTED_ACCOUNT_VERIFIED_THIS_RUN)

    def test_other_email_blocks_network_error_route_retry(self):
        other_page = account_page('昵称', extra=xml_node('label_email', 'other@example.invalid'))
        self.assertTrue(checkin.block_on_other_email(other_page))
        with patch.object(checkin, 'network_io_error') as network_error, \
             patch.object(checkin, 'persistent_status_after_attempt') as persistent_status:
            with contextlib.redirect_stdout(io.StringIO()):
                result = checkin.retry_decision_after_network_error('精品3', other_page)
        self.assertEqual(result, 1)
        network_error.assert_not_called()
        persistent_status.assert_not_called()

    def test_persistent_profile_status_ignores_success_toast_without_signed_button(self):
        profile = account_page(
            checkin.EXPECTED_USER, status='今日签到', extra=xml_node('toast', '签到成功')
        )
        with patch.object(checkin, 'read_authenticated_account_screen', return_value=profile), \
             patch.object(checkin, 'evidence'), \
             contextlib.redirect_stdout(io.StringIO()):
            status, observed = checkin.persistent_status_after_attempt('精品3', timeout=1)

        self.assertIs(observed, profile)
        self.assertEqual(status, 'AVAILABLE')
        self.assertEqual(checkin.SUMMARY_TODAY_STATUS, 'AVAILABLE')

    def test_prefilled_or_mismatched_username_never_submits(self):
        prefilled = login_page(checkin.EXPECTED_USER)
        with patch.object(probe, 'node_tap') as tap, patch.object(probe, 'send_text') as send_text:
            with contextlib.redirect_stdout(io.StringIO()):
                ui, _ = checkin.login_expected_account(prefilled, 'LOGIN_FORM')
            self.assertIsNone(ui)
            send_text.assert_not_called()
            self.assertFalse(any(call.args[0].get('resource-id', '').endswith(':id/btn_confirm') for call in tap.call_args_list))
            self.assertFalse(checkin.LOGIN_USERNAME_VERIFIED_THIS_RUN)

        form = login_page()
        wrong_readback = login_page('wrong@example.invalid')
        with patch.object(probe, 'node_tap') as tap, \
             patch.object(probe, 'send_text'), \
             patch.object(probe, 'read_ui', return_value=wrong_readback):
            with contextlib.redirect_stdout(io.StringIO()):
                ui, _ = checkin.login_expected_account(form, 'LOGIN_FORM')
            self.assertIsNone(ui)
            self.assertFalse(checkin.LOGIN_USERNAME_VERIFIED_THIS_RUN)
            self.assertFalse(any(call.args[0].get('resource-id', '').endswith(':id/btn_confirm') for call in tap.call_args_list))

        other_email_on_login_page = login_page(extra=xml_node('label_email', 'other@example.invalid'))
        self.assertEqual(checkin.classify_account_ui(other_email_on_login_page), 'OTHER_EMAIL_VISIBLE')
        with patch.object(probe, 'node_tap') as tap, patch.object(probe, 'send_text') as send_text:
            with contextlib.redirect_stdout(io.StringIO()):
                ui, _ = checkin.login_expected_account(other_email_on_login_page, 'OTHER_EMAIL_VISIBLE')
            self.assertIsNone(ui)
            send_text.assert_not_called()
            self.assertFalse(any(call.args[0].get('resource-id', '').endswith(':id/btn_confirm') for call in tap.call_args_list))

    def test_username_is_rechecked_immediately_before_submit(self):
        form = login_page()
        form_with_expected = login_page(checkin.EXPECTED_USER)
        changed_before_submit = login_page('wrong@example.invalid')
        with patch.object(probe, 'node_tap') as tap, \
             patch.object(probe, 'send_text'), \
             patch.object(probe, 'adb'), \
             patch.object(probe, 'read_ui', side_effect=[form_with_expected, changed_before_submit]):
            with contextlib.redirect_stdout(io.StringIO()):
                ui, _ = checkin.login_expected_account(form, 'LOGIN_FORM')
            self.assertIsNone(ui)
            self.assertFalse(any(call.args[0].get('resource-id', '').endswith(':id/btn_confirm') for call in tap.call_args_list))
            self.assertFalse(checkin.EXPECTED_ACCOUNT_VERIFIED_THIS_RUN)

    def test_verify_mode_reads_status_and_exits_before_any_checkin_control(self):
        raw_ui = 'RAW_PAGE_TEXT password=mock-only-not-a-real-secret token=mock-token code=123456'
        expected = account_page(
            checkin.EXPECTED_USER, status='今日签到', extra=xml_node('debug', raw_ui)
        )
        result, summary, calls = self.run_with_mock_app(
            'verify', expected, 'AUTHENTICATED_EXPECTED', 'verify-summary.txt'
        )
        self.assertEqual(result, 0)
        self.assertEqual(calls['tap'], 0)
        self.assertEqual(calls['settings'], 0)
        self.assertEqual(calls['evidence'], 0)
        self.assertEqual(summary, [
            'mode=verify',
            'identity_status=VERIFIED_EXPECTED',
            'today_status=AVAILABLE',
            'attempted_routes=none',
            'entry_click_attempted=no',
            'confirmation_click_attempted=no',
            'result_code=VERIFY_STATUS_AVAILABLE',
            'app_ui_diagnostic=UNAVAILABLE',
        ])
        joined = '\n'.join(summary)
        for forbidden in (
            checkin.EXPECTED_USER, '文艺的雪糕', '今日签到', '点击签到', '登录',
            'RAW_PAGE_TEXT', 'mock-only-not-a-real-secret', 'mock-token', '123456',
        ):
            self.assertNotIn(forbidden, joined)

    def test_verify_mode_already_signed_in_exits_without_route_or_click(self):
        expected = account_page(checkin.EXPECTED_USER, status='已签到')
        result, summary, calls = self.run_with_mock_app(
            'verify', expected, 'AUTHENTICATED_EXPECTED', 'verify-already-signed.txt'
        )
        self.assertEqual(result, 0)
        self.assertEqual(calls['tap'], 0)
        self.assertEqual(calls['settings'], 0)
        self.assertEqual(calls['evidence'], 0)
        self.assertEqual(summary[2], 'today_status=SIGNED_IN')
        self.assertEqual(summary[3], 'attempted_routes=none')
        self.assertEqual(summary[4], 'entry_click_attempted=no')
        self.assertEqual(summary[5], 'confirmation_click_attempted=no')
        self.assertEqual(summary[6], 'result_code=ALREADY_CHECKED_IN')

    def test_verify_mode_unknown_or_other_identity_stops_without_click(self):
        cases = (
            (None, 'UNKNOWN', 'UNKNOWN', 'STOP_APP_UI_UNKNOWN'),
            (account_page('昵称', extra=xml_node('label_email', 'other@example.invalid')),
             'AUTHENTICATED_OTHER_ACCOUNT', 'OTHER_ACCOUNT', 'STOP_IDENTITY_UNVERIFIED'),
        )
        for index, (ui, state, identity_code, result_code) in enumerate(cases):
            with self.subTest(state=state):
                result, summary, calls = self.run_with_mock_app(
                    'verify', ui, state, f'verify-blocked-{index}.txt'
                )
                self.assertEqual(result, 1)
                self.assertEqual(calls['tap'], 0)
                self.assertEqual(calls['settings'], 0)
                self.assertEqual(summary[1], 'identity_status=' + identity_code)
                self.assertEqual(summary[2], 'today_status=NOT_READ')
                self.assertEqual(summary[4], 'entry_click_attempted=no')
                self.assertEqual(summary[5], 'confirmation_click_attempted=no')
                self.assertEqual(summary[6], 'result_code=' + result_code)
                # The wait helper owns the private screenshot on timeout; main must not duplicate it.
                self.assertEqual(calls['private_screenshot'], 0)

    def test_verify_mode_unknown_current_day_status_stops_without_click(self):
        expected = account_page(checkin.EXPECTED_USER, status='Loading')
        result, summary, calls = self.run_with_mock_app(
            'verify', expected, 'AUTHENTICATED_EXPECTED', 'verify-unknown-status.txt'
        )
        self.assertEqual(result, 1)
        self.assertEqual(calls['tap'], 0)
        self.assertEqual(calls['settings'], 0)
        self.assertEqual(calls['evidence'], 0)
        self.assertEqual(summary[2], 'today_status=UNKNOWN')
        self.assertEqual(summary[4], 'entry_click_attempted=no')
        self.assertEqual(summary[5], 'confirmation_click_attempted=no')

    def test_invalid_mode_stops_before_app_or_click(self):
        result, summary, calls = self.run_with_mock_app(
            'unsafe-mode', None, 'UNKNOWN', 'invalid-mode-summary.txt'
        )
        self.assertEqual(result, 1)
        self.assertEqual(calls['adb'], 0)
        self.assertEqual(calls['tap'], 0)
        self.assertEqual(calls['wait'], 0)
        self.assertEqual(summary[0], 'mode=invalid')
        self.assertEqual(summary[4], 'entry_click_attempted=no')
        self.assertEqual(summary[5], 'confirmation_click_attempted=no')
        self.assertNotIn('unsafe-mode', '\n'.join(summary))

    def test_checkin_default_retains_identity_gate(self):
        nickname_only = account_page('文艺的雪糕')
        result, summary, calls = self.run_with_mock_app(
            None, nickname_only, 'AUTHENTICATED_IDENTITY_UNVERIFIED', 'checkin-identity-gate.txt'
        )
        self.assertEqual(result, 1)
        self.assertEqual(calls['tap'], 0)
        self.assertEqual(calls['settings'], 0)
        self.assertEqual(summary[0], 'mode=checkin')
        self.assertEqual(summary[1], 'identity_status=UNVERIFIED')
        self.assertEqual(summary[2], 'today_status=NOT_READ')
        self.assertEqual(summary[6], 'result_code=STOP_IDENTITY_UNVERIFIED')

    def test_checkin_mode_stops_on_unknown_status_before_route_or_click(self):
        expected = account_page(checkin.EXPECTED_USER, status='Loading')
        result, summary, calls = self.run_with_mock_app(
            'checkin', expected, 'AUTHENTICATED_EXPECTED', 'checkin-status-gate.txt'
        )
        self.assertEqual(result, 1)
        self.assertEqual(calls['tap'], 0)
        self.assertEqual(calls['settings'], 0)
        self.assertEqual(summary[1], 'identity_status=VERIFIED_EXPECTED')
        self.assertEqual(summary[2], 'today_status=UNKNOWN')
        self.assertEqual(summary[3], 'attempted_routes=none')
        self.assertEqual(summary[4], 'entry_click_attempted=no')
        self.assertEqual(summary[5], 'confirmation_click_attempted=no')

    def test_switching_line_without_entry_tap_is_not_reported_as_attempted(self):
        settings_before = ET.fromstring(
            '<hierarchy><node resource-id="app:id/txt_line" text="精品3"/></hierarchy>'
        )
        picker = ET.fromstring(
            '<hierarchy><node text="选择应用服务器"/>'
            '<node text="精品1" enabled="true" visible-to-user="true" bounds="[10,10][100,50]"/>'
            '</hierarchy>'
        )
        settings_after = ET.fromstring(
            '<hierarchy><node resource-id="app:id/txt_line" text="精品1"/></hierarchy>'
        )
        summary_path = Path(_EVIDENCE_TMP.name) / 'switch-only-summary.txt'
        summary_path.write_text('', encoding='utf-8')

        with patch.dict(os.environ, {'GITHUB_STEP_SUMMARY': str(summary_path)}), \
             patch.object(checkin, 'open_settings_from_account', return_value=settings_before), \
             patch.object(checkin, 'tap_unique_text', return_value=True), \
             patch.object(probe, 'read_ui', side_effect=[picker, settings_after]), \
             patch.object(checkin, 'go_back_to_account', return_value=account_page(checkin.EXPECTED_USER)), \
             patch.object(probe, 'node_tap') as tap, \
             patch.object(checkin.time, 'sleep'):
            result, _ = checkin.switch_server('精品1')
            checkin.write_step_summary()

        self.assertEqual(result, 'OK')
        tap.assert_called_once()  # server-picker selection only, not the check-in entry
        self.assertEqual(checkin.SUMMARY_ATTEMPTED_ROUTES, [])
        self.assertFalse(checkin.ENTRY_CLICK_ATTEMPTED)
        self.assertIn('attempted_routes=none', summary_path.read_text(encoding='utf-8'))

    def test_checkin_summary_lists_ordered_allowlisted_routes_only_after_entry_taps(self):
        raw_ui = 'RAW_PAGE_TEXT password=mock-only-not-a-real-secret token=mock-token code=123456'
        initial = account_page(
            checkin.EXPECTED_USER, status='今日签到', extra=xml_node('debug', raw_ui)
        )
        checkin.AUTHENTICATED = True
        checkin.EXPECTED_ACCOUNT_VERIFIED_THIS_RUN = True
        checkin.INITIAL_STATUS_AVAILABLE = True
        checkin.SUMMARY_MODE = 'checkin'
        checkin.SUMMARY_IDENTITY_STATUS = 'VERIFIED_EXPECTED'
        checkin.SUMMARY_TODAY_STATUS = 'AVAILABLE'
        checkin.SUMMARY_RESULT_CODE = 'CHECKIN_COMPLETE'
        summary_path = Path(_EVIDENCE_TMP.name) / 'ordered-routes-summary.txt'
        summary_path.write_text('', encoding='utf-8')

        def signed_in(_server, timeout=None):
            checkin.SUMMARY_TODAY_STATUS = 'SIGNED_IN'
            return 'SIGNED_IN', initial

        signed_page = signin_page('已签到')
        with patch.dict(os.environ, {'GITHUB_STEP_SUMMARY': str(summary_path)}), \
             patch.object(probe, 'node_tap') as tap, \
             patch.object(probe, 'read_ui', side_effect=[initial, signed_page, initial, signed_page]), \
             patch.object(checkin, 'clear_logcat'), \
             patch.object(checkin, 'evidence'), \
             patch.object(checkin, 'record_countdown'), \
             patch.object(checkin, 'capture_private_screenshot', return_value=None), \
             patch.object(checkin, 'inspect_ad_popup', return_value='CLEAR'), \
             patch.object(checkin, 'retry_decision_after_network_error', return_value=None), \
             patch.object(checkin, 'account_status', return_value='AVAILABLE'), \
             patch.object(checkin, 'persistent_status_after_attempt', side_effect=signed_in), \
             patch.object(checkin.time, 'sleep'):
            first = checkin.attempt_on_server('精品3', initial)
            second = checkin.attempt_on_server('精品1', initial)
            checkin.write_step_summary()

        self.assertEqual((first, second), (0, 0))
        self.assertEqual(tap.call_count, 2)
        self.assertEqual(checkin.SUMMARY_ATTEMPTED_ROUTES, ['精品3', '精品1'])
        summary = summary_path.read_text(encoding='utf-8')
        self.assertIn('attempted_routes=精品3,精品1', summary)
        self.assertIn('entry_click_attempted=yes', summary)
        self.assertIn('confirmation_click_attempted=no', summary)
        routes_value = next(line.split('=', 1)[1] for line in summary.splitlines() if line.startswith('attempted_routes='))
        routes = [] if routes_value == 'none' else routes_value.split(',')
        self.assertLessEqual(len(routes), len(checkin.ALLOWED_SERVERS) + 1)
        self.assertTrue(all(route in checkin.ALLOWED_SERVERS or route == checkin.UNKNOWN_CURRENT_LINE for route in routes))
        for forbidden in (
            checkin.EXPECTED_USER, 'RAW_PAGE_TEXT', 'mock-only-not-a-real-secret',
            'mock-token', '123456', '今日签到', '点击签到',
        ):
            self.assertNotIn(forbidden, summary)

    def test_route_attempt_recorder_rejects_non_allowlisted_and_caps_at_all_distinct_lines(self):
        self.assertFalse(checkin.record_route_attempt('RAW_PAGE_TEXT'))
        self.assertTrue(checkin.record_route_attempt(checkin.UNKNOWN_CURRENT_LINE))
        for server in checkin.ALLOWED_SERVERS:
            self.assertTrue(checkin.record_route_attempt(server))
        self.assertEqual(checkin.SUMMARY_ATTEMPTED_ROUTES,
                         [checkin.UNKNOWN_CURRENT_LINE, *checkin.ALLOWED_SERVERS])
        self.assertFalse(checkin.record_route_attempt(checkin.ALLOWED_SERVERS[0]))
        self.assertFalse(checkin.record_route_attempt('another-unlisted-route'))
        self.assertLessEqual(len(checkin.SUMMARY_ATTEMPTED_ROUTES), len(checkin.ALLOWED_SERVERS) + 1)

    def test_server_order_is_explicitly_premium_three_first(self):
        self.assertEqual(checkin.server_order('精品2'), ['精品3', '精品1', '精品2', '优化1', '精品5'])
        self.assertEqual(checkin.server_order(checkin.UNKNOWN_CURRENT_LINE),
                         [checkin.UNKNOWN_CURRENT_LINE, '精品3', '精品1', '精品2', '优化1', '精品5'])

    def test_main_uses_current_route_as_unknown_when_settings_entry_is_unreadable(self):
        account = account_page(checkin.EXPECTED_USER)
        env = {
            'NCAT_USERNAME': checkin.EXPECTED_USER,
            'NCAT_PASSWORD': 'mock-only-not-a-real-secret',
            'CHECKIN_MODE': 'checkin',
        }
        with patch.dict(os.environ, env, clear=True), \
             patch.object(checkin, 'start_app_and_wait_for_account_ui',
                          return_value=(account, 'AUTHENTICATED_EXPECTED')), \
             patch.object(checkin, 'evidence'), \
             patch.object(checkin, 'open_settings_from_account', return_value=None), \
             patch.object(checkin, 'read_authenticated_account_screen', return_value=account), \
             patch.object(checkin, 'attempt_on_server', return_value=0) as attempt, \
             patch.object(checkin, 'switch_server') as switch, \
             contextlib.redirect_stdout(io.StringIO()):
            result = checkin.main()

        self.assertEqual(result, 0)
        attempt.assert_called_once_with(checkin.UNKNOWN_CURRENT_LINE, account)
        switch.assert_not_called()
        self.assertTrue(checkin.CURRENT_LINE_UNVERIFIED)
        self.assertEqual(checkin.SUMMARY_ATTEMPTED_ROUTES, [])

    def test_unknown_current_line_retries_on_next_distinct_line_after_network_error(self):
        account = account_page(checkin.EXPECTED_USER)
        env = {
            'NCAT_USERNAME': checkin.EXPECTED_USER,
            'NCAT_PASSWORD': 'mock-only-not-a-real-secret',
            'CHECKIN_MODE': 'checkin',
        }
        with patch.dict(os.environ, env, clear=True), \
             patch.object(checkin, 'start_app_and_wait_for_account_ui',
                          return_value=(account, 'AUTHENTICATED_EXPECTED')), \
             patch.object(checkin, 'evidence'), \
             patch.object(checkin, 'open_settings_from_account', return_value=None), \
             patch.object(checkin, 'read_authenticated_account_screen', return_value=account), \
             patch.object(checkin, 'switch_server', return_value=('OK', account)) as switch, \
             patch.object(checkin, 'attempt_on_server', side_effect=('RETRY', 0)) as attempt, \
             contextlib.redirect_stdout(io.StringIO()):
            result = checkin.main()

        self.assertEqual(result, 0)
        self.assertEqual([call.args[0] for call in attempt.call_args_list],
                         [checkin.UNKNOWN_CURRENT_LINE, '精品3'])
        switch.assert_called_once_with('精品3')

    def test_known_nonpreferred_current_line_is_switched_to_premium_three_first(self):
        account = account_page(checkin.EXPECTED_USER)
        settings = ET.fromstring('<hierarchy><node resource-id="app:id/txt_line" text="精品1"/></hierarchy>')
        env = {
            'NCAT_USERNAME': checkin.EXPECTED_USER,
            'NCAT_PASSWORD': 'mock-only-not-a-real-secret',
            'CHECKIN_MODE': 'checkin',
        }
        with patch.dict(os.environ, env, clear=True), \
             patch.object(checkin, 'start_app_and_wait_for_account_ui',
                          return_value=(account, 'AUTHENTICATED_EXPECTED')), \
             patch.object(checkin, 'evidence'), \
             patch.object(checkin, 'open_settings_from_account', return_value=settings), \
             patch.object(checkin, 'go_back_to_account', return_value=account), \
             patch.object(checkin, 'switch_server', return_value=('OK', account)) as switch, \
             patch.object(checkin, 'attempt_on_server', return_value=0) as attempt, \
             contextlib.redirect_stdout(io.StringIO()):
            result = checkin.main()

        self.assertEqual(result, 0)
        switch.assert_called_once_with('精品3')
        attempt.assert_called_once_with('精品3', account)

    def test_today_signin_entry_requires_one_visible_semantic_control_and_ignores_ads(self):
        root = ET.fromstring(
            '<hierarchy>'
            '<node resource-id="app:id/btn_checkin" text="今日签到" enabled="true" '
            'visible-to-user="true" clickable="true" bounds="[10,20][180,80]"/>'
            '<node resource-id="app:id/ad_container"><node resource-id="ad:id/btn_checkin" '
            'text="今日签到" enabled="true" visible-to-user="true" clickable="true" '
            'bounds="[200,20][400,80]"/></node>'
            '<node text="今日签到" enabled="false" visible-to-user="true" clickable="true" '
            'bounds="[10,90][180,140]"/>'
            '</hierarchy>'
        )
        matches = checkin.find_today_signin_target(root)
        self.assertEqual(len(matches), 1)
        self.assertEqual(next(iter(matches)), (10, 20, 180, 80))

        duplicate = ET.fromstring(
            '<hierarchy><node resource-id="app:id/btn_checkin" text="今日签到" enabled="true" '
            'visible-to-user="true" clickable="true" bounds="[10,20][180,80]"/>'
            '<node resource-id="app:id/btn_checkin2" text="今日签到" enabled="true" '
            'visible-to-user="true" clickable="true" bounds="[190,20][360,80]"/></hierarchy>'
        )
        self.assertEqual(len(checkin.find_today_signin_target(duplicate)), 2)

    def test_confirm_target_uses_unique_semantics_without_screen_position_gate(self):
        root = ET.fromstring(
            '<hierarchy><node resource-id="app:id/btn_confirm_checkin" text="点击签到" '
            'class="android.widget.Button" enabled="true" visible-to-user="true" '
            'clickable="true" bounds="[20,1000][220,1070]"/></hierarchy>'
        )
        self.assertEqual(len(checkin.find_confirm_target(root)), 1)

        pending = ET.fromstring(
            '<hierarchy><node resource-id="app:id/btn_confirm_checkin" text="待签到" '
            'class="android.widget.Button" enabled="true" visible-to-user="true" '
            'clickable="true" bounds="[20,1000][220,1070]"/></hierarchy>'
        )
        self.assertEqual(checkin.signin_page_status(pending), 'AVAILABLE')
        self.assertEqual(len(checkin.find_confirm_target(pending)), 1)

        duplicated = ET.fromstring(
            '<hierarchy><node resource-id="app:id/btn_confirm_checkin" text="点击签到" '
            'class="android.widget.Button" enabled="true" visible-to-user="true" clickable="true" '
            'bounds="[20,1000][220,1070]"/><node resource-id="app:id/ad_container">'
            '<node resource-id="ad:id/btn_confirm_checkin" text="点击签到" '
            'class="android.widget.Button" enabled="true" visible-to-user="true" clickable="true" '
            'bounds="[250,1000][450,1070]"/></node></hierarchy>'
        )
        self.assertEqual(len(checkin.find_confirm_target(duplicated)), 1)

    def test_signin_page_status_rejects_conflicting_or_toast_only_labels(self):
        self.assertEqual(checkin.signin_page_status(signin_page('已签到')), 'SIGNED_IN')
        self.assertEqual(checkin.signin_page_status(signin_page('待签到')), 'AVAILABLE')
        self.assertEqual(checkin.signin_page_status(signin_page('签到成功')), 'UNKNOWN')
        conflict = ET.fromstring(
            '<hierarchy><node text="已签到"/><node text="待签到"/></hierarchy>'
        )
        self.assertEqual(checkin.signin_page_status(conflict), 'CONFLICT')

    def test_countdown_and_ambiguous_overlay_wait_without_clicking(self):
        countdown = ET.fromstring(
            '<hierarchy><node resource-id="app:id/popup_dialog" class="android.app.Dialog">'
            '<node text="5秒后可跳过"/><node resource-id="app:id/close_btn" content-desc="关闭" '
            'class="android.widget.Button" enabled="true" visible-to-user="true" clickable="true" '
            'bounds="[650,20][700,70]"/></node></hierarchy>'
        )
        with patch.object(checkin, 'capture_private_screenshot', return_value=None), \
             patch.object(checkin, 'private_ocr_text', return_value='5秒后可跳过'), \
             patch.object(probe, 'node_tap') as tap:
            self.assertEqual(checkin.inspect_ad_popup(countdown), 'WAIT')
        tap.assert_not_called()

        ambiguous = ET.fromstring(
            '<hierarchy><node resource-id="app:id/popup_dialog" class="android.app.Dialog">'
            '<node resource-id="app:id/close_btn1" content-desc="关闭" class="android.widget.Button" '
            'enabled="true" visible-to-user="true" clickable="true" bounds="[600,10][650,60]"/>'
            '<node resource-id="app:id/close_btn2" content-desc="关闭" class="android.widget.Button" '
            'enabled="true" visible-to-user="true" clickable="true" bounds="[650,10][700,60]"/>'
            '</node></hierarchy>'
        )
        with patch.object(checkin, 'capture_private_screenshot', return_value=None), \
             patch.object(checkin, 'private_ocr_text', return_value=''), \
             patch.object(probe, 'node_tap') as tap:
            self.assertEqual(checkin.inspect_ad_popup(ambiguous), 'WAIT')
        tap.assert_not_called()

    def test_only_unique_explicit_non_ad_close_control_is_tapped(self):
        popup = ET.fromstring(
            '<hierarchy><node resource-id="app:id/popup_dialog" class="android.app.Dialog">'
            '<node resource-id="app:id/close_btn" content-desc="关闭" class="android.widget.Button" '
            'enabled="true" visible-to-user="true" clickable="true" bounds="[650,20][700,70]"/>'
            '</node></hierarchy>'
        )
        with patch.object(checkin, 'capture_private_screenshot', return_value=None), \
             patch.object(checkin, 'private_ocr_text', return_value=''), \
             patch.object(probe, 'node_tap') as tap:
            self.assertEqual(checkin.inspect_ad_popup(popup), 'DISMISSED')
        tap.assert_called_once()

    def test_static_homepage_ad_slot_is_not_treated_as_a_modal_or_clicked(self):
        static_ad = ET.fromstring(
            '<hierarchy><node resource-id="app:id/ad_container" class="android.widget.FrameLayout">'
            '<node resource-id="ad:id/promo_card" text="推广" clickable="true" '
            'enabled="true" visible-to-user="true" bounds="[10,300][700,650]"/>'
            '</node></hierarchy>'
        )
        with patch.object(probe, 'node_tap') as tap:
            self.assertEqual(checkin.inspect_ad_popup(static_ad), 'CLEAR')
        tap.assert_not_called()

    def test_attempt_waits_up_to_ninety_seconds_for_entry_then_stops_without_click(self):
        no_action_entry = ET.fromstring(
            '<hierarchy>'
            + xml_node('txt_user', checkin.EXPECTED_USER)
            + xml_node('txt_accelerate', '今日签到',
                       'enabled="false" visible-to-user="true" bounds="[20,20][250,80]"')
            + '</hierarchy>'
        )
        checkin.AUTHENTICATED = True
        checkin.EXPECTED_ACCOUNT_VERIFIED_THIS_RUN = True
        checkin.INITIAL_STATUS_AVAILABLE = True
        clock = [0.0]

        def sleep(seconds):
            clock[0] += seconds

        with patch.object(checkin.time, 'monotonic', side_effect=lambda: clock[0]), \
             patch.object(checkin.time, 'sleep', side_effect=sleep), \
             patch.object(probe, 'read_ui', return_value=no_action_entry), \
             patch.object(checkin, 'capture_private_screenshot', return_value=None), \
             patch.object(checkin, 'inspect_ad_popup', return_value='CLEAR'), \
             patch.object(probe, 'node_tap') as tap:
            result = checkin.attempt_on_server('精品3', no_action_entry)

        self.assertEqual(result, 1)
        self.assertEqual(clock[0], 90)
        self.assertEqual(checkin.CHECKIN_TARGET_WAIT_TIMEOUT, 90)
        tap.assert_not_called()
        self.assertFalse(checkin.ENTRY_CLICK_ATTEMPTED)

    def test_pending_attempt_confirms_once_and_requires_both_pages_to_persist(self):
        account = account_page(checkin.EXPECTED_USER)
        pending = signin_page('待签到')
        signed = signin_page('已签到')
        checkin.AUTHENTICATED = True
        checkin.EXPECTED_ACCOUNT_VERIFIED_THIS_RUN = True
        checkin.INITIAL_STATUS_AVAILABLE = True

        def persistent(server, timeout=None):
            checkin.SUMMARY_TODAY_STATUS = 'SIGNED_IN'
            return 'SIGNED_IN', account

        with patch.object(probe, 'read_ui', side_effect=[account, pending, pending, signed]), \
             patch.object(checkin, 'capture_private_screenshot', return_value=None), \
             patch.object(checkin, 'inspect_ad_popup', return_value='CLEAR'), \
             patch.object(checkin, 'clear_logcat'), \
             patch.object(checkin, 'evidence'), \
             patch.object(checkin, 'record_countdown'), \
             patch.object(checkin, 'success', return_value=False), \
             patch.object(checkin, 'retry_decision_after_network_error', return_value=None), \
             patch.object(checkin, 'network_io_error', return_value=False), \
             patch.object(checkin, 'persistent_status_after_attempt', side_effect=persistent) as status, \
             patch.object(probe, 'node_tap') as tap, \
             contextlib.redirect_stdout(io.StringIO()):
            result = checkin.attempt_on_server('精品3', account)

        self.assertEqual(result, 0)
        self.assertEqual(tap.call_count, 2)  # one entry tap and one confirmation tap
        self.assertTrue(checkin.ENTRY_CLICK_ATTEMPTED)
        self.assertTrue(checkin.CONFIRM_CLICK_ATTEMPTED)
        status.assert_called_once()
        self.assertEqual(checkin.SUMMARY_TODAY_STATUS, 'SIGNED_IN')
        self.assertEqual(checkin.SUMMARY_RESULT_CODE, 'SIGNIN_SUCCESS_PERSISTENT')

    def test_pending_button_is_never_tapped_twice_on_same_line_without_persistence(self):
        account = account_page(checkin.EXPECTED_USER)
        pending = signin_page('待签到')
        checkin.AUTHENTICATED = True
        checkin.EXPECTED_ACCOUNT_VERIFIED_THIS_RUN = True
        checkin.INITIAL_STATUS_AVAILABLE = True
        clock = [0.0]
        reads = [account]

        def read_ui(timeout=None):
            return reads.pop(0) if reads else pending

        def sleep(seconds):
            clock[0] += seconds

        with patch.object(checkin, 'CHECKIN_TARGET_WAIT_TIMEOUT', 2), \
             patch.object(checkin.time, 'monotonic', side_effect=lambda: clock[0]), \
             patch.object(checkin.time, 'sleep', side_effect=sleep), \
             patch.object(probe, 'read_ui', side_effect=read_ui), \
             patch.object(checkin, 'capture_private_screenshot', return_value=None), \
             patch.object(checkin, 'inspect_ad_popup', return_value='CLEAR'), \
             patch.object(checkin, 'clear_logcat'), \
             patch.object(checkin, 'evidence'), \
             patch.object(checkin, 'record_countdown'), \
             patch.object(checkin, 'retry_decision_after_network_error', return_value=None), \
             patch.object(checkin, 'persistent_status_after_attempt') as status, \
             patch.object(probe, 'node_tap') as tap, \
             contextlib.redirect_stdout(io.StringIO()):
            result = checkin.attempt_on_server('精品3', account)

        self.assertEqual(result, 1)
        self.assertEqual(tap.call_count, 2)  # entry once and pending action once
        self.assertTrue(checkin.CONFIRM_CLICK_ATTEMPTED)
        status.assert_not_called()
        self.assertEqual(checkin.SUMMARY_RESULT_CODE, 'STOP_SIGNIN_PAGE_UNCONFIRMED')

    def test_already_signed_signin_page_prevents_confirmation_tap(self):
        account = account_page(checkin.EXPECTED_USER)
        signed = signin_page('已签到')
        checkin.AUTHENTICATED = True
        checkin.EXPECTED_ACCOUNT_VERIFIED_THIS_RUN = True
        checkin.INITIAL_STATUS_AVAILABLE = True

        with patch.object(probe, 'read_ui', side_effect=[account, signed]), \
             patch.object(checkin, 'capture_private_screenshot', return_value=None), \
             patch.object(checkin, 'inspect_ad_popup', return_value='CLEAR'), \
             patch.object(checkin, 'retry_decision_after_network_error', return_value=None), \
             patch.object(checkin, 'persistent_status_after_attempt', return_value=('SIGNED_IN', account)) as status, \
             patch.object(probe, 'node_tap') as tap, \
             contextlib.redirect_stdout(io.StringIO()):
            result = checkin.attempt_on_server('精品3', account)

        self.assertEqual(result, 0)
        tap.assert_called_once()  # only the navigation entry, never the check-in button
        self.assertFalse(checkin.CONFIRM_CLICK_ATTEMPTED)
        status.assert_called_once()
        self.assertEqual(checkin.SUMMARY_RESULT_CODE, 'ALREADY_CHECKED_IN')

    def test_route_retry_requires_explicit_network_io_error(self):
        with patch.object(checkin, 'network_io_error', return_value=False), \
             patch.object(checkin, 'persistent_status_after_attempt') as status:
            self.assertIsNone(checkin.retry_decision_after_network_error('精品3', timeout=10))
        status.assert_not_called()

        with patch.object(checkin, 'network_io_error', return_value=True), \
             patch.object(checkin, 'persistent_status_after_attempt', return_value=('AVAILABLE', None)) as status, \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(checkin.retry_decision_after_network_error('精品3', timeout=10), 'RETRY')
        status.assert_called_once_with('精品3', timeout=10)

    def test_network_io_retry_stops_if_either_page_is_signed_or_statuses_conflict(self):
        signed = signin_page('已签到')
        pending = signin_page('待签到')
        with patch.object(checkin, 'network_io_error', return_value=True), \
             patch.object(checkin, 'persistent_status_after_attempt', return_value=('AVAILABLE', None)), \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(checkin.retry_decision_after_network_error('精品3', signed, timeout=10), 1)

        with patch.object(checkin, 'network_io_error', return_value=True), \
             patch.object(checkin, 'persistent_status_after_attempt', return_value=('SIGNED_IN', None)), \
             patch.object(checkin, 'CONFIRM_CLICK_ATTEMPTED', True), \
             contextlib.redirect_stdout(output := io.StringIO()):
            result = checkin.retry_decision_after_network_error('精品3', pending, timeout=10)
        self.assertEqual(result, 1)
        self.assertEqual(checkin.SUMMARY_RESULT_CODE, 'STOP_CHECKIN_STATUS_CONFLICT')
        self.assertIn('RESULT=STOP_CHECKIN_STATUS_CONFLICT', output.getvalue())
        self.assertNotIn('NO_CLICK', output.getvalue())

        with patch.object(checkin, 'network_io_error', return_value=True), \
             patch.object(checkin, 'persistent_status_after_attempt', return_value=('SIGNED_IN', None)), \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(checkin.retry_decision_after_network_error('精品3', signed, timeout=10), 0)

    def test_network_io_ocr_and_logcat_share_one_timeout_budget(self):
        with patch.object(checkin.time, 'monotonic', side_effect=(0, 0, 4)), \
             patch.object(checkin, 'image_has_network_io_error', return_value=False) as image_ocr, \
             patch.object(probe, 'adb', return_value=b'') as adb:
            self.assertFalse(checkin.network_io_error(image_path='private-test.png', timeout=5))
        image_ocr.assert_called_once_with('private-test.png', timeout=5)
        self.assertEqual(adb.call_args.kwargs['timeout'], 1)

    def test_app_start_does_not_use_a_fixed_sleep_before_polling(self):
        events = []

        def adb(*args, **kwargs):
            events.append('launch')

        def sleep(seconds):
            events.append(('sleep', seconds))

        def wait():
            events.append('read')
            return None, 'UNKNOWN'

        with patch.object(probe, 'adb', side_effect=adb), \
             patch.object(checkin, 'wait_for_account_ui', side_effect=wait):
            ui, state = checkin.start_app_and_wait_for_account_ui()

        self.assertIsNone(ui)
        self.assertEqual(state, 'UNKNOWN')
        self.assertEqual(events, ['launch', 'read'])

    def test_ui_readiness_retries_with_bounded_read_timeout(self):
        unknown = ET.fromstring('<hierarchy><node text="Loading"/></hierarchy>')
        login = login_page()
        timeouts = []
        answers = iter((unknown, login))

        def read_ui(timeout=45):
            timeouts.append(timeout)
            return next(answers)

        with patch.object(probe, 'read_ui', side_effect=read_ui), \
             patch.object(checkin, 'capture_private_screenshot', return_value=None), \
             patch.object(checkin, 'private_ocr_lines', return_value=[]), \
             patch.object(checkin.time, 'sleep'):
            ui, state = checkin.wait_for_account_ui(timeout=60)
        self.assertIs(ui, login)
        self.assertEqual(state, 'LOGIN_FORM')
        self.assertTrue(timeouts and all(0 < timeout <= checkin.APP_UI_COMMAND_TIMEOUT for timeout in timeouts))
        self.assertGreater(max(timeouts), 5)
        self.assertEqual(checkin.APP_UI_COMMAND_TIMEOUT, 12)

        with patch.object(probe, 'read_ui') as read_ui_mock, \
             patch.object(checkin, 'capture_private_screenshot', return_value=None), \
             patch.object(checkin, 'private_ocr_lines', return_value=[]):
            ui, state = checkin.wait_for_account_ui(timeout=0)
        self.assertIsNone(ui)
        self.assertEqual(state, 'UNKNOWN')
        read_ui_mock.assert_not_called()

    def test_unknown_ui_timeout_records_private_diagnostic_without_raw_text_or_checkin_tap(self):
        with tempfile.TemporaryDirectory(prefix='unknown-ui-diagnostic-') as directory:
            base = Path(directory)
            image_path = base / 'unknown.png'
            image_path.write_bytes(b'\x89PNG\r\n\x1a\n' + b'\x00' * 8 + struct.pack('>II', 720, 1280))
            unknown = ET.fromstring(
                '<hierarchy><node class="android.webkit.WebView" text="PRIVATE_MARKER"/></hierarchy>'
            )
            ocr_lines = [
                (checkin.STARTUP_ROUTE_SHA256, (10, 10, 20, 20)),
                ('a' * 64, (30, 30, 40, 40)),
            ]
            with patch.object(checkin, 'BASE', base), \
                 patch.object(probe, 'read_ui', return_value=unknown) as read_ui, \
                 patch.object(checkin, 'classify_account_ui', return_value='UNKNOWN'), \
                 patch.object(checkin, 'capture_private_screenshot', return_value=image_path) as capture, \
                 patch.object(checkin, 'private_ocr_lines', return_value=ocr_lines) as private_ocr, \
                 patch.object(checkin.time, 'monotonic', side_effect=(0.0, 0.0, 1.0)), \
                 patch.object(probe, 'node_tap') as tap, \
                 patch('builtins.print') as printed:
                ui, state = checkin.wait_for_account_ui(timeout=1)

            self.assertIsNone(ui)
            self.assertEqual(state, 'UNKNOWN')
            read_ui.assert_called_once()
            capture.assert_called_once()
            self.assertGreater(private_ocr.call_count, 0)
            self.assertTrue(any(call.args[0] == image_path for call in private_ocr.call_args_list))
            tap.assert_not_called()

            diagnostic_path = base / '00-app-ui-diagnostic.json'
            diagnostic = json.loads(diagnostic_path.read_text(encoding='utf-8'))
            self.assertEqual(diagnostic['stop_reason'], 'APP_UI_WAIT_TIMEOUT_UNKNOWN')
            self.assertEqual(diagnostic['last_ui_state'], 'UNKNOWN')
            self.assertEqual(diagnostic['recognized_fingerprints'], ['STARTUP_ROUTE'])
            self.assertEqual(diagnostic['screenshot']['dimensions'], [720, 1280])
            self.assertEqual(diagnostic['checkin_button_tap_attempted'], False)
            self.assertEqual(diagnostic['navigation_tapped'], {
                'startup_route': False, 'guest_login': False, 'my_tab': False,
            })
            self.assertEqual(diagnostic['my_tab_navigation_reason'], 'NOT_ATTEMPTED')
            safe_lines = [
                call.args[0] for call in printed.call_args_list
                if call.args and str(call.args[0]).startswith('APP_UI_DIAGNOSTIC_SAFE=')
            ]
            self.assertEqual(len(safe_lines), 1)
            self.assertTrue(safe_lines[0].startswith('APP_UI_DIAGNOSTIC_SAFE=STATE_UNKNOWN_'))
            self.assertNotIn('PRIVATE_MARKER', safe_lines[0])
            self.assertNotIn(checkin.EXPECTED_USER, safe_lines[0])
            self.assertIn('_TAB_REASON_NOT_ATTEMPTED_', safe_lines[0])
            self.assertIn('_CHECKIN_TAP_0', safe_lines[0])
            serialized = diagnostic_path.read_text(encoding='utf-8')
            self.assertNotIn('PRIVATE_MARKER', serialized)
            self.assertNotIn(checkin.EXPECTED_USER, serialized)
            self.assertNotIn('a' * 64, serialized)

    def test_public_ui_diagnostic_maps_account_state_and_rejects_raw_values(self):
        code = checkin.app_ui_public_diagnostic_code(
            last_state='AUTHENTICATED_OTHER_ACCOUNT', overlay_state='WAIT',
            last_error_class='TimeoutExpired', last_operation='OVERLAY_WAIT',
            timeout=90, loop_count=88, exception_count=3,
            navigation_tapped={'startup_route': True, 'guest_login': False, 'my_tab': True},
            my_tab_navigation_reason='AX_NONE_OCR_NONE',
        )
        self.assertEqual(
            code,
            'STATE_ACCOUNT_SCREEN_OVERLAY_WAIT_ERROR_TIMEOUT_OP_OVERLAY_WAIT_TIMEOUT_90'
            '_LOOPS_88_EXC_3_NAV_101_TAB_REASON_AX_NONE_OCR_NONE_CHECKIN_TAP_0',
        )
        self.assertNotIn('OTHER_ACCOUNT', code)
        self.assertNotIn(checkin.EXPECTED_USER, code)
        summary_path = Path(_EVIDENCE_TMP.name) / 'nav-diagnostic-summary.txt'
        summary_path.write_text('', encoding='utf-8')
        checkin.APP_UI_PUBLIC_DIAGNOSTIC = code
        with patch.dict(os.environ, {'GITHUB_STEP_SUMMARY': str(summary_path)}):
            checkin.write_step_summary()
        self.assertIn('app_ui_diagnostic=' + code, summary_path.read_text(encoding='utf-8'))

        unsafe = checkin.app_ui_public_diagnostic_code(
            last_state='PRIVATE_MARKER', overlay_state='PRIVATE_MARKER',
            last_error_class='PRIVATE_MARKER', last_operation='PRIVATE_MARKER',
            timeout=10000, loop_count=10000, exception_count=10000,
            navigation_tapped={}, my_tab_navigation_reason='PRIVATE_MARKER',
        )
        self.assertNotIn('PRIVATE_MARKER', unsafe)
        self.assertIn('STATE_OTHER_OVERLAY_UNKNOWN_ERROR_OTHER_OP_OTHER_TIMEOUT_999', unsafe)
        self.assertIn('_LOOPS_9999_EXC_9999_NAV_000_TAB_REASON_NOT_ATTEMPTED_CHECKIN_TAP_0', unsafe)

        recovered = checkin.app_ui_public_diagnostic_code(
            last_state='UNKNOWN', overlay_state='CLEAR', last_error_class='TimeoutError',
            last_operation='MY_TAB_NAV', timeout=90, loop_count=9, exception_count=1,
            navigation_tapped={'startup_route': False, 'guest_login': False, 'my_tab': False},
            my_tab_navigation_reason='AX_READ_ERROR_OCR_NONE',
        )
        self.assertTrue(recovered.endswith('_TAB_REASON_AX_READ_ERROR_OCR_NONE_CHECKIN_TAP_0'))

    def test_home_webview_uses_only_unique_ocr_my_tab_fingerprint(self):
        unknown = ET.fromstring('<hierarchy><node class="android.webkit.WebView"/></hierarchy>')
        account = account_page(checkin.EXPECTED_USER)
        image_path = Path(_EVIDENCE_TMP.name) / 'private-home.png'
        image = bytearray(24)
        image[:8] = b'\x89PNG\r\n\x1a\n'
        image[16:24] = struct.pack('>II', 720, 1280)
        image_path.write_bytes(image)
        box = (626, 1137, 674, 1176)
        with patch.object(probe, 'read_ui', side_effect=[unknown, account]), \
             patch.object(checkin, 'capture_private_screenshot', return_value=image_path), \
             patch.object(checkin, 'private_ocr_lines', return_value=[(checkin.MY_TAB_SHA256, box)]), \
             patch.object(probe, 'adb') as adb, patch.object(checkin.time, 'sleep'):
            ui, state = checkin.wait_for_account_ui(timeout=10)

        self.assertIs(ui, account)
        self.assertEqual(state, 'AUTHENTICATED_EXPECTED')
        adb.assert_called_once_with('shell', 'input', 'tap', '650', '1156')
        self.assertEqual(checkin.APP_UI_MY_TAB_NAV_REASON, 'OCR_TAPPED')

    def test_scaled_portrait_home_webview_maps_unique_ocr_tap_to_actual_screen(self):
        unknown = ET.fromstring('<hierarchy><node class="android.webkit.WebView"/></hierarchy>')
        image_path = Path(_EVIDENCE_TMP.name) / 'private-home-1080x1920.png'
        image = bytearray(24)
        image[:8] = b'\x89PNG\r\n\x1a\n'
        image[16:24] = struct.pack('>II', 1080, 1920)
        image_path.write_bytes(image)
        reference_box = (626, 1137, 674, 1176)
        with patch.object(checkin, 'private_ocr_lines', return_value=[(checkin.MY_TAB_SHA256, reference_box)]) as ocr, \
             patch.object(probe, 'adb') as adb:
            self.assertTrue(checkin.tap_my_tab_from_verified_ui(unknown, image_path=image_path))

        ocr.assert_called_once_with(image_path, timeout=5.0, normalize_to_reference=True)
        adb.assert_called_once_with('shell', 'input', 'tap', '975', '1735')
        self.assertEqual(checkin.APP_UI_MY_TAB_NAV_REASON, 'OCR_TAPPED')

    def test_invalid_accessibility_bounds_fall_back_to_unique_ocr_region(self):
        misleading = ET.fromstring(
            '<hierarchy>' + xml_node('tab', '我的', 'bounds="[10,10][50,30]"') + '</hierarchy>'
        )
        image_path = Path(_EVIDENCE_TMP.name) / 'private-home.png'
        image = bytearray(24)
        image[:8] = b'\x89PNG\r\n\x1a\n'
        image[16:24] = struct.pack('>II', 720, 1280)
        image_path.write_bytes(image)
        box = (626, 1137, 674, 1176)
        with patch.object(checkin, 'capture_private_screenshot', return_value=image_path), \
             patch.object(checkin, 'private_ocr_lines', return_value=[(checkin.MY_TAB_SHA256, box)]), \
             patch.object(probe, 'adb') as adb:
            self.assertTrue(checkin.tap_my_tab_from_verified_ui(misleading))
        adb.assert_called_once_with('shell', 'input', 'tap', '650', '1156')
        self.assertEqual(checkin.APP_UI_MY_TAB_NAV_REASON, 'OCR_TAPPED')

    def test_ambiguous_or_missing_my_tab_reports_fixed_reason_without_tapping(self):
        no_tab = ET.fromstring('<hierarchy><node class="android.webkit.WebView"/></hierarchy>')
        duplicate_tabs = ET.fromstring(
            '<hierarchy><node text="我的"/><node content-desc="我的"/></hierarchy>'
        )
        with patch.object(checkin, 'private_ocr_lines', return_value=[]), \
             patch.object(probe, 'node_tap') as tap, patch.object(probe, 'adb') as adb:
            self.assertFalse(checkin.tap_my_tab_from_verified_ui(no_tab, image_path='offline.png'))
            self.assertEqual(checkin.APP_UI_MY_TAB_NAV_REASON, 'AX_NONE_OCR_NONE')
            self.assertFalse(checkin.tap_my_tab_from_verified_ui(duplicate_tabs, image_path='offline.png'))
            self.assertEqual(checkin.APP_UI_MY_TAB_NAV_REASON, 'AX_DUPLICATE')
        tap.assert_not_called()
        adb.assert_not_called()

    def test_ui_dump_timeout_uses_unique_ocr_navigation_once(self):
        account = account_page(checkin.EXPECTED_USER)
        image_path = Path(_EVIDENCE_TMP.name) / 'private-home.png'
        image = bytearray(24)
        image[:8] = b'\x89PNG\r\n\x1a\n'
        image[16:24] = struct.pack('>II', 720, 1280)
        image_path.write_bytes(image)
        box = (626, 1137, 674, 1176)
        with patch.object(probe, 'read_ui', side_effect=[TimeoutError('read_ui'), TimeoutError('read_ui'), account]), \
             patch.object(checkin, 'capture_private_screenshot', return_value=image_path) as capture, \
             patch.object(checkin, 'private_ocr_lines', side_effect=lambda _p, psm='11', region=None, timeout=10, normalize_to_reference=False:
                          [(checkin.MY_TAB_SHA256, box)] if psm == '11' else []) as ocr, \
             patch.object(probe, 'adb') as adb, patch.object(checkin.time, 'sleep'):
            ui, state = checkin.wait_for_account_ui(timeout=30)

        self.assertIs(ui, account)
        self.assertEqual(state, 'AUTHENTICATED_EXPECTED')
        self.assertEqual(capture.call_count, 4)
        self.assertGreater(ocr.call_count, 0)
        self.assertEqual(sum(call.kwargs.get('region') == checkin.LOGIN_SUBMIT_REGION for call in ocr.call_args_list), 2)
        adb.assert_called_once_with('shell', 'input', 'tap', '650', '1156')

    def test_ui_read_exception_records_ax_read_error_ocr_reason_without_tapping(self):
        image_path = Path(_EVIDENCE_TMP.name) / 'private-home-read-error.png'
        clock = [0.0]

        def monotonic():
            return clock[0]

        def sleep(seconds):
            clock[0] += seconds

        def empty_ocr(*_args, **_kwargs):
            checkin.PRIVATE_OCR_LAST_STATUS = 'EMPTY'
            return []

        with patch.object(probe, 'read_ui', side_effect=TimeoutError('read_ui')), \
             patch.object(checkin, 'capture_private_screenshot', return_value=image_path), \
             patch.object(checkin, 'inspect_ad_popup', return_value='CLEAR'), \
             patch.object(checkin, 'select_startup_route_from_screenshot', return_value=False), \
             patch.object(checkin, 'login_form_ocr_controls', return_value=False), \
             patch.object(checkin, 'tap_guest_login_and_capture', return_value=False), \
             patch.object(checkin, 'private_ocr_lines', side_effect=empty_ocr), \
             patch.object(checkin.time, 'monotonic', side_effect=monotonic), \
             patch.object(checkin.time, 'sleep', side_effect=sleep), \
             patch.object(probe, 'adb') as adb:
            ui, state = checkin.wait_for_account_ui(timeout=1)

        self.assertIsNone(ui)
        self.assertEqual(state, 'UNKNOWN')
        self.assertEqual(checkin.APP_UI_MY_TAB_NAV_REASON, 'AX_READ_ERROR_OCR_NONE')
        self.assertIn('_TAB_REASON_AX_READ_ERROR_OCR_NONE_CHECKIN_TAP_0', checkin.APP_UI_PUBLIC_DIAGNOSTIC)
        adb.assert_not_called()

    def test_non_ui_read_exception_is_not_mislabeled_as_ax_read_error(self):
        image_path = Path(_EVIDENCE_TMP.name) / 'private-home-overlay-error.png'
        clock = [0.0]
        overlay_calls = [0]

        def monotonic():
            return clock[0]

        def sleep(seconds):
            clock[0] += seconds

        def inspect_overlay(*_args, **_kwargs):
            overlay_calls[0] += 1
            if overlay_calls[0] == 1:
                raise RuntimeError('overlay inspection')
            return 'CLEAR'

        def empty_ocr(*_args, **_kwargs):
            checkin.PRIVATE_OCR_LAST_STATUS = 'EMPTY'
            return []

        unknown = ET.fromstring('<hierarchy><node class="android.webkit.WebView"/></hierarchy>')
        with patch.object(probe, 'read_ui', return_value=unknown), \
             patch.object(checkin, 'classify_account_ui', return_value='UNKNOWN'), \
             patch.object(checkin, 'capture_private_screenshot', return_value=image_path), \
             patch.object(checkin, 'inspect_ad_popup', side_effect=inspect_overlay), \
             patch.object(checkin, 'select_startup_route_from_screenshot', return_value=False), \
             patch.object(checkin, 'login_form_ocr_controls', return_value=False), \
             patch.object(checkin, 'tap_guest_login_and_capture', return_value=False), \
             patch.object(checkin, 'private_ocr_lines', side_effect=empty_ocr), \
             patch.object(checkin.time, 'monotonic', side_effect=monotonic), \
             patch.object(checkin.time, 'sleep', side_effect=sleep), \
             patch.object(probe, 'adb') as adb:
            ui, state = checkin.wait_for_account_ui(timeout=1)

        self.assertIsNone(ui)
        self.assertEqual(state, 'UNKNOWN')
        self.assertEqual(checkin.APP_UI_MY_TAB_NAV_REASON, 'OCR_NONE')
        self.assertIn('_TAB_REASON_OCR_NONE_CHECKIN_TAP_0', checkin.APP_UI_PUBLIC_DIAGNOSTIC)
        adb.assert_not_called()

    def test_guest_login_requires_unique_guest_and_personal_tab_fingerprints(self):
        image_path = Path(_EVIDENCE_TMP.name) / 'private-guest.png'
        guest = (checkin.GUEST_ACCOUNT_LABEL_SHA256, (239, 292, 375, 343))
        my_tab = (checkin.MY_TAB_SHA256, (626, 1138, 672, 1176))
        with patch.object(checkin, 'private_ocr_lines', side_effect=lambda _p, psm='11', region=None, timeout=10:
                          [guest] if psm == '6' else [my_tab]), \
             patch.object(probe, 'adb') as adb:
            self.assertTrue(checkin.tap_guest_login_from_screenshot(image_path))
        adb.assert_called_once_with('shell', 'input', 'tap', '307', '317')

        for outputs in (([], [my_tab]), ([guest], []), ([guest, guest], [my_tab]),
                        ([guest], [my_tab, my_tab])):
            with self.subTest(guest_hits=len(outputs[0]), my_hits=len(outputs[1])), \
                 patch.object(checkin, 'private_ocr_lines', side_effect=outputs), \
                 patch.object(probe, 'adb') as adb:
                self.assertFalse(checkin.tap_guest_login_from_screenshot(image_path))
                adb.assert_not_called()

    def test_guest_login_uses_immediate_post_my_snapshot_before_waiting_for_dump(self):
        unknown = ET.fromstring('<hierarchy><node class="android.webkit.WebView"/></hierarchy>')
        login = login_page()
        home_path = Path(_EVIDENCE_TMP.name) / 'private-home-immediate.png'
        guest_path = Path(_EVIDENCE_TMP.name) / 'private-guest-immediate.png'
        after_login_path = Path(_EVIDENCE_TMP.name) / 'private-after-login-immediate.png'
        my_tab = (checkin.MY_TAB_SHA256, (626, 1137, 674, 1176))
        guest = (checkin.GUEST_ACCOUNT_LABEL_SHA256, (239, 292, 375, 343))
        captured = []

        image = bytearray(24)
        image[:8] = b'\x89PNG\r\n\x1a\n'
        image[16:24] = struct.pack('>II', 720, 1280)
        for path in (home_path, guest_path, after_login_path):
            path.write_bytes(image)

        def capture(label, **kwargs):
            captured.append(label)
            if label in ('00-ui-ad-overlay-scan', '00-login-navigation', '00-home-navigation'):
                return home_path
            if label == '00-after-my-tab':
                return guest_path
            if label == '01-after-guest-login':
                return after_login_path
            return None

        def ocr_for_screen(path, psm='11', region=None, timeout=10, normalize_to_reference=False):
            if path == home_path:
                return [my_tab] if psm == '11' else []
            if path == guest_path:
                return [guest] if psm == '6' else [my_tab]
            return []

        with patch.object(probe, 'read_ui', side_effect=[unknown, login]), \
             patch.object(checkin, 'capture_private_screenshot', side_effect=capture), \
             patch.object(checkin, 'private_ocr_lines', side_effect=ocr_for_screen), \
             patch.object(probe, 'adb') as adb, \
             patch.object(probe, 'node_tap') as node_tap, \
             patch.object(checkin.time, 'sleep'):
            ui, state = checkin.wait_for_account_ui(timeout=30)

        self.assertIs(ui, login)
        self.assertEqual(state, 'LOGIN_FORM')
        self.assertEqual(captured, [
            '00-ui-ad-overlay-scan', '00-home-navigation', '00-after-my-tab',
            '01-after-guest-login', '00-ui-ad-overlay-scan',
        ])
        self.assertEqual(adb.call_args_list, [
            unittest.mock.call('shell', 'input', 'tap', '650', '1156'),
            unittest.mock.call('shell', 'input', 'tap', '307', '317'),
        ])
        node_tap.assert_not_called()

    def test_ui_dump_timeouts_can_reach_login_form_without_checkin_controls(self):
        login = login_page()
        home_path = Path(_EVIDENCE_TMP.name) / 'private-home.png'
        guest_path = Path(_EVIDENCE_TMP.name) / 'private-guest.png'
        post_login_path = Path(_EVIDENCE_TMP.name) / 'private-login.png'
        my_box = (626, 1137, 674, 1176)
        guest_box = (239, 292, 375, 343)
        image = bytearray(24)
        image[:8] = b'\x89PNG\r\n\x1a\n'
        image[16:24] = struct.pack('>II', 720, 1280)
        for path in (home_path, guest_path, post_login_path):
            path.write_bytes(image)

        def ocr_for_screen(_path, psm='11', region=None, timeout=10, normalize_to_reference=False):
            if _path == home_path:
                return [(checkin.MY_TAB_SHA256, my_box)] if psm == '11' else []
            if _path == guest_path:
                if psm == '6':
                    return [(checkin.GUEST_ACCOUNT_LABEL_SHA256, guest_box)]
                return [(checkin.MY_TAB_SHA256, my_box)]
            return []

        def capture(label, **kwargs):
            if label in ('00-login-navigation', '00-ui-ad-overlay-scan'):
                return home_path
            if label == '00-after-my-tab':
                return guest_path
            if label == '01-after-guest-login':
                return post_login_path
            return home_path

        with patch.object(probe, 'read_ui', side_effect=[TimeoutError('read_ui'), TimeoutError('read_ui'), login]), \
             patch.object(checkin, 'capture_private_screenshot', side_effect=capture), \
             patch.object(checkin, 'private_ocr_lines', side_effect=ocr_for_screen), \
             patch.object(probe, 'adb') as adb, patch.object(checkin.time, 'sleep'):
            ui, state = checkin.wait_for_account_ui(timeout=30)

        self.assertIs(ui, login)
        self.assertEqual(state, 'LOGIN_FORM')
        self.assertEqual(adb.call_args_list[0].args, ('shell', 'input', 'tap', '650', '1156'))
        self.assertEqual(adb.call_args_list[1].args, ('shell', 'input', 'tap', '307', '317'))

    def test_home_webview_without_unique_my_tab_fingerprint_never_taps(self):
        unknown = ET.fromstring('<hierarchy><node class="android.webkit.WebView"/></hierarchy>')
        image_path = Path(_EVIDENCE_TMP.name) / 'private-home.png'
        candidates = [
            [],
            [(checkin.MY_TAB_SHA256, (626, 1137, 674, 1176)),
             (checkin.MY_TAB_SHA256, (626, 1137, 674, 1176))],
            [(checkin.MY_TAB_SHA256, (626, 900, 674, 940))],
        ]
        for lines in candidates:
            with self.subTest(candidate_count=len(lines)), \
                 patch.object(checkin, 'capture_private_screenshot', return_value=image_path), \
                 patch.object(checkin, 'private_ocr_lines', return_value=lines), \
                 patch.object(probe, 'adb') as adb:
                self.assertFalse(checkin.tap_my_tab_from_verified_ui(unknown))
                adb.assert_not_called()

        with patch.object(checkin, 'capture_private_screenshot', return_value=image_path), \
             patch.object(checkin, 'private_ocr_lines', return_value=[]), \
             patch.object(probe, 'adb') as adb:
            self.assertFalse(checkin.tap_my_tab_from_verified_ui(None))
            adb.assert_not_called()

    def test_server_picker_ocr_is_hash_and_resolution_gated(self):
        image_path = Path(_EVIDENCE_TMP.name) / 'synthetic-server-picker.png'
        header = 'synthetic-modal-header'
        blocked = 'synthetic-blocked-header'
        columns = 'level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext'

        def write_png(size):
            data = bytearray(24)
            data[:8] = b'\x89PNG\r\n\x1a\n'
            data[16:24] = struct.pack('>II', *size)
            image_path.write_bytes(data)
            return image_path

        def tsv_row(text, block, left=266, top=543):
            return f'5\t1\t{block}\t1\t1\t1\t{left}\t{top}\t193\t43\t99\t{text}'

        def tsv_output(*rows):
            return (columns + '\n' + '\n'.join(rows) + '\n').encode('utf-8')

        title_hash = hashlib.sha256(header.encode('utf-8')).hexdigest()
        blocked_hash = hashlib.sha256(blocked.encode('utf-8')).hexdigest()
        write_png(checkin.SERVER_PICKER_SCREEN_SIZE)
        with patch.object(checkin, 'SERVER_PICKER_TITLE_SHA256', title_hash), \
             patch.object(checkin, 'SERVER_PICKER_BLOCKED_LINE_SHA256', frozenset((blocked_hash,))), \
             patch.object(checkin.subprocess, 'run', return_value=SimpleNamespace(stdout=tsv_output(tsv_row(header, 1)))) as ocr:
            self.assertTrue(checkin.known_startup_server_picker(image_path))
            ocr.assert_called_once()

        with patch.object(checkin, 'SERVER_PICKER_TITLE_SHA256', title_hash), \
             patch.object(checkin, 'SERVER_PICKER_BLOCKED_LINE_SHA256', frozenset((blocked_hash,))), \
             patch.object(checkin.subprocess, 'run', return_value=SimpleNamespace(stdout=tsv_output(tsv_row(header, 1), tsv_row(blocked, 2, 10, 10)))):
            self.assertFalse(checkin.known_startup_server_picker(image_path))

        with patch.object(checkin, 'SERVER_PICKER_TITLE_SHA256', title_hash), \
             patch.object(checkin, 'SERVER_PICKER_BLOCKED_LINE_SHA256', frozenset((blocked_hash,))), \
             patch.object(checkin.subprocess, 'run', return_value=SimpleNamespace(stdout=tsv_output(tsv_row(header, 1, 266, 700)))):
            self.assertFalse(checkin.known_startup_server_picker(image_path))

        write_png((720, 1180))
        with patch.object(checkin.subprocess, 'run') as ocr:
            self.assertFalse(checkin.known_startup_server_picker(image_path))
            ocr.assert_not_called()

    def test_server_picker_close_requires_recognition_and_targets_only_x(self):
        image_path = Path(_EVIDENCE_TMP.name) / 'synthetic-dismiss.png'
        image_path.write_bytes(b'private-test-image')
        with patch.object(checkin, 'capture_private_screenshot', return_value=image_path), \
             patch.object(checkin, 'known_startup_server_picker', return_value=False), \
             patch.object(probe, 'adb') as adb:
            self.assertFalse(checkin.dismiss_startup_server_picker())
            adb.assert_not_called()

        with patch.object(checkin, 'capture_private_screenshot', return_value=image_path), \
             patch.object(checkin, 'known_startup_server_picker', return_value=True), \
             patch.object(probe, 'adb') as adb, \
             patch.object(checkin.time, 'sleep'), \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(checkin.dismiss_startup_server_picker())
        adb.assert_called_once_with('shell', 'input', 'tap', '649', '560')

    def test_config_rejects_non_bot_domain_even_when_runtime_identity_matches(self):
        summary = Path(_EVIDENCE_TMP.name) / 'non-bot-account-summary.txt'
        summary.write_text('', encoding='utf-8')
        env = {
            'NCAT_USERNAME': 'owner@example.invalid',
            'NCAT_PASSWORD': 'mock-only-not-a-real-secret',
            'CHECKIN_MODE': 'verify',
            'GITHUB_STEP_SUMMARY': str(summary),
        }
        with patch.dict(os.environ, env, clear=True), \
             patch.object(checkin, 'EXPECTED_USER', 'owner@example.invalid'), \
             patch.object(checkin, 'start_app_and_wait_for_account_ui') as start_app, \
             patch.object(probe, 'adb') as adb, \
             contextlib.redirect_stdout(io.StringIO()):
            result = checkin.run()

        self.assertEqual(result, 1)
        start_app.assert_not_called()
        adb.assert_not_called()
        self.assertIn('result_code=STOP_ACCOUNT_CONFIG', summary.read_text(encoding='utf-8'))

    def test_other_bot_account_is_rejected_before_starting_app(self):
        env = {'NCAT_USERNAME': 'other@bot.cue.im', 'NCAT_PASSWORD': 'dummy', 'CHECKIN_MODE': 'verify'}
        with patch.dict(os.environ, env, clear=True), \
             patch.object(checkin, 'EXPECTED_USER', 'other@bot.cue.im'), \
             patch.object(checkin, 'start_app_and_wait_for_account_ui') as start, \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(checkin.run(), 1)
        start.assert_not_called()

    def test_exact_login_placeholders_are_allowed_but_other_prefill_is_not(self):
        form = ET.fromstring('<hierarchy>' + xml_node('txt_account', '请输入帐号(任意字符a-zA-Z下划线组合)')
                            + xml_node('txt_pwd', '请输入密码') + xml_node('btn_confirm', '登录') + '</hierarchy>')
        readback = ET.fromstring('<hierarchy>' + xml_node('txt_account', checkin.EXPECTED_USER)
                                + xml_node('txt_pwd', '请输入密码') + xml_node('btn_confirm', '登录') + '</hierarchy>')
        signed_in = account_page('nickname')
        with patch.object(probe, 'node_tap'), patch.object(probe, 'send_text') as send, \
             patch.object(probe, 'adb'), patch.object(probe, 'read_ui', side_effect=[readback, readback]), \
             patch.object(checkin, 'wait_for_account_ui', return_value=(signed_in, 'AUTHENTICATED_IDENTITY_UNVERIFIED')):
            ui, state = checkin.login_expected_account(form, 'LOGIN_FORM')
        self.assertIs(ui, signed_in)
        self.assertEqual(state, 'AUTHENTICATED_EXPECTED')
        self.assertEqual(send.call_count, 2)

    def test_optional_code_login_label_is_not_a_challenge_but_real_challenge_is(self):
        optional = login_page(extra=xml_node('method', '手机验证码登录'))
        required = login_page(extra=xml_node('challenge', '请输入验证码'))
        self.assertFalse(checkin.verification_required(optional))
        self.assertEqual(checkin.classify_account_ui(optional), 'LOGIN_FORM')
        self.assertTrue(checkin.verification_required(required))
        self.assertEqual(checkin.classify_account_ui(required), 'VERIFICATION_REQUIRED')
        with patch.object(probe, 'node_tap') as tap, patch.object(probe, 'send_text') as send, \
             contextlib.redirect_stdout(io.StringIO()):
            ui, state = checkin.login_expected_account(required, 'LOGIN_FORM')
        self.assertIsNone(ui)
        self.assertEqual(state, 'VERIFICATION_REQUIRED')
        tap.assert_not_called()
        send.assert_not_called()

    def test_private_ocr_crop_uses_psm7_and_maps_tsv_bounds_to_screen(self):
        image_path = Path(_EVIDENCE_TMP.name) / 'synthetic-crop.png'
        image = bytearray(24)
        image[:8] = b'\x89PNG\r\n\x1a\n'
        image[16:24] = struct.pack('>II', *checkin.SERVER_PICKER_SCREEN_SIZE)
        image_path.write_bytes(image)
        region = checkin.LOGIN_SUBMIT_REGION
        cropped = SimpleNamespace(save=lambda buffer, format: buffer.write(b'cropped-png'))

        class FakeScreen:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def crop(self, requested_region):
                self.requested_region = requested_region
                return cropped

        screen = FakeScreen()
        fake_pil = ModuleType('PIL')
        fake_pil.Image = SimpleNamespace(open=lambda source: screen)
        columns = 'level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext'
        output = (columns + '\n5\t1\t1\t1\t1\t1\t20\t10\t80\t25\t99\tlogin\n').encode()
        with patch.dict(sys.modules, {'PIL': fake_pil}), \
             patch.object(checkin.subprocess, 'run', return_value=SimpleNamespace(stdout=output)) as tesseract:
            lines = checkin.private_ocr_lines(image_path, psm='7', region=region)

        self.assertEqual(screen.requested_region, region)
        self.assertEqual(lines, [(hashlib.sha256(b'login').hexdigest(), (region[0] + 20, region[1] + 10, region[0] + 100, region[1] + 35))])
        args = tesseract.call_args
        self.assertEqual(args.args[0], ['tesseract', 'stdin', 'stdout', '-l', 'chi_sim+eng', '--psm', '7', 'tsv'])
        self.assertEqual(args.kwargs['input'], b'cropped-png')
        self.assertEqual(args.kwargs['timeout'], 10)

    def test_private_ocr_normalizes_scaled_portrait_tab_roi_to_reference_coordinates(self):
        image_path = Path(_EVIDENCE_TMP.name) / 'synthetic-1080x1920.png'
        image = bytearray(24)
        image[:8] = b'\x89PNG\r\n\x1a\n'
        image[16:24] = struct.pack('>II', 1080, 1920)
        image_path.write_bytes(image)
        cropped = SimpleNamespace(save=lambda buffer, format: buffer.write(b'cropped-png'))

        class FakeScreen:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def crop(self, requested_region):
                self.requested_region = requested_region
                return cropped

        screen = FakeScreen()
        fake_pil = ModuleType('PIL')
        fake_pil.Image = SimpleNamespace(open=lambda source: screen)
        columns = 'level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext'
        output = (columns + '\n5\t1\t1\t1\t1\t1\t30\t20\t70\t40\t99\t我的\n').encode()
        with patch.dict(sys.modules, {'PIL': fake_pil}), \
             patch.object(checkin.subprocess, 'run', return_value=SimpleNamespace(stdout=output)):
            lines = checkin.private_ocr_lines(
                image_path, psm='7', region=checkin.MY_TAB_REGION, normalize_to_reference=True
            )

        self.assertEqual(screen.requested_region, (900, 1650, 1065, 1785))
        self.assertEqual(lines, [(checkin.MY_TAB_SHA256, (620, 1113, 667, 1140))])
        self.assertEqual(checkin.PRIVATE_OCR_LAST_STATUS, 'LINES')

    def test_login_form_crop_fallback_rejects_missing_or_duplicate_button(self):
        image_path = Path(_EVIDENCE_TMP.name) / 'synthetic-login-crop.png'
        title = (checkin.LOGIN_TITLE_SHA256, (330, 80, 390, 105))
        tab = (checkin.LOGIN_ACCOUNT_TAB_SHA256, (50, 160, 210, 190))
        account = (checkin.LOGIN_ACCOUNT_PLACEHOLDER_SHA256, (140, 280, 500, 320))
        password = (checkin.LOGIN_PASSWORD_PLACEHOLDER_SHA256, (50, 400, 210, 430))
        button = (checkin.LOGIN_SUBMIT_SHA256, (300, 570, 420, 600))
        alternate_button = (checkin.LOGIN_SUBMIT_SHA256_ALTERNATE, button[1])

        for cropped_buttons, expected in (
            ([button], button[1]), ([alternate_button], button[1]),
            ([], None), ([button, button], None), ([button, alternate_button], None),
        ):
            calls = []

            def ocr(_path, psm='11', region=None, timeout=10):
                calls.append((psm, region))
                if psm == '6':
                    return [account]
                if psm == '7':
                    return cropped_buttons
                return [title, tab, password]

            with self.subTest(button_count=len(cropped_buttons)), \
                 patch.object(checkin, 'private_ocr_lines', side_effect=ocr):
                self.assertEqual(checkin.login_form_ocr_controls(image_path), expected)
            self.assertIn(('7', checkin.LOGIN_SUBMIT_REGION), calls)

    def test_login_form_ocr_requires_unique_known_fingerprints_and_account_match(self):
        image_path = Path(_EVIDENCE_TMP.name) / 'synthetic-login.png'
        title = (checkin.LOGIN_TITLE_SHA256, (330, 80, 390, 105))
        tab = (checkin.LOGIN_ACCOUNT_TAB_SHA256, (50, 160, 210, 190))
        account_placeholder = (checkin.LOGIN_ACCOUNT_PLACEHOLDER_SHA256, (140, 280, 500, 320))
        password_placeholder = (checkin.LOGIN_PASSWORD_PLACEHOLDER_SHA256, (50, 400, 210, 430))
        submit = (checkin.LOGIN_SUBMIT_SHA256, (250, 560, 470, 610))
        ocr11 = [title, tab, password_placeholder, submit]
        expected_digest = hashlib.sha256(checkin.EXPECTED_USER.casefold().encode()).hexdigest()

        def ocr(_path, psm='11', region=None, timeout=10):
            return [account_placeholder] if psm == '6' else list(ocr11)

        with patch.object(checkin, 'private_ocr_lines', side_effect=ocr):
            self.assertEqual(checkin.login_form_ocr_controls(image_path), submit[1])
            self.assertIsNone(checkin.login_form_ocr_controls(image_path, account_digest=expected_digest))
            self.assertIsNone(checkin.login_form_ocr_controls(image_path, password_placeholder='absent'))
            self.assertEqual(
                checkin.login_form_ocr_controls(image_path, password_placeholder='unknown'), None
            )

        with patch.object(checkin, 'private_ocr_lines', side_effect=lambda _p, psm='11', region=None, timeout=10:
                          [account_placeholder, account_placeholder] if psm == '6' else list(ocr11)):
            self.assertIsNone(checkin.login_form_ocr_controls(image_path))

        for duplicate_index in range(4):
            duplicated = list(ocr11)
            duplicated.insert(duplicate_index, duplicated[duplicate_index])
            with self.subTest(duplicate_index=duplicate_index), \
                 patch.object(checkin, 'private_ocr_lines', side_effect=lambda _p, psm='11', region=None, timeout=10:
                              [account_placeholder] if psm == '6' else duplicated):
                self.assertIsNone(checkin.login_form_ocr_controls(image_path))

        username_line = (expected_digest, (140, 280, 500, 320))
        password_filled_ocr = [title, tab, submit]
        with patch.object(checkin, 'private_ocr_lines', side_effect=lambda _p, psm='11', region=None, timeout=10:
                          [username_line] if psm == '6' else password_filled_ocr):
            self.assertEqual(
                checkin.login_form_ocr_controls(
                    image_path, account_digest=expected_digest, password_placeholder='absent'
                ),
                submit[1],
            )

    def test_ocr_login_submits_only_after_expected_username_and_form_are_reverified(self):
        initial = Path(_EVIDENCE_TMP.name) / 'synthetic-login-initial.png'
        username_filled = Path(_EVIDENCE_TMP.name) / 'synthetic-login-user.png'
        password_filled = Path(_EVIDENCE_TMP.name) / 'synthetic-login-password.png'
        checkin.OCR_LOGIN_FORM_PATH = initial
        title = (checkin.LOGIN_TITLE_SHA256, (330, 80, 390, 105))
        tab = (checkin.LOGIN_ACCOUNT_TAB_SHA256, (50, 160, 210, 190))
        account_placeholder = (checkin.LOGIN_ACCOUNT_PLACEHOLDER_SHA256, (140, 280, 500, 320))
        expected_digest = hashlib.sha256(checkin.EXPECTED_USER.casefold().encode()).hexdigest()
        expected_user = (expected_digest, (140, 280, 500, 320))
        password_placeholder = (checkin.LOGIN_PASSWORD_PLACEHOLDER_SHA256, (50, 400, 210, 430))
        submit = (checkin.LOGIN_SUBMIT_SHA256, (250, 560, 470, 610))

        button_box = (300, 570, 420, 600)

        def ocr(path, psm='11', region=None, timeout=10):
            if psm == '6':
                return [account_placeholder] if path == initial else [expected_user]
            if psm == '7':
                return [(checkin.LOGIN_SUBMIT_SHA256_ALTERNATE, button_box)] if path == password_filled and region == checkin.LOGIN_SUBMIT_REGION else []
            if path == password_filled:
                return [title, tab]
            return [title, tab, password_placeholder, submit]

        expected_page = account_page(checkin.EXPECTED_USER)
        with patch.object(checkin, 'private_ocr_lines', side_effect=ocr) as ocr_mock, \
             patch.object(checkin, 'verification_required_ocr', return_value=False), \
             patch.object(checkin, 'capture_private_screenshot', side_effect=[username_filled, password_filled]), \
             patch.object(checkin, 'wait_for_account_ui', return_value=(expected_page, 'AUTHENTICATED_EXPECTED')), \
             patch.object(checkin.time, 'sleep') as sleep, \
             patch.object(probe, 'adb') as adb, patch.object(probe, 'send_text') as send_text:
            ui, state = checkin.login_expected_account(None, 'LOGIN_FORM_OCR')

        self.assertIs(ui, expected_page)
        self.assertEqual(state, 'AUTHENTICATED_EXPECTED')
        self.assertTrue(checkin.LOGIN_USERNAME_VERIFIED_THIS_RUN)
        self.assertTrue(checkin.EXPECTED_ACCOUNT_VERIFIED_THIS_RUN)
        self.assertEqual([call.args[0] for call in send_text.call_args_list], [checkin.EXPECTED_USER, checkin.PASSWORD])
        self.assertEqual(sleep.call_args_list, [unittest.mock.call(1), unittest.mock.call(1)])
        self.assertEqual(adb.call_args_list, [
            unittest.mock.call('shell', 'input', 'tap', '360', '295'),
            unittest.mock.call('shell', 'input', 'keyevent', '4'),
            unittest.mock.call('shell', 'input', 'tap', '360', '418'),
            unittest.mock.call('shell', 'input', 'keyevent', '4'),
            unittest.mock.call('shell', 'input', 'tap', '360', '585'),
        ])
        self.assertIn(
            unittest.mock.call(password_filled, psm='7', region=checkin.LOGIN_SUBMIT_REGION, timeout=10),
            ocr_mock.call_args_list,
        )

    def test_ocr_login_wrong_username_readback_never_fills_password_or_submits(self):
        initial = Path(_EVIDENCE_TMP.name) / 'synthetic-login-initial-wrong.png'
        username_filled = Path(_EVIDENCE_TMP.name) / 'synthetic-login-user-wrong.png'
        checkin.OCR_LOGIN_FORM_PATH = initial
        title = (checkin.LOGIN_TITLE_SHA256, (330, 80, 390, 105))
        tab = (checkin.LOGIN_ACCOUNT_TAB_SHA256, (50, 160, 210, 190))
        account_placeholder = (checkin.LOGIN_ACCOUNT_PLACEHOLDER_SHA256, (140, 280, 500, 320))
        wrong_digest = hashlib.sha256(b'wrong@example.invalid').hexdigest()
        wrong_user = (wrong_digest, (140, 280, 500, 320))
        password_placeholder = (checkin.LOGIN_PASSWORD_PLACEHOLDER_SHA256, (50, 400, 210, 430))
        submit = (checkin.LOGIN_SUBMIT_SHA256, (250, 560, 470, 610))

        def ocr(path, psm='11', region=None, timeout=10):
            if psm == '6':
                return [account_placeholder] if path == initial else [wrong_user]
            return [title, tab, password_placeholder, submit]

        with patch.object(checkin, 'private_ocr_lines', side_effect=ocr), \
             patch.object(checkin, 'verification_required_ocr', return_value=False), \
             patch.object(checkin, 'capture_private_screenshot', return_value=username_filled), \
             patch.object(checkin, 'wait_for_account_ui') as wait, \
             patch.object(checkin.time, 'sleep'), \
             patch.object(probe, 'adb') as adb, patch.object(probe, 'send_text') as send_text, \
             contextlib.redirect_stdout(io.StringIO()):
            ui, state = checkin.login_expected_account(None, 'LOGIN_FORM_OCR')

        self.assertIsNone(ui)
        self.assertEqual(state, 'UNKNOWN')
        self.assertEqual(send_text.call_count, 1)
        self.assertEqual(send_text.call_args.args[0], checkin.EXPECTED_USER)
        self.assertEqual(adb.call_args_list, [
            unittest.mock.call('shell', 'input', 'tap', '360', '295'),
            unittest.mock.call('shell', 'input', 'keyevent', '4'),
        ])
        wait.assert_not_called()
        self.assertFalse(checkin.LOGIN_USERNAME_VERIFIED_THIS_RUN)
        self.assertFalse(checkin.EXPECTED_ACCOUNT_VERIFIED_THIS_RUN)

    def test_ocr_login_verification_challenge_blocks_all_credential_input_and_submit(self):
        image_path = Path(_EVIDENCE_TMP.name) / 'synthetic-login-captcha.png'
        checkin.OCR_LOGIN_FORM_PATH = image_path
        with patch.object(checkin, 'verification_required_ocr', return_value=True), \
             patch.object(probe, 'adb') as adb, patch.object(probe, 'send_text') as send_text, \
             contextlib.redirect_stdout(io.StringIO()):
            ui, state = checkin.login_expected_account(None, 'LOGIN_FORM_OCR')
        self.assertIsNone(ui)
        self.assertEqual(state, 'VERIFICATION_REQUIRED')
        adb.assert_not_called()
        send_text.assert_not_called()

    def test_ocr_login_challenge_after_input_never_submits_login(self):
        initial = Path(_EVIDENCE_TMP.name) / 'synthetic-login-challenge-initial.png'
        username_filled = Path(_EVIDENCE_TMP.name) / 'synthetic-login-challenge-user.png'
        password_filled = Path(_EVIDENCE_TMP.name) / 'synthetic-login-challenge-password.png'
        title = (checkin.LOGIN_TITLE_SHA256, (330, 80, 390, 105))
        tab = (checkin.LOGIN_ACCOUNT_TAB_SHA256, (50, 160, 210, 190))
        account_placeholder = (checkin.LOGIN_ACCOUNT_PLACEHOLDER_SHA256, (140, 280, 500, 320))
        expected_digest = hashlib.sha256(checkin.EXPECTED_USER.casefold().encode()).hexdigest()
        expected_user = (expected_digest, (140, 280, 500, 320))
        password_placeholder = (checkin.LOGIN_PASSWORD_PLACEHOLDER_SHA256, (50, 400, 210, 430))
        submit = (checkin.LOGIN_SUBMIT_SHA256, (250, 560, 470, 610))

        def ocr(path, psm='11', region=None, timeout=10):
            if psm == '6':
                return [account_placeholder] if path == initial else [expected_user]
            return [title, tab, submit] if path == password_filled else [title, tab, password_placeholder, submit]

        for challenge_at, expected_adb_calls, expected_text_calls in (
            (2, 2, 1),  # after the username readback
            (3, 4, 2),  # immediately before submission
        ):
            checkin.OCR_LOGIN_FORM_PATH = initial
            with self.subTest(challenge_at=challenge_at), \
                 patch.object(checkin, 'private_ocr_lines', side_effect=ocr), \
                 patch.object(checkin, 'verification_required_ocr', side_effect=(
                     (False, True) if challenge_at == 2 else (False, False, True)
                 )), \
                 patch.object(checkin, 'capture_private_screenshot', side_effect=[username_filled, password_filled]), \
                 patch.object(checkin, 'wait_for_account_ui') as wait, \
                 patch.object(checkin.time, 'sleep'), \
                 patch.object(probe, 'adb') as adb, patch.object(probe, 'send_text') as send_text, \
                 contextlib.redirect_stdout(io.StringIO()):
                ui, state = checkin.login_expected_account(None, 'LOGIN_FORM_OCR')
            self.assertIsNone(ui)
            self.assertEqual(state, 'VERIFICATION_REQUIRED')
            self.assertEqual(adb.call_count, expected_adb_calls)
            self.assertEqual(send_text.call_count, expected_text_calls)
            wait.assert_not_called()
            self.assertFalse(checkin.EXPECTED_ACCOUNT_VERIFIED_THIS_RUN)

    def test_verify_mode_ocr_login_challenge_never_reaches_checkin_controls(self):
        summary = Path(_EVIDENCE_TMP.name) / 'verify-ocr-login-blocked.txt'
        summary.write_text('', encoding='utf-8')
        env = {
            'NCAT_USERNAME': checkin.EXPECTED_USER,
            'NCAT_PASSWORD': 'mock-only-not-a-real-secret',
            'CHECKIN_MODE': 'verify',
            'GITHUB_STEP_SUMMARY': str(summary),
        }
        with patch.dict(os.environ, env, clear=True), \
             patch.object(checkin, 'start_app_and_wait_for_account_ui', return_value=(None, 'LOGIN_FORM_OCR')), \
             patch.object(checkin, 'login_expected_account', return_value=(None, 'VERIFICATION_REQUIRED')), \
             patch.object(probe, 'node_tap') as tap, patch.object(probe, 'adb') as adb, \
             contextlib.redirect_stdout(io.StringIO()):
            result = checkin.run()
        self.assertEqual(result, 1)
        tap.assert_not_called()
        adb.assert_not_called()
        lines = summary.read_text(encoding='utf-8').splitlines()
        self.assertEqual(lines[4], 'entry_click_attempted=no')
        self.assertEqual(lines[5], 'confirmation_click_attempted=no')
        self.assertEqual(lines[3], 'attempted_routes=none')
        self.assertEqual(lines[6], 'result_code=STOP_VERIFICATION_REQUIRED')

    def test_verify_mode_accessibility_challenge_stops_with_explicit_code(self):
        summary = Path(_EVIDENCE_TMP.name) / 'verify-accessibility-challenge.txt'
        summary.write_text('', encoding='utf-8')
        env = {
            'NCAT_USERNAME': checkin.EXPECTED_USER,
            'NCAT_PASSWORD': 'mock-only-not-a-real-secret',
            'CHECKIN_MODE': 'verify',
            'GITHUB_STEP_SUMMARY': str(summary),
        }
        with patch.dict(os.environ, env, clear=True), \
             patch.object(checkin, 'start_app_and_wait_for_account_ui', return_value=(None, 'VERIFICATION_REQUIRED')), \
             patch.object(checkin, 'login_expected_account') as login, \
             patch.object(probe, 'node_tap') as tap, patch.object(probe, 'adb') as adb, \
             contextlib.redirect_stdout(io.StringIO()):
            result = checkin.run()
        self.assertEqual(result, 1)
        login.assert_not_called()
        tap.assert_not_called()
        adb.assert_not_called()
        lines = summary.read_text(encoding='utf-8').splitlines()
        self.assertEqual(lines[3], 'attempted_routes=none')
        self.assertEqual(lines[4], 'entry_click_attempted=no')
        self.assertEqual(lines[5], 'confirmation_click_attempted=no')
        self.assertEqual(lines[6], 'result_code=STOP_VERIFICATION_REQUIRED')

    def test_post_login_waits_through_login_form_until_account_page(self):
        account = account_page(checkin.EXPECTED_USER)
        with patch.object(probe, 'read_ui', side_effect=[login_page(), account]), patch.object(checkin.time, 'sleep'):
            ui, state = checkin.wait_for_account_ui(timeout=10, post_login=True)
        self.assertIs(ui, account)
        self.assertEqual(state, 'AUTHENTICATED_EXPECTED')

    def test_ui_dump_and_retrieval_share_one_deadline(self):
        seen = []
        commands = []
        def fake_adb(*args, **kwargs):
            seen.append(kwargs['timeout'])
            commands.append(args)
            return b'<hierarchy/>' if kwargs.get('capture') else b''
        with patch.object(probe, 'adb', side_effect=fake_adb), \
             patch.object(probe.time, 'monotonic', side_effect=[100.0, 100.0, 104.0]):
            probe.read_ui(timeout=10)
        self.assertEqual(seen, [10.0, 6.0])
        self.assertEqual(commands, [
            ('shell', 'uiautomator', 'dump', '--compressed', '/sdcard/ui.xml'),
            ('exec-out', 'cat', '/sdcard/ui.xml'),
        ])

    def test_picker_selects_only_uniquely_recognized_startup_route(self):
        image = Path(_EVIDENCE_TMP.name) / 'startup-test.png'
        image.write_bytes(b'placeholder')
        route = (checkin.STARTUP_ROUTE_SHA256, (59, 790, 130, 826))
        with patch.object(checkin, 'capture_private_screenshot', return_value=image), \
             patch.object(checkin, 'known_startup_server_picker', return_value=True), \
             patch.object(checkin, 'private_ocr_lines', return_value=[route]), \
             patch.object(probe, 'adb') as adb, patch.object(checkin.time, 'sleep'):
            self.assertTrue(checkin.select_startup_route())
        adb.assert_called_once_with('shell', 'input', 'tap', '94', '808')
        with patch.object(checkin, 'capture_private_screenshot', return_value=image), \
             patch.object(checkin, 'known_startup_server_picker', return_value=True), \
             patch.object(checkin, 'private_ocr_lines', return_value=[route, route]), \
             patch.object(probe, 'adb') as adb:
            self.assertFalse(checkin.select_startup_route())
        adb.assert_not_called()

    def test_system_overlay_requires_both_fingerprints_in_expected_regions(self):
        lines = [(checkin.IMMERSIVE_TITLE_SHA256, (97, 198, 497, 245)),
                 (checkin.IMMERSIVE_BUTTON_SHA256, (511, 392, 596, 413))]
        # Replace the setUp mock locally so the real function is exercised.
        self.overlay.stop()
        with patch.object(checkin, 'capture_private_screenshot'), \
             patch.object(checkin, 'private_ocr_lines', return_value=lines), \
             patch.object(probe, 'adb') as adb, patch.object(checkin.time, 'sleep'):
            self.assertTrue(checkin.dismiss_immersive_confirmation())
        adb.assert_called_once_with('shell', 'input', 'tap', '553', '402')
        with patch.object(checkin, 'capture_private_screenshot'), \
             patch.object(checkin, 'private_ocr_lines', return_value=lines[:1]), \
             patch.object(probe, 'adb') as adb:
            self.assertFalse(checkin.dismiss_immersive_confirmation())
        adb.assert_not_called()
        self.overlay.start()


if __name__ == '__main__':
    unittest.main()
