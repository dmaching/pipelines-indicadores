"""CLI: python -m observatorio list | fetch DATASET [DATASET ...] | fetch --all."""

import argparse
import sys
from pathlib import Path

from .ingest import ingest
from .registry import load_catalog

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Ingesta RAW de datos oficiales")
    parser.add_argument("--catalog", type=Path, default=PROJECT_ROOT / "config" / "datasets.toml")
    parser.add_argument("--data-dir", type=Path, default=PROJECT_ROOT / "data")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("list", help="Ver catálogo sin descargar")
    fetch = subparsers.add_parser("fetch", help="Descargar y registrar cada intento")
    fetch.add_argument("datasets", nargs="*")
    fetch.add_argument("--all", action="store_true", help="Descargar todas las tablas del catálogo")
    args = parser.parse_args(argv)
    try:
        catalog = load_catalog(args.catalog)
    except (OSError, ValueError, TypeError) as error:
        parser.error(str(error))
    if args.command == "list":
        for item in catalog.values():
            print(f"{item.id}\t{item.frequency}\t{item.title}")
        return 0
    if args.all and args.datasets:
        parser.error("Usa --all o identificadores concretos, no ambos")
    ids = list(catalog) if args.all else list(dict.fromkeys(args.datasets))
    if not ids:
        parser.error("Indica un dataset o --all")
    unknown = set(ids) - catalog.keys()
    if unknown:
        parser.error(f"Datasets desconocidos: {', '.join(sorted(unknown))}")
    failed = False
    for dataset_id in ids:
        result = ingest(catalog[dataset_id], args.data_dir)
        succeeded = result["status"] == "succeeded"
        failed |= not succeeded
        detail = result.get("raw_path") if succeeded else result.get("error")
        print(f"{dataset_id}: {result['status']} | {detail}")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
