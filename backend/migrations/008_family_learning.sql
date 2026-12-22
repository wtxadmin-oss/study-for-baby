CREATE TABLE families (id uuid PRIMARY KEY, credential_hash text NOT NULL UNIQUE, created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE family_sessions (token_hash text PRIMARY KEY, family_id uuid NOT NULL REFERENCES families(id) ON DELETE CASCADE, expires_at timestamptz NOT NULL);
CREATE TABLE learners (id uuid PRIMARY KEY, family_id uuid NOT NULL REFERENCES families(id) ON DELETE CASCADE, label text NOT NULL, consent_at timestamptz NOT NULL DEFAULT now());
ALTER TABLE classrooms ADD COLUMN learner_id uuid REFERENCES learners(id);
CREATE INDEX classroom_learner_idx ON classrooms(learner_id);
CREATE TABLE learner_reviews (id uuid PRIMARY KEY, learner_id uuid NOT NULL REFERENCES learners(id) ON DELETE CASCADE, session_id uuid NOT NULL REFERENCES classrooms(session_id) ON DELETE CASCADE, delay_days int NOT NULL CHECK(delay_days IN (1,7)), due_at timestamptz NOT NULL, UNIQUE(session_id,delay_days));
