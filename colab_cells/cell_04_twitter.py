# ============================================================
# CELL 4: SCRAPING TWITTER/X (SELENIUM UNDETECTED)
# - 2 Fase: Kumpulkan URL → Ekstraksi di Tab Baru
# - Filter tanggal: 1 Januari 2025 - sekarang
# - Deduplikasi URL global
# - Auto-resume support
# - Tanpa batasan max_results (full crawl)
# ============================================================
import time
import urllib.parse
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
except ImportError:
    pass

try:
    from cell_02_config import (
        TWITTER_COOKIES,
        TWITTER_COOKIES_POOL,
        detect_topic,
        canonicalize_url_key,
        auto_cooldown_wait,
        wait_for_session_or_timeout,
        get_ev_profile_dir,
        detect_chrome_major_version,
        apply_platform_chrome_flags,
        chrome_startup_lock,
    )
except ImportError:
    TWITTER_COOKIES = {}
    TWITTER_COOKIES_POOL = []
    detect_topic = None
    canonicalize_url_key = lambda u: str(u or '').strip().rstrip('/')
    def auto_cooldown_wait(sec, reason="", **kw): time.sleep(sec); return False
    def wait_for_session_or_timeout(msg, **kw): time.sleep(15); return False
    def get_ev_profile_dir(s): return os.path.join(os.path.expanduser("~"), f".ev_{s}_scraper_profile")
    def detect_chrome_major_version(): return None
    def apply_platform_chrome_flags(o, p=None): return o
    from contextlib import nullcontext as chrome_startup_lock

# Simpan driver di level global agar login hanya 1x sepanjang program jalan
TWITTER_DRIVER = None
LAST_SEARCH_EMPTY = False
_TW_POOL_IDX = 0

# Path untuk Chrome profile persisten khusus EV (terisolasi dari KemenPU & LII)
TW_PROFILE_DIR = get_ev_profile_dir("tw")

# WIB timezone (UTC+7)
WIB = timezone(timedelta(hours=7))

# Rentang Tanggal Target Penelitian TA: 1 Januari 2024 s.d. 30 September 2026
DEFAULT_SINCE_TW = "2024-01-01"
DEFAULT_UNTIL_TW = "2026-10-01"  # Twitter operator until bersifat eksklusif (< 2026-10-01 = s.d. 30 Sep 2026 23:59:59)

DATE_MIN_UTC = datetime(2024, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
DATE_MAX_UTC = datetime(2026, 9, 30, 23, 59, 59, tzinfo=timezone.utc)

# ---- Global tracking ----
_SEEN_URLS = set()  # URL tweet yang sudah pernah di-scrape


def reset_tracking():
    """Reset tracking (untuk awal run baru tanpa resume)."""
    global _SEEN_URLS
    _SEEN_URLS = set()


def load_seen_urls(urls):
    """Load URL yang sudah ada dari CSV sebelumnya (untuk resume)."""
    global _SEEN_URLS
    for u in (urls or []):
        if u:
            _SEEN_URLS.add(u)
            ck = canonicalize_url_key(u)
            if ck:
                _SEEN_URLS.add(ck)
    print(f"    [DEDUP] {len(_SEEN_URLS)} URL sudah diketahui, akan di-skip.")


# ---- Helpers ----

def _extract_tweet_timestamp(url_or_id):
    """Mengekstrak timestamp absolut UTC dari Twitter Snowflake ID (100% presisi matematis)."""
    if not url_or_id:
        return None
    m = re.search(r'/status/(\d+)', str(url_or_id))
    tweet_id_str = m.group(1) if m else str(url_or_id).strip()
    if tweet_id_str.isdigit():
        try:
            tweet_id = int(tweet_id_str)
            epoch = 1288834974657
            ts_ms = (tweet_id >> 22) + epoch
            dt = datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc)
            return dt.isoformat()
        except Exception:
            pass
    return None


def _to_wib(date_str, url=None):
    """Convert ISO datetime string atau Twitter snowflake ke format WIB."""
    if not date_str and url:
        date_str = _extract_tweet_timestamp(url)
    if not date_str:
        return ""
    try:
        dt = datetime.fromisoformat(str(date_str).replace('Z', '+00:00'))
        dt_wib = dt.astimezone(WIB)
        return dt_wib.strftime('%Y-%m-%d %H:%M:%S') + ' WIB'
    except Exception:
        if url:
            sn_dt = _extract_tweet_timestamp(url)
            if sn_dt:
                dt = datetime.fromisoformat(sn_dt)
                return dt.astimezone(WIB).strftime('%Y-%m-%d %H:%M:%S') + ' WIB'
        return str(date_str)


def _is_in_date_range(date_str, start_dt=None, end_dt=None, url=None):
    """Cek apakah tanggal tweet berada dalam rentang target (1 Jan 2024 - 30 Sep 2026)."""
    if not date_str and url:
        date_str = _extract_tweet_timestamp(url)
    if not date_str:
        return True
    try:
        dt = datetime.fromisoformat(str(date_str).replace('Z', '+00:00'))
        min_dt = start_dt or DATE_MIN_UTC
        max_dt = end_dt or DATE_MAX_UTC
        return min_dt <= dt <= max_dt
    except Exception:
        if url:
            sn_dt = _extract_tweet_timestamp(url)
            if sn_dt:
                dt = datetime.fromisoformat(sn_dt)
                min_dt = start_dt or DATE_MIN_UTC
                max_dt = end_dt or DATE_MAX_UTC
                return min_dt <= dt <= max_dt
        return True


def _get_chrome_major_version():
    """Deteksi versi major Chrome secara dinamis di Windows & Linux."""
    return detect_chrome_major_version()


def _build_chrome_options():
    options = uc.ChromeOptions()
    options.add_argument('--disable-popup-blocking')
    options.add_argument('--disable-notifications')
    options.add_argument('--lang=id-ID,id,en-US,en')
    options.add_argument('--disable-background-timer-throttling')
    options.add_argument('--disable-backgrounding-occluded-windows')
    options.add_argument('--disable-renderer-backgrounding')
    options.add_argument('--disable-features=Translate,CalculateNativeWinOcclusion,IntensiveWakeUpThrottling,ThrottleDisplayNoneAndDisplayInlineCSS')
    options.add_argument(f'--user-data-dir={TW_PROFILE_DIR}')
    apply_platform_chrome_flags(options, TW_PROFILE_DIR)

    prefs = {
        "intl.accept_languages": "id-ID,id,en-US,en",
        "translate": {"enabled": False}
    }
    options.add_experimental_option("prefs", prefs)
    return options


def _is_twitter_authenticated():
    """Cek apakah sesi login Twitter/X benar-benar aktif di browser."""
    global TWITTER_DRIVER
    if TWITTER_DRIVER is None:
        return False
    try:
        cur_url = (TWITTER_DRIVER.current_url or "").lower()
        if any(x in cur_url for x in ["login", "i/flow", "signup"]):
            return False

        is_auth = TWITTER_DRIVER.execute_script("""
            return !!(
                document.querySelector('[data-testid="AppTabBar_Home_Link"]') ||
                document.querySelector('[data-testid="SideNav_AccountSwitcher_Button"]') ||
                document.querySelector('a[href="/home"]') ||
                document.querySelector('nav[aria-label="Primary"]') ||
                document.querySelector('nav[aria-label="Navigasi Utama"]')
            );
        """)
        return bool(is_auth)
    except Exception:
        return False


def _init_driver():
    """Buat driver baru dengan profile persisten."""
    global TWITTER_DRIVER

    # Tutup driver lama jika ada
    if TWITTER_DRIVER is not None:
        try:
            TWITTER_DRIVER.quit()
        except:
            pass
        TWITTER_DRIVER = None

    # Kill hanya proses chrome milik Twitter EV agar aman dijalankan bersamaan dengan project lain
    prof_base = os.path.basename(TW_PROFILE_DIR)
    try:
        import psutil
        for p in psutil.process_iter(['name', 'cmdline']):
            if p.info['name'] and 'chrome' in p.info['name'].lower():
                cmd = ' '.join(p.info['cmdline'] or [])
                if prof_base in cmd:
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
                TWITTER_DRIVER = uc.Chrome(options=_build_chrome_options(), version_main=major_v)
                driver_started = True
            except Exception:
                time.sleep(1)

        if not driver_started:
            try:
                TWITTER_DRIVER = uc.Chrome(options=_build_chrome_options())
                driver_started = True
            except Exception:
                time.sleep(1)

        if not driver_started and major_v:
            for fallback_v in [major_v - 1, major_v - 2]:
                try:
                    TWITTER_DRIVER = uc.Chrome(options=_build_chrome_options(), version_main=fallback_v)
                    driver_started = True
                    break
                except Exception:
                    pass

    if not driver_started or TWITTER_DRIVER is None:
        raise RuntimeError("Gagal membuka Chrome Selenium untuk Twitter/X.")

    # Cek apakah sudah login & sinkron dengan auth_token terbaru di konfigurasi
    TWITTER_DRIVER.get("https://x.com/home")
    print("    [INFO] Menunggu beranda Twitter dimuat...")
    time.sleep(4)

    pool = TWITTER_COOKIES_POOL or ([TWITTER_COOKIES] if TWITTER_COOKIES else [])
    active_tw_ck = pool[_TW_POOL_IDX % len(pool)] if pool else TWITTER_COOKIES
    if active_tw_ck and isinstance(active_tw_ck, dict) and active_tw_ck.get("auth_token"):
        try:
            cookies = TWITTER_DRIVER.get_cookies() or []
            cur_auth = next((c.get('value') for c in cookies if c.get('name') == 'auth_token'), '')
            target_auth = active_tw_ck.get('auth_token', '').strip()
            if cur_auth != target_auth:
                print("    [INFO] Menginjeksikan / memperbarui auth_token Twitter/X terbaru...")
                for ck_n in ("auth_token", "ct0"):
                    try:
                        TWITTER_DRIVER.delete_cookie(ck_n)
                    except Exception:
                        pass
                TWITTER_DRIVER.add_cookie({'name': 'auth_token', 'value': target_auth, 'domain': '.x.com', 'path': '/'})
                if active_tw_ck.get('ct0'):
                    TWITTER_DRIVER.add_cookie({'name': 'ct0', 'value': active_tw_ck['ct0'].strip(), 'domain': '.x.com', 'path': '/'})
                TWITTER_DRIVER.get("https://x.com/home")
                time.sleep(4)
        except Exception as e_cook:
            print(f"    [WARN] Injeksi cookie Twitter gagal: {e_cook}")

    time.sleep(3)
    is_auth = _is_twitter_authenticated()

    if is_auth:
        print("    [OK] Sesi login Twitter terverifikasi aktif!")
    else:
        wait_for_session_or_timeout(
            "SILAKAN LOGIN TWITTER (X) DI CHROME (Otomatis lanjut begitu beranda x.com/home muncul)",
            check_ready_fn=_is_twitter_authenticated,
            max_wait_sec=180,
            poll_sec=3,
        )
        time.sleep(2)

    return TWITTER_DRIVER


def _recover_twitter_rate_limit_auto(target_url, context_label="Pencarian X"):
    """
    Pemulihan otomatis cerdas saat Twitter/X terkena Rate Limit / 'Something went wrong'
    TANPA perlu menekan Enter manual:
    - Jika sesi ter-logout: coba injeksi ulang TWITTER_COOKIES otomatis, lalu pantau sesi.
    - Jika terkena kuota jendela 15 menit X: lakukan auto-cooldown bertahap (4m -> 8m -> 15m)
      dengan pengecekan berkala & klik tombol 'Retry' / refresh halaman otomatis!
    """
    global TWITTER_DRIVER
    if TWITTER_DRIVER is None:
        return False

    def _tweets_visible():
        try:
            cnt = TWITTER_DRIVER.execute_script('return document.querySelectorAll(\'article, [data-testid="tweet"]\').length')
            return bool(cnt and int(cnt) > 0)
        except Exception:
            return False

    def _click_retry_if_any():
        try:
            return bool(TWITTER_DRIVER.execute_script("""
                const btns = document.querySelectorAll('button, div[role="button"]');
                for (const b of btns) {
                    const t = (b.innerText || '').trim().toLowerCase();
                    if (t === 'retry' || t === 'coba lagi' || t.includes('try again')) {
                        b.click();
                        return true;
                    }
                }
                return false;
            """))
        except Exception:
            return False

    # 1. Cek apakah benar-benar ter-logout (/login atau /i/flow/login)
    cur_u = (TWITTER_DRIVER.current_url or "").lower()
    if "/login" in cur_u or "/i/flow/login" in cur_u or not _is_twitter_authenticated():
        if TWITTER_COOKIES and 'auth_token' in TWITTER_COOKIES:
            try:
                TWITTER_DRIVER.get("https://x.com")
                time.sleep(2)
                TWITTER_DRIVER.add_cookie({'name': 'auth_token', 'value': TWITTER_COOKIES['auth_token'], 'domain': '.x.com', 'path': '/'})
                if 'ct0' in TWITTER_COOKIES:
                    TWITTER_DRIVER.add_cookie({'name': 'ct0', 'value': TWITTER_COOKIES['ct0'], 'domain': '.x.com', 'path': '/'})
                TWITTER_DRIVER.get(target_url)
                time.sleep(5)
                if _tweets_visible():
                    print("    ✅ [AUTO-COOKIE] Sesi X pulih otomatis via injeksi cookie!")
                    return True
            except Exception:
                pass
        if not _is_twitter_authenticated():
            wait_for_session_or_timeout(
                f"Sesi X memerlukan login ulang pada {context_label}",
                check_ready_fn=_is_twitter_authenticated,
                max_wait_sec=150,
            )
            TWITTER_DRIVER.get(target_url)
            time.sleep(5)
            if _tweets_visible():
                return True

    # 2. Percobaan cepat: klik tombol Retry + tunggu 25 detik (untuk gangguan jaringan sesaat)
    if _click_retry_if_any():
        print("    🔄 [AUTO-RETRY] Menekan tombol Retry otomatis & menunggu 25 detik...")
        time.sleep(25)
        if _tweets_visible():
            print("    ✅ [RECOVERED] Tweet kembali muncul setelah Retry cepat!")
            return True

    # 3. Auto-Cooldown bertahap menyesuaikan jendela reset kuota 15 menit X (4 menit -> 8 menit -> 15 menit)
    for step_idx, wait_sec in enumerate([240, 480, 900], 1):
        auto_cooldown_wait(
            wait_sec,
            reason=f"{context_label} terkena Rate Limit X — Cooldown Tahap {step_idx}/3",
            check_recovered_fn=_tweets_visible,
            step_sec=15,
        )
        try:
            if not _click_retry_if_any():
                TWITTER_DRIVER.get(target_url)
            time.sleep(6)
            if _tweets_visible():
                print(f"    ✅ [RECOVERED] Kuota pencarian X sudah pulih pada Tahap {step_idx}! Melanjutkan scrape...")
                return True
            body_l = (TWITTER_DRIVER.execute_script("return document.body.innerText") or "").lower()
            if "no results for" in body_l or "tidak ada hasil untuk" in body_l:
                return False
        except Exception:
            pass

    return _tweets_visible()


def scrape_twitter(keyword, max_results=50000, since=None, until=None):
    """
    Scrape Twitter/X dengan Selenium Undetected:
    - Mendukung operator rentang waktu resmi Twitter: since:YYYY-MM-DD until:YYYY-MM-DD
    - Filter tanggal default: 1 Januari 2024 s.d. 30 September 2026
    - Tab &f=live (Latest) untuk ekstraksi kronologis
    - Deduplikasi URL global & auto-resume
    - Tanpa batasan kuota buatan (Full Crawl)
    """
    global TWITTER_DRIVER, _SEEN_URLS, LAST_SEARCH_EMPTY
    LAST_SEARCH_EMPTY = False

    if TWITTER_DRIVER is None:
        print("    [!] Membuka Chrome untuk Twitter pertama kali...")
        _init_driver()

    # Resolusi tanggal target
    s_val = since or os.environ.get('SCRAPE_SINCE') or DEFAULT_SINCE_TW
    u_val = until or os.environ.get('SCRAPE_UNTIL') or DEFAULT_UNTIL_TW

    # Twitter until bersifat eksklusif (< until), jadi 30 Sep 2026 memakai until:2026-10-01
    if u_val == '2026-09-30':
        tw_until = '2026-10-01'
    else:
        tw_until = u_val

    # Rakit query dengan search operator resmi Twitter jika belum ada di keyword
    if 'since:' not in keyword and 'until:' not in keyword:
        query_text = f'{keyword} since:{s_val} until:{tw_until}'
    else:
        query_text = keyword

    print(f"    - Twitter Selenium: mencari '{query_text}'...")

    # ========== FASE 1: KUMPULKAN URL DARI SEARCH ==========
    print(f"    [FASE 1] Mengumpulkan data tweet dari pencarian...")

    query = urllib.parse.quote(query_text)
    
    # Mulai dari tab "Top" (Populer) terlebih dahulu, lalu otomatis lanjut ke tab "Latest" (&f=live)
    url = f"https://x.com/search?q={query}&src=typed_query"
    print(f"    [TAB] Membuka tab 'Top' (Populer) terlebih dahulu...")

    TWITTER_DRIVER.get(url)

    # Tunggu tweet pertama muncul atau handle error (Mendukung DOM baru <article> dan DOM lama [data-testid="tweet"])
    try:
        WebDriverWait(TWITTER_DRIVER, 12).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, 'article, [data-testid="tweet"]'))
        )
    except Exception:
        # Cek apakah terkena error "Something went wrong" atau "No results"
        try:
            body_text = (TWITTER_DRIVER.execute_script("return document.body.innerText") or "").lower()
            
            if "no results for" in body_text or "tidak ada hasil untuk" in body_text:
                # Kadang tab Top kosong untuk frasa spesifik padahal tab Latest ada -> cek Latest dulu!
                if "&f=live" not in url:
                    print(f"    [INFO] Tab 'Top' kosong. Langsung cek tab 'Latest' (Terbaru)...")
                    url = url + "&f=live"
                    TWITTER_DRIVER.get(url)
                    try:
                        WebDriverWait(TWITTER_DRIVER, 10).until(
                            EC.presence_of_element_located((By.CSS_SELECTOR, 'article, [data-testid="tweet"]'))
                        )
                        body_text = ""
                    except Exception:
                        body_text = (TWITTER_DRIVER.execute_script("return document.body.innerText") or "").lower()
                if "no results for" in body_text or "tidak ada hasil untuk" in body_text:
                    print(f"    [INFO] Pencarian kosong (Top & Latest tidak ada hasil). Melewati keyword ini.")
                    LAST_SEARCH_EMPTY = True
                    return []
                
            error_keywords = ["something went wrong", "ada yang salah", "try reloading", "kesalahan teknis", "muat ulang", "rate limit", "batas frekuensi", "batas terlampaui", "cannot retrieve", "tidak dapat memuat"]
            if any(err in body_text for err in error_keywords):
                _recover_twitter_rate_limit_auto(url, context_label=f"Awal pencarian '{keyword}'")
        except Exception:
            pass

    time.sleep(3)
    
    # Cek jumlah tweet di layar untuk debug
    try:
        article_count = TWITTER_DRIVER.execute_script('return document.querySelectorAll(\'article, [data-testid="tweet"]\').length')
        print(f"    [DEBUG] Jumlah tweet di layar awal: {article_count}")
        
        # Jika masih 0, cek dulu apakah benar-benar kosong
        if article_count == 0:
            body_text = (TWITTER_DRIVER.execute_script("return document.body.innerText") or "").lower()
            if "no results for" in body_text or "tidak ada hasil untuk" in body_text:
                print(f"    [INFO] Pencarian kosong (Tidak ada hasil). Melewati keyword ini.")
                LAST_SEARCH_EMPTY = True
                return []
                
            print("    [!] Masih 0 tweet. Coba refresh paksa...")
            TWITTER_DRIVER.refresh()
            time.sleep(7)
            article_count = TWITTER_DRIVER.execute_script('return document.querySelectorAll(\'article, [data-testid="tweet"]\').length')
            print(f"    [DEBUG] Jumlah tweet setelah refresh paksa: {article_count}")

            # Jika masih 0, coba cari tombol Retry
            if article_count == 0:
                clicked_retry = TWITTER_DRIVER.execute_script("""
                    let btns = document.querySelectorAll('button');
                    for (let btn of btns) {
                        let txt = (btn.innerText || '').toLowerCase();
                        if (txt.includes('retry') || txt.includes('coba lagi')) {
                            btn.click();
                            return true;
                        }
                    }
                    return false;
                """)
                if clicked_retry:
                    print("    [INFO] Menekan tombol 'Retry / Coba lagi' di layar awal...")
                    time.sleep(6)
                    article_count = TWITTER_DRIVER.execute_script('return document.querySelectorAll(\'article, [data-testid="tweet"]\').length')
                    print(f"    [DEBUG] Jumlah tweet setelah Retry: {article_count}")

            # Jika setelah refresh & retry masih 0 tweet dan bukan karena 'no results':
            if article_count == 0:
                body_text = (TWITTER_DRIVER.execute_script("return document.body.innerText") or "").lower()
                if "no results for" in body_text or "tidak ada hasil untuk" in body_text:
                    print(f"    [INFO] Pencarian kosong (Tidak ada hasil). Melewati keyword ini.")
                    LAST_SEARCH_EMPTY = True
                    return []

                _recover_twitter_rate_limit_auto(url, context_label=f"Layar 0 tweet pada '{keyword}'")
                article_count = TWITTER_DRIVER.execute_script('return document.querySelectorAll(\'article, [data-testid="tweet"]\').length')
                print(f"    [DEBUG] Jumlah tweet setelah auto-recovery: {article_count}")
    except:
        pass

    # Kumpulkan Data tweet dari halaman search secara LANGSUNG (Single-Phase)
    all_tweet_data = {} # dictionary url -> data
    last_height = TWITTER_DRIVER.execute_script("return document.body.scrollHeight")
    no_new_count = 0
    max_no_new = 8
    
    collect_data_js = r"""
    const results = [];
    const articles = document.querySelectorAll('article, [data-testid="tweet"]');
    for (const article of articles) {
        try {
            let tweetUrl = '';
            const links = article.querySelectorAll('a[href*="/status/"]');
            for (const link of links) {
                let href = link.getAttribute('href') || link.href || '';
                if (href.includes('/status/') && !href.includes('/photo/') && !href.includes('/video/') && !href.includes('/analytics') && !href.includes('/quotes') && !href.includes('/retweets') && !href.includes('/likes')) {
                    tweetUrl = link.href.split('?')[0];
                    break;
                }
            }
            if (!tweetUrl) continue;

            let dateStr = '';
            const timeEl = article.querySelector('time');
            if (timeEl) {
                dateStr = timeEl.getAttribute('datetime') || '';
            } else {
                for (const link of links) {
                    let txt = (link.innerText || '').trim();
                    if (txt && /^(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec|\d+[hmsd]|yesterday|\d{1,2}\s+[a-zA-Z]+|\d{4})/i.test(txt)) {
                        dateStr = txt;
                        break;
                    }
                }
            }

            // Klik tombol "Show more" / "Tampilkan lebih banyak" jika tweet terpotong
            try {
                const moreBtns = article.querySelectorAll('[data-testid="tweet-text-show-more-link"], button, [role="button"]');
                for (const b of moreBtns) {
                    const bt = (b.innerText || '').toLowerCase();
                    if (bt.includes('show more') || bt.includes('tampilkan lebih banyak') || bt.includes('see more')) {
                        b.click();
                    }
                }
            } catch(e) {}

            let authorName = '';
            let handle = '';
            const userNamesContainer = article.querySelector('div[data-testid="User-Name"]');
            if (userNamesContainer) {
                const links = userNamesContainer.querySelectorAll('a[role="link"]');
                if (links.length > 0) {
                    authorName = (links[0].innerText || '').trim();
                }
                const matchHandle = (userNamesContainer.innerText || '').match(/@[\w_]+/);
                if (matchHandle) handle = matchHandle[0];
            }
            if (!handle) {
                const userLinks = article.querySelectorAll('a[role="link"], a[href^="/"]');
                for (const ul of userLinks) {
                    const href = ul.getAttribute('href') || '';
                    if (!href.includes('/status/') && !href.includes('/compose') && !href.includes('/search') && href.length > 1) {
                        const cleanHandle = '@' + href.replace('/', '').split('?')[0];
                        if (cleanHandle.match(/@[\w_]+/)) {
                            handle = cleanHandle;
                            authorName = (ul.innerText || '').trim() || handle;
                            break;
                        }
                    }
                }
            }
            if (!authorName) {
                let authorEl = article.querySelector('div[dir="auto"].font-bold');
                if (authorEl) authorName = authorEl.innerText.trim();
            }
            if (!handle) {
                let matchH = article.innerText.match(/@[\w_]+/);
                if (matchH) handle = matchH[0];
            }
            if (!authorName && handle) {
                authorName = handle.replace('@', '');
            }

            let text = '';
            const textDiv = article.querySelector('div[data-testid="tweetText"]') ||
                            article.querySelector('div[dir="auto"].wrap-anywhere') ||
                            article.querySelector('div[dir="auto"].whitespace-pre-wrap');
            if (textDiv) {
                text = textDiv.innerText;
            } else {
                let lines = article.innerText.split('\n');
                let cleanLines = lines.filter(l => {
                    let low = l.trim().toLowerCase();
                    return !low.startsWith('@') &&
                           low !== (authorName || '').toLowerCase() &&
                           !low.includes('translated from') &&
                           !low.includes('show original') &&
                           !low.includes('show more') &&
                           !low.includes('explain this post') &&
                           !low.includes('view media') &&
                           !/^(pause|unmute|reply|repost|like|bookmark|share|\d+(\.\d+)?[kmb]?)$/i.test(low);
                });
                text = cleanLines.join(' ').trim();
            }

            let likes = 0, views = 0, retweets = 0, replies = 0;
            const buttons = article.querySelectorAll('button, a, [role="button"], [role="group"] *');
            for (const btn of buttons) {
                const aria = (btn.getAttribute('aria-label') || '').toLowerCase();
                const testId = (btn.getAttribute('data-testid') || '').toLowerCase();
                const txt = (btn.innerText || '').trim();

                const parseMetric = (str) => {
                    if (!str) return 0;
                    str = str.replace(/,/g, '');
                    if (str.match(/K/i)) return parseFloat(str) * 1000;
                    if (str.match(/M/i)) return parseFloat(str) * 1000000;
                    return parseInt(str) || 0;
                };

                let mReply = aria.match(/([\d\.,kmb]+)\s*(?:repl|balas)/i);
                if (mReply) replies = parseMetric(mReply[1]);
                else if (testId === 'reply' && txt) replies = parseMetric(txt);

                let mRepost = aria.match(/([\d\.,kmb]+)\s*(?:repost|retweet)/i);
                if (mRepost) retweets = parseMetric(mRepost[1]);
                else if (testId === 'retweet' && txt) retweets = parseMetric(txt);

                let mLike = aria.match(/([\d\.,kmb]+)\s*(?:like|suka)/i);
                if (mLike) likes = parseMetric(mLike[1]);
                else if (testId === 'like' && txt) likes = parseMetric(txt);

                let mView = aria.match(/([\d\.,kmb]+)\s*(?:view|tayang)/i);
                if (mView) views = parseMetric(mView[1]);
                else if (testId.includes('view') && txt) views = parseMetric(txt);
            }

            results.push({
                url: tweetUrl,
                date: dateStr,
                text: text,
                author: authorName,
                username: handle,
                likes: likes,
                views: views,
                retweets: retweets,
                replies: replies
            });
        } catch(e) {}
    }
    return results;
    """

    seen_in_feed = set()
    while len(all_tweet_data) < max_results:
        try:
            extracted_data = TWITTER_DRIVER.execute_script(collect_data_js)
            count_before = len(all_tweet_data)
            feed_before = len(seen_in_feed)

            for item in (extracted_data or []):
                tweet_url = item.get('url', '')
                if not tweet_url:
                    continue
                seen_in_feed.add(tweet_url)
                if tweet_url in all_tweet_data or tweet_url in _SEEN_URLS:
                    continue
                
                # Resolusi tanggal presisi via Twitter Snowflake ID jika tanggal di DOM berupa teks relatif (Oct 1, dll)
                date_val = item.get('date', '')
                if not date_val or not re.search(r'\d{4}', str(date_val)):
                    sn_iso = _extract_tweet_timestamp(tweet_url)
                    if sn_iso:
                        item['date'] = sn_iso
                        date_val = sn_iso

                # Verifikasi tanggal tweet berada dalam rentang target (1 Jan 2024 s.d. 30 Sep 2026)
                if not _is_in_date_range(date_val, url=tweet_url):
                    continue
                all_tweet_data[tweet_url] = item

            new_count = len(all_tweet_data) - count_before
            feed_new = len(seen_in_feed) - feed_before
            if new_count > 0:
                print(f"      [Scroll] {len(all_tweet_data)} Data baru terkumpul (+{new_count} baru)")
            elif feed_new > 0:
                print(f"      [Scroll] Melewati {feed_new} tweet yang sudah ada di CSV (terus scroll ke bawah)...")

            if new_count == 0 and feed_new == 0:
                clicked_retry = TWITTER_DRIVER.execute_script("""
                    let btns = document.querySelectorAll('div[data-testid="primaryColumn"] button');
                    for (let btn of btns) {
                        let txt = btn.innerText.toLowerCase();
                        if (txt.includes('retry') || txt.includes('coba lagi')) {
                            btn.click();
                            return true;
                        }
                    }
                    return false;
                """)
                
                if clicked_retry:
                    print("      [INFO] Jaringan Twitter melambat. Menekan tombol 'Retry / Coba lagi'...")
                    time.sleep(5)
                    continue

                no_new_count += 1
                if no_new_count >= max_no_new:
                    if len(all_tweet_data) < max_results and "&f=live" not in url:
                        print(f"    [INFO] Tab 'Top' (Populer) selesai ({len(all_tweet_data)} data terkumpul). Beralih otomatis ke tab 'Latest' (Terbaru)...")
                        url = url + "&f=live"
                        TWITTER_DRIVER.get(url)
                        seen_in_feed.clear()
                        last_height = 0
                        no_new_count = 0
                        time.sleep(5)
                        continue
                    else:
                        print(f"    [INFO] Mentok maksimal! {max_no_new}x scroll tanpa data baru. Berhenti.")
                        break
            else:
                no_new_count = 0

            if len(all_tweet_data) >= max_results:
                break

            TWITTER_DRIVER.execute_script("window.scrollTo(0, document.body.scrollHeight);")
            time.sleep(random.uniform(2.0, 4.0))

            body_text = (TWITTER_DRIVER.execute_script("return document.body.innerText") or "").lower()
            error_keywords = ["something went wrong", "ada yang salah", "try reloading", "kesalahan teknis", "muat ulang", "rate limit", "batas frekuensi", "batas terlampaui", "cannot retrieve", "tidak dapat memuat"]
            if any(err in body_text for err in error_keywords):
                _recover_twitter_rate_limit_auto(url, context_label=f"Scroll tengah '{keyword}' ({len(all_tweet_data)} tweet terkumpul)")
                continue

            new_height = TWITTER_DRIVER.execute_script("return document.body.scrollHeight")
            if new_height == last_height:
                time.sleep(2)
                new_height = TWITTER_DRIVER.execute_script("return document.body.scrollHeight")
                if new_height == last_height:
                    no_new_count += 1
            last_height = new_height

        except KeyboardInterrupt:
            raise
        except Exception as e:
            print(f"    [WARN] Error saat scroll: {e}")
            break

    print(f"    [INFO] Selesai. Total {len(all_tweet_data)} data tweet berhasil diekstrak.")
    
    # Format hasil akhir
    final_data = []
    for item in all_tweet_data.values():
        tweet_url = item['url']
        date_str = item.get('date', '')
        clean_text = item['text'].replace('\n', ' ').replace('\r', ' ')
        
        final_data.append({
            'platform': 'Twitter',
            'keyword': keyword,
            'url': tweet_url,
            'author': item.get('author') or (item['username'].lstrip('@') if item.get('username') else 'twitter_user'),
            'handle': item.get('username') or '@twitter_user',
            'content': clean_text,
            'created_at': _to_wib(date_str, url=tweet_url),
            'likes': item['likes'],
            'comments': item['replies'],
            'reposts': item['retweets'],
            'views': item['views'],
            'scraped_at': datetime.now(WIB).strftime('%Y-%m-%d %H:%M:%S') + ' WIB',
        })
        _SEEN_URLS.add(item['url'])

    return final_data


# ============================================================
# TEST
# ============================================================
if __name__ == "__main__":
    print("[TEST] Memulai test scrape Twitter (Selenium - 2 Fase)...")
    reset_tracking()
    data = scrape_twitter("makan bergizi gratis", max_results=10)
    print(f"Berhasil ambil {len(data)} data")
    for d in data:
        print(f" -> {d['handle']} | Likes: {d['likes']} | {d['created_at']} | Content: {str(d['content'])[:50]}...")
    if TWITTER_DRIVER:
        TWITTER_DRIVER.quit()
