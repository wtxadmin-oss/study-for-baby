-- Stable server-only entropy for recovering a lost invitation acknowledgement.
-- A legacy redeemed invitation has no linked classroom and remains one-use.
ALTER TABLE classroom_invitations
    ADD COLUMN opening_seed text NOT NULL DEFAULT
        (replace(gen_random_uuid()::text, '-', '') || replace(gen_random_uuid()::text, '-', '')),
    ADD COLUMN opened_session_id uuid REFERENCES classrooms(session_id) ON DELETE SET NULL,
    ADD CHECK (opened_session_id IS NULL OR redeemed_at IS NOT NULL);
CREATE INDEX classroom_invitation_opened_session_idx ON classroom_invitations(opened_session_id)
    WHERE opened_session_id IS NOT NULL;
