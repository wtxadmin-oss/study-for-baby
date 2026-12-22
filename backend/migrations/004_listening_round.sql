ALTER TABLE classrooms DROP CONSTRAINT classrooms_phase_check;
ALTER TABLE classrooms ADD CONSTRAINT classrooms_phase_check
    CHECK (phase IN ('listening', 'listening_choice', 'demo', 'vision', 'picture', 'transfer', 'done'));

ALTER TABLE classroom_events DROP CONSTRAINT classroom_events_stage_check;
ALTER TABLE classroom_events ADD CONSTRAINT classroom_events_stage_check
    CHECK (stage IN ('listening', 'listening_choice', 'demo', 'vision', 'picture', 'transfer'));
