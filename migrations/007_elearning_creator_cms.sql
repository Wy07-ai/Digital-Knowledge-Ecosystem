ALTER TABLE courses ADD COLUMN creator_id INTEGER REFERENCES users(id) ON DELETE SET NULL;
ALTER TABLE courses ADD COLUMN publication_status TEXT NOT NULL DEFAULT 'approved'
  CHECK (publication_status IN ('draft', 'pending', 'approved', 'rejected'));
ALTER TABLE courses ADD COLUMN rejection_reason TEXT;
ALTER TABLE lessons ADD COLUMN image_url TEXT;
CREATE INDEX IF NOT EXISTS idx_courses_creator_status ON courses(creator_id, publication_status);
