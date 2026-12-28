# ⚡ EV Marketing Intelligence: IndoBERT & Multiplatform Social Network Analysis

**Judul Tugas Akhir**:  
*Integrasi IndoBERT dan Multiplatform Social Network Analysis sebagai Sistem Marketing Intelligence pada Riset Opini Publik Elektrifikasi Kendaraan di Indonesia*  

- **Peneliti**: Tsaqif Hasbi Aghna Syarief (`H1D023059`)  
- **Program Studi**: S1 Informatika, Fakultas Teknik, Universitas Jenderal Soedirman (UNSOED)  
- **Dosen Pembimbing**: Muhammad Ihsan Zul, S.Kom., M.Eng.  

---

## 📌 Ringkasan Sistem

Repositori ini merupakan implementasi *end-to-end* sistem **Marketing Intelligence** untuk memetakan persepsi, sentimen, dimensi emosi, aktor pemengaruh (*Key Opinion Leaders*), dan polarisasi jaringan opini publik terkait ekosistem **Elektrifikasi Kendaraan (EV)** di Indonesia (`1 Januari 2024 – 30 September 2026`):

1. **Zero-Touch Multiplatform Acquisition (7 Kanal Digital)**:
   - Akuisisi otomatis lintas **YouTube, Online News, X (Twitter), Instagram, Threads, TikTok, dan Facebook** dengan kanonikalisasi URL anti-duplikat, *redirect unwrapping*, rotasi multi-akun, serta *auto-cooldown* saat terkena *rate-limit*.
2. **Dual-Model Fine-Tuned IndoBERT**:
   - **Klasifikasi Sentimen 3-Kelas**: *Positif*, *Netral*, *Negatif*.
   - **Klasifikasi Emosi Plutchik 9-Kelas**: *Joy*, *Trust*, *Anticipation*, *Anger*, *Fear*, *Sadness*, *Disgust*, *Surprise*, dan *Neutral/Informatif* dengan *hybrid valence alignment* serta akselerasi inferensi `FP16`.
3. **Multiplatform Social Network Analysis (SNA) & Co-Amplification Detection**:
   - Konstruksi graf interaksi hibrida (`@mention` + deteksi ko-amplifikasi narasi identik/*buzzer*) menggunakan **NetworkX**, lengkap dengan metrik *PageRank*, *Betweenness Centrality*, *In/Out-Degree*, deteksi komunitas *Greedy Modularity*, visualisasi interaktif **PyVis**, dan ekspor **Gephi (`.gexf`)**.
4. **Interactive Streamlit Marketing Intelligence Dashboard**:
   - Menyajikan **30 halaman laporan visual tematik** serta **7 tab analitik mendalam** (termasuk *Live IndoBERT Model Tester*) untuk mendukung pengambilan keputusan pemasaran dan kebijakan berbasis data.

---

## 🗂️ Struktur Direktori Utama

```text
IndoBERT_SNA_MT_EV/
├── app.py                         # Aplikasi Utama Streamlit Dashboard EV
├── run_pipeline.py                # Master One-Door CLI Runner (End-to-End)
├── cleaning_data.py               # Entrypoint Konsolidasi & Pembersihan Korpus
├── colab_cells/                   # Engine Scraper 7 Platform (Windows & Linux Headless)
│   ├── cell_02_config.py          # Konfigurasi 45 Keyword EV, Dedup URL & Auto-Cooldown
│   ├── cell_03_youtube.py         # Engine YouTube Data API v3 (Time-Window Adaptive)
│   ├── cell_04_twitter.py         # Engine Twitter/X (Top + Latest)
│   ├── cell_05_tiktok.py          # Engine TikTok (Top + Video + Photo)
│   ├── cell_06_news.py            # Engine Google News & Bing News (Redirect Unwrapper)
│   ├── cell_07_instagram.py       # Engine Instagram 2-Stage URL Queue & Account Rotation
│   ├── cell_08_threads.py         # Engine Meta Threads (Top + Recent)
│   ├── cell_09_facebook.py        # Engine Facebook (Per-Year 2024–2026 Filtering)
│   └── run_*_only.py              # Runner Mandiri Tiap Platform
├── models/                        # Fine-Tuning & Inferensi Dual-Model IndoBERT
│   ├── train_indobert.py          # Pelatihan IndoBERT Sentimen (3 Kelas)
│   ├── train_indobert_9_emotions.py # Pelatihan IndoBERT Emosi Plutchik (9 Kelas)
│   └── infer_sentiment.py         # Inferensi Cepat FP16 + Dynamic Padding
├── sna/                           # Konstruksi Graf Multiplatform SNA & Ekspor Gephi
│   ├── build_sentiment_sna.py     # Builder Graf .gexf & Ringkasan Metrik Topik EV
│   └── output/                    # File Graf Jaringan (.gexf & .json)
├── src/                           # Modul Analitik, Slide Visual & Komponen UI Streamlit
├── tools/                         # Pembersihan Data & Sampling Gold Standard
├── .env.example                   # Template Konfigurasi Environment & Kredensial
└── requirements.txt               # Daftar Pustaka Python
```

---

## 🚀 Cara Menjalankan (One-Door CLI)

1. **Instalasi Dependensi & Konfigurasi `.env`**:
   ```bash
   pip install -r requirements.txt
   cp .env.example .env
   ```

2. **Cek Status Korpus, Model & Graf SNA**:
   ```bash
   python run_pipeline.py status
   ```

3. **Menjalankan Akuisisi Data Per Platform**:
   ```bash
   python run_pipeline.py yt          # YouTube
   python run_pipeline.py news        # Online News
   python run_pipeline.py tw          # Twitter / X
   python run_pipeline.py th          # Threads
   python run_pipeline.py tt          # TikTok
   python run_pipeline.py fb          # Facebook
   python run_pipeline.py ig-urls     # Instagram Tahap 1 (Kumpul Antrean URL)
   python run_pipeline.py ig-scrape   # Instagram Tahap 2 (Ekstrak Detail Post)
   ```

4. **Menjalankan Pipeline Pasca-Scraping (`Cleaning -> Inferensi IndoBERT -> SNA`)**:
   ```bash
   python run_pipeline.py post-scrape
   ```

5. **Menjalankan Dashboard Marketing Intelligence**:
   ```bash
   python run_pipeline.py dashboard
   ```
