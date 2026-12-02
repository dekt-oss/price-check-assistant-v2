# 계획: R2 색인 압축을 gzip → zstd 로 바꾸기 (차가운 기동 2단계)

작성 2026-12-02 · 브랜치 `perf/zstd-index` · 크기: 큰 작업(색인 생성 워크플로 3개 + 앱 + R2 데이터, 운영 경로)
앞 단계: [`2026-12-02-cold-start-index-download.md`](2026-12-02-cold-start-index-download.md) (#405, 네트워크 앞서 받기)

## 1. 근거 (실측, 개발 PC 6코어, Track B 색인 4,883 MB, 2026-12-02)

| 형식 | R2 크기 | 풀기(디스크에서) | 풀기(메모리에서) | 만들기(전 코어) |
|---|---:|---:|---:|---:|
| gzip-6 (지금) | 899 MB | 28.7초 | 20.5초 (238 MB/s) | — |
| zstd-3 | 766 MB | 15.9초 | — | 30.6초 |
| **zstd-9 (채택)** | **687 MB** | **12.2초** | **10.3초 (474 MB/s)** | 66.4초 |

- 풀기가 약 2배 빨라지고 내려받을 양이 24% 준다. 해시(SHA-256)는 풀린 파일 기준이라 형식과 무관하게 같다.
- #405 로컬 측정에서 Track B 처리 69.5초 중 풀기가 36.9초였다. 식약처 제품 색인(2.1 GB)도 같은 비율로 준다고 보면
  차가운 기동 색인 대기가 추가로 약 15~25초 줄 것으로 추정한다(미검증 — 운영 표식으로 확인).
- R2 사용량 2.86 GB / 상한 9 GB(2026-12-02 조회). 전환 기간에 gzip·zstd 객체가 함께 있어도 약 3.7 GB.

## 2. 목표

- 운영 차가운 상태에서 색인별 `inflate`(풀기) 시간이 gzip 때보다 줄고, `warmup_wait` 가운데 값이 #405 뒤 값보다 더 준다.
- 전환 중 어느 시점에도 운영 검색이 색인을 못 읽는 일이 없다.

## 3. 범위와 순서 (PR 두 개)

**PR A — 읽기 먼저 (운영 동작은 그대로)**
1. 의존성 `zstandard>=0.25,<1` 추가(`pyproject.toml`, `requirements.txt`). 운영(3.14)·CI(3.11)·워크플로(3.11) 모두 같은 패키지를 쓴다.
   표준 라이브러리 `compression.zstd`(3.14 전용)는 3.11 에 없어 쓰지 않는다. 의존성이 바뀌면 Streamlit Cloud 가 환경을 다시 만들고
   프로세스를 새로 띄우므로, 옛 모듈이 남아 새 형식을 못 읽는 문제가 생기지 않는다.
2. `streaming_gzip.write_verified_gzip_body` 에 `compression="gzip"|"zstd"` 인자. zstd 는 `GzipFile` 대신
   `ZstdDecompressor().stream_reader(source)` 를 쓰고, 나머지(앞서 받기·해시·임시 파일·`os.replace`·통계)는 그대로다.
   깨진·잘린 zstd 는 `R2IntegrityError(invalid…)` 로 바꾼다. 통계에 `compression` 을 남긴다.
3. 올리기: `compressed_file_for_upload(source, compression)` — zstd 는 강도 9, 전 코어, 프레임 체크섬 포함.
   두 저장소(`r2_serving_index`, `r2_mfds_identity_index` — 품목 상태도 이것을 씀)의 `put_sqlite` 가
   환경변수 `PRICE_CHECK_INDEX_COMPRESSION`(기본 `gzip`)을 보고 형식을 고른다. 키 끝은 `.sqlite.gz` / `.sqlite.zst`,
   zstd 는 `ContentEncoding` 을 붙이지 않고(중간 계층의 자동 풀기 방지) 메타데이터 `compression=zstd` 를 단다.
4. 내리기: 두 저장소의 `download_sqlite` 가 **포인터 키의 끝**(`.zst` 면 zstd, 아니면 gzip)으로 형식을 고르고, 메타데이터
   `compression` 이 있으면 키와 일치하는지 확인한다(불일치면 `R2IntegrityError`).
   이 함수를 쓰는 곳 8곳(앱 로더 3, 증분 갱신 스크립트 3, 감사·이력 스크립트 2)이 모두 두 형식을 읽게 된다.
5. `?_memdiag=1` 의 RUNTIME 줄에 `zstandard` 버전 추가, 배포 표식 v39. 시작 시 색인 표식에 색인별 `compression` 추가.
6. `track-b-r2-serving-index.yml` 은 패키지를 직접 나열해 설치하므로(80·202행) 두 작업 모두에 `zstandard` 를 넣는다
   (식약처 두 워크플로는 `pip install -e .` 라 pyproject 로 들어온다). 쓰기 형식은 아직 gzip 그대로다.
7. **압축만 바꿔 다시 올리는 스크립트** `python -m purchase_price.scripts.recompress_r2_index --index track-b|mfds-identity|mfds-item-status --to zstd|gzip [--dry-run]`:
   지금 포인터의 객체를 내려받아 해시를 검증하고, 같은 풀린 파일을 지정 형식으로 올린 뒤, 포인터를 그대로 복사해
   `key`·`stored_bytes`·`previous_key`(= 바꾸기 전 키)만 바꾸고 `recompressed_at` 을 더한다(`updated_at` 은 화면에 자료 갱신 시각으로 보이므로 그대로 둔다). 수집을 다시 하지 않고, 해시·행 수가 같아
   전·후 비교가 정확하다. 같은 해시의 대상 형식 객체가 이미 있으면 다시 올리지 않는다(기존 `put_sqlite` 중복 확인).
   실행 전 세 색인 워크플로에 진행 중인 실행이 없는지 확인한다.

**전환 (PR A 가 운영에서 도는 것을 확인한 뒤)**
8. 7번 스크립트를 세 색인에 `--dry-run` 으로 먼저, 이어 실제로 실행해 포인터를 zstd 로 바꾼다. **R2 쓰기**다(소유자 승인 범위: "2단계까지").
   전환 직후 내 PC 에서 빈 캐시로 앱 로더를 그대로 불러 세 zstd 객체를 실제로 내려받아 해시까지 확인한다.

**PR B — 앞으로 만드는 색인도 zstd**
9. 워크플로 3개(`track-b-r2-serving-index.yml`, `mfds-identity-index.yml`, `mfds-item-status-index.yml`)의 게시 단계에
   `PRICE_CHECK_INDEX_COMPRESSION: zstd`. Track B 는 워크플로 파일이 바뀐 main push 에도 게시가 돌아(174행) 머지 즉시
   zstd 로 게시될 수 있다 — 8번 뒤라 문제없다. 머지 전에 시작된 실행은 gzip 으로 게시할 수 있으나 앱이 둘 다 읽으므로 무해하고,
   다음 실행부터 zstd 가 된다.

## 4. 범위 밖

- 뉴스 레이더 색인(`news_radar_index`, 작은 JSON)은 gzip 그대로.
- 색인 크기 줄이기(큰 열 분리), 앱 잠들지 않게 하기.
- 옛 gzip 객체 정리: 게시 스크립트의 정리 규칙은 전환 전 gzip 객체를 지우지 않는다(Fable 최종 검사). 이 객체는 되돌리기용이므로
  전환 뒤 1주 보관하고, 운영이 zstd 로 정상 동작함을 확인한 다음 소유자 승인을 받아 수동 삭제한다(R2 사용량 2.86 → 약 3.7 GB, 상한 9 GB).

## 5. 바뀌는 파일

| 파일 | PR | 내용 |
|---|---|---|
| `pyproject.toml`, `requirements.txt` | A | `zstandard` |
| `src/purchase_price/storage/streaming_gzip.py` | A | zstd 풀기·올리기 |
| `src/purchase_price/storage/r2_serving_index.py`, `r2_mfds_identity_index.py` | A | 형식 선택(쓰기: 환경변수, 읽기: 키) |
| `src/purchase_price/ui/memory_diagnostic.py`, `pages/1_대시보드.py`, smoke 스크립트·계약 시험 | A | RUNTIME 줄, 표식 v39 |
| `tests/test_streaming_gzip.py`, 저장소 시험 | A | 아래 검증 |
| `.github/workflows/` 3개 | B | 환경변수 한 줄씩 |
| `docs/performance/UX_V11_PRICE_BASELINE.md` | A·B | 12.5절 |

## 6. 검증

- 단위 시험: zstd 왕복(앞서 받기·한 줄 두 경로) / 깨진 zstd·잘린 zstd·해시 불일치 → `R2IntegrityError`, 목적지 그대로, 임시 파일 없음 /
  키 `.zst` + 메타데이터 `compression=gzip` 같은 불일치 거부 / 환경변수 없으면 gzip 그대로(키·메타데이터·바이트가 지금과 같음) /
  zstd 로 올린 객체를 같은 저장소가 다시 읽음(가짜 S3 클라이언트) / 증분 갱신 흐름: 이전 gzip 을 받아 zstd 로 올림.
- CI: `test`(3.11), `test-production-python`(3.14), `streamlit-cloud-build`(운영과 같은 컨테이너에서 requirements 설치).
- PR A 운영 확인: 배포 표식 v39 + `?_memdiag=1` RUNTIME 줄에 `zstandard=0.25…` → 새 환경·새 프로세스 확인. 검색 정상.
- 전환 확인: ① 세 포인터 키가 `.zst` ② 내 PC 빈 캐시에서 앱 로더로 세 객체를 내려받아 해시 일치(실제 zstd 해제 증명)
  ③ 운영 검색 정상. 주의: 해시가 같은 파일이 이미 디스크에 있는 운영 프로세스는 포인터가 바뀌어도 다시 받지 않는다.
  운영에서의 실제 zstd 내려받기는 다음 재시작(잠든 뒤 깨어남) 또는 새 색인 버전(식약처 제품은 하루 4번) 때 일어나며,
  시작 시 색인 표식의 색인별 `compression=zstd` 로 확인한다.
- 효과 확인: 차가운 표본 3개 이상에서 `warmup_wait` 가운데 값을 기준선 65초(#405 전)와 비교하고, 색인별 `inflate` 를
  12.5절에 적는다. 주의: 2026-12-02 확인 결과 #405 배포 뒤에도 운영은 옛 프로세스(옛 모듈)로 돌고 있어 #405 단독 효과는
  운영에서 따로 잴 수 없다 — PR A 의 의존성 변경으로 재시작된 뒤 #405 와 zstd 효과가 함께 잡힌다.

## 7. 되돌리기

- 전환 되돌리기: 7번 스크립트 `--to gzip` 로 세 포인터를 gzip 으로 돌린다(같은 해시의 gzip 객체가 남아 있으면 다시 올리지 않음).
  수집·재생성에 의존하지 않는다. 앱은 두 형식을 다 읽으므로 어느 순간에도 검색이 끊기지 않는다.
- PR B 되돌리기: 워크플로 환경변수를 지우는 되돌림 PR. 그 뒤 게시는 gzip.
- PR A 되돌리기: PR B 가 되돌려져 포인터가 모두 gzip 인 상태에서만 한다(zstd 포인터가 남은 채 PR A 를 되돌리면 앱이 못 읽음).
- 데이터: 해시가 같은 풀린 파일이라 내용 손실 없음. 이전 gzip 객체는 `previous_key` 로 남는다.

## 8. 배포 순서

1. PR A 머지 → 배포 표식 v39·RUNTIME 줄 확인.
2. PR B 머지 → 세 워크플로 수동 실행 → 포인터·운영 검색 확인.
3. 다음 날 차가운 표본으로 효과 확인.

## 9. Codex 계획 리뷰 반영 (2026-12-02, gpt-6.1-sol, 판정: 계획 수정 필요 → 아래로 수정)

| 지적 | 반영 |
|---|---|
| Track B 워크플로가 패키지를 직접 나열해 `zstandard` 누락 | 3절 6번: 두 작업 설치 목록에 추가(PR A) |
| PR B 머지가 main push 로 바로 게시를 시작할 수 있음 | 전환을 스크립트(8번)로 먼저 하고 PR B 는 그 뒤. 옛 실행의 gzip 게시는 무해함을 9번에 명시 |
| 되돌리기가 수집·재생성 성공에 의존 | 압축만 바꿔 올리는 스크립트(7번)로 전환·되돌리기. 수집 재실행 불필요 |
| 포인터·검색 성공만으로 zstd 해제를 증명 못 함 | 빈 캐시 실제 내려받기·해시 확인, 색인 표식에 `compression`, 같은 해시 파일은 다시 안 받는다는 점과 표본 수 명시 |

## 10. Codex 코드 리뷰 반영 (2026-12-02, gpt-6.1-sol, 판정: 수정 필요 2건)

| 지적 | 판단 |
|---|---|
| 스크립트가 마지막 재조회 직후 게시자가 쓴 새 포인터를 덮을 수 있음 | **일부 반영.** 게시자와 공유 잠금은 범위 밖. 대신 ① 실행 직전 세 워크플로에 진행 중 실행이 없는지 `gh run list` 로 확인 ② 쓰기 직전 재조회(있음) ③ 쓴 뒤 다시 읽어 키 확인 ④ 스크립트 머리말에 위험 명시. 남는 위험: 재조회와 쓰기 사이 수 밀리초에 게시자가 쓰는 경우 |
| 끝 체크섬 4바이트만 잘린 zstd 를 받아들임 | **받지 않음.** 받아들이는 조건은 풀린 파일 전체의 SHA-256 이 포인터 값과 정확히 같을 때뿐이라, 내용이 한 바이트라도 다르면 거부된다. 체크섬 꼬리만 빠진 경우는 내용이 동일해 데이터 위험이 없다. 6절의 "잘린 zstd 거부"는 내용이 잘린 경우를 뜻한다 |

## 11. Fable 최종 검사 반영 (2026-12-02, 판정: ⚠️ 조건부, ❌ 없음)

| 발견 | 반영 |
|---|---|
| `track-b-history-backfill.yml` 설치 목록에 `zstandard` 없음 | 직접 나열 설치 워크플로 8개의 스크립트를 실제로 불러 색인 내려받기 코드를 쓰는 곳을 찾음: 이력 수집, 정답 수집(`track-b-r2-ground-truth-capture.yml`) 두 곳에 추가 |
| 전환 뒤 옛 객체가 남음(Track B 게시 스크립트는 `previous_key` 를 지우지 않음) | 4절: 되돌리기용으로 1주 보관 뒤 승인받아 수동 삭제 |
| 재압축이 `updated_at` 을 바꿔 화면의 갱신 시각이 거짓으로 새로워짐 | `updated_at` 유지, `recompressed_at` 추가 |
| 8번과 PR B 사이 게시가 돌면 포인터가 다시 gzip | 8번 직후 PR B 머지(무해하지만 효과가 늦어짐) |
