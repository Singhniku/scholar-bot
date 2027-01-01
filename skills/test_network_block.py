import socket

import pytest


def test_outbound_connections_are_blocked():
    with pytest.raises(RuntimeError, match="blocked"):
        socket.create_connection(("example.com", 443), timeout=1)


def test_importing_live_e2e_script_runs_nothing(capsys):
    import test_e2e

    assert test_e2e.results == {}
    assert capsys.readouterr().out == ""


def test_live_e2e_script_requires_opt_in(monkeypatch):
    import test_e2e

    monkeypatch.delenv("SCHOLARBOT_LIVE", raising=False)
    assert test_e2e.main() == 2
