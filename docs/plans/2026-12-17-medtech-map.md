# 의료기술 지도 구현 계획 (2026-12-17, 재설계판)

상태: **재설계판, 독립 검토 반영(12장).** 소유자가 승인하면 Run 1을 시작한다.
기준 커밋: `f42e806`. 기획서: https://claude.ai/artifact/DcY7WnSDTetXP13vAyEJGu
작업 크기: **큰 작업**(새 화면, 새 자료). 실행은 `/dev-harness`로 하고 PR 하나에 Run 하나를 쓴다.

## 1. 목표

의료진과 직원이 분야를 누르거나 검색해, 고시에 실린 의료기술을 세 번 안에 한 장으로 본다.

1. 분야를 고른다(심장·혈관, 뇌·신경 등 12개).
2. 기술을 고른다. 쉬운 이름으로 보인다.
3. 한 장으로 본다: 쓰임새, 제품과 허가번호, 제도와 기간, 실시기관, 원문.

## 2. 설계 원칙

- **앱은 저장소 안의 작은 파일만 읽는다.** R2, 식약처 색인, 새 정기 작업, 새 의존성을 쓰지 않는다.
- **고시에 적힌 것만 보여 준다.** 제품 정보는 고시의 제품 줄 원문이다. 식약처 자료와 미리 이어 붙이지 않는다.
- **사람이 확인하지 않은 이름과 분야는 화면에 나가지 않는다.** 확인 전 항목은 고시 기술명 그대로 「분류 전」에 모인다.
- **정확히 읽지 못하면 멈춘다.** 일부만 읽은 결과를 성공으로 내지 않는다.
- **공개와 첫 화면 변경을 나눈다.** 따로 되돌릴 수 있어야 한다.

## 3. 원안에서 바꾼 것

원안은 작업 9개, PR 4번, 작업자 병렬 실행이었다. 다시 설계하면서 아래를 바꿨다.

| 원안 | 재설계 | 이유 |
| --- | --- | --- |
| 식약처 색인에서 허가 정보를 미리 찾아 `permits.json`을 만든다(T6, 워크플로, G3) | **첫 공개에서 뺀다** | 고시 제품 줄에 업체, 제품명, 품목명, 모델, 허가번호, 허가일이 이미 있다(`tests/fixtures/medtech/deferred.txt:2019-2020`). 카드의 단추가 기존 조회 화면에 모델명과 번호를 채워 주면 사용자가 거기서 최신 자료를 조회한다. 미리 잇지 않으므로 잘못 연결될 일이 없다. 워크플로, R2 비밀값, 2GB 색인, 수동 실행 관문이 모두 없어진다 |
| 장비 보유 대수를 지도 검색에 넣는다(T8) | **가격 조사로 가는 링크만 둔다** | 기획서 7장이 「장비 확대」를 공개 뒤 1단계로 적었다. 보유 대수 자료는 R2에서 온다 |
| 홈 맨 위에 지도를 넣고 첫 화면을 홈으로 바꾼다(T8, T9) | **공개(Run 3)와 첫 화면 변경(Run 4, 선택)을 나눈다** | 첫 화면 변경은 운영 점검과 기존 `?q=` 주소가 기대고 있어 가장 위험하다. 지도 주소 `/medtech-map`만으로도 공개할 수 있다 |
| 94건이 모두 `reviewed=true`여야 공개한다 | **확인된 항목만 쉬운 이름과 분야로 보이고, 나머지는 「분류 전」** | 의료진 확인이 늦어져도 공개가 막히지 않는다. 확인 전 이름이 나가지 않는다는 원칙은 그대로다 |
| 거르기 단추 「의료 AI」, 「신의료기술」, 「장비」 | **종류 네 가지로 거른다:** 의료 AI, 디지털 치료·소프트웨어, 시술·치료, 검사 | 94건 모두 신의료기술 제도의 기술이라 「신의료기술」 단추의 뜻을 정할 수 없다 |
| 번호 분류 수정(T3) | **이 일에서 뺀다.** 별도의 작은 PR | 지도가 쓰지 않는다. 가격 조사 화면의 「유형」 표시를 바꾼다(`pages/1_대시보드.py:880` 등 7곳) |
| 모듈 10개, 계약 파일, 작업 지시서 9개, 파일 소유권 표 | **코드 파일 4개**, 이 문서 하나 | 병렬 작업자를 조율하려던 장치다. Run 하나에 구현 작업자가 하나라 필요 없다 |
| 구현 일부를 Codex가 맡는다 | **구현은 Claude, 코드 리뷰는 Codex** | 만든 모델과 검사하는 모델을 나눈다(`ORCHESTRATE.md` 리뷰 호출 예산) |

**첫 공개 범위 밖:** 위 표에서 뺀 것, AI 챗봇, AI 요약, 메일 알림, 허가 AI 전체 목록, 혁신의료기기 API, 신의료기술 별표 1, NECA 누리집 자동 수집, 관리자 입력 화면, 가격 판정 코드 변경, 카드의 「함께 볼 장비」 줄.

## 4. 파일

| 파일 | 내용 | Run |
| --- | --- | --- |
| `src/purchase_price/scripts/build_medtech_notices.py` | PDF를 글자로 바꾸고, 항목으로 나누고, `notices.json`을 쓴다 | 1 |
| `src/purchase_price/services/medtech.py` | 타입, 자료 읽기, 기간 판정, 검색, 집계. 네트워크 없음 | 1 |
| `data/medtech/notices.json` | 만든 자료. 손으로 고치지 않는다 | 1 |
| `data/medtech/curation.csv` | 사람이 적는다: `tech_id,easy_name,areas,kind,reviewed` | 1 |
| `data/medtech/synonyms.csv` | 사람이 적는다: `term,same_as` | 1 |
| `docs/operations/MEDTECH_REFRESH.md` | 매달 고시를 바꾸는 순서. 한 쪽 | 1 |
| `tests/test_medtech_notice_parser.py`, `tests/test_medtech.py` | 시험 | 1 |
| `src/purchase_price/ui/medtech_map.py` | `enabled()`와 지도·목록·카드의 HTML을 만드는 순수 함수 | 2 |
| `pages/23_의료기술_지도.py` | 화면 | 2 |
| `Home.py` | 화면 등록과 메뉴 「탐색」 묶음. 143번째 줄의 「Two groups」 주석도 고친다 | 2 |
| `tests/test_medtech_map_page.py` | 시험 | 2 |

`tests/fixtures/medtech/`(고시 원문 두 개와 `expected.json`)와 `docs/metrics/medtech.md`는 이 문서와 함께 먼저 커밋한다.

## 5. 계약

```python
# services/medtech.py
Track = Literal["innovative_tech", "deferred"]        # 혁신의료기술, 평가유예 신의료기술
PeriodStatus = Literal["active", "ended", "upcoming"]
Kind = Literal["ai", "digital", "procedure", "test"]
MatchedOn = Literal["title", "product", "body"]

TRACK_LABELS = {"innovative_tech": "혁신의료기술", "deferred": "평가유예 신의료기술"}
KIND_LABELS = {"ai": "의료 AI", "digital": "디지털 치료·소프트웨어", "procedure": "시술·치료", "test": "검사"}
AREA_LABELS = {"heart": "심장·혈관", "brain": "뇌·신경", "bone": "근골격·척추", "lung": "폐·호흡기",
               "eye": "눈", "mind": "정신건강", "digestive": "소화기", "breast_women": "유방·여성",
               "kidney_urology": "비뇨·신장", "infection": "감염", "ent": "귀·코·목", "etc": "기타"}

class NoticeParseError(ValueError): ...

@dataclass(frozen=True)
class NoticeProduct:
    raw_text: str        # 고시의 제품 줄. 줄바꿈만 정리한다
    model_name: str      # 번호 괄호 바로 앞, 마지막 쉼표 뒤의 글자. "…, VN-C-12(제허 24-530호, …)" → "VN-C-12". 못 뽑으면 ""
    permit_number: str   # "제허 24-530호", "D 제허 25-9호", "체외 제허 26-91호"

@dataclass(frozen=True)
class NoticeItem:
    tech_id: str         # "inno-11", "defer-58": 고시의 항목 번호
    track: Track
    number: int
    title: str           # 고시의 한글 기술명
    purpose: str
    target: str
    method: str
    start: date
    end: date
    institution: str     # 실시기관 문구 원문
    remarks: str
    products: tuple[NoticeProduct, ...]   # 혁신의료기술은 항상 ()

@dataclass(frozen=True)
class Curation:
    easy_name: str
    areas: tuple[str, ...]   # AREA_LABELS의 키
    kind: Kind

@dataclass(frozen=True)
class TechCard:
    item: NoticeItem
    curation: Curation | None   # None이면 「분류 전」. reviewed가 true가 아닌 줄도 None이다
    notice_no: str
    source_url: str
    data_as_of: date

@dataclass(frozen=True)
class SearchHit:
    card: TechCard
    matched_on: MatchedOn

def load_catalog(data_dir: Path) -> tuple[TechCard, ...]
def load_synonyms(data_dir: Path) -> dict[str, tuple[str, ...]]
def period_status(item: NoticeItem, today: date) -> PeriodStatus
def search(cards, query: str, synonyms) -> tuple[SearchHit, ...]
def area_counts(cards, today: date) -> dict[str, int]
def ending_soon(cards, today: date, *, days: int = 90) -> tuple[TechCard, ...]
def recently_started(cards, today: date, *, limit: int = 5) -> tuple[TechCard, ...]

# scripts/build_medtech_notices.py
def extract_pdf_text(path: Path) -> str
def parse_notice(text: str, *, track: Track) -> tuple[NoticeItem, ...]
```

`notices.json`: `{"notices": [{track, notice_no, effective_date, source_url, source_sha256, data_as_of, items}]}`.
고시번호, 시행일, 원문 주소, 기준일은 PDF에서 읽지 않는다. 혁신의료기술 별표에는 고시번호가 없다. 스크립트의 인자로 받는다: 고시마다 `--pdf --notice-no --effective-date --source-url`, 공통으로 `--data-as-of`.
파일은 모두 UTF-8로 읽고 쓴다. 여러 값은 `|`로 나눈다.

### 자료 규칙

- `curation.csv`에 없거나 `reviewed`가 `true`가 아닌 항목은 「분류 전」이다. 숨기지 않고, 고시 기술명으로 보여 준다.
- `curation.csv`에만 있는 `tech_id`, 없는 분야 코드, 없는 종류, 중복 `tech_id`는 오류다.
- 세 파일 중 하나라도 없으면 오류다. 화면은 오류를 「자료를 읽지 못했습니다」로 보여 주고 0건으로 보여 주지 않는다.
- 허가번호를 비교할 때는 공백과 끝의 「호」를 뺀다. `expected.json`은 `제허24-530`처럼 적혀 있다.
- `synonyms.csv`의 한 줄은 서로 같은 말의 묶음이다. 어느 쪽으로 찾아도 통한다. `AI|인공지능`, `CT|전산화단층촬영|컴퓨터단층촬영`은 반드시 넣는다. 고시 원문에는 「AI」라는 글자가 거의 없다.
- 화면이 자료를 캐시에 넣으면 파일 수정 시각을 열쇠에 넣는다. 매달 바꾼 자료가 옛 값으로 남으면 안 된다.

### 파서가 멈추는 경우

하나라도 해당하면 `NoticeParseError`를 내고 기존 `notices.json`을 그대로 둔다.

- 항목 번호가 빠지거나 순서가 바뀜(`삭제` 항목도 번호는 있다)
- 삭제되지 않은 항목에 시작일이나 종료일이 없거나 종료일이 시작일보다 빠름
- 기술명, 사용목적, 사용대상, 기간, 실시기관이 비어 있음
- 평가유예 항목에서 제품 줄 수와 읽은 번호 수가 다름
- 항목을 하나도 찾지 못함

### 파서가 알아 둘 함정

- 쪽 번호 줄(`- 87 -`)이 문장 가운데 끼어 있다. 먼저 지운다. `defer-58`은 번호가 쪽을 넘어 나뉜다.
- `1. 삭제 <2025. 8. 29.>` 같은 항목은 결과에서 빼되 번호 순서 검사에는 쓴다.
- 평가유예 고시 앞부분의 개정 이력과 본문의 다른 번호를 항목으로 읽지 않는다.
- 기간이 같은 줄에 있기도 하다. 칸 이름이 조금씩 다르다(「사용방법」, 「검사방법」).
- 기술명은 줄이 바뀌어 있다. 「가. 기술명」의 한글명과 제목 줄을 비교해 정하고, 확신할 수 없는 항목은 보고한다.
- 번호 앞말은 `제허, 수허, 제인, 수인, 제신, 수신`이고 앞에 `체외`나 `D`가 붙는다. `defer-44`의 원문 오타 `체외 체신`은 고치지 않는다.
- `extract_pdf_text`는 `pypdfium2`로 쪽마다 `get_textpage().get_text_bounded()`를 읽어 잇고 `\r`을 지운다. 시제품에서 `pdftotext`는 3건의 기간을 놓쳤다.

### 검색 규칙

- 띄어쓰기, 문장부호, 대소문자를 무시한다. `services/matching.py`의 `normalize_text`를 다시 쓴다.
- 검색어와 동의어 중 하나라도 맞으면 찾은 것이다. 빈 검색어는 빈 결과다.
- 검색어를 띄어쓰기로 나눈 낱말 가운데 로마자 3글자 이하(`CT`, `MR`, `AI`)는 통째로 맞을 때만 인정한다. `eye-CT`는 맞고 `JLK-CTP`는 맞지 않는다. `normalize_text`는 `-`를 지워 낱말 경계를 없애므로, 이 비교만은 원문을 로마자·숫자 덩어리로 나눠서 한다.
- 맞은 자리는 `title`(기술명, 쉬운 이름), `product`(제품 줄, 허가번호), `body`(사용목적, 대상, 방법) 순으로 하나만 적는다. 「분류 전」 항목의 쉬운 이름은 검색하지 않는다.
- 결과는 `title`, `product`, `body` 순이다. 같은 자리 안에서는 기간 안인 것을 먼저, 그다음 시작일 최신순이다.
- 기간은 시작일과 종료일 당일을 포함한다. 오늘 날짜는 함수 안에서 읽지 않는다. 화면이 `services/news_radar_budget.py`의 `kst_today()`로 얻어 넘긴다.

숫자의 뜻은 [`docs/metrics/medtech.md`](../metrics/medtech.md)를 따른다.

## 6. Run과 관문

머지는 소유자가 한다. Run은 앞의 PR이 `main`에 들어간 뒤 `origin/main`에서 시작한다.

### Run 1: 자료 기반 (PR 1)

1. 파서와 `build_medtech_notices.py`를 만든다. 시험은 `tests/fixtures/medtech/`를 쓴다.
2. `services/medtech.py`를 만든다.
3. 국가법령정보센터에서 현행 고시 두 개를 받아 `notices.json`을 만든다.
   - 시험용 원문은 `https://www.law.go.kr/LSW/flDownload.do?flSeq=170545507`(혁신의료기술 별표 3)과 `…flSeq=170520357`(평가유예 고시 제2026-210호, 2026-10-08)에서 받았다. 최신판이 아닐 수 있다.
   - 접속이 끊기면 두 번까지만 다시 하고, 안 되면 멈춰 소유자에게 PDF를 요청한다. 우회하지 않는다.
4. `curation.csv` 초안을 쓴다. 모두 `reviewed=false`다. `synonyms.csv`를 쓴다.
   - 쉬운 이름은 25자 안팎이고 무엇을 보고 무엇을 하는지 쓴다. 고시에 없는 효과를 쓰지 않는다. 「검출 보조」를 「진단」으로 바꾸지 않는다.
   - 분야는 글자만 보고 정하지 않는다. 뇌혈관 「폐색」은 폐 질환이 아니다(`inno-22`, `inno-36`).
5. `MEDTECH_REFRESH.md`를 쓴다.

수용 기준:

- AC1. 시험용 원문에서 혁신의료기술 43건, 평가유예 51건을 읽고, 항목마다 시작일, 종료일, 제품 수, 번호가 `expected.json`과 같다. 제품 줄 79개 가운데 모델명을 뽑은 수와 못 뽑은 줄을 보고한다.
- AC2. 「파서가 멈추는 경우」 다섯 가지를 원문을 조금 망가뜨린 글로 시험한다.
- AC3. 7장의 숫자가 시험용 원문에서 모두 나온다.
- AC4. 자료 규칙의 오류 네 가지와 `reviewed=false`가 「분류 전」이 되는 것을 시험한다.
- AC5. 기간 경계(시작일, 종료일, 다음 날), 90일 경계, 짧은 로마자, 동의어(양쪽 방향, 「AI」로 「인공지능」 항목 찾기), 허가번호 검색(`제허24-530`, `제허 24-530호`)을 시험한다.
- AC6. `data/medtech/`의 실제 자료가 `load_catalog`로 오류 없이 읽힌다. 실제 자료의 건수는 시험에 고정하지 않는다. `extract_pdf_text`는 시험 자료가 없으므로(PDF를 커밋하지 않는다) 실제 PDF로 만든 결과와 시험용 원문의 차이를 보고로 대신한다.
- AC7. `bash scripts/smoke.sh`의 마지막 줄이 `SMOKE OK`다.

**G1(소유자):** 최신 고시와 시험용의 차이, 기간·번호 대조표를 보고 PR 1을 머지한다. 이때 `curation.csv`는 모두 `reviewed=false`여도 된다.
이름과 분야 확인은 PR 1을 붙잡지 않는다. 확인자가 승인한 줄을 `reviewed=true`로 바꾸는 일은 자료만 바꾸는 작은 PR로 따로 한다. 여러 번 해도 된다.

### Run 2: 지도와 카드 (PR 2)

스위치 `PRICE_CHECK_MEDTECH_MAP`은 값이 `1`일 때만 켜진다. 꺼져 있으면 메뉴에서 숨기고, 주소로 들어오면 안내 글만 보여 준다. 그래서 화면은 항상 등록한다. 꺼지면 등록하지 않는 주요장비 레이더(`Home.py:132`)와 다르다.

- 화면 주소는 `medtech-map`이다. 메뉴에 「탐색」 묶음을 새로 만들어 맨 위에 둔다.
- 맨 위에 검색창(「AI, 기술, 제품, 업체 이름으로 찾기」), 종류 거르기, 분야 판(고시 기간 중인 기술 수, 많은 순, 「중복 포함」 표시). 종류 거르기는 분류된 항목에만 걸린다. 「전체」가 아니면 「분류 전」 묶음을 숨긴다.
- 기간 상태의 화면 표기는 「고시 기간 중」, 「고시상 종료일 지남 · 현재 상태 확인 필요」, 「시작 전」이다. 「기간 안」은 사용 가능하다는 뜻으로 읽힐 수 있어 쓰지 않는다.
- 분야를 누르면 기술 목록: 이름, 제도 이름, 기간 상태, 제품 수. 「분류 전」 묶음은 분야 판 뒤에 둔다.
- 아래에 「최근 시작된 기술」과 「곧 기간이 끝나는 기술」.
- 검색 결과 아래에 「가격 조사에서 '<검색어>' 찾기」 링크(`./?q=`).
- 주소로 화면을 나눈다: `?area=heart`, `?q=심전도`, `?tech=inno-11`.
- 카드 순서: ① 이름, 분야, 종류, 고시 기술명 원문 ② 사용목적과 사용대상 ③ 제품 줄 원문과 제품마다 「의료기기 화면에서 허가·회수 조회」 단추 ④ 제도와 기간, 기간 상태 ⑤ 실시기관 원문 ⑥ 고시번호, 원문 링크, 자료 기준일.
- 단추는 `MedicalLookupHandoff(model_name=…, permit_numbers=(번호,), source="신의료기술 고시")`를 직접 만들어 `MEDICAL_LOOKUP_HANDOFF_KEY`에 넣고 `st.switch_page`로 `pages/4_의료기기_조회.py`에 간다. 누른 제품 것만 넣는다.
  - `build_medical_lookup_handoff`는 쓰지 않는다. 번호를 받는 인자가 없고 출처를 「식약처 제품정보」로 찍는다(`medical_lookup_handoff.py:66-95`).
  - 의료기기 화면은 번호만으로는 조회하지 않고 모델명이나 품목명이 있어야 한다(`pages/4_의료기기_조회.py:535-538`). 그래서 모델명을 함께 넘긴다. 조회는 사용자가 그 화면에서 단추를 눌러야 시작된다. 카드에서 「확인했다」고 읽히는 말을 쓰지 않는다.
  - 모델명을 못 뽑은 제품은 번호만 넘기고 「모델명을 입력해 조회해 주세요」를 단추 옆에 적는다.
  - 회수 여부를 저장해 보여 주지 않는다.
- 혁신의료기술 카드의 제품 칸: 「고시에 제품명이 없습니다. 해당 여부는 업체에 고시번호를 확인해 주세요」.
- 맨 아래: 자료 기준일, 「고시에 실린 기술 기준이며 국내 전체 목록이 아닙니다」, 「공개 자료를 모은 화면입니다. 성능 비교나 도입 판단 자료가 아닙니다」, 누락 신고 연락처.
- 고시와 자료에서 온 글자는 모두 `theme.esc()`를 거친다. 색과 간격은 `ui/theme.py`를 따르고 새 색을 만들지 않는다. 색만으로 상태를 구분하지 않는다.

수용 기준:

- AC1. 스위치를 끄면 메뉴와 기존 화면이 지금과 같다. 켜면 「탐색」 묶음에 지도가 보인다.
- AC2. 시험용 자료와 기준일 2026-12-17에서 고시 기간 중 64건, 기술명에서 맞은(`matched_on == "title"`) 결과가 「심전도」 8건, 「CT」 10건이다. 본문까지 합친 전체 결과 수는 고정하지 않는다.
- AC3. `?tech=defer-58`은 제품 2개, `?tech=inno-11`은 제품 없음 안내, 없는 번호는 안내 글과 지도로 돌아가는 길을 보여 준다.
- AC4. 찾지 못하면 기준일이 들어간 문구가 나온다. 「미지정」을 쓰지 않는다. 기간이 끝난 항목에 「고시상 종료일 지남 · 현재 상태 확인 필요」가 나온다.
- AC5. 자료 파일이 없거나 깨지면 오류 안내가 나오고 0건으로 보이지 않는다.
- AC6. `?tech=defer-58`의 두 단추가 각각 자기 제품의 모델명과 번호를 넘긴다. 넘긴 값의 출처는 「신의료기술 고시」다.
- AC7. HTML을 만드는 함수에 `<script>`가 든 기술명을 넣어도 그대로 실행되는 글자가 나오지 않는다.
- AC8. 너비 1280px와 390px의 캡처를 `artifacts/medtech-map/`에 남긴다(커밋하지 않는다).
- AC9. `bash scripts/smoke.sh`의 마지막 줄이 `SMOKE OK`다.

**G2(소유자):** 이 PC에서 스위치를 켠 화면(`PRICE_CHECK_MEDTECH_MAP=1`)으로 첫 시연. 「심전도」, 「뇌졸중」, 「CT」가 2초 안에 나오는지 본다.

**최종 검사:** Run 2의 후보가 하네스의 QA와 Codex 리뷰를 통과하면 `harness-reviewer`(model `opus`)를 한 번 띄운다. 이 일의 코드는 거의 Run 1과 Run 2에 있다(`ORCHESTRATE.md`의 큰 작업 순서).

### Run 3: 공개 (PR 3)

**G4(소유자) 뒤에 시작한다:** 5명 시험 결과, `reviewed=true`인 항목 수, 연락처 문구. 고시 기간 중인 항목이 모두 확인된 뒤를 권한다. 확인된 항목이 없으면 분야 판이 모두 0으로 보인다.
5명 시험은 이 PC에서 스위치를 켜고 한다. 운영 앱에서 스위치를 켜면 누구나 볼 수 있으므로 그것이 곧 공개다.

- 스위치의 기본을 켬으로 바꾼다. `PRICE_CHECK_MEDTECH_MAP=0`이면 꺼진다. 다른 스위치와 같은 관례다(`ui/equipment_radar.py:20`).
- `requirements.txt`의 개정 줄을 고쳐 운영 앱이 다시 시작하게 한다. 다시 시작하지 않으면 이미 불러온 옛 모듈이 남아 꺼진 채로 있을 수 있다(`requirements.txt`의 Revision 주석).
- `docs/operations/CURRENT_OPERATIONS.md`에 스위치와 월간 갱신을 한 줄씩 적는다.
- 수용 기준: 기본값, `=0`, 기존 메뉴 시험, `SMOKE OK`. 운영 배포 뒤 확인할 순서를 보고한다.

### Run 4(선택): 첫 화면을 지도로 (PR 4)

공개 뒤 소유자가 따로 정한다. 지금은 설계하지 않고 조건만 적는다.

- `?q=`, `?identity=`, `?exact=`, `?view=`가 붙은 기존 주소는 전처럼 가격 조사를 연다.
- 운영 점검(`scripts/production_browser_smoke.py`, `production_unified_search_smoke.py`)을 약하게 만들지 않고 여는 주소만 바꾼다.
- 기대는 곳: `Home.py:91-93`의 `default=True`, `pages/0_홈.py:178`, `ui/model_links.py:87`.

## 7. 검증 기준

`tests/fixtures/medtech/`의 고시 원문과 `expected.json`을 쓴다. 기준일은 2026-12-17이다. 시험의 숫자는 이 고정 자료에만 건다.

| 항목 | 값 |
| --- | ---: |
| 전체 항목(혁신 43 + 유예 51) | 94 |
| 기간 안 / 종료 | 64 / 30 |
| 본문에 "인공지능"이 있는 기간 안 항목 | 35 |
| 평가유예 제품 줄 / 중복을 뺀 번호 | 79 / 76 |
| 90일 안에 끝나는 항목 | 9 |
| "심전도" 기술명 일치 | 8 |
| "CT" 기술명 일치(동의어 적용) | 10 |

94, 64/30, 79/76, 9는 2026-12-17에 `expected.json`에서 다시 계산해 같았다. 시험을 통과시키려고 숫자를 고치지 않는다.

## 8. 완료 조건 (첫 공개)

- [ ] 실제 자료의 기간과 제품 번호를 원문과 대조해 오류가 0건이다(G1).
- [ ] 화면에 보이는 쉬운 이름과 분야는 모두 사람이 확인한 것이다.
- [ ] R2 설정이 없어도 지도, 검색, 카드가 열린다.
- [ ] 시연 검색어 세 개가 2초 안에 결과를 보여 준다.
- [ ] 너비 390px 화면에서 분야와 카드가 잘리지 않는다.
- [ ] 5명 중 4명이 설명 없이 세 번 안에 원하는 정보를 찾는다.
- [ ] 누락 신고 연락처가 화면에 있다.
- [ ] `bash scripts/smoke.sh`의 마지막 줄이 `SMOKE OK`다.

## 9. 되돌리기

- 화면: `PRICE_CHECK_MEDTECH_MAP=0`.
- 자료: `data/medtech/`를 바꾼 PR만 되돌린다.
- Run 3 PR을 되돌리면 스위치 기본이 다시 꺼짐이 된다.

## 10. 소유자가 정할 것

| 항목 | 언제까지 | 정해지지 않으면 |
| --- | --- | --- |
| 이 재설계의 승인. 특히 3장에서 뺀 것 | Run 1 전 | 시작하지 않는다 |
| 누락 신고 연락처(부서 이름과 대표 주소. 공개 저장소라 사람 이름은 쓰지 않는다) | Run 2 전 | 연락처 줄을 비워 두고 Run 3에서 넣는다 |
| 이름과 분야를 확인할 사람 | G1 | 모두 「분류 전」으로 보인다 |
| 매달 고시를 갱신할 담당자 | Run 3 전 | 자료가 오래된다. 화면에 기준일은 보인다 |
| 5명 시험을 어디서 할 것인가 | G4 | 이 PC에서 한다(Run 3의 가정) |
| 첫 화면을 지도로 바꿀 것인가 | 공개 뒤 | 가격 조사가 첫 화면으로 남는다 |

## 11. 실행 환경 (이 PC)

이 PC(Windows)에서는 `bash scripts/smoke.sh`가 통과하지 못한다. 기준 커밋 `f42e806`에서 2026-12-17에 돌린 결과는 `SMOKE FAIL 4/6`, 전체 시험 2,066개 통과, 7개 실패, 1개 건너뜀이다.

- 실패 7건은 모두 견적서 OCR 시험이다. Linux 전용 `tesseract-bin` 패키지와 DejaVu 글꼴이 없어서 생긴다. 이 일과 관계없다.
- 화면 기동 시험은 전체와 함께 돌 때 한 번 시간 초과가 났고, 따로 돌리면 통과했다(38초).
- `smoke.sh`는 `.venv/bin/python`을 찾는데 Windows 가상환경은 `.venv/Scripts/python.exe`다.

그래서 검사를 둘로 나눈다.

| 어디서 | 명령 | 뜻 |
| --- | --- | --- |
| 이 PC(하네스) | `.venv/Scripts/python.exe E:/temp/harness/run_checks.py` | ruff와 전체 시험에서 위 OCR 7건만 뺀 것. 이전 Run들이 쓰던 스크립트다 |
| PR의 CI(Linux) | `ci.yml` | `smoke.sh`와 같은 단계 전부. **완료 증거는 이쪽이다** |

수용 기준의 「`SMOKE OK`」는 「이 PC의 검사 통과 + PR의 CI 통과」로 읽는다. 가상환경은 Python 3.11로 만든다(`uv venv --python 3.11 .venv`, `uv pip install -e ".[dev]"`). 이 PC의 기본 `python`은 3.14.2다.

## 12. 독립 검토 (2026-12-17, Opus, 새 맥락)

판정은 「수정 필요, 반드시 고칠 것 2건」이었고 둘 다 반영했다. 7장의 숫자는 검토자가 시험용 원문에서 다시 계산해 모두 같았다.

| 지적 | 반영 |
| --- | --- |
| 「허가·회수 확인」 단추가 번호만 넘기면 의료기기 화면은 아무것도 조회하지 않는다. 기존 함수는 출처를 「식약처 제품정보」로 찍는다 | 모델명을 제품 줄에서 뽑아 함께 넘긴다. 넘김 값을 직접 만들고 출처를 「신의료기술 고시」로 적는다. 단추 이름을 바꿨다(5장, Run 2) |
| 검색창이 「AI」로 찾으라고 하는데 고시에는 「인공지능」이라고 적혀 있다 | 동의어 묶음에 `AI\|인공지능`을 필수로 넣고 시험한다(5장, Run 1 AC5) |
| `normalize_text`가 `-`를 지워 짧은 로마자 규칙과 함께 지킬 수 없다 | 그 비교만 원문을 낱말로 나눠서 한다(5장) |
| 「CT 10건」은 기술명에서 맞은 것만 센 수다 | Run 2 AC2에 적었다 |
| 번호 표기가 계약과 `expected.json`에서 다르다 | 비교 규칙을 적었다(5장) |
| 혁신의료기술 별표에 고시번호와 시행일이 없다 | 스크립트 인자로 받는다(5장) |
| 5명 시험을 운영 앱에서 하면 그것이 공개다 | 이 PC에서 한다(Run 3, 10장) |
| 배포 뒤 옛 모듈과 옛 자료가 남을 수 있다 | 캐시 열쇠와 재시작을 적었다(5장, Run 3) |
| 확인된 항목이 없으면 공개한 지도가 비어 보인다 | G4에 권고를 적었다. 종류 거르기와 「분류 전」의 관계를 정했다(Run 2) |
| 이름 확인이 PR 1을 붙잡는다 | 자료만 바꾸는 PR로 나눴다(G1) |
| Opus 최종 검사가 빠졌다 | Run 2 뒤에 한 번 넣었다 |
| 스위치 관례와 다르다 | Run 2는 `1`일 때만 켜짐, Run 3에서 관례대로 바꾼다 |
| `DESIGN_DECISIONS.md:63`은 지난 PR 순서 기록이다 | 파일 목록에서 빼고 `Home.py:143` 주석을 고친다 |
| 「기간 안」이 사용 가능으로 읽힌다 | 화면 표기를 「고시 기간 중」으로 바꿨다 |

**남긴 것:** Streamlit Cloud의 비밀값이 환경변수로 들어가는지는 확인하지 않았다(미검증). Run 3 전에 확인한다. 기술 이름으로 가격 조사 링크를 누르면 찾지 못함이 나올 수 있다(추정). G2 시연에서 본다.
