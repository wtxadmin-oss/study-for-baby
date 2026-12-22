ALTER TABLE learners ADD COLUMN media_consent boolean NOT NULL DEFAULT false;
ALTER TABLE learner_reviews ADD COLUMN retake_session_id uuid UNIQUE REFERENCES classrooms(session_id) ON DELETE SET NULL;
