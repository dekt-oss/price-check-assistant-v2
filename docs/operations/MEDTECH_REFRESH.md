# 신의료기술 고시 자료 갱신 (매달 한 번)

고시가 바뀌면 `data/medtech/notices.json` 을 다시 만든다. 손으로 고치지 않는다. 이 일은 사람이 이 PC에서 한다. 자동으로 돌리지 않는다.
자료와 규칙의 뜻은 [계획서](../plans/2026-12-17-medtech-map.md) 5장과 [지표 계약](../metrics/medtech.md)을 따른다.

## 순서

1. **PDF 두 개를 받는다.** 국가법령정보센터(law.go.kr)에서 현행 고시의 별표 PDF를 받는다. 접속이 안 되면 두 번까지만 다시 하고, 안 되면 멈춘다. 우회하지 않는다. PDF는 커밋하지 않는다.
   - 「평가 유예 신의료기술 고시」의 「[별표] 평가 유예 신의료기술」
   - 「신의료기술의 안전성·유효성 평가결과 고시」의 「[별표 3] 혁신의료기술」
   - 규칙 이름으로 열면 최신 시행본이 나온다. 맨 위의 `[보건복지부고시 제○○○○-○○○호]`가 고시번호, `시행`이 시행일이다. 별표 PDF에는 둘 다 없다.
2. **스크립트를 돌린다.** 고시번호와 시행일은 1번 화면에서 보고 직접 넣는다. `--data-as-of` 는 오늘 날짜다.
   ```
   .venv/Scripts/python.exe -m purchase_price.scripts.build_medtech_notices --data-as-of 2026-12-17 ^
     --track innovative_tech --pdf <혁신의료기술.pdf> --notice-no 제2026-256호 --effective-date 2026-12-14 --source-url <원문 주소> ^
     --track deferred --pdf <평가유예.pdf> --notice-no 제2026-257호 --effective-date 2026-12-14 --source-url <원문 주소>
   ```
   파서가 정확히 읽지 못하면 이유를 출력하고 멈춘다. 이때 기존 `notices.json` 은 그대로다. 멈춤 메시지에 나온 항목(예: `defer-7`)을 원문에서 직접 확인한다(번호 줄이 빠졌는지, 날짜·허가번호가 이상한지). 원인을 확인하기 전에는 파서를 고쳐 억지로 통과시키지 않는다.
3. **출력을 읽는다.** 새 항목, 삭제된 항목, 기간이 바뀐 항목이 나온다. 고시 원문과 한 번 대조한다. 「눈으로 확인할 기술명」이 나오면 그 항목의 기술명 줄바꿈과 띄어쓰기를 원문에서 본다. 머리말이 있는 PDF라면 `--notice-no` 와 머리말의 번호가 다를 때 경고도 나온다.
4. **`curation.csv` 를 맞춘다. 빠뜨릴 수 없다.** 스크립트가 알려 준 두 줄을 처리한다.
   - 「curation 에만 있는 tech_id」: `curation.csv` 에서 그 줄을 지운다. 지우지 않으면 시험이 실패한다. 고시가 삭제한 항목이다.
   - 「curation 에 없는 새 tech_id」: 줄을 더한다. 쉬운 이름·분야·종류를 초안으로 적고 `reviewed` 는 `false` 로 둔다. 줄이 없어도 화면은 열리고, 그 항목은 표의 「기술」 칸에 고시 기술명(notices.json 의 제목) 그대로 보인다. 쉬운 이름이 없을 뿐 빠지지 않는다.
   - 이름과 분야를 확인한 사람이 승인한 줄만 `reviewed` 를 `true` 로 바꾼다. 고시에 없는 효과를 쓰지 않는다. 「검출 보조」를 「진단」으로 바꾸지 않는다.
5. **업체·제품 이름을 채운다(`makers.csv`).** 새 고시의 허가번호를 식약처 공개 자료로 조회한다. 허가번호 수만큼(약 70번) 순서대로 읽기만 하고 돈은 들지 않는다. 서비스키는 `.env` 의 `DATA_GO_KR_SERVICE_KEY`(없으면 다른 식약처 키)를 쓰고 출력하지 않는다.
   ```
   .venv/Scripts/python.exe -m purchase_price.scripts.build_medtech_makers
   ```
   끝에 「채운 허가번호 n / 전체 m」과 못 채운 이유가 나온다. 못 채운 줄은 빈 칸으로 남고 화면은 고시 글의 업체나 「확인 안 됨」을 보인다. 연속 3번 실패하면 멈추고 `makers.csv` 는 바뀌지 않는다. 봇 차단 같은 오류가 계속되면 우회하지 말고 멈춘다. 다 돌린 뒤 `tests/test_medtech_makers.py` 의 채운 수/못 채운 수(`(53, 20)`)를 새 결과로 고친다. 이 시험은 `makers.csv` 가 바뀌면 일부러 실패하도록 숫자를 고정해 둔 것이므로, 숫자 수정은 `data/medtech/` 를 바꾸는 같은 PR 에 함께 담는다(7번).
6. **시험을 돌린다.** `.venv/Scripts/python.exe -m pytest tests/test_medtech.py tests/test_medtech_notice_parser.py tests/test_medtech_makers.py tests/test_medtech_map_page.py`. 실제 자료가 규칙대로 읽히는지(`curation.csv` 의 없는 tech_id, 분야, 종류, 중복, `makers.csv` 가 고시의 허가번호를 모두 담는지)를 함께 본다.
7. **PR 하나로 올린다.** `data/medtech/` 의 바뀐 파일과, 그 때문에 바뀌는 실제 자료 기대값을 같은 PR 에 담는다. 기대값은 `tests/test_medtech_makers.py` 의 고정 숫자(채운 수/못 채운 수)와 `tests/test_medtech_map_page.py` 의 실제 자료 시험(업체 「확인 안 됨」 줄 수 `== 0` 과 기술 번호 `defer-44`·`defer-45`·`defer-60` 의 업체 칸)이다. 「같은 회사는 한 번만 센다」 규칙은 실제 자료가 아니라 고정 입력으로 확인하므로(`test_same_company_written_two_ways_counts_once`) 갱신 때 건드리지 않는다. 화면의 자료 기준일은 `notices.json` 의 `data_as_of` 다. 머지는 소유자가 한다.

## 알아 둘 것

- `synonyms.csv` 는 한 줄이 서로 같은 말의 묶음이다(`term`, 같은 말은 `|` 로). 고시 원문에는 「AI」라는 글자가 거의 없어 `AI|인공지능` 줄을 지우지 않는다.
- 기술명은 고시의 「○ 한글명」을 쓴다. 제목 줄과 다르면 스크립트가 알려 준다.
- 모델명은 확실할 때만 채운다. 못 뽑은 제품 줄은 비어 있고, 상세 화면이 「모델명을 입력해 조회해 주세요」를 보여 준다.
- `makers.csv` 는 스크립트가 만든다. 손으로 고치지 않는다. 식약처 제품정보에 없는 허가번호(D·체외 번호 대부분)는 빈 칸이 정상이다.
