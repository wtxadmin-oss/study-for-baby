CREATE TABLE teaching_materials (
    id text PRIMARY KEY,
    name text NOT NULL,
    kind text NOT NULL CHECK (kind IN ('image','audio')),
    mime text NOT NULL,
    size_bytes integer NOT NULL,
    revision integer NOT NULL CHECK(revision > 0),
    status text NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','approved','archived')),
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);