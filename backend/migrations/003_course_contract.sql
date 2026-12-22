ALTER TABLE course_versions ADD COLUMN definition jsonb;
ALTER TABLE course_versions DROP CONSTRAINT course_versions_flow_check;
ALTER TABLE course_versions ADD CONSTRAINT course_versions_flow_check
    CHECK (flow IN ('single', 'full', 'picture'));

-- NULL preserves existing in-progress sessions exactly as previously issued.
ALTER TABLE classrooms ADD COLUMN browser_token_hash text;
