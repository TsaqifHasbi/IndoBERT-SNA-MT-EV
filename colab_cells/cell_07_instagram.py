# ============================================================
# CELL 7: SCRAPING INSTAGRAM (SELENIUM UNDETECTED)
# - Multi-hashtag per keyword untuk volume lebih banyak
# - Deduplikasi URL global (tidak scrape post yang sama 2x)
# - Konversi waktu ke WIB
# - Tracking hashtag yang sudah dikunjungi
# ============================================================
import time
import os
import re
import subprocess
import random
from datetime import datetime, timezone, timedelta

try:
    # pyrefly: ignore [missing-import]
    import undetected_chromedriver as uc
    # pyrefly: ignore [missing-import]
    from selenium.webdriver.common.by import By
    # pyrefly: ignore [missing-import]
    from selenium.webdriver.support.ui import WebDriverWait
    # pyrefly: ignore [missing-import]
    from selenium.webdriver.support import expected_conditions as EC
    # pyrefly: ignore [missing-import]
    from selenium.webdriver.common.action_chains import ActionChains
except ImportError:
    pass

try:
    from cell_02_config import (
        detect_topic,
        is_relevant_topic,
        IG_COOKIE,
        IG_COOKIE_POOL,
        IG_ACCOUNTS_EV,
        OUTPUT_DIR,
        UNLIMITED,
        canonicalize_url_key,
        auto_cooldown_wait,
        wait_for_session_or_timeout,
        get_ev_profile_dir,
        detect_chrome_major_version,
        apply_platform_chrome_flags,
        inject_cookie_header,
        chrome_startup_lock,
    )
except ImportError:
    detect_topic = None
    is_relevant_topic = None
    IG_COOKIE = None
    IG_COOKIE_POOL = []
    IG_ACCOUNTS_EV = []
    OUTPUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'ScrapeData')
    UNLIMITED = 10 ** 9
    canonicalize_url_key = lambda u: str(u or '').strip().rstrip('/')
    def auto_cooldown_wait(sec, reason="", **kw): time.sleep(sec); return False
    def wait_for_session_or_timeout(msg, **kw): time.sleep(15); return False
    def get_ev_profile_dir(s): return os.path.join(os.path.expanduser("~"), f".ev_{s}_scraper_profile")
    def detect_chrome_major_version(): return None
    def apply_platform_chrome_flags(o, p=None): return o
    def inject_cookie_header(d, c, dom): return 0
    from contextlib import nullcontext as chrome_startup_lock

IG_DRIVER = None
_IG_POOL_IDX = 0

# Path untuk Chrome profile persisten khusus EV (terisolasi penuh dari KemenPU & LII)
IG_PROFILE_DIR = get_ev_profile_dir("ig")
IG_URL_QUEUE_PATH = os.path.join(OUTPUT_DIR, ".ig_pending_urls.json")
IG_LIVE_SESSIONS_PATH = os.path.join(OUTPUT_DIR, ".ig_live_sessions.json")

# WIB timezone (UTC+7)
WIB = timezone(timedelta(hours=7))

# ---- Global tracking ----
_VISITED_HASHTAGS = set()   # Hashtag yang sudah pernah dibuka
_SEEN_URLS = set()          # URL / canonical key post yang sudah pernah di-scrape

_IG_SHORTCODE_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
_IG_EPOCH_MS = 1314220021721


def _decode_shortcode_dt_wib(url_post):
    """Mendekode waktu upload WIB langsung dari shortcode URL Instagram (/p/<code>/ atau /reel/<code>/)."""
    try:
        m = re.search(r'instagram\.com/(?:p|reel|reels|tv)/([A-Za-z0-9_-]+)', str(url_post))
        if not m:
            return None
        sc = m.group(1)
        if not sc or len(sc) > 15:
            return None
        media_id = 0
        for ch in sc:
            idx = _IG_SHORTCODE_ALPHABET.find(ch)
            if idx < 0:
                return None
            media_id = (media_id << 6) + idx
        ts_sec = ((media_id >> 23) + _IG_EPOCH_MS) / 1000.0
        if ts_sec < 1262304000 or ts_sec > 2524608000:
            return None
        return datetime.fromtimestamp(ts_sec, tz=timezone.utc).astimezone(WIB)
    except Exception:
        return None


def _is_shortcode_in_ta_range(url_post, buffer_days=7):
    """Pre-filter cepat rentang tanggal TA (1 Jan 2024 - 30 Sep 2026) di Tahap 1 berbasis shortcode URL."""
    dt_wib = _decode_shortcode_dt_wib(url_post)
    if dt_wib is None:
        return True
    try:
        from datetime import date as _date
        since_s = (os.environ.get('SCRAPE_SINCE') or '2024-01-01')[:10]
        until_s = (os.environ.get('SCRAPE_UNTIL') or '2026-09-30')[:10]
        s_date = _date.fromisoformat(since_s) - timedelta(days=buffer_days)
        u_date = _date.fromisoformat(until_s) + timedelta(days=2)
        return s_date <= dt_wib.date() <= u_date
    except Exception:
        return True


def _sort_urls_newest_first(urls):
    """Urutkan daftar URL Instagram dari terbaru ke terlama berdasarkan timestamp shortcode."""
    def _key(u):
        dt = _decode_shortcode_dt_wib(u)
        return dt.timestamp() if dt is not None else 0.0
    return sorted(urls, key=_key, reverse=True)


def load_ig_url_queue():
    """Memuat antrean URL Tahap 1 (.ig_pending_urls.json) dari disk."""
    if os.path.exists(IG_URL_QUEUE_PATH):
        try:
            import json as _json
            with open(IG_URL_QUEUE_PATH, "r", encoding="utf-8") as f:
                data = _json.load(f)
                if isinstance(data, dict):
                    return data
        except Exception:
            pass
    return {}


def save_ig_url_queue(queue_dict):
    """Menyimpan antrean URL Tahap 1 ke disk secara atomik agar 100% aman terhadap Ctrl+C."""
    try:
        import json as _json
        os.makedirs(os.path.dirname(os.path.abspath(IG_URL_QUEUE_PATH)), exist_ok=True)
        tmp_p = f"{IG_URL_QUEUE_PATH}.tmp.{os.getpid()}"
        with open(tmp_p, "w", encoding="utf-8") as f:
            _json.dump(queue_dict, f, ensure_ascii=False, indent=2)
        os.replace(tmp_p, IG_URL_QUEUE_PATH)
    except Exception:
        pass


def reset_ig_url_queue():
    """Menghapus antrean URL tersimpan (saat flag --fresh / --reset)."""
    if os.path.exists(IG_URL_QUEUE_PATH):
        try:
            os.remove(IG_URL_QUEUE_PATH)
        except Exception:
            pass


def _is_url_seen(url_post):
    if not url_post:
        return True
    if url_post in _SEEN_URLS:
        return True
    ck = canonicalize_url_key(url_post)
    return bool(ck and ck in _SEEN_URLS)


def _mark_url_seen(url_post):
    if url_post:
        _SEEN_URLS.add(url_post)
        ck = canonicalize_url_key(url_post)
        if ck:
            _SEEN_URLS.add(ck)


def reset_tracking():
    """Reset tracking (untuk awal run baru tanpa resume)."""
    global _VISITED_HASHTAGS, _SEEN_URLS
    _VISITED_HASHTAGS = set()
    _SEEN_URLS = set()


def load_seen_urls(urls):
    """Load URL yang sudah ada dari CSV sebelumnya (untuk resume)."""
    global _SEEN_URLS
    if isinstance(urls, str):
        if os.path.exists(urls):
            try:
                import pandas as pd
                df_u = pd.read_csv(urls, usecols=['url'])
                urls = set(df_u['url'].dropna().unique())
            except Exception:
                urls = {urls}
        else:
            urls = {urls}
    for u in (urls or []):
        _mark_url_seen(u)
    print(f"    [DEDUP] {len(_SEEN_URLS)} kunci URL Instagram sudah diketahui, akan di-skip.")


# ---- Helpers ----

def _to_wib(date_str):
    """Convert ISO datetime string ke format WIB."""
    if not date_str:
        return ""
    try:
        dt = datetime.fromisoformat(date_str.replace('Z', '+00:00'))
        dt_wib = dt.astimezone(WIB)
        return dt_wib.strftime('%Y-%m-%d %H:%M:%S') + ' WIB'
    except Exception:
        return date_str


def _keyword_to_hashtags(keyword):
    """
    Convert keyword riset ke daftar hashtag Instagram yang SPESIFIK dan relevan.
    Hanya menghasilkan hashtag yang benar-benar berkaitan dengan keyword tersebut,
    bukan menabrakkan semua hashtag umum ke setiap keyword.
    """
    global _VISITED_HASHTAGS
    import sys

    kw_lower = keyword.lower().strip()
    clean_tag = re.sub(r'[^a-zA-Z0-9]', '', kw_lower)

    candidates = []
    if clean_tag and len(clean_tag) >= 4:
        candidates.append(clean_tag)

    is_ta_mode = (os.environ.get('PROJECT_MODE') == 'ELEKTRIFIKASI' 
                  or any(arg in sys.argv for arg in ['--ta', '--elektrifikasi']))

    if is_ta_mode:
        # Pemetaan spesifik per konteks keyword (Targeted & Presisi)
        if 'spklu' in kw_lower:
            candidates.extend(['spklu', 'plnspklu', 'spkluindonesia'])
        elif 'motor' in kw_lower:
            candidates.extend(['motorlistrik', 'motorlistrikindonesia', 'motorlistrikmurah'])
            if 'baterai' in kw_lower or 'swap' in kw_lower:
                candidates.extend(['swapbateraimotor', 'bateraimotorlistrik'])
            if 'konversi' in kw_lower:
                candidates.extend(['konversimotorlistrik', 'motorkonversi'])
        elif 'mobil' in kw_lower:
            candidates.extend(['mobillistrik', 'mobillistrikindonesia', 'evindonesia'])
            if 'baterai' in kw_lower:
                candidates.extend(['bateraimobillistrik', 'baterailistrik'])
            if 'kebakaran' in kw_lower:
                candidates.extend(['kebakaranmobillistrik'])
        elif 'baterai' in kw_lower:
            candidates.extend(['baterailistrik', 'bateraimobillistrik', 'swapbaterai'])
        elif 'elektrifikasi' in kw_lower or 'kendaraan listrik' in kw_lower:
            candidates.extend(['kendaraanlistrik', 'elektrifikasikendaraan', 'evindonesia'])
    else:
        # Mode Kemen PU
        PU_HASHTAG_MAP = {
            'menteri': ['menteripu', 'menteripekerjaanumum', 'dodyhanggodo', 'menpu', 'menteridody'],
            'dody': ['dodyhanggodo', 'menteripu', 'menpu'],
            'infrastruktur': ['infrastruktur', 'kemenpu', 'pekerjaanumum', 'sigapmembangunnegeri'],
            'jalan': ['binamarga', 'jalantol', 'kemenpu', 'pekerjaanumum', 'jalanrusak'],
            'bendungan': ['sumberdayaair', 'sda', 'bendungan', 'kemenpu'],
            'banjir': ['sda', 'bbws', 'kemenpu', 'banjir'],
            'irigasi': ['sda', 'irigasi', 'kemenpu'],
            'cipta karya': ['ciptakarya', 'kemenpu'],
            'bina marga': ['binamarga', 'kemenpu'],
            'wamen': ['wamenpu', 'dianakusumastuti', 'kemenpu'],
        }
        for pattern, tags in PU_HASHTAG_MAP.items():
            if pattern in kw_lower:
                candidates.extend(tags)
        candidates.extend(['kemenpu', 'kemenpuri', 'pekerjaanumum', 'menteripu'])

    # Deduplikasi kandidat hashtag
    seen = set()
    result = []
    for tag in candidates:
        if tag and tag not in seen:
            seen.add(tag)
            result.append(tag)

    return result

def _get_chrome_major_version():
    """Deteksi versi major Chrome secara dinamis di Windows & Linux."""
    return detect_chrome_major_version()


def _load_cached_ig_sessions() -> dict:
    if os.path.exists(IG_LIVE_SESSIONS_PATH):
        try:
            import json as _json
            with open(IG_LIVE_SESSIONS_PATH, "r", encoding="utf-8") as f:
                d = _json.load(f)
                return d if isinstance(d, dict) else {}
        except Exception:
            pass
    return {}


def _save_cached_ig_session(uid_or_user: str, cookie_str: str):
    try:
        import json as _json
        data = _load_cached_ig_sessions()
        data[str(uid_or_user)] = cookie_str
        os.makedirs(os.path.dirname(os.path.abspath(IG_LIVE_SESSIONS_PATH)), exist_ok=True)
        tmp_p = f"{IG_LIVE_SESSIONS_PATH}.tmp.{os.getpid()}"
        with open(tmp_p, "w", encoding="utf-8") as f:
            _json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp_p, IG_LIVE_SESSIONS_PATH)
    except Exception:
        pass


def _is_ig_session_authenticated() -> bool:
    """Memastikan Chrome benar-benar sedang dalam sesi LOGIN Instagram aktif (bukan guest page)."""
    global IG_DRIVER
    if IG_DRIVER is None:
        return False
    try:
        cks = IG_DRIVER.get_cookies() or []
        has_sid = any(c.get("name") == "sessionid" and str(c.get("value") or "").strip() for c in cks)
        if not has_sid:
            return False
        cur = (IG_DRIVER.current_url or "").lower()
        if any(bad in cur for bad in ("/accounts/login", "/challenge", "/two_factor", "/suspended")):
            return False
        # Pastikan tidak ada form login utama di halaman
        has_login_input = bool(IG_DRIVER.execute_script("return !!document.querySelector('input[name=\"username\"]');"))
        return not has_login_input
    except Exception:
        return False


def _get_account_meta_for_index(idx: int) -> dict:
    pool = [c for c in (IG_COOKIE_POOL or []) if c]
    if not pool:
        return {}
    ck = pool[idx % len(pool)]
    m_uid = re.search(r"ds_user_id=(\d+)", ck) or re.search(r"sessionid=(\d+)", ck)
    uid = m_uid.group(1) if m_uid else ""
    for acc in (IG_ACCOUNTS_EV or []):
        if uid and str(acc.get("sessionid", "")).startswith(uid + ":"):
            return dict(acc, uid=uid)
    if idx < len(IG_ACCOUNTS_EV or []):
        return dict(IG_ACCOUNTS_EV[idx], uid=uid)
    return {"uid": uid}


def _auto_login_ig_with_credentials(idx: int) -> bool:
    """
    Jika sessionid sub-akun kedaluwarsa (misal karena ter-logout waktu ganti akun di Incognito),
    login otomatis menggunakan username + password spesifik sub-akun dan simpan sessionid barunya!
    """
    global IG_DRIVER
    if IG_DRIVER is None:
        return False
    meta = _get_account_meta_for_index(idx)
    uname = (meta.get("username") or "").strip()
    pwd = (meta.get("password") or "").strip()
    if not uname or not pwd:
        return False

    print(f"    🔑 [IG AUTO-LOGIN] Mencoba perbarui sesi otomatis untuk @{uname}...")
    try:
        # pyrefly: ignore [missing-import]
        from selenium.webdriver.common.keys import Keys
        # Hapus cookie sesi LAMA terlebih dahulu SEBELUM buka /accounts/login/ agar tidak muncul layar "Continue as @scrapeev_"
        try:
            IG_DRIVER.get("https://www.instagram.com/")
            time.sleep(1.5)
            for ck_n in ("sessionid", "ds_user_id", "rur", "shbid", "shbts"):
                try:
                    IG_DRIVER.delete_cookie(ck_n)
                except Exception:
                    pass
        except Exception:
            pass

        IG_DRIVER.get("https://www.instagram.com/accounts/login/")
        time.sleep(4.0)

        # Tutup banner cookie atau klik "Switch accounts / Use another profile" jika muncul layar Meta Unified Login
        try:
            IG_DRIVER.execute_script("""
                const els = document.querySelectorAll('button, div[role="button"], a, span');
                for (const b of els) {
                    const t = (b.innerText || '').trim().toLowerCase();
                    if (t === 'allow all cookies' || t.includes('allow all') || t.includes('izinkan semua')) { b.click(); }
                    if (t === 'switch accounts' || t === 'ganti akun' || t === 'use another profile' || t === 'gunakan profil lain') { b.click(); }
                }
            """)
            time.sleep(1.5)
        except Exception:
            pass

        u_sel = 'input[name="username"], input[name="email"], input[autocomplete="username"], input[type="text"]'
        p_sel = 'input[name="password"], input[name="pass"], input[type="password"]'
        u_inputs, p_inputs = [], []
        for _wait_i in range(4):
            u_inputs = [el for el in IG_DRIVER.find_elements(By.CSS_SELECTOR, u_sel) if el.is_displayed()]
            p_inputs = [el for el in IG_DRIVER.find_elements(By.CSS_SELECTOR, p_sel) if el.is_displayed()]
            if u_inputs and p_inputs:
                break
            time.sleep(1.5)

        if not u_inputs or not p_inputs:
            print(f"    ⚠️ [IG AUTO-LOGIN FORM] Input form tidak ditemukan di {IG_DRIVER.current_url} (title={IG_DRIVER.title!r}).")
            return False

        u_inputs[0].click()
        u_inputs[0].clear()
        for ch in uname:
            u_inputs[0].send_keys(ch)
            time.sleep(random.uniform(0.03, 0.07))
        time.sleep(0.4)
        p_inputs[0].click()
        p_inputs[0].clear()
        for ch in pwd:
            p_inputs[0].send_keys(ch)
            time.sleep(random.uniform(0.03, 0.07))
        time.sleep(0.5)
        try:
            clicked_sub = IG_DRIVER.execute_script("""
                const btns = document.querySelectorAll('button[type="submit"], button, div[role="button"]');
                for (const b of btns) {
                    const t = (b.innerText || '').trim().toLowerCase();
                    if (t === 'log in' || t === 'masuk' || b.getAttribute('type') === 'submit') {
                        b.click();
                        return true;
                    }
                }
                return false;
            """)
            if not clicked_sub:
                p_inputs[0].send_keys(Keys.RETURN)
        except Exception:
            p_inputs[0].send_keys(Keys.RETURN)
        time.sleep(7.0)

        if _is_ig_session_authenticated():
            cks = IG_DRIVER.get_cookies() or []
            sid_val = next((c.get("value") for c in cks if c.get("name") == "sessionid"), "")
            csrf_val = next((c.get("value") for c in cks if c.get("name") == "csrftoken"), "")
            uid_val = next((c.get("value") for c in cks if c.get("name") == "ds_user_id"), "") or sid_val.split("%3A")[0].split(":")[0]
            if sid_val:
                fresh_ck = f"csrftoken={csrf_val}; ds_user_id={uid_val}; sessionid={sid_val}"
                if idx < len(IG_COOKIE_POOL):
                    IG_COOKIE_POOL[idx] = fresh_ck
                _save_cached_ig_session(uname, fresh_ck)
                if uid_val:
                    _save_cached_ig_session(uid_val, fresh_ck)
                print(f"    ✅ [IG AUTO-LOGIN SUKSES] @{uname} (uid={uid_val}) aktif & sessionid baru tersimpan!")
                return True
        print(f"    ⚠️ [IG AUTO-LOGIN SKIP] @{uname} meminta verifikasi tambahan ({IG_DRIVER.current_url}), lanjut ke akun lain.")
        return False
    except Exception as e_al:
        print(f"    [WARN] Auto-login @{uname} gagal: {e_al}")
        return False


def _get_active_ig_cookie() -> str:
    pool = [c for c in (IG_COOKIE_POOL or []) if c] or ([IG_COOKIE] if IG_COOKIE else [])
    if not pool:
        return ""
    idx = _IG_POOL_IDX % len(pool)
    meta = _get_account_meta_for_index(idx)
    cached = _load_cached_ig_sessions()
    if meta.get("username") and cached.get(meta["username"]):
        return cached[meta["username"]]
    if meta.get("uid") and cached.get(meta["uid"]):
        return cached[meta["uid"]]
    return pool[idx]


def _switch_to_ig_pool_index(target_idx: int, reason_label: str = "Switch", allow_auto_login: bool = True) -> bool:
    """Mengaktifkan akun IG pada indeks tertentu; jika cookie mati, otomatis coba login username+password."""
    global _IG_POOL_IDX, IG_DRIVER
    pool = [c for c in (IG_COOKIE_POOL or []) if c]
    if not pool or IG_DRIVER is None:
        return False
    _IG_POOL_IDX = target_idx % len(pool)
    meta = _get_account_meta_for_index(_IG_POOL_IDX)
    uname_lbl = f"@{meta['username']}" if meta.get("username") else f"slot-{_IG_POOL_IDX + 1}"
    uid_lbl = meta.get("uid") or f"slot-{_IG_POOL_IDX + 1}"
    next_ck = _get_active_ig_cookie()
    print(f"    🔄 [IG ROTATION - {reason_label}] Mengaktifkan Akun IG #{_IG_POOL_IDX + 1}/{len(pool)} ({uname_lbl} | uid={uid_lbl})...")
    try:
        IG_DRIVER.get("https://www.instagram.com/")
        time.sleep(1.8)
        for ck_n in ("sessionid", "ds_user_id", "rur", "shbid", "shbts"):
            try:
                IG_DRIVER.delete_cookie(ck_n)
            except Exception:
                pass
        inject_cookie_header(IG_DRIVER, next_ck, ".instagram.com")
        IG_DRIVER.get("https://www.instagram.com/")
        time.sleep(2.8)
        if _is_ig_session_authenticated():
            print(f"    ✅ [IG ROTATION OK] Akun IG #{_IG_POOL_IDX + 1}/{len(pool)} ({uname_lbl}) siap digunakan!")
            return True
        if allow_auto_login and _auto_login_ig_with_credentials(_IG_POOL_IDX):
            return True
        print(f"    ⚠️ [IG ROTATION WARN] Akun IG #{_IG_POOL_IDX + 1} ({uname_lbl}) belum bisa login ({IG_DRIVER.current_url}).")
        return False
    except Exception as e_rot:
        print(f"    [WARN] Gagal mengaktifkan akun #{_IG_POOL_IDX + 1}: {e_rot}")
        return False


def _rotate_to_next_verified_account(reason_label: str, max_attempts: int = None) -> tuple:
    """
    Mencari akun berikutnya di pool yang BENAR-BENAR berhasil login (_is_ig_session_authenticated() == True).
    Tidak pernah membiarkan scraper jalan dalam kondisi logged-out (0 karakter)!
    Mengembalikan (found_ok: bool, steps_consumed: int).
    """
    pool = [c for c in (IG_COOKIE_POOL or []) if c]
    if len(pool) <= 1 or IG_DRIVER is None:
        return False, 0
    limit = max_attempts if max_attempts is not None else (len(pool) - 1)
    used = 0
    while used < limit:
        used += 1
        nxt = (_IG_POOL_IDX + 1) % len(pool)
        if _switch_to_ig_pool_index(nxt, reason_label=f"{reason_label} [{used}/{limit}]"):
            return True, used
    return False, used


def _rotate_ig_cookie_in_browser(reason_label: str = "Rate-Limit/Delay") -> bool:
    ok, _ = _rotate_to_next_verified_account(reason_label)
    return ok


def _build_chrome_options():
    """Membuat instance ChromeOptions baru dengan dukungan penuh Windows & Linux Server."""
    options = uc.ChromeOptions()
    options.add_argument('--disable-popup-blocking')
    options.add_argument('--disable-notifications')
    options.add_argument('--lang=id-ID,id,en-US,en')
    options.add_argument('--disable-background-timer-throttling')
    options.add_argument('--disable-backgrounding-occluded-windows')
    options.add_argument('--disable-renderer-backgrounding')
    options.add_argument('--disable-features=CalculateNativeWinOcclusion,IntensiveWakeUpThrottling,ThrottleDisplayNoneAndDisplayInlineCSS')
    options.add_argument(f'--user-data-dir={IG_PROFILE_DIR}')
    apply_platform_chrome_flags(options, IG_PROFILE_DIR)
    return options


def _init_driver():
    """Buat driver baru dengan profile persisten EV & auto-sync IG_COOKIE terbaru."""
    global IG_DRIVER
    from urllib.parse import unquote as _unquote
    if IG_DRIVER is not None:
        try:
            IG_DRIVER.quit()
        except Exception:
            pass
        IG_DRIVER = None

    prof_base = os.path.basename(IG_PROFILE_DIR)
    try:
        import psutil
        for p in psutil.process_iter(['name', 'cmdline']):
            if p.info['name'] and 'chrome' in p.info['name'].lower():
                if prof_base in ' '.join(p.info['cmdline'] or []):
                    p.kill()
    except Exception:
        pass

    import socket
    socket.setdefaulttimeout(30)

    major_v = _get_chrome_major_version()
    driver_started = False

    with chrome_startup_lock():
        if major_v:
            try:
                IG_DRIVER = uc.Chrome(options=_build_chrome_options(), version_main=major_v)
                driver_started = True
            except Exception:
                time.sleep(1)

        if not driver_started:
            try:
                IG_DRIVER = uc.Chrome(options=_build_chrome_options())
                driver_started = True
            except Exception:
                time.sleep(1)

        if not driver_started and major_v:
            for fallback_v in [major_v - 1, major_v - 2]:
                try:
                    IG_DRIVER = uc.Chrome(options=_build_chrome_options(), version_main=fallback_v)
                    driver_started = True
                    break
                except Exception:
                    pass

    if not driver_started or IG_DRIVER is None:
        raise RuntimeError("Gagal membuka Chrome Selenium untuk Instagram.")

    IG_DRIVER.get("https://www.instagram.com/")
    time.sleep(4)
    active_ck = _get_active_ig_cookie()
    cookies = IG_DRIVER.get_cookies() or []
    cur_sess = next((c.get('value') for c in cookies if c.get('name') == 'sessionid'), '')
    m_sess = re.search(r'(?:^|;\s*)sessionid=([^;]+)', active_ck or '')
    target_sess = m_sess.group(1).strip() if m_sess else ''
    is_logged_in = bool(cur_sess) and (not target_sess or _unquote(cur_sess) == _unquote(target_sess))

    if not is_logged_in and active_ck:
        print(f"    [INFO] Menginjeksikan IG_COOKIE EV (Pool total: {len(IG_COOKIE_POOL or [active_ck])} akun)...")
        try:
            for ck_n in ("sessionid", "ds_user_id", "rur", "shbid", "shbts"):
                try:
                    IG_DRIVER.delete_cookie(ck_n)
                except Exception:
                    pass
            n_ck = inject_cookie_header(IG_DRIVER, active_ck, ".instagram.com")
            if n_ck > 0:
                IG_DRIVER.get("https://www.instagram.com/")
                time.sleep(3)
            cookies = IG_DRIVER.get_cookies() or []
            is_logged_in = any(c.get('name') == 'sessionid' for c in cookies)
            current_url = IG_DRIVER.current_url or ""
            if is_logged_in and "/challenge" not in current_url and "/accounts/login" not in current_url:
                print("    [OK] Injeksi cookie berhasil! Berhasil login otomatis ke Instagram EV.")
            elif len(IG_COOKIE_POOL or []) > 1:
                is_logged_in = _rotate_ig_cookie_in_browser("Init Fallback")
        except Exception as e_cook:
            print(f"    [WARN] Injeksi cookie gagal: {e_cook}")

    def _check_ig_logged_in():
        try:
            cks = IG_DRIVER.get_cookies()
            cur = (IG_DRIVER.current_url or "").lower()
            return any(c.get('name') == 'sessionid' for c in cks) and "/challenge" not in cur and "/accounts/login" not in cur
        except Exception:
            return False

    current_url = (IG_DRIVER.current_url or "").lower()
    if not is_logged_in or "/challenge" in current_url or "/accounts/login" in current_url:
        wait_for_session_or_timeout(
            "SILAKAN LOGIN INSTAGRAM DI CHROME (Otomatis lanjut begitu Beranda IG aktif)",
            check_ready_fn=_check_ig_logged_in,
            max_wait_sec=180,
            poll_sec=3,
        )
    else:
        print("    [OK] Sesi login Instagram tersimpan! Otomatis masuk tanpa login ulang.")

    return IG_DRIVER


def _search_urls_via_google(keyword, max_urls=5000):
    """
    Cari URL Instagram via Google site search.
    Menemukan postingan yang menyebut keyword di CAPTION, bukan cuma hashtag.
    Google mengindex Instagram jauh lebih baik dari DuckDuckGo.
    """
    global _SEEN_URLS
    # pyrefly: ignore [missing-import]
    from googlesearch import search

    found_urls = []
    found_set = set()

    # Variasi query untuk hasil lebih banyak (filter tanggal 1 Jan 2024 s.d. 30 Sep 2026)
    since_env = os.environ.get('SCRAPE_SINCE') or '2024-01-01'
    until_env = os.environ.get('SCRAPE_UNTIL') or '2026-10-01'
    if until_env == '2026-09-30':
        until_env = '2026-10-01'
    date_filter = f" after:{since_env} before:{until_env}"

    queries = [
        f'site:instagram.com/p/ "{keyword}"{date_filter}',
        f'site:instagram.com/reel/ "{keyword}"{date_filter}',
        f'site:instagram.com "{keyword}" instagram{date_filter}',
        f'site:instagram.com/p/ {keyword} after:2024-01-01 before:2025-01-01',
        f'site:instagram.com/p/ {keyword} after:2025-01-01 before:2026-01-01',
        f'site:instagram.com/p/ {keyword} after:2026-01-01 before:2026-10-01',
        f'site:instagram.com/reel/ {keyword}{date_filter}',
    ]

    for query in queries:
        if len(found_urls) >= max_urls:
            break

        print(f"      [GOOGLE] Mencari: {query}")
        try:
            results = search(query, num_results=min(250, max_urls - len(found_urls)), lang="id")
            for link in results:
                # Filter hanya URL post/reel Instagram
                if ('instagram.com/p/' in link or 'instagram.com/reel/' in link):
                    clean_url = link.split('?')[0]
                    if not clean_url.endswith('/'):
                        clean_url += '/'
                    if clean_url not in found_set and clean_url not in _SEEN_URLS:
                        found_urls.append(clean_url)
                        found_set.add(clean_url)

            print(f"      [GOOGLE] +{len(found_urls)} URL ditemukan sejauh ini")
        except Exception as e:
            print(f"      [GOOGLE WARN] Error pada query '{query}': {e}")

        # Jeda antar query agar tidak diblokir Google
        time.sleep(random.uniform(2.5, 4.5))

    print(f"      [GOOGLE] Total {len(found_urls)} URL unik dari Google")
    return found_urls


def collect_instagram_urls_only(keyword, max_results=UNLIMITED, use_keyword_search=True, use_hashtag=True, use_google=True, force_rescan=False):
    """
    TAHAP 1 MURNI: Mengumpulkan SELURUH URL postingan/reel Instagram unik tanpa batasan jumlah
    untuk 1 keyword (lengkap dengan pre-filter tanggal 1 Jan 2024 - 30 Sep 2026 dari shortcode URL)
    dan menyimpannya secara atomik ke .ig_pending_urls.json.
    """
    global IG_DRIVER, _VISITED_HASHTAGS, _SEEN_URLS
    import urllib.parse

    if IG_DRIVER is None:
        print("    [!] Membuka Chrome untuk Instagram pertama kali...")
        _init_driver()

    q_all = load_ig_url_queue()
    q_entry = q_all.get(keyword, {}) if isinstance(q_all.get(keyword), dict) else {}
    cached_urls = [u for u in q_entry.get("urls", []) if u and not _is_url_seen(u) and _is_shortcode_in_ta_range(u)]
    phase1_was_done = bool(q_entry.get("phase1_done", False))

    if phase1_was_done and not force_rescan:
        if len(cached_urls) != len(q_entry.get("urls", [])):
            q_all[keyword] = {"phase1_done": True, "urls": cached_urls}
            save_ig_url_queue(q_all)
        print(f"    📂 [SKIP DISCOVERY] '{keyword}' sudah selesai Tahap 1 ({len(cached_urls):,} URL menunggu di .ig_pending_urls.json).")
        return cached_urls

    all_post_urls = list(cached_urls)
    all_urls_set = {canonicalize_url_key(u) or u for u in all_post_urls}

    def _flush_queue(done_flag=False):
        cur_q = load_ig_url_queue()
        sorted_u = _sort_urls_newest_first([u for u in all_post_urls if u and not _is_url_seen(u)])
        if max_results and max_results < UNLIMITED:
            sorted_u = sorted_u[:max_results]
        cur_q[keyword] = {
            "phase1_done": bool(done_flag),
            "urls": sorted_u,
        }
        save_ig_url_queue(cur_q)
        return sorted_u

    def _scroll_page_feed(target_url, label, max_stale=10, max_scroll_rounds=3000, target_max=max_results):
        nonlocal all_post_urls, all_urls_set
        print(f"      [{label}] Membuka {target_url} (Infinite Scroll Tanpa Batasan)...")

        try:
            IG_DRIVER.get(target_url)
            time.sleep(3.5)

            cur_u = (IG_DRIVER.current_url or "").lower()
            body_text = IG_DRIVER.execute_script("return (document.body && document.body.innerText) || ''") or ""
            body_lower = body_text.lower()

            if "error 429" in body_lower or "too many requests" in body_lower or "please wait a few minutes" in body_lower:
                auto_cooldown_wait(300, reason=f"Instagram HTTP 429 saat membuka '{label}'")
                IG_DRIVER.get(target_url)
                time.sleep(4)
                cur_u = (IG_DRIVER.current_url or "").lower()
                body_lower = (IG_DRIVER.execute_script("return (document.body && document.body.innerText) || ''") or "").lower()

            if "/accounts/login" in cur_u or "/challenge" in cur_u:
                wait_for_session_or_timeout(
                    f"Instagram meminta login pada {label}",
                    check_ready_fn=lambda: "/accounts/login" not in (IG_DRIVER.current_url or "").lower() and "/challenge" not in (IG_DRIVER.current_url or "").lower(),
                    max_wait_sec=150,
                )
                IG_DRIVER.get(target_url)
                time.sleep(3.5)
                body_lower = (IG_DRIVER.execute_script("return (document.body && document.body.innerText) || ''") or "").lower()

            if any(x in body_lower for x in [
                "tidak tersedia", "isn't available", "sorry, this page",
                "no results", "we couldn't find anything", "belum ada postingan",
                "no posts yet", "halaman ini tidak tersedia"
            ]):
                print(f"      [!] {label}: Tidak ada hasil / postingan kosong. Skip.")
                return 0

            scroll_attempts = 0
            old_only_rounds = 0
            prev_total = len(all_post_urls)
            rounds = 0
            seen_in_this_page = set()

            while scroll_attempts < max_stale and rounds < max_scroll_rounds and len(all_post_urls) < target_max:
                rounds += 1
                try:
                    post_hrefs = IG_DRIVER.execute_script("""
                        return Array.from(document.querySelectorAll("a[href*='/p/'], a[href*='/reel/']"))
                            .map(a => a.href || a.getAttribute('href') || '');
                    """) or []
                except Exception:
                    post_hrefs = []

                count_before = len(all_post_urls)
                page_before = len(seen_in_this_page)
                skipped_old = 0

                for href in post_hrefs:
                    if len(all_post_urls) >= target_max:
                        break
                    try:
                        if href and '/c/' not in href:
                            if href.startswith('/'):
                                href = 'https://www.instagram.com' + href
                            clean_href = href.split('?')[0]
                            if not clean_href.endswith('/'):
                                clean_href += '/'
                            ck = canonicalize_url_key(clean_href) or clean_href
                            is_new_on_page = ck not in seen_in_this_page
                            seen_in_this_page.add(ck)
                            if _is_url_seen(clean_href) or ck in all_urls_set:
                                continue
                            if not _is_shortcode_in_ta_range(clean_href, buffer_days=7):
                                if is_new_on_page:
                                    skipped_old += 1
                                continue
                            all_post_urls.append(clean_href)
                            all_urls_set.add(ck)
                    except Exception:
                        pass

                new_urls = len(all_post_urls) - count_before
                page_new = len(seen_in_this_page) - page_before

                if new_urls > 0:
                    scroll_attempts = 0
                    old_only_rounds = 0
                    _flush_queue(done_flag=False)
                    print(f"      - {label} [Scroll {rounds}]: +{new_urls} URL baru (Total antrean '{keyword}': {len(all_post_urls):,})...")
                elif skipped_old > 0 and "Hashtag" in label:
                    old_only_rounds += 1
                    if old_only_rounds >= 25:
                        print(f"      [STOP OLD] {label}: 25x scroll berturut-turut sudah lebih tua dari 1 Jan 2024. Stop hashtag ini.")
                        break
                    scroll_attempts = 0
                elif page_new > 0:
                    scroll_attempts = 0
                    print(f"      - {label} [Scroll {rounds}]: melewati {page_new} URL yang sudah terdaftar (lanjut scroll)...")
                else:
                    scroll_attempts += 1

                if len(all_post_urls) >= target_max:
                    break

                try:
                    IG_DRIVER.execute_script("""
                        window.scrollBy(0, 3000);
                        window.dispatchEvent(new Event('scroll'));
                        const els = document.querySelectorAll("a[href*='/p/'], a[href*='/reel/']");
                        if (els.length > 0) {
                            els[els.length - 1].scrollIntoView({behavior: 'instant', block: 'end'});
                        }
                    """)
                except Exception:
                    pass

                time.sleep(random.uniform(1.8, 3.0))

            new_total = len(all_post_urls) - prev_total
            print(f"      [{label}] Selesai. +{new_total:,} URL baru dikumpulkan.")
            return new_total
        except KeyboardInterrupt:
            _flush_queue(done_flag=False)
            raise
        except Exception as e:
            print(f"      [WARN] Error pada {label}: {e}")
            _flush_queue(done_flag=False)
            return 0

    if use_keyword_search and len(all_post_urls) < max_results:
        print(f"    [TAHAP 1A] Explore Keyword Search Instagram ('{keyword}')...")
        encoded_kw = urllib.parse.quote(keyword)
        ig_search_url = f"https://www.instagram.com/explore/search/keyword/?q={encoded_kw}"
        _scroll_page_feed(ig_search_url, f"Keyword Search '{keyword}'", max_stale=10, max_scroll_rounds=3000, target_max=max_results)

    if use_hashtag and len(all_post_urls) < max_results:
        print(f"    [TAHAP 1B] Hashtag Crawl spesifik untuk '{keyword}'...")
        hashtags = _keyword_to_hashtags(keyword)
        if hashtags:
            print(f"    - Daftar Hashtag: {['#' + h for h in hashtags]}")
            for hashtag in hashtags:
                if len(all_post_urls) >= max_results:
                    break
                if hashtag in _VISITED_HASHTAGS:
                    print(f"      [SKIP HASHTAG] #{hashtag} sudah di-crawl di sesi ini.")
                    continue
                _VISITED_HASHTAGS.add(hashtag)
                tag_url = f"https://www.instagram.com/explore/tags/{hashtag}/"
                _scroll_page_feed(tag_url, f"Hashtag #{hashtag}", max_stale=10, max_scroll_rounds=3000, target_max=max_results)

    if use_google and len(all_post_urls) < max_results:
        print(f"    [TAHAP 1C] Pencarian URL via Google site:instagram.com ('{keyword}')...")
        google_urls = _search_urls_via_google(keyword, max_urls=min(2000, max_results))
        added_g = 0
        for url in google_urls:
            clean_u = url.split('?')[0]
            if not clean_u.endswith('/'):
                clean_u += '/'
            ck = canonicalize_url_key(clean_u) or clean_u
            if ck not in all_urls_set and not _is_url_seen(clean_u) and _is_shortcode_in_ta_range(clean_u, buffer_days=7):
                all_post_urls.append(clean_u)
                all_urls_set.add(ck)
                added_g += 1
        print(f"    [GOOGLE] +{added_g:,} URL dalam rentang TA ditambahkan (Total antrean '{keyword}': {len(all_post_urls):,}).")

    final_urls = _flush_queue(done_flag=True)
    print(f"    ✅ [TAHAP 1 SELESAI] '{keyword}': {len(final_urls):,} URL unik tersimpan di .ig_pending_urls.json.")
    return final_urls


def extract_instagram_urls_from_queue(keyword, max_results=UNLIMITED, on_item_scraped=None):
    """
    TAHAP 2 MURNI: Membuka satu per satu URL yang sudah dikumpulkan di .ig_pending_urls.json
    untuk keyword terkait, mengekstrak full caption + likes + comments + tanggal WIB,
    dan mengosongkan URL yang sudah beres dari antrean secara real-time.
    """
    global IG_DRIVER, _SEEN_URLS

    q_all = load_ig_url_queue()
    q_entry = q_all.get(keyword, {}) if isinstance(q_all.get(keyword), dict) else {}
    pending_list = [u for u in q_entry.get("urls", []) if u and not _is_url_seen(u)]
    if max_results and max_results < UNLIMITED:
        pending_list = pending_list[:max_results]

    if not pending_list:
        if keyword in q_all:
            q_all.pop(keyword, None)
            save_ig_url_queue(q_all)
        print(f"    [INFO] Tidak ada antrean URL tertunda untuk keyword '{keyword}'.")
        return []

    if IG_DRIVER is None:
        print("    [!] Membuka Chrome untuk ekstraksi detail Instagram...")
        _init_driver()

    def _pop_processed_from_queue(processed_url):
        cur_q = load_ig_url_queue()
        if keyword in cur_q and isinstance(cur_q[keyword], dict):
            rem = [u for u in cur_q[keyword].get("urls", []) if u != processed_url and not _is_url_seen(u)]
            if rem:
                cur_q[keyword]["urls"] = rem
            else:
                cur_q.pop(keyword, None)
            save_ig_url_queue(cur_q)

    all_post_urls = list(pending_list)
    print(f"    [TAHAP 2] Mulai ekstraksi detail untuk {len(all_post_urls):,} URL dari keyword '{keyword}'...")
    results = []
    main_window = IG_DRIVER.current_window_handle
    consecutive_failures = 0
    _ig_429_step = 0
    _tried_accounts_in_cycle = 0
    _pool_size = max(1, len([c for c in (IG_COOKIE_POOL or []) if c]))

    def _wait_until_primary_account_recovers(test_url: str, trigger_reason: str):
        """
        Ketika 1 putaran penuh (ke-12 akun) semuanya sedang kena delay/ban sementara:
        Kembali ke Akun Pertama (#1 / andalan) dan tunggu + cek berkala SAMPAI Akun #1 benar-benar pulih,
        lalu lanjutkan lagi siklus rotasi normal ke 11 akun lainnya.
        """
        nonlocal _tried_accounts_in_cycle, _ig_429_step, consecutive_failures
        print(f"\n    🛡️ [SIKLUS PENUH {_pool_size} AKUN] {trigger_reason}")
        print("    🛡️ Kembali ke Akun Pertama (#1) dan menunggu sampai Akun #1 benar-benar bisa scrape lagi...")
        _switch_to_ig_pool_index(0, reason_label="Kembali ke Akun #1 Utama")
        wait_round = 0
        while True:
            wait_secs = [180, 300, 480, 600][min(wait_round, 3)]
            wait_round += 1

            def _probe_primary_ready():
                try:
                    # Probe ke halaman profil resmi @instagram (BUKAN test_url yang bisa jadi post terhapus!)
                    IG_DRIVER.get("https://www.instagram.com/instagram/")
                    time.sleep(3.5)
                    cu = (IG_DRIVER.current_url or "").lower()
                    pt = (IG_DRIVER.title or "").lower()
                    bt = (IG_DRIVER.execute_script("return (document.body && document.body.innerText) || ''") or "").lower()
                    blocked = (
                        "/accounts/login" in cu
                        or "/challenge" in cu
                        or "login • instagram" in pt
                        or any(k in bt or k in pt for k in (
                            "http error 429", "error 429", "too many requests",
                            "please wait a few minutes", "we limit how often",
                            "kami membatasi seberapa sering", "try again later", "coba lagi nanti",
                        ))
                        or (("this page isn't working" in bt or "this page isn’t working" in bt) and ("429" in bt or "http error" in bt))
                    )
                    return _is_ig_session_authenticated() and (not blocked)
                except Exception:
                    return False

            auto_cooldown_wait(
                wait_secs,
                reason=f"Menunggu Akun #1 Utama pulih dari delay IG (Siklus tunggu ke-{wait_round})",
            )
            _switch_to_ig_pool_index(0, reason_label="Cek Pemulihan Akun #1")
            if _probe_primary_ready():
                print("    🎉 [AKUN #1 PULIH!] Akun Pertama sudah bisa scrape lagi — lanjut eksekusi & siap rotasi ke 11 akun lainnya!")
                _tried_accounts_in_cycle = 0
                _ig_429_step = 0
                consecutive_failures = 0
                try:
                    IG_DRIVER.get("https://www.instagram.com/")
                    time.sleep(1.5)
                except Exception:
                    pass
                return
            print("    ⏳ Akun #1 masih kena delay dari Instagram — lanjut menunggu sampai Akun #1 benar-benar siap...")

    post_idx = 0
    total_posts = len(all_post_urls)
    retry_map = {}

    while post_idx < total_posts and len(results) < max_results:
        url_post = all_post_urls[post_idx]
        display_idx = post_idx + 1
        print(f"      [{display_idx}/{total_posts}] Ekstraksi: {url_post}")

        if _is_url_seen(url_post):
            print("        [SKIP] URL sudah pernah diproses sebelumnya.")
            _pop_processed_from_queue(url_post)
            post_idx += 1
            continue

        try:
            # 1. Buka tab baru
            IG_DRIVER.execute_script(f"window.open('{url_post}', '_blank');")
            time.sleep(1)

            # 2. Pindah ke Tab Baru
            if len(IG_DRIVER.window_handles) > 1:
                IG_DRIVER.switch_to.window(IG_DRIVER.window_handles[-1])
            else:
                print("      [WARN] Tab baru gagal terbuka. Lewati.")
                _mark_url_seen(url_post)
                _pop_processed_from_queue(url_post)
                post_idx += 1
                continue

            # 3. Tunggu halaman loading
            try:
                WebDriverWait(IG_DRIVER, 15).until(
                    lambda d: d.execute_script("return document.readyState") == "complete"
                )
            except Exception:
                pass

            time.sleep(random.uniform(1.2, 2.4))

            page_title = IG_DRIVER.title or ""
            page_url = IG_DRIVER.current_url or ""
            body_text = IG_DRIVER.execute_script(
                "return (document.body && document.body.innerText) || ''"
            ) or ""

            body_lower = body_text.lower()
            title_lower = page_title.lower()

            # A. Deteksi POST MATI / DIHAPUS / PRIVAT terlebih dahulu (agar post terhapus yang menampilkan "Something went wrong" TIDAK dianggap ban akun!)
            is_dead_post = any(x in body_lower for x in (
                "sorry, this page isn't available",
                "sorry, this page isn’t available",
                "halaman ini tidak tersedia",
                "page not found",
                "tautan yang anda ikuti mungkin rusak",
                "post isn't available",
                "content isn't available",
                "there's an issue and the page could not be loaded",
                "there’s an issue and the page could not be loaded",
                "ada masalah dan halaman tidak dapat dimuat",
            ))

            # B. Deteksi MURNI HTTP 429 / Rate Limit Akun atau IP
            is_429 = (not is_dead_post) and (
                any(k in body_lower or k in title_lower for k in (
                    "http error 429",
                    "error 429",
                    "too many requests",
                    "please wait a few minutes",
                    "we limit how often",
                    "kami membatasi seberapa sering",
                    "try again later",
                    "coba lagi nanti",
                ))
                or (("this page isn't working" in body_lower or "this page isn’t working" in body_lower) and ("429" in body_lower or "http error" in body_lower or "err_http_response_code_failure" in body_lower))
            )
            is_login_req = ("/accounts/login" in page_url.lower() or "/challenge" in page_url.lower() or "login • instagram" in title_lower)

            # Jika muncul banner generik "something went wrong" tanpa 429: coba 1x reload, bila tetap gagal padahal sesi login aktif -> post rusak/dihapus (skip URL ini)
            if (not is_dead_post) and (not is_429) and (not is_login_req) and any(g in body_lower for g in ("something went wrong", "terjadi masalah", "couldn't load", "this page isn't working", "this page isn’t working")):
                retry_map[url_post] = retry_map.get(url_post, 0) + 1
                try:
                    if len(IG_DRIVER.window_handles) > 1:
                        IG_DRIVER.close()
                    IG_DRIVER.switch_to.window(main_window)
                except Exception:
                    pass
                if retry_map[url_post] <= 1:
                    print(f"      [RETRY GENERIC] Halaman post gagal dimuat pada [{display_idx}/{total_posts}], mencoba 1x lagi...")
                    time.sleep(2.0)
                    continue
                is_dead_post = True

            if is_dead_post:
                print(f"      [404 DEAD] Postingan sudah dihapus / privat / rusak di IG. Melewati [{display_idx}/{total_posts}].")
                _mark_url_seen(url_post)
                _pop_processed_from_queue(url_post)
                try:
                    if len(IG_DRIVER.window_handles) > 1:
                        IG_DRIVER.close()
                    IG_DRIVER.switch_to.window(main_window)
                except Exception:
                    pass
                time.sleep(random.uniform(0.5, 1.0))
                post_idx += 1
                continue

            if is_429 or is_login_req:
                try:
                    if len(IG_DRIVER.window_handles) > 1:
                        IG_DRIVER.close()
                    IG_DRIVER.switch_to.window(main_window)
                except Exception:
                    pass

                if _pool_size > 1:
                    rem_slots = max(0, _pool_size - 1 - _tried_accounts_in_cycle)
                    if rem_slots > 0:
                        ok_rot, steps_used = _rotate_to_next_verified_account("Delay/Ban -> Oper Akun", max_attempts=rem_slots)
                        _tried_accounts_in_cycle += steps_used
                        if ok_rot:
                            retry_map[url_post] = 0
                            consecutive_failures = 0
                            time.sleep(random.uniform(1.2, 2.2))
                            continue
                    # Sudah muter penuh seluruh pool dan balik ke Akun #1 tapi masih kena delay -> tunggu sampai Akun #1 (@scrapeev_) pulih!
                    _wait_until_primary_account_recovers(
                        url_post,
                        f"Seluruh {_pool_size} akun sudah digilir dan masih kena delay pada Post [{display_idx}/{total_posts}]",
                    )
                    retry_map[url_post] = retry_map.get(url_post, 0) + 1
                    if retry_map[url_post] >= 2:
                        print(f"      [SKIP BROKEN URL] Akun #1 sehat tapi URL [{display_idx}/{total_posts}] tetap menolak dibuka -> lewati URL bermasalah ini.")
                        _mark_url_seen(url_post)
                        _pop_processed_from_queue(url_post)
                        post_idx += 1
                    continue

                if is_429:
                    cd_secs = [180, 360, 600][min(_ig_429_step, 2)]
                    _ig_429_step += 1
                    auto_cooldown_wait(
                        cd_secs,
                        reason=f"Instagram HTTP 429 pada Post [{display_idx}/{total_posts}] (Post ini TIDAK di-skip)",
                    )
                else:
                    active_ck = _get_active_ig_cookie()
                    if active_ck:
                        try:
                            IG_DRIVER.get("https://www.instagram.com/")
                            time.sleep(2)
                            inject_cookie_header(IG_DRIVER, active_ck, ".instagram.com")
                            IG_DRIVER.get("https://www.instagram.com/")
                            time.sleep(3)
                        except Exception:
                            pass
                    wait_for_session_or_timeout(
                        f"Instagram meminta login/challenge pada Post [{display_idx}/{total_posts}]",
                        check_ready_fn=lambda: "/accounts/login" not in (IG_DRIVER.current_url or "").lower() and "/challenge" not in (IG_DRIVER.current_url or "").lower(),
                        max_wait_sec=150,
                    )
                try:
                    IG_DRIVER.refresh()
                    time.sleep(4)
                except Exception:
                    pass
                retry_map[url_post] = 0
                consecutive_failures = 0
                continue  # Ulangi URL yang sama tanpa kehilangan post!

            # 5. Ekstrak data — JavaScript MULTI-SOURCE & AUTO-EXPAND
            js_extract = """
            return (function() {
                let data = {
                    handle: '',
                    content: '',
                    date: '',
                    likes: 0,
                    comments: 0,
                    views: 0,
                    is_video: false,
                    is_truncated: false,
                    source: ''
                };

                // A. KLIK TOMBOL 'MORE' / 'SELENGKAPNYA' / 'SEE MORE' SEBELUM BACA DOM
                try {
                    let expandCandidates = document.querySelectorAll(
                        'article span[role="button"], article div[role="button"], article button, ' +
                        'main span[role="button"], main div[role="button"], main button, ' +
                        'span[role="button"], div[role="button"], button, span'
                    );
                    expandCandidates.forEach(el => {
                        if (el.tagName === 'A' || el.closest('a')) return;
                        let t = (el.innerText || '').trim().toLowerCase();
                        let isMore = /^(?:…|\\.\\.\\.)?\\s*(more|selengkapnya|see more|lihat selengkapnya)\\s*$/i.test(t) ||
                                     t.endsWith('more') || t.endsWith('selengkapnya');
                        if (isMore) {
                            try {
                                ['pointerdown', 'mousedown', 'mouseup', 'click'].forEach(evt => {
                                    el.dispatchEvent(new MouseEvent(evt, { bubbles: true, cancelable: true, view: window }));
                                });
                                el.click();
                            } catch(e) {}
                        }
                    });
                } catch(e) {}

                // B. HANDLE (Username)
                let handleSelectors = [
                    'header a[href*="/"] span',
                    'header a[role="link"]',
                    'header a',
                    'h2 a',
                    'article header a',
                    'a[href*="/"] > span > span',
                    'article a[href*="/"]'
                ];
                for (let sel of handleSelectors) {
                    let el = document.querySelector(sel);
                    if (el) {
                        let txt = el.innerText.trim();
                        if (txt && txt.length < 40 && !txt.includes(' ') && !txt.includes('\\n')) {
                            data.handle = txt;
                            break;
                        }
                    }
                }
                if (!data.handle) {
                    let ogUrl = document.querySelector('meta[property="og:url"]');
                    if (ogUrl) {
                        let match = ogUrl.content.match(/instagram\\.com\\/([^/]+)/);
                        if (match && match[1] !== 'p' && match[1] !== 'reel') {
                            data.handle = match[1];
                        }
                    }
                }
                if (!data.handle) {
                    let title = document.title || '';
                    let titleMatch = title.match(/^(.+?)\\s+on Instagram/i) || title.match(/^(.+?)\\s+di Instagram/i) || title.match(/^(.+?)\\s*\\(@/);
                    if (titleMatch) {
                        data.handle = titleMatch[1].trim();
                    }
                }

                // C. AMBIL CAPTION LENGKAP DARI BERBAGAI SUMBER
                let candidates = [];

                // 1. Sumber Schema.org JSON-LD (SANGAT LENGKAP & TIDAK PERNAH DI-TRUNCATE OLEH META)
                try {
                    let jsonLdScripts = document.querySelectorAll('script[type="application/ld+json"]');
                    jsonLdScripts.forEach(s => {
                        try {
                            let j = JSON.parse(s.innerText || '{}');
                            let body = j.articleBody || j.caption || j.description || j.text;
                            if (body && typeof body === 'string' && body.trim().length > 10) {
                                candidates.push({ text: body.trim(), source: 'json-ld' });
                            }
                        } catch(e) {}
                    });
                } catch(e) {}

                // 2. Sumber Script Inline (GraphQL / React Store)
                try {
                    let scripts = document.querySelectorAll('script');
                    for (let s of scripts) {
                        let txt = s.innerText || '';
                        if (txt.includes('"caption"') && (txt.includes('"text"') || txt.includes('edge_media_to_caption'))) {
                            let m = txt.match(/"caption"\\s*:\\s*\\{\\s*"text"\\s*:\\s*"((?:[^"\\\\]|\\\\.)*)"/);
                            if (m && m[1]) {
                                try {
                                    let decoded = JSON.parse('"' + m[1] + '"');
                                    if (decoded && decoded.length > 10) {
                                        candidates.push({ text: decoded.trim(), source: 'graphql-script' });
                                    }
                                } catch(e) {}
                            }
                        }
                    }
                } catch(e) {}

                // 3. Sumber DOM yang sudah di-expand (h1, div._a9zs, span._ap3a)
                let h1El = document.querySelector('h1');
                if (h1El) {
                    let h1Text = h1El.innerText.trim();
                    if (data.handle && h1Text.startsWith(data.handle)) {
                        h1Text = h1Text.substring(data.handle.length).trim();
                    }
                    if (h1Text.length > 10) {
                        candidates.push({ text: h1Text, source: 'dom-h1' });
                    }
                }

                let a9zs = document.querySelectorAll('div._a9zs, div[class*="_a9zs"]');
                a9zs.forEach(el => {
                    let txt = el.innerText.trim();
                    if (txt.length > 10) {
                        candidates.push({ text: txt, source: 'dom-a9zs' });
                    }
                });

                let ap3a = document.querySelectorAll('span._ap3a');
                ap3a.forEach(el => {
                    let txt = el.innerText.trim();
                    if (txt.length > 15 && !txt.includes('likes') && !txt.includes('suka') && !txt.includes('Follow')) {
                        candidates.push({ text: txt, source: 'dom-span-ap3a' });
                    }
                });

                // 4. Sumber Meta Tag (Fallback)
                let metaDesc = document.querySelector('meta[name="description"]');
                if (metaDesc) {
                    let desc = metaDesc.getAttribute('content') || '';
                    let colonIdx = desc.indexOf(': ');
                    if (colonIdx > -1 && colonIdx < desc.length - 5) {
                        candidates.push({ text: desc.substring(colonIdx + 2).replace(/"/g, '').trim(), source: 'meta-description' });
                    }
                }

                // Pembersihan teks kandidat
                let cleanText = function(t) {
                    if (!t) return '';
                    t = t.replace(/\\s*(?:…|\\.\\.\\.)?\\s*(?:more|selengkapnya|lihat selengkapnya)\\s*$/i, '');
                    return t.trim();
                };

                candidates = candidates.map(c => ({
                    text: cleanText(c.text),
                    source: c.source
                })).filter(c => c.text.length > 5);

                // Urutkan berdasarkan panjang karakter menurun (ambil caption terpanjang)
                candidates.sort((a, b) => b.text.length - a.text.length);

                if (candidates.length > 0) {
                    data.content = candidates[0].text;
                    data.source = candidates[0].source;
                }

                // Cek apakah caption masih terindikasi terpotong
                if (data.content) {
                    let endsDots = /(?:…|\\.\\.\\.)$/.test(data.content);
                    let hasMoreWord = /\\b(more|selengkapnya)\\b/i.test(data.content.slice(-30));
                    data.is_truncated = endsDots || hasMoreWord;
                }

                // D. DATE (MULTI-SOURCE: time[datetime], JSON-LD, GraphQL scripts, Meta tags)
                let timeEl = document.querySelector('time[datetime]');
                if (timeEl) {
                    data.date = timeEl.getAttribute('datetime');
                }
                if (!data.date) {
                    try {
                        let ldScripts = document.querySelectorAll('script[type="application/ld+json"]');
                        for (let s of ldScripts) {
                            let j = JSON.parse(s.innerText || '{}');
                            let d = j.uploadDate || j.dateCreated || j.datePublished;
                            if (d) { data.date = d; break; }
                        }
                    } catch(e) {}
                }
                if (!data.date) {
                    try {
                        let scripts = document.querySelectorAll('script');
                        for (let s of scripts) {
                            let txt = s.innerText || '';
                            let m = txt.match(/"taken_at_timestamp"\\s*:\\s*(\\d+)/) || txt.match(/"taken_at"\\s*:\\s*(\\d+)/);
                            if (m && m[1]) {
                                data.date = parseInt(m[1]);
                                break;
                            }
                        }
                    } catch(e) {}
                }
                if (!data.date) {
                    let mPub = document.querySelector('meta[property="article:published_time"]');
                    if (mPub) data.date = mPub.getAttribute('content') || '';
                }

                // E. ENGAGEMENT (MULTI-SOURCE: JSON-LD + GRAPHQL + META + DOM + REELS)
                function parseCount(str) {
                    if (!str) return 0;
                    let s = str.toLowerCase().replace(/,/g, '.').replace(/\\s+/g, '');
                    let m = s.match(/([\\d.]+)([kmrbjtribuja]*)/);
                    if (!m) return 0;
                    let val = parseFloat(m[1]);
                    if (isNaN(val)) return 0;
                    let unit = m[2];
                    if (unit.includes('k') || unit.includes('rb') || unit.includes('ribu')) val *= 1000;
                    else if (unit.includes('m') || unit.includes('jt') || unit.includes('juta')) val *= 1000000;
                    return Math.round(val);
                }

                // 1. JSON-LD interactionStatistic
                try {
                    let ldScripts = document.querySelectorAll('script[type="application/ld+json"]');
                    ldScripts.forEach(s => {
                        try {
                            let j = JSON.parse(s.innerText || '{}');
                            if (j.interactionStatistic) {
                                let stats = Array.isArray(j.interactionStatistic) ? j.interactionStatistic : [j.interactionStatistic];
                                stats.forEach(st => {
                                    let iType = (st.interactionType || '').toLowerCase();
                                    let cnt = parseInt(st.userInteractionCount || 0);
                                    if (cnt > 0) {
                                        if (iType.includes('like')) data.likes = Math.max(data.likes, cnt);
                                        if (iType.includes('comment')) data.comments = Math.max(data.comments, cnt);
                                    }
                                });
                            }
                        } catch(e) {}
                    });
                } catch(e) {}

                // 2. Inline GraphQL / Script Tags
                try {
                    let scs = document.querySelectorAll('script');
                    for (let s of scs) {
                        let txt = s.innerText || '';
                        if (txt.includes('edge_media_preview_like') || txt.includes('like_count')) {
                            let mLike = txt.match(/"edge_media_preview_like"\\s*:\\s*\\{\\s*"count"\\s*:\\s*(\\d+)/) ||
                                        txt.match(/"like_count"\\s*:\\s*(\\d+)/) ||
                                        txt.match(/"edge_liked_by"\\s*:\\s*\\{\\s*"count"\\s*:\\s*(\\d+)/);
                            if (mLike && parseInt(mLike[1]) > 0) {
                                data.likes = Math.max(data.likes, parseInt(mLike[1]));
                            }
                            let mComm = txt.match(/"edge_media_to_comment"\\s*:\\s*\\{\\s*"count"\\s*:\\s*(\\d+)/) ||
                                        txt.match(/"comment_count"\\s*:\\s*(\\d+)/);
                            if (mComm && parseInt(mComm[1]) > 0) {
                                data.comments = Math.max(data.comments, parseInt(mComm[1]));
                            }
                        }
                    }
                } catch(e) {}

                // 3. Meta Description (OpenGraph / Google)
                let metaDesc2 = document.querySelector('meta[name="description"], meta[property="og:description"]');
                if (metaDesc2) {
                    let descText = metaDesc2.getAttribute('content') || '';
                    let likeMatch = descText.match(/([\\d,.\\u00a0]+)\\s*(likes|suka|Likes)/i);
                    if (likeMatch) {
                        let parsed = parseInt(likeMatch[1].replace(/[,.\\u00a0]/g, ''));
                        if (parsed > 0) data.likes = Math.max(data.likes, parsed);
                    }
                    
                    let commentMatch = descText.match(/([\\d,.\\u00a0]+)\\s*(comments|komentar|Comments)/i);
                    if (commentMatch) {
                        let parsed = parseInt(commentMatch[1].replace(/[,.\\u00a0]/g, ''));
                        if (parsed > 0) data.comments = Math.max(data.comments, parsed);
                    }
                    
                    let viewMatch = descText.match(/([\\d,.\\u00a0]+)\\s*(plays|views|tayangan|kali diputar|Plays|Views)/i);
                    if (viewMatch) {
                        let parsed = parseInt(viewMatch[1].replace(/[,.\\u00a0]/g, ''));
                        if (parsed > 0) data.views = Math.max(data.views, parsed);
                    }
                }

                // 4. Link a[href*="/liked_by/"]
                if (data.likes === 0) {
                    let likedByLinks = document.querySelectorAll('a[href*="/liked_by/"], a[href*="/liked_by"]');
                    for (let lk of likedByLinks) {
                        let parsed = parseCount(lk.innerText || '');
                        if (parsed > 0) {
                            data.likes = parsed;
                            break;
                        }
                    }
                }

                // 5. Section Spans ("Disukai oleh ... dan X lainnya" atau "X suka")
                if (data.likes === 0) {
                    let sectionSpans = Array.from(document.querySelectorAll('section span, section a span, section div span, button span'));
                    for (let s of sectionSpans) {
                        let t = (s.innerText || '').toLowerCase().trim();
                        if (t.includes('suka') || t.includes('like') || t.includes('lainnya') || t.includes('others')) {
                            let m = t.match(/([\\d.,]+)\\s*(?:lainnya|others|suka|likes|orang)/i) || t.match(/(?:dan|and)\\s*([\\d.,]+)/i);
                            if (m) {
                                let parsed = parseCount(m[1]);
                                if (parsed > 0) {
                                    data.likes = parsed;
                                    break;
                                }
                            }
                        }
                    }
                }

                // 6. Reels Heart Button Sibling / Parent
                if (data.likes === 0) {
                    let heartSvgs = document.querySelectorAll('svg[aria-label*="Like"], svg[aria-label*="Suka"], svg[aria-label*="like"], svg[aria-label*="suka"]');
                    for (let hSvg of heartSvgs) {
                        let parentBtn = hSvg.closest('button') || hSvg.closest('div[role="button"]');
                        if (parentBtn) {
                            let parsed = parseCount(parentBtn.innerText || '');
                            if (parsed > 0) {
                                data.likes = parsed;
                                break;
                            }
                        }
                    }
                }

                if (document.querySelector('video')) {
                    data.is_video = true;
                }

                return data;
            })();
            """

            extracted = IG_DRIVER.execute_script(js_extract)

            # ============================================================
            # CROSSCHECK VERIFIKASI CAPTION: BUKA ULANG JIKA MASIH TERPOTONG
            # ============================================================
            curr_content = extracted.get('content', '') if extracted else ''
            is_trunc = extracted.get('is_truncated', False) if extracted else False

            if is_trunc or curr_content.endswith('...') or curr_content.endswith('…') or len(curr_content) < 50:
                print(f"        [CROSSCHECK TRIGGERED] Caption terindikasi belum lengkap ({len(curr_content)} char). Memverifikasi & re-expanding...")
                try:
                    # 1. Scroll dan coba klik ulang tombol 'more' / 'selengkapnya'
                    IG_DRIVER.execute_script("window.scrollBy(0, 300);")
                    time.sleep(0.4)
                    
                    more_btns = IG_DRIVER.find_elements(By.XPATH, "//*[text()='more' or text()='selengkapnya' or text()='See more' or text()='Lihat selengkapnya' or contains(text(), '... more') or contains(text(), '... selengkapnya')]")
                    for btn in more_btns:
                        try:
                            if btn.is_displayed():
                                try:
                                    ActionChains(IG_DRIVER).move_to_element(btn).click().perform()
                                except Exception:
                                    pass
                                try:
                                    IG_DRIVER.execute_script("arguments[0].click();", btn)
                                except Exception:
                                    pass
                                time.sleep(0.3)
                        except Exception:
                            pass

                    # Ekstrak ulang via JS setelah re-click
                    re_extracted = IG_DRIVER.execute_script(js_extract)
                    if re_extracted and len(re_extracted.get('content', '')) > len(curr_content):
                        print(f"        [CROSSCHECK OK] Caption berhasil diperluas via re-click: {len(curr_content)} -> {len(re_extracted.get('content'))} karakter!")
                        extracted = re_extracted
                        curr_content = extracted.get('content', '')
                except Exception as ex:
                    pass

                # 2. Jika MASIH terpotong atau kosong, muat ulang (reload) halaman secara langsung
                if curr_content.endswith('...') or curr_content.endswith('…') or len(curr_content) < 50:
                    print(f"        [CROSSCHECK DEEP] Memuat ulang post URL secara langsung untuk memastikan semua teks ter-render...")
                    try:
                        IG_DRIVER.get(url_post)
                        time.sleep(3.5)
                        deep_extracted = IG_DRIVER.execute_script(js_extract)
                        if deep_extracted and len(deep_extracted.get('content', '')) > len(curr_content):
                            print(f"        [CROSSCHECK OK] Caption berhasil diperluas via re-fetch: {len(curr_content)} -> {len(deep_extracted.get('content'))} karakter!")
                            extracted = deep_extracted
                    except Exception as ex:
                        print(f"        [CROSSCHECK WARN] Re-fetch gagal: {ex}")

            # Debug print
            print(f"        [DEBUG] Source: {extracted.get('source')} | handle='{extracted.get('handle')}' | likes={extracted.get('likes')} | views={extracted.get('views')} | date={extracted.get('date')}")
            print(f"        [DEBUG] Caption Length: {len(extracted.get('content', ''))} karakter")

            raw_caption = str(extracted.get('content', '')).strip()

            # 1. Pastikan caption tidak kosong dan bukan karena sesi ter-logout!
            if not raw_caption or len(raw_caption) < 15:
                print(f"      [WARN] Caption terlalu pendek / kosong ({len(raw_caption)} char).")
                try:
                    if len(IG_DRIVER.window_handles) > 1:
                        IG_DRIVER.close()
                    IG_DRIVER.switch_to.window(main_window)
                except Exception:
                    pass

                # PROTEKSI ANTI-SKIP: Jika sesi ternyata sedang tidak login, DILARANG SKIP POST! Langsung cari akun sehat / pulihkan Akun #1!
                if not _is_ig_session_authenticated():
                    print("      🛡️ [ANTI-SKIP GUARD] Sesi IG terdeteksi belum login! Mencari akun aktif tanpa melewati URL ini...")
                    rem_slots = max(0, _pool_size - 1 - _tried_accounts_in_cycle)
                    ok_rot = False
                    if _pool_size > 1 and rem_slots > 0:
                        ok_rot, steps_used = _rotate_to_next_verified_account("Pemulihan Sesi Kosong", max_attempts=rem_slots)
                        _tried_accounts_in_cycle += steps_used
                    if not ok_rot:
                        _wait_until_primary_account_recovers(url_post, "Sesi belum login di akun cadangan -> tunggu Akun #1 Utama")
                    retry_map[url_post] = 0
                    consecutive_failures = 0
                    continue

                consecutive_failures += 1
                # Deteksi Silent Soft-Ban (3x gagal kosong berturut-turut walau cookie ada -> akun dibatasi diam-diam oleh IG -> langsung oper akun!)
                if _pool_size > 1 and consecutive_failures >= 3:
                    consecutive_failures = 0
                    retry_map[url_post] = 0
                    rem_slots = max(0, _pool_size - 1 - _tried_accounts_in_cycle)
                    ok_rot = False
                    if rem_slots > 0:
                        ok_rot, steps_used = _rotate_to_next_verified_account("Silent Soft-Ban -> Oper Akun", max_attempts=rem_slots)
                        _tried_accounts_in_cycle += steps_used
                    if not ok_rot:
                        _wait_until_primary_account_recovers(url_post, "Silent Soft-Ban terdeteksi di seluruh 12 akun")
                    continue

                retry_map[url_post] = retry_map.get(url_post, 0) + 1
                if retry_map[url_post] < 2:
                    print(f"      [RETRY] Mencoba ulang post [{display_idx}/{total_posts}]...")
                    continue
                else:
                    print(f"      [SKIP] Melewati post [{display_idx}/{total_posts}] setelah 2x percobaan teks kosong (post memang tanpa caption).")
                    _mark_url_seen(url_post)
                    _pop_processed_from_queue(url_post)
                    post_idx += 1
                    continue

            # 2. Cek apakah caption masih terpotong (...)
            if raw_caption.endswith('...') or raw_caption.endswith('…'):
                print(f"      [WARN] Caption masih terpotong (...) setelah re-fetch.")
                try:
                    if len(IG_DRIVER.window_handles) > 1:
                        IG_DRIVER.close()
                    IG_DRIVER.switch_to.window(main_window)
                except Exception:
                    pass
                retry_map[url_post] = retry_map.get(url_post, 0) + 1
                if retry_map[url_post] < 2:
                    print(f"      [RETRY] Mencoba ulang post [{display_idx}/{total_posts}] untuk teks utuh...")
                    continue
                else:
                    print(f"      [SKIP] Melewati post [{display_idx}/{total_posts}] agar tidak menyimpan teks buntung.")
                    _mark_url_seen(url_post)
                    _pop_processed_from_queue(url_post)
                    post_idx += 1
                    continue

            # 3. PENENTUAN TOPIK (Tanpa membuang konten di luar konteks — hanya menyaring rentang waktu)
            matched_topic = (detect_topic(raw_caption) if detect_topic else None) or (detect_topic(keyword) if detect_topic else None) or "Elektrifikasi_Kendaraan"

            # 4. Postingan LOLOS Regulasi & Full Caption: Simpan ke hasil
            consecutive_failures = 0
            handle = extracted.get('handle', '') or 'instagram_user'

            # Tangani tanggal multi-source
            date_raw = extracted.get('date', '')
            created_at = ''
            if isinstance(date_raw, (int, float)) or (isinstance(date_raw, str) and str(date_raw).isdigit()):
                try:
                    ts = int(date_raw)
                    if 1577836800 <= ts <= 1893456000:
                        dt = datetime.fromtimestamp(ts, tz=timezone.utc).astimezone(WIB)
                        created_at = dt.strftime('%Y-%m-%d %H:%M:%S WIB')
                except Exception:
                    pass
            elif date_raw:
                created_at = _to_wib(str(date_raw))

            # Validasi rentang tanggal TA (1 Jan 2024 s.d. 30 Sep 2026)
            from cell_02_config import is_in_ta_date_range
            if not created_at:
                try:
                    psrc = IG_DRIVER.page_source
                    m_ts = re.search(r'"taken_at_timestamp"\s*:\s*(\d{10})', psrc) or re.search(r'"uploadDate"\s*:\s*"([^"]+)"', psrc)
                    if m_ts:
                        raw_val = m_ts.group(1)
                        if raw_val.isdigit():
                            dt = datetime.fromtimestamp(int(raw_val), tz=timezone.utc).astimezone(WIB)
                            created_at = dt.strftime('%Y-%m-%d %H:%M:%S WIB')
                        else:
                            created_at = _to_wib(raw_val)
                except Exception:
                    pass

            if not created_at or not is_in_ta_date_range(created_at):
                print(f"      [DATE OUT] Postingan tanggal '{created_at}' di luar rentang TA (1 Jan 2024 - 30 Sep 2026). Skip.")
                _mark_url_seen(url_post)
                _pop_processed_from_queue(url_post)
                try:
                    if len(IG_DRIVER.window_handles) > 1:
                        IG_DRIVER.close()
                    IG_DRIVER.switch_to.window(main_window)
                except Exception:
                    pass
                post_idx += 1
                continue

            is_vid = extracted.get('is_video', False)
            post_type = "Reel" if is_vid or "/reel/" in url_post or "/video/" in url_post else "Photo"

            # Bersihkan line terminators aneh (\u2028 LS, \u2029 PS, \r, dll)
            clean_caption = re.sub(r'[\u2028\u2029\r\x0b\x0c\x85]', ' ', raw_caption)
            formatted_content = clean_caption.replace('\n', ' | ')
            formatted_content = re.sub(r'(\s*\|\s*)+', ' | ', formatted_content).strip(' |')

            results.append({
                "post_id": f"ig_{abs(hash(url_post)) % 1000000}",
                "platform": "Instagram",
                "post_type": post_type,
                "author": handle,
                "handle": f"@{handle}",
                "content": formatted_content,
                "description": "",
                "created_at": created_at,
                "likes": extracted.get('likes', 0),
                "comments": extracted.get('comments', 0),
                "url": url_post,
                "keyword": keyword,
                "scraped_at": datetime.now(WIB).strftime('%Y-%m-%d %H:%M:%S') + ' WIB',
                "topic": matched_topic
            })

            # Mark URL as seen, hapus dari antrean .ig_pending_urls.json, dan maju ke post berikutnya
            _mark_url_seen(url_post)
            _pop_processed_from_queue(url_post)
            _ig_429_step = 0
            _tried_accounts_in_cycle = 0
            post_idx += 1

            print(f"        ✨ [PASSED REGULASI] @{handle} | Topik: {matched_topic} | {len(raw_caption)} char | Likes: {extracted.get('likes', 0)}")
            extracted_data_count = len(results)

            if on_item_scraped:
                try:
                    on_item_scraped(results[-1])
                except Exception as cb_err:
                    print(f"        [CALLBACK WARN] Gagal menjalankan real-time save: {cb_err}")

            # 6. Tutup tab dan kembali ke halaman utama
            try:
                if len(IG_DRIVER.window_handles) > 1:
                    IG_DRIVER.close()
                IG_DRIVER.switch_to.window(main_window)
            except Exception:
                pass

            # JEDA ACAK SETELAH MENUTUP TAB
            time.sleep(random.uniform(1.0, 2.0))

            # Tetap pakai akun aktif selama masih lancar; istirahat singkat tiap 35 post agar natural (baru ganti akun saat kena delay/ban)
            if len(results) > 0 and len(results) % 35 == 0:
                pause_time = random.uniform(3, 6)
                print(f"      [PAUSE] Jeda natural {int(pause_time)} detik setelah {len(results)} post pada Akun #{_IG_POOL_IDX + 1}/{_pool_size}...")
                time.sleep(pause_time)

        except Exception as e:
            print(f"      [WARN] Gagal ekstrak {url_post}: {e}")
            consecutive_failures += 1
            try:
                if len(IG_DRIVER.window_handles) > 1:
                    IG_DRIVER.close()
                IG_DRIVER.switch_to.window(main_window)
                time.sleep(2)
            except:
                pass

            retry_map[url_post] = retry_map.get(url_post, 0) + 1
            if retry_map[url_post] < 3:
                print(f"      [RETRY] Mencoba ulang ({retry_map[url_post]}/3) untuk post [{display_idx}/{total_posts}]...")
                continue
            else:
                print(f"      [GIVE UP] Post [{display_idx}/{total_posts}] gagal diekstrak setelah 3x percobaan.")
                _mark_url_seen(url_post)
                _pop_processed_from_queue(url_post)
                post_idx += 1
                continue

    print(f"    ✅ [TAHAP 2 SELESAI] Keyword '{keyword}': {len(results):,} data lengkap berhasil diekstrak dari {len(all_post_urls):,} URL.")
    return results


def scrape_instagram(keyword, max_results=UNLIMITED, use_keyword_search=True, use_hashtag=True, use_google=True, on_item_scraped=None, force_rescan=False):
    """Wrapper kompatibilitas: menjalankan Tahap 1 (Kumpul URL) lalu Tahap 2 (Ekstrak Detail) untuk 1 keyword."""
    collect_instagram_urls_only(
        keyword,
        max_results=max_results,
        use_keyword_search=use_keyword_search,
        use_hashtag=use_hashtag,
        use_google=use_google,
        force_rescan=force_rescan,
    )
    return extract_instagram_urls_from_queue(
        keyword,
        max_results=max_results,
        on_item_scraped=on_item_scraped,
    )


# ============================================================
# TEST
# ============================================================
# FUNGSI SCRAPING MENGGUNAKAN GRAMSCRAPER API
# ============================================================
import requests
import json
import os
# pyrefly: ignore [missing-import]
from dotenv import load_dotenv

def scrape_instagram_api(keyword, max_results=50):
    """
    Scrape Instagram via GramScraper API.
    Keyword diubah menjadi hashtag (spasi dihilangkan).
    """
    global _SEEN_URLS
    
    load_dotenv()
    api_key = os.getenv("GRAMSCRAPER_API_KEY")
    
    if not api_key:
        print("    [!] ERROR: GRAMSCRAPER_API_KEY tidak ditemukan di .env!")
        return []
        
    hashtag = keyword.lower().replace(" ", "").replace("#", "")
    print(f"    - GramScraper API: mencari hashtag '#{hashtag}' (Target: {max_results} data)...")
    
    headers = {
        "Authorization": f"Bearer {api_key}"
    }
    
    results = []
    seen_in_this_run = set()
    next_page_id = None
    
    while len(results) < max_results:
        url = f"https://gramscraper.com/api/instagram/v2/hashtag/medias/recent?name={hashtag}"
        if next_page_id:
            url += f"&max_id={next_page_id}"
            
        try:
            print(f"      [API] Fetching dari GramScraper (Data terkumpul: {len(results)})...")
            res = requests.get(url, headers=headers)
            if res.status_code != 200:
                print(f"      [API] Request gagal: {res.status_code}")
                print(res.text)
                break
                
            data = res.json()
            
            items = data.get('response', [])
            if not isinstance(items, dict) or 'sections' not in items:
                print("      [API] Format response tidak sesuai harapan atau tidak ada data.")
                break
                
            new_posts = 0
            for section in items['sections']:
                layout = section.get('layout_content', {})
                medias = layout.get('medias', [])
                for m in medias:
                    if 'media' not in m:
                        continue
                        
                    p = m['media']
                    post_id = p.get('id')
                    code = p.get('code')
                    
                    if not code:
                        continue
                        
                    url_post = f"https://www.instagram.com/p/{code}/"
                    
                    if url_post in _SEEN_URLS or url_post in seen_in_this_run:
                        continue
                        
                    seen_in_this_run.add(url_post)
                    _SEEN_URLS.add(url_post)
                    
                    # Ekstrak data sesuai format CSV kita
                    user = p.get('user', {})
                    username = user.get('username', '')
                    fullname = user.get('full_name', '')
                    
                    caption_text = ""
                    caption_obj = p.get('caption')
                    if caption_obj and isinstance(caption_obj, dict):
                        caption_text = caption_obj.get('text', '')
                        
                    # Tanggal
                    taken_at = p.get('taken_at')
                    if taken_at:
                        # taken_at biasanya unix timestamp
                        dt = datetime.fromtimestamp(taken_at, tz=WIB)
                        created_at = dt.strftime('%Y-%m-%d %H:%M:%S') + ' WIB'
                    else:
                        created_at = ""
                        
                    is_video = p.get('media_type') == 2 or p.get('media_type') == 8
                    post_type = 'Reel/Video' if is_video else 'Photo'
                    
                    post_data = {
                        'post_id': f"ig_{post_id}" if post_id else f"ig_{code}",
                        'platform': 'Instagram',
                        'post_type': post_type,
                        'author': fullname if fullname else username,
                        'handle': f"@{username}",
                        'content': caption_text.replace('\n', ' | '),
                        'description': '',
                        'created_at': created_at,
                        'likes': p.get('like_count', 0),
                        'comments': p.get('comment_count', 0),
                        'url': url_post,
                        'keyword': keyword,
                        'scraped_at': datetime.now(WIB).strftime('%Y-%m-%d %H:%M:%S WIB')
                    }
                    
                    results.append(post_data)
                    new_posts += 1
                    
                    if len(results) >= max_results:
                        break
                
                if len(results) >= max_results:
                    break
                    
            print(f"      [API] +{new_posts} post baru ditemukan.")
            
            # Cek paginasi
            if not data.get('next_page_id'):
                print("      [API] Tidak ada halaman selanjutnya (mentok).")
                break
                
            next_page_id = data.get('next_page_id')
            
            # Rate limiting API
            time.sleep(1)
            
        except Exception as e:
            print(f"      [API ERROR] {e}")
            break
            
    print(f"    [OK] Selesai scraping '{keyword}'. Total didapat: {len(results)}")
    return results

def enrich_single_instagram_post(url_post):
    """
    Membuka 1 URL postingan Instagram secara langsung dan mengambil 100% caption utuh
    dengan auto-expand 'more' / 'selengkapnya' serta multi-source crosscheck.
    Mengembalikan dict dengan data caption, likes, comments, author.
    """
    global IG_DRIVER
    if not url_post or 'instagram.com' not in url_post:
        return {}

    if IG_DRIVER is None:
        _init_driver()

    try:
        IG_DRIVER.get(url_post)
        time.sleep(random.uniform(2.5, 3.5))

        # 1. Cek Redirect ke Halaman Login / Challenge
        cur_url = IG_DRIVER.current_url.lower()
        if "/accounts/login" in cur_url or "/challenge" in cur_url:
            return {'status': 'RATE_LIMIT', 'error': 'Redirected to Instagram login / challenge page', 'content': ''}

        # 2. Cek Indikator Error 429 / Throttling / This page isn't working
        page_title = (IG_DRIVER.title or '').lower()
        try:
            body_txt = (IG_DRIVER.find_element(By.TAG_NAME, 'body').text or '').lower()
        except:
            body_txt = ''

        if any(err in page_title or err in body_txt for err in [
            "this page isn’t working", "this page isn't working", "http error 429",
            "too many requests", "please wait a few minutes before trying again",
            "try again later", "we limit how often", "kami membatasi seberapa sering"
        ]):
            return {'status': 'RATE_LIMIT', 'error': 'Instagram 429 Rate Limit (This page isn\'t working / Please wait)', 'content': ''}

        # 3. Cek apakah halaman benar-benar dihapus / privat
        if "sorry, this page isn't available" in body_txt or "halaman ini tidak tersedia" in body_txt:
            return {'status': 'DELETED', 'content': "Sorry, this page isn't available."}

        # JS Multi-source extract dengan blacklist error teks
        js_extract = """
        return (function() {
            let data = { handle: '', content: '', date: '', likes: 0, comments: 0, is_truncated: false, status: 'OK' };
            
            // Expand clicks
            try {
                let btns = document.querySelectorAll('article span[role="button"], article button, span[role="button"], button, span');
                btns.forEach(b => {
                    let t = (b.innerText || '').trim().toLowerCase();
                    if (/^(?:…|\\.\\.\\.)?\\s*(more|selengkapnya|see more|lihat selengkapnya)\\s*$/i.test(t) || t.endsWith('more') || t.endsWith('selengkapnya')) {
                        try {
                            ['pointerdown', 'mousedown', 'mouseup', 'click'].forEach(evt => b.dispatchEvent(new MouseEvent(evt, { bubbles: true, cancelable: true, view: window })));
                            b.click();
                        } catch(e) {}
                    }
                });
            } catch(e) {}

            let candidates = [];
            // JSON-LD
            try {
                document.querySelectorAll('script[type="application/ld+json"]').forEach(s => {
                    try {
                        let j = JSON.parse(s.innerText || '{}');
                        let body = j.articleBody || j.caption || j.description || j.text;
                        if (body && typeof body === 'string' && body.trim().length > 10) candidates.push(body.trim());
                    } catch(e) {}
                });
            } catch(e) {}

            // DOM h1, div._a9zs, span._ap3a
            let h1 = document.querySelector('h1');
            if (h1 && h1.innerText.trim().length > 10) candidates.push(h1.innerText.trim());
            document.querySelectorAll('div._a9zs, span._ap3a').forEach(el => {
                let txt = el.innerText.trim();
                if (txt.length > 15) candidates.push(txt);
            });

            // Meta description
            let meta = document.querySelector('meta[name="description"]');
            if (meta) {
                let d = meta.getAttribute('content') || '';
                let idx = d.indexOf(': ');
                if (idx > -1) candidates.push(d.substring(idx + 2).replace(/"/g, '').trim());
            }

            // Blacklist filter teks error browser / limit
            let badRegex = /this page isn['’]t working|http error 429|too many requests|please wait a few minutes|try again later|something went wrong|sorry, this page isn['’]t available|halaman ini tidak tersedia|login • instagram/i;

            candidates = candidates.filter(t => !badRegex.test(t));
            candidates = candidates.map(t => t.replace(/\\s*(?:…|\\.\\.\\.)?\\s*(?:more|selengkapnya|lihat selengkapnya)\\s*$/i, '').trim()).filter(t => t.length > 5);
            candidates.sort((a, b) => b.length - a.length);
            if (candidates.length > 0) data.content = candidates[0];

            if (data.content) {
                data.is_truncated = /(?:…|\\.\\.\\.)$/.test(data.content) || /\\b(more|selengkapnya)\\b/i.test(data.content.slice(-30));
            }
            return data;
        })();
        """
        extracted = IG_DRIVER.execute_script(js_extract) or {}

        # Crosscheck jika terpotong
        if extracted.get('is_truncated') or (extracted.get('content') and (extracted['content'].endswith('...') or extracted['content'].endswith('…'))):
            try:
                more_btns = IG_DRIVER.find_elements(By.XPATH, "//*[text()='more' or text()='selengkapnya' or text()='See more' or text()='Lihat selengkapnya' or contains(text(), '... more') or contains(text(), '... selengkapnya')]")
                for btn in more_btns:
                    try:
                        if btn.is_displayed():
                            try:
                                ActionChains(IG_DRIVER).move_to_element(btn).click().perform()
                            except Exception:
                                pass
                            try:
                                IG_DRIVER.execute_script("arguments[0].click();", btn)
                            except Exception:
                                pass
                            time.sleep(0.3)
                    except:
                        pass
                re_ext = IG_DRIVER.execute_script(js_extract) or {}
                if re_ext and len(re_ext.get('content', '')) > len(extracted.get('content', '')):
                    extracted = re_ext
            except:
                pass

        return extracted
    except Exception as e:
        print(f"    [WARN] Enrich failed for {url_post}: {e}")
        return {}


# ============================================================
if __name__ == "__main__":
    print("[TEST] Memulai test scrape Instagram (Selenium)...")
    reset_tracking()
    data = scrape_instagram("kendaraan listrik", max_results=5)
    print(f"Berhasil ambil {len(data)} data")
    for d in data:
        print(f" -> {d['handle']} | Likes: {d['likes']} | {d['created_at']} | Content: {str(d['content'])[:50]}...")
    if IG_DRIVER:
        IG_DRIVER.quit()
