ALTER TABLE products ADD COLUMN creator_id INTEGER REFERENCES users(id) ON DELETE SET NULL;
ALTER TABLE products ADD COLUMN publication_status TEXT NOT NULL DEFAULT 'approved'
  CHECK (publication_status IN ('draft', 'pending', 'approved', 'rejected'));
ALTER TABLE products ADD COLUMN rejection_reason TEXT;

UPDATE products
   SET creator_id = (SELECT c.creator_id FROM courses c WHERE c.id = products.course_id)
 WHERE creator_id IS NULL AND course_id IS NOT NULL
   AND EXISTS (SELECT 1 FROM courses c WHERE c.id = products.course_id AND c.creator_id IS NOT NULL);

CREATE TABLE IF NOT EXISTS product_images (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
  image_url TEXT NOT NULL,
  sort_order INTEGER NOT NULL DEFAULT 0 CHECK (sort_order >= 0),
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_products_creator_status ON products(creator_id, publication_status);
CREATE INDEX IF NOT EXISTS idx_product_images_product ON product_images(product_id, sort_order, id);

DROP TRIGGER IF EXISTS trg_search_products_ai;
CREATE TRIGGER trg_search_products_ai AFTER INSERT ON products
BEGIN
  INSERT OR REPLACE INTO search_index(rowid, title, body, kind, ref_id)
  SELECT NEW.id * 8 + 2, NEW.name, COALESCE(NEW.description, ''), 'produk', NEW.id
  WHERE NEW.is_active = 1 AND NEW.publication_status = 'approved'
    AND (NEW.product_type != 'course' OR NEW.course_id IS NULL OR EXISTS
         (SELECT 1 FROM courses c WHERE c.id = NEW.course_id
          AND c.is_published = 1 AND c.publication_status = 'approved'));
END;

DROP TRIGGER IF EXISTS trg_search_products_au;
CREATE TRIGGER trg_search_products_au
AFTER UPDATE OF name, description, is_active, publication_status, product_type, course_id ON products
BEGIN
  DELETE FROM search_index WHERE rowid = OLD.id * 8 + 2;
  INSERT OR REPLACE INTO search_index(rowid, title, body, kind, ref_id)
  SELECT NEW.id * 8 + 2, NEW.name, COALESCE(NEW.description, ''), 'produk', NEW.id
  WHERE NEW.is_active = 1 AND NEW.publication_status = 'approved'
    AND (NEW.product_type != 'course' OR NEW.course_id IS NULL OR EXISTS
         (SELECT 1 FROM courses c WHERE c.id = NEW.course_id
          AND c.is_published = 1 AND c.publication_status = 'approved'));
END;

DROP TRIGGER IF EXISTS trg_search_course_products_au;
CREATE TRIGGER trg_search_course_products_au
AFTER UPDATE OF is_published, publication_status ON courses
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
     AND NEW.is_published = 1 AND NEW.publication_status = 'approved';
END;

DELETE FROM search_index WHERE kind = 'produk';
INSERT OR REPLACE INTO search_index(rowid, title, body, kind, ref_id)
SELECT p.id * 8 + 2, p.name, COALESCE(p.description, ''), 'produk', p.id
  FROM products p
 WHERE p.is_active = 1 AND p.publication_status = 'approved'
   AND (p.product_type != 'course' OR p.course_id IS NULL OR EXISTS
        (SELECT 1 FROM courses c WHERE c.id = p.course_id
         AND c.is_published = 1 AND c.publication_status = 'approved'));
