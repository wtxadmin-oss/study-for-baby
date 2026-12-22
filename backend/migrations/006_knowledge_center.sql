CREATE TABLE knowledge_documents (
    id uuid PRIMARY KEY,
    name text NOT NULL,
    sha256 text NOT NULL,
    object_key text NOT NULL,
    extension text NOT NULL,
    size_bytes integer NOT NULL CHECK(size_bytes > 0),
    revision integer NOT NULL DEFAULT 1 CHECK(revision > 0),
    status text NOT NULL CHECK(status IN ('queued','processing','ready','failed')),
    error text,
    claim uuid,
    lease_until timestamptz,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(name,sha256)
);
CREATE TABLE knowledge_sources (
    source_id uuid PRIMARY KEY,
    source_type text NOT NULL CHECK(source_type IN ('local','web')),
    document_id uuid REFERENCES knowledge_documents(id),
    revision integer,
    title text NOT NULL,
    text text NOT NULL,
    page integer,
    ordinal integer,
    url text,
    retrieved_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(document_id,revision,ordinal)
);
CREATE INDEX knowledge_sources_fts ON knowledge_sources USING gin(to_tsvector('simple',text));
CREATE TABLE knowledge_entries (
    id uuid PRIMARY KEY,
    kind text NOT NULL CHECK(kind IN ('word','sentence','competency','relationship')),
    term text NOT NULL,
    meaning text NOT NULL,
    metadata jsonb NOT NULL,
    source_ids uuid[] NOT NULL DEFAULT '{}',
    status text NOT NULL CHECK(status IN ('pending','approved','rejected')),
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE knowledge_preparations (
    id uuid PRIMARY KEY,
    course_id text NOT NULL,
    source_ids uuid[] NOT NULL,
    entry_ids uuid[] NOT NULL,
    draft jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);
INSERT INTO knowledge_entries(id,kind,term,meaning,metadata,status) VALUES
('48ce3822-2790-4bf8-8612-0ca113540001','word','Ball','球','{"category":"toys","level":"beginner","assets":["soccer-ball","playground-ball"]}','approved'),
('48ce3822-2790-4bf8-8612-0ca113540002','word','Car','汽车','{"category":"toys","level":"beginner","assets":["car","toy-truck"]}','approved'),
('48ce3822-2790-4bf8-8612-0ca113540003','word','Red','红色','{"category":"colors","level":"beginner","assets":["red-circle","red-square"]}','approved'),
('48ce3822-2790-4bf8-8612-0ca113540004','sentence','Show me ...','展示指令','{"slots":["Ball","Car","Red"]}','approved'),
('48ce3822-2790-4bf8-8612-0ca113540005','competency','Ball listening','听音辨认','{"word":"Ball","assessment":"listening"}','approved'),
('48ce3822-2790-4bf8-8612-0ca113540006','relationship','Red + Ball','红色的球','{"from":"Red","to":"Ball","relation":"describes"}','approved');
