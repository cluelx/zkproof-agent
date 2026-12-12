"""Streamlit regression against an existing conversation, never sends a message."""

from pathlib import Path
import sys
from streamlit.testing.v1 import AppTest
from src import store
from src.demo import artifacts


def check(cid):
    store.get_conversation(cid)
    before = store.list_messages(cid)
    app = AppTest.from_file(str(Path("app.py").resolve()), default_timeout=30)
    app.session_state["conv_id"] = cid
    app.run()
    assert not app.exception, app.exception
    app.button(key="suggest0").click().run()
    assert app.chat_input[0].proto.set_value and app.chat_input[0].proto.value
    assert store.list_messages(cid) == before
    app.run()
    assert not app.exception
    assets = list(artifacts(cid))
    charts = [f for f, _ in assets if f.suffix in (".svg", ".png")]
    assert len(app.get("image")) >= len(charts)
    print(
        cid,
        len(assets),
        "files",
        len(app.get("image")),
        "images",
        len(app.get("download_button")),
        "downloads",
    )


if __name__ == "__main__":
    for cid in sys.argv[1:]:
        check(cid)
