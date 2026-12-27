# 통합 장부 (하나의 SQLite) — 2026-12-27 소유자 요청

규격서는 소유자 PC 에 받아 두지만, 그것을 읽어 거래·공고·참여업체와 **하나의 DB** 로 관리한다. 앱 자료(`model-trace-sqlite-v1`)는
이 통합 DB 에서만 뽑는다. 원본 규격서 파일은 PC 에 남고 DB 에는 상대 경로만 적는다.

## 만드는 명령 (저장소 안, 다시 돌릴 수 있음)

```
python -m purchase_price.scripts.build_unified_ledger \
  --specs-dir <bidders.jsonl · extract_log*.jsonl · text/ · kinds/final.txt 가 있는 폴더> \
  --work-dir <final_lines.json · freelink.json · fam_in.json 이 있는 폴더> \
  --award-history <award-history.sqlite> \
  --output <통합 DB> --app-output <앱 자료>
```

- 기본은 로컬 파일만 만들고 네트워크를 쓰지 않는다. 데이터는 저장소에 넣지 않고, 경로는 모두 인자다.
- 임시 이름(`*.building`)으로 만들어 점검을 통과한 뒤에만 바꿔치기한다. 점검이 깨지면 종료 코드 1, 기존 결과 파일은 그대로다.
- 점검(실패): `integrity_check`, 입력에서 거르기·합치기·중복 제거를 거친 기대 줄 수 = 저장 줄 수(거래·공고·참여업체·규격서 파일·추정 자료),
  규격서 글을 같은 가림 함수로 다시 훑어 남은 것 0, 앱 자료의 거래·공고·참여업체·규격서 줄 수가 통합 DB 에서 뽑아야 할 수와 같음,
  추출 기록·`bidders.jsonl` 의 **중간** 줄이 깨졌거나 이름 없는 첨부가 있음(파일의 마지막 줄만 덜 쓰인 것으로 보고 건너뛰며 meta 에 센다).
- 출력·임시(`*.building`)·되돌림(`*.previous`) 경로가 입력 파일이나 규격서 글 폴더 안과 겹치면 시작 전에 거절한다. 두 결과 파일을 바꾸다 두 번째가 실패하면 첫 번째를 되돌려 둘이 늘 짝이 맞는다.
- 점검(실패 아님, 숫자만 남김): 공고번호가 notices 에 없는 고아(거래·참여업체·규격서·추정 자료), 공고와 이어지지 않은 거래,
  건너뛴 줄(거래 거르기·덜 쓰인 마지막 줄·겹친 이름), `pii_suspects`(가림 규칙보다 느슨한 전화·이메일·주민번호 모양의 남은 수. 표의 숫자도 걸린다).
  모두 통합 DB 의 `meta` 와 명령 출력에 있다.
- `meta.app_bidder_notices`(= 앱 자료 `bidder_notices`) = 거래와 이어진 공고 중 `bidders.jsonl` 에 줄이 있던 공고 수(빈 목록 줄도 센다).

## 올리는 명령 (사람이 직접, 기본은 안 올림)

- `--publish-ledger`: 통합 DB 를 R2 `derived/v1/unified-ledger`, 포인터 `unified-ledger-current`.
- `--publish-app`: 앱 자료를 `model_trace.PREFIX` / `STATE_NAME`(`derived/v1/model-trace`, `model-trace-current`).
- 기존 `R2ServingIndexStore` 와 `collect_equipment_radar.publish`(내용 주소 지정 업로드 후 포인터만 바꾸고 이전 포인터를 남김)를 그대로 쓴다.
  자동 삭제는 없다. 옛 자료는 사람이 지운다.

## 통합 DB `unified-ledger-sqlite-v1`

| 표 | 내용 |
|---|---|
| `meta(key,value)` | schema, data_as_of, 표마다 건수, `spec_readings_note='AI 추정'`, 점검 숫자 |
| `trades` | 옛 `build5.py` 와 같은 열·규칙·순서(모델이 계약서에 적힌 named 거래만). `key_specs` 는 NULL |
| `notices(notice_no PK, title, institution, item, item_code, posted, url, spec_urls, budget, award_amount, winner, participants, award_date)` | award-history 의 공고 전부(bid 와 award 를 공고번호로 합침, bid 우선) |
| `bidders(notice_no, rank, company, amount, rate, remark, lot)` | bidders.jsonl 의 공고 전부, 마지막 재입찰 회차만. 사업자번호는 없음. 같은 공고가 두 번이면 뒤 줄 |
| `spec_docs(id PK, notice_no, seq, name, ext, role, status, chars, url, local_path, text BLOB)` | 추출 기록의 첨부 파일마다 한 줄 |
| `spec_readings(notice_no, contract_no, item, maker, series, key_specs, evidence)` | AI 가 전에 읽은 추정 자료. 화면에는 쓰지 않는다 |

색인: `trades.model_key`, `trades.notice_no`, `bidders.notice_no`, `spec_docs.notice_no`(데이터를 넣은 뒤 만든다).

`spec_docs` 규칙
- 같은 공고가 여러 기록 파일·줄에 있으면 수정시각이 늦은 파일, 같은 파일이면 뒤 줄이 이긴다. 못 읽는(덜 쓰인) 줄은 건너뛰고 센다.
- `seq` = 이름 앞 숫자(0부터, `spec_urls[seq]` 와 맞는다), `url` = 그 공고의 `spec_urls[seq]`, `local_path` = `<공고번호>/<바깥 파일 이름>`(zip 안 파일은 `::` 앞까지).
- `role`: `규격서`(규격·사양·시방·내역·제원) → `공고·계약서류`(공고·계약·입찰·청렴·서약·유의) → `기타`. zip 안 파일은 `::` 뒤 이름을 먼저 본다.
- `status`: 기록값을 `ok/empty/unsupported/error`(`err …` 는 모두 error)로 줄인다. 글을 가질 수 있는 기록은 `chars>0` 인 `ok` 뿐이다
  (`chars` 0 인 `ok` 는 `empty`, 글 파일을 찾지 않는다). 글이 있어야 할 파일의 글 파일이 없으면 `missing`.
  같은 공고에서 안전한 이름이 겹치면(대소문자 무시, Windows 방식) 마지막으로 쓴 파일만 글을 갖고 앞 파일은 `missing` — 남의 글을 붙이지 않는다.
- `text` = 가린 글의 UTF-8 zlib. 글이 없으면 NULL. `chars` 는 저장한 글의 글자 수(없으면 기록값).

## 개인정보 가림

규격서 글을 저장하기 전에 `[가림]` 으로 바꾼다. 번호·이름은 한 줄 안에서만 본다.
- 휴대전화, 지역번호 전화(붙임표·점·`)`·전각 붙임표, `(02)`·`(031 250-0000)`·`(054)-750-0000`, 지역번호 뒤 빈칸 + 국번 뒤 붙임표/점), 이메일,
  주민등록번호(월·일이 맞고 뒤 첫 자리 1~8).
- 전화 표시(TEL·FAX·T·F)에 바로 붙은 번호(`FAX032-000-0000`)는 앞이 영문이어도 가린다. 그 밖의 영숫자·붙임표에 이어진 숫자(부품번호 `1588-2048-300`, `02-1055`)와 `*` 로 가려진 번호는 그대로 둔다.
- 표의 숫자와 구별이 안 되는 것은 **앞 20자 안(같은 줄)에 전화 표시**(전화·연락처·문의·팩스·TEL·FAX·T.·F.·☎·☏·℡·✆)가 있을 때만 가린다:
  빈칸으로만 나뉜 지역번호(`02 000 0000`), 붙여 쓴 지역번호(`0212345678`). 880 으로 시작하는 붙은 13자리는 앞 20자 안에 `주민`·`생년`·`등록번호` 가 있을 때만 가린다(없으면 바코드).
- 이름: `담당자·담당관·담당·책임자·문의자·문의처·문의·성명·작성자` 뒤 쌍점 다음의 이름 2~4글자(띄어 쓴 `홍 길 동` 포함, 팀·과·부 같은 조직 이름과 직함은 그대로),
  그리고 가린 전화 바로 앞의 흔한 성씨로 시작하는 한글 3글자 이름(사이에 직함·빈칸·여는 괄호·전화 표시만 있을 때. `회계과(☎…)` 같은 조직은 그대로).
- 더 바뀌지 않을 때까지 되풀이한다(`055-000-0000,054-000-0000` 처럼 첫 번호를 가린 뒤에야 둘째가 걸리는 경우). 시간을 아끼려고 표시 낱말(`@`·전화 표시·`[가림]`)이 있는 줄만 훑는 규칙이 많다.
- 만든 뒤 같은 함수로 통합 DB 의 글을 다시 훑어 남은 것이 0 인지 점검하고(실패 사유), 더 느슨한 모양으로 의심되는 수는 `pii_suspects` 로 남긴다(실패 아님).

## 앱 자료 `model-trace-sqlite-v1`

`meta/trades/notices/bidders` 열과 `meta` 의 `rows`·`bidder_notices` 뜻은 지금과 같다(운영 중인 옛 앱이 그대로 읽는다). 거래와 이어진 공고만 담는다.
새 표 `spec_docs(notice_no, seq, name, status, chars, url, text)` 하나만 더한다: 이어진 공고의 `role='규격서'` 파일만, 한 파일 글은 20만 자까지(자르면 끝에 안내 문구),
`notice_no` 색인. 화면은 `render_detail` 의 "규격서 내용 보기"(기본 꺼짐)로 파일별 글을 `st.text` 로 보여 준다(HTML 아님). 글을 못 읽은 파일은 이유를 한 줄로,
규격서가 없거나 `spec_docs` 표가 없는 옛 자료에서는 아무것도 더 보이지 않는다.

## 한계

- 쌍점 없는 표 칸의 이름, `담당자(홍길동)` 표기, 전화 표시 없이 빈칸으로만 나뉜(또는 붙여 쓴) 지역번호, 앞에 `주민`·`생년`·`등록번호` 가 없는 880 으로 시작하는 붙은 13자리는 가리지 못한다.
  가린 전화 바로 앞이 아닌 곳의 이름도 못 가린다. 담당자 뒤 쌍점 다음의 일반 낱말(2~4글자)은 이름으로 보고 가릴 수 있다. 남은 의심은 `pii_suspects` 숫자로만 본다.
- 앱 자료의 `bidder_notices` 는 거래와 이어진 공고 중 `bidders.jsonl` 에 줄이 있던 공고 수다(옛 `build5.py` 와 같은 뜻).
- 자동 갱신·전문 검색 화면은 없다. 거래 규칙은 `build5.py` 와 같으므로 규칙이 바뀌면 이 명령을 고친다.
