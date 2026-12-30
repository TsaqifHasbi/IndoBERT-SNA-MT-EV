# 🕸️ Modul Scraping & Crawling Multi-Platform (EV)

Folder ini memuat seluruh mesin scraping dan crawler data publik untuk 3 pilar topik riset **Elektrifikasi Kendaraan (EV)** di Indonesia (rentang target: **1 Januari 2024 – 30 September 2026**):
1. **Elektrifikasi Kendaraan** (kebijakan, subsidi, SPKLU, ekosistem EV)
2. **Mobil Listrik** (adopsi, komparasi, harga, baterai, keluhan)
3. **Motor Listrik** (konversi, subsidi motor listrik, jarak tempuh, pengisian daya)

Semua hasil scraping otomatis disimpan ke: `../ScrapeData/`

---

## 🚀 Cara Menjalankan Scraper

### Cara 1: Menggunakan Master Controller dari Root (Paling Mudah)
Buka terminal di root project (`d:\Project_Streamlit\IndoBERT_SNA_MT_EV`):
```bash
python run_pipeline.py status      # Cek status jumlah data & pipeline
python run_pipeline.py yt          # Scraping YouTube (API Rotation)
python run_pipeline.py news        # Scraping Berita Online (Google/Bing News)
python run_pipeline.py tt          # Scraping TikTok (Top + Video + Photo)
python run_pipeline.py ig-collect  # Scraping Instagram Tahap 1 (Kumpulkan URL)
python run_pipeline.py ig-scrape   # Scraping Instagram Tahap 2 (Ekstrak Detail)
python run_pipeline.py tw          # Scraping Twitter/X (Top + Latest)
python run_pipeline.py th          # Scraping Threads (Top + Recent)
python run_pipeline.py fb          # Scraping Facebook (Filter Tahun + Top/Recent)
```

### Cara 2: Menjalankan Script Platform Langsung
```bash
python colab_cells/run_youtube_only.py
python colab_cells/run_news_only.py
python colab_cells/run_tiktok_only.py
python colab_cells/run_instagram_only.py
python colab_cells/run_twitter_only.py
python colab_cells/run_threads_only.py
python colab_cells/run_facebook_only.py
```

---

## ⚙️ Konfigurasi Kredensial & Keyword
* **[`cell_02_config.py`](cell_02_config.py)**:
  * File sentral yang memuat **45 kata kunci pencarian EV** (15 per topik), rentang tanggal TA, serta loader kredensial dari `.env` (YouTube API Keys, cookie X/Threads/TikTok/Facebook, dan 12-account rotation Instagram).
  * Jika cookie kadaluarsa, cukup perbarui nilainya di file `.env` (lihat `.env.example` sebagai template).
