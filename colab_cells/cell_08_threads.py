from cell_02_config import *
# ============================================================
# CELL 8: SCRAPER THREADS (SELENIUM UNDETECTED) — v3
# - Tab "Recent" (bukan Top) untuk hasil lebih relevan
# - Single-Phase: Scroll + Ekstraksi langsung dari DOM
# - Filter tanggal: 1 Januari 2025 - sekarang
# - Filter konten: skip post yang tidak relevan dengan keyword
# - Profil persisten (login tersimpan)
# - Anti-throttling background tab
# - Deteksi rate limit / login wall
# - Clean single-line CSV output
# - Auto-resume support via run_threads_only.py
# ============================================================

import time
import urllib.parse
import os
import subprocess
import random
import re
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

# Simpan driver di level global agar login hanya 1x
THREADS_DRIVER = None

# Path untuk Chrome profile persisten khusus EV (terisolasi dari KemenPU & LII)
THREADS_PROFILE_DIR = get_ev_profile_dir("threads")

# WIB timezone (UTC+7)
WIB = timezone(timedelta(hours=7))

# Rentang Tanggal Tugas Akhir: 1 Januari 2024 s.d. 30 September 2026 (WIB)
DATE_CUTOFF = datetime(2024, 1, 1, tzinfo=timezone.utc)
DATE_MAX_UTC = datetime(2026, 9, 30, 16, 59, 59, tzinfo=timezone.utc)  # 2026-09-30 23:59:59 WIB

# ---- Global tracking ----
_SEEN_URLS = set()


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
    print(f"    [DEDUP] {len(_SEEN_URLS)} kunci URL Threads sudah diketahui, akan di-skip.")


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


def _is_after_cutoff(date_str):
    """Cek apakah tanggal post >= 1 Januari 2024."""
    if not date_str:
        return True
    try:
        dt = datetime.fromisoformat(date_str.replace('Z', '+00:00'))
        return dt >= DATE_CUTOFF
    except Exception:
        return True


def _is_in_ta_window(date_str):
    """Cek apakah tanggal post berada dalam rentang 1 Jan 2024 s.d. 30 Sep 2026."""
    if not date_str:
        return False
    try:
        dt = datetime.fromisoformat(date_str.replace('Z', '+00:00'))
        return DATE_CUTOFF <= dt <= DATE_MAX_UTC
    except Exception:
        from cell_02_config import is_in_ta_date_range
        return is_in_ta_date_range(_to_wib(date_str))


def _is_content_relevant(content, keyword):
    """Filter 2 lapis:
    1. Deteksi bahasa Indonesia (harus ada kata-kata umum Indonesia)
    2. Cek relevansi keyword (minimal 1 kata dari keyword ada di konten)
    Post harus lolos SALAH SATU dari 2 cek ini untuk disimpan."""
    if not content:
        return False
    
    content_lower = content.lower()
    
    # === LAPIS 1: Cek apakah ini bahasa Indonesia ===
    # Kata-kata yang SANGAT umum di bahasa Indonesia
    indo_common = [
        'yang', 'dan', 'dari', 'untuk', 'dengan', 'ini', 'itu',
        'ada', 'tidak', 'akan', 'bisa', 'sudah', 'juga', 'atau',
        'pada', 'karena', 'tapi', 'kalau', 'kalo', 'udah', 'gak',
        'aja', 'sih', 'dong', 'deh', 'loh', 'nih', 'banget',
        'mau', 'buat', 'sama', 'lagi', 'jadi', 'kan', 'ya',
        'aku', 'saya', 'kamu', 'dia', 'mereka', 'kita',
        'pemerintah', 'program', 'rakyat', 'Indonesia',
        'sekolah', 'desa', 'koperasi', 'makan', 'gratis',
    ]
    indo_word_count = sum(1 for w in indo_common if f' {w} ' in f' {content_lower} ')
    is_indonesian = indo_word_count >= 2  # Minimal 2 kata Indonesia umum
    
    # Jika JELAS bukan Latin (Jepang/Korea/Arab/dll), langsung tolak
    latin_chars = sum(1 for c in content if c.isascii() and c.isalpha())
    total_alpha = sum(1 for c in content if c.isalpha())
    if total_alpha > 0 and latin_chars / total_alpha < 0.3:
        return False
    
    # === LAPIS 2: Cek apakah mengandung kata dari keyword ===
    keyword_lower = keyword.lower()
    # Hapus emoji dari keyword untuk matching
    import re as _re
    keyword_clean = _re.sub(r'[^\w\s]', '', keyword_lower).strip()
    
    has_keyword = False
    if keyword_clean in content_lower:
        has_keyword = True
    else:
        words = [w for w in keyword_clean.split() if len(w) >= 3]
        if words:
            has_keyword = any(w in content_lower for w in words)
        else:
            # Keyword sangat pendek (misal "EV") — cek exact match
            has_keyword = keyword_clean in content_lower
    
    # Lolos HANYA jika memuat kata kunci EV atau terdeteksi topik EV (Anti-OOT)
    from cell_02_config import detect_topic
    has_ev_topic = bool(detect_topic(content))
    return has_keyword or has_ev_topic


def _kill_zombie_chrome():
    """Membunuh proses Chrome yang tertinggal dan mengunci profile Threads EV."""
    prof_base = os.path.basename(THREADS_PROFILE_DIR)
    try:
        import psutil
        for p in psutil.process_iter(['name', 'cmdline']):
            if p.info['name'] and 'chrome' in p.info['name'].lower():
                cmd = ' '.join(p.info['cmdline'] or [])
                if prof_base in cmd:
                    p.kill()
    except Exception:
        pass


def _make_chrome_options():
    """Membuat objek uc.ChromeOptions dengan dukungan Windows & Linux Server."""
    options = uc.ChromeOptions()
    options.add_argument('--disable-popup-blocking')
    options.add_argument('--disable-notifications')
    options.add_argument('--lang=id-ID,id,en-US,en')
    options.add_argument('--disable-background-timer-throttling')
    options.add_argument('--disable-backgrounding-occluded-windows')
    options.add_argument('--disable-renderer-backgrounding')
    options.add_argument('--disable-features=Translate,CalculateNativeWinOcclusion,IntensiveWakeUpThrottling,ThrottleDisplayNoneAndDisplayInlineCSS')
    options.add_argument(f'--user-data-dir={THREADS_PROFILE_DIR}')
    apply_platform_chrome_flags(options, THREADS_PROFILE_DIR)

    prefs = {
        "intl.accept_languages": "id-ID,id,en-US,en",
        "translate": {"enabled": False}
    }
    options.add_experimental_option("prefs", prefs)
    return options


def _init_driver(skip_input=False):
    """Buat driver baru dengan profile persisten EV & auto-injeksi THREADS_COOKIE."""
    global THREADS_DRIVER
    from urllib.parse import unquote as _unquote

    if THREADS_DRIVER is not None:
        try:
            THREADS_DRIVER.quit()
        except Exception:
            pass
        THREADS_DRIVER = None

    _kill_zombie_chrome()
    time.sleep(1)

    import socket
    socket.setdefaulttimeout(30)

    major_v = detect_chrome_major_version()
    driver_started = False
    with chrome_startup_lock():
        if major_v:
            try:
                THREADS_DRIVER = uc.Chrome(options=_make_chrome_options(), version_main=major_v)
                driver_started = True
            except Exception as e:
                print(f"    [WARN] Gagal init uc.Chrome dengan version_main={major_v}, mencoba otomatis: {e}")
                _kill_zombie_chrome()
                time.sleep(1)
        if not driver_started:
            THREADS_DRIVER = uc.Chrome(options=_make_chrome_options())

    THREADS_DRIVER.get("https://www.threads.net")
    print("    [INFO] Menunggu Threads dimuat...")
    time.sleep(4)

    def _check_threads_ready():
        try:
            bt = (THREADS_DRIVER.execute_script("return document.body.innerText") or "").lower()
            cu = (THREADS_DRIVER.current_url or "").lower()
            cks = THREADS_DRIVER.get_cookies() or []
            has_sess = any(c.get("name") == "sessionid" for c in cks)
            return "/login" not in cu and (has_sess or any(x in bt for x in ['for you', 'untuk anda', 'search', 'cari', 'following', 'mengikuti']))
        except Exception:
            return False

    active_th_ck = globals().get("THREADS_COOKIE") or os.environ.get("THREADS_COOKIE", "")
    cks_now = THREADS_DRIVER.get_cookies() or []
    cur_sess = next((c.get("value") for c in cks_now if c.get("name") == "sessionid"), "")
    m_th_sess = re.search(r"(?:^|;\s*)sessionid=([^;]+)", active_th_ck or "")
    target_sess = m_th_sess.group(1).strip() if m_th_sess else ""

    if active_th_ck and (not cur_sess or (target_sess and _unquote(cur_sess) != _unquote(target_sess))):
        print("    [INFO] Menginjeksikan / memperbarui THREADS_COOKIE terbaru...")
        try:
            cur_dom = ".threads.com" if "threads.com" in (THREADS_DRIVER.current_url or "") else ".threads.net"
            try:
                THREADS_DRIVER.delete_all_cookies()
            except Exception:
                pass
            n_ck = inject_cookie_header(THREADS_DRIVER, active_th_ck, cur_dom)
            if n_ck > 0:
                THREADS_DRIVER.get("https://www.threads.net")
                time.sleep(3.5)
                if "threads.com" in (THREADS_DRIVER.current_url or "") and cur_dom != ".threads.com":
                    inject_cookie_header(THREADS_DRIVER, active_th_ck, ".threads.com")
                    THREADS_DRIVER.get("https://www.threads.com")
                    time.sleep(3)
                print("    [OK] Injeksi THREADS_COOKIE berhasil!")
        except Exception as e_th_ck:
            print(f"    [WARN] Injeksi THREADS_COOKIE gagal: {e_th_ck}")

    is_logged_in = _check_threads_ready()

    if not skip_input and not is_logged_in:
        wait_for_session_or_timeout(
            "SILAKAN LOGIN THREADS DI CHROME (Otomatis lanjut begitu beranda Threads aktif)",
            check_ready_fn=_check_threads_ready,
            max_wait_sec=180,
            poll_sec=3,
        )
        time.sleep(2)
    else:
        print("    [OK] Sesi Threads siap digunakan.")

    return THREADS_DRIVER


def scrape_threads(keyword, max_results=50000):
    """
    Scrape Threads dengan Dual-Tab extraction (HANYA 2 TAB: Top -> Recent; TIDAK membuka tab Profile):
    - Tab 1: Top (serp_type=default) — menangkap post viral/populer dalam rentang 1 Jan 2024 - 30 Sep 2026
    - Tab 2: Recent (serp_type=recent) — menangkap seluruh post kronologis dalam rentang 1 Jan 2024 - 30 Sep 2026
    - Scroll + ekstraksi data langsung dari DOM dengan deduplikasi URL global
    """
    global THREADS_DRIVER, _SEEN_URLS

    print(f"    - Threads Selenium: mencari '{keyword}' (Dual-Tab: Top -> Recent)...")

    if THREADS_DRIVER is None:
        print("    [!] Membuka Chrome untuk Threads pertama kali...")
        _init_driver()

    query = urllib.parse.quote(keyword)
    tabs_to_scrape = [
        ("Top", f"https://www.threads.net/search?q={query}&serp_type=default", False),
        ("Recent", f"https://www.threads.net/search?q={query}&serp_type=recent", True),
    ]

    all_post_data = {}  # dictionary url -> data (shared across Top & Recent, auto-dedup)
    skipped_irrelevant = 0

    def _navigate_threads(target_url, tab_name):
        global THREADS_DRIVER
        for attempt in range(3):
            try:
                THREADS_DRIVER.get(target_url)
                break
            except (ConnectionResetError, ConnectionRefusedError, ConnectionAbortedError, OSError) as e:
                print(f"    [!] Chrome koneksi putus (attempt {attempt+1}/3): {e}")
                print("    [INFO] Merestart Chrome...")
                THREADS_DRIVER = None
                time.sleep(3)
                _init_driver()
            except Exception as e:
                err_str = str(e).lower()
                if 'connection' in err_str or 'chrome' in err_str or 'session' in err_str or 'disconnected' in err_str:
                    print(f"    [!] Chrome error (attempt {attempt+1}/3): {e}")
                    print("    [INFO] Merestart Chrome...")
                    THREADS_DRIVER = None
                    time.sleep(3)
                    _init_driver()
                else:
                    raise
        time.sleep(3)

        # Pastikan tab aktif sesuai target (Top vs Recent; JANGAN klik tab Profile/Profil)
        tab_labels = "['recent', 'terbaru', 'utas baru']" if tab_name == "Recent" else "['top', 'teratas', 'populer']"
        try:
            clicked = THREADS_DRIVER.execute_script(f"""
                const wanted = {tab_labels};
                const tabs = document.querySelectorAll('a, div[role="tab"], span, button');
                for (const tab of tabs) {{
                    const text = (tab.innerText || '').trim().toLowerCase();
                    if (text === 'profiles' || text === 'profile' || text === 'profil') continue;
                    if (wanted.includes(text)) {{
                        tab.click();
                        return true;
                    }}
                }}
                return false;
            """)
            if clicked:
                print(f"    [OK] Tab '{tab_name}' aktif.")
                time.sleep(3.5)
        except Exception:
            pass

    # JavaScript extractor — dijalankan tiap scroll
    collect_data_js = r"""
    const results = [];
    const seen = new Set();
    
    const selectors = [
        'div[data-pressable-container="true"]',
        'article',
        'div[role="article"]',
    ];
    
    let containers = [];
    for (const sel of selectors) {
        containers = document.querySelectorAll(sel);
        if (containers.length >= 2) break;
    }
    
    for (const container of containers) {
        try {
            const fullText = container.innerText.trim();
            if (!fullText || fullText.length < 20) continue;
            
            // === AUTHOR ===
            let author = '';
            const authorLink = container.querySelector('a[href*="/@"]');
            if (authorLink) {
                const href = authorLink.getAttribute('href') || '';
                const match = href.match(/@([\w_.]+)/);
                if (match) author = match[1];
                if (!author) author = authorLink.innerText.trim().replace('@', '');
            }
            // Skip akun Meta AI bot langsung
            if (author && (author.toLowerCase() === 'meta.ai' || author.toLowerCase() === 'metaai')) continue;
            
            // === URL ===
            let postUrl = '';
            const postLink = container.querySelector('a[href*="/post/"]');
            if (postLink) {
                const href = postLink.getAttribute('href') || '';
                postUrl = href.startsWith('http') ? href : 'https://www.threads.net' + href;
                postUrl = postUrl.split('?')[0];
            }
            if (postUrl && postUrl.toLowerCase().includes('/@meta.ai/')) continue;
            
            // === EXPAND MORE ===
            try {
                let moreBtn = container.querySelector('span[role="button"], div[role="button"]');
                if (moreBtn && /^(?:…|\.\.\.)?\s*(more|selengkapnya|see more)/i.test((moreBtn.innerText || '').trim())) {
                    moreBtn.click();
                }
            } catch(e) {}

            // === CONTENT ===
            const spans = container.querySelectorAll('span[dir="auto"]');
            let contentArr = [];
            for (const span of spans) {
                if (span.parentElement && span.parentElement.closest('span[dir="auto"]')) continue;
                
                const t = span.innerText.trim();
                if (!t) continue;
                
                const lowerT = t.toLowerCase();
                const lowerAuthor = author.toLowerCase();
                if (lowerT === lowerAuthor || lowerT === '@' + lowerAuthor) continue;
                if (lowerT === 'terjemahkan' || lowerT === 'translate' || lowerT === 'meta.ai') continue;
                if (lowerT === 'verified' || lowerT === 'terverifikasi') continue;
                if (lowerT.match(/^\d+\s*(hari|jam|menit|detik|minggu|bulan|tahun|h|m|s|w|d|y)s?$/)) continue;
                if (lowerT.match(/^\d{1,2}[\/\-]\d{1,2}[\/\-]\d{2,4}$/)) continue;
                if (/^[\d.,kKmMrRbBjJtT\s]+$/.test(t)) continue;
                if (span.closest('div[role="button"]')) continue;
                
                contentArr.push(t);
            }
            let content = contentArr.join(' ');
            if (!content || content.length < 15) continue;
            
            const contentKey = content.substring(0, 100);
            if (seen.has(contentKey)) continue;
            seen.add(contentKey);

            // === DATE ===
            let dateStr = '';
            const timeEl = container.querySelector('time');
            if (timeEl) {
                dateStr = timeEl.getAttribute('datetime') || timeEl.innerText || '';
            }

            // === ENGAGEMENT METRICS ===
            let likes = 0, replies = 0, shares = 0, reposts = 0, views = 0;
            
            const svgs = container.querySelectorAll('svg');
            for (const svg of svgs) {
                const titleNode = svg.querySelector('title');
                const titleText = (titleNode ? titleNode.textContent : svg.getAttribute('aria-label') || '').toLowerCase();
                if (!titleText) continue;
                
                let btn = svg.closest('div[role="button"]') || svg.closest('div[tabindex="0"]');
                if (!btn) continue;
                
                const rawText = btn.textContent || '';
                let numStr = rawText.toLowerCase().replace(titleText.toLowerCase(), '').trim();
                if (!numStr) continue;
                
                let num = 0;
                const match = numStr.match(/([\d.,]+)\s*(k|m|rb|jt)?/);
                if (match) {
                    let valStr = match[1];
                    if (match[2]) {
                        valStr = valStr.replace(',', '.');
                        num = parseFloat(valStr);
                        if (match[2] === 'k' || match[2] === 'rb') num *= 1000;
                        else if (match[2] === 'm' || match[2] === 'jt') num *= 1000000;
                    } else {
                        valStr = valStr.replace(/[.,]/g, '');
                        num = parseInt(valStr);
                    }
                }
                
                if (titleText.includes('suka') || titleText.includes('like') || titleText.includes('heart')) {
                    if (likes === 0 && !isNaN(num)) likes = num;
                } else if (titleText.includes('komentar') || titleText.includes('repl') || titleText.includes('balas')) {
                    if (replies === 0 && !isNaN(num)) replies = num;
                } else if (titleText.includes('repost') || titleText.includes('utas ulang') || titleText.includes('quote')) {
                    if (reposts === 0 && !isNaN(num)) reposts = num;
                } else if (titleText.includes('bagikan') || titleText.includes('share') || titleText.includes('kirim') || titleText.includes('send')) {
                    if (shares === 0 && !isNaN(num)) shares = num;
                }
            }

            results.push({
                url: postUrl,
                date: dateStr,
                text: content,
                username: author,
                likes: likes,
                views: views,
                reposts: reposts,
                shares: shares,
                replies: replies
            });
        } catch(e) {}
    }
    return results;
    """

    # ========== DUAL-TAB LOOP: TOP -> RECENT (TANPA PROFILE) ==========
    for tab_name, url, is_chronological in tabs_to_scrape:
        if len(all_post_data) >= max_results:
            break

        print(f"    [TAB THREADS] Membuka tab '{tab_name}' untuk keyword '{keyword}'...")
        _navigate_threads(url, tab_name)

        # Tunggu konten muncul atau tangani sesi/kosong
        try:
            WebDriverWait(THREADS_DRIVER, 12).until(
                EC.presence_of_element_located((By.CSS_SELECTOR, 'div[data-pressable-container="true"], article, div[role="article"]'))
            )
        except Exception:
            try:
                body_text = (THREADS_DRIVER.execute_script("return document.body.innerText") or "").lower()
                if "no results" in body_text or "tidak ada hasil" in body_text or "tidak ditemukan" in body_text:
                    print(f"    [INFO] Tab '{tab_name}' kosong (Tidak ada hasil). Lanjut ke tab berikutnya...")
                    continue

                login_keywords = ["masuk untuk melanjutkan", "log in to continue", "login to see"]
                error_keywords = ["something went wrong", "ada yang salah", "try reloading", "kesalahan teknis", "muat ulang", "rate limit"]
                if any(lk in body_text for lk in login_keywords):
                    wait_for_session_or_timeout(
                        f"Sesi Threads meminta login ulang pada tab '{tab_name}'",
                        check_ready_fn=lambda: "/login" not in (THREADS_DRIVER.current_url or "").lower(),
                        max_wait_sec=150,
                    )
                    _navigate_threads(url, tab_name)
                elif any(err in body_text for err in error_keywords):
                    # JANGAN navigasi ke /login saat rate-limit! Cukup auto-cooldown & muat ulang pencarian
                    auto_cooldown_wait(240, reason=f"Threads rate-limit / error sesaat di awal tab '{tab_name}' ('{keyword}')")
                    _navigate_threads(url, tab_name)
            except Exception:
                pass

        time.sleep(2.5)
        try:
            post_count = THREADS_DRIVER.execute_script("""
                const selectors = ['div[data-pressable-container="true"]', 'article', 'div[role="article"]'];
                for (const sel of selectors) {
                    const els = document.querySelectorAll(sel);
                    if (els.length >= 2) return els.length;
                }
                return 0;
            """)
            print(f"    [DEBUG] Tab '{tab_name}' — jumlah post di layar awal: {post_count}")
            if post_count == 0:
                body_text = (THREADS_DRIVER.execute_script("return document.body.innerText") or "").lower()
                if "no results" in body_text or "tidak ada hasil" in body_text:
                    print(f"    [INFO] Tab '{tab_name}' kosong (Tidak ada hasil). Lanjut ke tab berikutnya...")
                    continue
        except Exception:
            pass

        last_height = THREADS_DRIVER.execute_script("return document.body.scrollHeight") or 0
        no_new_count = 0
        max_no_new = 12  # Threads butuh patience ekstra
        date_cutoff_reached = False
        _consecutive_old_batches = 0
        _raw_seen_in_tab = set()  # Reset per tab agar tab Recent bisa melewati post yang sudah muncul di Top

        while len(all_post_data) < max_results:
            try:
                extracted_data = THREADS_DRIVER.execute_script(collect_data_js)
                count_before = len(all_post_data)
                old_in_batch = 0
                after_cutoff_in_batch = 0
                raw_new_in_batch = 0

                for item in (extracted_data or []):
                    post_url = item.get('url', '')
                    username = item.get('username', '')
                    content_text = item.get('text', '')
                    date_str = item.get('date', '')

                    # Wajib memiliki post_url dan username untuk integritas SNA & deduplikasi
                    if not post_url or not str(post_url).strip() or not username or not str(username).strip():
                        continue

                    if post_url not in _raw_seen_in_tab:
                        _raw_seen_in_tab.add(post_url)
                        raw_new_in_batch += 1

                    author_clean = (username or '').lower().strip()
                    if author_clean in ['meta.ai', 'metaai', '@meta.ai'] or 'threads.net/@meta.ai' in post_url.lower():
                        continue

                    # Filter tanggal ketat: hanya simpan post yang terkonfirmasi dalam rentang 1 Jan 2024 - 30 Sep 2026
                    if not date_str:
                        continue
                    if not _is_after_cutoff(date_str):
                        old_in_batch += 1
                        continue
                    after_cutoff_in_batch += 1
                    if not _is_in_ta_window(date_str):
                        continue

                    # Deduplikasi berbasis shortcode kanonik (th:<shortcode>) agar ganti username tidak duplikat
                    dedup_key = canonicalize_url_key(post_url) or post_url
                    if dedup_key in all_post_data or dedup_key in _SEEN_URLS or post_url in _SEEN_URLS:
                        continue
                    all_post_data[dedup_key] = item

                new_count = len(all_post_data) - count_before
                if new_count > 0:
                    print(f"      [{tab_name} Scroll] {len(all_post_data)} Data terkumpul (+{new_count} baru)")
                elif raw_new_in_batch > 0:
                    print(f"      [{tab_name} Scroll] Melewati {raw_new_in_batch} post (sudah ada/di luar tanggal TA), lanjut scroll...")

                # Hanya stop dini berdasarkan batas < 1 Jan 2024 di tab kronologis (Recent), BUKAN di tab Top
                if is_chronological:
                    if old_in_batch > 0 and after_cutoff_in_batch == 0:
                        _consecutive_old_batches += 1
                        if _consecutive_old_batches >= 6:
                            date_cutoff_reached = True
                    elif after_cutoff_in_batch > 0:
                        _consecutive_old_batches = 0

                    if date_cutoff_reached:
                        print(f"    [INFO] Tab '{tab_name}': 6x scroll berturut-turut sudah melewati batas (< 1 Jan 2024). Selesai untuk tab ini.")
                        break

                if new_count == 0 and raw_new_in_batch == 0:
                    no_new_count += 1
                    if no_new_count >= max_no_new:
                        print(f"    [INFO] Tab '{tab_name}' mentok maksimal! {max_no_new}x scroll tanpa post baru.")
                        break
                else:
                    no_new_count = 0

                if len(all_post_data) >= max_results:
                    break

                THREADS_DRIVER.execute_script("window.scrollTo(0, document.body.scrollHeight);")
                time.sleep(random.uniform(2.5, 4.5))

                # Cek error di tengah scroll (Auto-Cooldown tanpa melempar ke /login)
                body_text = (THREADS_DRIVER.execute_script("return document.body.innerText") or "").lower()
                login_keywords = ["masuk untuk melanjutkan", "log in to continue"]
                error_keywords = ["something went wrong", "ada yang salah", "try reloading", "kesalahan teknis", "muat ulang", "rate limit"]
                if len(body_text) < 500 and any(lk in body_text for lk in login_keywords):
                    wait_for_session_or_timeout(
                        f"Threads meminta login di tengah scroll tab '{tab_name}'",
                        check_ready_fn=lambda: "/login" not in (THREADS_DRIVER.current_url or "").lower(),
                        max_wait_sec=150,
                    )
                    _navigate_threads(url, tab_name)
                    continue
                elif len(body_text) < 500 and any(err in body_text for err in error_keywords):
                    auto_cooldown_wait(240, reason=f"Threads rate-limit di tengah scroll tab '{tab_name}' ('{keyword}')")
                    _navigate_threads(url, tab_name)
                    continue

                new_height = THREADS_DRIVER.execute_script("return document.body.scrollHeight")
                if new_height == last_height:
                    time.sleep(2)
                    new_height = THREADS_DRIVER.execute_script("return document.body.scrollHeight")
                    if new_height == last_height:
                        no_new_count += 1
                last_height = new_height

            except KeyboardInterrupt:
                raise
            except Exception as e:
                print(f"    [WARN] Error saat scroll tab '{tab_name}': {e}")
                break

        print(f"    [INFO] Tab '{tab_name}' selesai. Total kumulatif keyword '{keyword}': {len(all_post_data)} data.")

    print(f"    [INFO] Dual-Tab (Top + Recent) Selesai. Total {len(all_post_data)} data post berhasil diekstrak.")

    # Format hasil akhir
    final_data = []
    for item in all_post_data.values():
        date_str = item.get('date', '')
        content = item.get('text', '')
        # Clean single-line
        clean_text = content.replace('\n', ' ').replace('\r', ' ')
        clean_text = re.sub(r'\s+', ' ', clean_text).strip()
        # Hapus sisa UI text
        clean_text = re.sub(r'(?:\s*\d+\s*/\s*\d+[^a-zA-Z0-9]*|\s*Terjemahkan\s*|\s*meta\.ai\s*)$', '', clean_text, flags=re.IGNORECASE).strip()

        if len(clean_text) < 15:
            continue

        post_url = item.get('url', '')
        author = item.get('username', '') or 'Threads_User'

        final_data.append({
            'platform': 'Threads',
            'keyword': keyword,
            'url': post_url,
            'handle': f"@{author}" if author != 'Threads_User' else '',
            'content': clean_text,
            'created_at': _to_wib(date_str),
            'likes': int(item.get('likes', 0)),
            'comments': int(item.get('replies', 0)),
            'reposts': int(item.get('reposts', 0)),
            'shares': int(item.get('shares', 0)),
            'views': int(item.get('views', 0)),
            'scraped_at': datetime.now(WIB).strftime('%Y-%m-%d %H:%M:%S') + ' WIB',
        })
        if post_url:
            _SEEN_URLS.add(post_url)

    print(f"    [OK] {len(final_data)} data post terfilter & bersih.")
    return final_data


# ============================================================
# TEST
# ============================================================
if __name__ == "__main__":
    print("[TEST] Memulai test scrape Threads (Selenium)...")
    data = scrape_threads("makan bergizi gratis", max_results=5)
    print(f"Berhasil ambil {len(data)} data")
    for d in data:
        print(f"  - Likes: {d['likes']}, Comments: {d['comments']}, Handle: {d['handle']}")
        print(f"    Content: {d['content'][:80]}...")
    if THREADS_DRIVER:
        THREADS_DRIVER.quit()
