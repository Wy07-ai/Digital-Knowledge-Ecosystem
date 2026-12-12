-- Pengerjaan kuis: jawaban tersimpan di server, waktu mulai/selesai terpisah, ringkasan hasil.
-- Data lama dipertahankan. Percobaan lama: started_at/submitted_at diisi dari taken_at (waktu
-- mulai sebenarnya tidak pernah tercatat), result_json dibiarkan kosong sehingga hasilnya dihitung ulang.
ALTER TABLE quiz_attempts ADD COLUMN started_at TEXT;
ALTER TABLE quiz_attempts ADD COLUMN submitted_at TEXT;
ALTER TABLE quiz_attempts ADD COLUMN auto_submitted INTEGER NOT NULL DEFAULT 0 CHECK (auto_submitted IN (0, 1));
ALTER TABLE quiz_attempts ADD COLUMN last_saved_at TEXT;
ALTER TABLE quiz_attempts ADD COLUMN result_json TEXT;
UPDATE quiz_attempts SET started_at = taken_at;
UPDATE quiz_attempts SET submitted_at = taken_at WHERE status = 'submitted';
CREATE INDEX IF NOT EXISTS idx_quiz_attempts_quiz_status ON quiz_attempts(quiz_id, status);
CREATE INDEX IF NOT EXISTS idx_quiz_attempts_expiry ON quiz_attempts(deadline_at) WHERE status = 'in_progress';
