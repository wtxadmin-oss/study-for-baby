CREATE TABLE IF NOT EXISTS course_versions (
    course_id text NOT NULL,
    version integer NOT NULL CHECK (version > 0),
    step_id text NOT NULL,
    prompt text NOT NULL CHECK (length(trim(prompt)) BETWEEN 1 AND 160),
    timeout_seconds integer NOT NULL CHECK (timeout_seconds BETWEEN 1 AND 60),
    published_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (course_id, version)
);

CREATE TABLE IF NOT EXISTS active_courses (
    course_id text PRIMARY KEY,
    version integer NOT NULL,
    FOREIGN KEY (course_id, version) REFERENCES course_versions (course_id, version)
);

CREATE TABLE IF NOT EXISTS classrooms (
    session_id uuid PRIMARY KEY,
    course_id text NOT NULL,
    version integer NOT NULL,
    phase text NOT NULL CHECK (phase IN ('vision','picture','done')),
    result text,
    started_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at timestamptz NOT NULL,
    FOREIGN KEY (course_id, version) REFERENCES course_versions (course_id, version)
);

CREATE TABLE IF NOT EXISTS classroom_events (
    session_id uuid NOT NULL REFERENCES classrooms (session_id),
    event_id uuid NOT NULL,
    input jsonb NOT NULL,
    result text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (session_id, event_id)
);
