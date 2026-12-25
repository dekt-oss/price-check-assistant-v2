"""Phase 1 contract for the integrated home, News Radar and Benchmark screens."""

from __future__ import annotations

import importlib.machinery
import re
from pathlib import Path

import sqlalchemy as sa
from alembic.config import Config

from alembic import command
from purchase_price import models
from purchase_price.config import get_settings
from purchase_price.ui import result_summary as rs

REPO_ROOT = Path(__file__).resolve().parents[1]
# Same helper as tests/test_simple_result_ui_contract.py; tests is not a package, so it is
# loaded by path instead of imported.
_screen_strings = importlib.machinery.SourceFileLoader(
    "simple_result_ui_contract", str(REPO_ROOT / "tests" / "test_simple_result_ui_contract.py")
).load_module()._screen_strings
HOME = REPO_ROOT / "Home.py"
NEW_PAGES = (
    REPO_ROOT / "pages" / "0_홈.py",
    REPO_ROOT / "pages" / "20_병원_News_Radar.py",
    REPO_ROOT / "pages" / "21_병원_경영_Benchmark.py",
)


def test_root_url_still_opens_the_price_search() -> None:
    source = HOME.read_text(encoding="utf-8")
    assert 'st.Page("pages/1_대시보드.py", title="가격 조사", icon=":material/search:", default=True)' in source
    assert 'url_path="home"' in source
    assert 'url_path="news-radar"' in source
    assert 'url_path="hospital-benchmark"' in source
    for label in ("홈", "가격 조사", "의료기기 허가·안전", "병원 뉴스", "병원 경영 비교"):
        assert re.search(rf'_menu_link\(\w+, "{label}", ":material/', source), label
    # 2026-12-21: 견적서 검토 is 가격 조사's result screen, registered but not a menu entry
    assert '"견적서 검토", ":material/' not in source
    assert 'st.Page("pages/2_견적_검토.py", title="견적서 검토"' in source


def test_home_management_card_states_the_loaded_fiscal_year_not_pending_wording() -> None:
    from purchase_price.services import hospital_benchmark

    source = (REPO_ROOT / "pages" / "0_홈.py").read_text(encoding="utf-8")
    assert "아직 연계 전" not in source
    # UX v1.1 I0-b: the card shows the newest 경영 브리핑 first line (회계연도 · 비교병원 수) from the same
    # committed data the 병원 경영 비교 page reads.
    assert "hospital_benchmark.load_benchmark_data()" in source
    assert "공시 기준" in source
    assert hospital_benchmark.load_benchmark_data().fiscal_years  # the sentence is true for the committed data


def test_home_uses_the_app_name_and_the_new_menu_names() -> None:
    source = (REPO_ROOT / "pages" / "0_홈.py").read_text(encoding="utf-8")
    assert "page_header_html(APP_NAME" in source
    for old in ("AI Hospital Intelligence", "구매가격 조사", "News Radar", "Benchmark 열기", "병원 경영 Benchmark"):
        assert old not in source
    for name in ("가격 조사", "병원 뉴스", "신의료기술 고시", "병원 경영 비교"):
        assert f'"{name}"' in source
    # 시작 칸 → 최근 검토 → 참고 소식, 위에서 아래로
    assert "견적서로 여러 품목 한 번에" in source
    assert source.rindex("_render_start_box()") < source.rindex("_render_recent()") < source.rindex("_render_reference(_today)")
    for target in (
        "pages/1_대시보드.py",
        "pages/20_병원_News_Radar.py",
        "pages/21_병원_경영_Benchmark.py",
        "pages/23_의료기술_지도.py",
    ):
        assert f'"{target}"' in source
        assert (REPO_ROOT / target).exists()


def test_home_has_no_move_card_group_and_links_the_reference_board_with_page_links() -> None:
    source = (REPO_ROOT / "pages" / "0_홈.py").read_text(encoding="utf-8")
    assert "_card_row" not in source and "height=142" not in source  # 이동 카드 묶음과 높이 고정 상자가 없다
    assert '[data-testid="stElementContainer"]:has(> [data-testid="stPageLink"])' not in source
    assert "position:absolute;" not in source  # 카드 전체를 덮는 링크 CSS 가 없다
    assert "board_html(" in source and "pc-home-ref-2" in source
    assert 'st.page_link(path, label=label, icon=icon, width="stretch")' in source


def test_new_screens_use_plain_words() -> None:
    offenders = [
        (page.name, line, text)
        for page in NEW_PAGES
        for line, text in _screen_strings(page.read_text(encoding="utf-8"))
        if rs.has_banned_term(text)
    ]
    assert offenders == []


def test_news_radar_page_never_passes_naver_results_to_ai() -> None:
    source = (REPO_ROOT / "pages" / "20_병원_News_Radar.py").read_text(encoding="utf-8")
    for forbidden in ("anthropic", "openai", "llm", "description"):
        assert forbidden not in source.casefold()


def test_hospital_intelligence_tables_migrate_and_downgrade(tmp_path: Path, monkeypatch) -> None:
    database_url = f"sqlite+pysqlite:///{(tmp_path / 'hi.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", database_url)
    get_settings.cache_clear()
    config = Config(str(REPO_ROOT / "alembic.ini"))
    command.upgrade(config, "head")
    engine = sa.create_engine(database_url)
    inspector = sa.inspect(engine)
    expected = {
        "hospital_master": models.HospitalMasterRecord,
        "hospital_financial": models.HospitalFinancial,
        "hospital_metric": models.HospitalMetric,
        "news_keyword": models.NewsKeyword,
        "news_item": models.NewsItem,
        "data_source_log": models.DataSourceLog,
    }
    for table, model in expected.items():
        assert table in inspector.get_table_names()
        assert {column["name"] for column in inspector.get_columns(table)} == set(
            model.__table__.columns.keys()
        ), table
    uniques = {u["name"] for u in inspector.get_unique_constraints("hospital_financial")}
    assert "uq_hospital_financial_account" in uniques
    command.downgrade(config, "0004_track_b_delivery_conditions")
    assert "hospital_master" not in sa.inspect(engine).get_table_names()
    engine.dispose()
    get_settings.cache_clear()
