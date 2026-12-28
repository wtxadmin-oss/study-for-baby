-- Reserve each provider attempt before egress. No page text, identifiers from
-- the uploaded PDF, model response or API credential belongs in this ledger.
CREATE TABLE family_reader_suggestion_requests (
    id uuid PRIMARY KEY,
    family_id uuid NOT NULL REFERENCES families(id) ON DELETE CASCADE,
    requested_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    lease_until timestamptz NOT NULL,
    finished_at timestamptz
);
CREATE INDEX family_reader_suggestion_family_date
    ON family_reader_suggestion_requests(family_id, requested_at DESC);
