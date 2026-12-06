#!/usr/bin/env bash
# HF Space(Docker) 임시 업로드: 커밋된 파일(git archive HEAD) 중 런타임 화이트리스트만 올린다.
# 사용: HF_TOKEN=... bash scripts/deploy_hf_space.sh <hf-user>/<space> [--dry-run]
# --dry-run 은 올릴 파일 목록만 출력하고 HF 를 호출하지 않는다(토큰·hf CLI 불필요).
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

SPACE=""; DRY=0
for a in "$@"; do
  case "$a" in --dry-run) DRY=1 ;; *) SPACE="$a" ;; esac
done
if [ "$DRY" = 0 ] && [ -z "$SPACE" ]; then echo "사용: HF_TOKEN=... bash $0 <hf-user>/<space> [--dry-run]" >&2; exit 2; fi

TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
SRC="$TMP/src"; OUT="$TMP/out"; mkdir -p "$SRC" "$OUT"
git archive HEAD | tar -x -C "$SRC"

# 화이트리스트: 앱이 런타임에 읽는 것만. secrets.toml 은 절대 포함하지 않는다.
# data/ 는 최상위 파일만(khidi_raw·alio_raw 는 수집 스크립트용, radar·UAT 케이스는 앱이 안 읽음).
(
  cd "$SRC"
  for p in Home.py pages src pyproject.toml requirements.txt Dockerfile .dockerignore \
           .streamlit/config.toml deploy/huggingface/launch.py; do
    [ -e "$p" ] && echo "$p"
  done
  for f in data/*.csv data/*.json; do
    case "$f" in data/radar_institutions.csv|data/research_quality_uat_cases.csv) continue ;; esac
    [ -f "$f" ] && echo "$f"
  done
) | while read -r p; do
  mkdir -p "$OUT/$(dirname "$p")"; cp -R "$SRC/$p" "$OUT/$(dirname "$p")/"
done
cp "$SRC/deploy/huggingface/README.md" "$OUT/README.md"
find "$OUT" -name __pycache__ -prune -exec rm -rf {} +
rm -f "$OUT/.streamlit/secrets.toml"

if [ "$DRY" = 1 ]; then
  (cd "$OUT" && find . -type f | sed 's#^\./##' | sort)
  exit 0
fi

command -v hf >/dev/null 2>&1 || { echo "hf CLI 가 없습니다: pip install -U huggingface_hub (프로젝트 의존성에는 추가하지 않음)" >&2; exit 3; }
[ -n "${HF_TOKEN:-}" ] || { echo "HF_TOKEN 환경변수가 필요합니다(값은 출력하지 않음)." >&2; exit 4; }
echo "Space 가 없으면 먼저 웹에서 Docker Space 를 만드세요: https://huggingface.co/new-space"
# --delete 는 쓰지 않는다: '*' 는 Space 의 .gitattributes 까지 지우고, hf CLI 에는 제외 옵션이 없다(옛 파일은 웹에서 직접 정리).
hf upload "$SPACE" "$OUT" . --repo-type space --commit-message "temporary deploy"
