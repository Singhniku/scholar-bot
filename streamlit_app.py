"""Entry point for the public demo on Streamlit Community Cloud.

It always runs in demo mode: a fictional sample resume and sample jobs, no job
site contacted, no auto-apply, and no server-side keys shown to visitors. Run
`streamlit run app.py` on your own computer for the full app.
"""
import os
import runpy
from pathlib import Path

os.environ["SCHOLARBOT_DEMO"] = "1"
runpy.run_path(str(Path(__file__).with_name("app.py")), run_name="__main__")
