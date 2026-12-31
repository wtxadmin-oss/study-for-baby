-- Rolling guardian-only original speech processing budgets, no content retained.
CREATE TABLE family_source_asr_attempts (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    family_id uuid NOT NULL REFERENCES families(id) ON DELETE CASCADE,
    duration_ms integer NOT NULL CHECK (duration_ms BETWEEN 100 AND 90000),
    attempted_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX family_source_asr_attempt_time ON family_source_asr_attempts(attempted_at);
CREATE INDEX family_source_asr_attempt_family ON family_source_asr_attempts(family_id,attempted_at);
