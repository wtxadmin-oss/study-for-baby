ALTER TABLE course_versions ADD COLUMN knowledge_preparation_id uuid REFERENCES knowledge_preparations(id);
