ALTER TABLE classroom_events ADD COLUMN competency_id uuid REFERENCES knowledge_entries(id);
CREATE INDEX classroom_events_competency_id_idx ON classroom_events(competency_id) WHERE competency_id IS NOT NULL;
