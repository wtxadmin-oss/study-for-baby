-- Unfinished private visual lesson input; independent of published courses.
CREATE TABLE family_visual_drafts (
    asset_id uuid PRIMARY KEY REFERENCES family_media(id) ON DELETE CASCADE,
    source_sha256 text NOT NULL CHECK(source_sha256 ~ '^[a-f0-9]{64}$'),
    kind text NOT NULL CHECK(kind IN ('image','scene')),
    revision integer NOT NULL CHECK(revision > 0),
    draft jsonb NOT NULL CHECK(jsonb_typeof(draft) = 'object'),
    updated_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);
