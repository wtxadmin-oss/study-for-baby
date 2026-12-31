-- Immutable guardian-reviewed, bounded original speech companion.
CREATE TABLE family_unit_voice (
    id uuid PRIMARY KEY,
    asset_id uuid NOT NULL REFERENCES family_media(id) ON DELETE CASCADE,
    source_sha256 text NOT NULL CHECK(source_sha256 ~ '^[a-f0-9]{64}$'),
    digest text NOT NULL CHECK(digest ~ '^[a-f0-9]{64}$'),
    snapshot jsonb NOT NULL,
    UNIQUE(asset_id,digest)
);
