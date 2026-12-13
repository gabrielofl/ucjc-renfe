"""The model download job: progress reporting from Ollama's streamed /api/pull."""

import json

import pytest

from services.models import pull


class _Stream:
    def __init__(self, lines):
        self.lines = lines

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def raise_for_status(self):
        pass

    def iter_lines(self):
        return (json.dumps(x) for x in self.lines)


def _fake_stream(monkeypatch, lines):
    monkeypatch.setattr(pull.httpx, "stream", lambda *a, **k: _Stream(lines))


def test_progress_adds_up_every_layer(monkeypatch):
    _fake_stream(monkeypatch, [
        {"status": "pulling manifest"},
        {"status": "pulling a", "digest": "a", "total": 100, "completed": 50},
        {"status": "pulling b", "digest": "b", "total": 300, "completed": 0},
        {"status": "pulling a", "digest": "a", "total": 100, "completed": 100},
        {"status": "pulling b", "digest": "b", "total": 300, "completed": 300},
        {"status": "success"},
    ])
    seen = []
    pull.pull("m", lambda done, total: seen.append((done, total)))
    assert seen[0] == (50, 100) and seen[-1] == (400, 400)


def test_an_ollama_error_stops_the_job(monkeypatch):
    _fake_stream(monkeypatch, [{"error": "pull model manifest: file does not exist"}])
    with pytest.raises(RuntimeError, match="manifest"):
        pull.pull("no-such-model", lambda *_: None)


def test_main_reports_ready_and_error(monkeypatch):
    statuses = []
    monkeypatch.setattr(pull.db, "wait_and_init", lambda: None)
    monkeypatch.setattr(pull.db, "set_status", lambda *a: statuses.append(a))
    monkeypatch.setattr(pull, "wait_for_ollama", lambda: None)
    monkeypatch.setattr(pull, "installed", lambda: set(pull.MODELS))  # already downloaded
    assert pull.main() == 0 and statuses[-1][2] == "ready"

    monkeypatch.setattr(pull, "installed", lambda: set())
    monkeypatch.setattr(pull, "pull", lambda *a: (_ for _ in ()).throw(RuntimeError("disk full")))
    assert pull.main() == 1 and statuses[-1][2] == "error" and "disk full" in statuses[-1][3]


def test_services_wait_while_the_download_runs(monkeypatch):
    import services.models as models
    states = iter(["working", "working", "ready"])
    monkeypatch.setattr(models, "download_state", lambda: next(states))
    waits = []
    assert models.wait_for_download(lambda: waits.append(1), poll_seconds=0) == "ready" and len(waits) == 2


def test_services_do_not_wait_for_a_failed_or_missing_job(monkeypatch):
    import services.models as models
    monkeypatch.setattr(models, "download_state", lambda: "error")
    assert models.wait_for_download(lambda: None, poll_seconds=0) == "error"
    monkeypatch.setattr(models, "download_state", lambda: None)  # never reported: give up after the grace time
    assert models.wait_for_download(lambda: None, grace_seconds=0, poll_seconds=0) is None


def test_a_cut_connection_is_explained_with_the_progress_so_far():
    import httpx

    msg = pull.explain(httpx.RemoteProtocolError("peer closed connection"), "0.40 de 1.80 GB de qwen2.5:3b")
    assert msg == "Se cortó la conexión con Ollama durante la descarga (0.40 de 1.80 GB de qwen2.5:3b)"
    assert pull.explain(RuntimeError("disk full"), "") == "RuntimeError: disk full"


def test_damaged_chunk_files_of_an_interrupted_download_are_rewritten(tmp_path):
    blob = tmp_path / "sha256-abc-partial"
    blob.write_bytes(b"\0" * 250)  # Ollama sizes the file to the whole layer: 3 chunks of 100, 100 and 50
    (tmp_path / "sha256-abc-partial-0").write_text(json.dumps({"N": 0, "Offset": 0, "Size": 100, "Completed": 40}))
    (tmp_path / "sha256-abc-partial-1").write_text("")  # left empty by a hard stop: Ollama fails with "EOF"
    (tmp_path / "sha256-abc-partial-2").write_text("")

    assert pull.repair_partial_downloads(tmp_path) == 2
    assert json.loads((tmp_path / "sha256-abc-partial-0").read_text())["Completed"] == 40  # progress kept
    assert json.loads((tmp_path / "sha256-abc-partial-1").read_text()) == {"N": 1, "Offset": 100, "Size": 100, "Completed": 0}
    assert json.loads((tmp_path / "sha256-abc-partial-2").read_text()) == {"N": 2, "Offset": 200, "Size": 50, "Completed": 0}
    assert pull.repair_partial_downloads(tmp_path) == 0
    assert pull.repair_partial_downloads(tmp_path / "missing") == 0


def test_ollama_leaves_one_core_free():
    from services.common.config import default_threads

    assert default_threads(4) == 3 and default_threads(16) == 15
    assert default_threads(1) == 1
