import os
import re
import urllib.parse
import pandas as pd
# pyrefly: ignore[missing-import]
import numpy as np
# pyrefly: ignore[missing-import]
import streamlit as st

DATA_DIR = os.path.join(os.path.dirname(__file__), '..', 'data')
PARQUET_PATH = os.path.join(DATA_DIR, 'enriched_corpus_for_sna.parquet')
CSV_PATH = os.path.join(DATA_DIR, 'enriched_corpus_for_sna.csv')
MASTER_PARQUET = os.path.join(DATA_DIR, 'master_scraped_corpus.parquet')
MASTER_CSV = os.path.join(DATA_DIR, 'master_scraped_corpus.csv')
PRED_PARQUET = os.path.join(DATA_DIR, 'ev_corpus_with_all_predictions.parquet')

STOPWORDS_ID = {
    'dan', 'yang', 'di', 'ini', 'itu', 'ke', 'dari', 'untuk', 'pada', 'dengan',
    'adalah', 'akan', 'atau', 'juga', 'dalam', 'bisa', 'ada', 'tidak', 'sudah',
    'karena', 'oleh', 'saat', 'para', 'seperti', 'lebih', 'harus', 'kami', 'kita',
    'bagi', 'saja', 'masih', 'tentang', 'telah', 'mereka', 'ia', 'hal',
    'tersebut', 'kata', 'agar', 'lalu', 'maka', 'namun', 'serta', 'pun', 'yakni',
    'antara', 'setiap', 'tetapi', 'hingga', 'secara', 'begitu', 'bahwa', 'atas',
    'nya', 'se', 'tak', 'yg', 'gak', 'ga', 'gk', 'udah', 'dah', 'lah', 'dong',
    'kok', 'sih', 'kan', 'tuh', 'nih', 'deh', 'ya', 'lo', 'gue', 'lu', 'gw',
    'https', 'http', 'www', 'com', 'rt', 'amp', 'nan', 'none',
}

TOPIC_STOPWORDS = {
    'ev', 'listrik', 'kendaraan', 'mobil', 'motor', 'indonesia', 'spklu',
    'baterai', 'otomotif', 'charging', 'transportasi', 'emisi', 'kebijakan',
}

ALL_STOPWORDS = STOPWORDS_ID | TOPIC_STOPWORDS


def _unwrap_url_fast(u: str) -> str:
    if not isinstance(u, str) or 'bing.com/news/apiclick' not in u.lower():
        return u
    try:
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(u).query)
        if 'url' in qs and qs['url']:
            return urllib.parse.unquote(qs['url'][0]).strip()
    except Exception:
        pass
    return u


def extract_emojis(text):
    if not isinstance(text, str):
        return []
    # pyrefly: ignore[missing-import]
    import emoji
    return [c for c in text if c in emoji.EMOJI_DATA]


@st.cache_resource(show_spinner=False)
def _load_main_data_cached(target_file: str, mtime: float):
    if target_file.endswith('.parquet'):
        try:
            df = pd.read_parquet(target_file, engine='pyarrow')
        except Exception:
            df = pd.read_parquet(target_file)
    else:
        df = pd.read_csv(target_file, low_memory=False)

    if 'raw_content' not in df.columns and 'content' in df.columns:
        df['raw_content'] = df['content']
    if 'cleaned_content' not in df.columns and 'raw_content' in df.columns:
        df['cleaned_content'] = df['raw_content']

    for col in ['cleaned_content', 'raw_content', 'handle', 'url']:
        if col in df.columns:
            df[col] = df[col].fillna('').astype(str)

    # Unwrap Bing apiclick URLs & deduplicate exact unwrapped URLs
    if 'url' in df.columns:
        has_bing = df['url'].str.contains('bing.com/news/apiclick', case=False, na=False)
        if has_bing.any():
            df.loc[has_bing, 'url'] = df.loc[has_bing, 'url'].map(_unwrap_url_fast)
        norm_u = df['url'].str.replace('/photo/', '/video/', regex=False).str.rstrip('/')
        dup_m = (norm_u.str.len() > 10) & norm_u.duplicated(keep='first')
        if dup_m.any():
            df = df[~dup_m].copy()

    if 'author' in df.columns:
        df['author'] = df['author'].fillna(df.get('handle', '')).fillna('anonim').astype(str)
    if 'platform' in df.columns:
        df['platform'] = df['platform'].fillna('Other').astype(str)
    if 'topic' in df.columns:
        df['topic'] = df['topic'].fillna('Elektrifikasi_Kendaraan').astype(str)

    # Pertahankan views/reach jutaan secara akurat (int64, batas realistis 1 Miliar)
    for col in ['likes', 'comments', 'shares', 'reposts', 'views']:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors='coerce').fillna(0).clip(lower=0, upper=1_000_000_000).astype('int64')
        else:
            df[col] = np.int64(0)

    df['total_engagement'] = (df['likes'] + df['comments'] + df['shares'] + df['reposts']).astype('int64')
    df['reach'] = (df['views'] + (df['likes'] * 3) + (df['comments'] * 5) + (df['shares'] * 10) + (df['reposts'] * 10)).astype('int64')

    # Jika dimuat langsung dari master_scraped_corpus sebelum infer_sentiment.py dijalankan,
    # isi otomatis sentimen & 9 emosi terkalibrasi EV agar dashboard tetap langsung jalan!
    if 'sentiment_label' not in df.columns and 'sentiment_name' not in df.columns:
        from models.label_training_data import rule_based_sentiment_scorer
        df['sentiment_label'] = df['cleaned_content'].apply(rule_based_sentiment_scorer).astype('int8')

    if 'sentiment_label' in df.columns:
        df['sentiment_label'] = pd.to_numeric(df['sentiment_label'], errors='coerce').fillna(1).astype('int8')
        label_map = {0: 'Negatif', 1: 'Netral', 2: 'Positif'}
        if 'sentiment_name' not in df.columns:
            df['sentiment_name'] = df['sentiment_label'].map(label_map).fillna('Netral')
    if 'sentiment_score' not in df.columns:
        df['sentiment_score'] = df['sentiment_label'].map({0: -0.75, 1: 0.0, 2: 0.75}).astype('float32')

    if 'date' in df.columns:
        df['date'] = pd.to_datetime(df['date'], errors='coerce')
    else:
        df['date'] = pd.to_datetime(df['created_at'].astype(str).str.extract(r'(\d{4}-\d{2}-\d{2})')[0], errors='coerce')

    if df['date'].isna().sum() > 0:
        valid_median = df['date'].dropna().median()
        if pd.notna(valid_median):
            df['date'] = df['date'].fillna(valid_median)

    df['date_str'] = df['date'].dt.strftime('%Y-%m-%d')
    df['year_month'] = df['date'].dt.to_period('M').astype(str)

    from src.sentiment_corrector import classify_emotion, align_emotion_valence_9class
    if 'emotion' not in df.columns:
        df['emotion'] = [classify_emotion(t, s) for t, s in zip(df['cleaned_content'], df['sentiment_name'])]
    else:
        df['emotion'] = [
            align_emotion_valence_9class(t, s, e)
            for t, s, e in zip(df['cleaned_content'], df['sentiment_name'], df['emotion'])
        ]

    return df


def load_main_data():
    target_file = None
    for p in [PRED_PARQUET, PARQUET_PATH, MASTER_PARQUET, CSV_PATH, MASTER_CSV]:
        if os.path.exists(p):
            target_file = p
            break
    if not target_file:
        raise FileNotFoundError(
            f"Data tidak ditemukan di folder {DATA_DIR}. Jalankan `python run_pipeline.py clean` terlebih dahulu."
        )
    mtime = os.path.getmtime(target_file)
    return _load_main_data_cached(target_file, mtime)


def filter_dataset(df, selected_topic='Semua', selected_platform='Semua', start_date=None, end_date=None):
    mask = None
    if selected_topic and selected_topic not in ('Semua', 'Semua Topik'):
        m = (df['topic'] == selected_topic)
        mask = m if mask is None else (mask & m)

    if selected_platform and selected_platform not in ('Semua', 'Semua Platform'):
        m = (df['platform'] == selected_platform)
        mask = m if mask is None else (mask & m)

    if start_date and end_date:
        start_ts = pd.to_datetime(start_date)
        end_ts = pd.to_datetime(end_date)
        m = (df['date'] >= start_ts) & (df['date'] <= end_ts)
        mask = m if mask is None else (mask & m)

    if mask is None:
        return df
    return df[mask]
