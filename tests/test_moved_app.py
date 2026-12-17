from pathlib import Path

from streamlit.testing.v1 import AppTest

STUB = Path(__file__).resolve().parents[1] / "moved" / "streamlit_app.py"


def test_old_address_stub_links_to_new_app_and_keeps_search_query():
    app = AppTest.from_file(STUB)
    app.query_params["q"] = "PNB-704"
    app.run()

    assert not app.exception
    button = app.get("link_button")[0]
    assert button.proto.url == "https://bp-price-research-v2.streamlit.app/?q=PNB-704"


def test_stub_has_no_pages_folder_so_admin_pages_stay_hidden():
    assert not (STUB.parent / "pages").exists()
