import os
import sys
import time
import pandas as pd
from cell_02_config import TOPICS, OUTPUT_DIR, detect_topic
from cell_08_threads import scrape_threads, load_seen_urls, reset_tracking

# Fix Windows console encoding
if sys.platform == 'win32':
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

print("=" * 60)
print("🚀 MEMULAI SCRAPING THREADS (FULL CRAWL TANPA BATASAN)")
print("📅 Rentang Tanggal Target: 1 Januari 2024 s.d. 30 September 2026")
print("🎯 Mode: Ekstraksi Maksimal Tanpa Batasan Jumlah Data")
print("🎯 Folder Output: " + str(OUTPUT_DIR))
print("🔍 Tab: Top (Populer) -> Recent (Terbaru) [Tanpa Profile]")
print("🔄 Auto-Resume & Deduplikasi URL (Idempotent): Aktif")
print("=" * 60)

all_results = []
total_keywords = sum(len(kws) for kws in TOPICS.values())
current_kw = 1

temp_path = os.path.join(OUTPUT_DIR, "scraped_Threads_Only.csv")

# AUTO-RESUME: Cek CSV yang sudah ada
if os.path.exists(temp_path):
    try:
        try:
            df_existing = pd.read_csv(temp_path, encoding='utf-8-sig')
        except Exception:
            df_existing = pd.read_csv(temp_path)

        all_results = df_existing.to_dict('records')

        # Load existing URLs untuk deduplikasi global
        if 'url' in df_existing.columns:
            existing_urls = set(df_existing['url'].dropna().unique())
            load_seen_urls(existing_urls)

        print(f"[INFO] Melanjutkan dari file yang ada!")
        print(f"       - {len(all_results):,} data sudah tersimpan di CSV")
    except Exception as e:
        print(f"[WARN] Gagal membaca CSV lama: {e}")
        reset_tracking()
else:
    reset_tracking()

for topic, keywords in TOPICS.items():
    print(f"\n{'=' * 40}")
    print(f"[{topic}] Memproses {len(keywords)} keyword...")
    print(f"{'=' * 40}")

    for i, kw in enumerate(keywords):
        # FULL CRAWL TANPA BATAS: Ambil seluruh data dalam rentang 1 Jan 2024 - 30 Sep 2026
        target_results = int(os.environ.get("TARGET_RESULTS", 50000))

        current_count = 0
        if len(all_results) > 0:
            current_count = sum(1 for r in all_results if r.get('keyword') == kw)

        needed = target_results
        print(f"\n  [{current_kw}/{total_keywords}] Keyword: '{kw}' (Sudah ada di CSV: {current_count} data). Mencari seluruh data baru tanpa batasan kuota...")

        try:
            data = scrape_threads(kw, max_results=needed)

            valid_data = []
            from cell_02_config import is_in_ta_date_range, parse_to_standard_wib
            for d in data:
                c_raw = d.get('created_at', '')
                if not is_in_ta_date_range(c_raw):
                    continue  # Filter rentang 1 Jan 2024 - 30 Sep 2026
                wib_str, date_str, y = parse_to_standard_wib(c_raw)
                d['created_at'] = wib_str
                d['date'] = date_str
                d['year'] = y
                t_match = detect_topic(d.get('content', '')) or d.get('topic') or topic
                d['topic'] = t_match or topic
                valid_data.append(d)

            all_results.extend(valid_data)

            # SIMPAN LANGSUNG + DEDUPLIKASI by URL (Primary Key)
            df_temp = pd.DataFrame(all_results)
            if 'url' in df_temp.columns and len(df_temp) > 0:
                before = len(df_temp)
                mask_has_url = df_temp['url'].notna() & (df_temp['url'] != '')
                df_with_url = df_temp[mask_has_url].drop_duplicates(subset=['url'], keep='first')
                df_no_url = df_temp[~mask_has_url]
                df_temp = pd.concat([df_with_url, df_no_url], ignore_index=True)
                removed = before - len(df_temp)
                if removed > 0:
                    print(f"  [DEDUP] Dihapus {removed} duplikat URL.")
                    all_results = df_temp.to_dict('records')

            df_temp.to_csv(temp_path, index=False, encoding='utf-8-sig')
            print(f"  [OK] Tersimpan! Total data Threads unik di CSV: {len(df_temp):,} baris")

        except KeyboardInterrupt:
            print("\n\n  [!] DIHENTIKAN OLEH USER (Ctrl+C) — menyimpan data yang sudah terkumpul...")
            df_save = pd.DataFrame(all_results)
            if 'url' in df_save.columns and len(df_save) > 0:
                mask_has_url = df_save['url'].notna() & (df_save['url'] != '')
                df_with_url = df_save[mask_has_url].drop_duplicates(subset=['url'], keep='first')
                df_no_url = df_save[~mask_has_url]
                df_save = pd.concat([df_with_url, df_no_url], ignore_index=True)
            df_save.to_csv(temp_path, index=False, encoding='utf-8-sig')
            print(f"  [OK] {len(df_save)} data tersimpan ke {temp_path}")
            sys.exit(0)

        except Exception as e:
            print(f"  [ERROR] Scraping gagal pada keyword '{kw}': {e}")
            if all_results:
                df_save = pd.DataFrame(all_results)
                df_save.to_csv(temp_path, index=False, encoding='utf-8-sig')
                print(f"  [SAVE] Data tersimpan ({len(df_save)} baris) sebelum restart.")

            print("  [INFO] Merestart Chrome untuk keyword berikutnya...")
            import cell_08_threads
            if cell_08_threads.THREADS_DRIVER is not None:
                try:
                    cell_08_threads.THREADS_DRIVER.quit()
                except Exception:
                    pass
            cell_08_threads.THREADS_DRIVER = None
            cell_08_threads._kill_zombie_chrome()
            time.sleep(3)

        current_kw += 1

# Final dedup & save (URL sebagai Primary Key)
df_final = pd.DataFrame(all_results)
if 'url' in df_final.columns and len(df_final) > 0:
    mask_has_url = df_final['url'].notna() & (df_final['url'] != '')
    df_with_url = df_final[mask_has_url].drop_duplicates(subset=['url'], keep='first')
    df_no_url = df_final[~mask_has_url]
    df_final = pd.concat([df_with_url, df_no_url], ignore_index=True)
df_final.to_csv(temp_path, index=False, encoding='utf-8-sig')

print("\n" + "=" * 60)
print(f"🎉 SELESAI! Total {len(df_final):,} data Threads unik berhasil disimpan ke:")
print(temp_path)
if 'topic' in df_final.columns and len(df_final) > 0:
    print(f"\nDistribusi topik:")
    print(df_final['topic'].value_counts().to_string())
print("=" * 60)
