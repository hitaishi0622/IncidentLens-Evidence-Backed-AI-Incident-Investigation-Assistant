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

CREATE TABLE IF NOT EXISTS retrieval_runs (
    run_id TEXT PRIMARY KEY,
    started_at TIMESTAMPTZ NOT NULL,
    completed_at TIMESTAMPTZ NOT NULL,
    status TEXT NOT NULL CHECK (
        status IN ('succeeded', 'weak', 'empty', 'unavailable')
    ),
    investigation_id TEXT,
    filters JSONB NOT NULL,
    keyword_candidate_count INTEGER NOT NULL CHECK (keyword_candidate_count >= 0),
    vector_candidate_count INTEGER NOT NULL CHECK (vector_candidate_count >= 0),
    merged_candidate_count INTEGER NOT NULL CHECK (merged_candidate_count >= 0),
    returned_chunk_ids JSONB NOT NULL,
    filtered_candidates JSONB NOT NULL,
    retrieval_scores JSONB NOT NULL,
    latency_ms INTEGER NOT NULL CHECK (latency_ms >= 0),
    error_code TEXT
);

CREATE TABLE IF NOT EXISTS audit_records (
    investigation_id TEXT PRIMARY KEY,
    request_id TEXT NOT NULL,
    identity TEXT NOT NULL,
    role TEXT NOT NULL,
    request_filters JSONB NOT NULL,
    retrieved_chunk_ids JSONB NOT NULL,
    source_timestamps JSONB NOT NULL,
    retrieval_scores JSONB NOT NULL,
    model_name TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    citation_ids JSONB NOT NULL,
    grounding_status TEXT NOT NULL,
    abstention_reason TEXT,
    redaction_status TEXT NOT NULL,
    latency_ms INTEGER NOT NULL CHECK (latency_ms >= 0),
    token_usage INTEGER NOT NULL CHECK (token_usage >= 0),
    estimated_cost_usd NUMERIC(12,8) NOT NULL CHECK (estimated_cost_usd >= 0),
    prompt_injection_detected BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS citation_validation (
    investigation_id TEXT NOT NULL,
    chunk_id TEXT NOT NULL,
    valid BOOLEAN NOT NULL,
    reason TEXT,
    PRIMARY KEY (investigation_id, chunk_id)
);
