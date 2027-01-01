"""The public demo entry point must always run in demo mode."""
import os
from pathlib import Path


def test_streamlit_app_forces_demo(monkeypatch):
    monkeypatch.delenv("SCHOLARBOT_DEMO", raising=False)
    import runpy

    calls = []
    monkeypatch.setattr(runpy, "run_path", lambda path, run_name=None: calls.append((path, os.environ.get("SCHOLARBOT_DEMO"))))
    exec(compile(Path("streamlit_app.py").read_text(), "streamlit_app.py", "exec"), {"__file__": str(Path("streamlit_app.py").resolve())})
    assert calls and calls[0][0].endswith("app.py") and calls[0][1] == "1"

    from src.demo import is_demo
    assert is_demo()
