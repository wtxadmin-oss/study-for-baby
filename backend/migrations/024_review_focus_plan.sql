-- Pinned remedial focus for new retakes only. Historical reviews are untouched.
ALTER TABLE learner_reviews ADD COLUMN focus_plan jsonb
    CHECK(focus_plan IS NULL OR jsonb_typeof(focus_plan)='object');
