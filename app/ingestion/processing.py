import hashlib
import json
import math
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Callable, Sequence

from pydantic import ValidationError

from app.ingestion.redaction import RedactionFailure, RedactionResult, redact_text
from app.models import Environment
from sample_app.models import (
    EvidenceRecord,
    EvidenceSourceType,
    ScenarioFixture,
    ScenarioID,
)

EMBEDDING_DIMENSION = 64
CHUNK_SIZE = 800
CHUNK_OVERLAP = 80
ALLOWED_SOURCE_TYPES = frozenset(EvidenceSourceType)
ALLOWLIST_DIRECTORY = Path(__file__).resolve().parents[2] / "sample_app" / "fixtures"


class SourceNotAllowed(ValueError):
    """Raised when a source path or type is outside the configured allowlist."""


class InvalidEvidenceSource(ValueError):
    """Raised when an allowlisted source file does not match the evidence schema."""


@dataclass(frozen=True)
class PreparedChunk:
    chunk_id: str
    index: int
    text: str
    embedding: list[float]
    metadata: dict[str, object]


@dataclass(frozen=True)
class PreparedSource:
    source_id: str
    source_type: EvidenceSourceType
    service: str
    environment: Environment
    source_timestamp: datetime
    access_scope: list[str]
    scenario_id: ScenarioID
    ingested_at: datetime
    redaction_count: int
    chunks: list[PreparedChunk]


def load_allowlisted_fixture(
    path: Path, allowlist_directory: Path = ALLOWLIST_DIRECTORY
) -> ScenarioFixture:
    root = allowlist_directory.resolve(strict=True)
    if path.is_symlink():
        raise SourceNotAllowed("Evidence source is not allowlisted.")
    try:
        resolved_path = path.resolve(strict=True)
    except OSError as exc:
        raise InvalidEvidenceSource("Allowlisted evidence source is unavailable.") from exc
    if (
        resolved_path.parent != root
        or resolved_path.suffix.lower() != ".json"
        or resolved_path.stem not in {scenario.value for scenario in ScenarioID}
    ):
        raise SourceNotAllowed("Evidence source is not allowlisted.")
    try:
        fixture = ScenarioFixture.model_validate_json(
            resolved_path.read_text(encoding="utf-8")
        )
    except (OSError, ValidationError, ValueError) as exc:
        raise InvalidEvidenceSource("Evidence source does not match the expected schema.") from exc
    if fixture.scenario_id.value != resolved_path.stem:
        raise InvalidEvidenceSource("Evidence source identity does not match its filename.")
    if any(record.source_type not in ALLOWED_SOURCE_TYPES for record in fixture.evidence):
        raise SourceNotAllowed("Evidence source type is not allowlisted.")
    return fixture


def canonicalize_content(content: object) -> str:
    if isinstance(content, str):
        unique_lines: list[str] = []
        normalized_lines: list[str] = []
        for line in content.splitlines():
            cleaned = line.strip()
            normalized = " ".join(re.findall(r"[a-z0-9]+", cleaned.casefold()))
            if not normalized:
                continue
            if any(
                SequenceMatcher(None, normalized, prior, autojunk=False).ratio() >= 0.92
                for prior in normalized_lines[-64:]
            ):
                continue
            unique_lines.append(cleaned)
            normalized_lines.append(normalized)
        return " ".join(unique_lines)
    return json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def chunk_text(
    text: str, chunk_size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP
) -> list[str]:
    if chunk_size <= 0 or overlap < 0 or overlap >= chunk_size:
        raise ValueError("Chunk size must be positive and overlap must be smaller than the chunk size.")
    if not text:
        return []
    chunks = []
    start = 0
    while start < len(text):
        end = min(start + chunk_size, len(text))
        if end < len(text):
            boundary = text.rfind(" ", start + chunk_size // 2, end)
            if boundary > start + overlap:
                end = boundary
        chunks.append(text[start:end])
        if end == len(text):
            break
        start = end - overlap
    return chunks


def mock_embedding(text: str) -> list[float]:
    vector = [0.0] * EMBEDDING_DIMENSION
    tokens = re.findall(r"[a-z0-9_]+", text.casefold())
    for token in tokens:
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        for index in range(EMBEDDING_DIMENSION):
            value = digest[index % len(digest)]
            vector[index] += 1.0 if value & (1 << (index % 8)) else -1.0
    magnitude = math.sqrt(sum(value * value for value in vector))
    if magnitude:
        vector = [value / magnitude for value in vector]
    return vector


def format_vector(vector: Sequence[float]) -> str:
    if len(vector) != EMBEDDING_DIMENSION or not all(math.isfinite(value) for value in vector):
        raise ValueError(f"Embedding must contain {EMBEDDING_DIMENSION} finite values.")
    return "[" + ",".join(f"{value:.8f}" for value in vector) + "]"


def _chunk_id(source_id: str, index: int, text: str) -> str:
    digest = hashlib.sha256(
        f"{source_id}\0{index}\0{text}".encode("utf-8")
    ).hexdigest()[:32]
    return f"chk-{digest}"


def prepare_records(
    records: Sequence[EvidenceRecord],
    access_scopes: frozenset[str],
    redactor: Callable[[str], RedactionResult] = redact_text,
    embedder: Callable[[str], list[float]] = mock_embedding,
) -> tuple[list[PreparedSource], int]:
    redacted_records: list[tuple[EvidenceRecord, RedactionResult]] = []
    excluded_count = 0
    for record in records:
        if record.source_type not in ALLOWED_SOURCE_TYPES:
            raise SourceNotAllowed("Evidence source type is not allowlisted.")
        if not access_scopes.intersection(record.access_scope):
            excluded_count += 1
            continue
        result = redactor(canonicalize_content(record.content))
        if (
            not isinstance(result, RedactionResult)
            or not isinstance(result.text, str)
            or result.redacted_values < 0
        ):
            raise RedactionFailure("Redaction engine returned an invalid result.")
        redacted_records.append((record, result))

    prepared_sources = []
    for record, redaction in redacted_records:
        unique_chunks = list(dict.fromkeys(chunk_text(redaction.text)))
        ingested_at = datetime.now(timezone.utc)
        chunks = [
            PreparedChunk(
                chunk_id=_chunk_id(record.source_id, index, chunk),
                index=index,
                text=chunk,
                embedding=embedder(chunk),
                metadata={
                    "source_id": record.source_id,
                    "source_type": record.source_type.value,
                    "service": record.service,
                    "environment": record.environment.value,
                    "scenario_id": record.scenario_id.value,
                    "source_timestamp": record.source_timestamp.isoformat(),
                    "ingested_at": ingested_at.isoformat(),
                    "access_scope": record.access_scope,
                    "redaction_count": redaction.redacted_values,
                },
            )
            for index, chunk in enumerate(unique_chunks)
            if chunk.strip()
        ]
        prepared_sources.append(
            PreparedSource(
                source_id=record.source_id,
                source_type=record.source_type,
                service=record.service,
                environment=record.environment,
                source_timestamp=record.source_timestamp,
                access_scope=record.access_scope,
                scenario_id=record.scenario_id,
                ingested_at=ingested_at,
                redaction_count=redaction.redacted_values,
                chunks=chunks,
            )
        )
    return prepared_sources, excluded_count


def paths_for_scenarios(
    scenario_ids: Sequence[ScenarioID],
    allowlist_directory: Path = ALLOWLIST_DIRECTORY,
) -> list[Path]:
    return [
        allowlist_directory / f"{scenario_id.value}.json"
        for scenario_id in dict.fromkeys(scenario_ids)
    ]
