"""Conector ISTAC sin red. Los valores son sintéticos; la forma es la de la API."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from test_ingest import CATALOG

from observatorio.ingest import Response, ingest, validate_istac
from observatorio.registry import load_catalog

DATASET = "istac_valor_tasado_vivienda_libre"
TABLE = "E20007A_000002"


def fixture(observations=" | 100.5 | 101.0 | 99.9", version="1.0", table=TABLE):
    def dimension(name, codes):
        rows = [{"code": code, "index": i} for i, code in enumerate(codes)]
        return {"dimensionId": name, "representations": {"representation": rows, "total": len(rows)}}

    return {
        "id": table,
        "urn": f"urn:siemac:org.siemac.metamac.infomodel.statisticalresources.Dataset=ISTAC:{table}({version})",
        "data": {
            "dimensions": {"dimension": [
                dimension("TERRITORIO", ["ES", "ES70"]),
                dimension("TIME_PERIOD", ["2026-Q1", "2026-Q2"]),
            ], "total": 2},
            "observations": observations,
        },
        "kind": "statisticalResources#dataset",
    }


def encode(payload):
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


class IstacTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.dataset = load_catalog(CATALOG)[DATASET]

    def run_ingest(self, payload):
        return ingest(self.dataset, self.root, fetcher=lambda url: Response(encode(payload), url, {}))

    def test_url_asks_for_latest_version_without_volatile_metadata(self):
        self.assertEqual(
            self.dataset.url,
            "https://datos.canarias.es/api/estadisticas/statistical-resources/v1.0/"
            "datasets/ISTAC/E20007A_000002/~latest.json?fields=-metadata",
        )

    def test_counts_series_and_ignores_empty_cells(self):
        result = validate_istac(encode(fixture()), TABLE)
        self.assertEqual((result["series"], result["observations"]), (2, 3))
        self.assertTrue(result["source_version"].endswith("(1.0)"))

    def test_download_is_stored_once_and_a_new_version_is_kept_apart(self):
        first = self.run_ingest(fixture())
        again = self.run_ingest(fixture())
        revised = self.run_ingest(fixture(" | 100.5 | 101.0 | 98.0", "1.1"))
        self.assertEqual(first["status"], "succeeded")
        self.assertTrue(first["raw_path"].startswith(f"raw/istac/{DATASET}/"))
        self.assertFalse(again["new_content"])
        self.assertTrue(revised["new_content"])
        self.assertTrue((self.root / first["raw_path"]).exists())

    def test_wrong_shapes_go_to_quarantine(self):
        incomplete = fixture()
        incomplete["data"]["dimensions"]["dimension"][0]["representations"]["total"] = 3
        without_time = fixture()
        without_time["data"]["dimensions"]["dimension"][1]["dimensionId"] = "OTRA"
        cases = {
            "faltan celdas": fixture("100.5 | 101.0 | 99.9"),
            "todo vacío": fixture(" |  |  | "),
            "no numérico": fixture("NaN | x | inf | .."),
            "otra tabla": fixture(table="E20007A_000001"),
            "dimensión incompleta": incomplete,
            "sin periodo": without_time,
            "sin datos": {"id": TABLE},
            "lista": [],
        }
        for name, payload in cases.items():
            with self.subTest(name):
                result = self.run_ingest(payload)
                self.assertEqual(result["status"], "failed")
                self.assertIn("ISTAC", result["error"])
                self.assertTrue((self.root / result["quarantine_path"]).exists())

    def test_catalog_checks_provider_and_table_format(self):
        original = CATALOG.read_text("utf-8")
        bad = self.root / "bad.toml"
        for old, new in ((TABLE, "../otra"), (TABLE, "79563"), ('provider = "istac"', 'provider = "otra"')):
            with self.subTest(new), self.assertRaises(ValueError):
                bad.write_text(original.replace(f'table_id = "{old}"', f'table_id = "{new}"').replace(old, new), "utf-8")
                load_catalog(bad)


if __name__ == "__main__":
    unittest.main()
