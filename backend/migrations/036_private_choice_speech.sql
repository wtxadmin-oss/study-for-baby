-- Private-server choice speech is distinct from both own-computer choice
-- speech and ungraded private-server speech. No existing consent is inherited.
ALTER TABLE learners ADD COLUMN private_choice_speech_consent boolean NOT NULL DEFAULT false;
ALTER TABLE learners ADD COLUMN private_choice_speech_generation bigint NOT NULL DEFAULT 0;
CREATE TABLE private_choice_speech_tickets (
    session_id uuid PRIMARY KEY REFERENCES classrooms(session_id) ON DELETE CASCADE,
    ticket_hash text NOT NULL UNIQUE,
    guardian_session_hash text NOT NULL REFERENCES family_sessions(token_hash) ON DELETE CASCADE,
    browser_token_hash text NOT NULL,
    activity_id text NOT NULL,
    expires_at timestamptz NOT NULL
);
CREATE INDEX private_choice_speech_ticket_guardian_idx ON private_choice_speech_tickets(guardian_session_hash);
