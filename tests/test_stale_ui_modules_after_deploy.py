"""재시작 없는 배포: 옛 화면 모듈 사본이 남은 프로세스에서 어느 화면으로 곧바로 들어와도 죽지 않는다.

Home.py 가 옛 theme 을 보면 C안 개편에서 바뀐 화면 모듈을 의존 순서대로 다시 읽는다. 다시 읽기는 모듈 객체를
바꾸므로, 다른 시험에 새지 않게 별도 프로세스에서 돌린다.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGES = (
    "pages/0_홈.py",
    "pages/1_대시보드.py",
    "pages/20_병원_News_Radar.py",
    "pages/21_병원_경영_Benchmark.py",
    "pages/4_의료기기_조회.py",
    "pages/23_의료기술_지도.py",
    "pages/22_주요장비_Radar.py",
    "pages/2_견적_검토.py",
)

SCENARIO = '''
import importlib, sys, types
from streamlit.runtime.pages_manager import PagesManager
from streamlit.testing.v1 import AppTest

names, pages = sys.argv[1].split(","), sys.argv[2:]
app = AppTest.from_file("Home.py", default_timeout=120).run()
assert not app.exception, [str(e.value) for e in app.exception]

# 실제 서버는 st.navigation 을 한 번 부르면 그 프로세스 내내 Home.py 를 먼저 돈다. AppTest 는 실행마다 그것을 잊어,
# 주소를 따로 정하지 않은 화면을 Home.py 없이 바로 돌린다.
init = PagesManager.__init__
def keep_navigation(self, *args, **kwargs):
    init(self, *args, **kwargs)
    PagesManager.uses_pages_directory = False
PagesManager.__init__ = keep_navigation

def make_stale():
    for real in [importlib.import_module(f"purchase_price.ui.{name}") for name in names]:
        stale = types.ModuleType(real.__name__)  # 옛 사본: 새 부품이 없다
        stale.__file__ = real.__file__
        # 다른 표식은 남긴다: 화면마다 둔 표식 목록으로는 이 사본을 가려내지 못하고, Home.py 만 가려낸다
        for key, value in vars(real).items():
            if key.isupper() and value is True and key != "THEME_FILTER_BAR_V1":
                setattr(stale, key, True)
        sys.modules[real.__name__] = stale

for page in pages:
    make_stale()  # 이 화면으로 곧바로 들어온다: 다른 화면이 먼저 다시 읽어 주지 않는다
    app.switch_page(page).run()
    assert not app.exception, (page, [str(e.value) for e in app.exception])
    assert hasattr(sys.modules["purchase_price.ui.theme"], "board_html"), page
    assert hasattr(sys.modules["purchase_price.ui.device_page"], "permit_board_cells"), page
print("STALE COPIES OK", len(pages))
'''


def test_every_screen_opens_when_old_ui_copies_are_still_in_memory() -> None:
    home = (ROOT / "Home.py").read_text(encoding="utf-8")
    listed = re.search(r"_C_DESIGN_MODULES = \((.*?)\n\)", home, re.S)
    assert listed is not None
    names = re.findall(r'"(\w+)"', listed.group(1))
    assert names[0] == "theme"  # 다른 모듈이 theme 에서 이름을 가져오므로 맨 먼저 다시 읽는다
    # 다시 읽기는 Home.py 가 purchase_price 의 어떤 모듈도 가져오기 전에 끝난다
    assert home.index("importlib.reload(_stale)") < home.index("from purchase_price")

    done = subprocess.run(
        [sys.executable, "-c", SCENARIO, ",".join(names), *PAGES],
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src"), "PYTHONUTF8": "1"},
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
        check=False,
    )
    assert f"STALE COPIES OK {len(PAGES)}" in done.stdout, done.stdout[-1500:] + done.stderr[-3000:]


def test_one_market_price_reload_lists_follow_the_shared_price_dependencies():
    import ast
    for page in ('1_대시보드.py', '2_견적_검토.py', '4_의료기기_조회.py', '24_모델_추적.py'):
        tree = ast.parse((ROOT/'pages'/page).read_text(encoding='utf-8'))
        listed = next(ast.literal_eval(node.value) for node in tree.body
                      if isinstance(node, ast.Assign) and getattr(node.targets[0], 'id', '') == '_UI_RUNTIME_MARKERS')
        names = [name for name, marker in listed if marker == 'ONE_MARKET_PRICE_V1']
        assert names.index('purchase_price.services.price_entry_check') < names.index('purchase_price.services.price_metrics')
        if page.startswith('24_'):
            assert names.index('purchase_price.services.price_metrics') < names.index('purchase_price.services.model_trace')
            assert names.index('purchase_price.ui.result_summary') < names.index('purchase_price.services.model_trace')
            assert names.index('purchase_price.ui.result_board') < names.index('purchase_price.ui.model_trace')
            assert names.index('purchase_price.services.model_trace') < names.index('purchase_price.ui.model_trace')
        else:
            assert names.index('purchase_price.services.price_entry_check') < names.index('purchase_price.services.category_market')
            assert names.index('purchase_price.ui.track_b_transactions') < names.index('purchase_price.ui.result_layout')
        assert names.index('purchase_price.ui.theme') < names.index('purchase_price.ui.result_layout')
    home = (ROOT/'Home.py').read_text(encoding='utf-8')
    assert all(f'"{marker}"' in home for marker in ('ONE_MARKET_PRICE_V1', 'PRICE_BINS_V4', 'TRADE_LEDGER_V4'))
