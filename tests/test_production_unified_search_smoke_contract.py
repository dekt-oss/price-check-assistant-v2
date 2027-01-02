from pathlib import Path


def test_production_unified_search_smoke_uses_user_visible_result_contract() -> None:
    script = Path("scripts/production_unified_search_smoke.py").read_text(encoding="utf-8")

    assert 'DEPLOYMENT_MARKER = "#purchase-workspace-runtime-v43"' in script
    assert 'fill("DFM100")' in script
    assert 'WORKSPACE_DIRECT_PATTERN = re.compile(r"거래 내역\s*전체\s*(\d+)건")' in script
    assert 'REFERENCE_PATTERN = re.compile(r"비슷한 품목 거래\s*(\d+)건")' in script
    assert "workspace_match = WORKSPACE_DIRECT_PATTERN.search(body)" in script
    assert "strict_count < 1" in script
    assert "DFM100 one-line search did not recover direct A/B evidence" in script
    # One price line and five tabs: the tabs are opened in place and a quote-price rerun must keep it.
    assert 'RESULT_SECTIONS = ("시장단가", "가격 분포")' in script
    assert "get_by_text(\"업체·조달\"" not in script
    assert 'get_by_label("내 견적 단가", exact=True)' in script
    assert '"내 견적가 12,000,000원은" in body' in script
    assert 'report["supplier_section_rendered"] = True' in script
    assert 'report["comparison_section_rendered"] = _tab_shows(page, "다른 모델"' in script
    assert 'report["price_section_rendered"] = True' in script
    assert 'report["direct_research_status"] = _research_status(page)' in script
    assert "Initial DFM100 A/B workspace exceeded 25 second latency gate" in script
    assert "AttributeError" in script
    assert "This app has encountered an error" in script
    # UX v1.2 Q4: the result checks read the grid's accessibility table, after the DFM100 flow.
    assert "_verify_result_interactions(page, report)" in script
    assert script.rindex("_submit_dfm100(page, report)") < script.rindex("_verify_result_interactions(page, report)")
    for key in ("model_link_check", "numeric_sort_check", "trade_dialog_reopen_check"):
        assert f'report["{key}"] = {{' in script and f'report["{key}"] = {{"status": "skipped"' in script
    assert '"/~/+/" in href' in script and '"?q=" not in href' in script
    assert "raise RuntimeError(f\"Trade window did not open on pick" in script


def test_smoke_follows_the_evidence_tabs_of_the_result() -> None:
    """C안 PR 2b: 근거 구역이 탭이 되어, 고르지 않은 탭의 글·표는 보이는 글과 보이는 표에서 빠진다."""

    script = Path("scripts/production_unified_search_smoke.py").read_text(encoding="utf-8")

    assert 'TRADE_TAB_PATTERN = re.compile(r"^가격정보")' in script
    assert 'MODELS_TAB_PATTERN = re.compile(r"^다른 모델")' in script
    # 점검이 여는 탭 이름은 화면이 그리는 이름과 같아야 한다.
    from purchase_price.ui.result_board import RESULT_TABS

    assert "RESULT_TABS = (" + ", ".join(f'"{name}"' for name in RESULT_TABS) + ")" in script
    assert '_tab_shows(page, "구매·납품", "나라장터 납품업체")' in script
    assert '_tab_shows(page, "규격·입찰", "입찰·계약 참고자료")' in script
    item_page = script[script.index("def _open_item_page_model_table"):script.index("def _verify_numeric_sort")]
    assert item_page.index("models_tab.first.click(") < item_page.index("_find_grid(")
    # 옛 모델 표는 다른 모델 탭 안이라, 표를 찾기 전에 그 탭을 누르고, 탭이 있는데 표가 없으면 조용히 넘기지 않는다.
    legacy = script[script.index("No 같은 품목 market: the result keeps"):]
    assert legacy.index("models_tab.first.click(") < legacy.index("found = _find_grid(app, lambda headers: headers[0] == MODEL_LINK_HEADER)")
    assert 'if "같은 품목 모델 전체" in _body_text(page)' in script
    # 그 밖은 그대로: 표식과 접힌 블록 검사.
    assert 'DEPLOYMENT_MARKER = "#purchase-workspace-runtime-v43"' in script
    assert 'block = app.locator("#category-market-compact-v1")' in script


def test_quote_upload_smoke_looks_for_text_the_quote_review_page_really_shows() -> None:
    # 2026-12-21 부터 올린 견적서는 견적서 검토로 넘어가는데 검사는 가격 조사 문구를 기다려 늘 실패했다.
    script = Path("scripts/production_unified_search_smoke.py").read_text(encoding="utf-8")
    page = Path("pages/2_견적_검토.py").read_text(encoding="utf-8")
    ui = Path("src/purchase_price/ui/quote_market_research.py").read_text(encoding="utf-8")

    assert 'QUOTE_REVIEW_TEXTS = ("견적서 검토", "품목별 비교표", "DFM100")' in script
    assert 'PAGE_TITLE = "견적서 검토"' in page and "품목별 비교표" in ui
    assert 'f"지금 보는 견적서: {quote_path.name}"' in script and 'f"지금 보는 견적서: {state.file_name}' in ui
    assert '_save_snapshot(page, report, "quote-upload-failure")' in script


def test_browser_workflow_runs_dedicated_unified_search_smoke_after_merge() -> None:
    workflow = Path(".github/workflows/production-browser-smoke.yml").read_text(encoding="utf-8")

    assert 'EXPECT_UNIFIED_SEARCH: "0"' in workflow
    assert "Run Production DFM100 unified-search smoke" in workflow
    assert "python scripts/production_unified_search_smoke.py" in workflow
    assert "if: github.event_name != 'pull_request'" in workflow


def test_workflow_waits_for_the_merged_build_before_other_checks() -> None:
    workflow = Path(".github/workflows/production-browser-smoke.yml").read_text(encoding="utf-8")
    script = Path("scripts/production_unified_search_smoke.py").read_text(encoding="utf-8")

    wait_step = workflow.index("production_unified_search_smoke.py --wait-only")
    assert wait_step < workflow.index("python scripts/production_browser_smoke.py")
    assert 'DEPLOY_WAIT_SECONDS: "1500"' in workflow
    assert "timeout-minutes: 45" in workflow
    # A build that never turns over is reported as a deploy delay, not as a search failure.
    assert "배포 지연" in script
    assert "_wake_if_sleeping(page)" in script


def test_track_h_news_smoke_checks_latest_articles_heading() -> None:
    script = Path("scripts/production_unified_search_smoke.py").read_text(encoding="utf-8")

    assert '("news-radar", "병원 뉴스", "최신 기사")' in script
    assert "주요 이슈" not in script
