"""Pruebas sin red con respuestas sintéticas, no datos oficiales."""

import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from observatorio.__main__ import main
from observatorio.ingest import Response, download, ingest, validate_ine, write_once
from observatorio.registry import load_catalog

CATALOG = Path(__file__).resolve().parent.parent / "config" / "datasets.toml"


def fixture(value=100):
    return json.dumps([{
        "COD": "TEST001", "Nombre": "Serie sintética", "MetaData": [],
        "Data": [{"Fecha": 1735689600000, "Valor": value}],
    }], ensure_ascii=False).encode("utf-8")


class IngestTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.dataset = next(iter(load_catalog(CATALOG).values()))

    def fetcher(self, body):
        return lambda url: Response(body, url, {"Content-Type": "application/json"})

    def test_exact_bytes_and_metadata_are_preserved(self):
        body = fixture()
        record = ingest(self.dataset, self.root, fetcher=self.fetcher(body))
        self.assertEqual(record["status"], "succeeded")
        self.assertEqual((self.root / record["raw_path"]).read_bytes(), body)
        saved = json.loads(next((self.root / "runs").glob("*.json")).read_text("utf-8"))
        self.assertEqual(saved["dataset"]["source_url"], self.dataset.source_url)
        self.assertEqual(saved["validation"], {"series": 1, "observations": 1})
        self.assertEqual(saved["requested_scope"], "full_available_table")
        self.assertEqual(len(saved["pipeline_sha256"]), 64)

    def test_repeated_download_deduplicates_bytes_but_keeps_attempts(self):
        first = ingest(self.dataset, self.root, fetcher=self.fetcher(fixture()))
        second = ingest(self.dataset, self.root, fetcher=self.fetcher(fixture()))
        self.assertEqual(first["raw_path"], second["raw_path"])
        self.assertTrue(first["new_content"])
        self.assertFalse(second["new_content"])
        self.assertEqual(len(list((self.root / "runs").glob("*.json"))), 2)

    def test_revision_keeps_both_versions(self):
        first = ingest(self.dataset, self.root, fetcher=self.fetcher(fixture(100)))
        second = ingest(self.dataset, self.root, fetcher=self.fetcher(fixture(101)))
        self.assertNotEqual(first["sha256"], second["sha256"])
        self.assertTrue((self.root / first["raw_path"]).exists())
        self.assertTrue((self.root / second["raw_path"]).exists())

    def test_html_error_page_is_quarantined_not_accepted(self):
        body = b"<html>Service unavailable</html>"
        result = ingest(self.dataset, self.root, fetcher=self.fetcher(body))
        self.assertEqual(result["status"], "failed")
        self.assertNotIn("raw_path", result)
        self.assertEqual((self.root / result["quarantine_path"]).read_bytes(), body)

    def test_empty_api_responses_and_error_objects_are_rejected(self):
        for body in (b"[]", b"null", b'{"error":"not found"}', fixture(None)):
            with self.subTest(body=body), self.assertRaises(ValueError):
                validate_ine(body)

    def test_missing_values_are_kept_when_other_observations_are_numeric(self):
        payload = json.loads(fixture())
        payload[0]["Data"].append({"Fecha": 1738368000000, "Valor": None})
        self.assertEqual(validate_ine(json.dumps(payload).encode())["observations"], 2)

    def test_network_failure_has_a_manifest_and_no_raw(self):
        def fail(url):
            raise URLError("Simulated network outage")
        result = ingest(self.dataset, self.root, fetcher=fail)
        self.assertEqual(result["status"], "failed")
        self.assertIn("URLError", result["error"])
        self.assertFalse((self.root / "raw").exists())
        self.assertEqual(len(list((self.root / "runs").glob("*.json"))), 1)

    def test_existing_corrupt_content_is_never_overwritten(self):
        path = self.root / "blob.json"
        write_once(path, b"original")
        with self.assertRaises(ValueError):
            write_once(path, b"replacement")
        self.assertEqual(path.read_bytes(), b"original")
        self.assertEqual(list(self.root.iterdir()), [path])

    @patch("observatorio.ingest.time.sleep")
    @patch("observatorio.ingest.urlopen")
    def test_429_and_503_are_retried(self, open_mock, sleep_mock):
        response = open_mock.return_value.__enter__.return_value
        response.read.return_value = fixture()
        response.geturl.return_value = self.dataset.url
        response.headers = {"Content-Type": "application/json"}
        response.status = 200
        for code in (429, 503):
            with self.subTest(code=code):
                open_mock.reset_mock()
                open_mock.side_effect = [HTTPError(self.dataset.url, code, "Transient", {}, None), open_mock.return_value]
                self.assertEqual(download(self.dataset.url).status, 200)
                self.assertEqual(open_mock.call_count, 2)

    @patch("observatorio.ingest.time.sleep")
    @patch("observatorio.ingest.urlopen")
    def test_404_is_not_retried(self, open_mock, sleep_mock):
        open_mock.side_effect = HTTPError(self.dataset.url, 404, "Not found", {}, None)
        with self.assertRaises(HTTPError):
            download(self.dataset.url)
        self.assertEqual(open_mock.call_count, 1)
        sleep_mock.assert_not_called()

    @patch("observatorio.ingest.time.sleep")
    @patch("observatorio.ingest.urlopen")
    def test_large_retry_after_does_not_retry_too_soon(self, open_mock, sleep_mock):
        open_mock.side_effect = HTTPError(self.dataset.url, 429, "Wait", {"Retry-After": "120"}, None)
        with self.assertRaises(HTTPError):
            download(self.dataset.url)
        self.assertEqual(open_mock.call_count, 1)
        sleep_mock.assert_not_called()

    def test_catalog_rejects_path_traversal_and_duplicate_ids(self):
        original = CATALOG.read_text("utf-8")
        bad = self.root / "bad.toml"
        bad.write_text(original.replace('id = "ine_ipc_nacional_base2025"', 'id = "../escape"'), "utf-8")
        with self.assertRaises(ValueError):
            load_catalog(bad)
        bad.write_text(original.replace('id = "ine_ipc_ccaa_base2025"', 'id = "ine_ipc_nacional_base2025"'), "utf-8")
        with self.assertRaises(ValueError):
            load_catalog(bad)

    def test_unknown_id_is_rejected_before_any_download(self):
        with patch("observatorio.__main__.ingest") as mocked, patch("sys.stderr", new_callable=io.StringIO):
            with self.assertRaises(SystemExit):
                main(["fetch", "unknown"])
            mocked.assert_not_called()

    def test_cli_continues_after_failure_and_returns_nonzero(self):
        with patch("observatorio.__main__.ingest", side_effect=[
            {"status": "failed", "error": "Test"},
            {"status": "succeeded", "raw_path": "raw/example.json"},
        ]) as mocked, patch("sys.stdout", new_callable=io.StringIO):
            ids = list(load_catalog(CATALOG))[:2]
            self.assertEqual(main(["fetch", *ids]), 1)
            self.assertEqual(mocked.call_count, 2)


if __name__ == "__main__":
    unittest.main()
