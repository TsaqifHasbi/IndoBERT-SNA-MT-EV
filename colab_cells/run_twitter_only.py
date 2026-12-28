import os
import sys
import pandas as pd

# Pastikan mode TA Elektrifikasi aktif
if os.environ.get('PROJECT_MODE') != 'ELEKTRIFIKASI' and '--ta' not in sys.argv:
    os.environ['PROJECT_MODE'] = 'ELEKTRIFIKASI'
    sys.argv.append('--ta')

from cell_02_config import TOPICS, OUTPUT_DIR, detect_topic
from cell_04_twitter import scrape_twitter, load_seen_urls, reset_tracking

# Fix Windows console encoding
if sys.platform == 'win32':
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

print("=" * 60)
print("🚀 MEMULAI SCRAPING TWITTER/X (FULL CRAWL RESMI)")
print("📅 Rentang Tanggal Target: 1 Januari 2024 s.d. 30 September 2026")
print("🎯 Mode: Ekstraksi Maksimal Tanpa Batasan Jumlah Data")
print("🔄 Auto-Resume & Deduplikasi URL (Idempotent): Aktif")
print("=" * 60)

all_results = []
total_keywords = sum(len(kws) for kws in TOPICS.values())
current_kw = 1

temp_path = os.path.join(OUTPUT_DIR, "scraped_Twitter_Only.csv")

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

# Granularitas slicing: --slice quarter (default) | month | year
SLICE_GRAN = 'quarter'
for _i, _a in enumerate(sys.argv):
    if _a == '--slice' and _i + 1 < len(sys.argv):
        SLICE_GRAN = sys.argv[_i + 1].strip().lower()
    elif _a.startswith('--slice='):
        SLICE_GRAN = _a.split('=', 1)[1].strip().lower()
print(f"[INFO] Time-window slicing per: {SLICE_GRAN}")

# Progres jendela waktu (resume tanpa mengulang jendela yang sudah tuntas)
import json
done_path = os.path.join(OUTPUT_DIR, f".twitter_windows_done_{SLICE_GRAN}.json")
done_windows, empty_keywords = set(), set()
if os.path.exists(done_path) and '--fresh' not in sys.argv:
    try:
        with open(done_path, encoding='utf-8') as _f:
            _st = json.load(_f)
        done_windows, empty_keywords = set(_st.get('done', [])), set(_st.get('empty', []))
        print(f"       - {len(done_windows):,} jendela (keyword x periode) sudah tuntas, akan di-skip")
    except Exception:
        pass


def _save_done_windows():
    try:
        with open(done_path, 'w', encoding='utf-8') as _f:
            json.dump({'done': sorted(done_windows), 'empty': sorted(empty_keywords)}, _f)
    except Exception:
        pass


def save_twitter_checkpoint(records, filepath):
    """
    Fungsi jaminan penyimpanan langsung ke CSV untuk Twitter:
    - Melakukan deduplikasi berbasis 'url'
    - Menata urutan kolom standar
    - Menulis file CSV dengan utf-8-sig
    - Memaksa flush ke disk sistem
    """
    cols_order = [
        'post_id', 'platform', 'post_type', 'author', 'handle',
        'content', 'created_at', 'likes', 'comments', 'retweets', 'url',
        'keyword', 'scraped_at', 'topic', 'description'
    ]
    if len(records) > 0:
        df_save = pd.DataFrame(records)
        if 'url' in df_save.columns:
            before_len = len(df_save)
            mask_has_url = df_save['url'].notna() & (df_save['url'] != '')
            df_with_url = df_save[mask_has_url].drop_duplicates(subset=['url'], keep='first')
            df_no_url = df_save[~mask_has_url]
            df_save = pd.concat([df_with_url, df_no_url], ignore_index=True)
            removed = before_len - len(df_save)
            if removed > 0:
                print(f"  [DEDUP] Dihapus {removed} duplikat URL.")
        ordered = [c for c in cols_order if c in df_save.columns] + [c for c in df_save.columns if c not in cols_order]
        df_save = df_save[ordered]
    else:
        df_save = pd.DataFrame(columns=cols_order)

    df_save.to_csv(filepath, index=False, encoding='utf-8-sig')
    sys.stdout.flush()
    return len(df_save)

for topic, keywords in TOPICS.items():
    print(f"\n{'=' * 40}")
    print(f"[{topic}] Memproses {len(keywords)} keyword...")
    print(f"{'=' * 40}")

    for i, kw in enumerate(keywords):
        # FULL CRAWL: Ambil data semaksimal mungkin dalam rentang 1 Jan 2024 - 30 Sep 2026
        target_results = int(os.environ.get("TARGET_RESULTS", 50000))
        current_count = sum(1 for r in all_results if r.get('keyword') == kw)
        print(f"\n  [{current_kw}/{total_keywords}] Keyword: '{kw}' (Sudah ada di CSV: {current_count} data). Mencari data baru...")

        def _ingest(items):
            # Filter rentang TA + topik, lalu langsung simpan ke CSV (progres aman per jendela)
            global all_results
            from cell_02_config import is_in_ta_date_range, parse_to_standard_wib
            known = {r.get('url') for r in all_results}
            added = 0
            for d in items:
                c_raw = d.get('created_at', '')
                if not is_in_ta_date_range(c_raw):
                    continue  # Filter rentang 1 Jan 2024 - 30 Sep 2026
                wib_str, date_str, y = parse_to_standard_wib(c_raw)
                d['created_at'] = wib_str
                d['date'] = date_str
                d['year'] = y
                d['topic'] = detect_topic(d.get('content', '')) or d.get('topic') or topic
                v_url = d.get('url')
                if v_url and v_url not in known:
                    known.add(v_url)
                    all_results.append(d)
                    added += 1
            if added:
                save_twitter_checkpoint(all_results, temp_path)
            return added

        try:
            import cell_04_twitter
            from cell_02_config import generate_time_windows, exclusive_end
            # PASS 1: rentang penuh 1 Jan 2024 - 30 Sep 2026
            full_key = f"{kw}|FULL"
            if full_key not in done_windows:
                n = _ingest(scrape_twitter(kw, max_results=target_results) or [])
                print(f"    [PASS FULL] +{n} tweet baru")
                if cell_04_twitter.LAST_SEARCH_EMPTY:
                    empty_keywords.add(kw)
                done_windows.add(full_key)
                _save_done_windows()

            # PASS 2: TIME-WINDOW SLICING. Tab "Latest" X berhenti memuat setelah kedalaman
            # tertentu, jadi tweet lama sering tidak terjangkau di pass rentang penuh.
            # Dengan memecah per kuartal/bulan, tiap jendela di-scroll sampai mentok sendiri.
            if kw in empty_keywords:
                print(f"    [SKIP SLICING] '{kw}' tidak punya hasil sama sekali di rentang penuh.")
            else:
                for w_s, w_e in generate_time_windows(SLICE_GRAN):
                    win_key = f"{kw}|{w_s}|{w_e}"
                    if win_key in done_windows:
                        continue
                    print(f"    [WINDOW {SLICE_GRAN.upper()}] {w_s} s.d. {w_e}")
                    part = scrape_twitter(kw, max_results=target_results, since=w_s, until=exclusive_end(w_e)) or []
                    n = _ingest(part)
                    print(f"    [WINDOW {w_s}..{w_e}] +{n} tweet baru (Total CSV: {len(all_results):,})")
                    done_windows.add(win_key)
                    _save_done_windows()

        except KeyboardInterrupt:
            print("\n\n  [!] DIHENTIKAN OLEH USER (Ctrl+C) — menyimpan data yang sudah terkumpul...")
            total_saved = save_twitter_checkpoint(all_results, temp_path)
            print(f"  [OK] {total_saved:,} data tersimpan ke {temp_path}")
            sys.exit(0)

        except Exception as e:
            print(f"  [ERROR] Scraping gagal pada keyword '{kw}': {e}")
            total_saved = save_twitter_checkpoint(all_results, temp_path)
            print(f"  [SAVE] Data tersimpan ({total_saved:,} baris) sebelum recovery.")
            print("  [INFO] Merestart Chrome untuk keyword berikutnya...")
            import cell_04_twitter
            try:
                cell_04_twitter._init_driver()
            except Exception:
                cell_04_twitter.TWITTER_DRIVER = None

        finally:
            # JAMINAN 100%: TIAP KEYWORD SELESAI LANGSUNG FLUSH KE CSV
            total_now = save_twitter_checkpoint(all_results, temp_path)
            try:
                all_results = pd.read_csv(temp_path, encoding='utf-8-sig').to_dict('records')
            except Exception:
                pass
            print(f"  💾 [SAVED] Keyword [{current_kw}/{total_keywords}] '{kw}' selesai! Total data Twitter tersimpan di CSV: {total_now:,} baris.")
            sys.stdout.flush()

        current_kw += 1

# Final dedup & save (URL sebagai Primary Key)
total_final = save_twitter_checkpoint(all_results, temp_path)
df_final = pd.read_csv(temp_path, encoding='utf-8-sig')

print(f"\n{'=' * 60}")
print(f"🎉 SELESAI! Total {len(df_final):,} data Twitter unik berhasil disimpan ke:")
print(temp_path)
if 'topic' in df_final.columns and len(df_final) > 0:
    print(f"\nDistribusi topik:")
    print(df_final['topic'].value_counts().to_string())
print("=" * 60)
