"""Utilitas wilayah Indonesia: ekstraksi Kecamatan/Kelurahan, jarak radius Haversine, dan ekstraksi koordinat."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Optional, Tuple

# Perkiraan bounding box administratif wilayah perkotaan Purwokerto
# (4 kecamatan: Purwokerto Utara, Timur, Selatan, Barat).
# Titik acuan dari koordinat kelurahan terluar:
#   - Utara : Pabuaran / Purwanegara (~ -7.3903)
#   - Selatan: Karangklesem / Teluk (~ -7.4542)
#   - Barat : Karanglewas Lor / Pasir Kidul (~ 109.1986)
#   - Timur : Mersi / Arcawinangun (~ 109.2667)
# Nilai ini dapat disesuaikan jika ingin batas yang lebih ketat/longgar.
PURWOKERTO_BBOX = {
    "north": -7.3903,
    "south": -7.4542,
    "west": 109.1986,
    "east": 109.2667,
}

# Titik pusat acuan (Alun-Alun Purwokerto)
ALUN_ALUN_PURWOKERTO = (-7.4248, 109.2300)

# Referensi resmi 4 Kecamatan & 27 Kelurahan di Purwokerto (Kabupaten Banyumas)
PURWOKERTO_KECAMATAN_KELURAHAN: dict[str, tuple[str, ...]] = {
    "Purwokerto Timur": (
        "Purwokerto Wetan",
        "Mersi",
        "Arcawinangun",
        "Purwokerto Lor",
        "Sokanegara",
        "Kranji",
    ),
    "Purwokerto Utara": (
        "Bancarkembar",
        "Grendeng",
        "Karangwangkal",
        "Pabuaran",
        "Sumampir",
        "Purwanegara",
        "Bobosan",
    ),
    "Purwokerto Barat": (
        "Kedungwuluh",
        "Kober",
        "Bantarsoka",
        "Rejasari",
        "Pasir Kidul",
        "Karanglewas Lor",
        "Pasirmuncang",
    ),
    "Purwokerto Selatan": (
        "Purwokerto Kulon",
        "Karangpucung",
        "Tanjung",
        "Karangklesem",
        "Teluk",
        "Berkoh",
        "Purwokerto Kidul",
    ),
}

# Pemetaan kode pos resmi 27 kelurahan di Purwokerto -> (Kecamatan, Kelurahan)
PURWOKERTO_POSTAL_CODE_MAP: dict[str, tuple[str, str]] = {
    # Purwokerto Timur
    "53111": ("Purwokerto Timur", "Purwokerto Wetan"),
    "53112": ("Purwokerto Timur", "Mersi"),
    "53113": ("Purwokerto Timur", "Arcawinangun"),
    "53114": ("Purwokerto Timur", "Purwokerto Lor"),
    "53115": ("Purwokerto Timur", "Sokanegara"),
    "53116": ("Purwokerto Timur", "Kranji"),
    # Purwokerto Utara
    "53121": ("Purwokerto Utara", "Bancarkembar"),
    "53122": ("Purwokerto Utara", "Grendeng"),
    "53123": ("Purwokerto Utara", "Karangwangkal"),
    "53124": ("Purwokerto Utara", "Pabuaran"),
    "53125": ("Purwokerto Utara", "Sumampir"),
    "53126": ("Purwokerto Utara", "Purwanegara"),
    "53127": ("Purwokerto Utara", "Bobosan"),
    # Purwokerto Barat
    "53131": ("Purwokerto Barat", "Kedungwuluh"),
    "53132": ("Purwokerto Barat", "Kober"),
    "53133": ("Purwokerto Barat", "Bantarsoka"),
    "53134": ("Purwokerto Barat", "Rejasari"),
    "53135": ("Purwokerto Barat", "Pasir Kidul"),
    "53136": ("Purwokerto Barat", "Karanglewas Lor"),
    "53137": ("Purwokerto Barat", "Pasirmuncang"),
    # Purwokerto Selatan
    "53141": ("Purwokerto Selatan", "Purwokerto Kulon"),
    "53142": ("Purwokerto Selatan", "Karangpucung"),
    "53143": ("Purwokerto Selatan", "Tanjung"),
    "53144": ("Purwokerto Selatan", "Karangklesem"),
    "53145": ("Purwokerto Selatan", "Teluk"),
    "53146": ("Purwokerto Selatan", "Berkoh"),
    "53147": ("Purwokerto Selatan", "Purwokerto Kidul"),
}

# Kecamatan & desa sekitar batas Purwokerto (radius <= 5 km) untuk melengkapi parsing
SURROUNDING_KECAMATAN_DESA: dict[str, tuple[str, ...]] = {
    "Baturraden": (
        "Karang Tengah",
        "Karangmangu",
        "Karangsalam Lor",
        "Kebumen",
        "Kemutug Kidul",
        "Kemutug Lor",
        "Ketenger",
        "Kutasari",
        "Pamijen",
        "Pandak",
        "Purwosari",
        "Rempoah",
    ),
    "Kembaran": (
        "Bantarwuni",
        "Bojongsari",
        "Dukuhwaluh",
        "Karangsari",
        "Karangsoka",
        "Karangtengah",
        "Kembaran",
        "Kramat",
        "Ledug",
        "Linggasari",
        "Pliken",
        "Purbadana",
        "Purwodadi",
        "Sambeng Kulon",
        "Sambeng Wetan",
        "Tambaksari Kidul",
    ),
    "Sokaraja": (
        "Banjaranyar",
        "Banjarsari Kidul",
        "Jompo Kulon",
        "Kalikidang",
        "Karangduren",
        "Karangkedawung",
        "Karangnanas",
        "Karangrau",
        "Kedondong",
        "Klahang",
        "Lemberang",
        "Pamijen",
        "Sokaraja Kidul",
        "Sokaraja Kulon",
        "Sokaraja Lor",
        "Sokaraja Tengah",
        "Sokaraja Wetan",
        "Wiradadi",
    ),
    "Patikraja": (
        "Karanganyar",
        "Karangendep",
        "Kedungrandu",
        "Kedungwringin",
        "Kedungwuluh Kidul",
        "Kedungwuluh Lor",
        "Notog",
        "Patikraja",
        "Pegalongan",
        "Sawangan Wetan",
        "Sidabowa",
        "Sokawera",
        "Wlahar Kulon",
    ),
    "Karanglewas": (
        "Babakan",
        "Jipang",
        "Karanggude Kulon",
        "Karangkemiri",
        "Karanglewas Kidul",
        "Kediri",
        "Pangebatan",
        "Pasir Kulon",
        "Pasir Lor",
        "Pasir Wetan",
        "Singasari",
        "Sunyalangu",
        "Tamansari",
    ),
    "Kedungbanteng": (
        "Baseh",
        "Beji",
        "Dawuhan Kulon",
        "Dawuhan Wetan",
        "Kalikesur",
        "Kalisalak",
        "Karangnangka",
        "Karangsalam Kidul",
        "Kebocoran",
        "Kedungbanteng",
        "Keniten",
        "Kutaliman",
        "Melung",
        "Windujaya",
    ),
}

# Alias singkatan/bahasa Inggris Google Maps untuk nama kecamatan
KECAMATAN_ALIASES: dict[str, str] = {
    "purwokerto timur": "Purwokerto Timur",
    "purwokerto tim": "Purwokerto Timur",
    "pwt timur": "Purwokerto Timur",
    "east purwokerto": "Purwokerto Timur",
    "purwokerto utara": "Purwokerto Utara",
    "purwokerto ut": "Purwokerto Utara",
    "purwokerto utr": "Purwokerto Utara",
    "pwt utara": "Purwokerto Utara",
    "north purwokerto": "Purwokerto Utara",
    "purwokerto barat": "Purwokerto Barat",
    "purwokerto bar": "Purwokerto Barat",
    "purwokerto brt": "Purwokerto Barat",
    "pwt barat": "Purwokerto Barat",
    "west purwokerto": "Purwokerto Barat",
    "purwokerto selatan": "Purwokerto Selatan",
    "purwokerto sel": "Purwokerto Selatan",
    "purwokerto slt": "Purwokerto Selatan",
    "pwt selatan": "Purwokerto Selatan",
    "south purwokerto": "Purwokerto Selatan",
    "baturraden": "Baturraden",
    "baturaden": "Baturraden",
    "kembaran": "Kembaran",
    "sokaraja": "Sokaraja",
    "patikraja": "Patikraja",
    "karanglewas": "Karanglewas",
    "karang lewas": "Karanglewas",
    "kedungbanteng": "Kedungbanteng",
    "kedung banteng": "Kedungbanteng",
    "sumbang": "Sumbang",
    "kalibagor": "Kalibagor",
}

# Titik-titik pencarian grid untuk mode --multi-area
# Mencakup 4 kecamatan Purwokerto + koridor sekitar hingga ~5 km dari batas kota.
SEARCH_POINTS = [
    {"nama": "Pusat Purwokerto (Alun-Alun)", "lat": -7.4248, "lng": 109.2300, "zoom": 14},
    {"nama": "Purwokerto Utara", "lat": -7.4042, "lng": 109.2386, "zoom": 14},
    {"nama": "Purwokerto Timur", "lat": -7.4240, "lng": 109.2540, "zoom": 14},
    {"nama": "Purwokerto Selatan", "lat": -7.4450, "lng": 109.2320, "zoom": 14},
    {"nama": "Purwokerto Barat", "lat": -7.4217, "lng": 109.2080, "zoom": 14},
    # Sekitar luar batas Purwokerto (radius <= 5 km)
    {"nama": "Utara Luar (Baturraden Selatan/Purwosari)", "lat": -7.3650, "lng": 109.2360, "zoom": 14},
    {"nama": "Timur Luar (Kembaran)", "lat": -7.4150, "lng": 109.2950, "zoom": 14},
    {"nama": "Tenggara Luar (Sokaraja)", "lat": -7.4550, "lng": 109.2900, "zoom": 14},
    {"nama": "Selatan Luar (Patikraja)", "lat": -7.4780, "lng": 109.2220, "zoom": 14},
    {"nama": "Barat Luar (Karanglewas)", "lat": -7.4220, "lng": 109.1680, "zoom": 14},
    {"nama": "Barat Laut Luar (Kedungbanteng)", "lat": -7.3780, "lng": 109.1880, "zoom": 14},
]

EARTH_RADIUS_KM = 6371.0088


def _compact_key(text: str) -> str:
    """Normalisasi string untuk pencocokan nama wilayah (abaikan huruf besar, titik, spasi)."""
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def _normalize_space_key(text: str) -> str:
    """Normalisasi huruf kecil + hapus titik/tanda baca ringan sambil menjaga spasi."""
    cleaned = re.sub(r"[.,]+", " ", text.lower())
    return re.sub(r"\s+", " ", cleaned).strip()


# Index cepat kelurahan Purwokerto -> (Kecamatan, Kelurahan kanonik)
_PWT_KEL_INDEX: dict[str, tuple[str, str]] = {}
for _kec, _kels in PURWOKERTO_KECAMATAN_KELURAHAN.items():
    for _kel in _kels:
        _PWT_KEL_INDEX[_compact_key(_kel)] = (_kec, _kel)

# Index desa sekitar Purwokerto (hanya simpan pemetaan kecamatan jika nama desa unik)
_SURROUNDING_DESA_BY_KEC: dict[str, dict[str, str]] = {}
_SURROUNDING_DESA_UNIQUE: dict[str, tuple[str, str]] = {}
_surrounding_counts: dict[str, int] = {}
for _kec, _desas in SURROUNDING_KECAMATAN_DESA.items():
    _SURROUNDING_DESA_BY_KEC[_kec] = {_compact_key(d): d for d in _desas}
    for _desa in _desas:
        ck = _compact_key(_desa)
        _surrounding_counts[ck] = _surrounding_counts.get(ck, 0) + 1
for _kec, _desas in SURROUNDING_KECAMATAN_DESA.items():
    for _desa in _desas:
        ck = _compact_key(_desa)
        if _surrounding_counts.get(ck) == 1 and ck not in _PWT_KEL_INDEX:
            _SURROUNDING_DESA_UNIQUE[ck] = (_kec, _desa)

_PLUS_CODE_RE = re.compile(r"^[0-9A-Z]{4,8}\+[0-9A-Z]{2,3}\s+", re.IGNORECASE)
_KEC_PREFIX_RE = re.compile(r"^(?:kecamatan|kec\.?)\s+(.+)$", re.IGNORECASE)
_KEL_PREFIX_RE = re.compile(r"^(?:kelurahan|kel\.?|desa|ds\.?)\s+(.+)$", re.IGNORECASE)

_PROVINCE_NAMES_PATTERN = (
    r"aceh|sumatera utara|north sumatra|sumatera barat|west sumatra|riau|"
    r"kepulauan riau|riau islands|jambi|sumatera selatan|south sumatra|"
    r"kepulauan bangka belitung|bangka belitung islands|bengkulu|lampung|"
    r"dki jakarta|daerah khusus ibukota jakarta|special capital region of jakarta|jakarta|"
    r"jawa barat|west java|banten|jawa tengah|central java|"
    r"di yogyakarta|d\.?i\.?\s*yogyakarta|daerah istimewa yogyakarta|special region of yogyakarta|"
    r"jawa timur|east java|bali|nusa tenggara barat|west nusa tenggara|"
    r"nusa tenggara timur|east nusa tenggara|kalimantan barat|west kalimantan|"
    r"kalimantan tengah|central kalimantan|kalimantan selatan|south kalimantan|"
    r"kalimantan timur|east kalimantan|kalimantan utara|north kalimantan|"
    r"sulawesi utara|north sulawesi|gorontalo|sulawesi tengah|central sulawesi|"
    r"sulawesi barat|west sulawesi|sulawesi selatan|south sulawesi|"
    r"sulawesi tenggara|southeast sulawesi|maluku|maluku utara|north maluku|"
    r"papua|papua barat|west papua|papua selatan|south papua|"
    r"papua tengah|central papua|papua pegunungan|highland papua|papua barat daya|southwest papua"
)

_NON_KELURAHAN_SEGMENT_RE = re.compile(
    r"^(?:"
    r"(?:jl\.?|jln\.?|jalan|gg\.?|gang|no\.?|rt\.?|rw\.?|blok|kav\.?|"
    r"komplek|komp\.?|perum\.?|perumahan|ruko|gedung|pasar|mall|plaza|"
    r"kabupaten|kab\.?|kota|provinsi|prov\.?|daerah khusus|daerah istimewa|"
    r"km\.?\s*\d+|\d+)(?:\b|$)|"
    r"(?:" + _PROVINCE_NAMES_PATTERN + r"|indonesia|banyumas(?:\s+regency)?|purwokerto)$|"
    r".+\s+(?:regency|city)$"
    r")",
    re.IGNORECASE,
)
_ADMIN_TAIL_RE = re.compile(
    r"^(?:"
    r"(?:kabupaten|kab\.?|kota|daerah khusus|daerah istimewa|banyumas|indonesia)\b|"
    r"(?:" + _PROVINCE_NAMES_PATTERN + r")(?:\s+\d{5})?$|"
    r".+\s+(?:regency|city)(?:\s+\d{5})?$"
    r")",
    re.IGNORECASE,
)

# Singkatan umum kecamatan di Google Maps Indonesia (di luar Purwokerto)
_NATIONWIDE_KEC_ABBREVS: dict[str, str] = {
    "kby baru": "Kebayoran Baru",
    "kby lama": "Kebayoran Lama",
    "ps minggu": "Pasar Minggu",
    "ps rebo": "Pasar Rebo",
    "ps baru": "Pasar Baru",
    "tj priok": "Tanjung Priok",
    "tj duren": "Tanjung Duren",
    "kp melayu": "Kampung Melayu",
    "kramat jati": "Kramat Jati",
    "pd aren": "Pondok Aren",
    "pd gede": "Pondok Gede",
    "pd melati": "Pondok Melati",
    "gn putri": "Gunung Putri",
    "gn sindur": "Gunung Sindur",
    "bks barat": "Bekasi Barat",
    "bks timur": "Bekasi Timur",
    "bks utara": "Bekasi Utara",
    "bks selatan": "Bekasi Selatan",
    "smg tengah": "Semarang Tengah",
    "smg selatan": "Semarang Selatan",
    "smg utara": "Semarang Utara",
    "smg barat": "Semarang Barat",
    "smg timur": "Semarang Timur",
}


@dataclass(frozen=True)
class AreaCheckResult:
    dalam_radius: bool
    status_area: str
    jarak_luar_km: Optional[float]


@dataclass(frozen=True)
class AdminAreaResult:
    kecamatan: str
    kelurahan: str


def _normalize_kecamatan_name(raw: str, is_purwokerto_context: bool = True) -> str:
    cleaned = re.sub(r"\s+", " ", raw).strip(" .,-")
    cleaned = re.sub(r"\b\d{5}\b", "", cleaned).strip(" .,-")
    if not cleaned:
        return ""
    space_key = _normalize_space_key(cleaned)
    if space_key in _NATIONWIDE_KEC_ABBREVS:
        return _NATIONWIDE_KEC_ABBREVS[space_key]
    if is_purwokerto_context:
        if space_key in KECAMATAN_ALIASES:
            return KECAMATAN_ALIASES[space_key]
        compact = _compact_key(cleaned)
        for alias, canonical in KECAMATAN_ALIASES.items():
            if _compact_key(alias) == compact:
                return canonical
    return cleaned


def _strip_plus_code(segment: str) -> str:
    return _PLUS_CODE_RE.sub("", segment.strip()).strip()


def _is_purwokerto_text(text: str, city_name: str) -> bool:
    city_low = (city_name or "").strip().lower()
    if city_low in ("", "purwokerto", "banyumas"):
        return True
    text_low = (text or "").lower()
    if "purwokerto" in text_low or "banyumas" in text_low:
        return True
    return bool(re.search(r"\b531[1-4]\d\b", text_low))


def _parse_single_address_text(
    text: str,
    city_name: str = "Purwokerto",
) -> AdminAreaResult:
    if not text or not text.strip():
        return AdminAreaResult(kecamatan="", kelurahan="")

    raw_segments = [s.strip() for s in text.split(",") if s.strip()]
    segments = [_strip_plus_code(s) for s in raw_segments]
    segments = [s for s in segments if s]
    if not segments:
        return AdminAreaResult(kecamatan="", kelurahan="")

    is_pwt_ctx = _is_purwokerto_text(text, city_name)
    city_norm_base = _compact_key(re.sub(r"\s*\([^)]*\)", "", city_name or ""))

    kecamatan = ""
    kelurahan = ""
    kec_idx: Optional[int] = None

    # 1. Cari Kecamatan eksplisit (Kec. / Kecamatan, atau nama kecamatan Purwokerto bila konteks Purwokerto)
    for idx in range(len(segments) - 1, -1, -1):
        seg = segments[idx]
        m_kec = _KEC_PREFIX_RE.match(seg)
        if m_kec:
            kecamatan = _normalize_kecamatan_name(m_kec.group(1), is_purwokerto_context=is_pwt_ctx)
            kec_idx = idx
            break

        if is_pwt_ctx:
            seg_no_zip = re.sub(r"\b\d{5}\b", "", seg).strip(" .,-")
            space_key = _normalize_space_key(seg_no_zip)
            if space_key in KECAMATAN_ALIASES:
                canonical = KECAMATAN_ALIASES[space_key]
                is_pwt_kec = canonical in PURWOKERTO_KECAMATAN_KELURAHAN
                next_is_tail = (idx == len(segments) - 1) or bool(
                    _ADMIN_TAIL_RE.match(segments[idx + 1])
                )
                if is_pwt_kec or next_is_tail:
                    kecamatan = canonical
                    kec_idx = idx
                    break

    # 2. Cari Kelurahan/Desa berawalan eksplisit (Kel. / Kelurahan / Desa / Ds.)
    search_end = kec_idx if kec_idx is not None else len(segments)
    for idx in range(search_end - 1, -1, -1):
        m_kel = _KEL_PREFIX_RE.match(segments[idx])
        if m_kel:
            raw_kel = re.sub(r"\b\d{5}\b", "", m_kel.group(1)).strip(" .,-")
            ck = _compact_key(raw_kel)
            if is_pwt_ctx and ck in _PWT_KEL_INDEX:
                pwt_kec, pwt_kel = _PWT_KEL_INDEX[ck]
                kelurahan = pwt_kel
                if not kecamatan:
                    kecamatan = pwt_kec
            else:
                kelurahan = raw_kel
                if is_pwt_ctx and not kecamatan and ck in _SURROUNDING_DESA_UNIQUE:
                    kecamatan, kelurahan = _SURROUNDING_DESA_UNIQUE[ck]
            break

    # 3. Khusus konteks Purwokerto: cocokkan 27 kelurahan resmi & desa sekitar Banyumas
    if is_pwt_ctx and not kelurahan:
        is_non_pwt_kec = bool(kecamatan) and kecamatan not in PURWOKERTO_KECAMATAN_KELURAHAN
        if not is_non_pwt_kec:
            fallback_match: Optional[tuple[str, str]] = None
            for idx in range(search_end - 1, -1, -1):
                seg = re.sub(r"\b\d{5}\b", "", segments[idx]).strip(" .,-")
                if not seg or _NON_KELURAHAN_SEGMENT_RE.match(seg):
                    continue
                ck = _compact_key(seg)
                if ck in _PWT_KEL_INDEX:
                    pwt_kec, pwt_kel = _PWT_KEL_INDEX[ck]
                    if not kecamatan or pwt_kec == kecamatan:
                        kelurahan = pwt_kel
                        if not kecamatan:
                            kecamatan = pwt_kec
                        break
                    if fallback_match is None:
                        fallback_match = (pwt_kec, pwt_kel)
            if not kelurahan and fallback_match is not None:
                kelurahan = fallback_match[1]

    if is_pwt_ctx and not kelurahan:
        for idx in range(search_end - 1, -1, -1):
            seg = re.sub(r"\b\d{5}\b", "", segments[idx]).strip(" .,-")
            if not seg or _NON_KELURAHAN_SEGMENT_RE.match(seg):
                continue
            ck = _compact_key(seg)
            if kecamatan in _SURROUNDING_DESA_BY_KEC and ck in _SURROUNDING_DESA_BY_KEC[kecamatan]:
                kelurahan = _SURROUNDING_DESA_BY_KEC[kecamatan][ck]
                break
            if not kecamatan and ck in _SURROUNDING_DESA_UNIQUE:
                kecamatan, kelurahan = _SURROUNDING_DESA_UNIQUE[ck]
                break

    # 4. Fallback posisional: segmen tepat sebelum "Kec. ..." (berlaku untuk seluruh Indonesia)
    if not kelurahan and kec_idx is not None and kec_idx > 0:
        candidate = re.sub(r"\b\d{5}\b", "", segments[kec_idx - 1]).strip(" .,-")
        if candidate and not _NON_KELURAHAN_SEGMENT_RE.match(candidate):
            ck = _compact_key(candidate)
            if is_pwt_ctx and ck in _PWT_KEL_INDEX:
                kelurahan = _PWT_KEL_INDEX[ck][1]
            elif (
                is_pwt_ctx
                and kecamatan in _SURROUNDING_DESA_BY_KEC
                and ck in _SURROUNDING_DESA_BY_KEC[kecamatan]
            ):
                kelurahan = _SURROUNDING_DESA_BY_KEC[kecamatan][ck]
            elif ck != city_norm_base:
                kelurahan = candidate

    # 5. Fallback posisional bila "Kec." tidak tertulis di alamat kota lain (sebelum Kota/Kabupaten/Provinsi)
    if not kelurahan and kec_idx is None:
        tail_idx: Optional[int] = None
        for idx, seg in enumerate(segments):
            if _ADMIN_TAIL_RE.match(seg):
                tail_idx = idx
                break
        if tail_idx is not None and tail_idx > 0:
            candidate = re.sub(r"\b\d{5}\b", "", segments[tail_idx - 1]).strip(" .,-")
            if candidate and not _NON_KELURAHAN_SEGMENT_RE.match(candidate):
                if _compact_key(candidate) != city_norm_base:
                    kelurahan = candidate

    # 6. Khusus konteks Purwokerto: fallback kode pos resmi Purwokerto (53111-53147)
    if is_pwt_ctx:
        postal_matches = re.findall(r"\b(531[1-4]\d)\b", text)
        if postal_matches:
            postal = postal_matches[-1]
            if postal in PURWOKERTO_POSTAL_CODE_MAP:
                zip_kec, zip_kel = PURWOKERTO_POSTAL_CODE_MAP[postal]
                if not kecamatan:
                    kecamatan = zip_kec
                if not kelurahan and kecamatan == zip_kec:
                    kelurahan = zip_kel

    return AdminAreaResult(kecamatan=kecamatan, kelurahan=kelurahan)


def extract_kecamatan_kelurahan(
    alamat: str,
    fallback_text: str = "",
    city_name: str = "Purwokerto",
) -> AdminAreaResult:
    """
    Ekstrak (kecamatan, kelurahan) dari teks alamat Google Maps di seluruh Indonesia.

    - Untuk area Purwokerto: mencocokkan 4 kecamatan & 27 kelurahan resmi, desa sekitar,
      singkatan Google Maps, serta fallback kode pos 53111-53147.
    - Untuk kota/kabupaten lain di Indonesia: mengekstrak `Kec.`/`Kecamatan`, `Kel.`/`Desa`,
      serta segmen wilayah administratif secara otomatis.
    """
    primary = _parse_single_address_text(alamat, city_name=city_name)
    if primary.kecamatan and primary.kelurahan:
        return primary

    if fallback_text:
        secondary = _parse_single_address_text(fallback_text, city_name=city_name)
        kec = primary.kecamatan or secondary.kecamatan
        kel = primary.kelurahan or secondary.kelurahan
        if kel and not kec and _is_purwokerto_text(f"{alamat} {fallback_text}", city_name):
            ck = _compact_key(kel)
            if ck in _PWT_KEL_INDEX:
                kec = _PWT_KEL_INDEX[ck][0]
        return AdminAreaResult(kecamatan=kec, kelurahan=kel)

    return primary


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Hitung jarak lingkaran besar (km) antara dua koordinat WGS84."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lng2 - lng1)

    a = (
        math.sin(dphi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return EARTH_RADIUS_KM * c


def distance_outside_purwokerto_km(
    lat: float,
    lng: float,
    bbox: dict[str, float] | None = None,
) -> float:
    """
    Hitung jarak terdekat (km) sebuah titik ke batas kota (bounding box).

    - Jika titik berada di dalam bbox, mengembalikan 0.0.
    - Jika berada di luar bbox, mengembalikan jarak Haversine ke titik terdekat
      pada tepi/sudut bbox.
    """
    b = bbox or PURWOKERTO_BBOX
    clamped_lat = min(max(lat, b["south"]), b["north"])
    clamped_lng = min(max(lng, b["west"]), b["east"])

    if clamped_lat == lat and clamped_lng == lng:
        return 0.0
    return haversine_km(lat, lng, clamped_lat, clamped_lng)


def check_area(
    lat: Optional[float],
    lng: Optional[float],
    max_radius_km: float = 5.0,
    bbox: dict[str, float] | None = None,
    city_name: str = "Purwokerto",
    use_default_bbox: bool = True,
) -> AreaCheckResult:
    """Evaluasi apakah koordinat usaha masuk area `city_name` + maks `max_radius_km` di luarnya."""
    effective_bbox = bbox if bbox is not None else (PURWOKERTO_BBOX if use_default_bbox else None)
    if effective_bbox is None:
        return AreaCheckResult(
            dalam_radius=True,
            status_area=f"Area {city_name}",
            jarak_luar_km=None,
        )

    if lat is None or lng is None:
        return AreaCheckResult(
            dalam_radius=True,
            status_area="Koordinat Tidak Ditemukan (Perlu Cek Manual)",
            jarak_luar_km=None,
        )

    jarak = distance_outside_purwokerto_km(lat, lng, bbox=effective_bbox)
    jarak_bulat = round(jarak, 2)

    if jarak == 0.0:
        return AreaCheckResult(
            dalam_radius=True,
            status_area=f"Dalam {city_name}",
            jarak_luar_km=0.0,
        )
    if jarak <= max_radius_km:
        return AreaCheckResult(
            dalam_radius=True,
            status_area=f"Luar {city_name} (≤ {max_radius_km:g} km)",
            jarak_luar_km=jarak_bulat,
        )
    return AreaCheckResult(
        dalam_radius=False,
        status_area=f"Di Luar Radius (> {max_radius_km:g} km)",
        jarak_luar_km=jarak_bulat,
    )


def extract_coords_from_url(url: str) -> Tuple[Optional[float], Optional[float]]:
    """
    Ekstrak (latitude, longitude) dari URL Google Maps.

    Prioritas:
      1. Marker pin bisnis: `!3d<lat>!4d<lng>` (paling akurat).
      2. Pusat viewport peta: `/@<lat>,<lng>`.
    """
    pin_match = re.search(r"!3d(-?\d+\.\d+)!4d(-?\d+\.\d+)", url)
    if pin_match:
        return float(pin_match.group(1)), float(pin_match.group(2))

    viewport_match = re.search(r"/@(-?\d+\.\d+),(-?\d+\.\d+)", url)
    if viewport_match:
        return float(viewport_match.group(1)), float(viewport_match.group(2))

    return None, None
