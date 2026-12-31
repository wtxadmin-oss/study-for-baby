-- Invalidate an ungraded recording/draft across consent withdrawal and
-- re-authorization, not merely across a false permission at response time.
ALTER TABLE learners ADD COLUMN local_speech_generation bigint NOT NULL DEFAULT 0;
ALTER TABLE learners ADD COLUMN private_speech_generation bigint NOT NULL DEFAULT 0;
