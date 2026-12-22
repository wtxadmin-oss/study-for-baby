ALTER TABLE course_versions ADD COLUMN release_channel text NOT NULL DEFAULT 'formal'
    CHECK(release_channel IN ('test','gray','formal'));
CREATE TABLE course_reviews (
    id uuid PRIMARY KEY, course_id text NOT NULL, base_version integer NOT NULL,
    draft jsonb NOT NULL, preparation_id uuid REFERENCES knowledge_preparations(id),
    rehearsal jsonb NOT NULL, status text NOT NULL DEFAULT 'pending'
        CHECK(status IN ('pending','approved','rejected')),
    review_note text, created_at timestamptz NOT NULL DEFAULT now(), reviewed_at timestamptz
);
CREATE TABLE course_review_releases (
    review_id uuid NOT NULL REFERENCES course_reviews(id), channel text NOT NULL
        CHECK(channel IN ('test','gray','formal')),
    course_id text NOT NULL, version integer NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(review_id,channel), FOREIGN KEY(course_id,version) REFERENCES course_versions(course_id,version)
);
ALTER TABLE classroom_invitations ADD COLUMN release_version integer;
ALTER TABLE classroom_invitations ADD FOREIGN KEY(course_id,release_version) REFERENCES course_versions(course_id,version);
