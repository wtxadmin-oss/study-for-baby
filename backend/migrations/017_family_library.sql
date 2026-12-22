CREATE TABLE family_textbooks (
    id uuid PRIMARY KEY,
    family_id uuid NOT NULL REFERENCES families(id) ON DELETE CASCADE,
    title text NOT NULL,
    edition text NOT NULL,
    level text NOT NULL,
    source_url text NOT NULL,
    summary text NOT NULL,
    source_kind text NOT NULL CHECK(source_kind IN ('publisher','web')),
    study_topics text[] NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(family_id, source_url)
);
CREATE TABLE family_textbook_candidates (
    token_hash text PRIMARY KEY,
    family_id uuid NOT NULL REFERENCES families(id) ON DELETE CASCADE,
    candidate jsonb NOT NULL,
    expires_at timestamptz NOT NULL
);
CREATE INDEX family_textbook_candidate_family_expiry_idx ON family_textbook_candidates (family_id, expires_at);
