"""
Skrip otomasi browser (Playwright) untuk mengambil data usaha dari Google Maps
di seluruh kota/kabupaten di Indonesia, lalu menyimpannya ke file Excel (.xlsx).

Catatan penting:
- Gunakan secara wajar (dengan jeda antar permintaan).
- Skrip ini TIDAK melakukan bypass CAPTCHA atau anti-bot. Jika Google
  menampilkan verifikasi/CAPTCHA, skrip akan berhenti/menunggu agar Anda bisa
  menanganinya sendiri di jendela browser.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import signal
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote_plus

_THIS_DIR = str(Path(__file__).resolve().parent)
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

from playwright.sync_api import Page, TimeoutError as PlaywrightTimeoutError, sync_playwright

from browser_utils import find_system_browser
from cities_indonesia import city_slug, resolve_city
from excel_export import export_to_csv, export_to_excel
from geo_indonesia import (
    check_area,
    extract_coords_from_url,
    extract_kecamatan_kelurahan,
)

END_OF_LIST_MARKERS = (
    "Anda telah mencapai akhir daftar",
    "You've reached the end of the list",
)


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Ambil data usaha Google Maps seluruh kota di Indonesia ke Excel."
    )
    parser.add_argument(
        "-c",
        "--city",
        type=str,
        default="Jakarta",
        help='Nama kota/kabupaten di Indonesia (default: "Jakarta"), contoh: -c "Bandung" atau -c "Surabaya".',
    )
    parser.add_argument(
        "-k",
        "--keywords",
        nargs="+",
        required=True,
        help='Satu atau lebih kata kunci usaha, contoh: -k "cafe" "bengkel motor" "apotek"',
    )
    parser.add_argument(
        "-r",
        "--radius-km",
        type=float,
        default=5.0,
        help="Radius maksimal di luar batas kota dalam km (default: 5.0).",
    )
    parser.add_argument(
        "--multi-area",
        action="store_true",
        help=(
            "Telusuri beberapa titik grid di dalam kota dan wilayah sekitar "
            "agar cakupan hasil jauh lebih lengkap."
        ),
    )
    parser.add_argument(
        "--max-per-area",
        type=int,
        default=60,
        help="Batas maksimal kartu hasil yang dikumpulkan per kata kunci per titik area (default: 60).",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=str,
        default="",
        help="Nama file output Excel (default: hasil_gmaps_<kota>_YYYYMMDD_HHMMSS.xlsx).",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        help="Jalankan browser tanpa tampilan GUI (default: tampil agar mudah dipantau).",
    )
    parser.add_argument(
        "--delay-min",
        type=float,
        default=1.5,
        help="Jeda minimum antar halaman detail dalam detik (default: 1.5).",
    )
    parser.add_argument(
        "--delay-max",
        type=float,
        default=3.0,
        help="Jeda maksimum antar halaman detail dalam detik (default: 3.0).",
    )
    parser.add_argument(
        "--only-wa",
        action="store_true",
        help="Hanya simpan usaha yang memiliki nomor atau tautan WhatsApp.",
    )
    parser.add_argument(
        "--skip-closed",
        action="store_true",
        help="Lewati usaha yang berstatus Tutup permanen.",
    )
    parser.add_argument(
        "--min-rating",
        type=float,
        default=0.0,
        help="Rating minimum usaha yang disimpan (0 = semua rating).",
    )
    parser.add_argument(
        "--min-reviews",
        type=int,
        default=0,
        help="Jumlah ulasan minimum usaha yang disimpan (0 = semua).",
    )
    parser.add_argument(
        "--export-format",
        choices=("both", "excel", "csv"),
        default="both",
        help="Format berkas hasil: both (Excel + CSV), excel, atau csv.",
    )
    parser.add_argument(
        "--stop-file",
        type=str,
        default="",
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--no-window",
        action="store_true",
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--live-json",
        type=str,
        default="",
        help=argparse.SUPPRESS,
    )
    return parser.parse_args(argv)


def _enable_windows_no_console() -> None:
    """
    Cegah Playwright (node.exe) dan subproses lain memunculkan jendela hitam CMD/konsol
    pada Windows saat scraper dijalankan dari mode web lokal (tanpa CMD).
    """
    if os.name != "nt":
        return
    create_no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    create_new_console = getattr(subprocess, "CREATE_NEW_CONSOLE", 0x00000010)
    orig_init = subprocess.Popen.__init__

    if getattr(orig_init, "_gmaps_no_console_patched", False):
        return

    def _patched_init(self: Any, *args: Any, **kwargs: Any) -> None:
        flags = kwargs.get("creationflags", 0) or 0
        if not (flags & create_new_console):
            kwargs["creationflags"] = flags | create_no_window
        orig_init(self, *args, **kwargs)

    setattr(_patched_init, "_gmaps_no_console_patched", True)
    subprocess.Popen.__init__ = _patched_init  # type: ignore[method-assign]


_STOP_FILE: Optional[Path] = None


def check_stop_requested() -> None:
    """Hentikan scraping secara bersih jika file sinyal berhenti dibuat oleh Web UI."""
    if _STOP_FILE is not None and _STOP_FILE.exists():
        raise KeyboardInterrupt()


def human_sleep(min_s: float, max_s: float) -> None:
    if max_s < min_s:
        max_s = min_s
    remaining = random.uniform(min_s, max_s)
    while remaining > 0:
        check_stop_requested()
        step = min(remaining, 0.25)
        time.sleep(step)
        remaining -= step


def clean_text(text: Optional[str]) -> str:
    if not text:
        return ""
    # Buang karakter ikon Material (Private Use Area) jika terbawa dari inner_text
    cleaned = re.sub(r"[\ue000-\uf8ff]", "", text)
    return re.sub(r"\s+", " ", cleaned).strip()


def strip_label_prefix(text: str, prefixes: tuple[str, ...]) -> str:
    cleaned = clean_text(text)
    for prefix in prefixes:
        if cleaned.lower().startswith(prefix.lower()):
            return cleaned[len(prefix) :].strip()
    return cleaned


def normalize_phone(raw_phone: str) -> str:
    """Bersihkan karakter ikon/whitespace namun tetap mempertahankan format nomor."""
    phone = clean_text(raw_phone)
    phone = strip_label_prefix(phone, ("Telepon:", "Phone:", "tel:"))
    phone = re.sub(r"[^\d+\-() ]+", "", phone).strip()
    return re.sub(r"\s+", " ", phone)


def build_whatsapp_link(raw_phone: str) -> str:
    """
    Buat tautan klik WhatsApp (https://wa.me/628...) dari nomor HP Indonesia.

    Mengembalikan string kosong jika nomor kosong, nomor telepon rumah/kantor
    (seperti kode area 0281), atau nomor bebas pulsa (0800/0804/0807/0809).
    """
    if not raw_phone:
        return ""
    digits = re.sub(r"\D+", "", raw_phone)
    if not digits:
        return ""

    # Abaikan nomor bebas pulsa / layanan khusus
    if digits.startswith(("0800", "0804", "0807", "0809", "62800", "62804", "62807", "62809")):
        return ""

    if digits.startswith("08"):
        digits = "62" + digits[1:]
    elif digits.startswith("8") and 9 <= len(digits) <= 13:
        digits = "62" + digits
    elif not digits.startswith("628"):
        return ""

    # Nomor seluler Indonesia umumnya 11-15 digit dalam format 628...
    if not (11 <= len(digits) <= 15):
        return ""

    return f"https://wa.me/{digits}"


def extract_wa_number(link_whatsapp: str, raw_phone: str = "") -> str:
    """Ambil nomor WhatsApp bersih dalam format angka 628... (siap impor WA Blast/CRM)."""
    if link_whatsapp:
        m = re.search(r"wa\.me/(\d{10,15})", link_whatsapp)
        if m:
            return m.group(1)
        m_phone = re.search(r"[?&]phone=(\d{10,15})", link_whatsapp)
        if m_phone:
            return m_phone.group(1)
    if raw_phone:
        wa_url = build_whatsapp_link(raw_phone)
        if wa_url:
            return wa_url.rsplit("/", 1)[-1]
    return ""


def parse_rating(raw: str) -> Optional[float]:
    """Ekstrak nilai rating bintang (1.0 - 5.0) dari teks Indonesia atau Inggris."""
    text = clean_text(raw)
    if not text:
        return None
    m = re.search(r"\b([1-5](?:[.,]\d)?)\b", text)
    if not m:
        return None
    try:
        val = float(m.group(1).replace(",", "."))
        if 1.0 <= val <= 5.0:
            return round(val, 1)
    except ValueError:
        return None
    return None


def parse_review_count(raw: str) -> Optional[int]:
    """Ekstrak jumlah ulasan (integer) dari teks seperti '(1.240)', '1,240 reviews', atau '85 ulasan'."""
    text = clean_text(raw)
    if not text:
        return None
    # Utamakan pola di dalam tanda kurung atau dekat kata ulasan/review
    for pattern in (
        r"\(\s*([0-9][0-9.,]*)\s*\)",
        r"([0-9][0-9.,]*)\s*(?:ulasan|reviews?|pengulas)",
        r"^\s*([0-9][0-9.,]*)\s*$",
    ):
        m = re.search(pattern, text, re.IGNORECASE)
        if m:
            digits = re.sub(r"[^\d]", "", m.group(1))
            if digits:
                return int(digits)
    return None


def detect_operational_status(text: str) -> str:
    """Deteksi status operasional usaha dari teks panel detail Google Maps."""
    low = clean_text(text).lower()
    if "tutup permanen" in low or "permanently closed" in low:
        return "Tutup permanen"
    if "tutup sementara" in low or "temporarily closed" in low:
        return "Tutup sementara"
    return "Aktif"


def passes_builtin_filters(
    row: dict[str, Any],
    only_wa: bool = False,
    skip_closed: bool = False,
    min_rating: float = 0.0,
    min_reviews: int = 0,
) -> tuple[bool, str]:
    """Periksa apakah satu data usaha lolos filter bawaan yang dipilih pengguna."""
    if skip_closed and row.get("status_operasional") == "Tutup permanen":
        return False, "tutup permanen"
    if only_wa and not (str(row.get("link_whatsapp") or "").strip() or str(row.get("nomor_wa") or "").strip()):
        return False, "tanpa WhatsApp"
    if min_rating > 0:
        rating_val = row.get("rating")
        if not isinstance(rating_val, (int, float)) or float(rating_val) < min_rating:
            return False, f"rating < {min_rating:g}"
    if min_reviews > 0:
        rev_val = row.get("jumlah_ulasan")
        if not isinstance(rev_val, int) or rev_val < min_reviews:
            return False, f"ulasan < {min_reviews}"
    return True, ""


SOCIAL_DOMAINS = (
    "instagram.com",
    "facebook.com",
    "fb.com",
    "tiktok.com",
    "linktr.ee",
    "bio.site",
    "beacons.ai",
    "youtube.com",
    "youtu.be",
    "x.com",
    "twitter.com",
    "linkedin.com",
    "tokopedia.com",
    "shopee.co.id",
)


def canonical_place_key(url: str, nama: str = "", alamat: str = "") -> str:
    """Buat kunci unik untuk deduplikasi tempat."""
    cid_match = re.search(r"0x[0-9a-f]+:0x[0-9a-f]+", url, re.IGNORECASE)
    if cid_match:
        return f"cid:{cid_match.group(0).lower()}"

    place_id_match = re.search(r"!19s(ChIJ[A-Za-z0-9_-]+)", url)
    if place_id_match:
        return f"pid:{place_id_match.group(1)}"

    slug_match = re.search(r"/maps/place/([^/]+)", url)
    if slug_match:
        return f"slug:{slug_match.group(1).lower()}"

    return f"txt:{clean_text(nama).lower()}|{clean_text(alamat).lower()}"


def build_search_url(
    keyword: str,
    lat: Optional[float],
    lng: Optional[float],
    zoom: int = 14,
    append_city: bool = True,
    city_name: str = "Jakarta",
) -> str:
    query = keyword.strip()
    clean_city = re.sub(r"\s*\([^)]*\)", "", city_name or "").strip() or "Indonesia"
    need_city = append_city or (lat is None or lng is None)
    if need_city and clean_city.lower() not in query.lower():
        query = f"{query} {clean_city}"
    if lat is not None and lng is not None:
        return f"https://www.google.com/maps/search/{quote_plus(query)}/@{lat},{lng},{zoom}z?hl=id"
    return f"https://www.google.com/maps/search/{quote_plus(query)}?hl=id"


def is_verification_page(page: Page) -> bool:
    if "/sorry/" in page.url.lower():
        return True
    try:
        body = page.locator("body").inner_text(timeout=1500).lower()
        return "unusual traffic" in body or "lalu lintas tidak biasa" in body
    except Exception:
        return False


def handle_cookie_consent(page: Page) -> None:
    """Klik tombol persetujuan cookie jika muncul di awal."""
    for label in ("Terima semua", "Accept all", "Setuju"):
        btn = page.get_by_role("button", name=re.compile(f"^{re.escape(label)}$", re.I))
        try:
            if btn.first.is_visible(timeout=1500):
                btn.first.click()
                time.sleep(1.0)
                return
        except Exception:
            continue


def wait_if_blocked(page: Page, headless: bool) -> bool:
    """
    Jika halaman verifikasi/CAPTCHA muncul, beri tahu pengguna dan jangan
    melakukan bypass otomatis.
    Returns True jika proses dapat dilanjutkan, False jika harus berhenti.
    """
    if not is_verification_page(page):
        return True

    print("\n[PERINGATAN] Google menampilkan halaman verifikasi/CAPTCHA.")
    if headless:
        print("Mode headless aktif, jadi skrip dihentikan agar data yang sudah terkumpul tetap tersimpan.")
        return False

    try:
        input(
            "Silakan selesaikan secara manual di jendela browser (atau tekan Ctrl+C untuk berhenti), "
            "lalu tekan ENTER di sini untuk melanjutkan..."
        )
    except (EOFError, KeyboardInterrupt):
        return False
    return not is_verification_page(page)


def collect_place_urls(
    page: Page,
    search_url: str,
    max_per_area: int,
    headless: bool,
) -> list[str]:
    """Buka halaman pencarian Google Maps, scroll daftar hasil, lalu kumpulkan URL tempat."""
    print(f"  Membuka: {search_url}")
    page.goto(search_url, wait_until="domcontentloaded", timeout=45000)
    time.sleep(2.5)
    handle_cookie_consent(page)

    if not wait_if_blocked(page, headless):
        raise RuntimeError("Dihentikan karena halaman verifikasi Google.")

    # Jika Google langsung mengarahkan ke satu tempat spesifik (bukan daftar)
    if "/maps/place/" in page.url:
        return [page.url]

    feed = page.locator('div[role="feed"]').first
    try:
        feed.wait_for(state="visible", timeout=15000)
    except PlaywrightTimeoutError:
        print("  [INFO] Panel daftar hasil tidak ditemukan (mungkin hasil kosong atau hanya 1 tempat).")
        return [page.url] if "/maps/place/" in page.url else []

    collected: list[str] = []
    seen_keys: set[str] = set()
    stagnant_scrolls = 0

    while len(collected) < max_per_area and stagnant_scrolls < 6:
        anchors = page.locator('div[role="feed"] a[href*="/maps/place/"]')
        count_before = len(collected)

        total_anchors = anchors.count()
        for i in range(total_anchors):
            href = anchors.nth(i).get_attribute("href")
            if not href:
                continue
            key = canonical_place_key(href)
            if key not in seen_keys:
                seen_keys.add(key)
                collected.append(href)
                if len(collected) >= max_per_area:
                    break

        # Cek akhir daftar
        try:
            feed_text = feed.inner_text(timeout=2000)
            if any(marker in feed_text for marker in END_OF_LIST_MARKERS):
                break
        except Exception:
            pass

        if len(collected) == count_before:
            stagnant_scrolls += 1
        else:
            stagnant_scrolls = 0

        # Scroll feed ke bawah
        try:
            feed.evaluate("el => el.scrollBy(0, el.scrollHeight)")
        except Exception:
            break
        human_sleep(1.2, 2.0)

    print(f"  Terkumpul {len(collected)} tautan tempat dari area ini.")
    return collected


def extract_place_detail(
    page: Page,
    place_url: str,
    headless: bool,
    city_name: str = "Jakarta",
) -> Optional[dict[str, Any]]:
    """Buka halaman detail satu tempat dan ambil nama, alamat, kecamatan/kelurahan, telepon, WA, link, koordinat."""
    try:
        page.goto(place_url, wait_until="domcontentloaded", timeout=45000)
    except PlaywrightTimeoutError:
        print(f"    [LEWATI] Timeout memuat {place_url}")
        return None

    time.sleep(1.8)
    handle_cookie_consent(page)

    if not wait_if_blocked(page, headless):
        raise RuntimeError("Dihentikan karena halaman verifikasi Google.")

    # Tunggu judul tempat muncul
    nama = ""
    try:
        heading = page.locator("h1.DUwDvf").first
        heading.wait_for(state="visible", timeout=10000)
        nama = clean_text(heading.inner_text())
    except PlaywrightTimeoutError:
        try:
            nama = clean_text(page.locator("h1").first.inner_text(timeout=3000))
        except Exception:
            pass

    if not nama:
        return None

    # Kategori asli Google Maps (mis. Kedai Kopi, Klinik Gigi, Bengkel Motor)
    kategori_gmaps = ""
    try:
        cat_btn = page.locator("button.DkEaL").first
        if cat_btn.count() > 0:
            kategori_gmaps = clean_text(cat_btn.inner_text(timeout=1500))
    except Exception:
        pass

    # Rating & jumlah ulasan
    rating: Optional[float] = None
    jumlah_ulasan: Optional[int] = None
    try:
        rating_box = page.locator("div.F7nice").first
        if rating_box.count() > 0:
            box_txt = clean_text(rating_box.inner_text(timeout=1500))
            rating = parse_rating(box_txt)
            jumlah_ulasan = parse_review_count(box_txt)
            if jumlah_ulasan is None:
                rev_el = rating_box.locator('span[aria-label*="ulasan"], span[aria-label*="review"]').first
                if rev_el.count() > 0:
                    jumlah_ulasan = parse_review_count(rev_el.get_attribute("aria-label") or "")
    except Exception:
        pass

    if rating is None:
        try:
            star_el = page.locator(
                'span[role="img"][aria-label*="bintang"], span[role="img"][aria-label*="star"]'
            ).first
            if star_el.count() > 0:
                rating = parse_rating(star_el.get_attribute("aria-label") or "")
        except Exception:
            pass

    if jumlah_ulasan is None:
        try:
            rev_btn = page.locator('button[aria-label*="ulasan"], button[aria-label*="review"]').first
            if rev_btn.count() > 0:
                jumlah_ulasan = parse_review_count(
                    (rev_btn.get_attribute("aria-label") or "") + " " + (rev_btn.inner_text(timeout=1000) or "")
                )
        except Exception:
            pass

    # Status operasional (Aktif / Tutup sementara / Tutup permanen)
    status_operasional = "Aktif"
    try:
        main_panel = page.locator('div[role="main"]').first
        if main_panel.count() > 0:
            panel_head = main_panel.inner_text(timeout=1500)[:900]
            status_operasional = detect_operational_status(panel_head)
    except Exception:
        pass

    # Alamat
    alamat = ""
    addr_btn = page.locator('button[data-item-id="address"]').first
    try:
        if addr_btn.count() > 0:
            aria = addr_btn.get_attribute("aria-label") or ""
            txt = addr_btn.inner_text(timeout=2000) or ""
            alamat = strip_label_prefix(aria or txt, ("Alamat:", "Address:"))
            if not alamat:
                alamat = strip_label_prefix(txt, ("Alamat:", "Address:"))
    except Exception:
        pass

    # Plus code / locality (fallback tambahan jika alamat tidak memuat kelurahan/kecamatan)
    oloc_text = ""
    oloc_btn = page.locator('button[data-item-id="oloc"]').first
    try:
        if oloc_btn.count() > 0:
            aria = oloc_btn.get_attribute("aria-label") or ""
            txt = oloc_btn.inner_text(timeout=1500) or ""
            oloc_text = strip_label_prefix(aria or txt, ("Kode plus:", "Plus code:"))
            if not oloc_text:
                oloc_text = strip_label_prefix(txt, ("Kode plus:", "Plus code:"))
    except Exception:
        pass

    admin_area = extract_kecamatan_kelurahan(
        alamat,
        fallback_text=oloc_text,
        city_name=city_name,
    )

    # Nomor telepon
    telepon = ""
    phone_btn = page.locator('button[data-item-id^="phone:tel:"]').first
    try:
        if phone_btn.count() > 0:
            item_id = phone_btn.get_attribute("data-item-id") or ""
            aria = phone_btn.get_attribute("aria-label") or ""
            txt = phone_btn.inner_text(timeout=2000) or ""
            if aria:
                telepon = normalize_phone(aria)
            elif txt:
                telepon = normalize_phone(txt)
            elif item_id.startswith("phone:tel:"):
                telepon = normalize_phone(item_id[len("phone:tel:") :])
    except Exception:
        pass

    # Situs web / media sosial & tautan WhatsApp
    website = ""
    link_whatsapp = build_whatsapp_link(telepon)
    web_link = page.locator('a[data-item-id="authority"]').first
    try:
        if web_link.count() > 0:
            href = (web_link.get_attribute("href") or "").strip()
            if href:
                href_low = href.lower()
                is_wa_url = any(
                    host in href_low for host in ("wa.me/", "api.whatsapp.com/", "whatsapp.com/send")
                )
                if is_wa_url:
                    if not link_whatsapp:
                        link_whatsapp = href
                else:
                    website = href
    except Exception:
        pass

    # Fallback cari tautan media sosial pada panel detail jika kolom situs web belum terisi
    if not website:
        try:
            anchors = page.locator('div[role="main"] a[href^="http"]')
            total_a = min(anchors.count(), 25)
            for i in range(total_a):
                href = (anchors.nth(i).get_attribute("href") or "").strip()
                href_low = href.lower()
                if any(dom in href_low for dom in SOCIAL_DOMAINS):
                    website = href
                    break
        except Exception:
            pass

    nomor_wa = extract_wa_number(link_whatsapp, telepon)

    # Beri waktu sedikit agar URL diperbarui dengan koordinat @lat,lng
    final_url = page.url
    lat, lng = extract_coords_from_url(final_url)
    if lat is None or lng is None:
        time.sleep(1.0)
        final_url = page.url
        lat, lng = extract_coords_from_url(final_url)
    if lat is None or lng is None:
        # Fallback ke URL awal dari kartu daftar
        lat, lng = extract_coords_from_url(place_url)

    return {
        "nama_usaha": nama,
        "kategori_gmaps": kategori_gmaps,
        "rating": rating,
        "jumlah_ulasan": jumlah_ulasan,
        "status_operasional": status_operasional,
        "alamat": alamat,
        "kecamatan": admin_area.kecamatan,
        "kelurahan": admin_area.kelurahan,
        "nomor_telepon": telepon,
        "nomor_wa": nomor_wa,
        "link_whatsapp": link_whatsapp,
        "website": website,
        "link_gmaps": final_url,
        "latitude": lat,
        "longitude": lng,
    }


def _write_live_snapshot(
    live_path: Optional[Path],
    city_name: str,
    provinsi: str,
    keywords: list[str],
    included_rows: list[dict[str, Any]],
    excluded_rows: list[dict[str, Any]],
    area_series: list[dict[str, Any]],
    current_area: str = "",
) -> None:
    if live_path is None:
        return
    try:
        kec_counts = Counter(
            (r.get("kecamatan") or "Lainnya").strip() or "Lainnya" for r in included_rows
        )
        kel_set = {
            (r.get("kelurahan") or "").strip()
            for r in included_rows
            if (r.get("kelurahan") or "").strip()
        }
        wa_count = sum(1 for r in included_rows if (r.get("link_whatsapp") or "").strip())
        phone_count = sum(1 for r in included_rows if (r.get("nomor_telepon") or "").strip())
        payload = {
            "city": city_name,
            "provinsi": provinsi,
            "keywords": keywords,
            "current_area": current_area,
            "included_count": len(included_rows),
            "excluded_count": len(excluded_rows),
            "whatsapp_count": wa_count,
            "phone_count": phone_count,
            "kecamatan_count": len([k for k in kec_counts if k != "Lainnya"]),
            "kelurahan_count": len(kel_set),
            "kecamatan_breakdown": [
                {"name": name, "count": count}
                for name, count in kec_counts.most_common(12)
            ],
            "area_series": area_series,
            "rows": included_rows[-250:],
        }
        tmp = live_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        tmp.replace(live_path)
    except Exception:
        pass


def _launch_browser(p: Any, headless: bool) -> tuple[Any, str]:
    """Gunakan Chrome/Edge bawaan sistem terlebih dahulu agar tidak perlu download Chromium."""
    errors: list[str] = []
    detected = find_system_browser()
    tried_channels: set[str] = set()

    if detected is not None:
        channel, label, exe_path = detected
        tried_channels.add(channel)
        try:
            return p.chromium.launch(channel=channel, headless=headless), label
        except Exception as exc:
            errors.append(f"{label} (channel={channel}): {exc}")
        try:
            return p.chromium.launch(executable_path=str(exe_path), headless=headless), label
        except Exception as exc:
            errors.append(f"{label} (path): {exc}")

    for channel, label in (("chrome", "Google Chrome"), ("msedge", "Microsoft Edge")):
        if channel in tried_channels:
            continue
        try:
            return p.chromium.launch(channel=channel, headless=headless), label
        except Exception as exc:
            errors.append(f"{label}: {exc}")

    try:
        return p.chromium.launch(headless=headless), "Playwright Chromium"
    except Exception as exc:
        errors.append(f"Playwright Chromium: {exc}")

    raise RuntimeError(
        "Browser tidak ditemukan (Google Chrome / Microsoft Edge / Chromium).\n"
        + "\n".join(f" - {e}" for e in errors)
    )


def main(argv: Optional[list[str]] = None) -> None:
    if hasattr(signal, "SIGBREAK"):
        def _handle_sigbreak(_signum: int, _frame: Any) -> None:
            raise KeyboardInterrupt()

        signal.signal(signal.SIGBREAK, _handle_sigbreak)

    global _STOP_FILE
    args = parse_args(argv)
    if args.no_window:
        _enable_windows_no_console()
    _STOP_FILE = Path(args.stop_file) if args.stop_file else None
    live_path = Path(args.live_json) if args.live_json else None
    city = resolve_city(args.city, radius_km=args.radius_km)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    default_filename = f"hasil_gmaps_{city_slug(city.nama)}_{timestamp}.xlsx"
    if args.output:
        output_path = Path(args.output)
    elif os.environ.get("GMAPS_OUTPUT_DIR", "").strip():
        output_path = Path(os.environ["GMAPS_OUTPUT_DIR"].strip()).resolve() / default_filename
    elif getattr(sys, "frozen", False):
        output_path = Path(sys.executable).resolve().parent / "Hasil_Scraping" / default_filename
    elif Path(__file__).resolve().parent.name.lower() == "app":
        output_path = Path(__file__).resolve().parent.parent / "Hasil_Scraping" / default_filename
    else:
        output_path = Path("Hasil_Scraping") / default_filename
    output_path.parent.mkdir(parents=True, exist_ok=True)

    if args.multi_area and len(city.search_points) > 1:
        areas = city.search_points
    else:
        areas = [
            {
                "nama": f"Pusat {city.nama}",
                "lat": city.lat,
                "lng": city.lng,
                "zoom": 13,
            }
        ]

    included_rows: list[dict[str, Any]] = []
    excluded_rows: list[dict[str, Any]] = []
    seen_places: set[str] = set()
    area_series: list[dict[str, Any]] = []

    _write_live_snapshot(
        live_path, city.nama, city.provinsi, args.keywords, included_rows, excluded_rows, area_series
    )

    print(f"=== Google Maps Scraper — {city.nama} ({city.provinsi}) [+ maks {args.radius_km:g} km] ===")
    print(f"Kota / Area    : {city.nama} ({city.provinsi})")
    print(f"Kata kunci     : {', '.join(args.keywords)}")
    print(f"Jumlah titik   : {len(areas)} area ({'multi-area' if len(areas) > 1 else 'tunggal'})")
    print(f"Output Excel   : {output_path.resolve()}\n")

    interrupted = False
    try:
        with sync_playwright() as p:
            browser, browser_label = _launch_browser(p, headless=args.headless)
            print(f"Browser aktif  : {browser_label}\n")
            context = browser.new_context(
                locale="id-ID",
                viewport={"width": 1366, "height": 860},
            )
            page = context.new_page()

            for keyword in args.keywords:
                check_stop_requested()
                print(f"\n>>> Kata kunci: {keyword}")
                for area in areas:
                    check_stop_requested()
                    area_label = area["nama"]
                    area_added = 0
                    search_url = build_search_url(
                        keyword,
                        lat=area["lat"],
                        lng=area["lng"],
                        zoom=area["zoom"],
                        append_city=(len(areas) == 1),
                        city_name=city.nama,
                    )
                    print(f"\n[Area] {area_label}")
                    _write_live_snapshot(
                        live_path, city.nama, city.provinsi, args.keywords,
                        included_rows, excluded_rows, area_series, current_area=area_label,
                    )
                    place_urls = collect_place_urls(
                        page,
                        search_url=search_url,
                        max_per_area=args.max_per_area,
                        headless=args.headless,
                    )

                    for idx, place_url in enumerate(place_urls, start=1):
                        check_stop_requested()
                        pre_key = canonical_place_key(place_url)
                        if pre_key in seen_places:
                            continue

                        detail = extract_place_detail(
                            page,
                            place_url,
                            headless=args.headless,
                            city_name=city.nama,
                        )
                        if not detail:
                            continue

                        full_key = canonical_place_key(
                            detail["link_gmaps"],
                            detail["nama_usaha"],
                            detail["alamat"],
                        )
                        txt_key = canonical_place_key("", detail["nama_usaha"], detail["alamat"])
                        if full_key in seen_places or txt_key in seen_places:
                            continue

                        seen_places.add(pre_key)
                        seen_places.add(full_key)
                        seen_places.add(txt_key)

                        area_check = check_area(
                            detail["latitude"],
                            detail["longitude"],
                            max_radius_km=args.radius_km,
                            bbox=city.bbox,
                            city_name=city.nama,
                            use_default_bbox=False,
                        )
                        row = {
                            **detail,
                            "kategori_pencarian": keyword,
                            "status_area": area_check.status_area,
                            "jarak_luar_km": area_check.jarak_luar_km,
                            "area_pencarian": area_label,
                        }

                        if area_check.dalam_radius:
                            ok_filter, skip_reason = passes_builtin_filters(
                                row,
                                only_wa=args.only_wa,
                                skip_closed=args.skip_closed,
                                min_rating=args.min_rating,
                                min_reviews=args.min_reviews,
                            )
                            if ok_filter:
                                included_rows.append(row)
                                area_added += 1
                                status_tag = "OK"
                            else:
                                status_tag = f"LEWATI: {skip_reason}"
                        else:
                            excluded_rows.append(row)
                            status_tag = "LUAR RADIUS"

                        wilayah_label = " / ".join(
                            part for part in (row.get("kecamatan"), row.get("kelurahan")) if part
                        ) or "-"
                        rating_label = f"★{row['rating']:.1f}" if isinstance(row.get("rating"), (int, float)) else "-"
                        print(
                            f"  [{idx}/{len(place_urls)}] [{status_tag}] "
                            f"{row['nama_usaha']} | {rating_label} | {wilayah_label} | {row['nomor_telepon'] or '-'} "
                            f"| {row['jarak_luar_km'] if row['jarak_luar_km'] is not None else '?'} km"
                        )
                        _write_live_snapshot(
                            live_path, city.nama, city.provinsi, args.keywords,
                            included_rows, excluded_rows,
                            area_series + [{"label": area_label, "added": area_added, "total": len(included_rows)}],
                            current_area=area_label,
                        )

                        # Simpan otomatis berkala tiap 25 data masuk agar data tetap aman
                        if status_tag == "OK" and len(included_rows) > 0 and len(included_rows) % 25 == 0:
                            try:
                                if args.export_format in ("both", "excel"):
                                    export_to_excel(
                                        output_path=output_path,
                                        included_rows=included_rows,
                                        excluded_rows=excluded_rows,
                                        keywords=args.keywords,
                                        max_radius_km=args.radius_km,
                                        city_name=city.nama,
                                    )
                                if args.export_format in ("both", "csv"):
                                    export_to_csv(
                                        output_path=output_path.with_suffix(".csv"),
                                        included_rows=included_rows,
                                        city_name=city.nama,
                                    )
                                print(f"  [SIMPAN OTOMATIS] {len(included_rows)} data tersimpan sementara.")
                            except Exception:
                                pass

                        human_sleep(args.delay_min, args.delay_max)

                    area_series.append(
                        {"label": area_label, "added": area_added, "total": len(included_rows)}
                    )

            browser.close()
    except KeyboardInterrupt:
        interrupted = True
        print("\n[INFO] Dihentikan oleh pengguna. Menyimpan data yang sudah terkumpul...")
    except Exception as exc:
        interrupted = True
        print(f"\n[INFO] Proses berhenti lebih awal: {exc}. Menyimpan data yang sudah terkumpul...")

    _write_live_snapshot(
        live_path, city.nama, city.provinsi, args.keywords, included_rows, excluded_rows, area_series
    )

    saved_excel: Optional[Path] = None
    saved_csv: Optional[Path] = None
    if args.export_format in ("both", "excel"):
        saved_excel = export_to_excel(
            output_path=output_path.with_suffix(".xlsx"),
            included_rows=included_rows,
            excluded_rows=excluded_rows,
            keywords=args.keywords,
            max_radius_km=args.radius_km,
            city_name=city.nama,
        )
    if args.export_format in ("both", "csv"):
        saved_csv = export_to_csv(
            output_path=output_path.with_suffix(".csv"),
            included_rows=included_rows,
            city_name=city.nama,
        )

    print("\n=== SELESAI ===")
    if interrupted:
        print("Catatan        : Proses tidak selesai penuh (hasil parsial disimpan).")
    print(f"Masuk filter   : {len(included_rows)} usaha")
    print(f"Di luar radius : {len(excluded_rows)} usaha")
    if saved_excel is not None:
        print(f"File Excel     : {saved_excel.resolve()}")
    if saved_csv is not None:
        print(f"File CSV       : {saved_csv.resolve()}")


if __name__ == "__main__":
    main()
