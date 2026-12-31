-- =====================================================================
-- Digital Knowledge Ecosystem (DKE) - schema.sql
-- Sumber: Project Blueprint, bagian 3.3 (Skema SQL / dasar Kamus Data)
-- Total: 28 tabel aplikasi dalam satu berkas SQLite (instance/dke.db), selain indeks FTS5.
--
-- Catatan:
--  * Seluruh CREATE memakai IF NOT EXISTS agar aman dijalankan ulang.
--  * courses dibuat SEBELUM products karena products.course_id merujuk
--    ke courses (lihat catatan "Urutan pembuatan tabel" di Blueprint).
--  * Harga = integer Rupiah; waktu = teks ISO-8601.
--  * threads.accepted_post_id sengaja tanpa FOREIGN KEY agar tidak
--    sirkular dengan posts.thread_id (sesuai Blueprint).
--  * Bagian INDEX di akhir berkas adalah tambahan (bukan tabel) untuk
--    mempercepat kueri yang paling sering dipakai.
-- =====================================================================

PRAGMA foreign_keys = ON;

-- ===== INTI / INFORMATION SYSTEM (6 tabel) =====
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  full_name TEXT NOT NULL,
  email TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'member' CHECK (role IN ('member', 'admin')),
  avatar_url TEXT, bio TEXT,
  is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  last_login_at TEXT
  -- Flag lama (versi 6); versi 11 memigrasikan izin ke creator_permissions per aplikasi.
  -- Koma di awal baris sengaja: bentuknya sama persis dengan hasil ALTER TABLE di migrations/006.
  , can_edit_content INTEGER NOT NULL DEFAULT 0 CHECK (can_edit_content IN (0, 1)));

CREATE TABLE IF NOT EXISTS creator_permissions (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  module_key TEXT NOT NULL CHECK (module_key IN ('ecommerce', 'elearning', 'etutorial', 'portal', 'forum')),
  granted_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (user_id, module_key)
);

CREATE TABLE IF NOT EXISTS user_settings (      -- pengaturan GLOBAL (1 baris per user)
  user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  theme TEXT NOT NULL DEFAULT 'light',          -- light | dark | system
  view_mode TEXT NOT NULL DEFAULT 'desktop',    -- desktop | mobile
  landing_mode TEXT NOT NULL DEFAULT 'launcher',-- launcher | last_module
  last_module TEXT, last_path TEXT,             -- Smart Landing / Session Persistence
  updated_at TEXT
  -- Pengaturan Tampilan (versi 3); NULL = belum pernah diatur di akun. Koma di awal baris sengaja:
  -- bentuknya sama persis dengan hasil ALTER TABLE di migrations/003, yang dicek tests/test_migrations.py.
  , text_size TEXT CHECK (text_size IN ('small', 'normal', 'large', 'xlarge')),
  density TEXT CHECK (density IN ('comfortable', 'compact')),
  reduce_motion INTEGER CHECK (reduce_motion IN (0, 1)),
  high_contrast INTEGER CHECK (high_contrast IN (0, 1)));

CREATE TABLE IF NOT EXISTS module_settings (    -- pengaturan per MODUL (key-value)
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  module_key TEXT NOT NULL,                     -- infosys|ecommerce|elearning|etutorial|portal|forum
  setting_key TEXT NOT NULL,
  setting_value TEXT,
  UNIQUE (user_id, module_key, setting_key)
);

CREATE TABLE IF NOT EXISTS activity_logs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
  module_key TEXT, action TEXT NOT NULL, detail TEXT, ip_address TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS notifications (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  module_key TEXT, message TEXT NOT NULL, link_url TEXT,
  is_read INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS categories (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  module_key TEXT NOT NULL, name TEXT NOT NULL, slug TEXT NOT NULL,
  UNIQUE (module_key, slug)
);

-- ===== E-LEARNING (7 tabel) =====
-- (dibuat lebih dulu daripada E-Commerce karena products.course_id -> courses)
CREATE TABLE IF NOT EXISTS courses (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  category_id INTEGER REFERENCES categories(id),
  title TEXT NOT NULL, slug TEXT NOT NULL UNIQUE, description TEXT,
  level TEXT NOT NULL DEFAULT 'pemula'         -- pemula | menengah | lanjut
    CHECK (level IN ('pemula', 'menengah', 'lanjut')),
  thumbnail_url TEXT, instructor_name TEXT, est_hours REAL,
  is_published INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP ,
  creator_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
  publication_status TEXT NOT NULL DEFAULT 'approved'
    CHECK (publication_status IN ('draft', 'pending', 'approved', 'rejected')),
  rejection_reason TEXT,
  moderation_status TEXT NOT NULL DEFAULT 'visible'
    CHECK (moderation_status IN ('visible', 'hidden', 'deleted')),
  moderation_reason TEXT);

CREATE TABLE IF NOT EXISTS lessons (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  course_id INTEGER NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
  order_no INTEGER NOT NULL, title TEXT NOT NULL,
  content_type TEXT NOT NULL DEFAULT 'text'    -- text | video
    CHECK (content_type IN ('text', 'video')),
  content_body TEXT, video_url TEXT,
  duration_min INTEGER CHECK (duration_min IS NULL OR duration_min >= 0),
  image_url TEXT,
  moderation_status TEXT NOT NULL DEFAULT 'visible'
    CHECK (moderation_status IN ('visible', 'hidden', 'deleted')),
  moderation_reason TEXT,
  UNIQUE (course_id, order_no)
);

-- ===== E-COMMERCE (4 tabel) =====
CREATE TABLE IF NOT EXISTS products (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  category_id INTEGER REFERENCES categories(id),
  course_id INTEGER REFERENCES courses(id),     -- NULL jika bukan kursus
  name TEXT NOT NULL, slug TEXT NOT NULL UNIQUE, description TEXT,
  price INTEGER NOT NULL DEFAULT 0 CHECK (price >= 0),
  image_url TEXT,
  product_type TEXT NOT NULL DEFAULT 'course'  -- course | ebook | template
    CHECK (product_type IN ('course', 'ebook', 'template')),
  is_active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP ,
  creator_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
  publication_status TEXT NOT NULL DEFAULT 'approved'
    CHECK (publication_status IN ('draft', 'pending', 'approved', 'rejected')),
  rejection_reason TEXT,
  moderation_status TEXT NOT NULL DEFAULT 'visible'
    CHECK (moderation_status IN ('visible', 'hidden', 'deleted')),
  moderation_reason TEXT,
  stock INTEGER NOT NULL DEFAULT 10 CHECK (stock >= 0));

CREATE TABLE IF NOT EXISTS product_images (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
  image_url TEXT NOT NULL,
  sort_order INTEGER NOT NULL DEFAULT 0 CHECK (sort_order >= 0),
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS cart_items (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  product_id INTEGER NOT NULL REFERENCES products(id),
  qty INTEGER NOT NULL DEFAULT 1 CHECK (qty BETWEEN 1 AND 99),  -- batas sama dengan MAX_CART_QTY
  added_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE (user_id, product_id)
);

CREATE TABLE IF NOT EXISTS orders (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  order_code TEXT NOT NULL UNIQUE,              -- mis. DKE-20261112-0001
  user_id INTEGER NOT NULL REFERENCES users(id),
  total INTEGER NOT NULL CHECK (total >= 0),
  status TEXT NOT NULL DEFAULT 'paid'           -- pending | paid | completed | cancelled
    CHECK (status IN ('pending', 'paid', 'completed', 'cancelled')),
  payment_method TEXT                           -- simulasi: transfer | e-wallet | kartu (boleh NULL)
    CHECK (payment_method IS NULL OR payment_method IN ('transfer', 'e-wallet', 'kartu')),
  recipient_name TEXT, address TEXT,            -- salinan alamat saat checkout
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS order_items (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
  product_id INTEGER NOT NULL REFERENCES products(id),
  unit_price INTEGER NOT NULL CHECK (unit_price >= 0),
  qty INTEGER NOT NULL DEFAULT 1 CHECK (qty >= 1)
);

-- ===== E-LEARNING (lanjutan) =====
CREATE TABLE IF NOT EXISTS enrollments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  course_id INTEGER NOT NULL REFERENCES courses(id),
  source TEXT NOT NULL DEFAULT 'free',          -- free | order
  order_id INTEGER REFERENCES orders(id),
  enrolled_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  completed_at TEXT,
  UNIQUE (user_id, course_id)
);

CREATE TABLE IF NOT EXISTS lesson_progress (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  lesson_id INTEGER NOT NULL REFERENCES lessons(id) ON DELETE CASCADE,
  completed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE (user_id, lesson_id)
);

CREATE TABLE IF NOT EXISTS quizzes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  course_id INTEGER NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
  title TEXT NOT NULL, pass_score INTEGER NOT NULL DEFAULT 70 CHECK (pass_score BETWEEN 0 AND 100),
  description TEXT,
  status TEXT NOT NULL DEFAULT 'published' CHECK (status IN ('draft', 'published')),
  duration_min INTEGER CHECK (duration_min IS NULL OR duration_min BETWEEN 1 AND 60),
  max_attempts INTEGER CHECK (max_attempts IS NULL OR max_attempts BETWEEN 1 AND 20),
  show_explanation INTEGER NOT NULL DEFAULT 1 CHECK (show_explanation IN (0, 1)),
  show_answers INTEGER NOT NULL DEFAULT 1 CHECK (show_answers IN (0, 1)),
  deleted_at TEXT
);

CREATE TABLE IF NOT EXISTS quiz_questions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  quiz_id INTEGER NOT NULL REFERENCES quizzes(id) ON DELETE CASCADE,
  question TEXT NOT NULL,
  option_a TEXT, option_b TEXT, option_c TEXT, option_d TEXT,
  correct_option TEXT CHECK (correct_option IN ('a', 'b', 'c', 'd')),
  explanation TEXT,
  qtype TEXT NOT NULL DEFAULT 'single' CHECK (qtype IN ('single', 'multiple', 'order', 'match', 'short')),
  points INTEGER NOT NULL DEFAULT 1 CHECK (points BETWEEN 1 AND 100),
  position INTEGER NOT NULL DEFAULT 0,
  data_json TEXT,
  -- tanpa data_json (format lama) aturan lama tetap berlaku
  CHECK (data_json IS NOT NULL
         OR (option_a IS NOT NULL AND option_b IS NOT NULL AND correct_option IS NOT NULL)),
  CHECK (correct_option IS NULL OR correct_option NOT IN ('c', 'd')
         OR (correct_option = 'c' AND option_c IS NOT NULL)
         OR (correct_option = 'd' AND option_d IS NOT NULL))
);

CREATE TABLE IF NOT EXISTS quiz_attempts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  quiz_id INTEGER NOT NULL REFERENCES quizzes(id) ON DELETE CASCADE,
  score INTEGER NOT NULL CHECK (score BETWEEN 0 AND 100),
  passed INTEGER NOT NULL CHECK (passed IN (0, 1)),
  answers_json TEXT,
  taken_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  status TEXT NOT NULL DEFAULT 'submitted' CHECK (status IN ('in_progress', 'submitted')),
  deadline_at TEXT,
  snapshot_json TEXT,
  started_at TEXT,
  submitted_at TEXT,
  auto_submitted INTEGER NOT NULL DEFAULT 0 CHECK (auto_submitted IN (0, 1)),
  last_saved_at TEXT,
  result_json TEXT
);

-- ===== E-TUTORIAL (3 tabel) =====
CREATE TABLE IF NOT EXISTS tutorials (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  category_id INTEGER REFERENCES categories(id),
  title TEXT NOT NULL, slug TEXT NOT NULL UNIQUE, summary TEXT,
  difficulty TEXT NOT NULL DEFAULT 'mudah', est_minutes INTEGER,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP ,
  creator_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
  cover_url TEXT,
  publication_status TEXT NOT NULL DEFAULT 'approved'
    CHECK (publication_status IN ('draft', 'pending', 'approved', 'rejected')),
 rejection_reason TEXT,
  moderation_status TEXT NOT NULL DEFAULT 'visible'
    CHECK (moderation_status IN ('visible', 'hidden', 'deleted')),
  moderation_reason TEXT);

CREATE TABLE IF NOT EXISTS tutorial_steps (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  tutorial_id INTEGER NOT NULL REFERENCES tutorials(id) ON DELETE CASCADE,
  step_no INTEGER NOT NULL, title TEXT NOT NULL, body TEXT,
  code_snippet TEXT, code_language TEXT,
  UNIQUE (tutorial_id, step_no)
);

CREATE TABLE IF NOT EXISTS tutorial_bookmarks (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  tutorial_id INTEGER NOT NULL REFERENCES tutorials(id) ON DELETE CASCADE,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (user_id, tutorial_id)
);

-- ===== PORTAL (1 tabel) =====
CREATE TABLE IF NOT EXISTS articles (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  category_id INTEGER REFERENCES categories(id),
  author_id INTEGER REFERENCES users(id),
  title TEXT NOT NULL, slug TEXT NOT NULL UNIQUE,
  excerpt TEXT, body TEXT NOT NULL, cover_url TEXT,
  is_featured INTEGER NOT NULL DEFAULT 0,
  read_minutes INTEGER, views INTEGER NOT NULL DEFAULT 0,
  published_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP ,
  creator_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
  publication_status TEXT NOT NULL DEFAULT 'approved'
    CHECK (publication_status IN ('draft', 'pending', 'approved', 'rejected')),
 rejection_reason TEXT,
  moderation_status TEXT NOT NULL DEFAULT 'visible'
    CHECK (moderation_status IN ('visible', 'hidden', 'deleted')),
  moderation_reason TEXT);

-- ===== FORUM (2 tabel) =====
CREATE TABLE IF NOT EXISTS threads (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  category_id INTEGER REFERENCES categories(id),
  user_id INTEGER NOT NULL REFERENCES users(id),
  title TEXT NOT NULL, body TEXT NOT NULL,
  is_solved INTEGER NOT NULL DEFAULT 0,
  accepted_post_id INTEGER,                     -- rujukan ke posts.id (tanpa FK agar tidak sirkular)
  views INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT,
  moderation_status TEXT NOT NULL DEFAULT 'visible'
    CHECK (moderation_status IN ('visible', 'hidden', 'deleted')),
  moderation_reason TEXT
);

CREATE TABLE IF NOT EXISTS posts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  thread_id INTEGER NOT NULL REFERENCES threads(id) ON DELETE CASCADE,
  user_id INTEGER NOT NULL REFERENCES users(id),
  parent_post_id INTEGER REFERENCES posts(id),  -- balasan bersarang (1 level cukup)
  body TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT,
  moderation_status TEXT NOT NULL DEFAULT 'visible'
    CHECK (moderation_status IN ('visible', 'hidden', 'deleted')),
  moderation_reason TEXT
);

CREATE TABLE IF NOT EXISTS forum_reactions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  target_type TEXT NOT NULL CHECK (target_type IN ('thread', 'post')),
  target_id INTEGER NOT NULL CHECK (target_id > 0),
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE (user_id, target_type, target_id)
);
CREATE INDEX IF NOT EXISTS idx_forum_reactions_target ON forum_reactions(target_type, target_id);

CREATE TRIGGER IF NOT EXISTS trg_forum_reactions_thread_ad
AFTER DELETE ON threads
BEGIN
  DELETE FROM forum_reactions WHERE target_type = 'thread' AND target_id = OLD.id;
END;

CREATE TRIGGER IF NOT EXISTS trg_forum_reactions_post_ad
AFTER DELETE ON posts
BEGIN
  DELETE FROM forum_reactions WHERE target_type = 'post' AND target_id = OLD.id;
END;

CREATE TABLE IF NOT EXISTS content_ratings (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  target_type TEXT NOT NULL CHECK (target_type IN ('tutorial', 'article')),
  target_id INTEGER NOT NULL CHECK (target_id > 0),
  stars INTEGER NOT NULL CHECK (stars BETWEEN 1 AND 5),
  comment TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE (user_id, target_type, target_id)
);
CREATE INDEX IF NOT EXISTS idx_content_ratings_target ON content_ratings(target_type, target_id);

CREATE TRIGGER IF NOT EXISTS trg_content_ratings_tutorial_ad
AFTER DELETE ON tutorials
BEGIN
  DELETE FROM content_ratings WHERE target_type = 'tutorial' AND target_id = OLD.id;
END;

CREATE TRIGGER IF NOT EXISTS trg_content_ratings_article_ad
AFTER DELETE ON articles
BEGIN
  DELETE FROM content_ratings WHERE target_type = 'article' AND target_id = OLD.id;
END;

CREATE TABLE IF NOT EXISTS saved_items (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  target_type TEXT NOT NULL CHECK (target_type IN ('article', 'course')),
  target_id INTEGER NOT NULL CHECK (target_id > 0),
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (user_id, target_type, target_id)
);
CREATE INDEX IF NOT EXISTS idx_saved_items_user ON saved_items(user_id, created_at);

CREATE TRIGGER IF NOT EXISTS trg_saved_items_article_ad
AFTER DELETE ON articles
BEGIN
  DELETE FROM saved_items WHERE target_type = 'article' AND target_id = OLD.id;
END;

CREATE TRIGGER IF NOT EXISTS trg_saved_items_course_ad
AFTER DELETE ON courses
BEGIN
  DELETE FROM saved_items WHERE target_type = 'course' AND target_id = OLD.id;
END;

-- ===== EDITOR KONTEN (2 tabel, versi 6) =====
-- Fondasi pengelolaan konten untuk E-Learning, E-Commerce, E-Tutorial, Portal, dan Forum.
-- body_html HANYA berisi HTML yang sudah disanitasi (app/editor/sanitizer.py). Gambar TIDAK disimpan di database:
-- berkasnya ada di instance/uploads/, tabel media_files hanya menyimpan metadata.
CREATE TABLE IF NOT EXISTS content_documents (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  author_id INTEGER NOT NULL REFERENCES users(id),
  module_key TEXT NOT NULL
    CHECK (module_key IN ('elearning', 'ecommerce', 'etutorial', 'portal', 'forum')),
  title TEXT NOT NULL CHECK (length(title) BETWEEN 1 AND 150),
  slug TEXT UNIQUE,                             -- NULL selama draf; dibuat saat pertama kali diterbitkan
  body_html TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'published')),
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  published_at TEXT,
  publication_status TEXT NOT NULL DEFAULT 'draft'
    CHECK (publication_status IN ('draft', 'pending', 'approved', 'rejected')),
  rejection_reason TEXT,
  moderation_status TEXT NOT NULL DEFAULT 'visible'
    CHECK (moderation_status IN ('visible', 'hidden', 'deleted')),
  moderation_reason TEXT
);

CREATE TABLE IF NOT EXISTS media_files (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  owner_id INTEGER NOT NULL REFERENCES users(id),
  stored_name TEXT NOT NULL UNIQUE,             -- <32 hex acak>.<ekstensi>; nama asli tidak pernah dipakai di disk
  original_name TEXT NOT NULL,
  mime_type TEXT NOT NULL CHECK (mime_type IN ('image/png', 'image/jpeg', 'image/gif', 'image/webp')),
  size_bytes INTEGER NOT NULL CHECK (size_bytes > 0),
  width INTEGER, height INTEGER,
  sha256 TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- ===== FILE PRODUK DIGITAL (1 tabel, versi 16) =====
CREATE TABLE IF NOT EXISTS product_files (
  product_id INTEGER PRIMARY KEY REFERENCES products(id) ON DELETE CASCADE,
  stored_name TEXT NOT NULL UNIQUE,
  original_name TEXT NOT NULL,
  size_bytes INTEGER NOT NULL CHECK (size_bytes > 0),
  uploaded_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- ===== INDEKS TAMBAHAN (bukan tabel) =====
CREATE INDEX IF NOT EXISTS idx_activity_logs_user      ON activity_logs(user_id, created_at);
CREATE INDEX IF NOT EXISTS idx_activity_logs_action    ON activity_logs(action, created_at);  -- pembatas login (throttle.py)
CREATE INDEX IF NOT EXISTS idx_notifications_user      ON notifications(user_id, is_read);
CREATE INDEX IF NOT EXISTS idx_products_category       ON products(category_id);
CREATE INDEX IF NOT EXISTS idx_products_course         ON products(course_id);
CREATE INDEX IF NOT EXISTS idx_products_creator_status ON products(creator_id, publication_status);
CREATE INDEX IF NOT EXISTS idx_product_images_product ON product_images(product_id, sort_order, id);
CREATE INDEX IF NOT EXISTS idx_tutorials_creator_status ON tutorials(creator_id, publication_status);
CREATE INDEX IF NOT EXISTS idx_articles_creator_status ON articles(creator_id, publication_status);
CREATE INDEX IF NOT EXISTS idx_orders_user             ON orders(user_id);
CREATE INDEX IF NOT EXISTS idx_order_items_order       ON order_items(order_id);
CREATE INDEX IF NOT EXISTS idx_courses_category        ON courses(category_id);
CREATE INDEX IF NOT EXISTS idx_courses_creator_status  ON courses(creator_id, publication_status);
CREATE INDEX IF NOT EXISTS idx_quiz_attempts_user_quiz ON quiz_attempts(user_id, quiz_id);
CREATE INDEX IF NOT EXISTS idx_tutorials_category      ON tutorials(category_id);
CREATE INDEX IF NOT EXISTS idx_articles_category       ON articles(category_id, published_at);
CREATE INDEX IF NOT EXISTS idx_threads_category        ON threads(category_id, created_at);
CREATE INDEX IF NOT EXISTS idx_posts_thread            ON posts(thread_id, created_at);
CREATE INDEX IF NOT EXISTS idx_quiz_questions_quiz     ON quiz_questions(quiz_id);
CREATE INDEX IF NOT EXISTS idx_quizzes_course          ON quizzes(course_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_quiz_attempts_open ON quiz_attempts(user_id, quiz_id) WHERE status = 'in_progress';
CREATE INDEX IF NOT EXISTS idx_quiz_attempts_quiz_status ON quiz_attempts(quiz_id, status);
CREATE INDEX IF NOT EXISTS idx_quiz_attempts_expiry ON quiz_attempts(deadline_at) WHERE status = 'in_progress';
CREATE INDEX IF NOT EXISTS idx_posts_user              ON posts(user_id);
CREATE INDEX IF NOT EXISTS idx_posts_parent            ON posts(parent_post_id);
CREATE INDEX IF NOT EXISTS idx_threads_user            ON threads(user_id, created_at);
CREATE INDEX IF NOT EXISTS idx_content_author          ON content_documents(author_id, updated_at);
CREATE INDEX IF NOT EXISTS idx_content_published       ON content_documents(status, module_key, published_at);
CREATE INDEX IF NOT EXISTS idx_content_publication     ON content_documents(publication_status, module_key, published_at);
CREATE INDEX IF NOT EXISTS idx_media_owner             ON media_files(owner_id);
CREATE INDEX IF NOT EXISTS idx_creator_permissions_user ON creator_permissions(user_id, module_key);
CREATE INDEX IF NOT EXISTS idx_products_moderation     ON products(moderation_status, created_at);
CREATE INDEX IF NOT EXISTS idx_courses_moderation      ON courses(moderation_status, created_at);
CREATE INDEX IF NOT EXISTS idx_lessons_moderation      ON lessons(course_id, moderation_status);
CREATE INDEX IF NOT EXISTS idx_tutorials_moderation    ON tutorials(moderation_status, created_at);
CREATE INDEX IF NOT EXISTS idx_articles_moderation     ON articles(moderation_status, published_at);
CREATE INDEX IF NOT EXISTS idx_threads_moderation      ON threads(moderation_status, created_at);
CREATE INDEX IF NOT EXISTS idx_posts_moderation        ON posts(thread_id, moderation_status, created_at);
CREATE INDEX IF NOT EXISTS idx_documents_moderation    ON content_documents(moderation_status, updated_at);

-- ===== PENCARIAN TERPADU (FTS5) =====
-- Pencarian terpadu (FTS5). Satu indeks untuk lima jenis konten; rowid = id * 8 + kode jenis
-- (kelas 1, produk 2, tutorial 3, artikel 4, topik 5), jadi baris indeks bisa dihapus/diganti langsung lewat rowid.
-- Hanya konten terbit dan tidak dimoderasi yang diindeks: kelas, produk, tutorial, artikel, dan topik.
-- Isi pelajaran, soal kuis, langkah tutorial, isi artikel,
-- balasan, dan data akun TIDAK diindeks. Trigger menjaga indeks otomatis; kolom yang dipantau sengaja dibatasi
-- (bukan semua UPDATE) agar penghitung `views` tidak menulis ulang indeks pada setiap kunjungan.
CREATE VIRTUAL TABLE IF NOT EXISTS search_index USING fts5(
  title, body, kind UNINDEXED, ref_id UNINDEXED,
  tokenize = 'unicode61 remove_diacritics 2', prefix = '2 3'
);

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

CREATE TRIGGER IF NOT EXISTS trg_search_courses_ad AFTER DELETE ON courses
BEGIN
  DELETE FROM search_index WHERE rowid = OLD.id * 8 + 1;
END;

CREATE TRIGGER IF NOT EXISTS trg_search_products_ai AFTER INSERT ON products
BEGIN
  INSERT OR REPLACE INTO search_index(rowid, title, body, kind, ref_id)
  SELECT NEW.id * 8 + 2, NEW.name, COALESCE(NEW.description, ''), 'produk', NEW.id
  WHERE NEW.is_active = 1 AND NEW.publication_status = 'approved' AND NEW.moderation_status = 'visible'
    AND (NEW.product_type != 'course' OR NEW.course_id IS NULL OR EXISTS
         (SELECT 1 FROM courses c WHERE c.id = NEW.course_id
          AND c.is_published = 1 AND c.publication_status = 'approved' AND c.moderation_status = 'visible'));
END;

CREATE TRIGGER IF NOT EXISTS trg_search_products_au
AFTER UPDATE OF name, description, is_active, publication_status, product_type, course_id, moderation_status ON products
BEGIN
  DELETE FROM search_index WHERE rowid = OLD.id * 8 + 2;
  INSERT OR REPLACE INTO search_index(rowid, title, body, kind, ref_id)
  SELECT NEW.id * 8 + 2, NEW.name, COALESCE(NEW.description, ''), 'produk', NEW.id
  WHERE NEW.is_active = 1 AND NEW.publication_status = 'approved' AND NEW.moderation_status = 'visible'
    AND (NEW.product_type != 'course' OR NEW.course_id IS NULL OR EXISTS
         (SELECT 1 FROM courses c WHERE c.id = NEW.course_id
          AND c.is_published = 1 AND c.publication_status = 'approved' AND c.moderation_status = 'visible'));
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

CREATE TRIGGER IF NOT EXISTS trg_search_products_ad AFTER DELETE ON products
BEGIN
  DELETE FROM search_index WHERE rowid = OLD.id * 8 + 2;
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

CREATE TRIGGER IF NOT EXISTS trg_search_tutorials_ad AFTER DELETE ON tutorials
BEGIN
  DELETE FROM search_index WHERE rowid = OLD.id * 8 + 3;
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

CREATE TRIGGER IF NOT EXISTS trg_search_articles_ad AFTER DELETE ON articles
BEGIN
  DELETE FROM search_index WHERE rowid = OLD.id * 8 + 4;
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

CREATE TRIGGER IF NOT EXISTS trg_search_threads_ad AFTER DELETE ON threads
BEGIN
  DELETE FROM search_index WHERE rowid = OLD.id * 8 + 5;
END;


-- ===== VERSI SKEMA =====
-- Harus sama dengan nomor migrasi terbaru di migrations/ (dijaga tests/test_migrations.py).
-- schema.sql hanya dipakai untuk database KOSONG; database yang sudah ada dinaikkan lewat `python seed.py --migrate`.
PRAGMA user_version = 22;

-- ===== PROGRES & JALUR BELAJAR (4 tabel) =====
CREATE TABLE IF NOT EXISTS tutorial_step_progress (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  step_id INTEGER NOT NULL REFERENCES tutorial_steps(id) ON DELETE CASCADE,
  completed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (user_id, step_id)
);
CREATE TABLE IF NOT EXISTS tutorial_last_step (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  tutorial_id INTEGER NOT NULL REFERENCES tutorials(id) ON DELETE CASCADE,
  step_id INTEGER NOT NULL REFERENCES tutorial_steps(id) ON DELETE CASCADE,
  PRIMARY KEY (user_id, tutorial_id)
);
CREATE TABLE IF NOT EXISTS learning_paths (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL, slug TEXT NOT NULL UNIQUE, summary TEXT
);
CREATE TABLE IF NOT EXISTS learning_path_items (
  path_id INTEGER NOT NULL REFERENCES learning_paths(id) ON DELETE CASCADE,
  position INTEGER NOT NULL,
  item_type TEXT NOT NULL CHECK (item_type IN ('article', 'course', 'tutorial', 'forum')),
  item_id INTEGER,
  PRIMARY KEY (path_id, position)
);
