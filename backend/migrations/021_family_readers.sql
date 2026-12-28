CREATE TABLE family_readers (
    id uuid PRIMARY KEY,
    family_id uuid NOT NULL REFERENCES families(id) ON DELETE CASCADE,
    title text NOT NULL CHECK(char_length(title) BETWEEN 1 AND 100),
    sha256 text NOT NULL CHECK(sha256 ~ '^[a-f0-9]{64}$'),
    size integer NOT NULL CHECK(size BETWEEN 1 AND 8388608),
    page_count integer NOT NULL CHECK(page_count BETWEEN 1 AND 40),
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(family_id,sha256)
);
CREATE INDEX family_readers_family_date ON family_readers(family_id,created_at DESC);
