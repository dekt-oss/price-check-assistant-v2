# ruff: noqa: E402  (imports follow the stale-module refresh below)
from __future__ import annotations

import importlib
import os
import sys

import streamlit as st

# 재시작 없이 배포되면 이 프로세스에 옛 화면 모듈 사본이 남는다(화면 파일만 새것). C안 개편(2026-12)은 공통 모양(theme)과
# 그것을 쓰는 화면 모듈을 함께 바꿨다. 모든 화면이 이 파일을 먼저 거치므로, 옛 theme 이 보이면 이미 읽어 둔 것들을
# 의존 순서대로 여기서 한 번 다시 읽는다. 어느 화면으로 곧바로 들어와도 새 부품(답 칸 등)과 새 CSS 를 쓴다.
_PRICE_RULE_MODULES = (
    # 2027-01-01: 폐업·휴업 딱지(서비스 -> 화면, 쓰이는 모듈 -> 쓰는 모듈).
    ("purchase_price.services.supplier_contact", "CLOSED_BADGE_V2"),
    ("purchase_price.ui.supplier_contact", "CLOSED_BADGE_V2"),
    ("purchase_price.ui.result_board", "CLOSED_BADGE_V2"),
    ("purchase_price.ui.category_market", "CLOSED_BADGE_V2"),
    ("purchase_price.ui.trade_ledger", "CLOSED_BADGE_V2"),
    ("purchase_price.services.price_entry_check", "MACHINE_UNITS_V1"),
    ("purchase_price.services.category_market", "MACHINE_UNITS_V1"),
    ("purchase_price.services.price_metrics", "MACHINE_UNITS_V1"),
    ("purchase_price.ui.result_summary", "MACHINE_UNITS_V1"),
    ("purchase_price.ui.result_board", "MACHINE_UNITS_V1"),
    ("purchase_price.ui.result_layout", "MACHINE_UNITS_V1"),
    ("purchase_price.ui.quote_review_layout", "MACHINE_UNITS_V1"),
    ("purchase_price.ui.quote_item_intelligence", "MACHINE_UNITS_V1"),
    ("purchase_price.services.market_survey_export", "MACHINE_UNITS_V1"),
    ("purchase_price.services.model_trace", "MACHINE_UNITS_V1"),
    ("purchase_price.ui.model_trace", "MACHINE_UNITS_V1"),
    ("purchase_price.services.track_b_db_quote_comparison", "ONE_PRODUCT_V1"),
    ("purchase_price.services.track_b_live_gap_fill", "ONE_PRODUCT_V1"),
    ("purchase_price.services.track_b_quote_with_live", "ONE_PRODUCT_V1"),
)
for _name, _marker in _PRICE_RULE_MODULES:
    _stale = sys.modules.get(_name)
    if _stale is not None and not hasattr(_stale, _marker):
        try:
            importlib.invalidate_caches()
            importlib.reload(_stale)
        except Exception:
            pass

_C_DESIGN_MODULES = (
    "theme",
    "table_actions",
    "model_links",
    "result_summary",
    "price_trend",
    "quote_review_steps",
    "workspace_header",
    "benchmark_charts",
    "equipment_radar",
    "bed_compare_view",
    "medtech_notices_view",
    "product_identity",
    "award_history",
    "category_market",
    "quote_review_layout",
    "result_layout",
    "result_board", "trade_ledger", "news_board", "recent_reviews",
    "quote_item_intelligence",
    "quote_review_summary",
    "device_page",
    "quote_market_research",
)
_stale_theme = sys.modules.get("purchase_price.ui.theme")
if _stale_theme is not None and not all(
    hasattr(_stale_theme, marker) for marker in ("THEME_FILTER_BAR_V1", "THEME_REFERENCE_V1", "ONE_MARKET_PRICE_V1", "PRICE_BINS_V5", "TRADE_LEDGER_V5", "THEME_LOADING_V2")
):
    for _name in _C_DESIGN_MODULES:
        _stale = sys.modules.get(f"purchase_price.ui.{_name}")
        if _stale is not None:
            try:
                importlib.invalidate_caches()
                importlib.reload(_stale)
            except Exception:  # noqa: BLE001 - 다시 읽기에 실패해도 메뉴는 뜬다
                pass

from purchase_price.config import Settings
from purchase_price.ui import medtech_map
from purchase_price.ui.equipment_radar import enabled as radar_enabled
from purchase_price.ui.runtime_secrets import hydrate_streamlit_runtime_secrets
from purchase_price.ui.theme import (
    apply_app_theme,
    sidebar_brand_html,
    sidebar_group_html,
)

hydrate_streamlit_runtime_secrets()


def _start_index_prefetch() -> None:
    # Download the search indexes now, not during the first search after a restart.
    try:
        from purchase_price.services.index_prefetch import start_index_prefetch

        start_index_prefetch()
    except Exception:
        pass


_start_index_prefetch()


def _truthy(value: object) -> bool:
    return str(value or "").strip().casefold() in {"1", "true", "yes", "y", "on"}


def _admin_mode() -> bool:
    value: object = os.getenv("ADMIN_MODE", "")
    try:
        secret_value = st.secrets.get("ADMIN_MODE")
    except (FileNotFoundError, KeyError):
        secret_value = None
    if secret_value is not None:
        value = secret_value
    return _truthy(value)


def medtech_enabled() -> bool:
    # A process started before the default-on change keeps the old module (on only for "1"); the page
    # file updates, its imports do not. Home.py runs before every page, so one reload here covers all.
    markers = ("MEDTECH_MAP_DEFAULT_ON_V1", "MEDTECH_MAP_HIRA_REPORT_SLOT_V1")
    if not all(hasattr(medtech_map, marker) for marker in markers):
        import importlib

        try:
            importlib.invalidate_caches()
            importlib.reload(medtech_map)
        except Exception:  # noqa: BLE001 - the menu never breaks the app
            pass
    return medtech_map.enabled()


def _render_r2_runtime_diagnostic() -> None:
    if str(st.query_params.get("_r2diag", "")).strip() != "1":
        return
    from purchase_price.ui.r2_runtime_diagnostic import diagnose_track_b_r2_runtime

    diagnostic = diagnose_track_b_r2_runtime()
    detail = f" missing={diagnostic.detail}" if diagnostic.detail else ""
    st.caption(f"R2_RUNTIME_DIAGNOSTIC code={diagnostic.code}{detail}")


def _render_memory_diagnostic() -> None:
    if str(st.query_params.get("_memdiag", "")).strip() != "1":
        return
    import importlib

    from purchase_price.ui import memory_diagnostic

    # A process started before review E-01 keeps the copy without the RUNTIME line.
    if not hasattr(memory_diagnostic, "RUNTIME_LINE_V1"):
        try:
            importlib.invalidate_caches()
            memory_diagnostic = importlib.reload(memory_diagnostic)
        except Exception:  # noqa: BLE001 - diagnostics never break the page
            pass
    st.caption(memory_diagnostic.format_snapshot(memory_diagnostic.take_snapshot()))
    if hasattr(memory_diagnostic, "runtime_line"):
        st.caption(memory_diagnostic.runtime_line())


def _render_runtime_readiness_notice() -> None:
    if Settings().r2_configured:
        return
    st.warning(
        "나라장터 거래가격 인덱스 연결 설정이 없어 현재 거래가격 DB를 사용할 수 없습니다. "
        "공개 Research 결과는 계속 확인할 수 있지만, 거래가격 기반 비교·건수·가격범위는 운영 설정 복구 전까지 제한됩니다."
    )


_render_r2_runtime_diagnostic()
_render_memory_diagnostic()
_render_runtime_readiness_notice()

# The sidebar lists only what the purchasing team uses. Every other page stays registered so
# links (st.page_link / st.switch_page) and the production smoke URLs keep working.
price_page = st.Page("pages/1_대시보드.py", title="가격 조사", default=True)
model_trace_page = st.Page("pages/24_모델_추적.py", title="모델 추적", url_path="model-trace")
# The integrated home lives at /home so the root URL keeps opening the price search that the
# production smokes and purchasing-team bookmarks expect.
home_page = st.Page("pages/0_홈.py", title="홈", url_path="home")
# Titles match the page headings (병원 뉴스 / 병원 경영 비교) so the browser tab says the same thing.
purchase_news_page = st.Page("pages/25_구매_소식.py", title="구매 소식", url_path="purchase-news")
news_page = st.Page("pages/20_병원_News_Radar.py", title="병원 뉴스", url_path="news-radar")
benchmark_page = st.Page(
    "pages/21_병원_경영_Benchmark.py",
    title="병원 경영 비교",
    url_path="hospital-benchmark",
)
radar_page = st.Page("pages/22_주요장비_Radar.py", title="의료장비 최신동향", url_path="equipment-radar")
# Always registered; the switch (on unless PRICE_CHECK_MEDTECH_MAP=0) only shows the menu entry, and a
# direct URL shows a short notice while it is off.
medtech_page = st.Page("pages/23_의료기술_지도.py", title="신의료기술 고시", url_path="medtech-map")
medical_page = st.Page("pages/4_의료기기_조회.py", title="의료기기 허가·안전")
quote_detail_page = st.Page("pages/2_견적_검토.py", title="견적서 검토")
legacy_search_page = st.Page("pages/3_빠른_검색.py", title="상세 검색(이전 화면)")
validation_pages = [
    st.Page(
        "pages/13_견적추출_UAT.py",
        title="견적추출 UAT",
        url_path="quote-extraction-uat",
    ),
    st.Page(
        "pages/15_전체구매검토_UAT.py",
        title="전체 구매검토 UAT",
        url_path="purchase-review-uat",
    ),
]
admin_pages: list[st.Page] = []
if _admin_mode():
    admin_pages = [st.Page("pages/9_관리.py", title="관리")]

page = st.navigation(
    [
        price_page,
        model_trace_page,
        home_page,
        purchase_news_page,
        news_page,
        benchmark_page,
        medtech_page,
        medical_page,
        *([radar_page] if radar_enabled() else []),
        quote_detail_page,
        legacy_search_page,
        *validation_pages,
        *admin_pages,
    ],
    position="hidden",
)
# 브라우저 탭 제목을 지금 화면 이름으로. 제목을 따로 정하지 않은 화면이 앞 화면(가격 조사) 제목을 물려받지 않게 한다.
st.set_page_config(page_title=page.title, page_icon=":material/local_hospital:", layout="wide")

apply_app_theme()

# Up to three groups (docs/design/DESIGN_DECISIONS.md): home, purchasing work (the medtech notices page is
# its last entry unless the switch is 0), hospital management info last.
def _menu_link(target: st.Page, label: str, *also: st.Page) -> None:
    """메뉴 한 줄. 지금 화면(또는 그 아래 화면 ``also``)이면 key 에 _current 를 붙이고, 칠은 theme.py 가 한다."""

    current = page.url_path in {item.url_path for item in (target, *also)}
    with st.container(key=f"side_{target.url_path or 'price'}{'_current' if current else ''}"):
        st.page_link(target, label=label)


with st.sidebar:
    st.markdown(sidebar_brand_html(), unsafe_allow_html=True)
    _menu_link(home_page, "홈")
    st.markdown(sidebar_group_html("구매 업무"), unsafe_allow_html=True)
    _menu_link(price_page, "가격 조사", quote_detail_page)
    # 모델 추적은 가격 조사와 겹쳐 메뉴에 두지 않는다. 주소(/model-trace)로는 열린다(2026-12-27 소유자 결정).
    # 견적서 검토는 가격 조사의 결과 화면(견적서를 올리면 넘어감)이라 메뉴에 따로 두지 않는다(2026-12-21 소유자 결정).
    # 의료기기 허가·안전은 「의료장비 최신동향」 안의 탭(두 화면 맨 위 버튼). 그 메뉴가 꺼지면 따로 보인다.
    if radar_enabled():
        # 허가·안전 조회는 이 메뉴 아래 탭이라, 그 화면에서도 이 메뉴를 지금 위치로 칠한다
        _menu_link(radar_page, "의료장비 최신동향", medical_page)
    else:
        _menu_link(medical_page, "의료기기 허가·안전")
    _menu_link(purchase_news_page, "구매 소식", news_page)
    if medtech_enabled():
        _menu_link(medtech_page, "신의료기술 고시")
    st.markdown(sidebar_group_html("병원 경영 정보"), unsafe_allow_html=True)
    _menu_link(benchmark_page, "병원 경영 비교")
    st.markdown(
        '<div class="pc-sidefoot">나라장터 거래자료 · 식약처 허가정보 기준<br>'
        "가격 판단은 거래 원문을 확인한 뒤 진행해 주세요.</div>",
        unsafe_allow_html=True,
    )
    if admin_pages:
        st.divider()
        st.caption("관리 · 검증")
        for admin_link in (*admin_pages, *validation_pages, legacy_search_page):
            st.page_link(admin_link)

page.run()
