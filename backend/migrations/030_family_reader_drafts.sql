-- Drafts are private unfinished input, not approved courses or learner evidence.
-- Each exact original reader and selected inclusive PDF page range is independent.
CREATE TABLE family_reader_drafts (
    reader_id uuid NOT NULL REFERENCES family_readers(id) ON DELETE CASCADE,
    source_sha256 text NOT NULL CHECK(source_sha256 ~ '^[a-f0-9]{64}$'),
    first_page integer NOT NULL CHECK(first_page BETWEEN 1 AND 40),
    last_page integer NOT NULL CHECK(last_page BETWEEN first_page AND 40),
    revision integer NOT NULL CHECK(revision > 0),
    draft jsonb NOT NULL CHECK(jsonb_typeof(draft) = 'object'),
    updated_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(reader_id,first_page,last_page)
);
