"""
Post-Processing Sentiment & 9-Emotion Alignment Layer (Domain: Elektrifikasi Kendaraan / EV)
============================================================================================
Memperbaiki klasifikasi edge-case IndoBERT (sarkasme konsumen otomotif, keluhan SPKLU/baterai,
apresiasi performa/penghematan EV, serta berita faktual regulasi/peluncuran produk)
dan menyelaraskan valensi 9-Emosi Plutchik.
"""

import re

# 1. Umpatan & bahasa kasar (selalu negatif)
PROFANITY = {
    'ajg', 'anjg', 'anjing', 'bangsat', 'bajingan', 'brengsek', 'tolol', 'bodoh',
    'goblok', 'goblog', 'idiot', 'bego', 'dungu', 'kontol', 'memek', 'ngentot',
    'tai', 'taik', 'setan', 'iblis', 'keparat', 'kampret', 'jancok', 'jancuk',
    'asu', 'asw', 'bgst', 'anjir', 'anjrit', 'biadab', 'bedebah', 'sialan',
    'fuck', 'shit', 'damn', 'wtf', 'stfu', 'asshole', 'bullshit',
}

# 2. Frasa negatif kuat — konteks Elektrifikasi Kendaraan (EV), Baterai, & SPKLU
STRONG_NEGATIVE_PHRASES = [
    # Masalah keselamatan & baterai
    'baterai terbakar', 'mobil listrik terbakar', 'motor listrik terbakar', 'meledak',
    'terbakar habis', 'korsleting', 'baterai drop', 'soh drop', 'baterai bocor',
    'baterai kembung', 'baterai soak', 'ganti baterai mahal', 'harga baterai selangit',
    'mogok di jalan', 'mati total', 'rem blong', 'patah as', 'kualitas abal-abal',

    # Infrastruktur SPKLU & pengisian daya
    'spklu rusak', 'spklu mati', 'spklu error', 'antre spklu', 'antrean spklu mengular',
    'antre ngecas berjam-jam', 'rebutan charger', 'susah cari spklu', 'range anxiety',

    # Nilai jual kembali, purna jual & kebijakan
    'harga jual anjlok', 'harga bekas anjlok', 'harga bekas hancur', 'resale value anjlok',
    'resale value hancur', 'rugi bandar', 'aftersales buruk', 'inden berbulan-bulan',
    'sparepart susah', 'sparepart langka', 'subsidi macet', 'kuota subsidi habis',
    'subsidi salah sasaran', 'nikel merusak lingkungan', 'listrik masih batubara',
    'pltu batubara', 'bohong ramah lingkungan', 'greenwashing',

    # Penolakan, korupsi & kekecewaan umum
    'korupsi', 'koruptor', 'penipuan', 'manipulasi', 'pemborosan', 'kapok beli',
    'nyesel beli', 'menyesal beli', 'kecewa berat', 'gagal total', 'produk gagal',
]

# 3. Pola sarkasme khas diskusi EV Indonesia
SARCASM_PATTERNS = [
    r'(?:hebat|mantap|keren)\s+(?:ya|banget|kali|betul).*?(?:terbakar|mogok|antre|drop|anjlok|rusak)',
    r'ngecas.*?\b(?:3|4|5|6)\s*jam\b.*?(?:mantap|hebat|canggih|enak)',
    r'ramah\s+lingkungan.*?(?:pltu|batu\s*bara|tambang\s+nikel\s+rusak)',
    r'hemat\s+bbm.*?(?:ganti\s+baterai|harga\s+jual\s+hancur|anjlok)',
]

# 4. Frasa positif kuat — konteks Elektrifikasi Kendaraan (EV)
STRONG_POSITIVE_PHRASES = [
    'hemat bbm', 'irit banget', 'jauh lebih hemat', 'biaya operasional murah',
    'tarikan responsif', 'tarikan enteng', 'akselerasi instan', 'kabin senyap',
    'halus dan senyap', 'nyaman banget', 'bebas ganjil genap', 'pajak tahunan murah',
    'pajak murah banget', 'fast charging cepat', 'spklu makin banyak', 'ngecas gampang',
    'garansi baterai seumur hidup', 'lifetime warranty', 'ramah lingkungan',
    'nol emisi', 'zero emission', 'subsidi sangat membantu', 'insentif sangat membantu',
    'worth it banget', 'puas banget pakai', 'tidak menyesal beli', 'mantap jiwa',
    'alhamdulillah', 'terima kasih', 'apresiasi', 'inovasi keren',
]

POSITIVE_EMOJIS = {'😊', '🥰', '❤️', '💖', '💕', '👍', '🙏', '😍', '🤩', '🎉', '🥳', '✨', '💪', '⚡', '🔋'}
NEGATIVE_EMOJIS = {'😢', '😭', '😡', '🤬', '💀', '🤮', '😤', '😫', '😩', '💔', '🖕'}

# 5. Berita / informasi faktual netral seputar spesifikasi, OTR, GIIAS/IIMS, & pengumuman resmi
NEUTRAL_INFORMATIONAL_PREFIXES = [
    r'^(?:resmi\s*:|breaking\s+news\s*:|sekilas\s+info\s*:|spesifikasi\s+lengkap|daftar\s+harga\s+mobil\s+listrik|daftar\s+harga\s+motor\s+listrik)',
    r'(?:gaikindo|pln|kemenperin|kemenhub|kementerian\s+esdm|pemerintah)\s+(?:mencatat|mengumumkan|meresmikan|menyiapkan|merilis|menargetkan)',
    r'(?:harga\s+otr\s+jakarta|resmi\s+meluncur\s+di\s+(?:giias|iims|indonesia)|berikut\s+daftar\s+lokasi\s+spklu)',
]


def _count_caps_words(text):
    words = text.split()
    return sum(1 for w in words if len(w) >= 4 and w.isupper() and w.isalpha() and w not in {'SPKLU', 'SPBKLU', 'PLTU', 'GIIAS', 'IIMS', 'KBLBB', 'KLBB', 'PPN', 'DTP', 'TKDN', 'NMC', 'LFP', 'ADAS', 'BYD', 'SUV', 'MPV', 'PLN'})


def _has_profanity(text_lower):
    words = set(re.findall(r'\b\w+\b', text_lower))
    return bool(words & PROFANITY)


def _has_strong_negative(text_lower):
    for phrase in STRONG_NEGATIVE_PHRASES:
        if phrase in text_lower:
            return True, phrase
    return False, None


def _has_sarcasm(text_lower):
    for pattern in SARCASM_PATTERNS:
        if re.search(pattern, text_lower):
            return True, pattern
    return False, None


def _has_strong_positive(text_lower):
    for phrase in STRONG_POSITIVE_PHRASES:
        if phrase in text_lower:
            return True, phrase
    return False, None


def _count_emojis(text, emoji_set):
    return sum(1 for ch in text if ch in emoji_set)


def _sent_to_label(s):
    return {'Negatif': 0, 'Netral': 1, 'Positif': 2}.get(s, 1)


def correct_sentiment(text, current_sentiment, current_score=0.0):
    """
    Mengoreksi label sentimen IndoBERT pada kasus edge-case sarkasme, keluhan kritis,
    atau pengumuman spesifikasi/berita faktual di domain Elektrifikasi Kendaraan.
    """
    if not text or not isinstance(text, str) or len(text.strip()) < 3:
        return current_sentiment, _sent_to_label(current_sentiment), current_score, ''

    text_lower = text.lower().strip()
    raw_text = text.strip()

    is_pure_info = any(re.search(pat, text_lower) for pat in NEUTRAL_INFORMATIONAL_PREFIXES)
    has_incident = any(w in text_lower for w in ['terbakar', 'meledak', 'korsleting', 'kecelakaan', 'rusak', 'protes', 'korupsi'])
    if is_pure_info and not has_incident and not _has_profanity(text_lower):
        return 'Netral', 1, 0.0, 'info_faktual_ev'

    neg_signals = 0
    pos_signals = 0
    reasons = []

    if _has_profanity(text_lower):
        neg_signals += 3
        reasons.append('umpatan')

    has_neg, neg_p = _has_strong_negative(text_lower)
    if has_neg:
        neg_signals += 2
        reasons.append(f'negatif_kuat({neg_p})')

    has_sarc, _ = _has_sarcasm(text_lower)
    if has_sarc:
        neg_signals += 2
        reasons.append('sarkasme_ev')

    if _count_caps_words(raw_text) >= 4 and not is_pure_info:
        neg_signals += 1
        reasons.append('caps_kemarahan')

    if _count_emojis(text, NEGATIVE_EMOJIS) >= 1:
        neg_signals += 1
        reasons.append('emoji_negatif')

    has_pos, pos_p = _has_strong_positive(text_lower)
    if has_pos and not has_sarc:
        pos_signals += 2
        reasons.append(f'positif_kuat({pos_p})')

    if _count_emojis(text, POSITIVE_EMOJIS) >= 1 and not has_sarc:
        pos_signals += 1
        reasons.append('emoji_positif')

    reason_str = ', '.join(reasons)

    if neg_signals > pos_signals and neg_signals >= 2:
        return 'Negatif', 0, min(current_score, -0.80), reason_str
    if neg_signals > 0 and pos_signals == 0 and current_sentiment == 'Netral' and neg_signals >= 2:
        return 'Negatif', 0, -0.65, reason_str

    if pos_signals > neg_signals and pos_signals >= 2:
        return 'Positif', 2, max(current_score, 0.80), reason_str
    if pos_signals > 0 and neg_signals == 0 and current_sentiment == 'Netral' and pos_signals >= 2:
        return 'Positif', 2, 0.65, reason_str

    return current_sentiment, _sent_to_label(current_sentiment), current_score, ''


DISGUST_TEXT_PATTERNS = [
    'abal-abal', 'sampah', 'munafik', 'greenwashing', 'pencitraan', 'bohong',
    'tipu', 'penipuan', 'limbah beracun', 'merusak lingkungan', 'tambang rusak', 'muak'
]
FEAR_TEXT_PATTERNS = [
    'terbakar', 'meledak', 'korsleting', 'banjir', 'takut', 'khawatir', 'cemas',
    'was-was', 'waswas', 'ngeri', 'bahaya', 'berbahaya', 'range anxiety', 'mogok tengah jalan'
]
SADNESS_TEXT_PATTERNS = [
    'sedih', 'kecewa', 'menyesal', 'nyesel', 'rugi', 'anjlok', 'hancur', 'kasihan',
    'miris', 'tragis', 'mahal banget', 'berat di ongkos', 'inden lama'
]
ANGER_TEXT_PATTERNS = [
    'anjing', 'bangsat', 'brengsek', 'tolol', 'bodoh', 'goblok', 'sialan', 'kampret',
    'marah', 'kesal', 'geram', 'murka', 'emosi', 'antre panjang', 'spklu rusak',
    'spklu mati', 'aftersales buruk', 'korupsi', 'protes'
]
SURPRISE_TEXT_PATTERNS = [
    'kaget', 'heran', 'terkejut', 'tak disangka', 'shock', 'wow', 'luar biasa cepat',
    'turun harga drastis', 'bikin heboh', 'geger', 'ternyata'
]


def classify_emotion(text, sentiment_name='Netral', emojis=None):
    """Fallback klasifikasi 9 emosi Plutchik selaras valensi jika model emosi belum tersedia."""
    text_l = str(text or '').lower()
    if sentiment_name == 'Negatif':
        if any(w in text_l for w in FEAR_TEXT_PATTERNS):
            return 'Fear'
        if any(w in text_l for w in DISGUST_TEXT_PATTERNS):
            return 'Disgust'
        if any(w in text_l for w in SADNESS_TEXT_PATTERNS):
            return 'Sadness'
        return 'Anger'
    elif sentiment_name == 'Positif':
        if any(w in text_l for w in ['percaya', 'yakin', 'garansi', 'aman', 'terbukti', 'dukung', 'andal']):
            return 'Trust'
        if any(w in text_l for w in ['semoga', 'harap', 'menantikan', 'bakal', 'target', 'masa depan', 'segera']):
            return 'Anticipation'
        return 'Joy'
    else:
        if any(w in text_l for w in SURPRISE_TEXT_PATTERNS):
            return 'Surprise'
        return 'Neutral'


def align_emotion_valence_9class(text, predicted_sentiment, raw_emotion):
    """
    Hybrid Rule-Neural Post-Processing: Menyelaraskan prediksi 9-Emosi Plutchik IndoBERT
    agar konsisten 100% dengan valensi Sentimen akhir (Positif / Netral / Negatif).
    """
    sent = str(predicted_sentiment or '').strip()
    emo_map_en = {
        'Senang': 'Joy', 'Joy': 'Joy',
        'Percaya': 'Trust', 'Trust': 'Trust',
        'Antisipasi': 'Anticipation', 'Anticipation': 'Anticipation',
        'Jijik': 'Disgust', 'Disgust': 'Disgust',
        'Takut': 'Fear', 'Fear': 'Fear',
        'Sedih': 'Sadness', 'Sadness': 'Sadness',
        'Marah': 'Anger', 'Anger': 'Anger',
        'Terkejut': 'Surprise', 'Surprise': 'Surprise',
        'Informatif': 'Neutral', 'Netral': 'Neutral', 'Neutral': 'Neutral'
    }
    raw_emo = emo_map_en.get(str(raw_emotion or '').strip(), 'Neutral')
    text_l = str(text or '').lower()

    if sent == 'Negatif':
        if raw_emo in ('Joy', 'Trust', 'Anticipation', 'Neutral', 'Surprise'):
            if any(w in text_l for w in FEAR_TEXT_PATTERNS):
                return 'Fear'
            if any(w in text_l for w in DISGUST_TEXT_PATTERNS):
                return 'Disgust'
            if any(w in text_l for w in SADNESS_TEXT_PATTERNS):
                return 'Sadness'
            return 'Anger'
        return raw_emo

    elif sent == 'Positif':
        if raw_emo in ('Anger', 'Disgust', 'Sadness', 'Fear', 'Neutral'):
            if any(w in text_l for w in ['percaya', 'yakin', 'garansi', 'aman', 'terbukti', 'dukung', 'kredibel']):
                return 'Trust'
            if any(w in text_l for w in ['semoga', 'harap', 'nantikan', 'tunggu', 'target', 'prospek', 'akan hadir']):
                return 'Anticipation'
            return 'Joy'
        return raw_emo

    else:  # Netral
        if raw_emo in ('Anger', 'Disgust', 'Sadness', 'Fear', 'Joy', 'Trust', 'Anticipation'):
            if any(w in text_l for w in SURPRISE_TEXT_PATTERNS):
                return 'Surprise'
            return 'Neutral'
        return raw_emo


# Alias kompatibilitas
correct_emotion = align_emotion_valence_9class
