-- Local microphone permission is distinct from external/cloud media permission.
ALTER TABLE learners ADD COLUMN local_speech_consent boolean NOT NULL DEFAULT false;
