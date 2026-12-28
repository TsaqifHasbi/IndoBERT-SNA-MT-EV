"""
================================================================================
⚡ MASTER RUNNER PIPELINE TUGAS AKHIR (END-TO-END ONE-DOOR CLI)
Integrasi IndoBERT dan Multiplatform Social Network Analysis sebagai Sistem
Marketing Intelligence pada Riset Opini Publik Elektrifikasi Kendaraan
================================================================================
Daftar Keyrun Praktis (Jalankan dari folder root project):

  [CEK STATUS PROGRES KESELURUHAN]
  python run_pipeline.py status

  [TAHAP 1 - SCRAPING ZERO-TOUCH (1 Jan 2024 - 30 Sep 2026)]
  python run_pipeline.py yt              -> Scrape YouTube (Auto-resume window)
  python run_pipeline.py news            -> Scrape Berita Daring (Google + Bing Unwrapped)
  python run_pipeline.py tw              -> Scrape Twitter/X (Top + Latest, Auto-Cooldown 15m)
  python run_pipeline.py th              -> Scrape Threads (Top + Recent, Auto-Cooldown)
  python run_pipeline.py tt              -> Scrape TikTok (Top + Video + Photo, Auto-Cooldown)
  python run_pipeline.py fb              -> Scrape Facebook (Per-Tahun 2026/2025/2024, Top + Recent)
  python run_pipeline.py ig-urls         -> [IG Tahap 1] Kumpulkan SEMUA URL 45 keyword dulu ke .ig_pending_urls.json
  python run_pipeline.py ig-scrape       -> [IG Tahap 2] Scrape detail semua data dari URL di .ig_pending_urls.json

  [TAHAP 2 - KONSOLIDASI & CLEANING KORPUS]
  python run_pipeline.py clean           -> Cleaning 7 platform + Kanonikalisasi URL + Master Parquet/CSV

  [TAHAP 3 - GOLD STANDARD, FINE-TUNING & INFERENSI DUAL-INDOBERT]
  python run_pipeline.py sample-gold     -> Sampling 1.000 data Gold Standard EV terstratifikasi
  python run_pipeline.py annotate-gold   -> Anotasi Gold Standard EV via Gemini API (3 Sentimen + 9 Emosi)
  python run_pipeline.py train-sentiment -> Fine-tuning IndoBERT Sentimen (3 Kelas)
  python run_pipeline.py train-emotion   -> Fine-tuning IndoBERT Emosi Plutchik (9 Kelas)
  python run_pipeline.py infer           -> Inferensi cepat Dual-IndoBERT (Sentimen + 9 Emosi) ke Parquet/CSV

  [TAHAP 4 - MULTIPLATFORM SOCIAL NETWORK ANALYSIS (SNA) & BUZZER]
  python run_pipeline.py sna             -> Bangun graf SNA (.gexf & .json) seluruh topik EV

  [TAHAP 5 - SISTEM MARKETING INTELLIGENCE DASHBOARD]
  python run_pipeline.py dashboard       -> Buka aplikasi Streamlit Marketing Intelligence EV

  [PAKET OTOMATIS PASCA-SCRAPING]
  python run_pipeline.py post-scrape     -> Jalankan berurutan: clean -> infer -> sna
================================================================================
"""

import os
import sys
import json
import subprocess
import pandas as pd

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
CELLS_DIR = os.path.join(ROOT_DIR, "colab_cells")
SCRAPE_DIR = os.path.join(ROOT_DIR, "ScrapeData")
DATA_DIR = os.path.join(ROOT_DIR, "data")
MODELS_DIR = os.path.join(ROOT_DIR, "models")
TOOLS_DIR = os.path.join(ROOT_DIR, "tools")
SNA_DIR = os.path.join(ROOT_DIR, "sna")


def show_status():
    print("=" * 80)
    print("📊 STATUS END-TO-END PIPELINE TUGAS AKHIR — ELEKTRIFIKASI KENDARAAN (EV)")
    print("=" * 80)
    platforms = [
        ("YouTube",   "scraped_YouTube_Only.csv"),
        ("News",      "scraped_News_Only.csv"),
        ("Threads",   "scraped_Threads_Only.csv"),
        ("Twitter/X", "scraped_Twitter_Only.csv"),
        ("Instagram", "scraped_Instagram_Only.csv"),
        ("TikTok",    "scraped_TikTok_Only.csv"),
        ("Facebook",  "scraped_Facebook_Only.csv"),
    ]
    total_raw = 0
    print("\n1️⃣  DATA SCRAPING (ScrapeData/):")
    for label, fname in platforms:
        fpath = os.path.join(SCRAPE_DIR, fname)
        if os.path.exists(fpath):
            try:
                df = pd.read_csv(fpath, usecols=lambda c: c in ("url", "keyword"), low_memory=False)
                n = len(df)
                kws = df["keyword"].nunique() if "keyword" in df.columns else 0
                total_raw += n
                print(f"   • {label:12s}: {n:9,} baris | {kws:4d} keyword | ({fname})")
            except Exception as e:
                print(f"   • {label:12s}: [Error baca: {e}]")
        else:
            print(f"   • {label:12s}:         0 baris (belum ada file)")
    print(f"   TOTAL MENTAH  : {total_raw:9,} baris")

    ig_q_path = os.path.join(SCRAPE_DIR, ".ig_pending_urls.json")
    if os.path.exists(ig_q_path):
        try:
            with open(ig_q_path, "r", encoding="utf-8") as f:
                q = json.load(f)
            done_kws = sum(1 for v in q.values() if isinstance(v, dict) and v.get("phase1_done"))
            pend_urls = sum(len(v.get("urls", [])) for v in q.values() if isinstance(v, dict))
            print(f"   📌 Antrean URL IG (.ig_pending_urls.json): {pend_urls:,} URL siap diekstrak ({done_kws}/45 keyword selesai Tahap 1)")
        except Exception:
            pass

    print("\n2️⃣  KORPUS BERSIH & HASIL INFERENSI (data/):")
    for label, fname in [
        ("Master Corpus (Cleaned)", "master_scraped_corpus.parquet"),
        ("Enriched Corpus (SNA+AI)", "enriched_corpus_for_sna.parquet"),
    ]:
        fp = os.path.join(DATA_DIR, fname)
        if os.path.exists(fp):
            try:
                n = len(pd.read_parquet(fp, columns=["platform"]))
                mtime = pd.Timestamp.fromtimestamp(os.path.getmtime(fp)).strftime("%Y-%m-%d %H:%M")
                print(f"   ✅ {label:26s}: {n:9,} baris (Update: {mtime})")
            except Exception:
                print(f"   ✅ {label:26s}: tersedia")
        else:
            print(f"   ⏳ {label:26s}: belum digenerate")

    print("\n3️⃣  MODEL INDOBERT & SNA:")
    for m_lbl, m_dir in [
        ("IndoBERT Sentimen (3-Kelas)", "best_indobert_sentiment"),
        ("IndoBERT Emosi (9-Kelas)",    "best_indobert_emotion"),
    ]:
        mp = os.path.join(MODELS_DIR, m_dir, "config.json")
        print(f"   {'✅' if os.path.exists(mp) else '⏳'} {m_lbl:28s}: {'Siap' if os.path.exists(mp) else 'Belum dilatih'}")

    sna_out = os.path.join(SNA_DIR, "output")
    gexfs = [f for f in os.listdir(sna_out) if f.endswith(".gexf")] if os.path.exists(sna_out) else []
    print(f"   {'✅' if gexfs else '⏳'} {'Graf Gephi SNA (.gexf)':28s}: {len(gexfs)} file ({', '.join(gexfs[:4]) if gexfs else 'kosong'})")
    print("=" * 80)


def _run_py(script_rel_path: str, extra_args=None, cwd=ROOT_DIR, needs_browser=False):
    cmd = [sys.executable, "-u", os.path.join(ROOT_DIR, script_rel_path)] + list(extra_args or [])
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    env["PROJECT_MODE"] = "ELEKTRIFIKASI"

    # Di Server Linux Pak Ihsan (Ubuntu): isolasi ruangan ~/rooms/ev & otomatis bungkus xvfb-run jika tanpa DISPLAY
    if sys.platform != "win32":
        real_home = os.path.expanduser("~")
        room_home = env.get("SNA_ROOM_HOME") or os.path.join(real_home, "rooms", "ev")
        locks_dir = env.get("SNA_ROOM_LOCK_DIR") or os.path.join(real_home, "rooms", "_locks")
        os.makedirs(room_home, exist_ok=True)
        os.makedirs(locks_dir, exist_ok=True)
        env.setdefault("SNA_ROOM_HOME", room_home)
        env.setdefault("SNA_ROOM_LOCK_DIR", locks_dir)
        if needs_browser and not env.get("DISPLAY") and os.path.exists("/usr/bin/xvfb-run"):
            cmd = ["/usr/bin/xvfb-run", "-a", "--server-args=-screen 0 1920x1080x24"] + cmd

    res = subprocess.run(cmd, cwd=cwd, env=env)
    return res.returncode


def main():
    if len(sys.argv) < 2 or sys.argv[1].lower() in ("-h", "--help", "help"):
        print(__doc__)
        return

    cmd_key = sys.argv[1].lower().strip()
    rest = sys.argv[2:]

    dispatch = {
        "yt":        ("colab_cells/run_youtube_only.py",   [], CELLS_DIR),
        "youtube":   ("colab_cells/run_youtube_only.py",   [], CELLS_DIR),
        "news":      ("colab_cells/run_news_only.py",      [], CELLS_DIR),
        "berita":    ("colab_cells/run_news_only.py",      [], CELLS_DIR),
        "tw":        ("colab_cells/run_twitter_only.py",   [], CELLS_DIR),
        "twitter":   ("colab_cells/run_twitter_only.py",   [], CELLS_DIR),
        "x":         ("colab_cells/run_twitter_only.py",   [], CELLS_DIR),
        "th":        ("colab_cells/run_threads_only.py",   [], CELLS_DIR),
        "threads":   ("colab_cells/run_threads_only.py",   [], CELLS_DIR),
        "tt":        ("colab_cells/run_tiktok_only.py",    [], CELLS_DIR),
        "tiktok":    ("colab_cells/run_tiktok_only.py",    [], CELLS_DIR),
        "fb":        ("colab_cells/run_facebook_only.py",  [], CELLS_DIR),
        "facebook":  ("colab_cells/run_facebook_only.py",  [], CELLS_DIR),
        "ig-urls":   ("colab_cells/run_instagram_only.py", ["--collect-only"], CELLS_DIR),
        "ig-collect":("colab_cells/run_instagram_only.py", ["--collect-only"], CELLS_DIR),
        "ig-scrape": ("colab_cells/run_instagram_only.py", ["--scrape-urls"], CELLS_DIR),
        "ig-extract":("colab_cells/run_instagram_only.py", ["--scrape-urls"], CELLS_DIR),
        "ig-both":   ("colab_cells/run_instagram_only.py", ["--both"], CELLS_DIR),
        "clean":     ("tools/cleaning_data.py",            ["ALL"], ROOT_DIR),
        "cleaning":  ("tools/cleaning_data.py",            ["ALL"], ROOT_DIR),
        "sample-gold":    ("tools/step1_sample_gold_standard.py", [], ROOT_DIR),
        "annotate-gold":  ("tools/step2_gemini_annotation.py",    [], ROOT_DIR),
        "train-sentiment":("models/train_indobert.py",            [], ROOT_DIR),
        "train-emotion":  ("models/train_indobert_9_emotions.py", [], ROOT_DIR),
        "infer":     ("models/infer_sentiment.py",         [], ROOT_DIR),
        "sna":       ("sna/build_sentiment_sna.py",        [], ROOT_DIR),
    }

    if cmd_key == "status":
        show_status()
    elif cmd_key == "dashboard":
        subprocess.run([sys.executable, "-m", "streamlit", "run", "app.py"] + rest, cwd=ROOT_DIR)
    elif cmd_key in ("post-scrape", "all-post-scrape"):
        for step_name, rel_p, def_args in [
            ("CLEANING MASTER CORPUS", "tools/cleaning_data.py", ["ALL"]),
            ("DUAL-MODEL INDOBERT INFERENCE", "models/infer_sentiment.py", []),
            ("MULTIPLATFORM SNA BUILDER", "sna/build_sentiment_sna.py", []),
        ]:
            print(f"\n{'=' * 75}\n▶ MENJALANKAN TAHAP: {step_name}\n{'=' * 75}")
            rc = _run_py(rel_p, def_args)
            if rc != 0:
                print(f"[!] Tahap {step_name} berhenti dengan kode {rc}.")
                sys.exit(rc)
        print("\n🎉 SELURUH PIPELINE PASCA-SCRAPING SELESAI! Jalankan: python run_pipeline.py dashboard")
    elif cmd_key in dispatch:
        browser_cmds = {"tw", "twitter", "x", "th", "threads", "tt", "tiktok", "fb", "facebook", "ig-urls", "ig-collect", "ig-scrape", "ig-extract", "ig-both"}
        rel_p, def_args, wdir = dispatch[cmd_key]
        _run_py(rel_p, def_args + rest, cwd=wdir, needs_browser=(cmd_key in browser_cmds))
    else:
        print(f"[ERROR] Perintah '{cmd_key}' tidak dikenali.")
        print(__doc__)


if __name__ == "__main__":
    main()
