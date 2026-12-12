"""Reproducible checks for source normalization, retry policy and snapshots."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services"))
sys.path.insert(0, str(ROOT / "services" / "collector"))

from common.availability import assess_availability
from common.http_fetch import FetchError, fetch_bytes
from common.normalizer import normalize_source
from common.quality import analyze_quality
from common.source_catalog import SOURCE_BY_ID
from common.store import persist_postgres_source, save_source_snapshot
import multi_source_etl

FIXTURES = json.loads(
    (ROOT / "tests/fixtures/source_payloads.json").read_text(encoding="utf-8")
)
SCHEMA = json.loads(
    (ROOT / "services/common/normalized_record.schema.json").read_text(encoding="utf-8")
)


class ETLContractTests(unittest.TestCase):
    def test_all_catalogued_sources_emit_contract_records(self):
        self.assertEqual(set(FIXTURES), set(SOURCE_BY_ID))
        for source_id, payload in FIXTURES.items():
            with self.subTest(source_id=source_id):
                records = normalize_source(
                    source_id, payload, "2025-01-01T00:00:00+00:00", "fixture-run"
                )
                self.assertTrue(records)
                for record in records:
                    self.assertEqual(set(record), set(SCHEMA["properties"]))
                    self.assertEqual(record["schema_version"], "1.0")
                    self.assertEqual(record["source_id"], source_id)
                    self.assertTrue(record["record_id"])

    def test_identical_input_has_stable_record_identity(self):
        payload = FIXTURES["renfe_positions"]
        first = normalize_source(
            "renfe_positions", payload, "2025-01-01T00:00:00+00:00", "run-a"
        )
        second = normalize_source(
            "renfe_positions", payload, "2025-01-01T00:00:00+00:00", "run-b"
        )
        self.assertEqual(first[0]["record_id"], second[0]["record_id"])

    def test_invalid_position_is_rejected_and_quality_records_it(self):
        payload = json.loads(json.dumps(FIXTURES["renfe_positions"]))
        payload["entity"][0]["vehicle"]["position"]["latitude"] = 95
        records = normalize_source(
            "renfe_positions", payload, "2025-01-01T00:00:00+00:00", "fixture-run"
        )
        quality = analyze_quality("renfe_positions", payload, records)
        self.assertEqual(records, [])
        self.assertEqual(quality["status"], "review")
        self.assertGreater(quality["rejected_count"], 0)

    def test_retryable_http_error_retries_and_permanent_error_does_not(self):
        class Response:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def read(self):
                return b"ok"

        retry = urllib.error.HTTPError("https://example.test", 503, "down", {}, None)
        with patch(
            "common.http_fetch.urllib.request.urlopen", side_effect=[retry, Response()]
        ) as request, patch("common.http_fetch.time.sleep"):
            body, metadata = fetch_bytes(
                "https://example.test", max_attempts=2, base_delay=0
            )
        self.assertEqual(body, b"ok")
        self.assertEqual(metadata["attempts"], 2)
        self.assertEqual(request.call_count, 2)

        permanent = urllib.error.HTTPError(
            "https://example.test", 404, "missing", {}, None
        )
        with patch(
            "common.http_fetch.urllib.request.urlopen", side_effect=permanent
        ) as request:
            with self.assertRaises(FetchError):
                fetch_bytes("https://example.test", max_attempts=5)
        self.assertEqual(request.call_count, 1)

    def test_failed_snapshot_does_not_replace_last_good(self):
        source_id = "renfe_positions"
        good_report = {
            "run_id": "fixture-run",
            "captured_at": "2025-01-01T00:00:00+00:00",
            "source_attribution": SOURCE_BY_ID[source_id]["attribution"],
            "source_license": SOURCE_BY_ID[source_id]["license"],
            "availability": {"status": "available"},
        }
        with tempfile.TemporaryDirectory() as directory:
            path = save_source_snapshot(
                directory, source_id, FIXTURES[source_id], good_report
            )
            original = path.read_bytes()
            bad_report = {**good_report, "availability": {"status": "unavailable"}}
            with self.assertRaises(ValueError):
                save_source_snapshot(directory, source_id, {}, bad_report)
            self.assertEqual(path.read_bytes(), original)

    def test_availability_marks_old_observation_stale(self):
        old = "2000-01-01T00:00:00+00:00"
        result = assess_availability(
            "renfe_positions",
            captured_at=old,
            records=[{"observed_at": old}],
            quality={"status": "ok", "raw_count": 1, "normalized_count": 1},
        )
        self.assertEqual(result["status"], "stale")

    def test_one_failed_origin_does_not_stop_other_origins(self):
        successful = "renfe_positions"
        failed = "renfe_updates"

        def fake_fetch(url):
            source_id = next(
                key for key, source in SOURCE_BY_ID.items() if source["url"] == url
            )
            if source_id == failed:
                raise FetchError("HTTP 503", {"http_status": 503, "attempts": 5})
            return FIXTURES[source_id], {
                "http_status": 200,
                "attempts": 1,
                "latency_ms": 1,
            }

        with patch.object(multi_source_etl, "fetch_json", side_effect=fake_fetch):
            rows, reports = multi_source_etl.collect_all([successful, failed])
        by_source = {item["source_id"]: item for item in reports}
        self.assertIn(successful, by_source)
        self.assertIn(failed, by_source)
        self.assertTrue(by_source[successful]["ok"])
        self.assertFalse(by_source[failed]["ok"])
        self.assertEqual(len(rows), 1)

    def test_postgres_writer_uses_conflict_upserts(self):
        class Cursor:
            def __init__(self):
                self.statements = []

            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def executemany(self, sql, rows):
                self.statements.append((sql, list(rows)))

            def execute(self, sql, args):
                self.statements.append((sql, args))

        class Connection:
            def __init__(self):
                self.recorded = Cursor()

            def cursor(self):
                return self.recorded

        record = normalize_source(
            "renfe_positions",
            FIXTURES["renfe_positions"],
            "2025-01-01T00:00:00+00:00",
            "fixture-run",
        )[0]
        report = {
            "run_id": "fixture-run",
            "source_id": "renfe_positions",
            "captured_at": "2025-01-01T00:00:00+00:00",
            "availability": {"status": "available"},
            "quality": {"status": "ok"},
        }
        connection = Connection()
        self.assertEqual(persist_postgres_source(connection, [record], report), 1)
        self.assertEqual(persist_postgres_source(connection, [record], report), 1)
        inserts = [
            sql
            for sql, _ in connection.recorded.statements
            if "INSERT INTO normalized_records" in sql
        ]
        self.assertEqual(len(inserts), 2)
        self.assertTrue(
            all("ON CONFLICT(record_id) DO UPDATE" in sql for sql in inserts)
        )


if __name__ == "__main__":
    unittest.main()
