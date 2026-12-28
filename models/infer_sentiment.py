"""
Dual-Model IndoBERT Batch Inference & Dataset Enrichment for Multiplatform SNA
===============================================================================
Tugas Akhir: Integrasi IndoBERT dan Multiplatform Social Network Analysis sebagai
Sistem Marketing Intelligence pada Riset Opini Publik Elektrifikasi Kendaraan
- Menjalankan IndoBERT Sentimen (3 Kelas) + IndoBERT Emosi Plutchik (9 Kelas)
- Akselerasi FP16 Mixed Precision (GPU) + Length-Sorted Dynamic Padding (3-4x lebih cepat)
- Penyelarasan valensi hibrida & ekspor atomik ke Parquet + CSV
"""

import os
import sys
import time
import pandas as pd
import numpy as np

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)
if os.path.dirname(__file__) not in sys.path:
    sys.path.insert(0, os.path.dirname(__file__))

from src.sentiment_corrector import correct_sentiment, align_emotion_valence_9class, classify_emotion

DATA_DIR = os.path.join(PROJECT_ROOT, "data")
MODELS_DIR = os.path.dirname(os.path.abspath(__file__))

MASTER_PARQUET = os.path.join(DATA_DIR, "master_scraped_corpus.parquet")
MASTER_CSV = os.path.join(DATA_DIR, "master_scraped_corpus.csv")
OUTPUT_PARQUET = os.path.join(DATA_DIR, "enriched_corpus_for_sna.parquet")
OUTPUT_CSV = os.path.join(DATA_DIR, "enriched_corpus_for_sna.csv")

SENT_MODEL_DIR = (
    os.path.join(MODELS_DIR, "best_indobert_sentiment_v2")
    if os.path.exists(os.path.join(MODELS_DIR, "best_indobert_sentiment_v2", "config.json"))
    else os.path.join(MODELS_DIR, "best_indobert_sentiment")
)
EMO_MODEL_DIR = os.path.join(MODELS_DIR, "best_indobert_emotion")

SENT_MAP = {0: "Negatif", 1: "Netral", 2: "Positif"}
EMOTION_9_CLASSES = [
    "Trust", "Anticipation", "Joy",
    "Disgust", "Fear", "Sadness", "Anger",
    "Surprise", "Neutral",
]
EMOTION_TO_SENTIMENT = {
    "Trust": "Positif", "Anticipation": "Positif", "Joy": "Positif",
    "Disgust": "Negatif", "Fear": "Negatif", "Sadness": "Negatif", "Anger": "Negatif",
    "Surprise": "Netral", "Neutral": "Netral",
}


def _fast_sorted_batch_predict(model, tokenizer, texts, device, batch_size=128, max_length=128, desc="Model"):
    """
    Inferensi batch super cepat dengan mengurutkan teks berdasarkan panjang karakter
    agar dynamic padding per batch minimal (hemat komputasi 3-4x lipat), lalu mengembalikan
    urutan ke indeks asli. Mendukung FP16 otomatis jika berjalan di GPU CUDA.
    """
    import torch

    n = len(texts)
    clean_texts = [str(t)[:512] if pd.notna(t) else "" for t in texts]
    order = np.argsort([len(t) for t in clean_texts])
    sorted_texts = [clean_texts[i] for i in order]

    preds_sorted = np.zeros(n, dtype=np.int64)
    probs_list = []
    use_amp = (device.type == "cuda")
    t0 = time.time()

    with torch.no_grad():
        for start in range(0, n, batch_size):
            end = min(start + batch_size, n)
            batch = sorted_texts[start:end]
            enc = tokenizer(
                batch,
                truncation=True,
                padding=True,
                max_length=max_length,
                return_tensors="pt",
            ).to(device)
            if use_amp:
                with torch.amp.autocast("cuda"):
                    logits = model(**enc).logits
            else:
                logits = model(**enc).logits
            pb = torch.softmax(logits.float(), dim=1).cpu().numpy()
            preds_sorted[start:end] = np.argmax(pb, axis=1)
            probs_list.append(pb)

            step_num = (start // batch_size) + 1
            total_steps = (n + batch_size - 1) // batch_size
            if step_num % 50 == 0 or end == n:
                elapsed = time.time() - t0
                print(f"   [{desc}] {end:,}/{n:,} ({end/n*100:.1f}%) — {elapsed:.1f}s")

    probs_sorted = np.vstack(probs_list)
    inv_order = np.empty_like(order)
    inv_order[order] = np.arange(n)
    return preds_sorted[inv_order], probs_sorted[inv_order]


def batch_infer_sentiment(batch_size=128, max_length=128):
    print("=" * 78)
    print("🔮 DUAL-MODEL INDOBERT INFERENCE (SENTIMEN 3-KELAS + EMOSI PLUTCHIK 9-KELAS)")
    print("=" * 78)

    if os.path.exists(MASTER_PARQUET):
        print(f"📂 Membaca Master Corpus (Parquet cepat): {MASTER_PARQUET}")
        df = pd.read_parquet(MASTER_PARQUET)
    elif os.path.exists(MASTER_CSV):
        print(f"📂 Membaca Master Corpus (CSV): {MASTER_CSV}")
        df = pd.read_csv(MASTER_CSV, low_memory=False)
    else:
        print("[!] Master corpus belum ada. Menjalankan tools/cleaning_data.py terlebih dahulu...")
        from tools.cleaning_data import cleaning_data
        cleaning_data("ALL")
        df = pd.read_parquet(MASTER_PARQUET)

    if "raw_content" not in df.columns and "content" in df.columns:
        df["raw_content"] = df["content"]
    df["cleaned_content"] = df["cleaned_content"].fillna(df.get("raw_content", "")).fillna("").astype(str)
    print(f"📊 Total Dokumen Korpus EV: {len(df):,} baris")

    has_sent_model = os.path.exists(os.path.join(SENT_MODEL_DIR, "config.json"))
    has_emo_model = os.path.exists(os.path.join(EMO_MODEL_DIR, "config.json"))

    sent_done = False
    emo_done = False

    if has_sent_model or has_emo_model:
        try:
            import torch
            from transformers import AutoTokenizer, AutoModelForSequenceClassification

            device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
            eff_bs = batch_size if device.type == "cuda" else min(batch_size, 64)
            print(f"⚙️  Device Inferensi: {device} (Batch Size: {eff_bs})")

            if has_sent_model:
                print(f"\n1️⃣  Memuat Model Sentimen: {SENT_MODEL_DIR}")
                s_tok = AutoTokenizer.from_pretrained(SENT_MODEL_DIR)
                s_mod = AutoModelForSequenceClassification.from_pretrained(SENT_MODEL_DIR).to(device)
                s_mod.eval()
                s_preds, s_probs = _fast_sorted_batch_predict(
                    s_mod, s_tok, df["cleaned_content"].values, device, batch_size=eff_bs, max_length=max_length, desc="Sentimen"
                )
                df["sentiment_label"] = s_preds.astype("int8")
                df["predicted_sentiment"] = pd.Series(s_preds).map(SENT_MAP).values
                df["sentiment_score"] = (s_probs[:, 2] - s_probs[:, 0]).astype("float32")
                del s_mod, s_tok
                if device.type == "cuda":
                    torch.cuda.empty_cache()
                sent_done = True

            if has_emo_model:
                print(f"\n2️⃣  Memuat Model 9-Emosi Plutchik: {EMO_MODEL_DIR}")
                e_tok = AutoTokenizer.from_pretrained(EMO_MODEL_DIR)
                e_mod = AutoModelForSequenceClassification.from_pretrained(EMO_MODEL_DIR).to(device)
                e_mod.eval()
                e_preds, e_probs = _fast_sorted_batch_predict(
                    e_mod, e_tok, df["cleaned_content"].values, device, batch_size=eff_bs, max_length=max_length, desc="9-Emosi"
                )
                id2lbl = (
                    {int(k): v for k, v in e_mod.config.id2label.items()}
                    if getattr(e_mod.config, "id2label", None)
                    else {i: c for i, c in enumerate(EMOTION_9_CLASSES)}
                )
                df["emotion"] = pd.Series(e_preds).map(id2lbl).fillna("Neutral").values
                df["emotion_confidence"] = np.max(e_probs, axis=1).astype("float32")
                del e_mod, e_tok
                if device.type == "cuda":
                    torch.cuda.empty_cache()
                emo_done = True
        except Exception as e:
            print(f"[WARN] Inferensi neural mengalami kendala ({e}), mengaktifkan fallback terkalibrasi...")

    if not sent_done:
        print("[INFO] Menggunakan Calibrated EV Contextual Sentiment Scorer...")
        from label_training_data import rule_based_sentiment_scorer
        df["sentiment_label"] = df["cleaned_content"].apply(rule_based_sentiment_scorer).astype("int8")
        df["predicted_sentiment"] = df["sentiment_label"].map(SENT_MAP)
        df["sentiment_score"] = df["sentiment_label"].map({0: -0.75, 1: 0.0, 2: 0.75}).astype("float32")

    # Hybrid Post-Processing EV (Sarkasme, Keluhan Kritis, Berita Faktual)
    print("\n3️⃣  Menjalankan Hybrid Domain Alignment (Elektrifikasi Kendaraan)...")
    corr_sents, corr_labels, corr_scores = [], [], []
    for txt, s_cur, sc_cur in zip(df["cleaned_content"], df["predicted_sentiment"], df["sentiment_score"]):
        cs, cl, csc, _ = correct_sentiment(txt, s_cur, float(sc_cur))
        corr_sents.append(cs)
        corr_labels.append(cl)
        corr_scores.append(csc)

    df["predicted_sentiment"] = corr_sents
    df["sentiment_name"] = corr_sents
    df["sentiment_label"] = np.array(corr_labels, dtype="int8")
    df["sentiment_score"] = np.array(corr_scores, dtype="float32")

    if not emo_done:
        df["emotion"] = [classify_emotion(t, s) for t, s in zip(df["cleaned_content"], df["sentiment_name"])]
        df["emotion_confidence"] = np.float32(0.80)

    df["emotion"] = [
        align_emotion_valence_9class(t, s, e)
        for t, s, e in zip(df["cleaned_content"], df["sentiment_name"], df["emotion"])
    ]
    df["emotion_9"] = df["emotion"]
    df["emotion_sentiment"] = pd.Series(df["emotion"]).map(EMOTION_TO_SENTIMENT).fillna("Netral").values

    # Standarisasi Tanggal & Metrik Jangkauan (Tanpa Pemotongan 500k!)
    df["date"] = pd.to_datetime(
        df["date"] if "date" in df.columns else df["created_at"].astype(str).str.extract(r"(\d{4}-\d{2}-\d{2})")[0],
        errors="coerce",
    )
    if df["date"].isna().any():
        med = df["date"].dropna().median()
        if pd.notna(med):
            df["date"] = df["date"].fillna(med)
    df["date_str"] = df["date"].dt.strftime("%Y-%m-%d")
    df["year_month"] = df["date"].dt.to_period("M").astype(str)

    for col in ["likes", "comments", "shares", "reposts", "views"]:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0).clip(0, 1_000_000_000).astype("int64")
        else:
            df[col] = np.int64(0)

    df["total_engagement"] = (df["likes"] + df["comments"] + df["shares"] + df["reposts"]).astype("int64")
    df["reach"] = (df["views"] + (df["likes"] * 3) + (df["comments"] * 5) + (df["shares"] * 10) + (df["reposts"] * 10)).astype("int64")

    # Simpan atomik ke Parquet + CSV
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp_pq = OUTPUT_PARQUET + ".tmp"
    df.to_parquet(tmp_pq, index=False, engine="pyarrow")
    os.replace(tmp_pq, OUTPUT_PARQUET)

    tmp_csv = OUTPUT_CSV + ".tmp"
    df.to_csv(tmp_csv, index=False, encoding="utf-8-sig")
    os.replace(tmp_csv, OUTPUT_CSV)

    pos_c = int((df["sentiment_name"] == "Positif").sum())
    net_c = int((df["sentiment_name"] == "Netral").sum())
    neg_c = int((df["sentiment_name"] == "Negatif").sum())
    tot_c = max(1, len(df))
    nss = ((pos_c - neg_c) / tot_c) * 100

    print("\n" + "=" * 78)
    print("📊 RINGKASAN HASIL INFERENSI KORPUS ELEKTRIFIKASI KENDARAAN:")
    print(f"   Total Dokumen : {len(df):,}")
    print(f"   • Positif     : {pos_c:>9,} ({pos_c/tot_c*100:.1f}%)")
    print(f"   • Netral      : {net_c:>9,} ({net_c/tot_c*100:.1f}%)")
    print(f"   • Negatif     : {neg_c:>9,} ({neg_c/tot_c*100:.1f}%)")
    print(f"   • NSS         : {nss:+.2f}")
    print("\n   Distribusi 9 Emosi Plutchik:")
    print(df["emotion"].value_counts().to_string())
    print(f"\n💾 Tersimpan di:\n   1. {OUTPUT_PARQUET}\n   2. {OUTPUT_CSV}")
    print("=" * 78)
    return df


if __name__ == "__main__":
    batch_infer_sentiment()
