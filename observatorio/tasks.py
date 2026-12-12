"""Unidades de trabajo para cualquier orquestador.

No importan Airflow: los DAG solo las llaman. Así se prueban con unittest y
la CLI y Airflow comparten exactamente la misma lógica.
"""

from pathlib import Path

from .ingest import download, ingest
from .registry import load_catalog


class IngestError(RuntimeError):
    """Descarga fallida o no válida. El manifiesto conserva el detalle."""


def fetch_dataset(dataset_id: str, catalog_path: Path, data_dir: Path, *, fetcher=download) -> dict:
    """Descarga un conjunto y devuelve un resumen pequeño (apto para XCom).

    Lanza IngestError si falla para que el orquestador marque la tarea como
    fallida y aplique sus reintentos. Repetir una descarga sin cambios es
    inocuo: el contenido idéntico no se vuelve a escribir.
    """
    catalog = load_catalog(Path(catalog_path))
    if dataset_id not in catalog:
        raise KeyError(f"Dataset desconocido: {dataset_id}")
    record = ingest(catalog[dataset_id], Path(data_dir), fetcher=fetcher)
    if record["status"] != "succeeded":
        raise IngestError(
            f"{dataset_id}: {record.get('error')} (manifiesto runs/{record['run_id']}.json)"
        )
    validation = record.get("validation", {})
    return {
        "dataset_id": dataset_id,
        "run_id": record["run_id"],
        "raw_path": record["raw_path"],
        "sha256": record["sha256"],
        "new_content": record["new_content"],
        "series": validation.get("series"),
        "observations": validation.get("observations"),
    }


def summarize(results) -> dict:
    """Separa los conjuntos con contenido nuevo de los que no cambiaron."""
    results = list(results)
    return {
        "datasets": len(results),
        "nuevos": sorted(r["dataset_id"] for r in results if r["new_content"]),
        "sin_cambios": sorted(r["dataset_id"] for r in results if not r["new_content"]),
        "raw_paths": {r["dataset_id"]: r["raw_path"] for r in results if r["new_content"]},
    }
