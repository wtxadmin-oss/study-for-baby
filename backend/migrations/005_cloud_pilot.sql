CREATE TABLE studio_sessions (
    token_hash text PRIMARY KEY,
    expires_at timestamptz NOT NULL
);
CREATE TABLE classroom_invitations (
    token_hash text PRIMARY KEY,
    course_id text NOT NULL,
    expires_at timestamptz NOT NULL,
    redeemed_at timestamptz
);
ALTER TABLE active_courses ADD COLUMN paused boolean NOT NULL DEFAULT false;
CREATE TABLE studio_drafts (
    course_id text PRIMARY KEY,
    revision integer NOT NULL CHECK (revision > 0),
    base_version integer NOT NULL CHECK (base_version >= 0),
    draft jsonb NOT NULL
);
