CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS sources (
    source_id TEXT PRIMARY KEY,
    source_type TEXT NOT NULL CHECK (
        source_type IN (
            'log', 'trace', 'alert', 'deployment', 'runbook',
            'previous_incident', 'postmortem'
        )
    ),
    service TEXT NOT NULL,
    environment TEXT NOT NULL CHECK (
        environment IN ('development', 'staging', 'production')
    ),
    source_timestamp TIMESTAMPTZ NOT NULL,
    ingested_at TIMESTAMPTZ NOT NULL,
    access_scope JSONB NOT NULL CHECK (jsonb_typeof(access_scope) = 'array'),
    redaction_count INTEGER NOT NULL CHECK (redaction_count >= 0),
    scenario_id TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS sources_filter_idx
    ON sources (service, environment, source_timestamp);
CREATE INDEX IF NOT EXISTS sources_access_scope_idx
    ON sources USING GIN (access_scope);

CREATE TABLE IF NOT EXISTS evidence_chunks (
    chunk_id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES sources(source_id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL CHECK (chunk_index >= 0),
    text_redacted TEXT NOT NULL,
    search_vector TSVECTOR GENERATED ALWAYS AS (
        to_tsvector('simple'::regconfig, text_redacted)
    ) STORED,
    embedding VECTOR(64) NOT NULL,
    metadata JSONB NOT NULL,
    UNIQUE (source_id, chunk_index)
);

CREATE INDEX IF NOT EXISTS evidence_chunks_search_idx
    ON evidence_chunks USING GIN (search_vector);
CREATE INDEX IF NOT EXISTS evidence_chunks_embedding_idx
    ON evidence_chunks USING hnsw (embedding vector_cosine_ops);

CREATE TABLE IF NOT EXISTS ingestion_runs (
    run_id TEXT PRIMARY KEY,
    started_at TIMESTAMPTZ NOT NULL,
    completed_at TIMESTAMPTZ NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('succeeded', 'failed')),
    source_count INTEGER NOT NULL CHECK (source_count >= 0),
    chunk_count INTEGER NOT NULL CHECK (chunk_count >= 0),
    excluded_count INTEGER NOT NULL CHECK (excluded_count >= 0),
    redacted_value_count INTEGER NOT NULL CHECK (redacted_value_count >= 0),
    error_code TEXT
);
