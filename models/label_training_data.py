"""
Training Data Labeling & Stratified Split for IndoBERT (Domain: Elektrifikasi Kendaraan)
Mempersiapkan dataset latih 3 kelas: Negatif (0), Netral (1), Positif (2)
"""

import os
import sys
import re
import pandas as pd
from sklearn.model_selection import train_test_split

if sys.platform == 'win32':
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

OUTPUT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'data'))
MASTER_PARQUET = os.path.join(OUTPUT_DIR, 'master_scraped_corpus.parquet')
MASTER_CSV = os.path.join(OUTPUT_DIR, 'master_scraped_corpus.csv')
GOLD_ANNOTATED = os.path.join(OUTPUT_DIR, 'gold_standard_annotated_1000.csv')

# Kamus Leksikon Sentimen Domain Elektrifikasi Kendaraan (EV) Indonesia
POSITIVE_LEXICON = {
    'bagus', 'hebat', 'mantap', 'keren', 'berhasil', 'sukses', 'bermanfaat', 'membantu',
    'apresiasi', 'dukung', 'terima kasih', 'alhamdulillah', 'bersyukur', 'puas', 'bangga',
    'hemat', 'irit', 'efisien', 'senyap', 'halus', 'nyaman', 'responsif', 'canggih',
    'modern', 'terjangkau', 'ramah', 'bersih', 'andal', 'awet', 'kuat', 'cepat', 'lancar',
    'mudah', 'praktis', 'solusi', 'inovasi', 'terobosan', 'optimis', 'unggul', 'layak'
}

NEGATIVE_LEXICON = {
    'buruk', 'gagal', 'rusak', 'hancur', 'kecewa', 'rugi', 'korupsi', 'curang', 'bohong',
    'mahal', 'anjlok', 'drop', 'mogok', 'terbakar', 'meledak', 'korsleting', 'bocor',
    'soak', 'lambat', 'lelet', 'antre', 'mengular', 'ribet', 'susah', 'sulit', 'langka',
    'parah', 'marah', 'kesal', 'geram', 'muak', 'takut', 'cemas', 'khawatir', 'bahaya',
    'masalah', 'keluhan', 'komplain', 'cacat', 'menyesal', 'nyesel', 'kapok', 'polusi'
}

NEGATION_WORDS = {'tidak', 'tak', 'bukan', 'jangan', 'belum', 'gak', 'ga', 'nggak', 'tdk', 'kurang'}


def rule_based_sentiment_scorer(text):
    words = re.findall(r'\b\w+\b', str(text or '').lower())
    if not words:
        return 1
    pos_score = 0.0
    neg_score = 0.0
    for i, w in enumerate(words):
        is_negated = (i > 0 and words[i - 1] in NEGATION_WORDS) or (i > 1 and words[i - 2] in NEGATION_WORDS)
        if w in POSITIVE_LEXICON:
            if is_negated:
                neg_score += 1.5
            else:
                pos_score += 1.0
        elif w in NEGATIVE_LEXICON:
            if is_negated:
                pos_score += 1.0
            else:
                neg_score += 1.5
    diff = pos_score - neg_score
    if diff >= 1.0:
        return 2
    elif diff <= -1.0:
        return 0
    return 1


def prepare_labeled_dataset(sample_size=24000):
    print("\n" + "=" * 75)
    print("🏷️  MEMPERSIAPKAN DATASET ANOTASI BERIMBANG UNTUK INDOBERT (DOMAIN EV)")
    print("=" * 75)

    if os.path.exists(MASTER_PARQUET):
        df = pd.read_parquet(MASTER_PARQUET)
    elif os.path.exists(MASTER_CSV):
        df = pd.read_csv(MASTER_CSV, low_memory=False)
    else:
        from tools.cleaning_data import cleaning_data
        cleaning_data("ALL")
        df = pd.read_parquet(MASTER_PARQUET)

    print(f"Total Master Corpus EV: {len(df):,} baris")
    df['cleaned_content'] = df['cleaned_content'].fillna('').astype(str)
    df = df[df['cleaned_content'].str.strip().str.len() > 5].copy()

    df['label'] = df['cleaned_content'].apply(rule_based_sentiment_scorer)
    label_map = {0: 'Negatif', 1: 'Netral', 2: 'Positif'}
    df['sentiment'] = df['label'].map(label_map)

    n_topics = max(1, df['topic'].nunique())
    target_per_group = max(50, int(sample_size / (n_topics * 3)))
    sample_indices = []
    for (_, _), group in df.groupby(['topic', 'label']):
        n_take = min(len(group), target_per_group)
        sample_indices.extend(group.sample(n_take, random_state=42).index.tolist())

    sample_df = df.loc[sample_indices, ['cleaned_content', 'sentiment', 'label', 'platform', 'topic']].copy()

    # Gabungkan Gold Standard Gemini (jika sudah tersedia) agar akurasi semantik & sarkasme makin tajam
    if os.path.exists(GOLD_ANNOTATED):
        try:
            gdf = pd.read_csv(GOLD_ANNOTATED)
            if 'gemini_sentiment' in gdf.columns:
                g_sub = gdf[['cleaned_content', 'gemini_sentiment', 'sentiment_label', 'platform', 'topic']].dropna()
                g_sub.columns = ['cleaned_content', 'sentiment', 'label', 'platform', 'topic']
                g_sub['label'] = g_sub['label'].astype(int)
                sample_df = pd.concat([sample_df, g_sub], ignore_index=True)
                print(f"✨ Menyertakan {len(g_sub):,} sampel Gold Standard Gemini ke data latih!")
        except Exception:
            pass

    sample_df = sample_df.drop_duplicates(subset=['cleaned_content']).sample(frac=1.0, random_state=42).reset_index(drop=True)
    print(f"\nUkuran Dataset Training Terpilih: {len(sample_df):,} baris")
    print(sample_df['sentiment'].value_counts().to_string())

    train_df, temp_df = train_test_split(sample_df, test_size=0.20, random_state=42, stratify=sample_df['label'])
    val_df, test_df = train_test_split(temp_df, test_size=0.50, random_state=42, stratify=temp_df['label'])

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    train_df.to_csv(os.path.join(OUTPUT_DIR, 'train.csv'), index=False, encoding='utf-8-sig')
    val_df.to_csv(os.path.join(OUTPUT_DIR, 'val.csv'), index=False, encoding='utf-8-sig')
    test_df.to_csv(os.path.join(OUTPUT_DIR, 'test.csv'), index=False, encoding='utf-8-sig')
    print(f"\n💾 Berhasil menyimpan train.csv ({len(train_df):,}), val.csv ({len(val_df):,}), test.csv ({len(test_df):,}) ke {OUTPUT_DIR}")
    return train_df, val_df, test_df


if __name__ == '__main__':
    prepare_labeled_dataset()
