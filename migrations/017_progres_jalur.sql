-- Progres langkah tutorial dan jalur belajar lintas aplikasi.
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
