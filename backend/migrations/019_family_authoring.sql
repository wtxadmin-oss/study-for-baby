ALTER TABLE authoring_jobs ADD COLUMN family_id uuid REFERENCES families(id);
ALTER TABLE course_versions DROP CONSTRAINT course_versions_release_channel_check;
ALTER TABLE course_versions ADD CONSTRAINT course_versions_release_channel_check
    CHECK(release_channel IN ('test','gray','formal','family'));
CREATE TABLE family_courses (
    family_id uuid NOT NULL REFERENCES families(id),
    course_id text PRIMARY KEY,
    version integer NOT NULL,
    job_id uuid NOT NULL UNIQUE REFERENCES authoring_jobs(id),
    source_snapshot jsonb NOT NULL,
    FOREIGN KEY(course_id,version) REFERENCES course_versions(course_id,version)
);
CREATE INDEX family_courses_owner ON family_courses(family_id);
INSERT INTO knowledge_entries(id,kind,term,meaning,metadata,status) VALUES
('48ce3822-2790-4bf8-8612-0ca113540011','competency','Ball picture recognition','球的图片识别','{"word":"Ball","assessment":"picture"}','approved'),
('48ce3822-2790-4bf8-8612-0ca113540012','competency','Car picture recognition','汽车的图片识别','{"word":"Car","assessment":"picture"}','approved'),
('48ce3822-2790-4bf8-8612-0ca113540013','competency','Red picture recognition','红色的图片识别','{"word":"Red","assessment":"picture"}','approved'),
('48ce3822-2790-4bf8-8612-0ca113540014','competency','Book picture recognition','书的图片识别','{"word":"Book","assessment":"picture"}','approved'),
('48ce3822-2790-4bf8-8612-0ca113540015','competency','Pencil picture recognition','铅笔的图片识别','{"word":"Pencil","assessment":"picture"}','approved');
