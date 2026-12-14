"""Unidades de orquestación sin Airflow ni red."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from test_ingest import CATALOG, fixture

from observatorio.ingest import Response
from observatorio.tasks import IngestError, fetch_dataset, summarize

DATASET = "ine_ipc_nacional_base2025"


def fetcher(body):
    return lambda url: Response(body, url, {"Content-Type": "application/json"})


class FetchDatasetTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_returns_small_summary_and_detects_repeats(self):
        first = fetch_dataset(DATASET, CATALOG, self.root, fetcher=fetcher(fixture()))
        second = fetch_dataset(DATASET, CATALOG, self.root, fetcher=fetcher(fixture()))
        self.assertTrue(first["new_content"])
        self.assertFalse(second["new_content"])
        self.assertEqual(first["raw_path"], second["raw_path"])
        self.assertEqual(first["observations"], 1)
        self.assertNotIn("response_headers", first)  # XCom pequeño

    def test_failure_raises_and_points_to_manifest(self):
        with self.assertRaisesRegex(IngestError, r"runs/.+\.json"):
            fetch_dataset(DATASET, CATALOG, self.root, fetcher=fetcher(b"<html></html>"))
        self.assertEqual(len(list((self.root / "runs").glob("*.json"))), 1)

    def test_unknown_dataset(self):
        with self.assertRaises(KeyError):
            fetch_dataset("no_existe", CATALOG, self.root, fetcher=fetcher(fixture()))


class SummarizeTests(unittest.TestCase):
    def test_splits_new_and_unchanged(self):
        summary = summarize([
            {"dataset_id": "b", "new_content": False, "raw_path": "raw/b.json"},
            {"dataset_id": "a", "new_content": True, "raw_path": "raw/a.json"},
        ])
        self.assertEqual(summary["nuevos"], ["a"])
        self.assertEqual(summary["sin_cambios"], ["b"])
        self.assertEqual(summary["raw_paths"], {"a": "raw/a.json"})


if __name__ == "__main__":
    unittest.main()
