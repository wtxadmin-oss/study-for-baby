-- Private, incomplete work in progress; never a course or evidence.
-- Ownership is derived from the immutable parent manifest, not client input.
CREATE TABLE family_unit_drafts (
    manifest_id uuid PRIMARY KEY REFERENCES family_unit_sources(id) ON DELETE CASCADE,
    manifest_digest text NOT NULL CHECK(manifest_digest ~ '^[a-f0-9]{64}$'),
    revision integer NOT NULL CHECK(revision > 0),
    draft jsonb NOT NULL CHECK(jsonb_typeof(draft) = 'object'),
    updated_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);
