ALTER TABLE course_versions
    ADD COLUMN flow text NOT NULL DEFAULT 'single' CHECK (flow IN ('single', 'full'));

ALTER TABLE classrooms DROP CONSTRAINT classrooms_phase_check;
ALTER TABLE classrooms ADD CONSTRAINT classrooms_phase_check
    CHECK (phase IN ('demo', 'vision', 'picture', 'transfer', 'done'));

ALTER TABLE classroom_events ADD COLUMN stage text
    CHECK (stage IN ('demo', 'vision', 'picture', 'transfer'));
UPDATE classroom_events SET stage = CASE
    WHEN input->>'kind' = 'picture' THEN 'picture'
    WHEN input->>'kind' IN ('vision', 'camera_unavailable', 'timeout') THEN 'vision'
    ELSE NULL END;
