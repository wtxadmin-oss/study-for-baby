-- Separate guardian opt-in for local spoken text-choice confirmation.
ALTER TABLE learners ADD COLUMN choice_speech_consent boolean NOT NULL DEFAULT false;
