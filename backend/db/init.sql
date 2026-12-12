-- Exécuté par PostgreSQL à la première initialisation du volume.
CREATE TABLE IF NOT EXISTS demandes (
    id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    kind         TEXT NOT NULL,
    params       JSONB NOT NULL,
    status_code  INTEGER NOT NULL,
    result_count INTEGER
);
