#!/bin/bash
# PostToolUse hook — 파일/코드/PR/DB 를 바꾸는 도구가 쓰이면 "이번 턴에 뭔가 바뀌었다" 표시만 남긴다.
# Stop 훅(wcr-stop-reminder.sh)이 이 표시를 보고 완료 보고 리마인더를 넣을지 판단한다.
# 멱등·비대화식. 실패해도 절대 도구 호출을 막지 않는다(항상 exit 0).
set -uo pipefail

input="$(cat)"
# jq 가 없으면(Windows Git Bash) 파이썬으로 읽는다. 둘 다 없으면 이유를 남기고 끝낸다.
read_input() {
  printf '%s' "$input" | jq -r '"\(.stop_hook_active // false) \(.session_id // "")"' 2>/dev/null && return
  local py
  for py in python3 python; do
    printf '%s' "$input" | "$py" -c 'import json,sys
d=json.load(getattr(sys.stdin,"buffer",sys.stdin))
sys.stdout.write("%s %s" % ("true" if d.get("stop_hook_active") else "false", d.get("session_id") or ""))' 2>/dev/null && return
  done
  echo "wcr 훅: jq·python 으로 입력을 읽지 못해 완료 보고 알림을 건너뜀" >&2
}
IFS=' ' read -r stop_hook_active session_id <<<"$(read_input)"
[ -n "$session_id" ] || exit 0

marker="${TMPDIR:-/tmp}/claude-wcr-pending-${session_id}"
touch "$marker" 2>/dev/null || true
exit 0
