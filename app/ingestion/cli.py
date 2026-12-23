import argparse
import json

from app.config import get_settings
from app.db import create_db_engine
from app.ingestion.repository import EvidenceRepository
from app.ingestion.service import ingest_scenarios
from sample_app.models import ScenarioID


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Manage the local evidence index.")
    commands = parser.add_subparsers(dest="command", required=True)
    ingest = commands.add_parser("ingest", help="Ingest selected or all fixtures.")
    ingest.add_argument(
        "scenario_ids",
        nargs="*",
        choices=[scenario.value for scenario in ScenarioID],
    )
    commands.add_parser("reindex", help="Idempotently reindex all fixtures.")
    commands.add_parser("reset", help="Clear indexed evidence while retaining run history.")
    return parser


def main() -> None:
    args = _parser().parse_args()
    settings = get_settings()
    if settings.app_env != "local":
        raise SystemExit("Evidence index commands are only enabled in local mode.")

    engine = create_db_engine()
    repository = EvidenceRepository(engine)
    try:
        repository.initialize_schema()
        if args.command == "reset":
            repository.reset_index()
            print(json.dumps({"status": "reset"}))
            return

        scenario_ids = (
            [ScenarioID(value) for value in args.scenario_ids]
            if args.command == "ingest" and args.scenario_ids
            else list(ScenarioID)
        )
        result = ingest_scenarios(
            scenario_ids,
            repository,
            settings.ingestion_access_scope_names,
        )
        print(result.model_dump_json())
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
