-- Versi 3: Pengaturan Tampilan (ukuran teks, kerapatan, kurangi animasi) ikut akun Member.
-- NULL = belum pernah diatur di akun; perangkat memakai nilai lokalnya (dke:prefs) atau bawaan.
ALTER TABLE user_settings ADD COLUMN text_size TEXT CHECK (text_size IN ('small', 'normal', 'large', 'xlarge'));
ALTER TABLE user_settings ADD COLUMN density TEXT CHECK (density IN ('comfortable', 'compact'));
ALTER TABLE user_settings ADD COLUMN reduce_motion INTEGER CHECK (reduce_motion IN (0, 1));
