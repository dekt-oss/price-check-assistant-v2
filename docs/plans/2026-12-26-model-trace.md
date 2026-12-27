# 모델 추적 화면 (2026-12-26 소유자 승인)

모델을 검색하면 그 모델의 공공 거래, 1대 가격, 공고·규격서, 참여업체와 투찰금액, 낙찰업체를 한 화면에서 본다.

## 자료: R2 스냅샷 `model-trace-current` (schema `model-trace-sqlite-v1`, prefix `derived/v1/model-trace`)

- `meta(key,value)`: schema, data_as_of, rows, bidder_notices
- `trades(id, basis, model, model_key, maker, item, item_code, kind, date, institution, contract_no, notice_no, title, quantity, unit, unit_price, price_note, total_amount, supplier, contract_type, key_specs)`
  - basis: `named`(계약서에 모델이 적힘) / `estimated`(규격서로 계열을 추정, model 은 계열 이름)
  - unit_price: 1대 가격. 확인하지 못했으면 NULL 이고 price_note 에 이유. kind: 의료장비·의료비품·소모품 또는 NULL
  - key_specs: 규격서 핵심 문구 JSON 목록 또는 NULL. notice_no: 공고와 이어지지 않은 계약은 NULL
- `notices(notice_no, title, posted, url, spec_urls(JSON 목록), budget, award_amount, winner, participants, award_date)`
- `bidders(notice_no, rank, company, amount, rate, remark, lot)`: rank NULL = 탈락(remark 에 이유, 예: 낙찰하한선 미달)
- `spec_docs(notice_no, seq, name, status, chars, url, text)`(2026-12-27 추가, 없는 옛 자료도 읽힘): 이어진 공고의 규격서 파일 글(zlib BLOB, 한 파일 20만 자까지). 통합 장부에서 뽑는다 — `2026-12-27-unified-ledger.md`

model_key = 소문자로 바꾸고 `[^0-9a-z가-힣]` 를 지운 값. 한 번 만든 자료이며 자동 갱신은 아직 없다.

## 만들 것

1. `src/purchase_price/services/model_trace.py` (Streamlit 없음, 읽기 전용 SQLite, award_history.py 방식)
   - `download_current(settings, cache_dir)`: `radar.download_current` 재사용
   - `find_models(path, query)`: named 모델 중 model_key 가 검색어 키를 포함하는 것. 정확히 같은 것 먼저, 그다음 거래 많은 순, 최대 50개. 항목: model_key, model, maker, item, item_code, kind, trades, priced. 묶음 기준은 (item_code, model_key). 검색어 키가 2자 미만이면 빈 목록
   - `find_series(path, query)`: estimated 거래. 계열 키가 검색어 키에 들어 있거나 그 반대. 계열 키가 3자 미만이면 정확히 같을 때만
   - `trades(path, item_code, model_key)`: named 거래, 최신순, notices 를 붙임
   - `detail(path, notice_no)`: 공고 1건과 참여업체(순위 순, 탈락은 뒤에 금액 순)
   - `price_summary(trades)`: unit_price 가 있는 거래만, 계약번호마다 첫 1건. count, low, median, high. **3건 이상일 때만 low/median/high 를 채우고** 1~2건이면 None
   - `top_winners(trades, n=5)`: 공고가 이어진 거래의 낙찰업체. 같은 공고는 한 번만 셈. (업체, 건수)
2. `src/purchase_price/ui/model_trace.py`: 표 만들기와 그리기. 숫자 열은 `ui/number_columns.py`. 외부에서 온 글자를 `unsafe_allow_html` 로 넣지 않는다. 링크는 http/https 만
3. `pages/24_모델_추적.py`: `hydrate_streamlit_runtime_secrets()` 를 부르고 자료를 `st.cache_data(ttl=3600)` 로 읽음
   - 검색칸 → 모델이 여럿이면 selectbox(거래 건수 표시) → 요약(거래 건수, 1대 가격이 확인된 계약 수, 최저·가운데·최고, 자주 낙찰받은 업체) → 거래 표(행 선택 가능) → 고른 거래의 상세(공고 링크, 규격서 링크, 규격 핵심, 참여업체 표)
   - 1~2건이면 가격 범위 대신 "참고 계약 N건"이라 쓰고 표에서만 가격을 보여 준다
   - estimated 는 아래 별도 표 "규격서로 추정한 같은 계열 거래"에 "추정" 표시로만. 가격 요약에 섞지 않는다. 고르면 같은 상세를 보여 준다
   - 참여업체가 없으면 "나라장터에서 입찰 기록을 찾지 못했습니다(수의계약이거나 자체 시스템 입찰일 수 있음)"
   - 자료가 없거나 못 읽으면 안내 한 줄, 앱은 멈추지 않음. `?model=` 주소로 바로 열림
4. `Home.py`: `st.Page("pages/24_모델_추적.py", title="모델 추적", icon="🧾", url_path="model-trace")` 를 등록하고 사이드바의 가격 조사 가까이에 넣음. 기존 메뉴 시험이 깨지면 맞춘다
5. `docs/metrics/price.md`: 9절에 위 가격 정의(계약당 1건, 3건 이상, 추정 분리, 견적 판정에 안 씀)를 추가
6. `tests/test_model_trace.py`: 임시 SQLite 로 서비스 전부와, AppTest 로 화면(여러 모델, 1~2건, 참여업체 없음, 자료 없음)

기존 화면의 가격 계산은 바꾸지 않는다. 의존성을 더하지 않는다.
