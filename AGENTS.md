# AGENTS.md

<!-- harness:begin — claude-config 에서 자동 배달. 이 블록과 .claude/shared/ 는 손으로 고치지 말 것 -->
## 공통 하네스 (Codex 도 따른다)
- 작업 전에 읽는다: 이 저장소의 `CLAUDE.md`(프로젝트 규칙), `.claude/shared/HARNESS.md`(공통 규칙), `.claude/shared/SKILL-MAP.md`(스킬 지도·알림·승인 규칙).
  프로젝트 규칙이 공통 규칙과 다르면 프로젝트 쪽이 이긴다.
- 스킬은 `.claude/skills/<이름>/SKILL.md` 를 직접 읽어 따른다. 유료 실행은 그 항목을 지목한 명시적 승인 없이 시작하지 않는다(SKILL-MAP 2절).
- 리뷰·검사: 어느 검사 AI 절차를 쓰는지와, **리뷰를 맡았을 때**(판정만)와 **직접 코드를 바꾼 뒤 커밋·PR 직전**(자체 점검 ≠ 독립 검사 → 독립 검사 대기)의
  구분은 SKILL-MAP 5절과 HARNESS §3 을 따른다.
- 리뷰는 변경을 모아 최종 후보에 한다. 간단한 작업은 만든 AI 와 다른 회사 AI 의 독립 검사 한 번, 큰 작업·고위험 변경은 테스트 통과 뒤 독립 검사(Claude 면 Opus) 한 번이 기본이다.
  Fable 은 기본 경로에서 쓰지 않는다 — `.claude/shared/ORCHESTRATE.md` "Fable — 최후 수단" 조건을 모두 만족할 때만.
  별도 감리와 재검사 예산은 `.claude/shared/ORCHESTRATE.md` 를 따른다.
- 완료 증거는 `bash scripts/smoke.sh` 의 마지막 줄(`SMOKE OK n/n`)이다.
- 완료 보고는 `.claude/skills/work-completion-report/SKILL.md` 를 읽고 **시키신 것 / 문제가 뭐였나 / 어떻게 해결했나 / 이렇게 확인하세요 / 다음 작업** 순서로 쓴다.
  해결 방안과 실제 작업, 직접 확인 방법과 성공 기준, 이미 실행한 검증, 필요한 다음 작업을 적는다. 작은 수정은 HARNESS §8 대로 3~5줄로 줄인다.
<!-- harness:end -->
