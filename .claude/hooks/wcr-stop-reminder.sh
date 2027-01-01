#!/bin/bash
# Stop hook — 이번 턴에 파일/코드/PR/DB 를 바꾸는 도구가 쓰였으면(wcr-post-tool-mark.sh 가 남긴 표시가
# 있으면) 답을 끝내기 전에 work-completion-report 스킬 형식을 지켰는지 확인하라는 리마인더를 강제로
# 주입한다. stop_hook_active 로 같은 턴에서 두 번 막지 않는다(무한루프 방지).
# 마지막 답이 `⏳ 진행 중` 으로 시작하는 중간 턴은 막지 않는다.
set -uo pipefail

input="$(cat)"
# jq 가 없으면(Windows Git Bash) 파이썬으로 읽는다. 둘 다 없으면 이유를 남기고 끝낸다.
read_input() {
  printf '%s' "$input" | jq -r '"\(.stop_hook_active // false) \((.last_assistant_message // "") | sub("^\\s+"; "") | startswith("\u23f3 \uc9c4\ud589 \uc911")) \(.session_id // "")"' 2>/dev/null && return
  local py
  for py in python3 python; do
    printf '%s' "$input" | "$py" -c 'import json,sys
d=json.load(getattr(sys.stdin,"buffer",sys.stdin))
m=(d.get("last_assistant_message") or u"").lstrip().startswith(u"\u23f3 \uc9c4\ud589 \uc911")
sys.stdout.write("%s %s %s" % ("true" if d.get("stop_hook_active") else "false", "true" if m else "false", d.get("session_id") or ""))' 2>/dev/null && return
  done
  echo "wcr 훅: jq·python 으로 입력을 읽지 못해 완료 보고 알림을 건너뜀" >&2
}
IFS=' ' read -r stop_hook_active interim session_id <<<"$(read_input)"

[ -n "$session_id" ] || exit 0
marker="${TMPDIR:-/tmp}/claude-wcr-pending-${session_id}"

# 중간 보고는 표시를 남긴 채 통과: 파일을 안 바꾼 마지막 턴에도 완료 보고 알림이 한 번 나와야 한다.
if [ "$interim" = "true" ]; then
  # 알림 뒤 고쳐 쓴 중간 보고면 이미 지운 표시를 되살린다.
  [ "$stop_hook_active" = "true" ] && { touch "$marker" 2>/dev/null || true; }
  exit 0
fi

# 이 Stop 자체가 우리가 방금 건 리마인더 때문에 다시 도는 것이면, 이번엔 그냥 끝낸다.
if [ "$stop_hook_active" = "true" ]; then
  rm -f "$marker" 2>/dev/null || true
  exit 0
fi

# 이번 턴에 상태를 바꾸는 도구가 안 쓰였으면(표시 없음) 조용히 끝낸다.
[ -f "$marker" ] || exit 0
rm -f "$marker" 2>/dev/null || true

cat <<'EOF'
{"decision":"block","reason":"이번 턴 또는 앞선 중간 턴에서 파일·코드·PR·DB 등을 바꾸는 도구를 사용했습니다. 답을 마치기 전에 work-completion-report 스킬(또는 이 저장소에 있는 동등한 완료 보고 규칙, 예: verify-before-done)을 실제로 적용했는지 확인하세요. 아직 적용하지 않았다면 지금 Skill 도구로 work-completion-report 를 호출해 그 형식(시키신 것/문제가 뭐였나/어떻게 해결했나/이렇게 확인하세요/다음 작업)으로 다시 보고하세요. 이미 그 형식으로 보고했거나, 작은 수정(파일 한두 개, 결정할 것 없음)이라 바꾼 것·검사 결과·남은 일을 3~5줄로 보고했다면 추가 설명 없이 그대로 끝내면 됩니다. 앞선 중간 턴에서 바꾼 것이 있으면 요청 전체를 통합해 보고하세요. 이번 턴이 파일 읽기·질문 답변처럼 아무것도 바꾸지 않은 턴이고 앞선 중간 턴에서 바꾼 것도 없을 때만 이 리마인더를 무시하세요. 단, 맡긴 작업(하네스 워커·하위 에이전트)이 아직 돌거나 사용자 답을 기다려 이어질 일이면 다섯 제목으로 쓰지 말고 `⏳ 진행 중` 으로 시작하는 한두 줄로 끝내세요."}
EOF
exit 0
