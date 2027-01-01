"""Thread-safe state shared by the auto-apply worker and the UI.

The worker thread must not touch Streamlit, so it only talks to this object.
The UI keeps it in st.session_state and polls snapshot().
"""
from __future__ import annotations

import threading
from typing import Any, Optional

FINISHED = {"done", "failed", "skipped", "needs_you"}


def job_key(job: dict[str, Any]) -> str:
    """Stable key for a job; some portals give no job_id."""
    return str(job.get("job_id") or job.get("url")
               or f"{job.get('title', '')}|{job.get('company', '')}")


class ApprovalBoard:
    def __init__(self, jobs: list[dict[str, Any]]):
        self._lock = threading.Lock()
        self._entries: dict[str, dict[str, Any]] = {
            job_key(j): {
                "key": job_key(j), "title": j.get("title", "Unknown"),
                "company": j.get("company", "Unknown"), "url": j.get("url", ""),
                "status": "pending", "screenshot": "", "questions": [], "error": "",
            }
            for j in jobs
        }
        self._pending: dict[str, threading.Event] = {}
        self._decisions: dict[str, bool] = {}
        self._cancelled = False
        self._running = True
        self._error = ""

    # ── Worker side ─────────────────────────────────────────────────────────
    def update(self, key: str, status: str, **extra: Any) -> None:
        with self._lock:
            entry = self._entries.get(key)
            if entry is not None:
                entry.update(status=status, **extra)

    def wait_for_approval(self, key: str, screenshot: str, timeout: float) -> Optional[bool]:
        """Block until the person decides. True = approve, False = skip,
        None = no answer (timeout or run cancelled). Only True may submit."""
        event = threading.Event()
        with self._lock:
            if self._cancelled or key not in self._entries:
                return None
            self._pending[key] = event
            self._decisions.pop(key, None)
            self._entries[key].update(status="waiting_approval", screenshot=screenshot)
        event.wait(timeout)
        with self._lock:
            self._pending.pop(key, None)
            return self._decisions.pop(key, None)

    def finish(self, error: str = "") -> None:
        with self._lock:
            self._running = False
            self._error = error
            for entry in self._entries.values():
                if entry["status"] not in FINISHED:
                    entry["status"] = "skipped"
                    entry["error"] = entry["error"] or "Not processed"

    # ── UI side ─────────────────────────────────────────────────────────────
    def decide(self, key: str, approve: bool) -> bool:
        """Record a decision for an application that is waiting right now.
        Returns False for stale clicks, so they can't apply to a later job."""
        with self._lock:
            event = self._pending.get(key)
            if event is None or event.is_set():
                return False
            self._decisions[key] = bool(approve)
            self._entries[key]["status"] = "submitting" if approve else "skipped"
            event.set()
            return True

    def cancel(self) -> None:
        with self._lock:
            self._cancelled = True
            for event in self._pending.values():
                event.set()

    @property
    def cancelled(self) -> bool:
        with self._lock:
            return self._cancelled

    @property
    def running(self) -> bool:
        with self._lock:
            return self._running

    @property
    def error(self) -> str:
        with self._lock:
            return self._error

    def snapshot(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(e, questions=list(e["questions"])) for e in self._entries.values()]
