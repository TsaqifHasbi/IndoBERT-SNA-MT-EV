from cell_02_config import *
from cell_02_config import unwrap_redirect_url, canonicalize_url_key
# ============================================================
# CELL 6: SCRAPER NEWS (Google News RSS + Bing News RSS)
# Tools: feedparser (Ringan, Cepat, Bebas Rate-Limit)
# Target: ~16.000 artikel
# ============================================================

from datetime import datetime, timedelta, timezone
import time
import re
import html
import urllib.parse
# pyrefly: ignore [missing-import]
import feedparser

# Timezone WIB (UTC+7)
WIB = timezone(timedelta(hours=7))

def _parse_date_to_wib(date_str):
    """Parse tanggal dari RSS feed dan konversi ke WIB."""
    try:
        from email.utils import parsedate_to_datetime
        dt = parsedate_to_datetime(date_str)
        dt_wib = dt.astimezone(WIB)
        return dt_wib.strftime("%Y-%m-%d %H:%M:%S WIB")
    except:
        pass
    
    # Fallback: coba format umum
    formats = [
        "%a, %d %b %Y %H:%M:%S %Z",
        "%a, %d %b %Y %H:%M:%S %z",
        "%Y-%m-%dT%H:%M:%S%z",
        "%Y-%m-%dT%H:%M:%SZ",
        "%Y-%m-%d %H:%M:%S",
    ]
    for fmt in formats:
        try:
            dt = datetime.strptime(date_str, fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            dt_wib = dt.astimezone(WIB)
            return dt_wib.strftime("%Y-%m-%d %H:%M:%S WIB")
        except:
            continue
    
    return date_str


def _clean_title(title, pub_name=""):
    """Bersihkan judul dari nama publisher yang menempel di akhir."""
    if not title:
        return title
    # Hapus " - Publisher" di akhir judul
    if pub_name and title.endswith(f" - {pub_name}"):
        title = title[: -(len(f" - {pub_name}"))].strip()
    elif " - " in title:
        parts = title.rsplit(" - ", 1)
        # Hanya hapus jika bagian terakhir pendek (nama publisher)
        if len(parts) > 1 and len(parts[1]) < 50:
            title = parts[0].strip()
    return title


def _scrape_google_news(keyword, max_results=100, since="2024-01-01", until="2026-09-30"):
    """Scrape dari Google News RSS Feed dengan filter tanggal presisi."""
    results = []
    seen_urls = set()

    try:
        s_val = since or os.environ.get('SCRAPE_SINCE') or '2024-01-01'
        u_val = until or os.environ.get('SCRAPE_UNTIL') or '2026-09-30'
        u_exclusive = '2026-10-01' if u_val == '2026-09-30' else u_val
        
        if 'after:' not in keyword and 'before:' not in keyword:
            effective_kw = f"{keyword} after:{s_val} before:{u_exclusive}"
        else:
            effective_kw = keyword

        query = urllib.parse.quote(effective_kw)
        rss_url = f"https://news.google.com/rss/search?q={query}&hl=id&gl=ID&ceid=ID:id"
        
        feed = feedparser.parse(rss_url)
        
        for idx, entry in enumerate(feed.entries):
            raw_link = entry.get("link", "")
            url = unwrap_redirect_url(raw_link) or raw_link
            title = entry.get("title", "")
            
            ckey = canonicalize_url_key(url) or url
            if ckey in seen_urls or not title:
                continue
            seen_urls.add(ckey)
            
            # Ambil nama publisher
            pub_name = ""
            source_obj = getattr(entry, "source", None)
            if source_obj and hasattr(source_obj, "get"):
                pub_name = source_obj.get("title", "")
            elif isinstance(source_obj, dict):
                pub_name = source_obj.get("title", "")
            
            if not pub_name and " - " in title:
                parts = title.rsplit(" - ", 1)
                if len(parts) > 1 and len(parts[1]) < 50:
                    pub_name = parts[1].strip()
            
            if not pub_name:
                pub_name = "Berita Online"
            
            # Bersihkan judul
            clean = _clean_title(title, pub_name)
            
            # Handle
            handle_name = f"@{pub_name.lower().replace(' ', '').replace('.', '_')}"
            
            # Parse tanggal ke WIB
            raw_date = entry.get("published", "")
            if not raw_date:
                continue
            created_at = _parse_date_to_wib(raw_date)
            
            # FILTER TANGGAL: 1 Januari 2024 - 30 September 2026
            if created_at < "2024-01-01 00:00:00 WIB" or created_at > "2026-09-30 23:59:59 WIB":
                continue
            
            # Bersihkan summary
            summary = entry.get("summary", "")
            summary = re.sub(r'<[^>]+>', '', summary).strip()
            summary = html.unescape(summary)
            
            results.append({
                "post_id": f"news_google_{idx}_{abs(hash(url)) % 1000000}",
                "platform": "News",
                "source": "Google News",
                "author": pub_name,
                "handle": handle_name,
                "content": clean,
                "description": summary[:1000] if summary else "",
                "created_at": created_at,
                "url": url,
                "keyword": keyword,
                "scraped_at": datetime.now(WIB).strftime("%Y-%m-%d %H:%M:%S WIB")
            })
            
    except Exception as e:
        print(f"      [!] Google News error: {str(e)[:80]}")

    return results


def _scrape_bing_news(keyword, max_results=100):
    """Scrape dari Bing News RSS Feed."""
    results = []
    seen_urls = set()

    try:
        query = urllib.parse.quote(keyword)
        # Bing News RSS - format=rss, cc=ID untuk Indonesia
        rss_url = f"https://www.bing.com/news/search?q={query}&format=rss&cc=ID&setlang=id"
        
        feed = feedparser.parse(rss_url)
        
        for idx, entry in enumerate(feed.entries):
            raw_link = entry.get("link", "")
            url = unwrap_redirect_url(raw_link) or raw_link
            title = entry.get("title", "")
            
            ckey = canonicalize_url_key(url) or url
            if ckey in seen_urls or not title:
                continue
            seen_urls.add(ckey)
            
            # Publisher dari news_source (khusus Bing) atau title
            pub_name = entry.get("news_source", "")
            
            if not pub_name and " - " in title:
                parts = title.rsplit(" - ", 1)
                if len(parts) > 1 and len(parts[1]) < 50:
                    pub_name = parts[1].strip()
            
            if not pub_name:
                pub_name = "Berita Online"
            
            # Bersihkan judul
            clean = _clean_title(title, pub_name)
            
            # Handle
            handle_name = f"@{pub_name.lower().replace(' ', '').replace('.', '_')}"
            
            # Parse tanggal ke WIB
            raw_date = entry.get("published", "")
            if not raw_date:
                continue
            created_at = _parse_date_to_wib(raw_date)
            
            # FILTER TANGGAL: 1 Januari 2024 - 30 September 2026
            if created_at < "2024-01-01 00:00:00 WIB" or created_at > "2026-09-30 23:59:59 WIB":
                continue
            
            # Description
            summary = entry.get("summary", entry.get("description", ""))
            summary = re.sub(r'<[^>]+>', '', summary).strip()
            summary = html.unescape(summary)
            
            results.append({
                "post_id": f"news_bing_{idx}_{abs(hash(url)) % 1000000}",
                "platform": "News",
                "source": "Bing News",
                "author": pub_name,
                "handle": handle_name,
                "content": clean,
                "description": summary[:1000] if summary else "",
                "created_at": created_at,
                "url": url,
                "keyword": keyword,
                "scraped_at": datetime.now(WIB).strftime("%Y-%m-%d %H:%M:%S WIB")
            })
            
    except Exception as e:
        print(f"      [!] Bing News error: {str(e)[:80]}")

    return results


def scrape_news(keyword, max_results=50000):
    """
    Scrape berita dari Google News RSS + Bing News RSS dengan ekspansi
    portal dan rentang tanggal jika target kuota > 100 data.
    """
    seen = set()
    seen_title_keys = set()
    unique = []

    def _add_entries(entries):
        nonlocal unique
        for r in entries:
            raw_u = r.get("url", "")
            u = unwrap_redirect_url(raw_u) or raw_u
            r["url"] = u
            ckey = canonicalize_url_key(u) or u
            norm_pub = re.sub(r"[^a-z0-9]", "", str(r.get("author", "")).lower())
            norm_ttl = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", str(r.get("content", "")).lower())).strip()
            tkey = f"{norm_pub}||{norm_ttl}" if len(norm_ttl) >= 15 else ""
            if u and ckey not in seen and (not tkey or tkey not in seen_title_keys):
                seen.add(ckey)
                if tkey:
                    seen_title_keys.add(tkey)
                unique.append(r)
                if len(unique) >= max_results:
                    return True
        return False

    # 1. PENCARIAN DASAR (Google News + Bing News)
    base_google = _scrape_google_news(keyword, max_results=min(max_results, 100))
    if _add_entries(base_google):
        return unique

    base_bing = _scrape_bing_news(keyword, max_results=min(max_results, 100))
    if _add_entries(base_bing):
        return unique

    # Jika target <= 100 atau kuota sudah terpenuhi, kembalikan langsung
    if len(unique) >= max_results or max_results <= 100:
        return unique

    # 2. EKSPANSI VIA MEDIA PORTAL NASIONAL & OTOMOTIF UTAMA
    portals = [
        "kompas.com", "detik.com", "tempo.co", "kumparan.com", "liputan6.com",
        "antaranews.com", "cnnindonesia.com", "cnbcindonesia.com", "bisnis.com",
        "tribunnews.com", "gridoto.com", "oto.detik.com", "suara.com", "jawapos.com",
        "sindonews.com", "republika.co.id", "katadata.co.id", "kontan.co.id",
        "otodriver.com", "viva.co.id", "merdeka.com", "idntimes.com", "tirto.id",
        "medcom.id", "okezone.com", "inews.id", "beritasatu.com", "disway.id"
    ]

    for p in portals:
        # Portal x tahun: tiap kombinasi punya kuota 100 artikel sendiri di Google News RSS
        for y_s, y_e in [("2024-01-01", "2025-01-01"), ("2025-01-01", "2026-01-01"), ("2026-01-01", "2026-10-01")]:
            portal_query = f"{keyword} site:{p} after:{y_s} before:{y_e}"
            portal_results = _scrape_google_news(portal_query, max_results=100)
            if _add_entries(portal_results):
                return unique
            time.sleep(0.15)

    if len(unique) >= max_results:
        return unique

    # 3. EKSPANSI RENTANG TANGGAL ADAPTIF (Time Window Slicing 1 Jan 2024 - 30 Sep 2026)
    # Google News RSS maksimal 100 artikel per query. Rentang dipecah per BULAN;
    # bulan yang "mentok" (>= 90 artikel) dipecah lagi per MINGGU agar tidak ada yang terlewat.
    from cell_02_config import generate_time_windows, split_window, exclusive_end
    queue = [(s, e, 'month') for s, e in generate_time_windows('month')]
    while queue:
        start_d, end_d, gran = queue.pop(0)
        date_query = f"{keyword} after:{start_d} before:{exclusive_end(end_d)}"
        date_results = _scrape_google_news(date_query, max_results=100)
        if len(date_results) >= 90 and gran == 'month':
            print(f"      [NEWS SATURATED] {start_d}..{end_d}: {len(date_results)} artikel. Pecah per minggu...")
            queue = [(s, e, 'week') for s, e in split_window(start_d, end_d, 'week')] + queue
        if _add_entries(date_results):
            return unique
        time.sleep(0.15)

    # 4. EKSPANSI BING PAGINATION
    for offset in range(11, 200, 20):
        try:
            q_enc = urllib.parse.quote(keyword)
            rss_url = f"https://www.bing.com/news/search?q={q_enc}&format=rss&cc=ID&setlang=id&first={offset}"
            feed = feedparser.parse(rss_url)
            bing_page = []
            for idx, entry in enumerate(feed.entries):
                raw_u = entry.get("link", "")
                u = unwrap_redirect_url(raw_u) or raw_u
                t = entry.get("title", "")
                if not u or not t: continue
                clean = _clean_title(t)
                created_at = _parse_date_to_wib(entry.get("published", ""))
                # Filter tanggal 1 Jan 2024 s.d. 30 Sep 2026
                if created_at < "2024-01-01 00:00:00 WIB" or created_at > "2026-09-30 23:59:59 WIB":
                    continue
                bing_page.append({
                    "post_id": f"news_bing_p_{offset}_{idx}_{abs(hash(u)) % 1000000}",
                    "platform": "News",
                    "source": "Bing News",
                    "author": entry.get("news_source", "Berita Online"),
                    "handle": "@beritaonline",
                    "content": clean,
                    "description": entry.get("summary", "")[:1000],
                    "created_at": created_at,
                    "url": u,
                    "keyword": keyword,
                    "scraped_at": datetime.now(WIB).strftime("%Y-%m-%d %H:%M:%S WIB")
                })
            if _add_entries(bing_page):
                return unique
            time.sleep(0.15)
        except Exception:
            pass

    return unique


# ============================================================
# KEYWORD EKSPANSI OTOMATIS UNTUK NEWS
# Keyword tambahan khusus News untuk menaikkan kuantitas
# ============================================================
NEWS_EXTRA_KEYWORDS = {
    "Elektrifikasi_Kendaraan": [
        "ekosistem kendaraan listrik Indonesia", "SPKLU PLN terbaru", "antrean SPKLU mudik",
        "hilirisasi baterai kendaraan listrik", "pabrik baterai EV Indonesia", "regulasi KBLBB",
        "tarif charging SPKLU", "daur ulang baterai kendaraan listrik", "emisi kendaraan listrik PLTU",
    ],
    "Mobil_Listrik": [
        "insentif PPN DTP mobil listrik", "penjualan mobil listrik GIIAS", "harga bekas mobil listrik",
        "pajak tahunan mobil listrik", "BYD Indonesia mobil listrik", "Wuling mobil listrik Indonesia",
        "Hyundai Ioniq Indonesia", "mobil listrik banjir korsleting", "baterai mobil listrik garansi",
    ],
    "Motor_Listrik": [
        "kuota subsidi motor listrik 7 juta", "SISAPIRa subsidi motor listrik", "bengkel konversi motor listrik",
        "motor listrik ojek online", "baterai swap motor listrik", "motor listrik Gesits Alva Polytron",
        "keluhan motor listrik", "jarak tempuh motor listrik", "insentif konversi motor bensin ke listrik",
    ],
}


# ============================================================
# TEST (hanya jika dijalankan langsung)
# ============================================================
if __name__ == "__main__":
    print("[TEST] Menguji News scraper (Google + Bing)...")
    test = scrape_news("elektrifikasi kendaraan", max_results=5)
    print(f"[OK] News: {len(test)} artikel ditemukan")
    for t in test:
        src = t.get('source', '?')
        print(f"   [{src}] {t['content'][:60]}...")
        print(f"      Publisher: {t['author']} | Handle: {t['handle']} | Tanggal: {t['created_at']}")
