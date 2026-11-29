-- Versi 4: pencarian terpadu lintas aplikasi dengan SQLite FTS5 (tabel search_index + trigger penjaga indeks).
-- Butuh SQLite yang dikompilasi dengan FTS5 (bawaan Python resmi). Teks di bawah HARUS identik dengan bagian
-- "Pencarian terpadu" di schema.sql (dijaga tests/test_migrations.py dan tests/test_search_fts.py).

-- Pencarian terpadu (FTS5). Satu indeks untuk lima jenis konten; rowid = id * 8 + kode jenis
-- (kelas 1, produk 2, tutorial 3, artikel 4, topik 5), jadi baris indeks bisa dihapus/diganti langsung lewat rowid.
-- Hanya konten yang boleh tampil yang diindeks: kelas terbit (is_published = 1) dan produk aktif (is_active = 1);
-- tutorial, artikel, dan topik tidak punya kolom status. Isi pelajaran, soal kuis, langkah tutorial, isi artikel,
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
  WHERE NEW.is_published = 1;
END;

CREATE TRIGGER IF NOT EXISTS trg_search_courses_au AFTER UPDATE OF title, description, is_published ON courses
BEGIN
  DELETE FROM search_index WHERE rowid = OLD.id * 8 + 1;
  INSERT OR REPLACE INTO search_index(rowid, title, body, kind, ref_id)
  SELECT NEW.id * 8 + 1, NEW.title, COALESCE(NEW.description, ''), 'kelas', NEW.id
  WHERE NEW.is_published = 1;
END;

CREATE TRIGGER IF NOT EXISTS trg_search_courses_ad AFTER DELETE ON courses
BEGIN
  DELETE FROM search_index WHERE rowid = OLD.id * 8 + 1;
END;

CREATE TRIGGER IF NOT EXISTS trg_search_products_ai AFTER INSERT ON products
BEGIN
  INSERT OR REPLACE INTO search_index(rowid, title, body, kind, ref_id)
  SELECT NEW.id * 8 + 2, NEW.name, COALESCE(NEW.description, ''), 'produk', NEW.id
  WHERE NEW.is_active = 1;
END;

CREATE TRIGGER IF NOT EXISTS trg_search_products_au AFTER UPDATE OF name, description, is_active ON products
BEGIN
  DELETE FROM search_index WHERE rowid = OLD.id * 8 + 2;
  INSERT OR REPLACE INTO search_index(rowid, title, body, kind, ref_id)
  SELECT NEW.id * 8 + 2, NEW.name, COALESCE(NEW.description, ''), 'produk', NEW.id
  WHERE NEW.is_active = 1;
END;

CREATE TRIGGER IF NOT EXISTS trg_search_products_ad AFTER DELETE ON products
BEGIN
  DELETE FROM search_index WHERE rowid = OLD.id * 8 + 2;
END;

CREATE TRIGGER IF NOT EXISTS trg_search_tutorials_ai AFTER INSERT ON tutorials
BEGIN
  INSERT OR REPLACE INTO search_index(rowid, title, body, kind, ref_id)
  SELECT NEW.id * 8 + 3, NEW.title, COALESCE(NEW.summary, ''), 'tutorial', NEW.id;
END;

CREATE TRIGGER IF NOT EXISTS trg_search_tutorials_au AFTER UPDATE OF title, summary ON tutorials
BEGIN
  DELETE FROM search_index WHERE rowid = OLD.id * 8 + 3;
  INSERT OR REPLACE INTO search_index(rowid, title, body, kind, ref_id)
  SELECT NEW.id * 8 + 3, NEW.title, COALESCE(NEW.summary, ''), 'tutorial', NEW.id;
END;

CREATE TRIGGER IF NOT EXISTS trg_search_tutorials_ad AFTER DELETE ON tutorials
BEGIN
  DELETE FROM search_index WHERE rowid = OLD.id * 8 + 3;
END;

CREATE TRIGGER IF NOT EXISTS trg_search_articles_ai AFTER INSERT ON articles
BEGIN
  INSERT OR REPLACE INTO search_index(rowid, title, body, kind, ref_id)
  SELECT NEW.id * 8 + 4, NEW.title, COALESCE(NEW.excerpt, ''), 'artikel', NEW.id;
END;

CREATE TRIGGER IF NOT EXISTS trg_search_articles_au AFTER UPDATE OF title, excerpt ON articles
BEGIN
  DELETE FROM search_index WHERE rowid = OLD.id * 8 + 4;
  INSERT OR REPLACE INTO search_index(rowid, title, body, kind, ref_id)
  SELECT NEW.id * 8 + 4, NEW.title, COALESCE(NEW.excerpt, ''), 'artikel', NEW.id;
END;

CREATE TRIGGER IF NOT EXISTS trg_search_articles_ad AFTER DELETE ON articles
BEGIN
  DELETE FROM search_index WHERE rowid = OLD.id * 8 + 4;
END;

CREATE TRIGGER IF NOT EXISTS trg_search_threads_ai AFTER INSERT ON threads
BEGIN
  INSERT OR REPLACE INTO search_index(rowid, title, body, kind, ref_id)
  SELECT NEW.id * 8 + 5, NEW.title, COALESCE(NEW.body, ''), 'topik', NEW.id;
END;

CREATE TRIGGER IF NOT EXISTS trg_search_threads_au AFTER UPDATE OF title, body ON threads
BEGIN
  DELETE FROM search_index WHERE rowid = OLD.id * 8 + 5;
  INSERT OR REPLACE INTO search_index(rowid, title, body, kind, ref_id)
  SELECT NEW.id * 8 + 5, NEW.title, COALESCE(NEW.body, ''), 'topik', NEW.id;
END;

CREATE TRIGGER IF NOT EXISTS trg_search_threads_ad AFTER DELETE ON threads
BEGIN
  DELETE FROM search_index WHERE rowid = OLD.id * 8 + 5;
END;


-- Isi awal dari data yang sudah ada.
INSERT OR REPLACE INTO search_index(rowid, title, body, kind, ref_id)
SELECT id * 8 + 1, title, COALESCE(description, ''), 'kelas', id FROM courses
WHERE is_published = 1;
INSERT OR REPLACE INTO search_index(rowid, title, body, kind, ref_id)
SELECT id * 8 + 2, name, COALESCE(description, ''), 'produk', id FROM products
WHERE is_active = 1;
INSERT OR REPLACE INTO search_index(rowid, title, body, kind, ref_id)
SELECT id * 8 + 3, title, COALESCE(summary, ''), 'tutorial', id FROM tutorials;
INSERT OR REPLACE INTO search_index(rowid, title, body, kind, ref_id)
SELECT id * 8 + 4, title, COALESCE(excerpt, ''), 'artikel', id FROM articles;
INSERT OR REPLACE INTO search_index(rowid, title, body, kind, ref_id)
SELECT id * 8 + 5, title, COALESCE(body, ''), 'topik', id FROM threads;

