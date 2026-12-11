#!/usr/bin/env python3
"""One-time App fallback: authenticate the dedicated account, wait for the date change, and read status only.

This script intentionally never selects an app server, opens settings, or taps a check-in control.
It emits only allowlisted status codes. Temporary screenshots stay under EVIDENCE_DIR (configured as tmpfs).
"""
import contextlib
import hashlib
import importlib.util
import io
import os
import sys
import time
from datetime import datetime, time as daytime, timedelta
from zoneinfo import ZoneInfo

TZ = ZoneInfo('Asia/Kuala_Lumpur')
TARGET_STATUS_TIME = daytime(0, 7)


def emit(key, value):
    allowed = {
        'SESSION_IDENTITY': {'VERIFIED_EXPECTED', 'OTHER_ACCOUNT', 'UNVERIFIED', 'UNKNOWN'},
        'SESSION_BLOCKER': {
            'NONE', 'ACCOUNT_CONFIG', 'VERIFICATION_REQUIRED', 'APP_UI_UNKNOWN',
            'LOGIN_FORM_UNVERIFIED', 'OTHER_ACCOUNT', 'IDENTITY_UNVERIFIED',
            'MIDNIGHT_WINDOW_MISSED', 'NEW_DAY_IDENTITY_UNKNOWN', 'NEW_DAY_STATUS_UNKNOWN',
            'ERROR',
        },
        'SESSION_ERROR_PHASE': {'APP_START', 'INITIAL_UI', 'LOGIN', 'IDENTITY', 'MIDNIGHT_WAIT', 'APP_REFRESH', 'NEW_DAY_UI', 'NEW_DAY_STATUS'},
        'SESSION_ERROR_TYPE': {'RuntimeError', 'TimeoutExpired', 'CalledProcessError', 'OSError', 'ValueError', 'TypeError', 'OTHER'},
        'NEW_DAY_IDENTITY': {'VERIFIED_EXPECTED', 'OTHER_ACCOUNT', 'UNVERIFIED', 'UNKNOWN'},
        'TODAY_STATUS': {'SIGNED_IN', 'AVAILABLE', 'UNKNOWN', 'NOT_READ'},
    }
    if key in allowed and value in allowed[key]:
        print(f'{key}={value}', flush=True)


def load_checkin_module():
    spec = importlib.util.spec_from_file_location('ncat_checkin_evidence', 'scripts/checkin-evidence.py')
    if spec is None or spec.loader is None:
        raise RuntimeError('MODULE_LOAD_FAILED')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def safe_wait_for_account_ui(module, timeout=90):
    """Only inspect UI and, when uniquely identified, open the personal tab; never choose routes or dismiss overlays."""
    deadline = time.monotonic() + max(0.0, timeout)
    my_tab_attempted = False
    while time.monotonic() < deadline:
        remaining = deadline - time.monotonic()
        try:
            ui = module.p.read_ui(timeout=max(0.2, min(12, remaining)))
            if module.verification_required(ui):
                return ui, 'VERIFICATION_REQUIRED'
            state = module.classify_account_ui(ui)
            if state != 'UNKNOWN':
                return ui, state
            if not my_tab_attempted:
                my_tab_attempted = True
                if module.tap_my_tab_from_verified_ui(ui, timeout=max(0.2, min(8, remaining))):
                    time.sleep(1.5)
                    continue
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            image_path = module.capture_private_screenshot('cross-midnight-ui-check', timeout=max(0.2, min(8, remaining)))
            if module.verification_required_ocr(image_path, timeout=max(0.2, min(8, remaining))):
                return None, 'VERIFICATION_REQUIRED'
            if module.login_form_ocr_controls(image_path, timeout=max(0.2, min(8, remaining))):
                module.OCR_LOGIN_FORM_PATH = image_path
                return None, 'LOGIN_FORM_OCR'
        except Exception:
            # Never print exception text; it may contain UI data.
            pass
        time.sleep(min(2, max(0.1, deadline - time.monotonic())))
    return None, 'UNKNOWN'


def classify_identity(module, ui, state):
    if state in ('AUTHENTICATED_OTHER_ACCOUNT', 'OTHER_EMAIL_VISIBLE'):
        return 'OTHER_ACCOUNT'
    if state == 'AUTHENTICATED_EXPECTED' and ui is not None and module.authenticated_account_screen(ui):
        return 'VERIFIED_EXPECTED'
    if state == 'AUTHENTICATED_IDENTITY_UNVERIFIED':
        return 'UNVERIFIED'
    return 'UNKNOWN'


def main():
    os.environ.setdefault('EVIDENCE_DIR', '/dev/shm/ncat-private-session')
    module = load_checkin_module()
    username = os.environ.get('NCAT_USERNAME', '')
    password = os.environ.get('NCAT_PASSWORD', '')
    username_hash = hashlib.sha256(username.casefold().encode('utf-8')).hexdigest() if username else ''
    if not username or not password or username != module.EXPECTED_USER or username_hash != module.EXPECTED_USER_SHA256:
        emit('SESSION_IDENTITY', 'UNKNOWN')
        emit('SESSION_BLOCKER', 'ACCOUNT_CONFIG')
        emit('TODAY_STATUS', 'NOT_READ')
        return 2

    module.USERNAME = username
    module.PASSWORD = password
    module.AUTHENTICATED = False
    module.EXPECTED_ACCOUNT_VERIFIED_THIS_RUN = False
    module.LOGIN_USERNAME_VERIFIED_THIS_RUN = False
    module.OCR_LOGIN_FORM_PATH = None
    module.wait_for_account_ui = lambda timeout=90, post_login=False: safe_wait_for_account_ui(module, timeout)

    captured = io.StringIO()
    phase = 'APP_START'
    try:
        with contextlib.redirect_stdout(captured), contextlib.redirect_stderr(captured):
            module.p.adb('shell', 'am', 'start', '-n', module.p.PKG + '/com.salmon.film.main.ui.SplashActivity')
            time.sleep(30)
            phase = 'INITIAL_UI'
            ui, state = safe_wait_for_account_ui(module, timeout=90)
            if state in ('LOGIN_FORM', 'LOGIN_FORM_OCR', 'LOGGED_OUT'):
                phase = 'LOGIN'
                ui, state = module.login_expected_account(ui, state)
            phase = 'IDENTITY'
            identity = classify_identity(module, ui, state)
        emit('SESSION_IDENTITY', identity)
        if identity != 'VERIFIED_EXPECTED':
            blocker = 'OTHER_ACCOUNT' if identity == 'OTHER_ACCOUNT' else (
                'VERIFICATION_REQUIRED' if state == 'VERIFICATION_REQUIRED' else (
                    'LOGIN_FORM_UNVERIFIED' if state in ('LOGIN_FORM', 'LOGIN_FORM_OCR', 'LOGGED_OUT') else 'APP_UI_UNKNOWN'
                )
            )
            emit('SESSION_BLOCKER', blocker)
            emit('TODAY_STATUS', 'NOT_READ')
            return 1

        module.AUTHENTICATED = True
        module.EXPECTED_ACCOUNT_VERIFIED_THIS_RUN = True
        phase = 'MIDNIGHT_WAIT'
        current_time = datetime.now(TZ)
        current_date = current_time.date()
        target_date = current_date + timedelta(days=1) if current_time.hour >= 23 else current_date
        target = datetime.combine(target_date, TARGET_STATUS_TIME, TZ)
        while datetime.now(TZ) < target:
            time.sleep(min(20, max(1, (target - datetime.now(TZ)).total_seconds())))

        # Refresh the app only after the local date changes, then re-verify identity before reading status.
        phase = 'APP_REFRESH'
        with contextlib.redirect_stdout(captured), contextlib.redirect_stderr(captured):
            module.p.adb('shell', 'am', 'force-stop', module.p.PKG)
            time.sleep(2)
            module.p.adb('shell', 'am', 'start', '-n', module.p.PKG + '/com.salmon.film.main.ui.SplashActivity')
            time.sleep(20)
            phase = 'NEW_DAY_UI'
            ui, state = safe_wait_for_account_ui(module, timeout=90)
            new_identity = classify_identity(module, ui, state)
            phase = 'NEW_DAY_STATUS'
            if new_identity == 'VERIFIED_EXPECTED' and ui is not None and module.authenticated_account_screen(ui):
                status = module.account_status(ui)
            else:
                status = 'UNKNOWN'

        emit('NEW_DAY_IDENTITY', new_identity)
        if new_identity != 'VERIFIED_EXPECTED':
            emit('SESSION_BLOCKER', 'NEW_DAY_IDENTITY_UNKNOWN')
            emit('TODAY_STATUS', 'NOT_READ')
            return 1
        if status not in ('SIGNED_IN', 'AVAILABLE'):
            emit('SESSION_BLOCKER', 'NEW_DAY_STATUS_UNKNOWN')
            emit('TODAY_STATUS', 'UNKNOWN')
            return 1
        emit('SESSION_BLOCKER', 'NONE')
        emit('TODAY_STATUS', status)
        return 0
    except Exception as exc:
        # Exception messages are intentionally suppressed to prevent account or page data from entering logs.
        emit('SESSION_BLOCKER', 'ERROR')
        emit('SESSION_ERROR_PHASE', phase)
        error_type = type(exc).__name__
        emit('SESSION_ERROR_TYPE', error_type if error_type in {'RuntimeError', 'TimeoutExpired', 'CalledProcessError', 'OSError', 'ValueError', 'TypeError'} else 'OTHER')
        if 'SESSION_IDENTITY' not in captured.getvalue():
            emit('SESSION_IDENTITY', 'UNKNOWN')
        emit('TODAY_STATUS', 'UNKNOWN')
        return 1


if __name__ == '__main__':
    sys.exit(main())
