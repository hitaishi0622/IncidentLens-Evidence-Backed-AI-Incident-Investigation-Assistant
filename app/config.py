from functools import lru_cache
import re

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "local"
    database_url: str = "postgresql+psycopg://incidentlens:incidentlens@localhost:5432/incidentlens"
    bedrock_mode: str = "mock"
    aws_region: str = "eu-north-1"
    max_evaluation_scenarios: int = 100
    log_retention_days: int = 7
    max_investigation_window_hours: int = 24
    supported_services: str = "checkout,payments,inventory"
    ingestion_access_scopes: str = "team:checkout"
    bedrock_model_id: str | None = None
    synthesis_minimum_chunks: int = 2
    stale_evidence_hours: int = 24

    @property
    def supported_service_names(self) -> frozenset[str]:
        return frozenset(
            name.strip()
            for name in self.supported_services.split(",")
            if name.strip()
        )

    @property
    def ingestion_access_scope_names(self) -> frozenset[str]:
        scopes = frozenset(
            scope.strip()
            for scope in self.ingestion_access_scopes.split(",")
            if scope.strip()
        )
        if not scopes or any(
            not re.fullmatch(r"team:[a-z0-9-]+", scope) for scope in scopes
        ):
            raise ValueError("INGESTION_ACCESS_SCOPES must contain valid team scopes.")
        return scopes


@lru_cache
def get_settings() -> Settings:
    return Settings()

