import json
from pathlib import Path

from sample_app.fixtures_data import build_fixtures
from sample_app.models import ScenarioFixture, ScenarioID

FIXTURE_DIRECTORY = Path(__file__).parent / "fixtures"


def write_fixture_files(directory: Path = FIXTURE_DIRECTORY) -> list[Path]:
    directory.mkdir(parents=True, exist_ok=True)
    paths = []
    for scenario_id in ScenarioID:
        fixture = build_fixtures(scenario_id)
        path = directory / f"{scenario_id.value}.json"
        path.write_text(
            json.dumps(fixture.model_dump(mode="json"), indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        paths.append(path)
    return paths


def load_fixture(scenario_id: ScenarioID) -> ScenarioFixture:
    path = FIXTURE_DIRECTORY / f"{scenario_id.value}.json"
    if not path.is_file():
        raise FileNotFoundError(
            f"Missing synthetic fixture '{path.name}'. "
            "Run python scripts/reset-demo-data.py to regenerate fixtures."
        )
    return ScenarioFixture.model_validate_json(path.read_text(encoding="utf-8"))
