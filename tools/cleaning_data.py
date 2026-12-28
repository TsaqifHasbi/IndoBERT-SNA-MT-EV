"""
Pipeline Konsolidasi, Smart NLP Cleaning, dan Pemisahan Kandidat Hapus per Platform (7 Platform)
=================================================================================================
Aturan Pemrosesan & Pembersihan:
1. Rentang Waktu TA: Wajib 1 Januari 2024 s.d. 30 September 2026. Data di luar batas dipindah ke Kandidat Hapus.
2. Relevansi Topik EV: Mengacu ketat pada 45 keyword bahasan dan entitas inti EV.
   Teks off-topic (misal: jasa cetak banner di Threads, solar panel di IG) dipindah ke Kandidat Hapus.
3. Penanganan Entitas Teks:
   - Mentions (@username): Diekstrak dan dipisahkan ke kolom 'mentions' untuk pembentukan graf SNA,
     serta dihapus dari 'cleaned_content' agar tidak mengotori representasi IndoBERT.
   - Hashtag (#): Tetap DIPERTAHANKAN di 'cleaned_content' dan diekstrak ke kolom 'hashtags' untuk konteks kampanye/isu.
   - Emoji: Tetap DIPERTAHANKAN di 'cleaned_content' dan diekstrak ke kolom 'emojis' untuk sinyal sentimen/afektif.
   - URL: Dihapus dari 'cleaned_content' karena tidak bernilai semantik untuk NLP.
4. Output File:
   - Data Bersih Lolos Filter: Disimpan ke 'ScrapeData/scraped_{platform}_Only.csv'
   - Data Tereliminasi: Disimpan ke 'ScrapeData/scraped_{platform}_Kandidat_Hapus.csv' (lengkap dengan alasan & keterangan)
   - Master Corpus Terintegrasi: Disimpan ke 'data/master_scraped_corpus.csv' & 'data/master_scraped_corpus.parquet'
"""

import os
import sys
import re
import html
import glob
import shutil
import argparse
import pandas as pd
from datetime import datetime

# Windows Console UTF-8 Fix
if sys.platform == 'win32':
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(os.path.join(PROJECT_ROOT, 'colab_cells'))

# pyrefly: ignore [missing-import]
from cell_02_config import (
    TOPICS,
    is_in_ta_date_range,
    parse_to_standard_wib,
    unwrap_redirect_url,
    canonicalize_url_key,
)

SCRAPE_DIR = os.path.join(PROJECT_ROOT, 'ScrapeData')
BACKUP_DIR = os.path.join(SCRAPE_DIR, '_backup_pre_cleaning')
DATA_DIR = os.path.join(PROJECT_ROOT, 'data')
os.makedirs(DATA_DIR, exist_ok=True)

CSV_FILES = {
    'Facebook':  'scraped_Facebook_Only.csv',
    'Instagram': 'scraped_Instagram_Only.csv',
    'News':      'scraped_News_Only.csv',
    'Threads':   'scraped_Threads_Only.csv',
    'TikTok':    'scraped_TikTok_Only.csv',
    'Twitter':   'scraped_Twitter_Only.csv',
    'YouTube':   'scraped_YouTube_Only.csv',
}

# Pola Regex Relevansi Berdasarkan 45 Keyword Bahasan & Variasi Morfologinya
RELEVANCE_PATTERN = re.compile(
    r'\b('
    # 1. 45 Keyword dan frasa turunannya
    r'kendaraan\s*(?:[a-zA-Z0-9\s]{0,20})?\s*listrik|'        # kendaraan listrik, kendaraan komersial listrik, kendaraan roda dua listrik
    r'mobil\s*(?:[a-zA-Z0-9\s]{0,20})?\s*listrik|'            # mobil listrik, mobil hybrid dan listrik, mobil murah listrik
    r'motor\s*(?:[a-zA-Z0-9\s]{0,20})?\s*listrik|'            # motor listrik, sepeda motor listrik
    r'sepeda\s*listrik|'
    r'bus\s*(?:[a-zA-Z0-9\s]{0,15})?\s*listrik|'              # bus listrik, bus kota listrik
    r'truk\s*(?:[a-zA-Z0-9\s]{0,15})?\s*listrik|'             # truk listrik
    r'angkot\s*listrik|'
    r'taksi\s*listrik|'
    r'elektrifikasi(?:\s*(?:kendaraan|transportasi|armada|mobilitas|bus|truk|niaga|nasional|otomotif))?|'
    r'kendaraan\s*elektrifikasi|'
    r'mobil\s*elektrifikasi|'
    r'motor\s*elektrifikasi|'
    r'kendaraan\s*elektrik|'
    r'spklu|'
    r'spbkku|'
    r'swap\s*baterai|'
    r'tukar\s*baterai|'
    r'konversi\s*(?:sepeda\s*)?motor\s*listrik|'
    r'konversi\s*listrik|'
    r'limbah\s*baterai|'
    r'baterai\s*(?:kendaraan|mobil|motor|ev)?\s*listrik|'
    r'baterai\s*(?:lfp|nikel)\b|'
    r'molis|'
    r'electric\s*vehicle|'
    r'electric\s*motorcycle|'
    r'electric\s*car|'
    r'ev\b|'
    r'bev\b|'
    r'phev\b|'
    r'hybrid\s*ev|'
    r'mobil\s*hibrida|'
    r'mobil\s*hybrid|'
    # Brand & Model EV terkemuka di Indonesia
    r'wuling(?:\s*(?:ev|air|binguo|cloud))?|'
    r'hyundai\s*ioniq|'
    r'byd|'
    r'alva(?:\s*one)?|'
    r'gesits|'
    r'polytron\s*(?:fox|motor)?|'
    r'chery\s*omoda\s*e5|'
    r'vinfast'
    r')\b|'
    r'#(?:kendaraanlistrik|mobillistrik|motorlistrik|elektrifikasikendaraan|spklu|swapbaterai|molis|ev|wulingev|byd|ioniq|gesits|alva|electricvehicle|motorelektrik|mobillistrikindonesia|motorlistrikindonesia|kendaraanlistrikindonesia)',
    re.IGNORECASE
)

# Leksikon Opini Kuat untuk Penyelamatan Teks Pendek
SENTIMENT_WORDS = [
    'bagus', 'keren', 'jelek', 'rusak', 'mahal', 'murah', 'juara', 'mantap', 'gagal',
    'bahaya', 'meledak', 'terbakar', 'sukses', 'rugi', 'untung', 'puas', 'kecewa',
    'dukung', 'tolak', 'setuju', 'top', 'hemat', 'boros'
]

try:
    # pyrefly: ignore [missing-import]
    import emoji
    HAS_EMOJI_LIB = True
except ImportError:
    HAS_EMOJI_LIB = False

def extract_emojis(text: str) -> str:
    """Ekstraksi seluruh karakter emoji untuk analisis visual SNA & Sentimen."""
    if not text or not HAS_EMOJI_LIB:
        return ""
    emojis = [c for c in text if c in emoji.EMOJI_DATA]
    return " ".join(emojis) if emojis else ""

def clean_text_for_bert_keep_hashtag(text: str) -> str:
    """
    Preprocessing Khusus Arsitektur Transformer (IndoBERT):
    - Membersihkan URL, Karakter kontrol, dan HTML entities.
    - MEMISAHKAN & MENGHAPUS @mention (agar dipindah ke kolom 'mentions' untuk SNA).
    - MEMPERTAHANKAN SIMBOL HASHTAG (#) agar konteks gerakan kampanye/topik utuh.
    - MEMPERTAHANKAN EMOJI agar konteks sentimen/emosi utuh.
    - TIDAK melakukan stemming atau stopword removal agar sintaksis & negasi tetap utuh.
    """
    if not isinstance(text, str) or not text.strip():
        return ""
    
    t = html.unescape(text)
    # 1. Hapus URL
    t = re.sub(r'https?://\S+|www\.\S+', '', t)
    # 2. Hapus @mentions beserta tanda baca pemisah setelahnya
    t = re.sub(r'@[\w\.-]+[:,\s]?', ' ', t)
    # 3. Ganti spasi baris/tab dengan spasi tunggal
    t = re.sub(r'[\r\n\t]+', ' ', t)
    # 4. Normalisasi spasi ganda
    t = re.sub(r'\s{2,}', ' ', t)
    # 5. Pertahankan hanya karakter printable (huruf, angka, tanda baca, simbol, emoji)
    t = "".join(ch for ch in t if ch.isprintable())
    return t.strip()

def is_short_text_relevant(text: str) -> bool:
    """Mengecek apakah teks 1-2 kata memiliki entitas topik EV atau sentimen kuat."""
    if bool(RELEVANCE_PATTERN.search(text)):
        return True
    t_low = text.lower()
    for s in SENTIMENT_WORDS:
        if re.search(r'\b' + re.escape(s) + r'\b', t_low):
            return True
    return False

def clean_legacy_backup_files():
    """Menghapus file cadangan BEFORE_NORM dan BACKUP sementara dari ScrapeData/."""
    patterns = [
        os.path.join(SCRAPE_DIR, "*_BEFORE_NORM_*.csv"),
        os.path.join(SCRAPE_DIR, "*_BACKUP_*.csv")
    ]
    for pat in patterns:
        for f in glob.glob(pat):
            try:
                os.remove(f)
            except Exception:
                pass

PLATFORM_ALIASES = {
    'all': 'ALL',
    'facebook': 'Facebook',
    'fb': 'Facebook',
    'instagram': 'Instagram',
    'ig': 'Instagram',
    'news': 'News',
    'berita': 'News',
    'threads': 'Threads',
    'th': 'Threads',
    'tiktok': 'TikTok',
    'tt': 'TikTok',
    'twitter': 'Twitter',
    'x': 'Twitter',
    'youtube': 'YouTube',
    'yt': 'YouTube',
}

def clean_single_platform(platform: str, fname: str, from_backup: bool = False):
    """Membersihkan satu platform secara independen dan menyimpannya ke CSV bersih + kandidat hapus."""
    backup_fpath = os.path.join(BACKUP_DIR, fname)
    live_fpath = os.path.join(SCRAPE_DIR, fname)
    kandidat_fpath = os.path.join(SCRAPE_DIR, f"scraped_{platform}_Kandidat_Hapus.csv")

    # Menentukan sumber file input
    if from_backup and os.path.exists(backup_fpath):
        input_fpath = backup_fpath
        source_label = f"Backup ({os.path.basename(backup_fpath)})"
    elif os.path.exists(live_fpath):
        input_fpath = live_fpath
        source_label = f"Live ScrapeData ({os.path.basename(live_fpath)})"
        # Amankan snapshot backup otomatis sebelum live file ditimpa dengan hasil bersih
        os.makedirs(BACKUP_DIR, exist_ok=True)
        snapshot_path = os.path.join(BACKUP_DIR, f"{fname.replace('.csv', '')}_snapshot_raw.csv")
        try:
            shutil.copy2(live_fpath, snapshot_path)
        except Exception:
            pass
    elif os.path.exists(backup_fpath):
        input_fpath = backup_fpath
        source_label = f"Backup ({os.path.basename(backup_fpath)})"
    else:
        print(f"[WARN] File {fname} tidak ditemukan di ScrapeData/ maupun folder backup. Dilewati.")
        return None

    print(f"\n[{platform.upper()}] Memproses dari: {source_label}...")

    try:
        df = pd.read_csv(input_fpath, low_memory=False)
    except Exception as e:
        print(f"[ERROR] Gagal membaca CSV {input_fpath}: {e}")
        return None

    # Pemulihan otomatis (Recovery Audit):
    # Selalu periksa file Kandidat Hapus sebelumnya untuk mencari baris yang memiliki teks sama namun URL-nya BERBEDA
    # (Sesuai arahan TA: entitas postingan/link URL berbeda dipertahankan untuk deteksi buzzer).
    if os.path.exists(kandidat_fpath):
        try:
            df_kandidat_prev = pd.read_csv(kandidat_fpath, low_memory=False)
            if not df_kandidat_prev.empty and 'url' in df_kandidat_prev.columns:
                existing_urls = set(df['url'].dropna().astype(str).str.strip()) if 'url' in df.columns else set()
                # Prioritaskan baris dengan URL yang belum ada di dataset, DUPLIKAT_TEKS_SPAM_BOT, atau TIDAK_RELEVAN_KEYWORD (akan dievaluasi ulang ketat terhadap tanggal TA 2024-2026)
                mask_diff_url = ~df_kandidat_prev['url'].dropna().astype(str).str.strip().isin(existing_urls)
                mask_recoverable_reason = df_kandidat_prev['alasan_eliminasi'].isin(['DUPLIKAT_TEKS_SPAM_BOT', 'TIDAK_RELEVAN_KEYWORD', 'TEKS_TERLALU_PENDEK_NOISE']) if 'alasan_eliminasi' in df_kandidat_prev.columns else False
                
                df_rescue = df_kandidat_prev[mask_diff_url | mask_recoverable_reason].copy()
                if not df_rescue.empty:
                    cols_to_drop = [c for c in ['alasan_eliminasi', 'keterangan'] if c in df_rescue.columns]
                    df_rescue = df_rescue.drop(columns=cols_to_drop)
                    df = pd.concat([df, df_rescue], ignore_index=True)
                    print(f"   [AUDIT KANDIDAT HAPUS] Memeriksa & memulihkan {len(df_rescue):,} data dari kandidat hapus untuk evaluasi ulang (URL unik / buzzer)...")
        except Exception as e:
            print(f"   [WARN] Gagal membaca kandidat hapus sebelumnya: {e}")

    total_raw = len(df)
    accepted_rows = []
    kandidat_hapus_rows = []

    seen_urls_in_platform = set()
    seen_news_portal_titles = set()
    seen_texts_without_url = set()

    # Sort agar pada News, URL portal langsung diprioritaskan di atas wrapper news.google.com
    if 'url' in df.columns and platform == 'News':
        df['_is_direct'] = (~df['url'].fillna('').astype(str).str.contains('news.google.com|bing.com/news/apiclick', case=False, na=False)).astype(int)
        df = df.sort_values(by=['_is_direct'], ascending=[False], kind='mergesort').drop(columns=['_is_direct'])

    def safe_int(val, max_val=1_000_000_000):
        try:
            if pd.isna(val):
                return 0
            v = int(float(val))
            if v < 0:
                return 0
            if v > max_val:
                return max_val
            return v
        except Exception:
            return 0

    for row_dict in df.to_dict('records'):
        row = row_dict
        
        # 1. EVALUASI FILTER TANGGAL (1 Jan 2024 - 30 Sep 2026)
        created_at_raw = str(row.get('created_at', '')).strip()
        date_raw = str(row.get('date', '')).strip()
        
        target_date_eval = created_at_raw if created_at_raw and created_at_raw.lower() not in ['nan', 'none', 'tidak_ditemukan', ''] else date_raw

        if not target_date_eval or target_date_eval.lower() in ['nan', 'none', 'tidak_ditemukan', '']:
            row_dict['alasan_eliminasi'] = 'TANGGAL_TIDAK_DITEMUKAN'
            row_dict['keterangan'] = 'Tanggal postingan kosong atau tautan tidak tersedia'
            kandidat_hapus_rows.append(row_dict)
            continue

        if not is_in_ta_date_range(target_date_eval):
            m_yr = re.search(r'\b(20\d{2})\b', target_date_eval)
            yr_val = m_yr.group(1) if m_yr else 'di luar batas'
            row_dict['alasan_eliminasi'] = 'DI_LUAR_RENTANG_WAKTU_TA'
            row_dict['keterangan'] = f'Tanggal postingan ({target_date_eval}) di luar batas target 1 Jan 2024 s.d. 30 Sep 2026 (Tahun {yr_val})'
            kandidat_hapus_rows.append(row_dict)
            continue

        wib_str, date_str, y = parse_to_standard_wib(target_date_eval)
        if not wib_str:
            row_dict['alasan_eliminasi'] = 'FORMAT_TANGGAL_TIDAK_VALID'
            row_dict['keterangan'] = f'Format tanggal tidak dapat diparsing: {target_date_eval}'
            kandidat_hapus_rows.append(row_dict)
            continue

        # 2. EVALUASI KONTEN TEKS
        content = str(row.get('content', '')).strip()
        desc = str(row.get('description', '')).strip()

        if platform in ['YouTube', 'News']:
            if desc and desc.lower() != 'nan' and desc != content:
                raw_content = f"{content}. {desc}"
            else:
                raw_content = content
        else:
            if not content or content.lower() == 'nan':
                raw_content = desc
            else:
                raw_content = content

        if not raw_content or raw_content.lower() == 'nan':
            row_dict['alasan_eliminasi'] = 'TEKS_KOSONG'
            row_dict['keterangan'] = 'Tidak memiliki konten teks judul atau deskripsi'
            kandidat_hapus_rows.append(row_dict)
            continue

        cleaned_content = clean_text_for_bert_keep_hashtag(raw_content)
        word_count = len(cleaned_content.split())

        if word_count == 0:
            row_dict['alasan_eliminasi'] = 'TEKS_KOSONG'
            row_dict['keterangan'] = 'Konten hanya berisi URL/karakter tidak terbaca'
            kandidat_hapus_rows.append(row_dict)
            continue

        # Catatan Revisi TA: Konten yang berasal dari keyword pencarian TIDAK disaring/dibuang
        # berdasarkan filter konteks/relevansi teks. Penyaringan ketat HANYA berlaku pada:
        # (1) Rentang Waktu 1 Jan 2024 s.d. 30 Sep 2026, (2) Teks Kosong, dan (3) Duplikat URL yang sama persis.

        # 3. DEDUPLIKASI URL KANONIK (+ BUKA BUNGKUS BING APICLICK / REDIRECT)
        raw_url_val = str(row.get('url', '')).strip() if pd.notna(row.get('url')) else ''
        url_val = unwrap_redirect_url(raw_url_val) if raw_url_val and raw_url_val.lower() != 'nan' else ''
        row_dict['url'] = url_val
        if url_val:
            canon_u = canonicalize_url_key(url_val) or url_val
            if canon_u in seen_urls_in_platform:
                row_dict['alasan_eliminasi'] = 'DUPLIKAT_URL'
                row_dict['keterangan'] = f'Tautan URL kanonik sudah pernah terambil ({canon_u}): {raw_url_val}'
                kandidat_hapus_rows.append(row_dict)
                continue
            # Khusus News: cegah artikel portal & judul sama persis yang memiliki token news.google.com berbeda
            if platform == 'News':
                norm_pub = re.sub(r'[^a-z0-9]', '', str(row.get('author', '')).lower())
                norm_ttl = re.sub(r'\s+', ' ', re.sub(r'[^a-z0-9\s]', ' ', str(content).lower())).strip()
                if len(norm_ttl) >= 15:
                    nt_key = f"{norm_pub}||{norm_ttl}"
                    if nt_key in seen_news_portal_titles:
                        row_dict['alasan_eliminasi'] = 'DUPLIKAT_URL'
                        row_dict['keterangan'] = f'Artikel berita identik dari portal yang sama dengan token RSS berbeda: {url_val}'
                        kandidat_hapus_rows.append(row_dict)
                        continue
                    seen_news_portal_titles.add(nt_key)
            seen_urls_in_platform.add(canon_u)

        # 6. DEDUPLIKASI TEKS TANPA URL (REVISI TA: POSTINGAN DENGAN URL BERBEDA ADALAH ENTITAS TERPISAH UNTUK DETEKSI BUZZER)
        norm_content_key = re.sub(r'\s+', ' ', cleaned_content.lower()).strip()
        if not url_val or url_val.lower() == 'nan':
            # Jika postingan TIDAK memiliki URL dan teksnya sama persis dengan yang sudah pernah ada,
            # maka tidak dapat diverifikasi sebagai postingan terpisah (dianggap duplikat scrape tanpa ID)
            if norm_content_key in seen_texts_without_url:
                row_dict['alasan_eliminasi'] = 'DUPLIKAT_TEKS_TANPA_URL'
                row_dict['keterangan'] = 'Teks postingan sama persis dengan data lain dan tidak memiliki tautan URL pembeda'
                kandidat_hapus_rows.append(row_dict)
                continue
            seen_texts_without_url.add(norm_content_key)
        # Catatan: Jika memiliki URL unik, teks sama persis TETAP DITERIMA untuk analisis aktor buzzer/kampanye terkoordinasi (SNA)

        # DATA LOLOS FILTER
        hashtags_list = re.findall(r'#(\w+)', raw_content)
        hashtags_str = ' '.join(['#' + h for h in hashtags_list]) if hashtags_list else ''

        mentions_list = re.findall(r'@([\w\.-]+)', raw_content)
        mentions_str = ','.join(mentions_list) if mentions_list else ''

        emojis_str = extract_emojis(raw_content)

        likes = safe_int(row.get('likes', 0))
        comments = safe_int(row.get('comments', 0))
        shares = safe_int(row.get('shares', 0))
        reposts = safe_int(row.get('reposts', 0))
        views = safe_int(row.get('views', 0))
        total_engagement = likes + comments + shares + reposts
        reach = views + (likes * 3) + (comments * 5) + (shares * 10) + (reposts * 10)

        author = str(row.get('author', '')).strip() if pd.notna(row.get('author')) else ''
        handle = str(row.get('handle', '')).strip() if pd.notna(row.get('handle')) else ''
        if author.lower() == 'nan': author = ''
        if handle.lower() == 'nan': handle = ''

        user_id = handle if handle else author
        if not user_id:
            user_id = f"{platform}_User"

        topic_val = str(row.get('topic', '')).strip()
        if not topic_val or topic_val.lower() in ['nan', 'none', '']:
            topic_val = 'Elektrifikasi_Kendaraan'

        post_id_val = str(row.get('post_id', '')).strip() if pd.notna(row.get('post_id')) else ''
        year_month_str = date_str[:7] if len(date_str) >= 7 else ''

        clean_item = {
            'post_id': post_id_val,
            'platform': platform,
            'topic': topic_val,
            'keyword': str(row.get('keyword', '')).strip() if pd.notna(row.get('keyword')) else '',
            'user_id': user_id,
            'author': author if author else user_id,
            'handle': handle if handle else user_id,
            'url': url_val,
            'content': raw_content,
            'cleaned_content': cleaned_content,
            'hashtags': hashtags_str,
            'mentions': mentions_str,
            'emojis': emojis_str,
            'created_at': wib_str,
            'date': date_str,
            'year': y,
            'year_month': year_month_str,
            'likes': likes,
            'comments': comments,
            'shares': shares,
            'reposts': reposts,
            'views': views,
            'total_engagement': total_engagement,
            'reach': reach
        }
        if pd.notna(row.get('source')) and str(row.get('source')).strip().lower() != 'nan':
            clean_item['source'] = str(row.get('source')).strip()
        if pd.notna(row.get('post_type')) and str(row.get('post_type')).strip().lower() != 'nan':
            clean_item['post_type'] = str(row.get('post_type')).strip()
        accepted_rows.append(clean_item)

    # 1. Simpan file Bersih khusus untuk platform ini
    clean_csv_path = os.path.join(SCRAPE_DIR, f"scraped_{platform}_Only.csv")
    df_clean = pd.DataFrame(accepted_rows)
    if not df_clean.empty and 'cleaned_content' in df_clean.columns:
        # Fitur Deteksi Buzzer / Kampanye Terkoordinasi (SNA):
        # Menghitung frekuensi teks persis pada URL yang berbeda dalam platform ini
        norm_series = df_clean['cleaned_content'].fillna('').astype(str).str.lower().str.replace(r'\s+', ' ', regex=True).str.strip()
        freq_map = norm_series.value_counts().to_dict()
        df_clean['content_frequency'] = norm_series.map(freq_map).fillna(1).astype(int)
        df_clean['is_repeated_content'] = (df_clean['content_frequency'] > 1).astype(int)

    df_clean.to_csv(clean_csv_path, index=False, encoding='utf-8-sig')

    # 2. Simpan file Kandidat Hapus khusus untuk platform ini
    kandidat_csv_path = os.path.join(SCRAPE_DIR, f"scraped_{platform}_Kandidat_Hapus.csv")
    df_kandidat = pd.DataFrame(kandidat_hapus_rows)
    df_kandidat.to_csv(kandidat_csv_path, index=False, encoding='utf-8-sig')

    n_acc = len(accepted_rows)
    n_del = len(df_kandidat)
    n_buzzer = (df_clean['is_repeated_content'] == 1).sum() if not df_clean.empty and 'is_repeated_content' in df_clean.columns else 0
    pct = (n_acc / total_raw) * 100 if total_raw > 0 else 0
    print(f"   • Total Data Diproses   : {total_raw:>7,} baris")
    print(f"   • Data Bersih Tersimpan : {n_acc:>7,} baris ({pct:5.1f}%) ➔ {os.path.basename(clean_csv_path)}")
    print(f"   • Deteksi Buzzer/Amplif : {n_buzzer:>7,} baris ({(n_buzzer/n_acc*100) if n_acc>0 else 0:5.1f}%) memiliki teks berulang pada URL berbeda")
    print(f"   • File Kandidat Hapus   : {n_del:>7,} baris ({(n_del/total_raw)*100:5.1f}%) ➔ {os.path.basename(kandidat_csv_path)}")

    return {
        'Platform': platform,
        'Total Input': total_raw,
        'Bersih (Only)': n_acc,
        'Buzzer/Berulang': n_buzzer,
        'Kandidat Hapus': n_del,
        'Persen Lolos': f"{pct:.1f}%"
    }

def rebuild_master_corpus():
    """Menggabungkan seluruh scraped_*_Only.csv yang ada di ScrapeData/ menjadi Master Corpus."""
    all_dfs = []
    print("\n" + "=" * 85)
    print("📦 MENGGABUNGKAN SELURUH DATA BERSIH KE MASTER CORPUS...")
    print("=" * 85)
    
    for p, fn in CSV_FILES.items():
        c_path = os.path.join(SCRAPE_DIR, f"scraped_{p}_Only.csv")
        if os.path.exists(c_path):
            try:
                sub_df = pd.read_csv(c_path, low_memory=False)
                if len(sub_df) > 0:
                    all_dfs.append(sub_df)
                    print(f"   ✓ {p:<12}: {len(sub_df):>7,} baris bersih termuat")
            except Exception as e:
                print(f"   ✗ [WARN] Gagal membaca {c_path}: {e}")

    if all_dfs:
        df_master = pd.concat(all_dfs, ignore_index=True)

        # Deteksi Konten Berulang Lintas Platform (Multiplatform Buzzer / Campaign Amplification)
        if 'cleaned_content' in df_master.columns:
            norm_series = df_master['cleaned_content'].fillna('').astype(str).str.lower().str.replace(r'\s+', ' ', regex=True).str.strip()
            freq_map = norm_series.value_counts().to_dict()
            df_master['content_frequency_global'] = norm_series.map(freq_map).fillna(1).astype(int)
            df_master['is_cross_platform_buzzer'] = (df_master['content_frequency_global'] > 1).astype(int)

        master_csv = os.path.join(DATA_DIR, 'master_scraped_corpus.csv')
        master_parquet = os.path.join(DATA_DIR, 'master_scraped_corpus.parquet')

        df_master.to_csv(master_csv, index=False, encoding='utf-8-sig')
        df_master.to_parquet(master_parquet, index=False)

        print("-" * 85)
        print(f"🎉 MASTER CORPUS BERHASIL DIPERBARUI: {len(df_master):,} baris ({len(all_dfs)} platform)")
        print(f"   - CSV    : {master_csv} ({os.path.getsize(master_csv) / (1024*1024):.1f} MB)")
        print(f"   - Parquet: {master_parquet} ({os.path.getsize(master_parquet) / (1024*1024):.1f} MB)")
    else:
        print("[WARN] Tidak ada data bersih yang ditemukan di ScrapeData/.")

def cleaning_data(platform_arg=None, from_backup=False):
    """Fungsi utama pipeline cleaning, mendukung mode per-platform atau all."""
    if platform_arg is None:
        parser = argparse.ArgumentParser(description="Pipeline Cleaning & Preprocessing Data TA")
        parser.add_argument('platform_pos', nargs='?', default=None, help="Nama platform (opsional)")
        parser.add_argument('--platform', '-p', type=str, default=None, help="Pilih platform: youtube, instagram, threads, tiktok, twitter, facebook, news, atau all")
        parser.add_argument('--from-backup', action='store_true', help="Gunakan file raw dari folder backup bukan live file")
        args, _ = parser.parse_known_args()

        raw_p = args.platform or args.platform_pos or 'all'
        from_backup = args.from_backup
    else:
        raw_p = platform_arg

    raw_p_lower = str(raw_p).strip().lower()
    target_platform = PLATFORM_ALIASES.get(raw_p_lower, raw_p)

    print("=" * 85)
    print("🚀 PIPELINE KONSOLIDASI, DATA CLEANING & PREPROCESSING")
    print(f"📁 Direktori Scrape   : {SCRAPE_DIR}")
    print(f"📁 Direktori Backup   : {BACKUP_DIR}")
    print(f"📁 Direktori Master   : {DATA_DIR}")
    print(f"🎯 Target Platform    : {target_platform.upper()}")
    print(f"📅 Rentang Waktu TA   : 1 Januari 2024 s.d. 30 September 2026")
    print(f"🔗 Deduplikasi & Buzzer: Kanonikalisasi URL (Unwrap Bing/Redirect); teks sama beda URL disimpan untuk SNA Buzzer")
    print(f"🏷️  Penanganan Entitas : @mention dipisah untuk SNA; #hashtag & emoji dipertahankan")
    print(f"🚫 GOLD STANDARD      : TIDAK DIJALANKAN (Tahap terpisah, silakan review CSV terlebih dahulu)")
    print("=" * 85)

    clean_legacy_backup_files()

    summary_table = []

    if target_platform == 'ALL':
        for platform, fname in CSV_FILES.items():
            res = clean_single_platform(platform, fname, from_backup=from_backup)
            if res:
                summary_table.append(res)
    else:
        matched_platform = None
        for p in CSV_FILES.keys():
            if p.lower() == target_platform.lower():
                matched_platform = p
                break
        
        if not matched_platform:
            print(f"[ERROR] Platform '{target_platform}' tidak dikenali!")
            print(f"        Pilihan valid: {', '.join(CSV_FILES.keys())} atau 'all'")
            return

        fname = CSV_FILES[matched_platform]
        res = clean_single_platform(matched_platform, fname, from_backup=from_backup)
        if res:
            summary_table.append(res)

    # Selalu sinkronkan Master Corpus gabungan dengan data bersih terbaru
    rebuild_master_corpus()

    if summary_table:
        print("\n" + "=" * 85)
        print(f"📊 REKAPITULASI PROSES CLEANING ({target_platform.upper()})")
        print("=" * 85)
        df_sum = pd.DataFrame(summary_table)
        print(df_sum.to_string(index=False))
        print("=" * 85)
        print("💡 Catatan: File CSV bersih tersimpan di folder 'ScrapeData/'.")
        print("   Silakan buka dan periksa hasilnya di Excel/VS Code sebelum melangkah ke Gold Standard.")
        print("=" * 85)

if __name__ == '__main__':
    cleaning_data()
