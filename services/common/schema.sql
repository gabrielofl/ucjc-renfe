-- Shared PostgreSQL schema (idempotent). Applied by every service at startup.

CREATE TABLE IF NOT EXISTS stations (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, code TEXT,
    lat DOUBLE PRECISION NOT NULL, lon DOUBLE PRECISION NOT NULL
);
CREATE INDEX IF NOT EXISTS stations_code_idx ON stations (code);

CREATE TABLE IF NOT EXISTS tracks (
    id TEXT PRIMARY KEY,
    min_lon DOUBLE PRECISION, min_lat DOUBLE PRECISION,
    max_lon DOUBLE PRECISION, max_lat DOUBLE PRECISION,
    gauge_mm INTEGER, electrified TEXT, coords JSONB NOT NULL
);
CREATE INDEX IF NOT EXISTS tracks_bbox_idx ON tracks (min_lon, max_lon, min_lat, max_lat);

CREATE TABLE IF NOT EXISTS trains (
    id TEXT PRIMARY KEY, product TEXT, origin TEXT, destination TEXT,
    next_station TEXT, next_lat DOUBLE PRECISION, next_lon DOUBLE PRECISION, next_arrival TEXT,
    lat DOUBLE PRECISION NOT NULL, lon DOUBLE PRECISION NOT NULL,
    delay_min INTEGER, route JSONB, source TEXT NOT NULL, observed_at TIMESTAMPTZ NOT NULL,
    -- Trains without public GPS (Ouigo, Iryo) are placed by timetable: estimated, with a precision radius.
    operator TEXT NOT NULL DEFAULT 'Renfe', estimated BOOLEAN NOT NULL DEFAULT FALSE, precision_m INTEGER
);

CREATE TABLE IF NOT EXISTS positions (
    train_id TEXT NOT NULL, observed_at TIMESTAMPTZ NOT NULL,
    lat DOUBLE PRECISION NOT NULL, lon DOUBLE PRECISION NOT NULL, delay_min INTEGER,
    PRIMARY KEY (train_id, observed_at)
);

CREATE TABLE IF NOT EXISTS incidents (
    id TEXT PRIMARY KEY, source TEXT NOT NULL, title TEXT NOT NULL, detail TEXT,
    line TEXT, severity INTEGER, lat DOUBLE PRECISION, lon DOUBLE PRECISION,
    observed_at TIMESTAMPTZ NOT NULL, active BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE TABLE IF NOT EXISTS alerts (
    id TEXT PRIMARY KEY, rule TEXT NOT NULL, criterion TEXT NOT NULL, level TEXT NOT NULL,
    title TEXT NOT NULL, detail TEXT NOT NULL, train_ids JSONB NOT NULL DEFAULT '[]',
    incident_id TEXT, status TEXT NOT NULL DEFAULT 'open',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS source_runs (
    id BIGSERIAL PRIMARY KEY, source TEXT NOT NULL, ts TIMESTAMPTZ NOT NULL DEFAULT now(),
    ok BOOLEAN NOT NULL, records INTEGER NOT NULL, latency_ms INTEGER NOT NULL, error TEXT
);

CREATE TABLE IF NOT EXISTS chat_log (
    id BIGSERIAL PRIMARY KEY, ts TIMESTAMPTZ NOT NULL DEFAULT now(), question TEXT NOT NULL,
    mode TEXT NOT NULL, refused BOOLEAN NOT NULL, steps JSONB NOT NULL, latency_ms INTEGER NOT NULL,
    prompt_tokens INTEGER NOT NULL DEFAULT 0, completion_tokens INTEGER NOT NULL DEFAULT 0
);

-- Each service reports its readiness here; the gateway shows it on the startup screen.
CREATE TABLE IF NOT EXISTS service_status (
    step TEXT PRIMARY KEY, label TEXT NOT NULL, state TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '',
    progress REAL,  -- 0..1 when the step can measure it (model download)
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Every operator decision on an alert (the "Revisadas" tab). Kept even after the alert itself closes.
CREATE TABLE IF NOT EXISTS alert_log (
    id BIGSERIAL PRIMARY KEY, alert_id TEXT NOT NULL, action TEXT NOT NULL, recipient TEXT, note TEXT,
    title TEXT NOT NULL, criterion TEXT NOT NULL, level TEXT NOT NULL, delivery TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
