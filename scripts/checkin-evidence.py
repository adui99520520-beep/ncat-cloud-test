#!/usr/bin/env python3
"""Controlled check-in with private, encrypted evidence. Never logs credentials."""
import csv
import importlib.util
import hashlib
import os
import re
import struct
import subprocess
import sys
import time
import json
import xml.etree.ElementTree as ET
from pathlib import Path

BASE = Path(os.environ.get('EVIDENCE_DIR', 'checkin-evidence'))
BASE.mkdir(parents=True, exist_ok=True)
COUNTDOWN_LOG = BASE / 'countdown-observations.txt'
COUNTDOWN_LOG.write_text('Observed countdown values after entry tap:\n', encoding='utf-8')
spec = importlib.util.spec_from_file_location('probe', 'scripts/login-probe.py')
p = importlib.util.module_from_spec(spec)
spec.loader.exec_module(p)

EXPECTED_USER = os.environ.get('NCAT_USERNAME', '')
# SHA-256 of the sole authorized account, normalized to lowercase UTF-8.
EXPECTED_USER_SHA256 = 'f5d1b7f756ff854bb84f45a7692f67688bae24338a1e607c748d9d028fa98d52'
ALLOWED_SERVERS = ('精品1', '精品2', '精品3', '优化1', '精品5')
UNKNOWN_CURRENT_LINE = '未知'
APP_UI_READY_TIMEOUT = 90
APP_UI_POLL_INTERVAL = 2
APP_UI_COMMAND_TIMEOUT = 12
CHECKIN_TARGET_WAIT_TIMEOUT = 90
CHECKIN_POLL_INTERVAL = 1.0
OVERLAY_OCR_TIMEOUT = 3
SIGNIN_PAGE_AVAILABLE_LABELS = frozenset(('点击签到', '待签到'))
SIGNIN_PAGE_SIGNED_LABELS = frozenset(('已签到', '今日已签到'))
AD_TEXT_MARKERS = ('广告', '推广', '赞助', 'sponsored', 'advertisement')
POPUP_CONTAINER_MARKERS = ('dialog', 'popup', 'modal', 'overlay')
SEMANTIC_CLOSE_LABELS = frozenset(('关闭', '关闭广告', '跳过', '跳过广告', 'close', 'closead', 'skip', 'skipad'))
X_CLOSE_LABELS = frozenset(('x', '×', '✕', '✖'))
SERVER_PICKER_SCREEN_SIZE = (720, 1280)
SERVER_PICKER_CLOSE_POINT = (649, 560)
SERVER_PICKER_TITLE_REGION = (240, 520, 500, 610)
SERVER_PICKER_TITLE_SHA256 = 'bf3aeb791e4c5554a2fea0b40e287cb651cf74c2ee59c1588b1775cc2b1cc83e'
SERVER_PICKER_BLOCKED_LINE_SHA256 = frozenset((
    'bb015c60bafc8a96801eb9ae7d19b76f52d869ea143ec54d6060fcafe6710cd6',
    '7926aa2f17ad546856b7fbf5a716d8f68853b87bf508d1ea2f793431169086f2',
    '78641f96bc729820e7bef828389ad89da51205ed7ee48ab6c33155ab8249a37b',
    'e54154cc0a4e97e99609fad08e18f6b463e7c530d836baef6d67c1ec11ddde59',
))
# OCR fingerprints and bounding regions from the verified 720x1280 app/system UI.
STARTUP_ROUTE_SHA256 = '55bc1fa66a5ebf812a58144def91f048060ca09ad3bcfbd4e735ac143829a05e'
IMMERSIVE_TITLE_SHA256 = 'aa71767d04e2f704ff06501779731c070bfdc96efc2b3fe948c4de33c88fd94b'
IMMERSIVE_BUTTON_SHA256 = '2d01727feba29c4d72b8ac64b9d73d02c77c42b19798de2d105d4e51c6a807bf'
MY_TAB_SHA256 = '7f1d9dd04cd1c7b8d8ab488980624bde64ea370ebafc9eb7b1c4d8dc757c976a'
MY_TAB_REGION = (600, 1100, 710, 1190)
GUEST_ACCOUNT_LABEL_SHA256 = '70b03a96d5545d93802d8c2bda657c1e07434926b397a4cefa60ca6776bc35a0'
GUEST_ACCOUNT_LABEL_REGION = (210, 270, 410, 365)
LOGIN_TITLE_SHA256 = 'afc7352ab0ba85d36f6339a14ddf862a9c53499241daf776e5f5ffcfa3dd4b4a'
LOGIN_TITLE_REGION = (300, 60, 420, 130)
LOGIN_ACCOUNT_TAB_SHA256 = '164c7afc61581e9e8c4408d3f9b9363c8e8d5aad337f49a5983644857e4ca52b'
LOGIN_ACCOUNT_TAB_REGION = (40, 140, 220, 220)
LOGIN_ACCOUNT_PLACEHOLDER_SHA256 = '40a5927435eece4cc9e41b944cf501c17e518c78873c6f94b2a64a3f87162cb0'
LOGIN_ACCOUNT_FIELD_REGION = (110, 250, 650, 350)
LOGIN_PASSWORD_PLACEHOLDER_SHA256 = '7320d4aeab6434a74880b7f151061c06cff88e2119fd1cf1521d955826b73024'
LOGIN_PASSWORD_FIELD_REGION = (40, 370, 280, 470)
LOGIN_SUBMIT_SHA256 = '6527c9361a2f469c5275afcb5d06e53013367cd231995de13dc7218711388382'
LOGIN_SUBMIT_SHA256_ALTERNATE = '2b7ef5ff39d1aade6447aaab792b0e57bdafb4798bba10ed99071e3867ac2a0e'
LOGIN_SUBMIT_SHA256_VARIANTS = frozenset((LOGIN_SUBMIT_SHA256, LOGIN_SUBMIT_SHA256_ALTERNATE))
LOGIN_SUBMIT_REGION = (20, 530, 700, 640)
LOGIN_ACCOUNT_TAP_POINT = (360, 295)
LOGIN_PASSWORD_TAP_POINT = (360, 418)
APP_UI_DIAGNOSTIC_STATES = frozenset((
    'NOT_READ', 'UNKNOWN', 'AUTHENTICATED_EXPECTED', 'AUTHENTICATED_OTHER_ACCOUNT',
    'AUTHENTICATED_IDENTITY_UNVERIFIED', 'OTHER_EMAIL_VISIBLE', 'LOGIN_FORM',
    'LOGIN_FORM_OCR', 'LOGGED_OUT', 'VERIFICATION_REQUIRED', 'AUTHENTICATED',
))
APP_UI_DIAGNOSTIC_OVERLAYS = frozenset(('NOT_CHECKED', 'CLEAR', 'WAIT', 'DISMISSED', 'UNKNOWN'))
APP_UI_PUBLIC_OPERATIONS = frozenset((
    'NOT_STARTED', 'UI_READ', 'UI_CLASSIFY', 'SCREENSHOT', 'OVERLAY_INSPECT', 'OVERLAY_WAIT',
    'IMMERSIVE_DISMISS', 'STARTUP_ROUTE_SELECT', 'VERIFY_OCR', 'LOGIN_FORM_OCR',
    'GUEST_LOGIN_NAV', 'MY_TAB_NAV', 'RECOVERY_SCREENSHOT', 'RECOVERY_OVERLAY',
    'RECOVERY_WAIT', 'RECOVERY_DISMISS', 'OTHER',
))
APP_UI_PUBLIC_MY_TAB_NAV_REASONS = frozenset((
    'NOT_ATTEMPTED', 'AX_DUPLICATE', 'AX_TAP_ERROR', 'AX_TAPPED', 'OCR_ERROR',
    'OCR_NONE', 'OCR_MULTI', 'OCR_TAP_ERROR', 'OCR_TAPPED',
    'AX_NONE_OCR_ERROR', 'AX_NONE_OCR_NONE', 'AX_NONE_OCR_MULTI',
    'AX_READ_ERROR_OCR_ERROR', 'AX_READ_ERROR_OCR_NONE', 'AX_READ_ERROR_OCR_MULTI',
    'AX_BOUNDS_OCR_ERROR', 'AX_BOUNDS_OCR_NONE', 'AX_BOUNDS_OCR_MULTI',
    'AX_REGION_OCR_ERROR', 'AX_REGION_OCR_NONE', 'AX_REGION_OCR_MULTI',
))
APP_UI_PUBLIC_ERROR_CATEGORIES = {
    'TimeoutError': 'TIMEOUT', 'TimeoutExpired': 'TIMEOUT',
    'CalledProcessError': 'PROCESS', 'FileNotFoundError': 'IO', 'PermissionError': 'IO',
    'ConnectionError': 'IO', 'OSError': 'IO', 'RuntimeError': 'RUNTIME',
}
APP_UI_DIAGNOSTIC_FINGERPRINTS = (
    ('STARTUP_ROUTE', (STARTUP_ROUTE_SHA256,)),
    ('IMMERSIVE_TITLE', (IMMERSIVE_TITLE_SHA256,)),
    ('IMMERSIVE_BUTTON', (IMMERSIVE_BUTTON_SHA256,)),
    ('MY_TAB', (MY_TAB_SHA256,)),
    ('GUEST_ACCOUNT_ENTRY', (GUEST_ACCOUNT_LABEL_SHA256,)),
    ('LOGIN_TITLE', (LOGIN_TITLE_SHA256,)),
    ('LOGIN_ACCOUNT_TAB', (LOGIN_ACCOUNT_TAB_SHA256,)),
    ('LOGIN_ACCOUNT_FIELD', (LOGIN_ACCOUNT_PLACEHOLDER_SHA256, EXPECTED_USER_SHA256)),
    ('LOGIN_PASSWORD_FIELD', (LOGIN_PASSWORD_PLACEHOLDER_SHA256,)),
    ('LOGIN_SUBMIT', tuple(LOGIN_SUBMIT_SHA256_VARIANTS)),
    ('SERVER_PICKER_TITLE', (SERVER_PICKER_TITLE_SHA256,)),
)
# Use the explicitly requested priority; visit each supported line at most once.
PREFERRED_SERVERS = ('精品3', '精品1', '精品2', '优化1', '精品5')
USERNAME = ''
PASSWORD = ''
AUTHENTICATED = False
EXPECTED_ACCOUNT_VERIFIED_THIS_RUN = False
LOGIN_USERNAME_VERIFIED_THIS_RUN = False
OCR_LOGIN_FORM_PATH = None
INITIAL_STATUS_AVAILABLE = False
ATTEMPTED_SERVERS = set()
CURRENT_LINE_UNVERIFIED = False
IDENTITY_BLOCKED = False
CHECKIN_MODE = 'checkin'
SUMMARY_MODE = 'checkin'
SUMMARY_IDENTITY_STATUS = 'UNKNOWN'
SUMMARY_TODAY_STATUS = 'NOT_READ'
SUMMARY_ATTEMPTED_ROUTES = []
ENTRY_CLICK_ATTEMPTED = False
CONFIRM_CLICK_ATTEMPTED = False
SUMMARY_RESULT_CODE = 'NOT_STARTED'
SUMMARY_RESULT_CODES = frozenset((
    'NOT_STARTED', 'STOP_INVALID_MODE', 'STOP_ACCOUNT_CONFIG',
    'STOP_IDENTITY_UNVERIFIED', 'STOP_VERIFICATION_REQUIRED', 'STOP_APP_UI_UNKNOWN', 'STOP_STATUS_UNKNOWN',
    'STOP_CHECKIN_STATUS_CONFLICT', 'STOP_SIGNIN_PAGE_UNCONFIRMED',
    'STOP_CURRENT_LINE_UNKNOWN_AND_STATUS_UNAVAILABLE',
    'ALREADY_CHECKED_IN', 'VERIFY_STATUS_AVAILABLE', 'CHECKIN_IN_PROGRESS',
    'CHECKIN_COMPLETE', 'CHECKIN_STOP', 'STOP_ERROR', 'STOP_NETWORK_IO_EXHAUSTED',
))
APP_UI_PUBLIC_DIAGNOSTIC = 'UNAVAILABLE'
APP_UI_MY_TAB_NAV_REASON = 'NOT_ATTEMPTED'
PRIVATE_OCR_LAST_STATUS = 'NOT_RUN'


def identity_summary_code(state):
    if state == 'AUTHENTICATED_EXPECTED':
        return 'VERIFIED_EXPECTED'
    if state in ('AUTHENTICATED_OTHER_ACCOUNT', 'OTHER_EMAIL_VISIBLE'):
        return 'OTHER_ACCOUNT'
    if state == 'AUTHENTICATED_IDENTITY_UNVERIFIED':
        return 'UNVERIFIED'
    return 'UNKNOWN'


def write_step_summary():
    """Append only allowlisted status codes, supported routes, and click booleans."""
    summary_path = os.environ.get('GITHUB_STEP_SUMMARY', '')
    if not summary_path:
        return
    mode = SUMMARY_MODE if SUMMARY_MODE in ('checkin', 'verify', 'invalid') else 'invalid'
    identity = SUMMARY_IDENTITY_STATUS if SUMMARY_IDENTITY_STATUS in (
        'UNKNOWN', 'VERIFIED_EXPECTED', 'UNVERIFIED', 'OTHER_ACCOUNT'
    ) else 'UNKNOWN'
    status = SUMMARY_TODAY_STATUS if SUMMARY_TODAY_STATUS in (
        'NOT_READ', 'AVAILABLE', 'SIGNED_IN', 'UNKNOWN'
    ) else 'UNKNOWN'
    routes = []
    for server in SUMMARY_ATTEMPTED_ROUTES:
        if (server in ALLOWED_SERVERS or server == UNKNOWN_CURRENT_LINE) and server not in routes:
            routes.append(server)
            if len(routes) == len(ALLOWED_SERVERS) + 1:
                break
    result = SUMMARY_RESULT_CODE if SUMMARY_RESULT_CODE in SUMMARY_RESULT_CODES else 'UNKNOWN'
    diagnostic_pattern = (
        r'STATE_(?:NOT_READ|UNKNOWN|ACCOUNT_SCREEN|LOGIN_SCREEN|IDENTITY_GATE|OTHER)'
        r'_OVERLAY_(?:NOT_CHECKED|CLEAR|WAIT|DISMISSED|UNKNOWN)'
        r'_ERROR_(?:NONE|TIMEOUT|PROCESS|IO|RUNTIME|OTHER)'
        r'_OP_(?:NOT_STARTED|UI_READ|UI_CLASSIFY|SCREENSHOT|OVERLAY_INSPECT|OVERLAY_WAIT|'
        r'IMMERSIVE_DISMISS|STARTUP_ROUTE_SELECT|VERIFY_OCR|LOGIN_FORM_OCR|GUEST_LOGIN_NAV|'
        r'MY_TAB_NAV|RECOVERY_SCREENSHOT|RECOVERY_OVERLAY|RECOVERY_WAIT|RECOVERY_DISMISS|OTHER)'
        r'_TIMEOUT_[0-9]{1,3}_LOOPS_[0-9]{1,4}_EXC_[0-9]{1,4}_NAV_[01]{3}'
        r'_TAB_REASON_(?:NOT_ATTEMPTED|AX_DUPLICATE|AX_TAP_ERROR|AX_TAPPED|OCR_ERROR|OCR_NONE|'
        r'OCR_MULTI|OCR_TAP_ERROR|OCR_TAPPED|AX_NONE_OCR_ERROR|AX_NONE_OCR_NONE|AX_NONE_OCR_MULTI|'
        r'AX_READ_ERROR_OCR_ERROR|AX_READ_ERROR_OCR_NONE|AX_READ_ERROR_OCR_MULTI|'
        r'AX_BOUNDS_OCR_ERROR|AX_BOUNDS_OCR_NONE|AX_BOUNDS_OCR_MULTI|AX_REGION_OCR_ERROR|'
        r'AX_REGION_OCR_NONE|AX_REGION_OCR_MULTI)_CHECKIN_TAP_0'
    )
    diagnostic = APP_UI_PUBLIC_DIAGNOSTIC
    if not re.fullmatch(diagnostic_pattern, diagnostic):
        diagnostic = 'UNAVAILABLE'
    lines = (
        'mode=' + mode,
        'identity_status=' + identity,
        'today_status=' + status,
        'attempted_routes=' + (','.join(routes) if routes else 'none'),
        'entry_click_attempted=' + ('yes' if ENTRY_CLICK_ATTEMPTED else 'no'),
        'confirmation_click_attempted=' + ('yes' if CONFIRM_CLICK_ATTEMPTED else 'no'),
        'result_code=' + result,
        'app_ui_diagnostic=' + diagnostic,
    )
    try:
        with open(summary_path, 'a', encoding='utf-8') as output:
            output.write('\n'.join(lines) + '\n')
    except Exception:
        print('STEP_SUMMARY_WRITE=FAILED', flush=True)


def record_route_attempt(server):
    """Record a route only when its check-in entry tap is about to be attempted."""
    if (server not in ALLOWED_SERVERS and server != UNKNOWN_CURRENT_LINE) or server in SUMMARY_ATTEMPTED_ROUTES:
        return False
    if len(SUMMARY_ATTEMPTED_ROUTES) >= len(ALLOWED_SERVERS) + 1:
        return False
    SUMMARY_ATTEMPTED_ROUTES.append(server)
    return True


def scrub(value):
    value = str(value or '')
    for secret in (USERNAME, PASSWORD):
        if secret:
            value = value.replace(secret, '[REDACTED]')
    value = re.sub(r'(?i)(password|passwd|pwd|token|secret)(\s*[=:：]\s*)[^\s,;]+', r'\1\2[REDACTED]', value)
    value = re.sub(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}', '[EMAIL_REDACTED]', value)
    return value


def texts(root):
    if root is None:
        return []
    return [value for node in root.iter() for value in (node.get('text', ''), node.get('content-desc', '')) if value]


def success(root):
    values = texts(root)
    return any(any(marker in value for marker in ('签到成功', '今日已签到', '已经签到', '已签到', '签到完成')) for value in values)


def compact_text(value):
    return re.sub(r'\s+', '', str(value or '')).lower()


def has_network_io_error(value):
    value = compact_text(value)
    return bool(re.search(r'网络[i1l]/?[o0]异常|network[i1l]/?[o0]exception', value, re.I)) or '网络io异常' in value


def image_has_network_io_error(image_path, timeout=10):
    """OCR the disposable screenshot in memory; never emit OCR text to Actions logs."""
    if not image_path or not Path(image_path).is_file():
        return False
    try:
        result = subprocess.run(
            ['tesseract', str(image_path), 'stdout', '-l', 'chi_sim+eng', '--psm', '11'],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=max(0.1, timeout),
            check=False,
        )
        return has_network_io_error(result.stdout.decode('utf-8', errors='ignore'))
    except (OSError, subprocess.SubprocessError):
        return False


def network_io_error(root=None, image_path=None, inspect_logcat=True, timeout=APP_UI_COMMAND_TIMEOUT):
    if any(has_network_io_error(value) for value in texts(root)):
        return True
    deadline = time.monotonic() + max(0.0, timeout)
    remaining = deadline - time.monotonic()
    if remaining > 0 and image_has_network_io_error(image_path, timeout=min(10, remaining)):
        return True
    if inspect_logcat:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        try:
            logcat = p.adb(
                'logcat', '-d', '-t', '350', capture=True, timeout=remaining
            ).decode('utf-8', errors='ignore')
            if has_network_io_error(logcat):
                return True
        except Exception:
            pass
    return False


def clear_logcat():
    try:
        p.adb('logcat', '-c')
    except Exception:
        pass


def countdown_values(root):
    values = []
    pattern = re.compile(r'(?:倒计时\s*[:：]?\s*)?(\d+)\s*(秒|s)(?:后)?|倒计时\s*[:：]?\s*(\d+)', re.I)
    for value in texts(root):
        for match in pattern.finditer(value):
            number = match.group(1) or match.group(3)
            unit = match.group(2) or ''
            label = number + unit
            if label not in values:
                values.append(label)
    return values


def private_ocr_text(image_path, timeout=OVERLAY_OCR_TIMEOUT):
    """Read possible ad/countdown words in memory; never persist or print OCR text."""
    if not image_path or not Path(image_path).is_file():
        return ''
    try:
        result = subprocess.run(
            ['tesseract', str(image_path), 'stdout', '-l', 'chi_sim+eng', '--psm', '11'],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=max(0.1, timeout),
            check=False,
        )
        return result.stdout.decode('utf-8', errors='ignore')
    except (OSError, subprocess.SubprocessError):
        return ''


def has_countdown_text(value):
    value = compact_text(value)
    return '倒计时' in value or bool(re.search(r'\d{1,3}\s*(?:秒|s)(?:后|内|可)?|skipin\d{1,3}', value, re.I))


def parent_nodes(root):
    return {child: parent for parent in root.iter() for child in parent}


def node_labels(node):
    return tuple(compact_text(value) for value in (node.get('text', ''), node.get('content-desc', '')) if value.strip())


def node_is_visible_enabled(node):
    return node.get('visible-to-user') == 'true' and node.get('enabled') == 'true'


def node_has_bounds(node):
    bounds = node_bounds(node)
    return bool(bounds and bounds[2] > bounds[0] and bounds[3] > bounds[1])


def is_ad_content_node(node, parents):
    current = node
    while current is not None:
        values = ' '.join((current.get('resource-id', ''), current.get('class', ''),
                           current.get('text', ''), current.get('content-desc', ''))).lower()
        if any(marker in values for marker in ('adview', 'ad_container', 'advert', 'sponsored', 'promotion', '推广', '广告')):
            return True
        current = parents.get(current)
    return False


def _actionable_semantic_node(root, label_node, parents, role_markers=()):
    """Return a visible button-like node for one label, never a broad clickable card."""
    current = label_node
    is_label_node = True
    while current is not None:
        resource_id = current.get('resource-id', '').lower()
        class_name = current.get('class', '').lower()
        button_role = 'button' in class_name or any(marker in resource_id for marker in role_markers)
        self_clickable = is_label_node and current.get('clickable') == 'true'
        parent_button = not is_label_node and button_role
        if (node_is_visible_enabled(current) and node_has_bounds(current)
                and (self_clickable or button_role or parent_button)):
            return current
        current = parents.get(current)
        is_label_node = False
    return None


def find_today_signin_target(root):
    """Find visible, enabled semantic check-in entries; ignore ad descendants."""
    if root is None:
        return {}
    parents = parent_nodes(root)
    matches = {}
    for node in root.iter():
        if '今日签到' not in node_labels(node):
            continue
        if is_ad_content_node(node, parents):
            continue
        target = _actionable_semantic_node(
            root, node, parents, role_markers=('accelerate', 'checkin', 'signin', 'sign_in')
        )
        if target is not None:
            matches[node_bounds(target)] = target
    return matches


def _popup_structure_present(root):
    return any(
        any(marker in (node.get('resource-id', '') + ' ' + node.get('class', '')).lower()
            for marker in POPUP_CONTAINER_MARKERS)
        for node in root.iter()
    )


def _close_control_targets(root):
    if root is None:
        return {}
    parents = parent_nodes(root)
    matches = {}
    for node in root.iter():
        labels = node_labels(node)
        close_label = next((label for label in labels if label in SEMANTIC_CLOSE_LABELS or label in X_CLOSE_LABELS), '')
        if not close_label:
            continue
        target = _actionable_semantic_node(
            root, node, parents, role_markers=('close', 'dismiss', 'skip')
        )
        if target is None:
            continue
        if close_label in X_CLOSE_LABELS:
            chain = []
            current = node
            while current is not None:
                chain.append(' '.join((current.get('resource-id', ''), current.get('content-desc', ''),
                                       current.get('class', ''))).lower())
                current = parents.get(current)
            if not any(marker in value for value in chain for marker in ('close', 'dismiss', 'skip', 'dialog', 'popup', 'modal', 'overlay')):
                continue
        matches[node_bounds(target)] = (target, close_label)
    return matches


def inspect_ad_popup(root, image_path=None, deadline=None, allow_dismiss=True):
    """Dismiss only one explicit close/skip control; countdowns and uncertain overlays wait."""
    tree_values = texts(root) if root is not None else []
    tree_joined = compact_text(' '.join(tree_values))
    countdown = (bool(countdown_values(root)) if root is not None else False) or has_countdown_text(tree_joined)
    close_targets = _close_control_targets(root)
    popup_structure = _popup_structure_present(root) if root is not None else False
    node_metadata = compact_text(' '.join(
        node.get('resource-id', '') + ' ' + node.get('class', '') for node in root.iter()
    )) if root is not None else ''
    webview_present = root is not None and any('webview' in node.get('class', '').lower() for node in root.iter())
    ocr_text = ''
    if image_path is not None or webview_present or popup_structure or close_targets or countdown:
        remaining = max(0.1, deadline - time.monotonic()) if deadline is not None else OVERLAY_OCR_TIMEOUT
        if image_path is None:
            image_path = capture_private_screenshot('03-ad-overlay-scan', timeout=min(8, remaining))
        ocr_text = private_ocr_text(image_path, timeout=min(OVERLAY_OCR_TIMEOUT, remaining))
    ocr_compact = compact_text(ocr_text)
    countdown = countdown or has_countdown_text(ocr_compact)
    ad_marker = any(marker in tree_joined or marker in node_metadata or marker in ocr_compact
                    for marker in AD_TEXT_MARKERS + ('adview', 'ad_container', 'advert'))
    close_words_without_control = any(
        marker in ocr_compact for marker in ('关闭', '跳过', 'close', 'skip', '×', '✕')
    ) and not close_targets

    if countdown:
        return 'WAIT'
    if len(close_targets) > 1:
        return 'WAIT'
    if len(close_targets) == 1:
        target, label = next(iter(close_targets.values()))
        explicit_skip = label in ('跳过', '跳过广告', 'skip', 'skipad')
        explicit_close = label in ('关闭广告', 'closead')
        target_hint = ' '.join((target.get('resource-id', ''), target.get('content-desc', ''),
                                target.get('class', ''))).lower()
        explicit_close = explicit_close or (
            label in ('关闭', 'close') and any(marker in target_hint for marker in ('close', 'dismiss'))
        )
        if popup_structure or ad_marker or explicit_skip or explicit_close:
            if not allow_dismiss:
                return 'WAIT'
            p.node_tap(target)
            print('AD_OVERLAY=DISMISSED_UNIQUE_CONTROL', flush=True)
            return 'DISMISSED'
        return 'WAIT'
    if popup_structure or close_words_without_control:
        return 'WAIT'
    if root is None:
        if not image_path or not Path(image_path).is_file():
            return 'WAIT'
        known_fingerprints = {
            MY_TAB_SHA256, GUEST_ACCOUNT_LABEL_SHA256, LOGIN_TITLE_SHA256,
            LOGIN_ACCOUNT_TAB_SHA256, STARTUP_ROUTE_SHA256,
        }
        remaining = max(0.1, deadline - time.monotonic()) if deadline is not None else 10
        if not any(digest in known_fingerprints
                   for digest, _ in private_ocr_lines(image_path, timeout=min(10, remaining))):
            return 'WAIT'
    return 'CLEAR'


def record_countdown(root, entry_time, seen):
    for value in countdown_values(root):
        if value in seen:
            continue
        seen.add(value)
        line = f't+{time.monotonic() - entry_time:.2f}s {value}'
        with COUNTDOWN_LOG.open('a', encoding='utf-8') as output:
            output.write(line + '\n')
        print('COUNTDOWN_OBSERVED=YES', flush=True)


def account_screen(root):
    ids = [node.get('resource-id', '') for node in root.iter()]
    return any(value.endswith(':id/txt_accelerate') for value in ids) and any(value.endswith(':id/txt_user') for value in ids)


def account_identity_status(root):
    if not account_screen(root):
        return 'NOT_ACCOUNT_SCREEN'
    expected = EXPECTED_USER.casefold()
    values = [
        value.strip()
        for node in root.iter()
        for value in (node.get('text', ''), node.get('content-desc', ''))
        if value.strip()
    ]
    emails = [email.casefold() for value in values for email in re.findall(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}', value)]
    if any(email != expected for email in emails):
        return 'OTHER_ACCOUNT'
    if expected in emails:
        return 'EXPECTED_ACCOUNT'
    return 'UNVERIFIED'


def visible_other_email(root):
    expected = EXPECTED_USER.casefold()
    return any(
        email.casefold() != expected
        for value in texts(root)
        for email in re.findall(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}', value)
    )


def block_on_other_email(root):
    global IDENTITY_BLOCKED, SUMMARY_IDENTITY_STATUS
    if visible_other_email(root):
        IDENTITY_BLOCKED = True
        SUMMARY_IDENTITY_STATUS = 'OTHER_ACCOUNT'
        return True
    return False


def authenticated_account_screen(root):
    if not account_screen(root) or verification_required(root):
        return False
    identity = account_identity_status(root)
    if identity == 'OTHER_ACCOUNT':
        return False
    if identity == 'EXPECTED_ACCOUNT':
        return True
    return EXPECTED_ACCOUNT_VERIFIED_THIS_RUN


def account_status(root, require_persistent=False):
    if not account_screen(root):
        return 'NOT_ACCOUNT_SCREEN'
    if not require_persistent and success(root):
        return 'SIGNED_IN'
    try:
        button = p.node_by_id(root, 'txt_accelerate').get('text', '').strip()
    except Exception:
        return 'UNKNOWN'
    if button == '今日签到':
        return 'AVAILABLE'
    if '已签到' in button:
        return 'SIGNED_IN'
    return 'UNKNOWN'


def signin_page_status(root):
    """Classify only exact persistent check-in-page labels, never a toast alone."""
    if root is None or account_screen(root) or verification_required(root):
        return 'UNKNOWN'
    labels = {label for node in root.iter() for label in node_labels(node)}
    signed = bool(labels & SIGNIN_PAGE_SIGNED_LABELS)
    available = bool(labels & SIGNIN_PAGE_AVAILABLE_LABELS)
    if signed and available:
        return 'CONFLICT'
    if signed:
        return 'SIGNED_IN'
    if available:
        return 'AVAILABLE'
    return 'UNKNOWN'


def classify_account_ui(root):
    if root is None:
        return 'UNKNOWN'
    if verification_required(root):
        return 'VERIFICATION_REQUIRED'
    state = p.account_state(root)
    if state == 'AUTHENTICATED':
        identity = account_identity_status(root)
        if identity == 'EXPECTED_ACCOUNT':
            return 'AUTHENTICATED_EXPECTED'
        if identity == 'OTHER_ACCOUNT':
            return 'AUTHENTICATED_OTHER_ACCOUNT'
        if EXPECTED_ACCOUNT_VERIFIED_THIS_RUN and account_screen(root):
            return 'AUTHENTICATED_EXPECTED'
        return 'AUTHENTICATED_IDENTITY_UNVERIFIED'
    if visible_other_email(root):
        return 'OTHER_EMAIL_VISIBLE'
    return state


def verification_required(root):
    """Block actual verification challenges, not unselected login-method labels."""
    for node in root.iter():
        values = ' '.join((node.get('text', ''), node.get('content-desc', ''),
                           node.get('resource-id', ''))).lower()
        if verification_required_text(values):
            return True
        if ('验证码' in values or 'captcha' in values) and node.get('class', '').endswith('EditText'):
            return True
    return False


def verification_required_text(value):
    challenge_markers = (
        '请输入验证码', '输入验证码', '验证码错误', '验证码不正确', '验证码已过期',
        '滑动验证', '人机验证', '安全验证', '验证身份', '图形验证',
        'captcha', 'verify you are human', 'verification code required',
    )
    value = str(value or '').lower()
    return any(marker in value for marker in challenge_markers)


def verification_required_ocr(image_path, timeout=10):
    """Check an encrypted-evidence screenshot in memory without emitting OCR text."""
    if not image_path or not Path(image_path).is_file():
        return False
    try:
        result = subprocess.run(
            ['tesseract', str(image_path), 'stdout', '-l', 'chi_sim+eng', '--psm', '11'],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=max(0.1, timeout),
            check=False,
        )
        return verification_required_text(result.stdout.decode('utf-8', errors='ignore'))
    except (OSError, subprocess.SubprocessError):
        return False


def tap_my_tab_from_verified_ui(ui, image_path=None, timeout=10):
    """Navigate only via one exact accessibility label or its OCR fingerprint."""
    global APP_UI_MY_TAB_NAV_REASON
    my_tabs = p.exact_text_nodes(ui, '我的') if ui is not None else []
    accessibility_result = 'AX_NONE'
    if len(my_tabs) > 1:
        APP_UI_MY_TAB_NAV_REASON = 'AX_DUPLICATE'
        return False
    if len(my_tabs) == 1:
        bounds = node_bounds(my_tabs[0])
        if not bounds:
            accessibility_result = 'AX_BOUNDS'
        elif (
            MY_TAB_REGION[0] <= bounds[0] < bounds[2] <= MY_TAB_REGION[2]
            and MY_TAB_REGION[1] <= bounds[1] < bounds[3] <= MY_TAB_REGION[3]
        ):
            APP_UI_MY_TAB_NAV_REASON = 'AX_TAP_ERROR'
            p.node_tap(my_tabs[0])
            APP_UI_MY_TAB_NAV_REASON = 'AX_TAPPED'
            return True
        else:
            accessibility_result = 'AX_REGION'
    capture_budget = min(8, max(0.1, timeout / 2))
    if image_path is None:
        image_path = capture_private_screenshot('00-home-navigation', timeout=capture_budget)
    return tap_my_tab_from_screenshot(
        image_path, timeout=max(0.1, timeout - capture_budget),
        accessibility_result=accessibility_result,
    )


def tap_my_tab_from_screenshot(image_path, timeout=10, accessibility_result=None):
    global APP_UI_MY_TAB_NAV_REASON
    prefixes = {'AX_NONE', 'AX_READ_ERROR', 'AX_BOUNDS', 'AX_REGION'}
    accessibility_result = accessibility_result if accessibility_result in prefixes else None
    APP_UI_MY_TAB_NAV_REASON = (
        accessibility_result + '_OCR_ERROR' if accessibility_result else 'OCR_ERROR'
    )
    matches = lines_in_region(
        private_ocr_lines(
            image_path, timeout=max(0.1, timeout), normalize_to_reference=True
        ),
        MY_TAB_SHA256, MY_TAB_REGION,
    )
    if len(matches) != 1:
        ocr_failed = PRIVATE_OCR_LAST_STATUS in (
            'MISSING_IMAGE', 'INVALID_IMAGE', 'UNSUPPORTED_SIZE', 'INVALID_REGION',
            'OCR_TIMEOUT', 'OCR_ERROR',
        )
        suffix = 'OCR_ERROR' if ocr_failed else ('OCR_NONE' if not matches else 'OCR_MULTI')
        APP_UI_MY_TAB_NAV_REASON = (
            accessibility_result + '_' + suffix if accessibility_result else suffix
        )
        return False
    left, top, right, bottom = matches[0]
    dimensions = png_dimensions(image_path)
    if dimensions is None:
        APP_UI_MY_TAB_NAV_REASON = (
            accessibility_result + '_OCR_ERROR' if accessibility_result else 'OCR_ERROR'
        )
        return False
    screen_width, screen_height = dimensions
    scale_x = screen_width / SERVER_PICKER_SCREEN_SIZE[0]
    scale_y = screen_height / SERVER_PICKER_SCREEN_SIZE[1]
    tap_x = int(round(((left + right) / 2) * scale_x))
    tap_y = int(round(((top + bottom) / 2) * scale_y))
    if not (0 <= tap_x < screen_width and 0 <= tap_y < screen_height):
        APP_UI_MY_TAB_NAV_REASON = (
            accessibility_result + '_OCR_ERROR' if accessibility_result else 'OCR_ERROR'
        )
        return False
    APP_UI_MY_TAB_NAV_REASON = 'OCR_TAP_ERROR'
    p.adb('shell', 'input', 'tap', str(tap_x), str(tap_y))
    print('APP_UI_MY_TAB_NAVIGATION=OCR_CLICKED', flush=True)
    APP_UI_MY_TAB_NAV_REASON = 'OCR_TAPPED'
    return True


def tap_guest_login_from_screenshot(image_path, timeout=10):
    """Open login only when both the guest label and personal-tab fingerprint are unique."""
    guest = lines_in_region(
        private_ocr_lines(image_path, psm='6', timeout=max(0.1, timeout / 2)),
        GUEST_ACCOUNT_LABEL_SHA256,
        GUEST_ACCOUNT_LABEL_REGION,
    )
    if len(guest) != 1:
        return False
    my_tab = lines_in_region(
        private_ocr_lines(image_path, timeout=max(0.1, timeout / 2)), MY_TAB_SHA256, MY_TAB_REGION
    )
    if len(my_tab) != 1:
        return False
    left, top, right, bottom = guest[0]
    p.adb('shell', 'input', 'tap', str((left + right) // 2), str((top + bottom) // 2))
    print('APP_UI_GUEST_LOGIN_NAVIGATION=OCR_CLICKED', flush=True)
    return True


def tap_guest_login_and_capture(image_path, timeout=10):
    """Tap a uniquely identified guest entry, then keep a private post-tap screenshot."""
    global OCR_LOGIN_FORM_PATH
    if not tap_guest_login_from_screenshot(image_path, timeout=timeout):
        return False
    post_login_path = capture_private_screenshot('01-after-guest-login', timeout=min(8, timeout))
    if login_form_ocr_controls(post_login_path, timeout=max(0.1, timeout - 8)):
        OCR_LOGIN_FORM_PATH = post_login_path
    return True


def wait_for_account_ui(timeout=APP_UI_READY_TIMEOUT, post_login=False):
    """Wait only a bounded time for an unambiguous account or login UI."""
    global OCR_LOGIN_FORM_PATH, APP_UI_PUBLIC_DIAGNOSTIC, APP_UI_MY_TAB_NAV_REASON
    OCR_LOGIN_FORM_PATH = None
    APP_UI_PUBLIC_DIAGNOSTIC = 'UNAVAILABLE'
    APP_UI_MY_TAB_NAV_REASON = 'NOT_ATTEMPTED'
    deadline = time.monotonic() + max(0.0, timeout)
    last_error_class = ''
    last_ui = None
    last_state = 'NOT_READ'
    last_overlay = 'NOT_CHECKED'
    last_operation = 'NOT_STARTED'
    loop_count = 0
    exception_count = 0
    my_navigation_tapped = False
    guest_login_tapped = False
    startup_route_tapped = False
    while True:
        loop_count += 1
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        call_timeout = max(0.1, min(APP_UI_COMMAND_TIMEOUT, remaining / 2))
        try:
            last_operation = 'UI_READ'
            ui = p.read_ui(timeout=call_timeout)
            last_operation = 'UI_CLASSIFY'
            state = classify_account_ui(ui)
            last_ui = ui
            last_state = state if state in APP_UI_DIAGNOSTIC_STATES else 'UNKNOWN'
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            last_operation = 'SCREENSHOT'
            image_path = capture_private_screenshot('00-ui-ad-overlay-scan', timeout=min(8, remaining))
            last_operation = 'OVERLAY_INSPECT'
            overlay = inspect_ad_popup(ui, image_path, deadline=deadline)
            last_overlay = overlay if overlay in APP_UI_DIAGNOSTIC_OVERLAYS else 'UNKNOWN'
            if overlay != 'CLEAR':
                if overlay == 'WAIT':
                    last_operation = 'OVERLAY_WAIT'
                    time.sleep(min(CHECKIN_POLL_INTERVAL, max(0.05, remaining)))
                continue
            last_operation = 'IMMERSIVE_DISMISS'
            if dismiss_immersive_confirmation(image_path=image_path, deadline=deadline):
                continue
            if state == 'UNKNOWN' and not startup_route_tapped:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                last_operation = 'STARTUP_ROUTE_SELECT'
                startup_route_tapped = select_startup_route_from_screenshot(image_path, timeout=remaining)
                if startup_route_tapped:
                    continue
            if state != 'UNKNOWN' and not (post_login and state in ('LOGIN_FORM', 'LOGGED_OUT')):
                return ui, state
            if state == 'UNKNOWN' and not guest_login_tapped:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                if post_login:
                    last_operation = 'VERIFY_OCR'
                    if verification_required_ocr(image_path, timeout=remaining):
                        return None, 'VERIFICATION_REQUIRED'
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                last_operation = 'LOGIN_FORM_OCR'
                if login_form_ocr_controls(image_path, timeout=remaining):
                    OCR_LOGIN_FORM_PATH = image_path
                    return None, 'LOGIN_FORM_OCR'
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                last_operation = 'GUEST_LOGIN_NAV'
                guest_login_tapped = tap_guest_login_and_capture(image_path, timeout=remaining)
                if OCR_LOGIN_FORM_PATH:
                    return None, 'LOGIN_FORM_OCR'
            if state == 'UNKNOWN' and not guest_login_tapped and not my_navigation_tapped:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                last_operation = 'MY_TAB_NAV'
                my_navigation_tapped = tap_my_tab_from_verified_ui(ui, timeout=remaining)
                if my_navigation_tapped:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    last_operation = 'SCREENSHOT'
                    image_path = capture_private_screenshot('00-after-my-tab', timeout=min(8, max(0.1, remaining / 2)))
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    last_operation = 'GUEST_LOGIN_NAV'
                    guest_login_tapped = tap_guest_login_and_capture(image_path, timeout=remaining)
                    if OCR_LOGIN_FORM_PATH:
                        return None, 'LOGIN_FORM_OCR'
        except Exception as exc:
            exception_count += 1
            last_error_class = type(exc).__name__
            failed_operation = last_operation
            try:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                last_operation = 'RECOVERY_SCREENSHOT'
                image_path = capture_private_screenshot('00-login-navigation', timeout=min(8, remaining))
                last_operation = 'RECOVERY_OVERLAY'
                overlay = inspect_ad_popup(None, image_path, deadline=deadline)
                if overlay != 'CLEAR':
                    if overlay == 'WAIT':
                        last_operation = 'RECOVERY_WAIT'
                        time.sleep(min(CHECKIN_POLL_INTERVAL, max(0.05, remaining)))
                    continue
                last_operation = 'RECOVERY_DISMISS'
                if dismiss_immersive_confirmation(image_path=image_path, deadline=deadline):
                    continue
                if not startup_route_tapped:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    last_operation = 'STARTUP_ROUTE_SELECT'
                    startup_route_tapped = select_startup_route_from_screenshot(image_path, timeout=remaining)
                    if startup_route_tapped:
                        continue
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                if post_login:
                    last_operation = 'VERIFY_OCR'
                    if verification_required_ocr(image_path, timeout=remaining):
                        return None, 'VERIFICATION_REQUIRED'
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                last_operation = 'LOGIN_FORM_OCR'
                if login_form_ocr_controls(image_path, timeout=remaining):
                    OCR_LOGIN_FORM_PATH = image_path
                    return None, 'LOGIN_FORM_OCR'
                if not guest_login_tapped:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    last_operation = 'GUEST_LOGIN_NAV'
                    guest_login_tapped = tap_guest_login_and_capture(image_path, timeout=remaining)
                    if OCR_LOGIN_FORM_PATH:
                        return None, 'LOGIN_FORM_OCR'
                if not guest_login_tapped and not my_navigation_tapped:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    last_operation = 'MY_TAB_NAV'
                    my_navigation_tapped = tap_my_tab_from_screenshot(
                        image_path, timeout=remaining,
                        accessibility_result='AX_READ_ERROR' if failed_operation == 'UI_READ' else None,
                    )
                    if my_navigation_tapped:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            break
                        last_operation = 'SCREENSHOT'
                        image_path = capture_private_screenshot('00-after-my-tab', timeout=min(8, max(0.1, remaining / 2)))
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            break
                        last_operation = 'GUEST_LOGIN_NAV'
                        guest_login_tapped = tap_guest_login_and_capture(image_path, timeout=remaining)
                        if OCR_LOGIN_FORM_PATH:
                            return None, 'LOGIN_FORM_OCR'
            except Exception as navigation_exc:
                exception_count += 1
                last_error_class = type(navigation_exc).__name__
        remaining = deadline - time.monotonic()
        if remaining > 0:
            time.sleep(min(APP_UI_POLL_INTERVAL, remaining))
    print('APP_UI_WAIT=TIMEOUT', flush=True)
    if last_error_class:
        print('APP_UI_LAST_ERROR_CLASS=' + last_error_class, flush=True)
    APP_UI_PUBLIC_DIAGNOSTIC = app_ui_public_diagnostic_code(
        last_state=last_state, overlay_state=last_overlay, last_error_class=last_error_class,
        last_operation=last_operation, timeout=timeout, loop_count=loop_count,
        exception_count=exception_count, navigation_tapped={
            'startup_route': startup_route_tapped,
            'guest_login': guest_login_tapped,
            'my_tab': my_navigation_tapped,
        }, my_tab_navigation_reason=APP_UI_MY_TAB_NAV_REASON,
    )
    print('APP_UI_DIAGNOSTIC_SAFE=' + APP_UI_PUBLIC_DIAGNOSTIC, flush=True)
    image_path = capture_private_screenshot('00-app-ui-unknown')
    write_app_ui_diagnostic(
        image_path=image_path,
        root=last_ui,
        last_state=last_state,
        overlay_state=last_overlay,
        last_error_class=last_error_class,
        loop_count=loop_count,
        exception_count=exception_count,
        post_login=post_login,
        navigation_tapped={
            'startup_route': startup_route_tapped,
            'guest_login': guest_login_tapped,
            'my_tab': my_navigation_tapped,
        },
    )
    return None, 'UNKNOWN'


def start_app_and_wait_for_account_ui():
    p.adb('shell', 'am', 'start', '-n', p.PKG + '/com.salmon.film.main.ui.SplashActivity')
    return wait_for_account_ui()


def exact_text_nodes(root, value):
    return [node for node in root.iter() if node.get('text', '').strip() == value or node.get('content-desc', '').strip() == value]


def node_bounds(node):
    values = list(map(int, re.findall(r'\d+', node.get('bounds', ''))))
    return tuple(values) if len(values) == 4 else None


def tap_unique_text(root, value):
    matches = exact_text_nodes(root, value)
    if len(matches) != 1:
        return False
    bounds = node_bounds(matches[0])
    if not bounds or bounds[2] <= bounds[0] or bounds[3] <= bounds[1]:
        return False
    p.node_tap(matches[0])
    return True


def capture_private_screenshot(label, timeout=8):
    """Save only a screenshot to the private run directory; the workflow encrypts it."""
    image_path = BASE / (label + '.png')
    try:
        image_path.write_bytes(p.adb('exec-out', 'screencap', '-p', capture=True, timeout=max(0.1, timeout)))
    except Exception as exc:
        print('EVIDENCE_SCREENSHOT_ERROR=' + type(exc).__name__, flush=True)
        image_path = None
    return image_path


def png_dimensions(image_path):
    if not image_path or not Path(image_path).is_file():
        return None
    try:
        image = Path(image_path).read_bytes()
        if not image.startswith(b'\x89PNG\r\n\x1a\n') or len(image) < 24:
            return None
        width, height = struct.unpack('>II', image[16:24])
        return (width, height) if width > 0 and height > 0 else None
    except (OSError, struct.error):
        return None


def private_ocr_lines(image_path, psm='11', region=None, timeout=10,
                      normalize_to_reference=False):
    """Return in-memory OCR line hashes and boxes; never print page text."""
    global PRIVATE_OCR_LAST_STATUS
    PRIVATE_OCR_LAST_STATUS = 'OCR_ERROR'
    if not image_path or not Path(image_path).is_file():
        PRIVATE_OCR_LAST_STATUS = 'MISSING_IMAGE'
        return []
    if (region is None and psm not in ('6', '11')) or (region is not None and psm != '7'):
        PRIVATE_OCR_LAST_STATUS = 'INVALID_REGION'
        return []
    try:
        image = Path(image_path).read_bytes()
        if not image.startswith(b'\x89PNG\r\n\x1a\n') or len(image) < 24:
            PRIVATE_OCR_LAST_STATUS = 'INVALID_IMAGE'
            return []
        screen_width, screen_height = struct.unpack('>II', image[16:24])
        reference_width, reference_height = SERVER_PICKER_SCREEN_SIZE
        if normalize_to_reference:
            aspect = screen_width / screen_height if screen_height else 0
            if (not 360 <= screen_width <= 4320 or not 640 <= screen_height <= 7680
                    or screen_width >= screen_height or not 0.35 <= aspect <= 0.8):
                PRIVATE_OCR_LAST_STATUS = 'UNSUPPORTED_SIZE'
                return []
            scale_x = screen_width / reference_width
            scale_y = screen_height / reference_height
        elif (screen_width, screen_height) != SERVER_PICKER_SCREEN_SIZE:
            PRIVATE_OCR_LAST_STATUS = 'UNSUPPORTED_SIZE'
            return []
        else:
            scale_x = scale_y = 1.0
        import io
        x_offset = y_offset = 0
        ocr_input = None
        source = str(image_path)
        if region is not None:
            left, top, right, bottom = region
            if not (0 <= left < right <= reference_width and
                    0 <= top < bottom <= reference_height):
                PRIVATE_OCR_LAST_STATUS = 'INVALID_REGION'
                return []
            actual_region = (
                int(round(left * scale_x)), int(round(top * scale_y)),
                int(round(right * scale_x)), int(round(bottom * scale_y)),
            )
            if not (0 <= actual_region[0] < actual_region[2] <= screen_width and
                    0 <= actual_region[1] < actual_region[3] <= screen_height):
                PRIVATE_OCR_LAST_STATUS = 'INVALID_REGION'
                return []
            from PIL import Image
            with Image.open(io.BytesIO(image)) as screen:
                cropped = screen.crop(actual_region)
                buffer = io.BytesIO()
                cropped.save(buffer, format='PNG')
                ocr_input = buffer.getvalue()
            source = 'stdin'
            x_offset, y_offset = actual_region[0], actual_region[1]
        result = subprocess.run(
            ['tesseract', source, 'stdout', '-l', 'chi_sim+eng', '--psm', psm, 'tsv'],
            input=ocr_input,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=max(0.1, timeout),
            check=False,
        )
        if getattr(result, 'returncode', 0) != 0:
            PRIVATE_OCR_LAST_STATUS = 'OCR_ERROR'
            return []
        groups = {}
        rows = csv.DictReader(io.StringIO(result.stdout.decode('utf-8', errors='ignore')), delimiter='\t')
        for row in rows:
            text = compact_text(row.get('text', ''))
            if not text:
                continue
            try:
                key = tuple(row[name] for name in ('page_num', 'block_num', 'par_num', 'line_num'))
                left, top = int(row['left']), int(row['top'])
                right, bottom = left + int(row['width']), top + int(row['height'])
            except (KeyError, TypeError, ValueError):
                continue
            groups.setdefault(key, []).append((text, left, top, right, bottom))

        lines = []
        for items in groups.values():
            line_text = ''.join(item[0] for item in items)
            digest = hashlib.sha256(line_text.encode('utf-8')).hexdigest()
            left = min(item[1] for item in items)
            top = min(item[2] for item in items)
            right = max(item[3] for item in items)
            bottom = max(item[4] for item in items)
            lines.append((digest, (
                int(round((left + x_offset) / scale_x)),
                int(round((top + y_offset) / scale_y)),
                int(round((right + x_offset) / scale_x)),
                int(round((bottom + y_offset) / scale_y)),
            )))
        PRIVATE_OCR_LAST_STATUS = 'LINES' if lines else 'EMPTY'
        return lines
    except subprocess.TimeoutExpired:
        PRIVATE_OCR_LAST_STATUS = 'OCR_TIMEOUT'
        return []
    except (ImportError, OSError, subprocess.SubprocessError, struct.error, csv.Error,
            ZeroDivisionError, ValueError):
        PRIVATE_OCR_LAST_STATUS = 'OCR_ERROR'
        return []


def _app_ui_tree_metadata(root):
    if root is None:
        return {'available': False, 'node_count': 0, 'structure_sha256': None}
    try:
        nodes = list(root.iter())
        structure = []
        for node in nodes:
            resource_id = node.get('resource-id', '')
            resource_suffix = resource_id.rsplit('/', 1)[-1] if resource_id else ''
            structure.append('|'.join((
                node.tag or '', node.get('class', ''), resource_suffix,
                node.get('clickable', ''), node.get('enabled', ''), node.get('visible-to-user', ''),
            )))
        digest = hashlib.sha256('\n'.join(structure).encode('utf-8')).hexdigest()
        return {'available': True, 'node_count': len(nodes), 'structure_sha256': digest}
    except Exception:
        return {'available': False, 'node_count': 0, 'structure_sha256': None}


def _private_screenshot_metadata(image_path):
    if not image_path or not Path(image_path).is_file():
        return {'available': False, 'byte_length': 0, 'sha256': None, 'dimensions': None}
    try:
        image = Path(image_path).read_bytes()
        dimensions = None
        if image.startswith(b'\x89PNG\r\n\x1a\n') and len(image) >= 24:
            dimensions = list(struct.unpack('>II', image[16:24]))
        return {
            'available': True,
            'byte_length': len(image),
            'sha256': hashlib.sha256(image).hexdigest(),
            'dimensions': dimensions,
        }
    except OSError:
        return {'available': False, 'byte_length': 0, 'sha256': None, 'dimensions': None}


def _public_diagnostic_count(value, maximum):
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError, OverflowError):
        return maximum
    return max(0, min(maximum, number))


def app_ui_public_diagnostic_code(last_state, overlay_state, last_error_class, last_operation,
                                  timeout, loop_count, exception_count, navigation_tapped,
                                  my_tab_navigation_reason='NOT_ATTEMPTED'):
    """Return fixed non-identifying categories and bounded counts for public run summaries."""
    if last_state in ('NOT_READ', 'UNKNOWN'):
        state = last_state
    elif last_state in (
        'AUTHENTICATED_EXPECTED', 'AUTHENTICATED_OTHER_ACCOUNT',
        'AUTHENTICATED_IDENTITY_UNVERIFIED', 'OTHER_EMAIL_VISIBLE', 'AUTHENTICATED',
    ):
        state = 'ACCOUNT_SCREEN'
    elif last_state in ('LOGIN_FORM', 'LOGIN_FORM_OCR', 'LOGGED_OUT'):
        state = 'LOGIN_SCREEN'
    elif last_state == 'VERIFICATION_REQUIRED':
        state = 'IDENTITY_GATE'
    else:
        state = 'OTHER'
    overlay = overlay_state if overlay_state in APP_UI_DIAGNOSTIC_OVERLAYS else 'UNKNOWN'
    error = APP_UI_PUBLIC_ERROR_CATEGORIES.get(
        last_error_class, 'OTHER' if last_error_class else 'NONE'
    )
    operation = last_operation if last_operation in APP_UI_PUBLIC_OPERATIONS else 'OTHER'
    navigation_tapped = navigation_tapped if isinstance(navigation_tapped, dict) else {}
    nav_bits = ''.join(
        '1' if navigation_tapped.get(key) else '0'
        for key in ('startup_route', 'guest_login', 'my_tab')
    )
    tab_reason = (
        my_tab_navigation_reason
        if my_tab_navigation_reason in APP_UI_PUBLIC_MY_TAB_NAV_REASONS else 'NOT_ATTEMPTED'
    )
    timeout_seconds = _public_diagnostic_count(timeout, 999)
    loops = _public_diagnostic_count(loop_count, 9999)
    exceptions = _public_diagnostic_count(exception_count, 9999)
    return (
        'STATE_' + state + '_OVERLAY_' + overlay + '_ERROR_' + error +
        '_OP_' + operation + '_TIMEOUT_' + str(timeout_seconds) +
        '_LOOPS_' + str(loops) + '_EXC_' + str(exceptions) +
        '_NAV_' + nav_bits + '_TAB_REASON_' + tab_reason + '_CHECKIN_TAP_0'
    )


def write_app_ui_diagnostic(image_path, root, last_state, overlay_state, last_error_class,
                            loop_count, exception_count, post_login, navigation_tapped):
    """Write only allowlisted, non-text UI diagnostics into the encrypted evidence directory."""
    state = last_state if last_state in APP_UI_DIAGNOSTIC_STATES else 'UNKNOWN'
    overlay = overlay_state if overlay_state in APP_UI_DIAGNOSTIC_OVERLAYS else 'UNKNOWN'
    if last_error_class and re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}', str(last_error_class)):
        error_class = str(last_error_class)
    else:
        error_class = None
    try:
        ocr_lines = private_ocr_lines(
            image_path, timeout=3, normalize_to_reference=True
        ) if image_path else []
    except Exception:
        ocr_lines = []
    found_digests = {digest for digest, _ in ocr_lines}
    recognized = [
        label for label, digests in APP_UI_DIAGNOSTIC_FINGERPRINTS
        if found_digests.intersection(digests)
    ]
    navigation_tapped = navigation_tapped if isinstance(navigation_tapped, dict) else {}
    diagnostic = {
        'schema_version': 1,
        'stop_reason': 'APP_UI_WAIT_TIMEOUT_UNKNOWN',
        'last_ui_state': state,
        'last_overlay_state': overlay,
        'post_login_wait': bool(post_login),
        'loop_count': max(0, int(loop_count)),
        'exception_count': max(0, int(exception_count)),
        'last_error_class': error_class,
        'navigation_tapped': {
            'startup_route': bool(navigation_tapped.get('startup_route')),
            'guest_login': bool(navigation_tapped.get('guest_login')),
            'my_tab': bool(navigation_tapped.get('my_tab')),
        },
        'my_tab_navigation_reason': (
            APP_UI_MY_TAB_NAV_REASON
            if APP_UI_MY_TAB_NAV_REASON in APP_UI_PUBLIC_MY_TAB_NAV_REASONS else 'NOT_ATTEMPTED'
        ),
        'checkin_button_tap_attempted': False,
        'ui_tree': _app_ui_tree_metadata(root),
        'screenshot': _private_screenshot_metadata(image_path),
        'recognized_fingerprints': recognized,
        'ocr_line_count': len(ocr_lines),
    }
    try:
        (BASE / '00-app-ui-diagnostic.json').write_text(
            json.dumps(diagnostic, ensure_ascii=False, sort_keys=True) + '\n', encoding='utf-8'
        )
        print('APP_UI_DIAGNOSTIC=RECORDED', flush=True)
        return True
    except (OSError, TypeError, ValueError):
        print('APP_UI_DIAGNOSTIC=WRITE_FAILED', flush=True)
        return False


def lines_in_region(lines, digest, region):
    left, top, right, bottom = region
    digests = (digest,) if isinstance(digest, str) else digest
    return [box for found, box in lines if found in digests and
            left <= box[0] < box[2] <= right and top <= box[1] < box[3] <= bottom]


def login_form_ocr_controls(image_path, account_digest=LOGIN_ACCOUNT_PLACEHOLDER_SHA256,
                            password_placeholder='present', timeout=40):
    """Return the unique login button only for the exact known account/password form."""
    if password_placeholder not in ('present', 'absent'):
        return None
    per_call_timeout = max(0.1, min(10, timeout / 4))
    ocr11 = private_ocr_lines(image_path, psm='11', timeout=per_call_timeout)
    ocr6 = private_ocr_lines(image_path, psm='6', timeout=per_call_timeout)
    title = lines_in_region(ocr11, LOGIN_TITLE_SHA256, LOGIN_TITLE_REGION)
    account_tab = lines_in_region(ocr11, LOGIN_ACCOUNT_TAB_SHA256, LOGIN_ACCOUNT_TAB_REGION)
    account_field = lines_in_region(ocr6, account_digest, LOGIN_ACCOUNT_FIELD_REGION)
    password_field = lines_in_region(ocr11, LOGIN_PASSWORD_PLACEHOLDER_SHA256, LOGIN_PASSWORD_FIELD_REGION)
    submit = lines_in_region(ocr11, LOGIN_SUBMIT_SHA256_VARIANTS, LOGIN_SUBMIT_REGION)
    if not submit:
        button_crop = private_ocr_lines(
            image_path, psm='7', region=LOGIN_SUBMIT_REGION, timeout=per_call_timeout
        )
        submit = lines_in_region(button_crop, LOGIN_SUBMIT_SHA256_VARIANTS, LOGIN_SUBMIT_REGION)
    if len(title) != 1 or len(account_tab) != 1 or len(account_field) != 1 or len(submit) != 1:
        return None
    if password_placeholder == 'present' and len(password_field) != 1:
        return None
    if password_placeholder == 'absent' and password_field:
        return None
    return submit[0]


def known_startup_server_picker(image_path, timeout=10):
    """Recognize only the known startup picker; keep OCR text private and in memory."""
    lines = private_ocr_lines(image_path, timeout=timeout)
    if any(digest in SERVER_PICKER_BLOCKED_LINE_SHA256 for digest, _ in lines):
        return False
    return len(lines_in_region(lines, SERVER_PICKER_TITLE_SHA256, SERVER_PICKER_TITLE_REGION)) == 1


def select_startup_route():
    """Enter using the previously successful route, never touching check-in controls."""
    image_path = capture_private_screenshot('00-startup-screen')
    return select_startup_route_from_screenshot(image_path)


def select_startup_route_from_screenshot(image_path, timeout=20):
    """Select only the uniquely recognized startup route from the current screenshot."""
    if not known_startup_server_picker(image_path, timeout=max(0.1, timeout / 2)):
        return False
    lines = private_ocr_lines(image_path, timeout=max(0.1, timeout / 2))
    matches = lines_in_region(lines, STARTUP_ROUTE_SHA256, (25, 750, 210, 850))
    if len(matches) != 1:
        return False
    left, top, right, bottom = matches[0]
    p.adb('shell', 'input', 'tap', str((left + right) // 2), str((top + bottom) // 2))
    print('STARTUP_ROUTE=SELECTED_UNIQUE', flush=True)
    return True


def dismiss_immersive_confirmation(image_path=None, deadline=None):
    """Dismiss only the verified Android full-screen introduction, not app prompts."""
    if image_path is None:
        timeout = 8 if deadline is None else min(8, max(0.1, deadline - time.monotonic()))
        image_path = capture_private_screenshot('00-system-overlay', timeout=timeout)
    ocr_timeout = 10 if deadline is None else min(10, max(0.1, deadline - time.monotonic()))
    lines = private_ocr_lines(image_path, timeout=ocr_timeout)
    titles = lines_in_region(lines, IMMERSIVE_TITLE_SHA256, (80, 160, 520, 260))
    buttons = lines_in_region(lines, IMMERSIVE_BUTTON_SHA256, (490, 365, 620, 440))
    if len(titles) != 1 or len(buttons) != 1:
        return False
    left, top, right, bottom = buttons[0]
    p.adb('shell', 'input', 'tap', str((left + right) // 2), str((top + bottom) // 2))
    return True


def dismiss_startup_server_picker():
    """Dismiss only the OCR-confirmed picker via its known X; never choose a route."""
    image_path = capture_private_screenshot('00-startup-screen')
    if not known_startup_server_picker(image_path):
        return False
    x, y = SERVER_PICKER_CLOSE_POINT
    try:
        p.adb('shell', 'input', 'tap', str(x), str(y))
    except Exception:
        print('STARTUP_DIALOG_DISMISS=FAILED', flush=True)
        return False
    time.sleep(1.5)
    print('STARTUP_DIALOG_DISMISS=YES', flush=True)
    return True


def evidence(label, root=None, timeout=8):
    """Save UI evidence only to the private run directory; encrypt it before upload."""
    image_path = capture_private_screenshot(label, timeout=timeout)
    if root is None:
        try:
            root = p.read_ui()
        except Exception as exc:
            print('EVIDENCE_UI_ERROR=' + type(exc).__name__, flush=True)
            return image_path
    lines = []
    for node in root.iter():
        value = scrub(node.get('text', '') or node.get('content-desc', '')).strip()
        resource_id = node.get('resource-id', '').rsplit('/', 1)[-1]
        if value:
            lines.append((resource_id + ': ' if resource_id else '') + value[:180])
    content = '\n'.join(lines[:100])[:10000]
    (BASE / (label + '.txt')).write_text(content + ('\n' if content else ''), encoding='utf-8')
    return image_path


def read_authenticated_account_screen(timeout=CHECKIN_TARGET_WAIT_TIMEOUT):
    """Return to the user's account tab without touching any ad or check-in control."""
    global IDENTITY_BLOCKED, SUMMARY_IDENTITY_STATUS
    deadline = time.monotonic() + max(0.0, timeout)
    for _ in range(3):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        ui, state = wait_for_account_ui(timeout=min(30, remaining))
        if state == 'AUTHENTICATED_EXPECTED' and authenticated_account_screen(ui):
            SUMMARY_IDENTITY_STATUS = 'VERIFIED_EXPECTED'
            return ui
        if state in ('AUTHENTICATED_OTHER_ACCOUNT', 'AUTHENTICATED_IDENTITY_UNVERIFIED', 'OTHER_EMAIL_VISIBLE', 'LOGIN_FORM', 'LOGGED_OUT', 'AMBIGUOUS_LOGIN_FORM'):
            IDENTITY_BLOCKED = True
            SUMMARY_IDENTITY_STATUS = identity_summary_code(state)
            return None
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        try:
            p.adb('shell', 'input', 'keyevent', '4')
            time.sleep(min(1.0, remaining))
        except Exception:
            break
    return None


def open_settings_from_account():
    ui = read_authenticated_account_screen()
    if ui is None:
        return None
    if not tap_unique_text(ui, '应用设置'):
        return None
    time.sleep(1.5)
    try:
        settings = p.read_ui()
        if block_on_other_email(settings):
            print('ACCOUNT_IDENTITY=STOP_OTHER_EMAIL_VISIBLE', flush=True)
            return None
        line = p.node_by_id(settings, 'txt_line')
        if line.get('text', '').strip() not in ALLOWED_SERVERS:
            return None
        return settings
    except Exception:
        return None


def go_back_to_account():
    try:
        p.adb('shell', 'input', 'keyevent', '4')
        time.sleep(1.5)
    except Exception:
        return None
    return read_authenticated_account_screen()


def server_order(current):
    if current == UNKNOWN_CURRENT_LINE:
        return [UNKNOWN_CURRENT_LINE, *PREFERRED_SERVERS]
    if current not in ALLOWED_SERVERS:
        return []
    return list(PREFERRED_SERVERS)


def switch_server(target):
    """Select one exact supported server and verify the app reflects that choice."""
    if CHECKIN_MODE != 'checkin':
        print('LINE_SWITCH=STOP_MODE_NOT_CHECKIN', flush=True)
        return 'STOP', None
    settings = open_settings_from_account()
    if settings is None:
        print('LINE_SWITCH=STOP_SETTINGS_NOT_VERIFIED', flush=True)
        return 'STOP', None
    try:
        current = p.node_by_id(settings, 'txt_line').get('text', '').strip()
    except Exception:
        print('LINE_SWITCH=STOP_CURRENT_LINE_UNKNOWN', flush=True)
        return 'STOP', None
    if current not in ALLOWED_SERVERS or target not in ALLOWED_SERVERS:
        print('LINE_SWITCH=STOP_UNSUPPORTED_LINE', flush=True)
        return 'STOP', None
    if current != target:
        if not tap_unique_text(settings, current):
            print('LINE_SWITCH=STOP_PICKER_ENTRY_NOT_UNIQUE', flush=True)
            return 'STOP', None
        time.sleep(1)
        try:
            picker = p.read_ui()
        except Exception:
            print('LINE_SWITCH=STOP_PICKER_NOT_READABLE', flush=True)
            return 'STOP', None
        if block_on_other_email(picker):
            print('ACCOUNT_IDENTITY=STOP_OTHER_EMAIL_VISIBLE', flush=True)
            return 'STOP', None
        if '选择应用服务器' not in texts(picker):
            error = network_io_error(picker)
            print('LINE_SWITCH=' + ('NETWORK_IO' if error else 'STOP_PICKER_NOT_VERIFIED'), flush=True)
            try:
                p.adb('shell', 'input', 'keyevent', '4')
                time.sleep(1)
            except Exception:
                pass
            return ('NETWORK_IO' if error else 'STOP'), None
        options = exact_text_nodes(picker, target)
        if len(options) != 1:
            # 精品5 is at the bottom edge on the known 720x1280 build. Scroll
            # only inside the server list, then re-read and require one exact row.
            try:
                p.adb('shell', 'input', 'swipe', '360', '1110', '360', '720', '450')
                time.sleep(0.5)
                picker = p.read_ui()
                if block_on_other_email(picker):
                    print('ACCOUNT_IDENTITY=STOP_OTHER_EMAIL_VISIBLE', flush=True)
                    return 'STOP', None
                options = exact_text_nodes(picker, target)
            except Exception:
                options = []
        if len(options) != 1:
            print('LINE_SWITCH=STOP_TARGET_NOT_UNIQUE', flush=True)
            try:
                p.adb('shell', 'input', 'keyevent', '4')
                time.sleep(1)
            except Exception:
                pass
            return 'STOP', None
        bounds = node_bounds(options[0])
        if not bounds or (bounds[0] + bounds[2]) // 2 < 0 or (bounds[0] + bounds[2]) // 2 >= 720 or (bounds[1] + bounds[3]) // 2 >= 1180:
            print('LINE_SWITCH=STOP_TARGET_NOT_VISIBLE', flush=True)
            return 'STOP', None
        p.node_tap(options[0])
        time.sleep(1.5)
        try:
            settings = p.read_ui()
            if block_on_other_email(settings):
                print('ACCOUNT_IDENTITY=STOP_OTHER_EMAIL_VISIBLE', flush=True)
                return 'STOP', None
            chosen = p.node_by_id(settings, 'txt_line').get('text', '').strip()
        except Exception:
            print('LINE_SWITCH=STOP_SELECTED_LINE_UNREADABLE', flush=True)
            return 'STOP', None
        if chosen != target:
            error = network_io_error(settings)
            print('LINE_SWITCH=' + ('NETWORK_IO' if error else 'STOP_SELECTION_NOT_CONFIRMED'), flush=True)
            try:
                p.adb('shell', 'input', 'keyevent', '4')
                time.sleep(1)
            except Exception:
                pass
            return ('NETWORK_IO' if error else 'STOP'), None
    print('LINE_SELECTED=' + target, flush=True)
    ui = go_back_to_account()
    if ui is None:
        print('LINE_SWITCH=STOP_ACCOUNT_SCREEN_NOT_REACHED', flush=True)
        return 'STOP', None
    return 'OK', ui


def persistent_status_after_attempt(server, timeout=CHECKIN_TARGET_WAIT_TIMEOUT):
    global SUMMARY_TODAY_STATUS
    ui = read_authenticated_account_screen(timeout=timeout)
    if ui is None:
        SUMMARY_TODAY_STATUS = 'UNKNOWN'
        return 'UNREAD', None
    evidence('04-persistent-account-status-' + server, ui, timeout=max(0.1, timeout))
    if not authenticated_account_screen(ui):
        return 'UNREAD', ui
    status = account_status(ui, require_persistent=True)
    SUMMARY_TODAY_STATUS = status if status in ('SIGNED_IN', 'AVAILABLE') else 'UNKNOWN'
    if status == 'SIGNED_IN':
        print('PERSISTENT_STATUS=已签到', flush=True)
    elif status == 'AVAILABLE':
        print('PERSISTENT_STATUS=今日签到', flush=True)
    else:
        print('PERSISTENT_STATUS=UNKNOWN', flush=True)
    return status, ui


def find_confirm_target(root):
    if root is None or verification_required(root):
        return {}
    parents = parent_nodes(root)
    matches = {}
    for node in root.iter():
        if not any(label in node_labels(node) for label in SIGNIN_PAGE_AVAILABLE_LABELS):
            continue
        if is_ad_content_node(node, parents):
            continue
        target = _actionable_semantic_node(
            root, node, parents, role_markers=('checkin', 'signin', 'sign_in', 'confirm', 'submit')
        )
        if target is not None:
            matches[node_bounds(target)] = target
    return matches


def verify_dual_page_status(server, signin_ui, was_clicked=False, timeout=CHECKIN_TARGET_WAIT_TIMEOUT):
    """Accept success only when the check-in page and account page both persist as signed in."""
    global SUMMARY_RESULT_CODE
    signin_status = signin_page_status(signin_ui)
    if signin_status == 'CONFLICT':
        SUMMARY_RESULT_CODE = 'STOP_CHECKIN_STATUS_CONFLICT'
        print('RESULT=STOP_CHECKIN_STATUS_CONFLICT', flush=True)
        return 1
    if signin_status != 'SIGNED_IN':
        return None
    print('SIGNIN_PAGE_STATUS=已签到', flush=True)
    profile_status, _ = persistent_status_after_attempt(server, timeout=max(0.0, timeout))
    if profile_status == 'SIGNED_IN':
        SUMMARY_RESULT_CODE = 'SIGNIN_SUCCESS_PERSISTENT' if was_clicked else 'ALREADY_CHECKED_IN'
        print('RESULT=' + SUMMARY_RESULT_CODE, flush=True)
        return 0
    SUMMARY_RESULT_CODE = 'STOP_CHECKIN_STATUS_CONFLICT'
    print('RESULT=STOP_CHECKIN_STATUS_CONFLICT', flush=True)
    return 1


def retry_decision_after_network_error(server, ui=None, image_path=None, timeout=CHECKIN_TARGET_WAIT_TIMEOUT):
    global SUMMARY_RESULT_CODE
    if IDENTITY_BLOCKED:
        print('RESULT=STOP_ACCOUNT_IDENTITY_BLOCKED_NO_ROUTE_RETRY', flush=True)
        return 1
    if not network_io_error(ui, image_path, timeout=max(0.1, timeout)):
        return None
    print('NETWORK_IO_ERROR_DETECTED=YES', flush=True)
    signin_status = signin_page_status(ui)
    if signin_status in ('SIGNED_IN', 'CONFLICT'):
        return verify_dual_page_status(server, ui, was_clicked=CONFIRM_CLICK_ATTEMPTED, timeout=timeout)
    status, _ = persistent_status_after_attempt(server, timeout=max(0.0, timeout))
    if status == 'SIGNED_IN':
        SUMMARY_RESULT_CODE = 'STOP_CHECKIN_STATUS_CONFLICT'
        print('RESULT=STOP_CHECKIN_STATUS_CONFLICT', flush=True)
        return 1
    if status == 'AVAILABLE' or status == 'UNREAD':
        # The next server gets a fresh read-only status check before any tap.
        print('NETWORK_IO_RETRY_NEXT_DISTINCT_LINE=' + server, flush=True)
        return 'RETRY'
    print('RESULT=STOP_PERSISTENT_STATUS_UNKNOWN_AFTER_NETWORK_IO', flush=True)
    return 1


def attempt_on_server(server, initial_ui):
    """Try one line once, polling semantic controls within one 90-second deadline."""
    global ENTRY_CLICK_ATTEMPTED, CONFIRM_CLICK_ATTEMPTED, SUMMARY_TODAY_STATUS, SUMMARY_RESULT_CODE
    if CHECKIN_MODE != 'checkin':
        print('RESULT=STOP_MODE_NOT_CHECKIN_NO_CLICK', flush=True)
        return 1
    if not AUTHENTICATED or not authenticated_account_screen(initial_ui):
        print('RESULT=STOP_EXPECTED_ACCOUNT_NOT_VERIFIED_NO_CLICK', flush=True)
        return 1
    if not INITIAL_STATUS_AVAILABLE:
        print('RESULT=STOP_INITIAL_TODAY_STATUS_NOT_VERIFIED_NO_CLICK', flush=True)
        return 1
    status = account_status(initial_ui)
    if status == 'SIGNED_IN':
        print('RESULT=ALREADY_CHECKED_IN', flush=True)
        print('PERSISTENT_STATUS=已签到', flush=True)
        return 0
    if status != 'AVAILABLE':
        print('INITIAL_STATUS=未知', flush=True)
        print('RESULT=STOP_INITIAL_STATUS_UNKNOWN_NO_CLICK', flush=True)
        return 1
    if server not in ALLOWED_SERVERS and not (server == UNKNOWN_CURRENT_LINE and CURRENT_LINE_UNVERIFIED):
        print('RESULT=STOP_UNSUPPORTED_LINE_NO_CLICK', flush=True)
        return 1
    if server in ATTEMPTED_SERVERS:
        print('RESULT=STOP_DUPLICATE_LINE_BLOCKED', flush=True)
        return 1

    deadline = time.monotonic() + CHECKIN_TARGET_WAIT_TIMEOUT
    seen_countdowns = set()
    ui = initial_ui
    entry_target = None

    # Re-read until the account page exposes one exact, actionable semantic entry.
    while time.monotonic() < deadline:
        remaining = deadline - time.monotonic()
        image_path = capture_private_screenshot(
            '02-ad-overlay-scan-' + server, timeout=min(8, max(0.1, remaining))
        )
        overlay = inspect_ad_popup(ui, image_path, deadline=deadline)
        if overlay != 'CLEAR':
            if overlay == 'WAIT':
                time.sleep(min(CHECKIN_POLL_INTERVAL, max(0.05, remaining)))
            try:
                ui = p.read_ui(timeout=max(0.1, min(APP_UI_COMMAND_TIMEOUT, deadline - time.monotonic())))
            except Exception:
                ui = None
            continue
        if block_on_other_email(ui) or not authenticated_account_screen(ui):
            print('RESULT=STOP_EXPECTED_ACCOUNT_NOT_VERIFIED_NO_CLICK', flush=True)
            return 1
        status = account_status(ui)
        if status == 'SIGNED_IN':
            SUMMARY_TODAY_STATUS = 'SIGNED_IN'
            print('PERSISTENT_STATUS=已签到', flush=True)
            return 0
        if status != 'AVAILABLE':
            if network_io_error(ui, image_path, timeout=max(0.1, remaining)):
                print('NETWORK_IO_ERROR_DETECTED=YES', flush=True)
                return 'RETRY'
            print('RESULT=STOP_INITIAL_STATUS_UNKNOWN_NO_CLICK', flush=True)
            return 1
        entries = find_today_signin_target(ui)
        if len(entries) > 1:
            print('RESULT=STOP_AMBIGUOUS_ENTRY_TARGET_NO_TAP', flush=True)
            return 1
        if len(entries) == 1:
            expected_bounds = next(iter(entries.keys()))
            try:
                fresh_ui = p.read_ui(timeout=max(0.1, min(APP_UI_COMMAND_TIMEOUT, deadline - time.monotonic())))
            except Exception:
                ui = None
                continue
            fresh_remaining = max(0.1, deadline - time.monotonic())
            fresh_image = capture_private_screenshot(
                '02-before-entry-ad-scan-' + server, timeout=min(8, fresh_remaining)
            )
            fresh_overlay = inspect_ad_popup(fresh_ui, fresh_image, deadline=deadline)
            if fresh_overlay != 'CLEAR':
                ui = fresh_ui
                continue
            if block_on_other_email(fresh_ui) or not authenticated_account_screen(fresh_ui):
                print('RESULT=STOP_EXPECTED_ACCOUNT_NOT_VERIFIED_NO_CLICK', flush=True)
                return 1
            if account_status(fresh_ui) != 'AVAILABLE':
                ui = fresh_ui
                continue
            fresh_entries = find_today_signin_target(fresh_ui)
            if len(fresh_entries) > 1:
                print('RESULT=STOP_AMBIGUOUS_ENTRY_TARGET_NO_TAP', flush=True)
                return 1
            if len(fresh_entries) != 1 or next(iter(fresh_entries.keys())) != expected_bounds:
                ui = fresh_ui
                continue
            entry_target = next(iter(fresh_entries.values()))
            ui = fresh_ui
            break
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(CHECKIN_POLL_INTERVAL, remaining))
        try:
            ui = p.read_ui(timeout=max(0.1, min(APP_UI_COMMAND_TIMEOUT, deadline - time.monotonic())))
        except Exception:
            ui = None

    if entry_target is None:
        print('RESULT=STOP_TODAY_SIGNIN_TARGET_TIMEOUT_NO_CLICK', flush=True)
        return 1

    # Mark the line immediately before its one semantic entry tap.
    print('LINE_ATTEMPT_STARTED=' + server, flush=True)
    print('INITIAL_STATUS=今日签到', flush=True)
    clear_logcat()
    if not record_route_attempt(server):
        print('RESULT=STOP_ROUTE_ATTEMPT_LIMIT_NO_CLICK', flush=True)
        return 1
    ATTEMPTED_SERVERS.add(server)
    ENTRY_CLICK_ATTEMPTED = True
    p.node_tap(entry_target)
    print('ENTRY_TAPPED_ONCE=' + server, flush=True)
    entry_time = time.monotonic()
    evidence('02-after-entry-' + server, ui, timeout=max(0.1, min(8, deadline - time.monotonic())))

    confirm_tapped = False
    while time.monotonic() < deadline:
        remaining = deadline - time.monotonic()
        try:
            ui = p.read_ui(timeout=max(0.1, min(APP_UI_COMMAND_TIMEOUT, remaining)))
        except Exception:
            ui = None
        image_path = capture_private_screenshot(
            '03-ad-overlay-scan-' + server, timeout=min(8, max(0.1, remaining))
        )
        overlay = inspect_ad_popup(ui, image_path, deadline=deadline)
        if ui is not None:
            record_countdown(ui, entry_time, seen_countdowns)
        if overlay != 'CLEAR':
            if overlay == 'WAIT':
                time.sleep(min(CHECKIN_POLL_INTERVAL, max(0.05, remaining)))
            if ui is not None:
                continue
            decision = retry_decision_after_network_error(
                server, None, image_path, timeout=max(0.0, deadline - time.monotonic())
            )
            if decision is not None:
                return decision
            continue
        if ui is None:
            decision = retry_decision_after_network_error(
                server, None, image_path, timeout=max(0.0, deadline - time.monotonic())
            )
            if decision is not None:
                return decision
            time.sleep(min(CHECKIN_POLL_INTERVAL, max(0.05, remaining)))
            continue
        if block_on_other_email(ui):
            print('RESULT=STOP_OTHER_EMAIL_VISIBLE_NO_FURTHER_TAPS', flush=True)
            return 1
        signin_state = signin_page_status(ui)
        if signin_state in ('SIGNED_IN', 'CONFLICT'):
            result = verify_dual_page_status(
                server, ui, was_clicked=CONFIRM_CLICK_ATTEMPTED,
                timeout=max(0.0, deadline - time.monotonic()),
            )
            if result is not None:
                return result
        decision = retry_decision_after_network_error(
            server, ui, image_path, timeout=max(0.0, deadline - time.monotonic())
        )
        if decision is not None:
            return decision
        if confirm_tapped or signin_state != 'AVAILABLE':
            time.sleep(min(CHECKIN_POLL_INTERVAL, max(0.05, remaining)))
            continue

        confirm_targets = find_confirm_target(ui)
        if len(confirm_targets) > 1:
            evidence('03-final-' + server, ui)
            print('RESULT=STOP_AMBIGUOUS_CONFIRM_TARGET_NO_TAP', flush=True)
            return 1
        if len(confirm_targets) == 1:
            expected_bounds = next(iter(confirm_targets.keys()))
            try:
                fresh_ui = p.read_ui(timeout=max(0.1, min(APP_UI_COMMAND_TIMEOUT, deadline - time.monotonic())))
            except Exception:
                continue
            fresh_remaining = max(0.1, deadline - time.monotonic())
            fresh_image = capture_private_screenshot(
                '03-before-confirm-ad-scan-' + server, timeout=min(8, fresh_remaining)
            )
            fresh_overlay = inspect_ad_popup(fresh_ui, fresh_image, deadline=deadline)
            if fresh_overlay != 'CLEAR':
                if fresh_overlay == 'WAIT':
                    time.sleep(min(CHECKIN_POLL_INTERVAL, max(0.05, deadline - time.monotonic())))
                continue
            if block_on_other_email(fresh_ui):
                print('RESULT=STOP_OTHER_EMAIL_VISIBLE_NO_CONFIRM_TAP', flush=True)
                return 1
            fresh_signin_state = signin_page_status(fresh_ui)
            if fresh_signin_state in ('SIGNED_IN', 'CONFLICT'):
                result = verify_dual_page_status(
                    server, fresh_ui, was_clicked=CONFIRM_CLICK_ATTEMPTED,
                    timeout=max(0.0, deadline - time.monotonic()),
                )
                if result is not None:
                    return result
            if fresh_signin_state != 'AVAILABLE':
                continue
            if countdown_values(fresh_ui):
                record_countdown(fresh_ui, entry_time, seen_countdowns)
                continue
            candidates = find_confirm_target(fresh_ui)
            if len(candidates) > 1:
                print('RESULT=STOP_AMBIGUOUS_CONFIRM_TARGET_NO_TAP', flush=True)
                return 1
            if len(candidates) != 1 or next(iter(candidates.keys())) != expected_bounds:
                continue
            if not AUTHENTICATED or not INITIAL_STATUS_AVAILABLE:
                print('RESULT=STOP_ACCOUNT_OR_INITIAL_STATUS_NOT_VERIFIED_NO_CONFIRM_TAP', flush=True)
                return 1
            CONFIRM_CLICK_ATTEMPTED = True
            p.node_tap(next(iter(candidates.values())))
            confirm_tapped = True
            print('CONFIRM_TAPPED_ONCE=' + server, flush=True)
            continue

        time.sleep(min(CHECKIN_POLL_INTERVAL, max(0.05, remaining)))

    if confirm_tapped:
        SUMMARY_RESULT_CODE = 'STOP_SIGNIN_PAGE_UNCONFIRMED'
        print('RESULT=STOP_SIGNIN_PAGE_UNCONFIRMED', flush=True)
    else:
        print('RESULT=STOP_TARGET_WAIT_TIMEOUT_NO_AD_CLICK', flush=True)
    return 1


def login_expected_account(ui, state):
    """Sign in only from a uniquely recognized login form using the fixed bot account."""
    global EXPECTED_ACCOUNT_VERIFIED_THIS_RUN, LOGIN_USERNAME_VERIFIED_THIS_RUN
    if state == 'LOGIN_FORM_OCR':
        return login_expected_account_ocr(OCR_LOGIN_FORM_PATH)
    if state == 'LOGGED_OUT':
        user_nodes = p.nodes_by_id(ui, 'txt_user')
        if len(user_nodes) != 1:
            print('RESULT=STOP_GUEST_LOGIN_ENTRY_NOT_UNIQUE', flush=True)
            return None, 'UNKNOWN'
        p.node_tap(user_nodes[0])
        ui, state = wait_for_account_ui()
    if ui is not None and verification_required(ui):
        print('RESULT=STOP_VERIFICATION_REQUIRED_NO_CHECKIN', flush=True)
        return None, 'VERIFICATION_REQUIRED'
    if state != 'LOGIN_FORM':
        print('RESULT=STOP_LOGIN_FORM_NOT_VERIFIED', flush=True)
        return None, state

    account_nodes = p.nodes_by_id(ui, 'txt_account')
    password_nodes = p.nodes_by_id(ui, 'txt_pwd')
    if len(account_nodes) != 1 or len(password_nodes) != 1:
        print('RESULT=STOP_LOGIN_FIELDS_NOT_UNIQUE', flush=True)
        return None, 'UNKNOWN'
    account_field = account_nodes[0]
    current_account = account_field.get('text', '').strip()
    if current_account not in ('', '请输入帐号(任意字符a-zA-Z下划线组合)'):
        print('RESULT=STOP_USERNAME_FIELD_NOT_EMPTY_BEFORE_INPUT', flush=True)
        return None, 'UNKNOWN'
    p.node_tap(account_field)
    p.send_text(USERNAME)
    ui = p.read_ui(timeout=APP_UI_COMMAND_TIMEOUT)
    if classify_account_ui(ui) != 'LOGIN_FORM':
        print('RESULT=STOP_LOGIN_FORM_CHANGED_BEFORE_SUBMIT', flush=True)
        return None, 'UNKNOWN'
    account_nodes = p.nodes_by_id(ui, 'txt_account')
    if len(account_nodes) != 1 or account_nodes[0].get('text', '').strip() != EXPECTED_USER:
        print('RESULT=STOP_USERNAME_INPUT_NOT_CONFIRMED', flush=True)
        return None, 'UNKNOWN'
    LOGIN_USERNAME_VERIFIED_THIS_RUN = True
    password_nodes = p.nodes_by_id(ui, 'txt_pwd')
    if len(password_nodes) != 1:
        print('RESULT=STOP_PASSWORD_FIELD_NOT_UNIQUE', flush=True)
        return None, 'UNKNOWN'
    if password_nodes[0].get('text', '').strip() not in ('', '请输入密码'):
        print('RESULT=STOP_PASSWORD_FIELD_NOT_EMPTY', flush=True)
        return None, 'UNKNOWN'

    p.node_tap(password_nodes[0])
    p.send_text(PASSWORD)
    p.adb('shell', 'input', 'keyevent', '4')
    ui = p.read_ui(timeout=APP_UI_COMMAND_TIMEOUT)
    if verification_required(ui):
        print('RESULT=STOP_VERIFICATION_REQUIRED_NO_CHECKIN', flush=True)
        return None, 'VERIFICATION_REQUIRED'
    if classify_account_ui(ui) != 'LOGIN_FORM':
        print('RESULT=STOP_LOGIN_FORM_CHANGED_BEFORE_SUBMIT', flush=True)
        return None, 'UNKNOWN'
    account_nodes = p.nodes_by_id(ui, 'txt_account')
    if len(account_nodes) != 1 or account_nodes[0].get('text', '').strip() != EXPECTED_USER:
        print('RESULT=STOP_USERNAME_INPUT_NOT_CONFIRMED_BEFORE_SUBMIT', flush=True)
        return None, 'UNKNOWN'
    confirm_nodes = p.nodes_by_id(ui, 'btn_confirm')
    if len(confirm_nodes) != 1:
        print('RESULT=STOP_LOGIN_CONFIRM_NOT_UNIQUE', flush=True)
        return None, 'UNKNOWN'
    p.node_tap(confirm_nodes[0])
    ui, state = wait_for_account_ui(post_login=True)
    if state in ('AUTHENTICATED_OTHER_ACCOUNT', 'OTHER_EMAIL_VISIBLE'):
        print('RESULT=STOP_OTHER_ACCOUNT_DETECTED_AFTER_LOGIN', flush=True)
        return None, state
    if state == 'AUTHENTICATED_EXPECTED':
        EXPECTED_ACCOUNT_VERIFIED_THIS_RUN = True
    elif (
        state == 'AUTHENTICATED_IDENTITY_UNVERIFIED'
        and LOGIN_USERNAME_VERIFIED_THIS_RUN
        and account_screen(ui)
        and account_identity_status(ui) == 'UNVERIFIED'
    ):
        EXPECTED_ACCOUNT_VERIFIED_THIS_RUN = True
        state = 'AUTHENTICATED_EXPECTED'
    else:
        print('RESULT=STOP_EXPECTED_ACCOUNT_IDENTITY_NOT_VERIFIED', flush=True)
        return None, state
    if not authenticated_account_screen(ui):
        print('RESULT=STOP_EXPECTED_ACCOUNT_IDENTITY_NOT_VERIFIED', flush=True)
        return None, state
    return ui, state


def login_expected_account_ocr(image_path):
    """Use fixed form coordinates only while exact OCR fingerprints stay unique."""
    global EXPECTED_ACCOUNT_VERIFIED_THIS_RUN, LOGIN_USERNAME_VERIFIED_THIS_RUN
    if not image_path:
        print('RESULT=STOP_LOGIN_FORM_OCR_NOT_UNIQUE', flush=True)
        return None, 'UNKNOWN'
    if verification_required_ocr(image_path):
        print('RESULT=STOP_VERIFICATION_REQUIRED_NO_CHECKIN', flush=True)
        return None, 'VERIFICATION_REQUIRED'
    if not login_form_ocr_controls(image_path):
        print('RESULT=STOP_LOGIN_FORM_OCR_NOT_UNIQUE', flush=True)
        return None, 'UNKNOWN'

    account_x, account_y = LOGIN_ACCOUNT_TAP_POINT
    p.adb('shell', 'input', 'tap', str(account_x), str(account_y))
    p.send_text(USERNAME)
    # Hide the IME so it cannot obscure or alter the known full-form OCR layout.
    p.adb('shell', 'input', 'keyevent', '4')
    time.sleep(1)
    username_path = capture_private_screenshot('01-ocr-username-filled')
    if verification_required_ocr(username_path):
        print('RESULT=STOP_VERIFICATION_REQUIRED_NO_CHECKIN', flush=True)
        return None, 'VERIFICATION_REQUIRED'
    if not login_form_ocr_controls(
        username_path, account_digest=EXPECTED_USER_SHA256, password_placeholder='present'
    ):
        print('RESULT=STOP_USERNAME_OCR_NOT_VERIFIED', flush=True)
        return None, 'UNKNOWN'
    LOGIN_USERNAME_VERIFIED_THIS_RUN = True

    password_x, password_y = LOGIN_PASSWORD_TAP_POINT
    p.adb('shell', 'input', 'tap', str(password_x), str(password_y))
    p.send_text(PASSWORD)
    p.adb('shell', 'input', 'keyevent', '4')
    time.sleep(1)
    password_path = capture_private_screenshot('02-ocr-password-filled')
    if verification_required_ocr(password_path):
        print('RESULT=STOP_VERIFICATION_REQUIRED_NO_CHECKIN', flush=True)
        return None, 'VERIFICATION_REQUIRED'
    submit_bounds = login_form_ocr_controls(
        password_path, account_digest=EXPECTED_USER_SHA256, password_placeholder='absent'
    )
    if not submit_bounds:
        print('RESULT=STOP_LOGIN_FORM_OCR_NOT_VERIFIED_BEFORE_SUBMIT', flush=True)
        return None, 'UNKNOWN'

    left, top, right, bottom = submit_bounds
    p.adb('shell', 'input', 'tap', str((left + right) // 2), str((top + bottom) // 2))
    ui, state = wait_for_account_ui(post_login=True)
    if state in ('AUTHENTICATED_OTHER_ACCOUNT', 'OTHER_EMAIL_VISIBLE'):
        print('RESULT=STOP_OTHER_ACCOUNT_DETECTED_AFTER_LOGIN', flush=True)
        return None, state
    if state == 'AUTHENTICATED_EXPECTED':
        EXPECTED_ACCOUNT_VERIFIED_THIS_RUN = True
    elif (
        state == 'AUTHENTICATED_IDENTITY_UNVERIFIED'
        and LOGIN_USERNAME_VERIFIED_THIS_RUN
        and account_screen(ui)
        and account_identity_status(ui) == 'UNVERIFIED'
    ):
        EXPECTED_ACCOUNT_VERIFIED_THIS_RUN = True
        state = 'AUTHENTICATED_EXPECTED'
    else:
        print('RESULT=STOP_EXPECTED_ACCOUNT_IDENTITY_NOT_VERIFIED', flush=True)
        return None, state
    if not authenticated_account_screen(ui):
        print('RESULT=STOP_EXPECTED_ACCOUNT_IDENTITY_NOT_VERIFIED', flush=True)
        return None, state
    return ui, state


def main():
    global USERNAME, PASSWORD, AUTHENTICATED, EXPECTED_ACCOUNT_VERIFIED_THIS_RUN
    global LOGIN_USERNAME_VERIFIED_THIS_RUN, INITIAL_STATUS_AVAILABLE, IDENTITY_BLOCKED
    global CHECKIN_MODE, SUMMARY_MODE, SUMMARY_IDENTITY_STATUS, SUMMARY_TODAY_STATUS
    global ENTRY_CLICK_ATTEMPTED, CONFIRM_CLICK_ATTEMPTED, SUMMARY_RESULT_CODE, CURRENT_LINE_UNVERIFIED
    global APP_UI_PUBLIC_DIAGNOSTIC
    AUTHENTICATED = False
    EXPECTED_ACCOUNT_VERIFIED_THIS_RUN = False
    LOGIN_USERNAME_VERIFIED_THIS_RUN = False
    INITIAL_STATUS_AVAILABLE = False
    CURRENT_LINE_UNVERIFIED = False
    IDENTITY_BLOCKED = False
    ATTEMPTED_SERVERS.clear()
    CHECKIN_MODE = 'checkin'
    SUMMARY_MODE = 'checkin'
    SUMMARY_IDENTITY_STATUS = 'UNKNOWN'
    SUMMARY_TODAY_STATUS = 'NOT_READ'
    SUMMARY_ATTEMPTED_ROUTES.clear()
    ENTRY_CLICK_ATTEMPTED = False
    CONFIRM_CLICK_ATTEMPTED = False
    SUMMARY_RESULT_CODE = 'NOT_STARTED'
    APP_UI_PUBLIC_DIAGNOSTIC = 'UNAVAILABLE'
    raw_mode = os.environ.get('CHECKIN_MODE', 'checkin')
    if raw_mode not in ('checkin', 'verify'):
        CHECKIN_MODE = 'invalid'
        SUMMARY_MODE = 'invalid'
        SUMMARY_RESULT_CODE = 'STOP_INVALID_MODE'
        print('RESULT=STOP_INVALID_MODE_NO_CLICK', flush=True)
        return 1
    CHECKIN_MODE = raw_mode
    SUMMARY_MODE = raw_mode
    USERNAME = os.environ.get('NCAT_USERNAME', '')
    PASSWORD = os.environ.get('NCAT_PASSWORD', '')
    username_hash = hashlib.sha256(USERNAME.casefold().encode('utf-8')).hexdigest()
    if USERNAME != EXPECTED_USER or username_hash != EXPECTED_USER_SHA256 or not PASSWORD:
        SUMMARY_RESULT_CODE = 'STOP_ACCOUNT_CONFIG'
        print('RESULT=STOP_ACCOUNT_MISMATCH_OR_MISSING_SECRET')
        return 1

    ui, state = start_app_and_wait_for_account_ui()
    if state in ('LOGIN_FORM', 'LOGIN_FORM_OCR', 'LOGGED_OUT'):
        ui, state = login_expected_account(ui, state)
        if ui is None:
            SUMMARY_IDENTITY_STATUS = identity_summary_code(state)
            SUMMARY_RESULT_CODE = (
                'STOP_VERIFICATION_REQUIRED' if state == 'VERIFICATION_REQUIRED'
                else 'STOP_IDENTITY_UNVERIFIED'
            )
            return 1
    if state != 'AUTHENTICATED_EXPECTED' or not authenticated_account_screen(ui):
        SUMMARY_IDENTITY_STATUS = identity_summary_code(state)
        if state == 'VERIFICATION_REQUIRED':
            SUMMARY_RESULT_CODE = 'STOP_VERIFICATION_REQUIRED'
            print('RESULT=STOP_VERIFICATION_REQUIRED_NO_CHECKIN', flush=True)
        elif state in ('AUTHENTICATED_OTHER_ACCOUNT', 'AUTHENTICATED_IDENTITY_UNVERIFIED', 'OTHER_EMAIL_VISIBLE'):
            SUMMARY_RESULT_CODE = 'STOP_IDENTITY_UNVERIFIED'
            print('RESULT=STOP_ACCOUNT_IDENTITY_UNVERIFIED_NO_CHECKIN')
        else:
            SUMMARY_RESULT_CODE = 'STOP_APP_UI_UNKNOWN'
            print('RESULT=STOP_APP_UI_UNKNOWN_NO_CHECKIN')
        return 1
    AUTHENTICATED = True
    EXPECTED_ACCOUNT_VERIFIED_THIS_RUN = True
    SUMMARY_IDENTITY_STATUS = 'VERIFIED_EXPECTED'

    # Only the exact expected bot identity reaches this first read-only status check.
    if CHECKIN_MODE == 'checkin':
        evidence('01-initial', ui)
    initial_status = account_status(ui)
    SUMMARY_TODAY_STATUS = initial_status if initial_status in ('SIGNED_IN', 'AVAILABLE') else 'UNKNOWN'
    if initial_status == 'SIGNED_IN':
        SUMMARY_RESULT_CODE = 'ALREADY_CHECKED_IN'
        print('INITIAL_STATUS=已签到', flush=True)
        print('RESULT=ALREADY_CHECKED_IN', flush=True)
        return 0
    if initial_status != 'AVAILABLE':
        SUMMARY_RESULT_CODE = 'STOP_STATUS_UNKNOWN'
        print('INITIAL_STATUS=未知', flush=True)
        print('RESULT=STOP_INITIAL_STATUS_UNKNOWN_NO_CLICK', flush=True)
        return 1
    print('INITIAL_STATUS=今日签到', flush=True)
    INITIAL_STATUS_AVAILABLE = True
    if CHECKIN_MODE == 'verify':
        SUMMARY_RESULT_CODE = 'VERIFY_STATUS_AVAILABLE'
        print('RESULT=VERIFY_STATUS_AVAILABLE', flush=True)
        return 0
    SUMMARY_RESULT_CODE = 'CHECKIN_IN_PROGRESS'

    settings = open_settings_from_account()
    if settings is None:
        CURRENT_LINE_UNVERIFIED = True
        current_server = UNKNOWN_CURRENT_LINE
        print('CURRENT_LINE=' + UNKNOWN_CURRENT_LINE, flush=True)
        print('LINE_SELECTION=UNAVAILABLE_USING_CURRENT_LINE', flush=True)
        ui = read_authenticated_account_screen()
        if ui is None:
            print('RESULT=STOP_CURRENT_LINE_UNKNOWN_AND_STATUS_UNAVAILABLE', flush=True)
            return 1
        fallback_status = account_status(ui)
        SUMMARY_TODAY_STATUS = fallback_status if fallback_status in ('SIGNED_IN', 'AVAILABLE') else 'UNKNOWN'
        if fallback_status == 'SIGNED_IN':
            SUMMARY_RESULT_CODE = 'ALREADY_CHECKED_IN'
            print('RESULT=ALREADY_CHECKED_IN', flush=True)
            return 0
        if fallback_status != 'AVAILABLE':
            print('RESULT=STOP_CURRENT_LINE_UNKNOWN_AND_STATUS_UNAVAILABLE', flush=True)
            return 1
    else:
        current_server = p.node_by_id(settings, 'txt_line').get('text', '').strip()
        if current_server not in ALLOWED_SERVERS:
            print('RESULT=STOP_UNSUPPORTED_CURRENT_LINE', flush=True)
            return 1
        print('CURRENT_LINE=' + current_server, flush=True)
        ui = go_back_to_account()
        if ui is None:
            print('RESULT=STOP_ACCOUNT_SCREEN_NOT_REACHED', flush=True)
            return 1

    selected_server = current_server
    for server in server_order(current_server):
        if server in ATTEMPTED_SERVERS:
            print('RESULT=STOP_DUPLICATE_LINE_BLOCKED', flush=True)
            return 1
        if server == selected_server:
            line_ui = ui
        else:
            switch_result, line_ui = switch_server(server)
            if switch_result == 'NETWORK_IO':
                # No check-in tap occurred on this line; move on once, then read status there.
                print('NETWORK_IO_DURING_LINE_SWITCH=' + server, flush=True)
                ui = read_authenticated_account_screen()
                if ui is None:
                    print('RESULT=STOP_ACCOUNT_SCREEN_NOT_REACHED_AFTER_LINE_ERROR', flush=True)
                    return 1
                continue
            if switch_result != 'OK' or line_ui is None:
                print('RESULT=STOP_LINE_SWITCH_UNVERIFIED', flush=True)
                return 1
            ui = line_ui
            selected_server = server

        if not AUTHENTICATED or not authenticated_account_screen(line_ui):
            print('RESULT=STOP_EXPECTED_ACCOUNT_NOT_VERIFIED_NO_CLICK', flush=True)
            return 1
        # Read-only status is checked on each distinct line before any check-in tap.
        status = account_status(line_ui)
        SUMMARY_TODAY_STATUS = status if status in ('SIGNED_IN', 'AVAILABLE') else 'UNKNOWN'
        if status == 'SIGNED_IN':
            SUMMARY_RESULT_CODE = 'ALREADY_CHECKED_IN'
            evidence('04-already-signed-' + server, line_ui)
            print('PERSISTENT_STATUS=已签到', flush=True)
            print('RESULT=ALREADY_CHECKED_IN', flush=True)
            return 0
        if status != 'AVAILABLE':
            if network_io_error(line_ui):
                print('NETWORK_IO_BEFORE_TAP=' + server, flush=True)
                continue
            print('RESULT=STOP_LINE_STATUS_NOT_READABLE', flush=True)
            return 1
        print('READ_ONLY_PRECHECK=' + server + ':今日签到', flush=True)
        result = attempt_on_server(server, line_ui)
        if result == 0:
            return 0
        if result == 'RETRY':
            ui = read_authenticated_account_screen()
            if ui is None:
                print('RESULT=STOP_ACCOUNT_SCREEN_NOT_REACHED_AFTER_NETWORK_IO', flush=True)
                return 1
            continue
        return 1

    print('RESULT=STOP_ALL_LINES_EXHAUSTED_NETWORK_IO', flush=True)
    print('PERSISTENT_STATUS=未确认', flush=True)
    SUMMARY_TODAY_STATUS = 'UNKNOWN'
    SUMMARY_RESULT_CODE = 'STOP_NETWORK_IO_EXHAUSTED'
    return 1


def run():
    global SUMMARY_RESULT_CODE
    exit_code = 1
    try:
        exit_code = main()
    except Exception as exc:
        SUMMARY_RESULT_CODE = 'STOP_ERROR'
        print('RESULT=STOP_ERROR_' + type(exc).__name__)
        if isinstance(exc, RuntimeError):
            print('REASON=' + scrub(str(exc)))
        if AUTHENTICATED and CHECKIN_MODE == 'checkin':
            try:
                evidence('99-error')
            except Exception:
                pass
        exit_code = 1
    finally:
        if SUMMARY_RESULT_CODE == 'CHECKIN_IN_PROGRESS':
            SUMMARY_RESULT_CODE = 'CHECKIN_COMPLETE' if exit_code == 0 else 'CHECKIN_STOP'
        write_step_summary()
    return exit_code


if __name__ == '__main__':
    sys.exit(run())
