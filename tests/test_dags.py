"""Estructura de los DAG. Se omite si Airflow no está instalado."""

import os
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

try:
    from airflow.dag_processing.dagbag import DagBag
except ImportError:  # Airflow es opcional fuera del contenedor
    # En CI (REQUIRE_AIRFLOW=1) una omisión silenciosa daría un check verde falso.
    if os.environ.get("REQUIRE_AIRFLOW") == "1":
        raise
    DagBag = None


@unittest.skipIf(DagBag is None, "Airflow no instalado")
class DagStructureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ["OBSERVATORIO_HOME"] = str(ROOT)
        cls.bag = DagBag(dag_folder=ROOT / "airflow" / "dags")

    def test_no_import_errors(self):
        self.assertEqual(self.bag.import_errors, {})

    def test_one_dag_per_source_and_frequency(self):
        self.assertEqual(set(self.bag.dag_ids), {"ine_mensual", "ine_trimestral", "istac_trimestral", "mercado_anual"})

    def test_task_chain(self):
        dag = self.bag.dags["ine_trimestral"]
        self.assertEqual(
            {t.task_id for t in dag.tasks}, {"fetch", "resumen", "hay_novedades", "anunciar"}
        )
        self.assertEqual(dag.get_task("anunciar").upstream_task_ids, {"hay_novedades", "resumen"})
        self.assertFalse(dag.catchup)
        self.assertEqual(dag.max_active_runs, 1)

    def test_mercado_downloads_before_report(self):
        dag = self.bag.dags["mercado_anual"]
        self.assertEqual(dag.get_task("informe").upstream_task_ids, {"descargar"})
        self.assertEqual(dag.timetable._expression, "0 8 3 1 *")

    def test_schedules_in_madrid_time(self):
        for dag_id in ("ine_mensual", "ine_trimestral", "istac_trimestral", "mercado_anual"):
            timetable = self.bag.dags[dag_id].timetable
            self.assertEqual(str(timetable._timezone.name), "Europe/Madrid")

    def test_istac_checks_once_a_week_and_is_separate_from_ine(self):
        dag = self.bag.dags["istac_trimestral"]
        self.assertEqual(dag.timetable._expression, "0 10 * * 1")
        self.assertEqual({t.task_id for t in dag.tasks}, {"fetch", "resumen", "hay_novedades", "anunciar"})
        self.assertIn("istac", dag.tags)
        self.assertNotIn("istac", self.bag.dags["ine_trimestral"].tags)

    def test_runs_only_inside_publication_windows(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo

        from croniter import croniter

        madrid = ZoneInfo("Europe/Madrid")
        start = datetime(2026, 12, 21, tzinfo=madrid)
        for dag_id, months, days in (("ine_mensual", range(1, 13), range(10, 21)),
                                     ("ine_trimestral", (3, 6, 9, 12), range(1, 16))):
            cron = self.bag.dags[dag_id].timetable._expression
            runs = croniter(cron, start)
            for _ in range(60):
                when = runs.get_next(datetime)
                self.assertIn(when.month, months, dag_id)
                self.assertIn(when.day, days, dag_id)
                self.assertEqual(when.hour, 10)


if __name__ == "__main__":
    unittest.main()
