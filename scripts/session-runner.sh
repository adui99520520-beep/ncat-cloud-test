#!/usr/bin/env bash
set -euo pipefail
DEVICE="${ANDROID_SERIAL:-emulator-5554}"
timeout 15s adb -s "$DEVICE" shell setprop persist.sys.timezone Asia/Kuala_Lumpur
abis=$(adb -s "$DEVICE" shell getprop ro.product.cpu.abilist | tr -d '\r')
printf 'ANDROID_ABIS=%s\n' "$abis"
curl -fL --retry 2 --max-time 120 -sS -o /tmp/ncat.apk 'https://dl.ncat33.com/target/apk/ncat/202611/26/app/c200000-NcatC200000V261126030029-3.5.1.30501_release.apk'
echo '1de44b3d42f60120d46e621968239c869995c659f2baf6bfb83b3d60539b28a3  /tmp/ncat.apk' | sha256sum -c -
timeout 120s adb -s "$DEVICE" install /tmp/ncat.apk
echo 'ANDROID_APP_INSTALL=OK'
python3 - <<'PY'
import json, os, urllib.request

aud = 'cue-ncat-manual-20261209'
url = os.environ['ACTIONS_ID_TOKEN_REQUEST_URL'] + '&audience=' + aud
req = urllib.request.Request(url, headers={'Authorization': 'Bearer ' + os.environ['ACTIONS_ID_TOKEN_REQUEST_TOKEN']})
id_token = json.load(urllib.request.urlopen(req, timeout=30))['value']
base = os.environ['RELAY_URL']
req = urllib.request.Request(base + '/bootstrap', data=json.dumps({'id_token': id_token}).encode(), headers={'Content-Type': 'application/json'})
relay_token = json.load(urllib.request.urlopen(req, timeout=30))['token']
os.environ['RELAY_TOKEN'] = relay_token
req = urllib.request.Request(base + '/worker', headers={'Authorization': 'Bearer ' + relay_token})
source = urllib.request.urlopen(req, timeout=30).read()
exec(compile(source, 'private-worker', 'exec'))
PY
