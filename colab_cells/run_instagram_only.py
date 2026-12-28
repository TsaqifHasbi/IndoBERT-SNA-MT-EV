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
if any(a in sys.argv for a in ("-h", "--help")):
    print(
        "Usage:\n"
        "  1) Tahap 1 — Kumpulkan SEMUA URL dari 45 keyword ke .ig_pending_urls.json:\n"
        "     python colab_cells/run_instagram_only.py --collect-only\n"
        "     (atau cukup: python colab_cells/run_instagram_only.py)\n\n"
        "  2) Tahap 2 — Scrape semua data detail post dari URL yang sudah terkumpul:\n"
        "     python colab_cells/run_instagram_only.py --scrape-urls\n\n"
        "  3) Jalankan Tahap 1 langsung lanjut Tahap 2:\n"
        "     python colab_cells/run_instagram_only.py --both\n\n"
        "  Opsi tambahan: --rescan | --no-google | --topic <NamaTopik> | --fix-truncated | --fresh"
    )
    sys.exit(0)

if "--ta" not in sys.argv:
    sys.argv.append("--ta")

cur_dir = os.path.dirname(os.path.abspath(__file__))
if cur_dir not in sys.path:
    sys.path.insert(0, cur_dir)

from cell_02_config import (
    TOPICS,
    OUTPUT_DIR,
    detect_topic,
    parse_to_standard_wib,
    is_in_ta_date_range,
    RealtimeCsvSaver,
    atomic_save_csv_df,
    UNLIMITED,
)
import cell_07_instagram
from cell_07_instagram import (
    collect_instagram_urls_only,
    extract_instagram_urls_from_queue,
    load_ig_url_queue,
    reset_ig_url_queue,
    load_seen_urls,
    reset_tracking,
    enrich_single_instagram_post,
)

os.makedirs(OUTPUT_DIR, exist_ok=True)
temp_path = os.path.join(OUTPUT_DIR, "scraped_Instagram_Only.csv")

scrape_only = any(a in sys.argv for a in ("--scrape-urls", "--scrape-only", "--extract-only", "--from-urls"))
run_both = any(a in sys.argv for a in ("--both", "--full", "--all-stages"))
collect_only = (not scrape_only) and (not run_both)
force_rescan = any(a in sys.argv for a in ("--rescan", "--find-new", "--refresh-urls"))
use_google = "--no-google" not in sys.argv
is_fresh = "--fresh" in sys.argv or "--reset" in sys.argv

# ==============================================================================
# MODE RESCUE CAPTION TERPOTONG (Opsional via --fix-truncated)
# ==============================================================================
if "--fix-truncated" in sys.argv or "--rescue-truncated" in sys.argv:
    print("\n" + "=" * 65)
    print("🛠️ MODE RESCUE: MEMPERBAIKI CAPTION INSTAGRAM TERPOTONG PADA CSV")
    print("=" * 65)
    if not os.path.exists(temp_path):
        print(f"[ERROR] File {temp_path} tidak ditemukan!")
        sys.exit(1)

    df_ig = pd.read_csv(temp_path, low_memory=False)
    is_trunc = (
        df_ig["content"].isna()
        | df_ig["content"].str.contains(r"(\.\.\.|…)\s*$", regex=True, na=False)
        | df_ig["content"].str.contains(r"\b(more|selengkapnya)\b", case=False, na=False)
        | (df_ig["content"].str.len() < 60)
    )
    idx_to_fix = df_ig[is_trunc].index.tolist()
    print(f"[TARGET] Ditemukan {len(idx_to_fix):,} postingan terindikasi terpotong.")
    if not idx_to_fix:
        print("[OK] Semua caption sudah lengkap!")
        sys.exit(0)

    backup_file = os.path.join(OUTPUT_DIR, "scraped_Instagram_Only_BEFORE_RESCUE.csv")
    atomic_save_csv_df(df_ig, backup_file, encoding="utf-8-sig")
    fixed_count = 0
    try:
        for step, idx in enumerate(idx_to_fix, 1):
            row = df_ig.loc[idx]
            url_post = row.get("url", "")
            old_content = str(row.get("content", ""))
            print(f"[{step}/{len(idx_to_fix)}] Membuka URL: {url_post}")
            details = enrich_single_instagram_post(url_post)
            new_content = details.get("content", "")
            if new_content and len(new_content) > len(old_content):
                df_ig.loc[idx, "content"] = new_content.replace("\n", " | ").replace("\r", "")
                if details.get("likes") and details["likes"] > row.get("likes", 0):
                    df_ig.loc[idx, "likes"] = details["likes"]
                fixed_count += 1
                print(f"  [RESCUED] {len(old_content)} -> {len(new_content)} char")
            if step % 10 == 0:
                atomic_save_csv_df(df_ig, temp_path, encoding="utf-8-sig")
            time.sleep(1.5)
    except KeyboardInterrupt:
        print("\n[!] Dihentikan user (Ctrl+C). Menyimpan hasil...")
    finally:
        atomic_save_csv_df(df_ig, temp_path, encoding="utf-8-sig")
        print(f"\n[SELESAI] Total {fixed_count} caption diperbarui ke {temp_path}!")
        sys.exit(0)

# ==============================================================================
# INISIALISASI DATA CSV & ANTREAN URL 2-TAHAP (ALA KEMENPU / LII TANPA BATASAN)
# ==============================================================================
all_results = []
if os.path.exists(temp_path) and not is_fresh:
    try:
        try:
            df_existing = pd.read_csv(temp_path, encoding="utf-8-sig", low_memory=False)
        except Exception:
            df_existing = pd.read_csv(temp_path, low_memory=False)
        all_results = df_existing.to_dict("records")
        if "url" in df_existing.columns:
            load_seen_urls(set(df_existing["url"].dropna().unique()))
        print(f"[INFO] Auto-Resume aktif: {len(all_results):,} data Instagram sudah tersimpan di CSV.")
    except Exception as e:
        print(f"[WARN] Gagal membaca CSV lama: {e}")
        reset_tracking()
else:
    if is_fresh and os.path.exists(temp_path):
        backup_p = os.path.join(OUTPUT_DIR, "scraped_Instagram_Only_BACKUP.csv")
        try:
            shutil.copy2(temp_path, backup_p)
            print(f"[BACKUP] File CSV lama diamankan ke {backup_p}")
        except Exception:
            pass
    reset_tracking()
    if is_fresh:
        reset_ig_url_queue()

IG_COLS_ORDER = [
    "post_id", "platform", "post_type", "author", "handle",
    "content", "created_at", "date", "year", "likes", "comments",
    "url", "keyword", "scraped_at", "topic", "description",
]
saver = RealtimeCsvSaver(
    temp_path,
    records=all_results,
    cols_order=IG_COLS_ORDER,
    encoding="utf-8-sig",
    batch_size=5,
    flush_interval_sec=10.0,
    clean_newlines=True,
    label="INSTAGRAM",
)

# Filter topik opsional via --topic
selected_topic_arg = None
target_custom_arg = None
for idx, arg in enumerate(sys.argv):
    if arg == "--topic" and idx + 1 < len(sys.argv):
        selected_topic_arg = sys.argv[idx + 1].strip()
    elif arg.startswith("--topic="):
        selected_topic_arg = arg.split("=", 1)[1].strip()
    elif arg in ("--target", "--limit") and idx + 1 < len(sys.argv):
        try:
            target_custom_arg = int(sys.argv[idx + 1].strip())
        except ValueError:
            pass
    elif arg.startswith("--target=") or arg.startswith("--limit="):
        try:
            target_custom_arg = int(arg.split("=", 1)[1].strip())
        except ValueError:
            pass

active_topics = dict(TOPICS)
if selected_topic_arg:
    clean_sel = selected_topic_arg.replace(" ", "_").lower()
    filtered = {k: v for k, v in active_topics.items() if clean_sel in k.lower() or k.lower() in clean_sel}
    if filtered:
        active_topics = filtered

total_keywords = sum(len(kws) for kws in active_topics.values())
max_per_kw = target_custom_arg if target_custom_arg else UNLIMITED

print("=" * 70)
print("🚀 SCRAPING INSTAGRAM 2-TAHAP (KUMPUL URL DULU -> EKSTRAK DATA)")
print("📅 Rentang Tanggal Target : 1 Januari 2024 s.d. 30 September 2026")
print("🎯 Kuota Data             : TANPA BATASAN JUMLAH (Uncapped Exhaustive)")
print("🗂️  Antrean URL Persisten  : ScrapeData/.ig_pending_urls.json (Ctrl+C Safe)")
print("🤖 Zero-Touch Cooldown    : Auto-Cooldown HTTP 429 (Tanpa Tekan Enter)")
print(f"🔑 Total Keyword Target   : {total_keywords} Keyword")
print("=" * 70)


def _quit_ig_driver():
    try:
        if cell_07_instagram.IG_DRIVER is not None:
            cell_07_instagram.IG_DRIVER.quit()
    except Exception:
        pass
    cell_07_instagram.IG_DRIVER = None


try:
    # ==========================================================================
    # TAHAP 1 GLOBAL: KUMPULKAN SELURUH URL DARI SEMUA KEYWORD TERLEBIH DAHULU
    # ==========================================================================
    if not scrape_only:
        print("\n" + "#" * 70)
        print("# TAHAP 1/2: MENGUMPULKAN SELURUH URL POST/REEL DARI SEMUA KEYWORD")
        print("#" * 70)
        kw_step = 1
        for topic, keywords in active_topics.items():
            print(f"\n[{topic}] Mengumpulkan URL untuk {len(keywords)} keyword...")
            for kw in keywords:
                print(f"\n  🔍 [Tahap 1 - Keyword {kw_step}/{total_keywords}] '{kw}'...")
                try:
                    collect_instagram_urls_only(
                        kw,
                        max_results=max_per_kw,
                        use_keyword_search=True,
                        use_hashtag=True,
                        use_google=use_google,
                        force_rescan=force_rescan,
                    )
                except KeyboardInterrupt:
                    raise
                except Exception as e_col:
                    print(f"  [WARN] Gagal kumpul URL pada '{kw}': {e_col}. Restart browser & lanjut...")
                    _quit_ig_driver()
                    time.sleep(3)
                kw_step += 1

        q_summary = load_ig_url_queue()
        total_queued_urls = sum(len(v.get("urls", [])) for v in q_summary.values() if isinstance(v, dict))
        print("\n" + "=" * 70)
        print(f"✅ TAHAP 1 SELESAI! Total {total_queued_urls:,} URL siap diekstrak di .ig_pending_urls.json")
        print("=" * 70)

    if collect_only:
        print("\n📌 [SELESAI TAHAP 1 - SELURUH 45 KEYWORD SUDAH TERKUMPUL DI .ig_pending_urls.json]")
        print("👉 Untuk men-scrape semua data lengkap dari URL yang sudah terkumpul, jalankan:")
        print("   python colab_cells/run_instagram_only.py --scrape-urls")
        print("   (atau: python run_pipeline.py ig-scrape)")
        _quit_ig_driver()
        sys.exit(0)

    # ==========================================================================
    # TAHAP 2 GLOBAL: EKSTRAK DATA LENGKAP DARI SELURUH URL YANG SUDAH TERKUMPUL
    # ==========================================================================
    print("\n" + "#" * 70)
    print("# TAHAP 2/2: MENGEKSTRAK DATA LENGKAP DARI ANTREAN URL (.ig_pending_urls.json)")
    print("#" * 70)

    kw_step = 1
    for topic, keywords in active_topics.items():
        for kw in keywords:
            q_now = load_ig_url_queue()
            pending_n = len((q_now.get(kw) or {}).get("urls", [])) if isinstance(q_now.get(kw), dict) else 0
            if pending_n == 0:
                print(f"  ⏭️  [Tahap 2 - {kw_step}/{total_keywords}] '{kw}': 0 URL tertunda (sudah beres).")
                kw_step += 1
                continue

            print(f"\n  📥 [Tahap 2 - {kw_step}/{total_keywords}] Mengekstrak {pending_n:,} URL untuk '{kw}' ({topic})...")
            added_box = [0]

            def _ingest_ig(post_item, auto_flush=True):
                c_raw = post_item.get("created_at", "")
                if not is_in_ta_date_range(c_raw):
                    return False
                wib_str, date_str, y = parse_to_standard_wib(c_raw)
                post_item["created_at"] = wib_str
                post_item["date"] = date_str
                post_item["year"] = y
                post_item["topic"] = detect_topic(post_item.get("content", "")) or post_item.get("topic") or topic
                if saver.upsert(post_item, update_existing=True, auto_flush=auto_flush):
                    added_box[0] += 1
                    return True
                return False

            try:
                extracted_items = extract_instagram_urls_from_queue(
                    kw,
                    max_results=max_per_kw,
                    on_item_scraped=lambda item: _ingest_ig(item, auto_flush=True),
                ) or []
                for it in extracted_items:
                    _ingest_ig(it, auto_flush=False)

                tot_csv = saver.flush(force=True)
                print(f"  💾 [SAVED] '{kw}' selesai! +{added_box[0]:,} post baru | Total CSV: {tot_csv:,} baris.")
            except KeyboardInterrupt:
                raise
            except Exception as e_ext:
                print(f"  [ERROR] Ekstraksi terputus pada '{kw}': {e_ext}. Menyimpan & merestart Chrome...")
                saver.flush(force=True)
                _quit_ig_driver()
                time.sleep(3)

            kw_step += 1

except KeyboardInterrupt:
    print("\n\n  [!] DIHENTIKAN OLEH USER (Ctrl+C) — menyimpan CSV & antrean URL secara atomik...")
    tot_saved = saver.flush(force=True)
    print(f"  [OK] {tot_saved:,} data Instagram aman tersimpan ke {temp_path}")
    print("  [OK] Sisa antrean URL aman di ScrapeData/.ig_pending_urls.json (siap auto-resume kapan saja).")
    _quit_ig_driver()
    sys.exit(0)

tot_final = saver.flush(force=True)
_quit_ig_driver()
print("\n" + "=" * 70)
print(f"🎉 SELESAI 100%! Total {tot_final:,} data Instagram unik tersimpan di:")
print(temp_path)
print("=" * 70)
