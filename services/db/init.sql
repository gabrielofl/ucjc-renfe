CREATE TABLE IF NOT EXISTS train_latest (
    route_id TEXT NOT NULL,
    train_id TEXT NOT NULL,
    trip_id TEXT NOT NULL DEFAULT '',
    lat DOUBLE PRECISION NOT NULL,
    lon DOUBLE PRECISION NOT NULL,
    status TEXT NOT NULL DEFAULT '',
    stop_id TEXT NOT NULL DEFAULT '',
    observed_at TIMESTAMPTZ NOT NULL,
    source TEXT NOT NULL,
    PRIMARY KEY (route_id, train_id)
);

CREATE INDEX IF NOT EXISTS train_latest_observed_idx
    ON train_latest (route_id, observed_at DESC);

CREATE TABLE IF NOT EXISTS route_stations (
    route_id TEXT NOT NULL,
    variant_no INTEGER NOT NULL,
    stop_sequence INTEGER NOT NULL,
    stop_id TEXT NOT NULL,
    name TEXT NOT NULL,
    lat DOUBLE PRECISION NOT NULL,
    lon DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (route_id, variant_no, stop_sequence)
);

CREATE TABLE IF NOT EXISTS synthetic_scenarios (
    scenario_id TEXT PRIMARY KEY,
    route_id TEXT NOT NULL,
    payload JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS normalized_records (
    record_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    source_id TEXT NOT NULL,
    record_type TEXT NOT NULL,
    source_entity_id TEXT,
    observed_at TIMESTAMPTZ,
    captured_at TIMESTAMPTZ,
    record_json JSONB NOT NULL
);

CREATE INDEX IF NOT EXISTS normalized_records_source_time_idx
    ON normalized_records (source_id, observed_at, captured_at);

CREATE TABLE IF NOT EXISTS source_runs (
    run_id TEXT NOT NULL,
    source_id TEXT NOT NULL,
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    status TEXT NOT NULL,
    quality_json JSONB,
    availability_json JSONB,
    error TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (run_id, source_id)
);

CREATE INDEX IF NOT EXISTS source_runs_latest_idx
    ON source_runs (source_id, completed_at DESC);

CREATE TABLE IF NOT EXISTS trains (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    captured TIMESTAMPTZ NOT NULL,
    lat DOUBLE PRECISION,
    lon DOUBLE PRECISION,
    delay DOUBLE PRECISION,
    product TEXT NOT NULL DEFAULT '',
    origin TEXT NOT NULL DEFAULT '',
    destination TEXT NOT NULL DEFAULT '',
    next_stop TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT '',
    raw JSONB NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX IF NOT EXISTS trains_captured_idx
    ON trains (captured DESC);

CREATE TABLE IF NOT EXISTS ave_positions (
    train_id TEXT NOT NULL,
    observed_at TIMESTAMPTZ NOT NULL,
    lat DOUBLE PRECISION NOT NULL,
    lon DOUBLE PRECISION NOT NULL,
    delay_minutes DOUBLE PRECISION,
    origin TEXT NOT NULL DEFAULT '',
    destination TEXT NOT NULL DEFAULT '',
    next_station TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (train_id, observed_at)
);

CREATE INDEX IF NOT EXISTS ave_positions_observed_idx
    ON ave_positions (observed_at DESC, train_id);

CREATE TABLE IF NOT EXISTS ave_routes (
    route_signature TEXT PRIMARY KEY,
    train_id TEXT NOT NULL DEFAULT '',
    route_json JSONB NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ave_routes_updated_idx
    ON ave_routes (updated_at DESC);

CREATE TABLE IF NOT EXISTS incidents (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    captured TIMESTAMPTZ NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL DEFAULT '',
    lat DOUBLE PRECISION,
    lon DOUBLE PRECISION,
    raw JSONB NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX IF NOT EXISTS incidents_captured_idx
    ON incidents (captured DESC);

CREATE TABLE IF NOT EXISTS datasets (
    id BIGSERIAL PRIMARY KEY,
    source TEXT NOT NULL,
    captured TIMESTAMPTZ NOT NULL,
    payload JSONB NOT NULL
);

CREATE TABLE IF NOT EXISTS sync_log (
    id BIGSERIAL PRIMARY KEY,
    source TEXT NOT NULL,
    captured TIMESTAMPTZ NOT NULL,
    count INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'ok'
);

CREATE TABLE IF NOT EXISTS reviews (
    id TEXT PRIMARY KEY,
    created TIMESTAMPTZ NOT NULL,
    alert_id TEXT NOT NULL DEFAULT '',
    train_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    action TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    report TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    review_id TEXT NOT NULL REFERENCES reviews (id),
    train_id TEXT NOT NULL,
    report TEXT NOT NULL,
    status TEXT NOT NULL,
    response TEXT NOT NULL DEFAULT '',
    created TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS messages_created_idx
    ON messages (created DESC);

CREATE TABLE IF NOT EXISTS ai_findings (
    id TEXT PRIMARY KEY,
    created TIMESTAMPTZ NOT NULL,
    alert_id TEXT NOT NULL,
    category TEXT NOT NULL CHECK (category IN ('proximity_review')),
    level TEXT NOT NULL CHECK (level IN ('yellow', 'orange', 'red')),
    summary TEXT NOT NULL CHECK (char_length(summary) <= 500),
    evidence JSONB NOT NULL CHECK (jsonb_typeof(evidence) = 'array')
);

CREATE TABLE IF NOT EXISTS notification_outbox (
    id TEXT PRIMARY KEY,
    finding_id TEXT NOT NULL REFERENCES ai_findings (id),
    created TIMESTAMPTZ NOT NULL,
    approved_by TEXT NOT NULL CHECK (approved_by = 'control_center_user'),
    payload JSONB NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    status TEXT NOT NULL CHECK (status IN ('local_demo_only'))
);
