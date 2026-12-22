CREATE TABLE authoring_jobs (
 id uuid PRIMARY KEY,
 request jsonb NOT NULL,
 status text NOT NULL CHECK(status IN ('queued','running','succeeded','failed')),
 attempt integer NOT NULL DEFAULT 0 CHECK(attempt BETWEEN 0 AND 3),
 lease_until timestamptz,
 result jsonb,
 error text,
 created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX authoring_jobs_pending ON authoring_jobs(status,updated_at);