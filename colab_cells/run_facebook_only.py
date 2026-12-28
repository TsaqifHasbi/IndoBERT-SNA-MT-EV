import os
import sys
import time
import shutil
import pandas as pd

# Fix Windows console encoding SEBELUM import apapun
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

os.environ["PROJECT_MODE"] = "ELEKTRIFIKASI"
if "--ta" not in sys.argv:
    sys.argv.append("--ta")

cur_dir = os.path.dirname(os.path.abspath(__file__))
if cur_dir not in sys.path:
    sys.path.insert(0, cur_dir)

from cell_02_config import (
    TOPICS,
    OUTPUT_DIR,
    detect_topic,
    is_in_ta_date_range,
    parse_to_standard_wib,
    RealtimeCsvSaver,
    atomic_save_csv_df,
    UNLIMITED,
)
import cell_09_facebook
from cell_09_facebook import (
    scrape_facebook,
    load_seen_urls,
    reset_tracking,
    _force_relogin,
    enrich_single_facebook_post,
)

os.makedirs(OUTPUT_DIR, exist_ok=True)
temp_path = os.path.join(OUTPUT_DIR, "scraped_Facebook_Only.csv")

if "--relogin" in sys.argv or "--fresh-login" in sys.argv:
    print("[INFO] Parameter --relogin terdeteksi: mereset session untuk login akun baru...")
    _force_relogin()

if "--fix-truncated" in sys.argv or "--rescue-truncated" in sys.argv:
    print("\n" + "=" * 60)
    print("🛠️ MODE RESCUE: MEMPERBAIKI CAPTION FACEBOOK TERPOTONG PADA CSV")
    print("=" * 60)
    if not os.path.exists(temp_path):
        print(f"[ERROR] File {temp_path} tidak ditemukan!")
        sys.exit(1)

    try:
        df_fb = pd.read_csv(temp_path, encoding="utf-8-sig")
    except Exception:
        df_fb = pd.read_csv(temp_path)

    print(f"[INFO] Total data di CSV: {len(df_fb):,} baris")
    is_trunc = (
        df_fb["content"].isna()
        | df_fb["content"].str.contains(r"(\.\.\.|…)\s*$", regex=True, na=False)
        | df_fb["content"].str.contains(r"\b(see more|lihat selengkapnya|selengkapnya)\b", case=False, na=False)
        | (df_fb["content"].str.len() < 70)
    )
    idx_to_fix = df_fb[is_trunc].index.tolist()
    print(f"[TARGET] Ditemukan {len(idx_to_fix):,} postingan Facebook terindikasi terpotong.")
    if not idx_to_fix:
        print("[OK] Semua caption Facebook di CSV sudah lengkap!")
        sys.exit(0)

    backup_file = os.path.join(OUTPUT_DIR, "scraped_Facebook_Only_BEFORE_RESCUE.csv")
    atomic_save_csv_df(df_fb, backup_file, encoding="utf-8-sig")
    fixed_count = 0
    try:
        for step, idx in enumerate(idx_to_fix, 1):
            row = df_fb.loc[idx]
            url_post = row.get("url", "")
            old_content = str(row.get("content", ""))
            print(f"[{step}/{len(idx_to_fix)}] Membuka URL: {url_post}")
            details = enrich_single_facebook_post(url_post)
            new_content = details.get("caption", "")
            if new_content and len(new_content) > len(old_content):
                df_fb.loc[idx, "content"] = new_content
                if details.get("likes") and str(details["likes"]).isdigit() and int(details["likes"]) > row.get("likes", 0):
                    df_fb.loc[idx, "likes"] = int(details["likes"])
                fixed_count += 1
                print(f"  [RESCUED] {len(old_content)} -> {len(new_content)} karakter!")
            if step % 10 == 0:
                atomic_save_csv_df(df_fb, temp_path, encoding="utf-8-sig")
            time.sleep(1.8)
    except KeyboardInterrupt:
        print("\n[!] Dihentikan user (Ctrl+C). Menyimpan hasil...")
    finally:
        atomic_save_csv_df(df_fb, temp_path, encoding="utf-8-sig")
        print(f"\n[SELESAI] Total {fixed_count} caption Facebook diperluas ke {temp_path}!")
        sys.exit(0)

print("=" * 65)
print("🚀 MEMULAI SCRAPING FACEBOOK (SORTING PER-TAHUN 2026/2025/2024)")
print("📅 Rentang Tanggal Target : 1 Januari 2024 s.d. 30 September 2026")
print("📑 Mode Tab & Filter      : Tab Top/All + Top Posts + Recent Posts per Tahun")
print("🤖 Zero-Touch Cooldown    : Aktif (Tanpa Manual Enter saat Rate Limit)")
print("💾 Penyimpanan            : RealtimeCsvSaver O(1) Atomik & Anti-Duplikat URL")
print("=" * 65)

all_results = []
is_fresh = "--fresh" in sys.argv or "--reset" in sys.argv

if os.path.exists(temp_path) and not is_fresh:
    try:
        try:
            df_existing = pd.read_csv(temp_path, encoding="utf-8-sig", low_memory=False)
        except Exception:
            df_existing = pd.read_csv(temp_path, low_memory=False)
        all_results = df_existing.to_dict("records")
        if "url" in df_existing.columns:
            load_seen_urls(set(df_existing["url"].dropna().unique()))
        print(f"[INFO] Auto-Resume aktif: {len(all_results):,} data Facebook sudah tersimpan di CSV.")
    except Exception as e:
        print(f"[WARN] Gagal membaca CSV lama: {e}")
        reset_tracking()
else:
    if is_fresh and os.path.exists(temp_path):
        backup_p = os.path.join(OUTPUT_DIR, "scraped_Facebook_Only_BACKUP.csv")
        try:
            shutil.copy2(temp_path, backup_p)
            print(f"[BACKUP] File CSV lama diamankan ke {backup_p}")
        except Exception:
            pass
    reset_tracking()

FB_COLS_ORDER = [
    "post_id", "platform", "post_type", "author", "handle", "content",
    "created_at", "date", "year", "likes", "comments", "shares",
    "url", "keyword", "scraped_at", "topic", "description",
]
saver = RealtimeCsvSaver(
    temp_path,
    records=all_results,
    cols_order=FB_COLS_ORDER,
    encoding="utf-8-sig",
    batch_size=5,
    flush_interval_sec=10.0,
    clean_newlines=True,
    label="FACEBOOK",
)

total_keywords = sum(len(kws) for kws in TOPICS.values())
current_kw = 1

try:
    for topic, keywords in TOPICS.items():
        print(f"\n{'=' * 48}")
        print(f"[{topic}] Memproses {len(keywords)} keyword...")
        print(f"{'=' * 48}")

        for kw in keywords:
            target_results = int(os.environ.get("TARGET_RESULTS", UNLIMITED))
            current_count = sum(1 for r in saver.records if r.get("keyword") == kw)
            print(f"\n  [{current_kw}/{total_keywords}] Keyword: '{kw}' (Di CSV: {current_count:,} data) -> Crawl 2026/2025/2024...")

            added_in_kw = [0]

            def _ingest_fb(post_item, auto_flush=True):
                c_raw = post_item.get("created_at", "")
                if not is_in_ta_date_range(c_raw):
                    return False
                wib_str, date_str, y = parse_to_standard_wib(c_raw)
                post_item["created_at"] = wib_str
                post_item["date"] = date_str
                post_item["year"] = y
                post_item["topic"] = detect_topic(post_item.get("content", "")) or post_item.get("topic") or topic
                if saver.upsert(post_item, update_existing=True, auto_flush=auto_flush):
                    added_in_kw[0] += 1
                    return True
                return False

            try:
                data = scrape_facebook(
                    kw,
                    max_results=target_results,
                    on_item_scraped=lambda item: _ingest_fb(item, auto_flush=True),
                ) or []
                for d in data:
                    _ingest_fb(d, auto_flush=False)

                tot_now = saver.flush(force=True)
                print(f"  💾 [SAVED] Keyword [{current_kw}/{total_keywords}] '{kw}' selesai! +{added_in_kw[0]:,} post baru | Total CSV: {tot_now:,}")
            except KeyboardInterrupt:
                raise
            except Exception as e:
                print(f"  [ERROR] Gagal pada keyword '{kw}': {e}")
                saver.flush(force=True)
                try:
                    if cell_09_facebook.FB_DRIVER is not None:
                        cell_09_facebook.FB_DRIVER.quit()
                except Exception:
                    pass
                cell_09_facebook.FB_DRIVER = None
                time.sleep(3)

            current_kw += 1

except KeyboardInterrupt:
    print("\n\n  [!] DIHENTIKAN OLEH USER (Ctrl+C) — menyimpan seluruh data Facebook secara atomik...")
    tot_saved = saver.flush(force=True)
    print(f"  [OK] {tot_saved:,} data aman tersimpan ke {temp_path}")
    sys.exit(0)

tot_final = saver.flush(force=True)
print("\n" + "=" * 65)
print(f"🎉 SELESAI! Total {tot_final:,} data Facebook unik berhasil disimpan ke:")
print(temp_path)
print("=" * 65)
