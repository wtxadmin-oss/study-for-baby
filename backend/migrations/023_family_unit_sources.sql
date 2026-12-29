-- Immutable paired unit source manifests, not course versions or evidence.
CREATE TABLE family_unit_sources (
    id uuid PRIMARY KEY,
    family_id uuid NOT NULL REFERENCES families(id) ON DELETE CASCADE,
    digest text NOT NULL CHECK(digest ~ '^[a-f0-9]{64}$'),
    manifest jsonb NOT NULL CHECK(jsonb_typeof(manifest) = 'object'),
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(family_id,digest)
);
CREATE INDEX family_unit_sources_family_date ON family_unit_sources(family_id,created_at DESC);
