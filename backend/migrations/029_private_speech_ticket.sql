-- Own-computer consent may not be silently promoted to server processing.
ALTER TABLE learners ADD COLUMN private_speech_consent boolean NOT NULL DEFAULT false;
CREATE TABLE private_speech_tickets (
    session_id uuid PRIMARY KEY REFERENCES classrooms(session_id) ON DELETE CASCADE,
    ticket_hash text NOT NULL UNIQUE,
    guardian_session_hash text NOT NULL REFERENCES family_sessions(token_hash) ON DELETE CASCADE,
    browser_token_hash text NOT NULL,
    activity_id text NOT NULL,
    expires_at timestamptz NOT NULL
);
CREATE INDEX private_speech_ticket_guardian_idx ON private_speech_tickets(guardian_session_hash);
