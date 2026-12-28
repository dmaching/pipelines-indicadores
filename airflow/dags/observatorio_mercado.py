"""DAG anual del análisis bursátil: descargar -> informe.

Una vez al año, el 3 de enero, con los precios hasta el 31 de diciembre: la
pregunta es anual y son cientos de peticiones a una fuente no oficial. Si Yahoo
corta la descarga, el reintento continúa donde se quedó.
"""

import os
from datetime import date, datetime, timedelta
from pathlib import Path

from airflow.sdk import dag, task
from airflow.timetables.trigger import CronTriggerTimetable

from observatorio import mercado

HOME = Path(os.environ.get("OBSERVATORIO_HOME", "/opt/observatorio"))
DATA_DIR = Path(os.environ.get("OBSERVATORIO_DATA_DIR", HOME / "data"))


@dag(
    dag_id="mercado_anual",
    description="Precios hasta el cierre del último año e informe HTML",
    schedule=CronTriggerTimetable("0 8 3 1 *", timezone="Europe/Madrid"),
    start_date=datetime(2026, 12, 1),
    catchup=False,
    max_active_runs=1,
    default_args={"owner": "observatorio", "retries": 3, "retry_delay": timedelta(hours=1),
                  "execution_timeout": timedelta(hours=2)},
    tags=["mercado", "observatorio"],
    doc_md=__doc__,
)
def mercado_anual():
    @task
    def descargar() -> str:
        hasta = date(date.today().year - 1, 12, 31)
        resultado = mercado.descargar(mercado.cargar_config(HOME), DATA_DIR, hasta)
        if resultado["fallos"]:
            raise RuntimeError(f"Símbolos pendientes: {resultado['fallos']}")
        return hasta.isoformat()

    @task
    def informe(hasta: str) -> str:
        return str(mercado.informe(mercado.cargar_config(HOME), DATA_DIR, date.fromisoformat(hasta)))

    informe(descargar())


mercado_anual()
