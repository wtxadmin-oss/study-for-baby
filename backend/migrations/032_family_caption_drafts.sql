-- Private unfinished caption input, scoped to an exact original and track.
CREATE TABLE family_caption_drafts (
    asset_id uuid NOT NULL REFERENCES family_media(id) ON DELETE CASCADE,
    track integer NOT NULL CHECK(track BETWEEN 0 AND 7),
    source_sha256 text NOT NULL CHECK(source_sha256 ~ '^[a-f0-9]{64}$'),
    track_sha text NOT NULL CHECK(track_sha ~ '^[a-f0-9]{64}$'),
    revision integer NOT NULL CHECK(revision BETWEEN 1 AND 2147483646),
    draft jsonb NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(asset_id,track)
);
