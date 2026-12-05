ALTER TABLE tutorials ADD COLUMN creator_id INTEGER REFERENCES users(id) ON DELETE SET NULL;
ALTER TABLE tutorials ADD COLUMN cover_url TEXT;
ALTER TABLE tutorials ADD COLUMN publication_status TEXT NOT NULL DEFAULT 'approved'
  CHECK (publication_status IN ('draft', 'pending', 'approved', 'rejected'));
ALTER TABLE tutorials ADD COLUMN rejection_reason TEXT;

ALTER TABLE articles ADD COLUMN creator_id INTEGER REFERENCES users(id) ON DELETE SET NULL;
ALTER TABLE articles ADD COLUMN publication_status TEXT NOT NULL DEFAULT 'approved'
  CHECK (publication_status IN ('draft', 'pending', 'approved', 'rejected'));
ALTER TABLE articles ADD COLUMN rejection_reason TEXT;

UPDATE articles SET creator_id = author_id
 WHERE creator_id IS NULL AND author_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_tutorials_creator_status
  ON tutorials(creator_id, publication_status);
CREATE INDEX IF NOT EXISTS idx_articles_creator_status
  ON articles(creator_id, publication_status);

DROP TRIGGER IF EXISTS trg_search_tutorials_ai;
CREATE TRIGGER trg_search_tutorials_ai AFTER INSERT ON tutorials
BEGIN
  INSERT OR REPLACE INTO search_index(rowid, title, body, kind, ref_id)
  SELECT NEW.id * 8 + 3, NEW.title, COALESCE(NEW.summary, ''), 'tutorial', NEW.id
  WHERE NEW.publication_status = 'approved';
END;

DROP TRIGGER IF EXISTS trg_search_tutorials_au;
CREATE TRIGGER trg_search_tutorials_au
AFTER UPDATE OF title, summary, publication_status ON tutorials
BEGIN
  DELETE FROM search_index WHERE rowid = OLD.id * 8 + 3;
  INSERT OR REPLACE INTO search_index(rowid, title, body, kind, ref_id)
  SELECT NEW.id * 8 + 3, NEW.title, COALESCE(NEW.summary, ''), 'tutorial', NEW.id
  WHERE NEW.publication_status = 'approved';
END;

DROP TRIGGER IF EXISTS trg_search_articles_ai;
CREATE TRIGGER trg_search_articles_ai AFTER INSERT ON articles
BEGIN
  INSERT OR REPLACE INTO search_index(rowid, title, body, kind, ref_id)
  SELECT NEW.id * 8 + 4, NEW.title, COALESCE(NEW.excerpt, ''), 'artikel', NEW.id
  WHERE NEW.publication_status = 'approved';
END;

DROP TRIGGER IF EXISTS trg_search_articles_au;
CREATE TRIGGER trg_search_articles_au
AFTER UPDATE OF title, excerpt, publication_status ON articles
BEGIN
  DELETE FROM search_index WHERE rowid = OLD.id * 8 + 4;
  INSERT OR REPLACE INTO search_index(rowid, title, body, kind, ref_id)
  SELECT NEW.id * 8 + 4, NEW.title, COALESCE(NEW.excerpt, ''), 'artikel', NEW.id
  WHERE NEW.publication_status = 'approved';
END;

DELETE FROM search_index WHERE kind IN ('tutorial', 'artikel');
INSERT OR REPLACE INTO search_index(rowid, title, body, kind, ref_id)
SELECT id * 8 + 3, title, COALESCE(summary, ''), 'tutorial', id
  FROM tutorials WHERE publication_status = 'approved';
INSERT OR REPLACE INTO search_index(rowid, title, body, kind, ref_id)
SELECT id * 8 + 4, title, COALESCE(excerpt, ''), 'artikel', id
  FROM articles WHERE publication_status = 'approved';
