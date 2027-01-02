# 현재 운영 기준표 (정본)

기준 커밋: `a9ad7c2` 이후 (2026-10-28). 이 표가 운영 경로·시간 한도·매핑 수의 **정본**이다. 다른 문서와
다르면 이 표를 믿고 그 문서에 "대체됨" 링크를 단다. 표 4는 `tests/test_current_operations_doc.py`가
워크플로 파일과 대조하므로, 워크플로를 바꾸면 이 표도 같이 고쳐야 CI가 통과한다.

## 1. 데이터가 어디에 있나

| 자료 | 정본(지워지면 복구 불가) | 앱이 실제로 읽는 것 | 비고 |
| --- | --- | --- | --- |
| 나라장터 납품요구(Track B) | R2 `raw/` 원본 페이지(SHA-256 이름) | R2 `derived/v1/track-b-serving/` SQLite 인덱스 (약 4.6 GB, 앱이 임시폴더로 받아 씀) | 포인터는 R2 `state/` 에 있고 앱은 5분마다 확인한다. PostgreSQL은 운영에서 쓰지 않는다(개발용 대체 경로만) |
| 식약처 제품(Identity) | R2 원본 | R2 SQLite 인덱스 (약 2.1 GB) | 동기화 주기 아래 표 4 |
| 식약처 품목 상태 | R2 원본 | R2 SQLite 인덱스 | |
| 실시간 보강 거래 | 보관 안 함 | 조회 순간 응답 | "원문 위치"에 "보관 안 됨"으로 표시. 보관 원본은 다음 수집 뒤에 생긴다 |
| 병원 경영 회계 | `data/hospital_financial.csv` (KHIDI 공시 2016~2024) | 같은 파일 | 병상수는 심평원 키 활성화 대기 |
| 뉴스 | R2 `news/v1/` | 같은 곳 | 21일 보관 |
| 낙찰 이력(전국 의료기기 입찰·낙찰) | 조달청 API(다시 받을 수 있음) | R2 `derived/v1/award-history/` SQLite, 포인터 `award-history-current` | 2026-12-24 소급 수집: 2021-12-30 ~ 2026-12-23(5년) 37,763행. 주 1회 `award-history-collect.yml` 이 최근 182일을 다시 받는다. 가격 조사 결과의 "이 품목의 공공 입찰 기록" 상자가 읽는다(참고 전용, 끄기 `PRICE_CHECK_AWARD_HISTORY=0`, 정의 `docs/metrics/price.md` 8절). 계획: [`docs/plans/2026-12-24-award-history-in-price-search.md`](../plans/2026-12-24-award-history-in-price-search.md) |
| 입찰 상세(참여업체·모든 규격서) | 소유자 PC 통합 장부 | R2 `derived/v1/bid-detail/` SQLite, 포인터 `bid-detail-current` | 자동 갱신 없음. 소유자 PC 장부에서 `python -m purchase_price.scripts.build_bid_detail --ledger <장부> --output <상세>`로 만든다. 가격 조사·품목 화면의 공공 입찰 기록 상자가 읽는다. 저장 명단이 없는 낙찰 공고는 선택할 때만 조회한다(성공 24시간 캐시) |
| 다른 병원 규격 조건 | 나라장터 규격서(소유자 PC 보관) | R2 `state/v1/spec-conditions-v2.json` (약 1.5 MB) | 품목 120개 안팎(자료가 정한다). 자동 갱신 없음: 소유자 PC의 `E:\price-check-data\tools\spec_conditions.py --publish` 로 다시 올린다. 가격 조사의 "다른 병원 규격 조건" 상자가 읽는다(참고 전용, 끄기 `PRICE_CHECK_SPEC_CONDITIONS=0`) |
| 제품→나라장터 분류 매핑 | `data/g2b_product_mappings.csv` | 같은 파일 | 21개 중 **verified 10개** (테스트가 CSV와 대조) |
| 신의료기술 고시 화면 | `data/medtech/` (고시 원문에서 만든 JSON·CSV, 식약처 조회로 만든 업체·제품 `makers.csv`) | 같은 파일 | 고시는 매달 사람이 수동으로 갱신한다: [`docs/operations/MEDTECH_REFRESH.md`](MEDTECH_REFRESH.md) |
| 심평원 신고 사례 | `data/hira_report/` (심평원 「의료장비 상세 현황」에서 만든 CSV 2개와 `meta.json`, 기준일 2025-12-31) | 같은 파일 | 원본 CSV(약 144MB)는 커밋하지 않는다. 연 1회 사람이 갱신한다: [`docs/operations/HIRA_REPORT_REFRESH.md`](HIRA_REPORT_REFRESH.md) |

업체 폐업·휴업 딱지 자료 갱신: 매달 2일 05:20(KST) GitHub Actions `supplier-status-monthly.yml` 이 R2 의 현재 업체 연락처 자료를 받아 상태만 바꿔 올린다.
업체 연락처 자료를 PC 에서 다시 만들어 올린 뒤에는 옛 상태로 되돌아가지 않게 이 작업을 한 번 수동 실행한다(Actions 의 Run workflow).
PC 에서 상태 파일만 받을 때는 `G2B_RESEARCH_SERVICE_KEY` 를 두고 `python -m purchase_price.scripts.collect_supplier_status --targets <target_biznos.json> --out <상태 JSONL>`,
자료를 만들 때 `services/supplier_contact.build(..., status_jsonl=<상태 JSONL>)` 로 넘긴다(빼면 딱지가 사라진다).

`docs/R2_RAW_EVIDENCE_STORAGE_V1.md`의 "PostgreSQL이 serving을 담당" 문장은 2026-09 설계안이며, 지금 운영의
나라장터 검색은 위 표처럼 R2의 SQLite 인덱스를 쓴다.

## 2. 운영 실행 환경

| 항목 | 값 | 확인 방법 |
| --- | --- | --- |
| 주소 | https://paik-price.streamlit.app | 2026-12-17 저장소 이전으로 새 주소. 옛 주소 `bp-price-research.streamlit.app` 은 `moved/streamlit_app.py` 안내 앱(새 주소 링크만 보여 줌) |
| 호스팅 | Streamlit Community Cloud, 메모리 한도 약 3.2 GB | `?_memdiag=1` 의 MEMORY_DIAGNOSTIC 줄 |
| Python | 3.14.9 (2026-10-28 v35에서 확인) | `?_memdiag=1` 의 RUNTIME 줄 |
| OS | Debian GNU/Linux 13 (trixie), x86_64, glibc 2.41 | 같은 줄 |
| 주요 패키지 | streamlit 1.66.1 · pandas 2.3.3 · SQLAlchemy 2.1.6 · pydantic 2.14.1 · pypdfium2 5.14.0 · tesseract-bin 1.1.0 | 같은 줄 (requirements.txt가 범위만 정하므로 재시작 때 바뀔 수 있다) |
| 패키지 설치 | `requirements.txt` (cloud가 uv로 설치) | |
| 배포 확인 | `pages/1_대시보드.py`의 숨은 표식 `purchase-workspace-runtime-vNN` | Production Browser Smoke가 머지 뒤 이 표식을 기다린다 |
| 신의료기술 고시 화면 스위치 | `PRICE_CHECK_MEDTECH_MAP`: 기본 켬, 값이 `0`이면 꺼짐(Streamlit 설정값 우선, 없으면 환경변수. 설정값이 빈 값이면 켬으로 본다). 운영에서 끄려면 Streamlit Secrets에 `PRICE_CHECK_MEDTECH_MAP = "0"`을 넣는다. 평소에는 값을 넣지 않는다 | `/medtech-map` 이 「신의료기술 고시」 표를 보여 주고 메뉴 「구매 업무」 묶음 맨 끝에 「신의료기술 고시」가 보인다 |

CI는 두 가지 Python에서 돈다: 개발 기준 3.11(`ci.yml`의 `test`)과 운영과 같은 Python(`test-production-python`, 3.14).
`streamlit-cloud-build.yml`은 운영과 같은 `python:3.14-trixie` 컨테이너에서 requirements 설치를 재현한다.

## 3. 정해진 한도

| 한도 | 값 | 어디서 정하나 |
| --- | --- | --- |
| 나라장터 API 하루 호출 | 100,000 (2026-10-09 상향) | data.go.kr 계정 |
| 수집 작업 하루 상한 | 80,000 (앱 실시간 조회 몫을 남김) | `TRACK_B_DAILY_CALL_CAP` |
| 기간 조회 | 1년 초과 범위는 API가 거부(code 07) | 나라장터 API |
| 실시간 보강 | 수집 기준일 다음 날부터 오늘까지, 최대 `MAX_GAP_DAYS`일 | `track_b_live_gap_fill.py` |

## 4. 자동 작업 (워크플로)

시간은 UTC 기준 cron이다(KST = UTC+9). 어떤 작업도 다음 실행을 스스로 띄우지 않는다
(2026-12-16부터, [GitHub 저장소 이전](GITHUB_REPO_MIGRATION_20261216.md)). "작업 시간 한도"는 수집 job의 `timeout-minutes`다.

| 워크플로 파일 | cron | 작업 시간 한도(분) | 하는 일 |
| --- | --- | --- | --- |
| `track-b-daily-backfill.yml` | `10 18 * * 0,2,4` | 240 | 최근 31일 재수집, 호출 6,000 (KST 월·수·금 03:10) |
| `track-b-history-backfill.yml` | (수동 실행만) | 175 | 2021-01-01~2025-09-11 과거분(2026-10-10 100% 완료). 2026-12-17 자동 수집 중지 — 수동 실행만 (PR 때 계약 검사 job 만 돈다) |
| `track-b-supplemental.yml` | `40 17 * * 0` | 30 | verified 분류 보충 수집, 호출 50 (KST 월 02:40 — 월요일 정기 수집 직전이라 그 뒤 인덱스 재생성에 같이 실림) |
| `track-b-r2-serving-index.yml` | (수집 완료 뒤 자동) | 180 | 검색 인덱스 재생성·게시. 정기 수집·과거분 실행 뒤에만 돈다(2026-12-17부터 보충 수집 뒤 따로 돌지 않음) |
| `mfds-identity-index.yml` | `23 0 * * 0` | 120 | 식약처 제품 인덱스(주 1회, KST 일요일 09:23 — 매번 최신 허가 100쪽을 먼저 읽고, 저장된 위치에서 200쪽을 이어 읽음) |
| `mfds-item-status-index.yml` | `47 3 * * 0,3` | 115 | 식약처 품목 상태 인덱스(수·일에만 실행 — 한 바퀴 약 한 달) |
| `track-b-search-timings.yml` | `17 0 * * 1` | 30 | 검색 속도 측정(주 1회, 월 09:17 KST) |
| `award-history-collect.yml` | `20 20 * * 6` | 45 | 낙찰 이력: 전국 의료기기 입찰·낙찰 최근 182일 다시 받기(주 1회, KST 일 05:20 — 호출 약 150회·20분, 2026-12-24 소유자 결정으로 추가) |
| `supplier-status-monthly.yml` | `20 20 1 * *` | 15 | 업체 폐업·휴업 상태: R2 의 업체 연락처 자료에서 상태만 새로 받기(월 1회, KST 2일 05:20 — 국세청 호출 약 96회, 2027-01-02 소유자 결정으로 추가) |
| `news-radar-collect.yml` | `7 1-13/2,21,23 * * *` | 10 | 뉴스 수집(2시간마다, KST 00~06시 쉼 — 06:07~22:07 하루 9회) |
| `hospital-weekly-report.yml` | (수동 실행만) | 15 | 병원 경영 비교 리포트. 2026-12-17 매주 자동 실행 중지 — 새 연도 공시자료가 들어오면 수동 실행 |

나라장터 수집·게시 4종은 같은 잠금 그룹 `track-b-r2-pipeline`을 쓰고 `queue: max`로 줄을 선다
(한 번에 하나만 실행, 기다리는 실행은 취소되지 않음).

## 5. 이 표와 어긋났던 옛 문서

| 문서 | 옛 내용 | 지금 |
| --- | --- | --- |
| `README.md` | verified 매핑 5개, 경영 회계자료 미적재 | verified 10개, 2016~2024 적재 (2026-10-28 수정) |
| `docs/TRACK_B_DAILY_PIPELINE.md` | 과거분 수집 320분 | 최대 140분, 작업 한도 175분 (2026-10-28 수정) |
| `docs/R2_RAW_EVIDENCE_STORAGE_V1.md` | PostgreSQL이 serving 담당 | 운영 serving은 R2 SQLite 인덱스 (머리말에 대체 링크 추가) |
