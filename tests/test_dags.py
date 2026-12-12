"""Estructura de los DAG. Se omite si Airflow no está instalado."""

import os
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parent.parent

try:
    from airflow.dag_processing.dagbag import DagBag
except ImportError:  # Airflow es opcional fuera del contenedor
    DagBag = None


@unittest.skipIf(DagBag is None, "Airflow no instalado")
class DagStructureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ["OBSERVATORIO_HOME"] = str(ROOT)
        cls.bag = DagBag(dag_folder=ROOT / "airflow" / "dags")

    def test_no_import_errors(self):
        self.assertEqual(self.bag.import_errors, {})

    def test_one_dag_per_frequency(self):
        self.assertEqual(set(self.bag.dag_ids), {"ine_mensual", "ine_trimestral"})

    def test_task_chain(self):
        dag = self.bag.dags["ine_trimestral"]
        self.assertEqual(
            {t.task_id for t in dag.tasks}, {"fetch", "resumen", "hay_novedades", "anunciar"}
        )
        self.assertEqual(dag.get_task("anunciar").upstream_task_ids, {"hay_novedades", "resumen"})
        self.assertFalse(dag.catchup)
        self.assertEqual(dag.max_active_runs, 1)

    def test_schedules_in_madrid_time(self):
        for dag_id in ("ine_mensual", "ine_trimestral"):
            timetable = self.bag.dags[dag_id].timetable
            self.assertEqual(str(timetable._timezone.name), "Europe/Madrid")


if __name__ == "__main__":
    unittest.main()
