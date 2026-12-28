# ============================================================
# KONFIGURASI KHUSUS TUGAS AKHIR (TA): ELEKTRIFIKASI KENDARAAN
# Objek Penelitian: Adopsi, Kebijakan, dan Ekosistem Kendaraan Listrik di Indonesia
# Model Analisis : IndoBERT Sentiment Analysis & Social Network Analysis (SNA)
# ============================================================

import os
import sys
import re
from datetime import datetime, timezone, timedelta
from contextlib import contextmanager as _ctxmgr


def install_py312_distutils_shim():
    """Polyfill distutils.version.LooseVersion untuk Python 3.12+ (Ubuntu 24.04/26.04) agar undetected_chromedriver aman."""
    try:
        from distutils.version import LooseVersion  # noqa: F401
        return
    except Exception:
        pass
    import types

    class LooseVersion:
        def __init__(self, vstring=None):
            self.vstring = str(vstring or "")
            parts = [p for p in re.split(r"(\d+|[a-zA-Z]+)", self.vstring) if p and p not in (".", "-", "_")]
            self.version = [int(p) if p.isdigit() else p for p in parts]

        def __str__(self):
            return self.vstring

        def __repr__(self):
            return f"LooseVersion ('{self.vstring}')"

        def _cmp_key(self):
            return tuple((0, x) if isinstance(x, int) else (1, str(x)) for x in self.version)

        def __eq__(self, other):
            other = other if isinstance(other, LooseVersion) else LooseVersion(other)
            return self._cmp_key() == other._cmp_key()

        def __lt__(self, other):
            other = other if isinstance(other, LooseVersion) else LooseVersion(other)
            return self._cmp_key() < other._cmp_key()

        def __le__(self, other):
            return self == other or self < other

        def __gt__(self, other):
            other = other if isinstance(other, LooseVersion) else LooseVersion(other)
            return self._cmp_key() > other._cmp_key()

        def __ge__(self, other):
            return self == other or self > other

    dist_mod = sys.modules.get("distutils") or types.ModuleType("distutils")
    ver_mod = types.ModuleType("distutils.version")
    ver_mod.LooseVersion = LooseVersion
    dist_mod.version = ver_mod
    sys.modules["distutils"] = dist_mod
    sys.modules["distutils.version"] = ver_mod


install_py312_distutils_shim()


def install_uc_linux_shim():
    """Di Linux Server (Chrome 158+), patch biner uc segfault; gunakan webdriver.Chrome + stealth CDP seperti KemenPU/LII."""
    if sys.platform == "win32":
        return
    try:
        import undetected_chromedriver as _uc
        from selenium import webdriver as _wd
        from selenium.webdriver.chrome.options import Options as _ChromeOpts

        if getattr(_uc, "_sna_stealth_shimmed", False):
            return

        class _SafeChromeOptions(_ChromeOpts):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.add_argument("--disable-blink-features=AutomationControlled")
                try:
                    self.add_experimental_option("excludeSwitches", ["enable-automation"])
                    self.add_experimental_option("useAutomationExtension", False)
                except Exception:
                    pass

        class _SafeChrome(_wd.Chrome):
            def __init__(self, options=None, version_main=None, **kwargs):
                super().__init__(options=options)
                try:
                    self.execute_cdp_cmd(
                        "Page.addScriptToEvaluateOnNewDocument",
                        {
                            "source": (
                                "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
                                "Object.defineProperty(navigator, 'language', {get: () => 'id-ID'});"
                                "Object.defineProperty(navigator, 'languages', {get: () => ['id-ID', 'id']});"
                            )
                        },
                    )
                    self.execute_cdp_cmd("Network.enable", {})
                    self.execute_cdp_cmd(
                        "Network.setExtraHTTPHeaders",
                        {"headers": {"Accept-Language": "id-ID,id;q=0.98,en-US;q=0.2,en;q=0.1"}},
                    )
                    self.execute_cdp_cmd("Emulation.setLocaleOverride", {"locale": "id_ID"})
                except Exception:
                    pass

        _uc.ChromeOptions = _SafeChromeOptions
        _uc.Chrome = _SafeChrome
        _uc._sna_stealth_shimmed = True
    except Exception:
        pass


install_uc_linux_shim()

# Load .env jika tersedia
try:
    # pyrefly: ignore [missing-import]
    from dotenv import load_dotenv
    _env_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".env")
    if os.path.exists(_env_file):
        load_dotenv(_env_file)
except Exception:
    pass

# Fix Windows console encoding
if sys.platform == 'win32':
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

# pyrefly: ignore [missing-import]
import nest_asyncio
nest_asyncio.apply()

# ================================================================
# RENTANG TANGGAL TARGET TUGAS AKHIR: 1 JANUARI 2024 s.d. 30 SEPTEMBER 2026
# ================================================================
DEFAULT_SINCE = "2024-01-01"
DEFAULT_UNTIL = "2026-09-30"
os.environ.setdefault('SCRAPE_SINCE', DEFAULT_SINCE)
os.environ.setdefault('SCRAPE_UNTIL', DEFAULT_UNTIL)

WIB = timezone(timedelta(hours=7))

def parse_to_standard_wib(val, platform_name='Other', reference_scrape_dt=None):
    """Mengubah berbagai variasi string waktu menjadi 'YYYY-MM-DD HH:MM:SS WIB'."""
    if not isinstance(val, str) or not val.strip() or val.strip().lower() in ['nan', 'none', 'null', '']:
        return None, None, None

    v = val.strip()

    # 1. Sudah berformat YYYY-MM-DD HH:MM:SS WIB
    m_wib = re.match(r'^(\d{4})-(\d{2})-(\d{2})\s+(\d{2}):(\d{2}):(\d{2})\s+WIB$', v)
    if m_wib:
        y, m, d = m_wib.group(1), m_wib.group(2), m_wib.group(3)
        return v, f"{y}-{m}-{d}", int(y)

    # 2. Format ISO dengan 'Z' atau offset: '2026-08-21T08:14:14Z' (YouTube & API)
    if 'T' in v:
        try:
            iso_clean = v.replace('Z', '+00:00')
            dt = datetime.fromisoformat(iso_clean).astimezone(WIB)
            wib_str = dt.strftime('%Y-%m-%d %H:%M:%S WIB')
            date_str = dt.strftime('%Y-%m-%d')
            return wib_str, date_str, dt.year
        except Exception:
            pass

    # 3. Format 'YYYY-M-D' atau 'YYYY-MM-DD' (dengan atau tanpa jam)
    m_date = re.match(r'^(\d{4})-(\d{1,2})-(\d{1,2})(?:\s+(\d{1,2}):(\d{1,2}):(\d{1,2}))?', v)
    if m_date:
        y = int(m_date.group(1))
        m = int(m_date.group(2))
        d = int(m_date.group(3))
        hh = int(m_date.group(4)) if m_date.group(4) else 12
        mm = int(m_date.group(5)) if m_date.group(5) else 0
        ss = int(m_date.group(6)) if m_date.group(6) else 0
        wib_str = f"{y:04d}-{m:02d}-{d:02d} {hh:02d}:{mm:02d}:{ss:02d} WIB"
        date_str = f"{y:04d}-{m:02d}-{d:02d}"
        return wib_str, date_str, y

    # 4. Format TikTok M-D: '7-30', '4-21' -> tahun 2026
    m_md = re.match(r'^(\d{1,2})-(\d{1,2})$', v)
    if m_md:
        m = int(m_md.group(1))
        d = int(m_md.group(2))
        if 1 <= m <= 12 and 1 <= d <= 31:
            wib_str = f"2026-{m:02d}-{d:02d} 12:00:00 WIB"
            date_str = f"2026-{m:02d}-{d:02d}"
            return wib_str, date_str, 2026

    # 5. Format relatif TikTok: 'Xd ago' / 'X hari lalu'
    ref_dt = reference_scrape_dt or datetime(2026, 10, 26, 12, 0, 0)
    m_rel_d = re.match(r'^(\d+)\s*(?:d|hari)\s*(?:ago|lalu)?', v, re.I)
    if m_rel_d:
        days = int(m_rel_d.group(1))
        dt = ref_dt - timedelta(days=days)
        wib_str = dt.strftime('%Y-%m-%d %H:%M:%S WIB')
        date_str = dt.strftime('%Y-%m-%d')
        return wib_str, date_str, dt.year

    # 6. Format relatif TikTok: 'Xw ago' / 'X minggu lalu'
    m_rel_w = re.match(r'^(\d+)\s*(?:w|minggu)\s*(?:ago|lalu)?', v, re.I)
    if m_rel_w:
        weeks = int(m_rel_w.group(1))
        dt = ref_dt - timedelta(weeks=weeks)
        wib_str = dt.strftime('%Y-%m-%d %H:%M:%S WIB')
        date_str = dt.strftime('%Y-%m-%d')
        return wib_str, date_str, dt.year

    # 7. Fallback ekstrak YYYY-MM-DD jika ada di dalam teks
    m_sub = re.search(r'(\d{4})-(\d{2})-(\d{2})', v)
    if m_sub:
        y, m, d = m_sub.group(1), m_sub.group(2), m_sub.group(3)
        wib_str = f"{y}-{m}-{d} 12:00:00 WIB"
        date_str = f"{y}-{m}-{d}"
        return wib_str, date_str, int(y)

    return v, None, None

def is_in_ta_date_range(val, since_date="2024-01-01", until_date="2026-09-30", reference_scrape_dt=None):
    """Memeriksa apakah string tanggal berada dalam rentang 1 Jan 2024 s.d. 30 Sep 2026."""
    wib_str, date_str, year = parse_to_standard_wib(val, reference_scrape_dt=reference_scrape_dt)
    if not date_str:
        return False
    return since_date <= date_str <= until_date


# ================================================================
# TIME-WINDOW SLICING (Rentang TA dipecah per jendela waktu)
# Tujuan: platform yang mendukung filter tanggal di sisi server
# (YouTube API, X/Twitter, Google News, Facebook) membatasi jumlah hasil
# per query (YouTube ~500, Google News RSS 100, X berhenti setelah
# kedalaman tertentu). Dengan memecah rentang menjadi jendela kecil,
# setiap jendela punya "kuota" sendiri -> total cakupan jauh lebih luas.
# ================================================================
TA_SINCE = "2024-01-01"
TA_UNTIL = "2026-09-30"
UNLIMITED = 10 ** 9  # Penanda "tanpa batas jumlah"


def generate_time_windows(granularity="quarter", since=TA_SINCE, until=TA_UNTIL):
    """
    Pecah rentang [since, until] (inklusif) menjadi daftar (start, end) inklusif
    berformat 'YYYY-MM-DD'. granularity: 'year' | 'quarter' | 'month' | 'week'.
    """
    from datetime import date as _date, timedelta as _td

    s = _date.fromisoformat(since)
    u = _date.fromisoformat(until)
    windows = []
    cur = s
    while cur <= u:
        if granularity == "day":
            nxt = cur + _td(days=1)
        elif granularity == "week":
            nxt = cur + _td(days=7)
        else:
            step = {"year": 12, "quarter": 3, "month": 1}.get(granularity, 3)
            m_idx = cur.month - 1 + step
            nxt = _date(cur.year + m_idx // 12, m_idx % 12 + 1, 1)
        end = min(nxt - _td(days=1), u)
        windows.append((cur.isoformat(), end.isoformat()))
        cur = nxt
    return windows


def split_window(start, end, granularity="month"):
    """Pecah satu jendela (start, end) menjadi sub-jendela yang lebih kecil."""
    return generate_time_windows(granularity, since=start, until=end)


def exclusive_end(end_inclusive):
    """'2024-03-31' -> '2024-04-01' (untuk operator until:/before: yang eksklusif)."""
    from datetime import date as _date, timedelta as _td
    return (_date.fromisoformat(end_inclusive) + _td(days=1)).isoformat()

# ================================================================
# KREDENSIAL API & COOKIES BROWSER (DIMUAT AMAN DARI .env LOKAL/SERVER)
# ================================================================
import json as _json_cfg

_yt_raw = os.environ.get("YOUTUBE_API_KEYS", "")
YOUTUBE_API_KEYS = [k.strip() for k in _yt_raw.split(",") if k.strip()]
if not YOUTUBE_API_KEYS:
    YOUTUBE_API_KEYS = [
        k.strip() for k in [
            os.environ.get("YOUTUBE_API_KEY" if i == 1 else f"YOUTUBE_API_KEY_{i}", "")
            for i in range(1, 75)
        ] if k and k.strip()
    ]
YOUTUBE_API_KEY = YOUTUBE_API_KEYS[0] if YOUTUBE_API_KEYS else ""

TWITTER_COOKIES = {
    "auth_token": os.environ.get("TWITTER_AUTH_TOKEN", "").strip(),
    "ct0": os.environ.get("TWITTER_CT0", "").strip(),
}

TWITTER_COOKIES_POOL = [TWITTER_COOKIES] if TWITTER_COOKIES.get("auth_token") else []
if os.environ.get("TWITTER_AUTH_TOKEN_2", "").strip():
    TWITTER_COOKIES_POOL.append({
        "auth_token": os.environ.get("TWITTER_AUTH_TOKEN_2", "").strip(),
        "ct0": os.environ.get("TWITTER_CT0_2", "").strip(),
    })

TIKTOK_COOKIE = os.environ.get("TIKTOK_COOKIE", "").strip()


def _build_ig_cookie_str(raw_sessionid: str, csrf: str = "", datr: str = "") -> str:
    from urllib.parse import unquote as _unq
    sid_clean = _unq(str(raw_sessionid or "").strip())
    if not sid_clean:
        return ""
    uid = sid_clean.split(":", 1)[0].strip()
    sid_enc = sid_clean.replace(":", "%3A")
    parts = []
    if csrf:
        parts.append(f"csrftoken={csrf}")
    if datr:
        parts.append(f"datr={datr}")
    parts.append(f"ds_user_id={uid}")
    parts.append(f"sessionid={sid_enc}")
    return "; ".join(parts)


try:
    IG_ACCOUNTS_EV = _json_cfg.loads(os.environ.get("IG_ACCOUNTS_EV_JSON", "[]") or "[]")
    if not isinstance(IG_ACCOUNTS_EV, list):
        IG_ACCOUNTS_EV = []
except Exception:
    IG_ACCOUNTS_EV = []

IG_USERNAME = os.environ.get("IG_USERNAME", (IG_ACCOUNTS_EV[0].get("username", "") if IG_ACCOUNTS_EV else "")).strip()
IG_PASSWORD = os.environ.get("IG_PASSWORD", (IG_ACCOUNTS_EV[0].get("password", "") if IG_ACCOUNTS_EV else "")).strip()
IG_COOKIE = os.environ.get("IG_COOKIE", "").strip() or (
    _build_ig_cookie_str(IG_ACCOUNTS_EV[0].get("sessionid", "")) if IG_ACCOUNTS_EV else ""
)

_env_ig_pool = [
    os.environ.get("IG_COOKIE" if i == 1 else f"IG_COOKIE_{i}", "").strip()
    for i in range(1, 25)
]
_env_ig_pool = [c for c in _env_ig_pool if c]
_default_ig_pool = [_build_ig_cookie_str(acc.get("sessionid", "")) for acc in IG_ACCOUNTS_EV if acc.get("sessionid")]

IG_COOKIE_POOL = []
_seen_ig_uids = set()
for _ck in (_env_ig_pool + _default_ig_pool):
    if not _ck:
        continue
    _m_uid = re.search(r"ds_user_id=(\d+)", _ck) or re.search(r"sessionid=(\d+)", _ck)
    _uid_k = _m_uid.group(1) if _m_uid else _ck
    if _uid_k not in _seen_ig_uids:
        _seen_ig_uids.add(_uid_k)
        IG_COOKIE_POOL.append(_ck)

THREADS_COOKIE = os.environ.get("THREADS_COOKIE", "").strip()
THREADS_COOKIE_POOL = [
    ck.strip() for ck in [
        THREADS_COOKIE,
        os.environ.get("THREADS_COOKIE_2", ""),
    ] if ck and ck.strip()
]

FB_COOKIE = os.environ.get("FB_COOKIE", "").strip()

# ================================================================
# DIREKTORI OUTPUT KHUSUS SKRIPSI / TA
# Memastikan 100% terpisah dari data project lain
# ================================================================
OUTPUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'ScrapeData')
os.makedirs(OUTPUT_DIR, exist_ok=True)

# ================================================================
# TOPIK PENELITIAN TA: ELEKTRIFIKASI KENDARAAN (FOKUS PLUS-MINUS & SENTIMEN MURNI)
# Tanpa nama brand (merek), tanpa kata harga/angka relatif.
# Fokus kuat pada kelebihan (plus), kekurangan (minus), keluhan, kepuasan,
# dan evaluasi nyata publik untuk training IndoBERT & analisis polaritas SNA.
# Regulasi Kuota:
# - Keyword Pertama per Topik : Target 10.000 data
# - Seluruh Keyword Sisanya   : Target 1.000 data
# ================================================================
TOPICS = {
    # 1. OBJEK UTAMA: ELEKTRIFIKASI KENDARAAN (Ekosistem, Transisi, Fasilitas SPKLU, Isu Lingkungan & Baterai)
    "Elektrifikasi_Kendaraan": [
        "elektrifikasi kendaraan",             # [UTAMA: Target 10.000 data]
        "kendaraan listrik",                   # Netral / Umum
        "kelebihan kendaraan listrik",         # Plus / Keunggulan
        "manfaat elektrifikasi kendaraan",     # Plus / Manfaat
        "kendaraan listrik ramah lingkungan",  # Plus / Lingkungan
        "kemudahan SPKLU",                     # Plus / Fasilitas
        "kekurangan kendaraan listrik",        # Minus / Kelemahan
        "bahaya kendaraan listrik",            # Minus / Risiko
        "masalah SPKLU",                       # Minus / Kendala Fasilitas
        "keluhan SPKLU",                       # Minus / Keluhan Konsumen
        "limbah baterai kendaraan listrik",    # Minus / Masalah Lingkungan
        "pro kontra kendaraan listrik",        # Evaluatif / Debat Publik
        "polemik kendaraan listrik",           # Evaluatif / Polemik
        "keamanan kendaraan listrik",          # Evaluatif / Keselamatan
        "evaluasi elektrifikasi kendaraan"     # Evaluatif / Kebijakan
    ],

    # 2. OBJEK UTAMA: MOBIL LISTRIK (Opini Roda 4, Plus-Minus, Baterai, Pengalaman Pakai)
    "Mobil_Listrik": [
        "mobil listrik",                       # [UTAMA: Target 10.000 data]
        "kelebihan mobil listrik",             # Plus / Keunggulan
        "keuntungan mobil listrik",            # Plus / Keuntungan
        "puas pakai mobil listrik",            # Plus / Kepuasan Nyata
        "kelebihan baterai mobil listrik",     # Plus / Performa Baterai
        "kenyamanan mobil listrik",            # Plus / Fitur & Kenyamanan
        "kekurangan mobil listrik",            # Minus / Kelemahan
        "kekurangan baterai mobil listrik",    # Minus / Isu Baterai
        "keluhan mobil listrik",               # Minus / Keluhan Konsumen
        "masalah mobil listrik",               # Minus / Problem
        "kecewa beli mobil listrik",           # Minus / Kekecewaan
        "kebakaran mobil listrik",             # Minus / Isu Keselamatan
        "kelemahan mobil listrik",             # Minus / Keterbatasan
        "kontroversi mobil listrik",           # Evaluatif / Pro-Kontra
        "pengalaman pakai mobil listrik"       # Evaluatif / Review Nyata
    ],

    # 3. OBJEK UTAMA: MOTOR LISTRIK (Opini Roda 2, Plus-Minus, Konversi, Swap Baterai)
    "Motor_Listrik": [
        "motor listrik",                       # [UTAMA: Target 10.000 data]
        "kelebihan motor listrik",             # Plus / Keunggulan
        "keuntungan motor listrik",            # Plus / Keuntungan
        "puas pakai motor listrik",            # Plus / Kepuasan Nyata
        "kelebihan baterai motor listrik",     # Plus / Performa Baterai
        "kemudahan swap baterai motor listrik",# Plus / Swap Baterai
        "kekurangan motor listrik",            # Minus / Kelemahan
        "kekurangan baterai motor listrik",    # Minus / Isu Baterai
        "keluhan motor listrik",               # Minus / Keluhan Pengguna
        "masalah motor listrik",               # Minus / Problem
        "kecewa motor listrik",                # Minus / Kekecewaan
        "kendala konversi motor listrik",      # Minus / Hambatan Konversi
        "kelemahan motor listrik",             # Minus / Keterbatasan
        "kontroversi motor listrik",           # Evaluatif / Pro-Kontra
        "pengalaman pakai motor listrik"       # Evaluatif / Review Nyata
    ]
}

# ==============================================================================
# [ARSIP / CADANGAN] TOPICS VERSI 23 KEYWORDS (DIKOMENTARI, JANGAN DIHAPUS)
# ==============================================================================
# TOPICS_V2_23KWS = {
#     "Elektrifikasi_Kendaraan": [
#         "elektrifikasi kendaraan",
#         "kendaraan listrik",
#         "polemik kendaraan listrik",
#         "pro kontra kendaraan listrik",
#         "kendaraan listrik ramah lingkungan",
#         "masalah SPKLU",
#         "keluhan SPKLU",
#         "keamanan kendaraan listrik",
#         "bahaya kendaraan listrik"
#     ],
#     "Mobil_Listrik": [
#         "mobil listrik",
#         "keluhan mobil listrik",
#         "kecewa beli mobil listrik",
#         "puas pakai mobil listrik",
#         "kontroversi mobil listrik",
#         "masalah mobil listrik",
#         "kebakaran mobil listrik"
#     ],
#     "Motor_Listrik": [
#         "motor listrik",
#         "keluhan motor listrik",
#         "kecewa motor listrik",
#         "puas pakai motor listrik",
#         "kontroversi motor listrik",
#         "masalah motor listrik",
#         "kendala konversi motor listrik"
#     ]
# }

# ==============================================================================
# [ARSIP / CADANGAN] TOPICS V1 (DIKOMENTARI, JANGAN DIHAPUS)
# ==============================================================================
# TOPICS_V1_BACKUP = {
#     "Elektrifikasi_Kendaraan": [
#         "elektrifikasi kendaraan",
#         "kendaraan listrik",
#         "polemik kendaraan listrik",
#         "kendaraan listrik ramah lingkungan",
#         "efektivitas subsidi kendaraan listrik",
#         "masalah SPKLU",
#         "keamanan baterai kendaraan listrik",
#     ],
#     "Mobil_Listrik": [
#         "mobil listrik",
#         "kontroversi mobil listrik",
#         "keluhan mobil listrik",
#         "masalah mobil listrik",
#         "kelebihan dan kelemahan mobil listrik",
#         "pengalaman pakai mobil listrik",
#         "kebakaran mobil listrik",
#     ],
#     "Motor_Listrik": [
#         "motor listrik",
#         "kontroversi motor listrik",
#         "keluhan motor listrik",
#         "masalah motor listrik",
#         "subsidi motor listrik sepi",
#         "kendala konversi motor listrik",
#         "pengalaman motor listrik",
#     ]
# }

# ==============================================================================
# [ARSIP / CADANGAN] TOPICS DETAIL DENGAN 105 KEYWORDS (DIKOMENTARI, JANGAN DIHAPUS)
# ==============================================================================
# TOPICS_DETAIL_BACKUP = {
#     "Mobil_Listrik": [
#         "mobil listrik",
#         "kendaraan listrik",
#         "electric vehicle indonesia",
#         "mobil listrik indonesia",
#         "insentif mobil listrik",
#         "subsidi mobil listrik",
#         "pajak mobil listrik",
#         "PPN DTP mobil listrik",
#         "harga mobil listrik",
#         "mobil listrik murah",
#         "Wuling Air EV",
#         "Wuling Binguo",
#         "Hyundai Ioniq",
#         "Hyundai Kona Electric",
#         "BYD Indonesia",
#         "mobil listrik BYD",
#         "Chery Omoda E5",
#         "mobil listrik cina",
#         "mobil listrik mogok",
#         "kebakaran mobil listrik",
#         "baterai mobil listrik rusak",
#         "kelemahan mobil listrik",
#         "kelebihan mobil listrik",
#         "mobil listrik banjir",
#         "mobil listrik vs bensin",
#         "mobil listrik gagal",
#         "mobil listrik berhasil",
#         "mobil listrik kontroversi",
#         "mobil listrik kritik",
#         "mobil listrik emisi",
#         "mobil listrik prabowo",
#         "mobil listrik garuda",
#         "mobil listrik maung",
#         "mobil listrik mewah",
#         "mobil listrik lcgc"
#     ],
#     "Motor_Listrik": [
#         "motor listrik",
#         "subsidi motor listrik",
#         "motor listrik subsidi",
#         "subsidi 7 juta motor listrik",
#         "motor listrik 7 juta",
#         "konversi motor listrik",
#         "bengkel konversi motor listrik",
#         "motor listrik indonesia",
#         "Gesits motor listrik",
#         "Polytron Fox R",
#         "motor listrik Alva",
#         "Alva Cervo",
#         "motor listrik Volta",
#         "motor listrik United",
#         "Honda EM1 e",
#         "motor listrik Honda",
#         "motor listrik Yamaha",
#         "motor listrik murah",
#         "motor listrik rusak",
#         "kelemahan motor listrik",
#         "kelebihan motor listrik",
#         "baterai motor listrik",
#         "motor listrik sepi peminat",
#         "subsidi motor listrik sepi",
#         "motor listrik mogok",
#         "motor listrik banjir",
#         "motor listrik vs bensin",
#         "motor listrik gagal",
#         "motor listrik berhasil",
#         "motor listrik kontroversi",
#         "motor listrik kritik",
#         "tarikan motor listrik",
#         "motor listrik ojol",
#         "ojek online motor listrik",
#         "jarak tempuh motor listrik"
#     ],
#     "Infrastruktur_Baterai": [
#         "SPKLU",
#         "baterai kendaraan listrik",
#         "SPKLU PLN",
#         "stasiun pengisian kendaraan listrik",
#         "ngecas mobil listrik",
#         "charging station mobil listrik",
#         "SPBKLU",
#         "swap baterai motor listrik",
#         "pabrik baterai mobil listrik",
#         "hilirisasi nikel baterai",
#         "baterai nikel vs LFP",
#         "limbah baterai mobil listrik",
#         "daur ulang baterai EV",
#         "tarif listrik SPKLU",
#         "antrean SPKLU",
#         "SPKLU rusak",
#         "SPKLU rest area",
#         "SPKLU mudik",
#         "kebijakan elektrifikasi kendaraan",
#         "transisi energi kendaraan listrik",
#         "kendaraan listrik emisi karbon",
#         "kendaraan listrik ramah lingkungan",
#         "kendaraan listrik PLTU batubara",
#         "kebakaran baterai listrik",
#         "SPKLU gagal",
#         "SPKLU berhasil",
#         "SPKLU kontroversi",
#         "SPKLU kritik",
#         "baterai motor listrik mahal",
#         "kapasitas baterai EV",
#         "waktu pengecasan SPKLU",
#         "fast charging SPKLU",
#         "PLN kendaraan listrik",
#         "ekosistem kendaraan listrik",
#         "subsidi konversi baterai"
#     ]
# }

# ================================================================
# REGEX MATCHER UNTUK IN-FLIGHT TOPIC REGULATION (TA ELEKTRIFIKASI)
# ================================================================

pat_mobil_core = re.compile(
    r'\b(?:mobil\s*listrik|wuling\s*(?:air\s*ev|binguo|cloud)|hyundai\s*(?:ioniq|kona)|byd(?:\s*indonesia)?|omoda\s*e5|chery\s*(?:omoda|e5)|insentif\s*mobil\s*listrik|ppn\s*dtp\s*(?:mobil|ev)|ev\s*car|electric\s*car|mobil\s*ev|molis|mobil\s*ramah\s*lingkungan)\b|'
    r'#?\w*mobillistrik\w*|#?\w*electrivehicle\w*|#?\w*wulingairev\w*|#?\w*hyundaiioniq\w*',
    re.I
)

pat_motor_core = re.compile(
    r'\b(?:motor\s*listrik|molis\b|gesits|polytron\s*fox|alva\s*(?:cervo|one)|volta|united\s*(?:e-motor|t1800)|honda\s*em1|yamaha\s*(?:e-vino|e01)|konversi\s*motor\s*(?:listrik|bensin)|subsidi\s*motor\s*listrik|motor\s*ev|electric\s*motorcycle)\b|'
    r'#?\w*motorlistrik\w*|#?\w*konversimotorlistrik\w*|#?\w*subsidimotorlistrik\w*',
    re.I
)

pat_infra_core = re.compile(
    r'\b(?:spklu|spbklu|charging\s*station|stasiun\s*pengisian\s*kendaraan\s*listrik|swap\s*baterai|baterai\s*(?:ev|kendaraan\s*listrik|lithium|lfp|nikel)|hilirisasi\s*nikel|pabrik\s*baterai|limbah\s*baterai|daur\s*ulang\s*baterai|ngecas\s*(?:mobil|motor)\s*listrik|fast\s*charging\s*ev|pengecasan\s*kendaraan\s*listrik)\b|'
    r'#?\w*spklu\w*|#?\w*spbklu\w*|#?\w*bateraiev\w*|#?\w*baterailistrik\w*',
    re.I
)

pat_general_ev = re.compile(
    r'\b(?:kendaraan\s*listrik|elektrifikasi\s*(?:kendaraan|transportasi)|electric\s*vehicle|kendaraan\s*berbasis\s*baterai|klbb|kblbb)\b|'
    r'#?\w*kendaraanlistrik\w*|#?\w*electricvehicle\w*|#?\w*kblbb\w*',
    re.I
)

def detect_topic(content):
    """
    In-flight Topic Detection untuk Tugas Akhir (Elektrifikasi Kendaraan).
    Mengembalikan 'Elektrifikasi_Kendaraan', 'Mobil_Listrik', 'Motor_Listrik',
    atau None jika di luar konteks elektrifikasi kendaraan.
    """
    if not content:
        return None
    c = str(content)
    
    is_motor = bool(pat_motor_core.search(c))
    is_mobil = bool(pat_mobil_core.search(c))
    
    # 1. Jika membahas kedua-duanya sekaligus (mobil & motor listrik), masukkan ke payung Elektrifikasi_Kendaraan
    if is_motor and is_mobil:
        return "Elektrifikasi_Kendaraan"
    # 2. Cek kecocokan motor listrik spesifik
    if is_motor:
        return "Motor_Listrik"
    # 3. Cek kecocokan mobil listrik spesifik
    if is_mobil:
        return "Mobil_Listrik"
    # 4. Cek infrastruktur (SPKLU, baterai) & elektrifikasi kendaraan umum
    if pat_infra_core.search(c) or pat_general_ev.search(c):
        return "Elektrifikasi_Kendaraan"
        
    return None

def is_relevant_topic(content):
    """Boolean check apakah konten relevan dengan Elektrifikasi Kendaraan."""
    return detect_topic(content) is not None


# ================================================================
# UTILITAS BERSAMA: URL CANONICALIZER, REALTIME ATOMIC CSV SAVER,
# & ZERO-TOUCH AUTO-COOLDOWN (TANPA BLOCKING MANUAL INPUT)
# ================================================================
import time as _time
import urllib.parse as _urlparse
import pandas as _pd

UNLIMITED = 10 ** 9
CLEAN_CTRL_CHARS_RE = re.compile(r'[\u2028\u2029\r\x0b\x0c\x85]')


def unwrap_redirect_url(raw_url: str) -> str:
    """Membuka bungkus URL redirect (Bing News apiclick, Google url, FB l.php) menjadi URL asli."""
    if not isinstance(raw_url, str):
        return ""
    u = raw_url.strip()
    if not u or u.lower() in ("nan", "none", "null"):
        return ""
    low = u.lower()
    if "bing.com/news/apiclick" in low:
        try:
            qs = _urlparse.parse_qs(_urlparse.urlparse(u).query)
            if "url" in qs and qs["url"]:
                target = _urlparse.unquote(qs["url"][0]).strip()
                if target.startswith("http"):
                    u = target
        except Exception:
            pass
    elif "google.com/url?" in low or "facebook.com/l.php?" in low:
        try:
            qs = _urlparse.parse_qs(_urlparse.urlparse(u).query)
            for k in ("url", "q", "u"):
                if k in qs and qs[k]:
                    target = _urlparse.unquote(qs[k][0]).strip()
                    if target.startswith("http"):
                        u = target
                        break
        except Exception:
            pass
    return u


def canonicalize_url_key(raw_url: str) -> str:
    """Menghasilkan kunci identitas kanonik unik per URL lintas 7 platform."""
    u = unwrap_redirect_url(raw_url)
    if not u:
        return ""
    u = re.sub(r"^http://", "https://", u, flags=re.IGNORECASE)
    u = re.sub(r"^https://(?:www\.|m\.|mobile\.|web\.)", "https://", u, flags=re.IGNORECASE)
    u = re.sub(r"^https://twitter\.com/", "https://x.com/", u, flags=re.IGNORECASE)
    try:
        p = _urlparse.urlparse(u)
        host = p.netloc.lower()
        path = re.sub(r"/+", "/", p.path).rstrip("/")
        qs = _urlparse.parse_qs(p.query, keep_blank_values=False)

        if "youtube.com" in host or "youtu.be" in host:
            if "youtu.be" in host:
                vid = path.lstrip("/").split("/")[0]
                return f"yt:{vid}" if vid else f"https://{host}{path}"
            if path == "/watch" and "v" in qs:
                return f"yt:{qs['v'][0]}"
            m = re.match(r"^/(?:shorts|embed|live)/([^/?&]+)", path)
            if m:
                return f"yt:{m.group(1)}"
            return f"https://youtube.com{path}"

        if host == "x.com" or host.endswith(".x.com"):
            m = re.search(r"/status/(\d+)", path)
            return f"tw:{m.group(1)}" if m else f"https://x.com{path.lower()}"

        if "instagram.com" in host:
            m = re.search(r"/(?:p|reel|reels|tv)/([A-Za-z0-9_-]+)", path)
            return f"ig:{m.group(1)}" if m else f"https://instagram.com{path}"

        if "threads.net" in host or "threads.com" in host:
            m = re.search(r"/post/([A-Za-z0-9_-]+)", path)
            return f"th:{m.group(1)}" if m else f"https://threads.net{path.lower()}"

        if "tiktok.com" in host:
            m = re.search(r"/(?:video|photo)/(\d+)", path)
            return f"tt:{m.group(1)}" if m else f"https://tiktok.com{path.lower()}"

        if "facebook.com" in host or "fb.watch" in host:
            keep_fb = {k: qs[k][0] for k in ("story_fbid", "id", "fbid", "v") if k in qs}
            q_str = _urlparse.urlencode(sorted(keep_fb.items()))
            return f"https://{host}{path.lower()}" + (f"?{q_str}" if q_str else "")

        drop_prefixes = ("utm_", "__cft__", "__tn__")
        drop_exact = {
            "fbclid", "gclid", "igshid", "igsh", "si", "feature", "oc", "mkt",
            "ref", "aid", "tid", "mibextid", "rdid", "share_url", "s", "t",
            "amp", "outputtype", "hl", "gl", "ceid"
        }
        clean_qs = {
            k.lower(): v[0]
            for k, v in qs.items()
            if not any(k.lower().startswith(dp) for dp in drop_prefixes)
            and k.lower() not in drop_exact
        }
        path_clean = re.sub(r"/amp/?$", "", path, flags=re.IGNORECASE)
        if "news.google.com" not in host:
            path_clean = path_clean.lower()
        q_str = _urlparse.urlencode(sorted(clean_qs.items()))
        return f"https://{host}{path_clean}" + (f"?{q_str}" if q_str else "")
    except Exception:
        return u.lower().rstrip("/")


def atomic_save_csv_df(df: _pd.DataFrame, filepath: str, encoding: str = "utf-8-sig"):
    """Menyimpan DataFrame ke CSV secara atomik via file .tmp agar 100% aman terhadap Ctrl+C."""
    os.makedirs(os.path.dirname(os.path.abspath(filepath)), exist_ok=True)
    tmp_path = f"{filepath}.tmp.{os.getpid()}"
    try:
        df.to_csv(tmp_path, index=False, encoding=encoding)
        os.replace(tmp_path, filepath)
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass


class RealtimeCsvSaver:
    """
    Penyimpan CSV real-time O(1) anti-duplikat URL & aman Ctrl+C.
    Menghindari bottleneck tulis ulang seluruh DataFrame pada setiap 1 post.
    """
    def __init__(
        self,
        filepath: str,
        records=None,
        cols_order=None,
        encoding: str = "utf-8-sig",
        batch_size: int = 8,
        flush_interval_sec: float = 12.0,
        clean_newlines: bool = True,
        label: str = "SCRAPER",
    ):
        self.filepath = filepath
        self.cols_order = list(cols_order or [])
        self.encoding = encoding
        self.batch_size = max(1, int(batch_size))
        self.flush_interval_sec = float(flush_interval_sec)
        self.clean_newlines = clean_newlines
        self.label = label

        self.records = []
        self._url_index = {}  # canon_key -> index in self.records
        self._dirty_count = 0
        self._last_flush_ts = _time.time()

        for rec in (records or []):
            self.upsert(rec, update_existing=False, auto_flush=False)
        self._dirty_count = 0

    def _clean_record(self, rec: dict) -> dict:
        out = dict(rec)
        if "url" in out and out["url"]:
            out["url"] = unwrap_redirect_url(str(out["url"]))
        if self.clean_newlines:
            for k, v in list(out.items()):
                if isinstance(v, str):
                    out[k] = CLEAN_CTRL_CHARS_RE.sub(" ", v)
        return out

    def upsert(self, item: dict, update_existing: bool = False, auto_flush: bool = True) -> bool:
        if not item:
            return False
        cleaned = self._clean_record(item)
        raw_u = str(cleaned.get("url") or "").strip()
        ckey = canonicalize_url_key(raw_u) if raw_u else ""

        if ckey and ckey in self._url_index:
            if update_existing:
                idx = self._url_index[ckey]
                old_c = str(self.records[idx].get("content") or "")
                new_c = str(cleaned.get("content") or "")
                if len(new_c) > len(old_c):
                    self.records[idx].update(cleaned)
                    self._dirty_count += 1
                    if auto_flush and (
                        self._dirty_count >= self.batch_size
                        or (_time.time() - self._last_flush_ts) >= self.flush_interval_sec
                    ):
                        self.flush(force=True)
            return False

        new_idx = len(self.records)
        self.records.append(cleaned)
        if ckey:
            self._url_index[ckey] = new_idx
        self._dirty_count += 1

        if auto_flush and (
            self._dirty_count >= self.batch_size
            or (_time.time() - self._last_flush_ts) >= self.flush_interval_sec
        ):
            tot = self.flush(force=True)
            print(f"        💾 [{self.label} AUTO-FLUSH] Tersimpan atomik ke CSV (Total: {tot:,} baris)")
        return True

    def flush(self, force: bool = False) -> int:
        if not self.records:
            return 0
        if not force and self._dirty_count == 0:
            return len(self.records)
        df_out = _pd.DataFrame(self.records)
        if self.cols_order:
            ordered = [c for c in self.cols_order if c in df_out.columns] + [
                c for c in df_out.columns if c not in self.cols_order
            ]
            df_out = df_out[ordered]
        atomic_save_csv_df(df_out, self.filepath, encoding=self.encoding)
        self._dirty_count = 0
        self._last_flush_ts = _time.time()
        sys.stdout.flush()
        return len(df_out)


def auto_cooldown_wait(total_seconds: int, reason: str = "Rate limit terdeteksi", check_recovered_fn=None, step_sec: int = 15) -> bool:
    """
    Menunggu secara otomatis dengan tampilan hitung mundur (tanpa perlu tekan Enter manual).
    Jika check_recovered_fn disediakan dan mengembalikan True lebih awal, langsung lanjut!
    """
    total_seconds = max(5, int(total_seconds))
    mins, secs = divmod(total_seconds, 60)
    print(f"\n    ⏳ [AUTO-COOLDOWN] {reason}")
    print(f"    ⏳ Menunggu otomatis {mins} menit {secs} detik sebelum refresh/retry (tanpa perlu tekan Enter)...")
    remaining = total_seconds
    while remaining > 0:
        sleep_chunk = min(step_sec, remaining)
        _time.sleep(sleep_chunk)
        remaining -= sleep_chunk
        if check_recovered_fn is not None and remaining > 0:
            try:
                if check_recovered_fn():
                    print("    ✅ [AUTO-RECOVERED] Halaman terdeteksi sudah pulih lebih cepat! Melanjutkan...")
                    return True
            except Exception:
                pass
        if remaining > 0 and (remaining % 30 == 0 or remaining <= 15):
            rm, rs = divmod(remaining, 60)
            print(f"       ... sisa waktu tunggu otomatis: {rm}m {rs:02d}s")
    print("    🔄 [AUTO-RESUME] Waktu tunggu selesai. Melanjutkan eksekusi otomatis...")
    return False


def wait_for_session_or_timeout(prompt_title: str, check_ready_fn=None, max_wait_sec: int = 120, poll_sec: int = 3) -> bool:
    """
    Pengganti input() manual saat sesi login belum aktif / ada verifikasi browser:
    - Memantau browser otomatis setiap 3 detik: begitu Anda selesai login/verifikasi di Chrome,
      script OTOMATIS lanjut sendiri tanpa perlu menekan Enter di terminal!
    - Jika sedang ditinggal (unattended), tidak akan hang selamanya (batas tunggu max_wait_sec).
    """
    if check_ready_fn is not None:
        try:
            if check_ready_fn():
                return True
        except Exception:
            pass

    if is_headless_server():
        max_wait_sec = min(max_wait_sec, 12)

    print("\n    " + "=" * 62)
    print(f"    🔔 {prompt_title}")
    print(f"    👀 Memantau jendela Chrome otomatis (maks {max_wait_sec} detik)...")
    print("    💡 Begitu beranda/halaman di Chrome siap, proses OTOMATIS lanjut sendiri tanpa tekan Enter!")
    print("    " + "=" * 62)
    try:
        sys.stdout.write("\a")
        sys.stdout.flush()
    except Exception:
        pass

    waited = 0
    while waited < max_wait_sec:
        _time.sleep(poll_sec)
        waited += poll_sec
        if check_ready_fn is not None:
            try:
                if check_ready_fn():
                    print("    ✅ [AUTO-DETECTED] Sesi browser terdeteksi aktif! Langsung melanjutkan...")
                    return True
            except Exception:
                pass
        if waited % 30 == 0 and waited < max_wait_sec:
            print(f"       ... menunggu sesi siap di Chrome ({max_wait_sec - waited}s tersisa sebelum lanjut otomatis)...")
    print("    ⏩ [TIMEOUT AUTO-CONTINUE] Batas tunggu tercapai, melanjutkan eksekusi otomatis...")
    return False


# ================================================================
# CROSS-PLATFORM LINUX SERVER (PAK IHSAN) + WINDOWS SELENIUM HELPERS
# ================================================================
def is_headless_server() -> bool:
    """True ketika berjalan di server Linux headless / Xvfb / tanpa GUI interaktif."""
    if str(os.environ.get("HEADLESS", "")).strip().lower() in ("1", "true", "yes"):
        return True
    if sys.platform != "win32":
        disp = os.environ.get("DISPLAY", "")
        if not disp or disp.startswith(":99") or os.environ.get("SNA_ROOM_HOME"):
            return True
    try:
        return not (sys.stdin and hasattr(sys.stdin, "isatty") and sys.stdin.isatty())
    except Exception:
        return True


def get_ev_profile_dir(platform_slug: str) -> str:
    """
    Direktori Chrome profile terisolasi khusus Project EV (~/rooms/ev/.ev_<slug>_profile di Linux)
    agar 100% aman berjalan berdampingan dengan KemenPU & LII di Server Pak Ihsan tanpa tabrakan.
    """
    slug = re.sub(r"[^a-z0-9_]", "", str(platform_slug or "browser").lower())
    if sys.platform != "win32":
        room_home = os.environ.get("SNA_ROOM_HOME") or os.path.join(os.path.expanduser("~"), "rooms", "ev")
        pdir = os.path.join(room_home, f".ev_{slug}_scraper_profile")
    else:
        pdir = os.path.join(os.path.expanduser("~"), f".ev_{slug}_scraper_profile")
    os.makedirs(pdir, exist_ok=True)
    return pdir


def detect_chrome_major_version():
    """Deteksi versi major Google Chrome / Chromium secara dinamis di Windows & Linux."""
    if sys.platform == "win32":
        try:
            import winreg
            for root in [winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE]:
                try:
                    key = winreg.OpenKey(root, r"Software\Google\Chrome\BLBeacon")
                    v, _ = winreg.QueryValueEx(key, "version")
                    if v and "." in v:
                        return int(str(v).split(".")[0])
                except Exception:
                    pass
        except Exception:
            pass
    else:
        import subprocess as _sp
        for bin_name in ("google-chrome", "google-chrome-stable", "chromium-browser", "chromium"):
            try:
                out = _sp.check_output([bin_name, "--version"], stderr=_sp.DEVNULL, text=True, timeout=5)
                m = re.search(r"(\d+)\.\d+\.\d+", out or "")
                if m:
                    return int(m.group(1))
            except Exception:
                pass
    return None


def clear_chrome_profile_locks(profile_dir: str):
    """Membersihkan symlink/lock Chrome yang tertinggal (terutama broken symlink di Linux)."""
    if not profile_dir:
        return
    os.makedirs(profile_dir, exist_ok=True)
    for lock_name in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
        lp = os.path.join(profile_dir, lock_name)
        if os.path.lexists(lp):
            try:
                os.unlink(lp)
            except Exception:
                pass


def apply_platform_chrome_flags(options, profile_dir: str = None):
    """Menambahkan flag wajib Linux/Ubuntu Server + Xvfb/Headless tanpa mengubah perilaku Windows."""
    if profile_dir:
        clear_chrome_profile_locks(profile_dir)
    if sys.platform != "win32":
        options.add_argument("--no-sandbox")
        options.add_argument("--disable-setuid-sandbox")
        options.add_argument("--disable-dev-shm-usage")
        options.add_argument("--disable-gpu")
        options.add_argument("--disable-software-rasterizer")
        options.add_argument("--disable-extensions")
        options.add_argument("--disable-sync")
        options.add_argument("--mute-audio")
        options.add_argument("--renderer-process-limit=2")
        options.add_argument("--js-flags=--max-old-space-size=768")
        options.add_argument("--window-size=1366,900")
        options.add_argument("--no-first-run")
        options.add_argument("--no-default-browser-check")
        if not os.environ.get("DISPLAY") or str(os.environ.get("HEADLESS", "")).strip() == "1":
            options.add_argument("--headless=new")
    return options


def inject_cookie_header(driver, cookie_header: str, domain: str) -> int:
    """Menyuntikkan raw Cookie header ('k1=v1; k2=v2') ke domain aktif di Selenium."""
    if not driver or not cookie_header or not isinstance(cookie_header, str):
        return 0
    added = 0
    for part in cookie_header.split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        k, v = part.split("=", 1)
        k, v = k.strip(), v.strip()
        if not k or not v:
            continue
        try:
            driver.add_cookie({
                "name": k,
                "value": v,
                "domain": domain,
                "path": "/",
            })
            added += 1
        except Exception:
            pass
    return added


def get_room_lock_dir() -> str:
    """Direktori lock lintas-ruangan bersama (kompatibel dengan ~/rooms/_locks di Server Pak Ihsan)."""
    import tempfile
    env_dir = (os.environ.get("SNA_ROOM_LOCK_DIR") or "").strip()
    if env_dir:
        os.makedirs(env_dir, exist_ok=True)
        return env_dir
    if os.name != "nt":
        shared_locks = os.path.join(os.path.expanduser("~"), "rooms", "_locks")
        try:
            os.makedirs(shared_locks, exist_ok=True)
            return shared_locks
        except Exception:
            pass
    return tempfile.gettempdir()


@_ctxmgr
def chrome_startup_lock(wait_sec: int = 120):
    """Cross-process file lock agar peluncuran Chrome paralel lintas project tidak tabrakan."""
    lock_file = os.path.join(get_room_lock_dir(), "uc_driver_startup_global.lock")
    fh = open(lock_file, "a+")
    t0 = _time.time()
    locked = False
    try:
        while _time.time() - t0 < wait_sec:
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
                break
            except (OSError, IOError):
                _time.sleep(1.5)
        yield
    finally:
        if locked:
            try:
                if os.name == "nt":
                    import msvcrt
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            except Exception:
                pass
        fh.close()
