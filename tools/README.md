# 🛠️ Dokumentasi Tools & Automation Project (EV)

Folder ini berisi kumpulan utilitas independen untuk *data cleaning*, sampling *gold standard*, anotasi LLM (Gemini), pelatihan ulang di Google Colab, serta manajemen kredensial untuk riset **Elektrifikasi Kendaraan (EV)**.

---

## 📂 Daftar Utilitas & Fungsinya

### 1. Pembersihan & Kurasi Korpus
* **[`cleaning_data.py`](cleaning_data.py)**:
  * Menggabungkan seluruh CSV mentah dari 7 platform di `ScrapeData/`, melakukan normalisasi teks, deduplikasi berbasis URL kanonik, pemfilteran rentang tanggal TA (`2024-01-01` s.d. `2026-09-30`), dan menghasilkan `data/master_scraped_corpus.parquet`.

### 2. Anotasi Gold Standard (Sampling & LLM Labeling)
* **[`step1_sample_gold_standard.py`](step1_sample_gold_standard.py)**:
  * Mengambil *stratified sample* 1.000 data seimbang lintas 7 platform dan 3 pilar topik EV untuk anotasi standar emas.
  * Output: `data/gold_standard_sample_1000.csv`
* **[`step2_gemini_annotation.py`](step2_gemini_annotation.py)**:
  * Pipeline anotasi otomatis menggunakan Google Gemini API (dengan multi-model fallback, batch processing, dan checkpoint resume).
  * Output: `data/gold_standard_annotated_1000.csv`
* **[`test_gemini_9emotions.py`](test_gemini_9emotions.py)**:
  * Pengujian cepat klasifikasi 9 kategori emosi Plutchik via Gemini API.
* **[`samples_9_emotions.json`](samples_9_emotions.json)**:
  * Sampel rujukan untuk 9 kategori emosi (*Joy, Sadness, Anger, Fear, Trust, Disgust, Surprise, Anticipation, Neutral*).

### 3. Pipeline Colab & Pelatihan Ulang GPU
* **[`colab_full_pipeline_v2.py`](colab_full_pipeline_v2.py)**:
  * Script lengkap *all-in-one* untuk Google Colab (pelatihan ulang Dual-Model IndoBERT Sentiment 3-kelas & Emotion 9-kelas di GPU T4).
* **[`make_colab_notebook.py`](make_colab_notebook.py)**:
  * Mengonversi `colab_full_pipeline_v2.py` menjadi notebook `.ipynb` yang siap di-upload ke Colab.

### 4. Manajemen Akun, Cookie & Kredensial
* **[`.env.example`](../.env.example)**:
  * Template variabel lingkungan untuk menyimpan YouTube API Keys, cookie browser (Twitter/X, Threads, TikTok, Facebook, 12 akun Instagram), dan Gemini API Keys ke file lokal `.env` (gitignored).
* **[`add_cookies.py`](add_cookies.py)**, **[`add_env.py`](add_env.py)**, **[`get_token.py`](get_token.py)**, **[`reset_pool.py`](reset_pool.py)**:
  * Utilitas bantu untuk menyiapkan template cookie dan mereset state sesi scraping jika diperlukan.
