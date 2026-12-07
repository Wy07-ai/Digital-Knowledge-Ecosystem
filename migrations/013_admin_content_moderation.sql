ALTER TABLE products ADD COLUMN moderation_status TEXT NOT NULL DEFAULT 'visible'
  CHECK (moderation_status IN ('visible', 'hidden', 'deleted'));
ALTER TABLE products ADD COLUMN moderation_reason TEXT;
ALTER TABLE courses ADD COLUMN moderation_status TEXT NOT NULL DEFAULT 'visible'
  CHECK (moderation_status IN ('visible', 'hidden', 'deleted'));
ALTER TABLE courses ADD COLUMN moderation_reason TEXT;
ALTER TABLE lessons ADD COLUMN moderation_status TEXT NOT NULL DEFAULT 'visible'
  CHECK (moderation_status IN ('visible', 'hidden', 'deleted'));
ALTER TABLE lessons ADD COLUMN moderation_reason TEXT;
ALTER TABLE tutorials ADD COLUMN moderation_status TEXT NOT NULL DEFAULT 'visible'
  CHECK (moderation_status IN ('visible', 'hidden', 'deleted'));
ALTER TABLE tutorials ADD COLUMN moderation_reason TEXT;
ALTER TABLE articles ADD COLUMN moderation_status TEXT NOT NULL DEFAULT 'visible'
  CHECK (moderation_status IN ('visible', 'hidden', 'deleted'));
ALTER TABLE articles ADD COLUMN moderation_reason TEXT;
ALTER TABLE threads ADD COLUMN moderation_status TEXT NOT NULL DEFAULT 'visible'
  CHECK (moderation_status IN ('visible', 'hidden', 'deleted'));
ALTER TABLE threads ADD COLUMN moderation_reason TEXT;
ALTER TABLE posts ADD COLUMN moderation_status TEXT NOT NULL DEFAULT 'visible'
  CHECK (moderation_status IN ('visible', 'hidden', 'deleted'));
ALTER TABLE posts ADD COLUMN moderation_reason TEXT;
ALTER TABLE content_documents ADD COLUMN moderation_status TEXT NOT NULL DEFAULT 'visible'
  CHECK (moderation_status IN ('visible', 'hidden', 'deleted'));
ALTER TABLE content_documents ADD COLUMN moderation_reason TEXT;

CREATE INDEX IF NOT EXISTS idx_products_moderation ON products(moderation_status, created_at);
CREATE INDEX IF NOT EXISTS idx_courses_moderation ON courses(moderation_status, created_at);
CREATE INDEX IF NOT EXISTS idx_lessons_moderation ON lessons(course_id, moderation_status);
CREATE INDEX IF NOT EXISTS idx_tutorials_moderation ON tutorials(moderation_status, created_at);
CREATE INDEX IF NOT EXISTS idx_articles_moderation ON articles(moderation_status, published_at);
CREATE INDEX IF NOT EXISTS idx_threads_moderation ON threads(moderation_status, created_at);
CREATE INDEX IF NOT EXISTS idx_posts_moderation ON posts(thread_id, moderation_status, created_at);
CREATE INDEX IF NOT EXISTS idx_documents_moderation ON content_documents(moderation_status, updated_at);

DROP TRIGGER IF EXISTS trg_search_courses_ai;
DROP TRIGGER IF EXISTS trg_search_courses_au;
DROP TRIGGER IF EXISTS trg_search_products_ai;
DROP TRIGGER IF EXISTS trg_search_products_au;
DROP TRIGGER IF EXISTS trg_search_course_products_au;
DROP TRIGGER IF EXISTS trg_search_tutorials_ai;
DROP TRIGGER IF EXISTS trg_search_tutorials_au;
DROP TRIGGER IF EXISTS trg_search_articles_ai;
DROP TRIGGER IF EXISTS trg_search_articles_au;
DROP TRIGGER IF EXISTS trg_search_threads_ai;
DROP TRIGGER IF EXISTS trg_search_threads_au;

CREATE TRIGGER IF NOT EXISTS trg_search_courses_ai AFTER INSERT ON courses
BEGIN
  INSERT OR REPLACE INTO search_index(rowid, title, body, kind, ref_id)
  SELECT NEW.id * 8 + 1, NEW.title, COALESCE(NEW.description, ''), 'kelas', NEW.id
  WHERE NEW.is_published = 1 AND NEW.publication_status = 'approved'
    AND NEW.moderation_status = 'visible';
END;

CREATE TRIGGER IF NOT EXISTS trg_search_courses_au
AFTER UPDATE OF title, description, is_published, publication_status, moderation_status ON courses
BEGIN
  DELETE FROM search_index WHERE rowid = OLD.id * 8 + 1;
  INSERT OR REPLACE INTO search_index(rowid, title, body, kind, ref_id)
  SELECT NEW.id * 8 + 1, NEW.title, COALESCE(NEW.description, ''), 'kelas', NEW.id
  WHERE NEW.is_published = 1 AND NEW.publication_status = 'approved'
    AND NEW.moderation_status = 'visible';
END;

CREATE TRIGGER IF NOT EXISTS trg_search_products_ai AFTER INSERT ON products
BEGIN
  INSERT OR REPLACE INTO search_index(rowid, title, body, kind, ref_id)
  SELECT NEW.id * 8 + 2, NEW.name, COALESCE(NEW.description, ''), 'produk', NEW.id
  WHERE NEW.is_active = 1 AND NEW.publication_status = 'approved'
    AND NEW.moderation_status = 'visible'
    AND (NEW.product_type != 'course' OR NEW.course_id IS NULL OR EXISTS
         (SELECT 1 FROM courses c WHERE c.id = NEW.course_id
          AND c.is_published = 1 AND c.publication_status = 'approved'
          AND c.moderation_status = 'visible'));
END;

CREATE TRIGGER IF NOT EXISTS trg_search_products_au
AFTER UPDATE OF name, description, is_active, publication_status, product_type, course_id, moderation_status ON products
BEGIN
  DELETE FROM search_index WHERE rowid = OLD.id * 8 + 2;
  INSERT OR REPLACE INTO search_index(rowid, title, body, kind, ref_id)
  SELECT NEW.id * 8 + 2, NEW.name, COALESCE(NEW.description, ''), 'produk', NEW.id
  WHERE NEW.is_active = 1 AND NEW.publication_status = 'approved'
    AND NEW.moderation_status = 'visible'
    AND (NEW.product_type != 'course' OR NEW.course_id IS NULL OR EXISTS
         (SELECT 1 FROM courses c WHERE c.id = NEW.course_id
          AND c.is_published = 1 AND c.publication_status = 'approved'
          AND c.moderation_status = 'visible'));
END;

CREATE TRIGGER IF NOT EXISTS trg_search_course_products_au
AFTER UPDATE OF is_published, publication_status, moderation_status ON courses
BEGIN
  DELETE FROM search_index
   WHERE kind = 'produk' AND ref_id IN (
     SELECT id FROM products WHERE product_type = 'course' AND course_id = NEW.id
   );
  INSERT OR REPLACE INTO search_index(rowid, title, body, kind, ref_id)
  SELECT p.id * 8 + 2, p.name, COALESCE(p.description, ''), 'produk', p.id
    FROM products p
   WHERE p.product_type = 'course' AND p.course_id = NEW.id
     AND p.is_active = 1 AND p.publication_status = 'approved'
     AND p.moderation_status = 'visible' AND NEW.is_published = 1
     AND NEW.publication_status = 'approved' AND NEW.moderation_status = 'visible';
END;

CREATE TRIGGER IF NOT EXISTS trg_search_tutorials_ai AFTER INSERT ON tutorials
BEGIN
  INSERT OR REPLACE INTO search_index(rowid, title, body, kind, ref_id)
  SELECT NEW.id * 8 + 3, NEW.title, COALESCE(NEW.summary, ''), 'tutorial', NEW.id
  WHERE NEW.publication_status = 'approved' AND NEW.moderation_status = 'visible';
END;

CREATE TRIGGER IF NOT EXISTS trg_search_tutorials_au
AFTER UPDATE OF title, summary, publication_status, moderation_status ON tutorials
BEGIN
  DELETE FROM search_index WHERE rowid = OLD.id * 8 + 3;
  INSERT OR REPLACE INTO search_index(rowid, title, body, kind, ref_id)
  SELECT NEW.id * 8 + 3, NEW.title, COALESCE(NEW.summary, ''), 'tutorial', NEW.id
  WHERE NEW.publication_status = 'approved' AND NEW.moderation_status = 'visible';
END;

CREATE TRIGGER IF NOT EXISTS trg_search_articles_ai AFTER INSERT ON articles
BEGIN
  INSERT OR REPLACE INTO search_index(rowid, title, body, kind, ref_id)
  SELECT NEW.id * 8 + 4, NEW.title, COALESCE(NEW.excerpt, ''), 'artikel', NEW.id
  WHERE NEW.publication_status = 'approved' AND NEW.moderation_status = 'visible';
END;

CREATE TRIGGER IF NOT EXISTS trg_search_articles_au
AFTER UPDATE OF title, excerpt, publication_status, moderation_status ON articles
BEGIN
  DELETE FROM search_index WHERE rowid = OLD.id * 8 + 4;
  INSERT OR REPLACE INTO search_index(rowid, title, body, kind, ref_id)
  SELECT NEW.id * 8 + 4, NEW.title, COALESCE(NEW.excerpt, ''), 'artikel', NEW.id
  WHERE NEW.publication_status = 'approved' AND NEW.moderation_status = 'visible';
END;

CREATE TRIGGER IF NOT EXISTS trg_search_threads_ai AFTER INSERT ON threads
BEGIN
  INSERT OR REPLACE INTO search_index(rowid, title, body, kind, ref_id)
  SELECT NEW.id * 8 + 5, NEW.title, COALESCE(NEW.body, ''), 'topik', NEW.id
  WHERE NEW.moderation_status = 'visible';
END;

CREATE TRIGGER IF NOT EXISTS trg_search_threads_au
AFTER UPDATE OF title, body, moderation_status ON threads
BEGIN
  DELETE FROM search_index WHERE rowid = OLD.id * 8 + 5;
  INSERT OR REPLACE INTO search_index(rowid, title, body, kind, ref_id)
  SELECT NEW.id * 8 + 5, NEW.title, COALESCE(NEW.body, ''), 'topik', NEW.id
  WHERE NEW.moderation_status = 'visible';
END;
