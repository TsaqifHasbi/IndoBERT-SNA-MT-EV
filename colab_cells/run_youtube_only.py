import os
import sys

# Fix Windows console encoding immediately before any imports print emojis
if sys.platform == 'win32':
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

import pandas as pd
from cell_02_config import TOPICS, OUTPUT_DIR
from cell_03_youtube import scrape_youtube

print("=" * 60)
print("🚀 MEMULAI SCRAPING YOUTUBE (FULL CRAWL RESMI)")
print("📅 Rentang Tanggal Target: 1 Januari 2024 s.d. 30 September 2026")
print("🎯 Mode: Ekstraksi Maksimal Tanpa Batasan Jumlah Data")
print("🔄 Auto-Resume & Deduplikasi URL (Idempotent): Aktif")
print("=" * 60)

all_results = []
total_keywords = sum(len(kws) for kws in TOPICS.values())
current_kw = 1

temp_path = os.path.join(OUTPUT_DIR, "scraped_YouTube_Only.csv")
read_path = temp_path
existing_urls = set()

# AUTO-RESUME: Cek CSV yang sudah ada
if os.path.exists(read_path):
    try:
        df_existing = pd.read_csv(read_path)
        if 'url' in df_existing.columns:
            existing_urls = set(df_existing['url'].dropna().unique())
        all_results = df_existing.to_dict('records')
        print(f"[INFO] Melanjutkan dari file yang ada ({os.path.basename(read_path)})!")
        print(f"       - {len(existing_urls):,} video unik sudah tersimpan di CSV")
        print(f"       - Data yang sudah ada akan otomatis di-skip (tidak akan ada duplikat)")
    except Exception as e:
        print(f"[WARN] Gagal membaca CSV lama: {e}")

# Progres jendela waktu yang sudah tuntas (agar re-run setelah kuota reset tidak mengulang dari nol)
import json
done_path = os.path.join(OUTPUT_DIR, ".youtube_windows_done.json")
done_windows = set()
if os.path.exists(done_path) and '--fresh' not in sys.argv:
    try:
        with open(done_path, 'r', encoding='utf-8') as f:
            done_windows = set(json.load(f))
        print(f"       - {len(done_windows):,} jendela waktu (keyword x periode) sudah tuntas, akan di-skip")
    except Exception:
        done_windows = set()


def _save_done_windows():
    try:
        with open(done_path, 'w', encoding='utf-8') as f:
            json.dump(sorted(done_windows), f)
    except Exception:
        pass

print()
print("=" * 60)
print("[OK] KONFIGURASI SELESAI")
print(f"[INFO] Topik: {len(TOPICS)} topik")
print(f"[INFO] Keywords: {total_keywords} variasi keyword")
print("=" * 60)

for topic, keywords in TOPICS.items():
    print(f"\n[TOPIK] {topic}: {len(keywords)} keywords")
    for kw in keywords[:5]:
        print(f"   - {kw}")
    if len(keywords) > 5:
        print(f"   - ... dan {len(keywords) - 5} lainnya")

print()

for topic, keywords in TOPICS.items():
    print(f"\n{'=' * 40}")
    print(f"[{topic}] Memproses {len(keywords)} keyword...")
    print(f"{'=' * 40}")

    for i, kw in enumerate(keywords):
        print(f"\n  [{current_kw}/{total_keywords}] Keyword: '{kw}'")

        # FULL CRAWL TANPA BATAS JUMLAH: Mengambil seluruh data dalam rentang 1 Jan 2024 - 30 Sep 2026
        target_results = int(os.environ.get('TARGET_RESULTS', 50000))
        current_count = sum(1 for r in all_results if r.get('keyword') == kw)
        print(f"  [RUN] Keyword '{kw}' (Sudah ada di CSV: {current_count} data). Mencari data baru tanpa batas dalam rentang target...")

        try:
            from cell_02_config import parse_to_standard_wib, is_in_ta_date_range, generate_time_windows, split_window
            # TIME-WINDOW SLICING ADAPTIF:
            # YouTube Search API hanya mengembalikan maks ~500 video per query.
            # Rentang TA dipecah per kuartal; kuartal yang "mentok" (>= 450 hasil)
            # dipecah lagi per bulan, lalu per minggu, agar tidak ada video yang terlewat.
            data = []
            new_added = 0
            queue = [(s, e, 'quarter') for s, e in generate_time_windows('quarter')]
            next_gran = {'quarter': 'month', 'month': 'week', 'week': 'day'}
            while queue:
                w_s, w_e, gran = queue.pop(0)
                win_key = f"{kw}|{w_s}|{w_e}"
                if win_key in done_windows:
                    continue  # Jendela ini sudah tuntas di run sebelumnya (hemat kuota API)
                print(f"    [WINDOW {gran.upper()}] {w_s} s.d. {w_e} ...")
                part = scrape_youtube(kw, max_results=target_results, published_after=w_s, published_before=w_e) or []
                if len(part) >= 450 and gran in next_gran:
                    sub = next_gran[gran]
                    print(f"    [UNLIMITED BYPASS] Server YouTube mentok di {len(part)} video pada periode ini -> Otomatis memecah per {sub.upper()} untuk menyedot seluruh sisa video tanpa batas...")
                    queue = [(s, e, sub) for s, e in split_window(w_s, w_e, sub)] + queue
                    is_leaf = False
                else:
                    is_leaf = True

                # Ingest langsung per jendela agar progres tidak hilang saat kuota habis
                for d in part:
                    d['topic'] = topic
                    v_url = d.get('url')
                    if not v_url or v_url in existing_urls:
                        continue  # Skip jika data sudah pernah ada
                    c_raw = d.get('created_at', '')
                    if not is_in_ta_date_range(c_raw):
                        continue  # Validasi ketat 1 Jan 2024 - 30 Sep 2026
                    wib_str, date_str, y = parse_to_standard_wib(c_raw)
                    d['created_at'] = wib_str
                    d['date'] = date_str
                    d['year'] = y
                    existing_urls.add(v_url)
                    all_results.append(d)
                    new_added += 1
                if is_leaf:
                    # Hanya jendela terkecil (tidak dipecah lagi) yang ditandai tuntas
                    done_windows.add(win_key)
                    _save_done_windows()

            if new_added:
                print(f"  [OK] +{new_added} video baru ditambahkan untuk keyword '{kw}' (total di CSV: {len(all_results)})")
            else:
                print(f"  [INFO] Tidak ada data baru untuk keyword '{kw}'")

        except SystemExit:
            # Kuota habis — simpan semua data yang sudah terkumpul, lalu keluar
            print("\n[!] KUOTA HABIS — menyimpan data yang sudah terkumpul...")
            df_save = pd.DataFrame(all_results)
            if 'url' in df_save.columns and len(df_save) > 0:
                df_save.drop_duplicates(subset=['url'], inplace=True)
            df_save.to_csv(temp_path, index=False, encoding='utf-8-sig')
            print(f"[OK] {len(df_save)} data tersimpan ke {temp_path}")
            print("[INFO] Jalankan ulang script ini setelah kuota reset (~14:00 WIB besok). Data lama aman tidak akan terduplikasi.")
            sys.exit(0)

        except Exception as e:
            print(f"  [ERROR] Scraping gagal pada keyword '{kw}': {e}")

        current_kw += 1

        # SIMPAN LANGSUNG + DEDUPLIKASI by URL (Primary Key)
        df_temp = pd.DataFrame(all_results)
        if 'url' in df_temp.columns and len(df_temp) > 0:
            before = len(df_temp)
            df_temp.drop_duplicates(subset=['url'], inplace=True)
            removed = before - len(df_temp)
            if removed > 0:
                print(f"  [DEDUP] Dihapus {removed} duplikat URL.")
                all_results = df_temp.to_dict('records')
        df_temp.to_csv(temp_path, index=False, encoding='utf-8-sig')
        print(f"  [SAVE] Total data di CSV: {len(df_temp)}")

# Final dedup & save (URL sebagai Primary Key)
df_final = pd.DataFrame(all_results)
if 'url' in df_final.columns and len(df_final) > 0:
    df_final.drop_duplicates(subset=['url'], inplace=True)
df_final.to_csv(temp_path, index=False, encoding='utf-8-sig')

print("\n" + "=" * 60)
print("🎉 SELESAI! Scraping YouTube berhasil.")
print(f"📊 Total data final: {len(df_final)} baris")
print(f"📁 Tersimpan di: {temp_path}")
print("=" * 60)
