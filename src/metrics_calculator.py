# pyrefly: ignore[missing-import]
import numpy as np
import pandas as pd
# pyrefly: ignore[missing-import]
from scipy import stats


def calculate_nss(pos_count, neg_count, total_count):
    """Net Sentiment Score (NSS) = ((Positif - Negatif) / Total) * 100, rentang -100 s/d +100."""
    if total_count == 0:
        return 0.0
    return round(((pos_count - neg_count) / total_count) * 100, 2)


def calculate_kpis(df):
    """Menghitung 4 Pilar Metrik Marketing Intelligence: Volume, Unique Users, Engagement, & Reach."""
    total_volume = len(df)
    unique_users = df['author'].nunique() if total_volume > 0 else 0
    total_engagement = int(df['total_engagement'].sum()) if total_volume > 0 else 0
    total_reach = int(df['reach'].sum()) if 'reach' in df.columns and total_volume > 0 else 0

    counts = df['sentiment_name'].value_counts() if total_volume > 0 else {}
    pos = int(counts.get('Positif', 0))
    net = int(counts.get('Netral', 0))
    neg = int(counts.get('Negatif', 0))

    nss = calculate_nss(pos, neg, total_volume)

    return {
        'volume': total_volume,
        'users': unique_users,
        'engagement': total_engagement,
        'reach': total_reach,
        'positive': pos,
        'neutral': net,
        'negative': neg,
        'nss': nss,
        'pos_pct': round((pos / total_volume) * 100, 1) if total_volume > 0 else 0,
        'net_pct': round((net / total_volume) * 100, 1) if total_volume > 0 else 0,
        'neg_pct': round((neg / total_volume) * 100, 1) if total_volume > 0 else 0,
    }


def calculate_z_test(p1_pos, n1_total, p2_pos, n2_total):
    """Uji Beda Proporsi Dua Sampel (Z-Test) pada Taraf Signifikansi 95% (|Z| >= 1.96 -> NYATA)."""
    if n1_total <= 0 or n2_total <= 0:
        return 0.0, 1.0, "DERAU"

    p1 = p1_pos / n1_total
    p2 = p2_pos / n2_total

    p_pool = (p1_pos + p2_pos) / (n1_total + n2_total)
    if p_pool <= 0 or p_pool >= 1:
        return 0.0, 1.0, "DERAU"

    se = np.sqrt(p_pool * (1 - p_pool) * ((1 / n1_total) + (1 / n2_total)))
    if se == 0:
        return 0.0, 1.0, "DERAU"

    z_score = (p1 - p2) / se
    p_value = 2 * (1 - stats.norm.cdf(abs(z_score)))

    status = "NYATA" if abs(z_score) >= 1.96 else "DERAU"
    return round(z_score, 2), round(p_value, 4), status


def calculate_framing_entman(df):
    """
    Analisis 4 Fungsi Framing Robert Entman untuk Marketing Intelligence Elektrifikasi Kendaraan:
    1. Problem Definition (Hambatan Adopsi: Baterai, Range Anxiety & Antrean SPKLU)
    2. Causal Interpretation (Faktor Harga, Subsidi/Pajak & Infrastruktur)
    3. Moral & Ecological Evaluation (Emisi Karbon, Lingkungan & Transisi Energi)
    4. Treatment Recommendation (Perluasan SPKLU, Garansi Baterai & Edukasi Pasar)
    """
    total = len(df)
    if total == 0:
        return {}

    text_lower = df['cleaned_content'].fillna('').astype(str).str.lower()

    masalah_kw = r'mahal|antre|rusak|mogok|terbakar|korsleting|anjlok|drop|susah|lambat|keluhan|khawatir|cemas'
    penyebab_kw = r'harga|subsidi|insentif|pajak|ppn|baterai|spklu|tarif|kuota|infrastruktur|charging|bengkel|purna jual'
    ekologi_kw = r'ramah lingkungan|emisi|polusi|hijau|bersih|transisi energi|nikel|pltu|hemat|irit|efisien'
    solusi_kw = r'tambah|perluas|percepat|garansi|standar|edukasi|konversi|perbaikan|inovasi|dukungan|strategi'

    c_masalah = int(text_lower.str.contains(masalah_kw, regex=True, na=False).sum())
    c_penyebab = int(text_lower.str.contains(penyebab_kw, regex=True, na=False).sum())
    c_ekologi = int(text_lower.str.contains(ekologi_kw, regex=True, na=False).sum())
    c_solusi = int(text_lower.str.contains(solusi_kw, regex=True, na=False).sum())

    return {
        'problem_definition': {
            'label': 'Definisi Masalah (Hambatan Adopsi, Baterai & SPKLU)',
            'percent': round((c_masalah / total) * 100, 1),
            'count': c_masalah
        },
        'causal_interpretation': {
            'label': 'Faktor Pemicu (Harga, Insentif/Subsidi & Infrastruktur)',
            'percent': round((c_penyebab / total) * 100, 1),
            'count': c_penyebab
        },
        'moral_evaluation': {
            'label': 'Evaluasi Nilai (Efisiensi Biaya & Transisi Energi Bersih)',
            'percent': round((c_ekologi / total) * 100, 1),
            'count': c_ekologi
        },
        'treatment_recommendation': {
            'label': 'Rekomendasi Strategi (Ekspansi SPKLU, Garansi & Edukasi)',
            'percent': round((c_solusi / total) * 100, 1),
            'count': c_solusi
        }
    }
