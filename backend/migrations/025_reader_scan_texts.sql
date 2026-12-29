-- Current guardian-reviewed transcription of a physical, immutable reader page.
-- Queued and published courses pin the exact reviewed text independently.
CREATE TABLE family_reader_scan_texts (
    reader_id uuid NOT NULL REFERENCES family_readers(id) ON DELETE CASCADE,
    page integer NOT NULL CHECK(page BETWEEN 1 AND 40),
    text text NOT NULL CHECK(char_length(text) BETWEEN 1 AND 1800),
    reviewed_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(reader_id,page)
);
