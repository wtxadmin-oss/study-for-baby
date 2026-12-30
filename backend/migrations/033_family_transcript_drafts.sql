-- Private unfinished transcript input; only fixed locators and guardian edits.
CREATE TABLE family_transcript_drafts (
    asset_id uuid NOT NULL REFERENCES family_media(id) ON DELETE CASCADE,
    track integer NOT NULL CHECK(track BETWEEN 0 AND 7),
    selection text NOT NULL CHECK(length(selection) BETWEEN 4 AND 64),
    source_sha256 text NOT NULL CHECK(source_sha256 ~ '^[a-f0-9]{64}$'),
    track_sha text NOT NULL CHECK(track_sha ~ '^[a-f0-9]{64}$'),
    revision integer NOT NULL CHECK(revision BETWEEN 1 AND 2147483646),
    draft jsonb NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(asset_id,track,selection)
);
