import os
from datetime import UTC, datetime
from pathlib import Path

import pytest

from compat_registry.schemas.submission import SubmissionIn
from compat_registry.storage.db_backend import PostgresStorageBackend, SQLiteStorageBackend
from compat_registry.storage.file_backend import FileStorageBackend

SAMPLE = SubmissionIn(
    model_name="qwen2.5-coder:7b",
    model_quantization="q4_K_M",
    ollama_version="0.6.2",
    suite_version="1.0.0",
    os="linux",
    case_results={"single_tool_basic": "structured_pass"},
    timestamp=datetime(2026, 8, 1, tzinfo=UTC),
)


@pytest.fixture(params=["file", "db", "postgres"])
def backend(request, tmp_path: Path):
    if request.param == "file":
        return FileStorageBackend(tmp_path)
    if request.param == "postgres":
        url = os.environ.get("TEST_DATABASE_URL")
        if not url:
            pytest.skip("TEST_DATABASE_URL not set")
        b = PostgresStorageBackend(url)
        with b._connect() as conn:
            conn.execute("TRUNCATE submissions")
        return b
    return SQLiteStorageBackend(tmp_path / "registry.sqlite3")


@pytest.mark.asyncio
async def test_put_then_all_roundtrips(backend):
    record = await backend.put(SAMPLE)
    assert record.model_name == "qwen2.5-coder:7b"

    all_records = await backend.all()
    assert len(all_records) == 1
    assert all_records[0].id == record.id


@pytest.mark.asyncio
async def test_for_model_filters_correctly(backend):
    await backend.put(SAMPLE)
    other = SAMPLE.model_copy(update={"model_name": "llama3:8b"})
    await backend.put(other)

    matches = await backend.for_model("qwen2.5-coder:7b")
    assert len(matches) == 1
    assert matches[0].model_name == "qwen2.5-coder:7b"

    empty = await backend.for_model("nonexistent:1b")
    assert empty == []


@pytest.mark.asyncio
async def test_file_backend_reads_pr_submissions_with_stable_ids(tmp_path: Path) -> None:
    store = FileStorageBackend(tmp_path)
    # PR submissions follow data/schema.json: the payload has no registry ID.
    other = SAMPLE.model_copy(update={"model_name": "llama3:8b"})
    for directory, submission in (("qwen2.5-coder_7b", SAMPLE), ("llama3_8b", other)):
        model_dir = store.results_dir / directory
        model_dir.mkdir()
        (model_dir / "run.json").write_text(submission.model_dump_json(), encoding="utf-8")

    all_records = await store.all()
    assert len(all_records) == 2
    assert len({record.id for record in all_records}) == 2
    reopened = FileStorageBackend(tmp_path)
    for record in all_records:
        assert await reopened.for_model(record.model_name) == [record]


@pytest.mark.asyncio
async def test_file_backend_warns_and_continues_past_invalid_submissions(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store = FileStorageBackend(tmp_path)
    valid = await store.put(SAMPLE)
    model_dir = store.results_dir / "qwen2.5-coder_7b"
    (model_dir / "bad-json.json").write_text("{", encoding="utf-8")
    (model_dir / "wrong-shape.json").write_text("[]", encoding="utf-8")
    (model_dir / "missing-fields.json").write_text("{}", encoding="utf-8")

    for records in (store.all, lambda: store.for_model(SAMPLE.model_name)):
        caplog.clear()
        assert await records() == [valid]
        assert all(
            name in caplog.text
            for name in ("bad-json.json", "wrong-shape.json", "missing-fields.json")
        )
