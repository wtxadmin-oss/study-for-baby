-- Named staff are opt-in; legacy review history remains unattributed.
CREATE TABLE staff_accounts (
    id uuid PRIMARY KEY,
    alias text NOT NULL CHECK (length(alias) BETWEEN 1 AND 60),
    role text NOT NULL CHECK (role IN ('editor','reviewer')),
    credential_hash text NOT NULL UNIQUE,
    created_at timestamptz NOT NULL DEFAULT now(),
    revoked_at timestamptz
);
CREATE UNIQUE INDEX staff_account_alias_idx ON staff_accounts(lower(alias));
CREATE TABLE staff_sessions (
    token_hash text PRIMARY KEY,
    staff_id uuid NOT NULL REFERENCES staff_accounts(id) ON DELETE CASCADE,
    expires_at timestamptz NOT NULL
);
CREATE INDEX staff_session_owner_idx ON staff_sessions(staff_id);
ALTER TABLE course_reviews ADD COLUMN submitted_by_staff_id uuid REFERENCES staff_accounts(id);
ALTER TABLE course_reviews ADD COLUMN decided_by_staff_id uuid REFERENCES staff_accounts(id);
ALTER TABLE course_review_releases ADD COLUMN released_by_staff_id uuid REFERENCES staff_accounts(id);
