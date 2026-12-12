-- Pengelolaan kuis oleh pemilik kelas. Semua data lama dipertahankan.
-- Kuis lama tetap terbit, tanpa batas waktu/percobaan, kunci dan pembahasan tetap tampil.
ALTER TABLE quizzes ADD COLUMN description TEXT;
ALTER TABLE quizzes ADD COLUMN status TEXT NOT NULL DEFAULT 'published' CHECK (status IN ('draft', 'published'));
ALTER TABLE quizzes ADD COLUMN duration_min INTEGER CHECK (duration_min IS NULL OR duration_min BETWEEN 1 AND 60);
ALTER TABLE quizzes ADD COLUMN max_attempts INTEGER CHECK (max_attempts IS NULL OR max_attempts BETWEEN 1 AND 20);
ALTER TABLE quizzes ADD COLUMN show_explanation INTEGER NOT NULL DEFAULT 1 CHECK (show_explanation IN (0, 1));
ALTER TABLE quizzes ADD COLUMN show_answers INTEGER NOT NULL DEFAULT 1 CHECK (show_answers IN (0, 1));
ALTER TABLE quizzes ADD COLUMN deleted_at TEXT;

ALTER TABLE quiz_attempts ADD COLUMN status TEXT NOT NULL DEFAULT 'submitted' CHECK (status IN ('in_progress', 'submitted'));
ALTER TABLE quiz_attempts ADD COLUMN deadline_at TEXT;
ALTER TABLE quiz_attempts ADD COLUMN snapshot_json TEXT;
CREATE UNIQUE INDEX IF NOT EXISTS idx_quiz_attempts_open ON quiz_attempts(user_id, quiz_id) WHERE status = 'in_progress';

-- quiz_questions dibangun ulang (disalin penuh) agar kolom lama boleh kosong untuk tipe soal baru.
CREATE TABLE quiz_questions_new (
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
INSERT INTO quiz_questions_new (id, quiz_id, question, option_a, option_b, option_c, option_d, correct_option, explanation)
  SELECT id, quiz_id, question, option_a, option_b, option_c, option_d, correct_option, explanation FROM quiz_questions;
DROP TABLE quiz_questions;
ALTER TABLE quiz_questions_new RENAME TO quiz_questions;
CREATE INDEX IF NOT EXISTS idx_quiz_questions_quiz ON quiz_questions(quiz_id);
