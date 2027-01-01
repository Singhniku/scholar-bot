"""Auto-apply: start the worker and show each application for approval.

The worker only touches the ApprovalBoard; this module (running in the
Streamlit script) reads it and records Approve / Skip clicks.
"""
from __future__ import annotations

import base64
import tempfile
import threading
from pathlib import Path

import streamlit as st

from .approvals import ApprovalBoard


def start_run(bot, jobs: list[dict], pdfs: dict[str, bytes]) -> threading.Thread:
    """Run bot.apply_to_jobs in a thread. PDFs exist on disk only while it runs."""
    def run():
        try:
            with tempfile.TemporaryDirectory() as tmp:
                for i, (key, data) in enumerate(pdfs.items()):
                    path = Path(tmp) / f"resume_{i}.pdf"
                    path.write_bytes(data)
                    bot.resume_pdfs[key] = str(path)
                bot.apply_to_jobs(jobs)
        finally:
            if bot.board.running:
                bot.board.finish("The auto-apply run stopped unexpectedly.")

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread


_LABELS = {
    "pending": "⏳ Pending", "navigating": "🌐 Opening", "filling": "✍️ Filling",
    "waiting_approval": "🟡 Waiting for your approval", "submitting": "📤 Submitting",
    "done": "✅ Submitted", "failed": "❌ Failed", "skipped": "⏭ Skipped",
    "needs_you": "🙋 Needs you",
}


def _show_board(board: ApprovalBoard) -> None:
    if st.session_state.get("_apply_polling") and not board.running:
        st.session_state["_apply_polling"] = False
        st.rerun()  # redraw once without the timer

    for n, entry in enumerate(board.snapshot()):
        key, status = entry["key"], entry["status"]
        with st.container(border=True):
            st.text(f"{entry['title']} @ {entry['company']}")
            st.markdown(f"**{_LABELS.get(status, status)}**")
            if entry["error"]:
                st.caption(entry["error"])
            if status == "needs_you":
                st.markdown("These are left blank for you to answer:")
                for question in entry["questions"]:
                    st.text(f"• {question}")
                if entry["url"]:
                    st.link_button("Open the job and finish it yourself", entry["url"])
            if status == "waiting_approval":
                if entry["screenshot"]:
                    st.image(base64.b64decode(entry["screenshot"]),
                             caption="Application preview")
                st.markdown("**Check the form. Nothing is sent unless you approve.**")
                left, right = st.columns(2)
                left.button("✅ Approve and submit", key=f"approve_{n}", type="primary",
                            on_click=board.decide, args=(key, True))
                right.button("⏭ Skip", key=f"skip_{n}",
                             on_click=board.decide, args=(key, False))

    if board.error:
        st.error(f"Auto-apply stopped: {board.error}")
    if board.running:
        st.button("⏹ Stop the run", key="stop_run", on_click=board.cancel)


def render_board(board: ApprovalBoard) -> None:
    running = board.running
    st.session_state["_apply_polling"] = running
    st.fragment(run_every=1.5 if running else None)(_show_board)(board)
