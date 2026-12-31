-- Rolling private guardian source OCR attempt budgets; no source content or OCR text.
CREATE TABLE family_reader_ocr_attempts (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    family_id uuid NOT NULL REFERENCES families(id) ON DELETE CASCADE,
    attempted_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX family_reader_ocr_attempt_time ON family_reader_ocr_attempts(attempted_at);
CREATE INDEX family_reader_ocr_attempt_family ON family_reader_ocr_attempts(family_id,attempted_at);
