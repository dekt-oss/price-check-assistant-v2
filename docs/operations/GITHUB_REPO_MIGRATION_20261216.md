# GitHub 저장소 이전 (2026-12-16)

## 무슨 일이 있었나
- 2026-12-05 01:02 KST, GitHub 가 `dekt-oss/price-check-assistant` 접근을 막았다.
  API 응답: `{"message":"Repository access blocked","block":{"reason":"tos"}}`. 계정과 다른 저장소는 정상이다.
- 막힌 이유는 GitHub 가 알려주지 않았다(지원 문의 답 대기). 가장 유력한 추정: Actions 를 쉬지 않는 수집 서버처럼 썼다.
  뉴스 수집이 59분씩 돌고 다음 실행을 스스로 띄웠고, Cloudflare 가 10분마다 또 실행시켰다.
  Track-B·MFDS 수집도 끝나면 다음 실행을 스스로 띄웠다.
- 막힌 저장소가 이름을 계속 차지하므로 새 이름 `dekt-oss/price-check-assistant-v2` (공개)로 옮겼다.

## 바뀐 자동 작업
| 작업 | 이전 | 지금 |
| --- | --- | --- |
| 뉴스 수집 | 30분마다 + 59분 반복 + 스스로 다음 실행 + Cloudflare 10분 | 매시 07분, 1회만 |
| Track-B 과거분 | 3시간마다 | 하루 1회 (09:40 UTC) |
| Track-B 검색 인덱스 | 끝나면 다음 수집을 스스로 띄움 | 띄우지 않음 (수집 뒤 자동 실행은 그대로) |
| MFDS 제품 인덱스 | 하루 4회 + 스스로 이어서 실행 | 하루 1회 (00:23 UTC) |
| MFDS 품목 상태 | 하루 4회 + 스스로 이어서 실행 | 하루 1회 (03:47 UTC) |
| 검색 속도 측정 | 하루 3회 | 하루 1회 |

전체 일정은 [CURRENT_OPERATIONS.md](CURRENT_OPERATIONS.md) 4절. 원칙: **어떤 작업도 다음 실행을 스스로 띄우지 않는다.**
과거분 백필(나라장터 2021~2025, MFDS 첫 전체 주기)은 그만큼 느려진다.

감수한 것(독립 검사에서 지적, 2026-12-16):
- MFDS 품목 상태는 첫 전체 주기 뒤 일요일에만 갱신한다. 일요일 실행이 4번에서 1번으로 줄어,
  취소·회수 상태 전체 한 바퀴가 약 2주에서 약 8주로 늘어난다(추정). 부족하면 planner 가 매일 갱신하게 바꾼다.
- 뉴스는 시간당 1회다. 키워드당 최신 100건이 1시간 공백을 덮는지는 확인하지 않았다.
- Track-B 색인이 2일 넘게 밀릴 때 일일 수집을 스스로 띄우던 따라잡기가 없어졌다. 18:10 UTC 정기 실행과
  "3일 넘게 지난 거래면 실패" 검사에 기댄다.
- 쓰이지 않게 된 스크립트(`continue_collection.py`, `next_news_radar_run.py`, `next_track_b_job.py`)는 별도 PR 로 지운다.

## 옮겨지지 않은 것
- 이슈·PR #1~#418 토론, Actions 실행 기록과 산출물(옛 산출물 번호를 쓰던 Track-B 단계는 R2 로 넘어간다).
- Actions 비밀값: GitHub 는 값을 돌려주지 않는다. 새 저장소에 다시 넣어야 한다.
- Cloudflare `news-radar-cron` 작업: 이제 쓰지 않는다(토큰이 옛 저장소 전용이라 새 저장소를 실행할 수도 없다).
  Cloudflare 대시보드에서 지운다.
- Streamlit Community Cloud 앱: 새 저장소로 다시 연결해야 한다(소유자 로그인 필요).
- claude-config 의 배달 대상 목록(`harness/targets.txt`)도 새 이름으로 바꾼다.

## 옛 저장소가 풀리면
새 저장소를 정본으로 유지하고, 옛 저장소는 보관(archive)하거나 지운다. 둘에서 동시에 수집을 돌리지 않는다.
백업: `E:/projects/price-check-assistant-backup-2026-12-16.bundle` (`git bundle --all`, 2026-12-16).
