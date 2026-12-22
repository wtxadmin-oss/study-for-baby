CREATE TABLE family_media (
    id uuid PRIMARY KEY,
    family_id uuid NOT NULL REFERENCES families(id) ON DELETE CASCADE,
    name text NOT NULL,
    mime text NOT NULL CHECK(mime IN ('video/mp4','video/webm','audio/wav','audio/mpeg','image/png','image/jpeg','image/webp')),
    size integer NOT NULL CHECK(size BETWEEN 1 AND 31457280),
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX family_media_family_date ON family_media(family_id,created_at DESC);
