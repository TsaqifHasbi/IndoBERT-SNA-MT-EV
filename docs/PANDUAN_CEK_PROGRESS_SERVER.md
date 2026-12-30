# 📘 Buku Panduan Cek Progres Scraping Server (`SNA-EV`)

Panduan cepat (siap copas di **PowerShell** laptop) untuk memantau progres *scraping* 7 platform Tugas Akhir EV di server `chickuro@100.71.56.44`.

---

## 1. Cek Ringkasan Lengkap (Status Jumlah Data + Tmux + Log Terbaru)

Jalankan 1 baris ini untuk melihat **jumlah baris semua 7 platform**, sesi `tmux` yang masih aktif, dan 8 baris log terakhir tiap scraper:

```powershell
ssh chickuro@100.71.56.44 "echo '=== TMUX AKTIF ==='; tmux ls; ~/SNA-KEMENPU/.venv/bin/python ~/SNA-EV/run_pipeline.py status; echo '=== LOG TERBARU ==='; tail -n 8 ~/SNA-EV/yt.log ~/SNA-EV/news.log ~/SNA-EV/fb.log ~/SNA-EV/tt.log ~/SNA-EV/ig.log"
```

---

## 2. Cek Status Jumlah Data Saja (Cepat & Ringkas)

```powershell
ssh chickuro@100.71.56.44 "tmux ls; ~/SNA-KEMENPU/.venv/bin/python ~/SNA-EV/run_pipeline.py status"
```

---

## 3. Intip Log Detail Per Platform (25 Baris Terakhir)

- **Instagram (`ev-ig`):**
  ```powershell
  ssh chickuro@100.71.56.44 "tail -n 25 ~/SNA-EV/ig.log"
  ```
- **Facebook (`ev-fb`):**
  ```powershell
  ssh chickuro@100.71.56.44 "tail -n 25 ~/SNA-EV/fb.log"
  ```
- **TikTok (`ev-tt`):**
  ```powershell
  ssh chickuro@100.71.56.44 "tail -n 25 ~/SNA-EV/tt.log"
  ```
- **YouTube (`ev-yt`):**
  ```powershell
  ssh chickuro@100.71.56.44 "tail -n 25 ~/SNA-EV/yt.log"
  ```
- **News (`ev-news`):**
  ```powershell
  ssh chickuro@100.71.56.44 "tail -n 25 ~/SNA-EV/news.log"
  ```

---

## 4. Tarik Semua Hasil CSV dari Server ke Laptop (Saat Sudah Selesai)

Jalankan ini jika seluruh scraping sudah beres (atau saat sudah siap lanjut *Cleaning → IndoBERT → SNA* di laptop):

```powershell
scp chickuro@100.71.56.44:~/SNA-EV/ScrapeData/scraped_*_Only.csv "d:\Project_Streamlit\IndoBERT_SNA_MT_EV\ScrapeData\"
```

---

## 5. Catatan Penting
- Sesi `tmux` untuk EV: `ev-ig`, `ev-fb`, `ev-tt`, `ev-yt`, `ev-news` *(sedangkan `ev-tw` & `ev-th` sudah selesai 100%)*.
- Jika sebuah sesi `ev-*` sudah **hilang dari `tmux ls`**, artinya platform tersebut sudah **selesai 100%** (atau berhenti — cek `tail -n 25` log-nya untuk memastikan).
- **Aman menutup PowerShell / mematikan laptop** kapan saja; semua proses tetap berjalan di server.
