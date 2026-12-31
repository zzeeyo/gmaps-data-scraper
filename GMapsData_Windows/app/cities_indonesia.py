"""Daftar kota & kabupaten di seluruh Indonesia (38 provinsi), generator grid, dan geocoder fallback."""

from __future__ import annotations

import json
import math
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Optional

from geo_indonesia import PURWOKERTO_BBOX, SEARCH_POINTS as PURWOKERTO_SEARCH_POINTS


@dataclass(frozen=True)
class CityProfile:
    nama: str
    provinsi: str
    lat: Optional[float]
    lng: Optional[float]
    bbox: Optional[dict[str, float]]
    search_points: list[dict[str, Any]]
    is_purwokerto: bool = False


def _bbox_from_center(lat: float, lng: float, half_span_km: float = 5.0) -> dict[str, float]:
    """Buat perkiraan bounding box persegi (derajat WGS84) dari titik pusat kota."""
    dlat = half_span_km / 111.32
    cos_lat = max(math.cos(math.radians(lat)), 0.1)
    dlng = half_span_km / (111.32 * cos_lat)
    return {
        "north": round(lat + dlat, 5),
        "south": round(lat - dlat, 5),
        "west": round(lng - dlng, 5),
        "east": round(lng + dlng, 5),
    }


def _grid_from_bbox(
    nama: str,
    lat: float,
    lng: float,
    bbox: dict[str, float],
    radius_km: float = 5.0,
) -> list[dict[str, Any]]:
    """Bangun 9 titik grid pencarian (pusat + 4 penjuru dalam + 4 koridor sekitar)."""
    half_lat = max((bbox["north"] - bbox["south"]) / 2.0, 0.02)
    half_lng = max((bbox["east"] - bbox["west"]) / 2.0, 0.02)
    outer_lat = max(radius_km, 2.0) / 111.32 * 0.75
    cos_lat = max(math.cos(math.radians(lat)), 0.1)
    outer_lng = max(radius_km, 2.0) / (111.32 * cos_lat) * 0.75

    points = [
        {"nama": f"Pusat {nama}", "lat": round(lat, 5), "lng": round(lng, 5), "zoom": 14},
        {"nama": f"{nama} Utara", "lat": round(lat + half_lat * 0.65, 5), "lng": round(lng, 5), "zoom": 14},
        {"nama": f"{nama} Timur", "lat": round(lat, 5), "lng": round(lng + half_lng * 0.65, 5), "zoom": 14},
        {"nama": f"{nama} Selatan", "lat": round(lat - half_lat * 0.65, 5), "lng": round(lng, 5), "zoom": 14},
        {"nama": f"{nama} Barat", "lat": round(lat, 5), "lng": round(lng - half_lng * 0.65, 5), "zoom": 14},
    ]
    if radius_km > 0:
        points.extend(
            [
                {
                    "nama": f"Sekitar Utara {nama}",
                    "lat": round(bbox["north"] + outer_lat, 5),
                    "lng": round(lng, 5),
                    "zoom": 14,
                },
                {
                    "nama": f"Sekitar Timur {nama}",
                    "lat": round(lat, 5),
                    "lng": round(bbox["east"] + outer_lng, 5),
                    "zoom": 14,
                },
                {
                    "nama": f"Sekitar Selatan {nama}",
                    "lat": round(bbox["south"] - outer_lat, 5),
                    "lng": round(lng, 5),
                    "zoom": 14,
                },
                {
                    "nama": f"Sekitar Barat {nama}",
                    "lat": round(lat, 5),
                    "lng": round(bbox["west"] - outer_lng, 5),
                    "zoom": 14,
                },
            ]
        )
    return points


# Katalog kota & ibu kota kabupaten utama seluruh 38 provinsi Indonesia:
# (nama, provinsi, lat, lng, half_span_km)
INDONESIA_CITY_CATALOG: tuple[tuple[str, str, float, float, float], ...] = (
    # Jawa Tengah
    ("Purwokerto", "Jawa Tengah", -7.4248, 109.2300, 3.8),
    ("Semarang", "Jawa Tengah", -6.9932, 110.4203, 7.5),
    ("Surakarta (Solo)", "Jawa Tengah", -7.5755, 110.8243, 4.8),
    ("Tegal", "Jawa Tengah", -6.8694, 109.1402, 4.0),
    ("Pekalongan", "Jawa Tengah", -6.8886, 109.6753, 4.0),
    ("Magelang", "Jawa Tengah", -7.4797, 110.2177, 3.8),
    ("Salatiga", "Jawa Tengah", -7.3305, 110.5084, 4.0),
    ("Cilacap", "Jawa Tengah", -7.7279, 109.0059, 5.0),
    ("Purbalingga", "Jawa Tengah", -7.3908, 109.3636, 4.0),
    ("Banjarnegara", "Jawa Tengah", -7.3997, 109.6960, 4.0),
    ("Kebumen", "Jawa Tengah", -7.6673, 109.6515, 4.5),
    ("Purworejo", "Jawa Tengah", -7.7115, 110.0080, 4.0),
    ("Wonosobo", "Jawa Tengah", -7.3632, 109.9001, 4.0),
    ("Klaten", "Jawa Tengah", -7.7058, 110.6064, 4.5),
    ("Boyolali", "Jawa Tengah", -7.5311, 110.5956, 4.0),
    ("Sukoharjo", "Jawa Tengah", -7.6820, 110.8328, 4.5),
    ("Karanganyar", "Jawa Tengah", -7.5966, 110.9507, 4.5),
    ("Sragen", "Jawa Tengah", -7.4268, 111.0222, 4.5),
    ("Wonogiri", "Jawa Tengah", -7.8140, 110.9248, 4.5),
    ("Kudus", "Jawa Tengah", -6.8048, 110.8405, 4.5),
    ("Jepara", "Jawa Tengah", -6.5888, 110.6684, 4.5),
    ("Pati", "Jawa Tengah", -6.7559, 111.0380, 4.5),
    ("Demak", "Jawa Tengah", -6.8948, 110.6383, 4.5),
    ("Kendal", "Jawa Tengah", -6.9255, 110.2038, 4.5),
    ("Brebes", "Jawa Tengah", -6.8731, 109.0422, 4.5),
    ("Pemalang", "Jawa Tengah", -6.8906, 109.3808, 4.5),
    ("Batang", "Jawa Tengah", -6.9082, 109.7304, 4.0),
    ("Temanggung", "Jawa Tengah", -7.3161, 110.1753, 4.0),
    ("Blora", "Jawa Tengah", -6.9697, 111.4192, 4.0),
    ("Rembang", "Jawa Tengah", -6.7086, 111.3416, 4.0),
    ("Grobogan (Purwodadi)", "Jawa Tengah", -7.0868, 110.9163, 4.5),
    # DI Yogyakarta
    ("Yogyakarta", "DI Yogyakarta", -7.7956, 110.3695, 5.0),
    ("Sleman", "DI Yogyakarta", -7.7156, 110.3556, 6.0),
    ("Bantul", "DI Yogyakarta", -7.8881, 110.3289, 5.5),
    ("Kulon Progo (Wates)", "DI Yogyakarta", -7.8580, 110.1592, 4.5),
    ("Gunungkidul (Wonosari)", "DI Yogyakarta", -7.9666, 110.6026, 4.5),
    # DKI Jakarta
    ("Jakarta Pusat", "DKI Jakarta", -6.1862, 106.8341, 4.5),
    ("Jakarta Selatan", "DKI Jakarta", -6.2615, 106.8106, 6.5),
    ("Jakarta Barat", "DKI Jakarta", -6.1674, 106.7637, 6.0),
    ("Jakarta Timur", "DKI Jakarta", -6.2250, 106.9004, 7.0),
    ("Jakarta Utara", "DKI Jakarta", -6.1384, 106.8639, 6.5),
    # Jawa Barat
    ("Bandung", "Jawa Barat", -6.9175, 107.6191, 7.5),
    ("Bekasi", "Jawa Barat", -6.2383, 106.9756, 7.5),
    ("Depok", "Jawa Barat", -6.4025, 106.7942, 6.5),
    ("Bogor", "Jawa Barat", -6.5971, 106.8060, 6.0),
    ("Cimahi", "Jawa Barat", -6.8722, 107.5425, 4.0),
    ("Cirebon", "Jawa Barat", -6.7320, 108.5523, 4.5),
    ("Tasikmalaya", "Jawa Barat", -7.3274, 108.2207, 5.5),
    ("Sukabumi", "Jawa Barat", -6.9277, 106.9300, 4.5),
    ("Banjar", "Jawa Barat", -7.3745, 108.5324, 4.0),
    ("Karawang", "Jawa Barat", -6.3227, 107.3376, 5.5),
    ("Purwakarta", "Jawa Barat", -6.5569, 107.4433, 4.5),
    ("Subang", "Jawa Barat", -6.5716, 107.7587, 4.5),
    ("Garut", "Jawa Barat", -7.2279, 107.9087, 5.0),
    ("Sumedang", "Jawa Barat", -6.8586, 107.9207, 4.5),
    ("Cianjur", "Jawa Barat", -6.8208, 107.1425, 4.5),
    ("Indramayu", "Jawa Barat", -6.3276, 108.3249, 4.5),
    ("Majalengka", "Jawa Barat", -6.8364, 108.2277, 4.5),
    ("Kuningan", "Jawa Barat", -6.9766, 108.4831, 4.5),
    ("Ciamis", "Jawa Barat", -7.3297, 108.3532, 4.5),
    # Banten
    ("Tangerang", "Banten", -6.1783, 106.6319, 6.5),
    ("Tangerang Selatan", "Banten", -6.2886, 106.7179, 6.5),
    ("Serang", "Banten", -6.1104, 106.1640, 5.5),
    ("Cilegon", "Banten", -6.0025, 106.0111, 5.0),
    ("Pandeglang", "Banten", -6.3089, 106.1067, 4.5),
    ("Lebak (Rangkasbitung)", "Banten", -6.3592, 106.2493, 4.5),
    # Jawa Timur
    ("Surabaya", "Jawa Timur", -7.2575, 112.7521, 8.5),
    ("Malang", "Jawa Timur", -7.9666, 112.6326, 6.0),
    ("Batu", "Jawa Timur", -7.8671, 112.5239, 4.5),
    ("Sidoarjo", "Jawa Timur", -7.4478, 112.7183, 6.0),
    ("Gresik", "Jawa Timur", -7.1566, 112.6555, 5.0),
    ("Kediri", "Jawa Timur", -7.8480, 112.0178, 5.0),
    ("Madiun", "Jawa Timur", -7.6298, 111.5239, 4.5),
    ("Mojokerto", "Jawa Timur", -7.4722, 112.4336, 4.0),
    ("Pasuruan", "Jawa Timur", -7.6453, 112.9075, 4.5),
    ("Probolinggo", "Jawa Timur", -7.7543, 113.2159, 4.5),
    ("Blitar", "Jawa Timur", -8.0955, 112.1609, 4.5),
    ("Jember", "Jawa Timur", -8.1724, 113.7007, 5.5),
    ("Banyuwangi", "Jawa Timur", -8.2192, 114.3691, 5.5),
    ("Jombang", "Jawa Timur", -7.5460, 112.2331, 4.5),
    ("Tulungagung", "Jawa Timur", -8.0657, 111.9025, 4.5),
    ("Ponorogo", "Jawa Timur", -7.8686, 111.4620, 4.5),
    ("Bojonegoro", "Jawa Timur", -7.1502, 111.8817, 4.5),
    ("Tuban", "Jawa Timur", -6.8976, 112.0649, 4.5),
    ("Lamongan", "Jawa Timur", -7.1167, 112.4167, 4.5),
    # Bali & Nusa Tenggara
    ("Denpasar", "Bali", -8.6705, 115.2126, 6.0),
    ("Badung (Kuta / Canggu)", "Bali", -8.6500, 115.1400, 6.5),
    ("Gianyar (Ubud)", "Bali", -8.5069, 115.2625, 5.5),
    ("Singaraja (Buleleng)", "Bali", -8.1120, 115.0882, 4.5),
    ("Mataram", "Nusa Tenggara Barat", -8.5833, 116.1167, 5.0),
    ("Bima", "Nusa Tenggara Barat", -8.4601, 118.7267, 4.5),
    ("Kupang", "Nusa Tenggara Timur", -10.1772, 123.6070, 5.5),
    ("Labuan Bajo", "Nusa Tenggara Timur", -8.4964, 119.8877, 4.5),
    # Sumatera
    ("Banda Aceh", "Aceh", 5.5483, 95.3238, 5.0),
    ("Lhokseumawe", "Aceh", 5.1801, 97.1507, 4.5),
    ("Medan", "Sumatera Utara", 3.5952, 98.6722, 8.0),
    ("Binjai", "Sumatera Utara", 3.6001, 98.4854, 4.5),
    ("Pematangsiantar", "Sumatera Utara", 2.9595, 99.0687, 4.5),
    ("Tebing Tinggi", "Sumatera Utara", 3.3285, 99.1625, 4.0),
    ("Padang", "Sumatera Barat", -0.9471, 100.4172, 6.5),
    ("Bukittinggi", "Sumatera Barat", -0.3056, 100.3692, 4.0),
    ("Payakumbuh", "Sumatera Barat", -0.2159, 100.6334, 4.0),
    ("Pekanbaru", "Riau", 0.5071, 101.4478, 7.0),
    ("Dumai", "Riau", 1.6671, 101.4432, 5.0),
    ("Batam", "Kepulauan Riau", 1.0456, 104.0305, 7.5),
    ("Tanjungpinang", "Kepulauan Riau", 0.9186, 104.4554, 5.0),
    ("Jambi", "Jambi", -1.6101, 103.6131, 6.0),
    ("Palembang", "Sumatera Selatan", -2.9761, 104.7754, 7.5),
    ("Lubuklinggau", "Sumatera Selatan", -3.2967, 102.8617, 4.5),
    ("Prabumulih", "Sumatera Selatan", -3.4328, 104.2356, 4.5),
    ("Pangkalpinang", "Kepulauan Bangka Belitung", -2.1316, 106.1169, 4.5),
    ("Bengkulu", "Bengkulu", -3.7928, 102.2608, 5.5),
    ("Bandar Lampung", "Lampung", -5.4292, 105.2610, 6.5),
    ("Metro", "Lampung", -5.1131, 105.3067, 4.0),
    # Kalimantan
    ("Pontianak", "Kalimantan Barat", -0.0263, 109.3425, 6.0),
    ("Singkawang", "Kalimantan Barat", 0.9062, 108.9872, 4.5),
    ("Palangka Raya", "Kalimantan Tengah", -2.2136, 113.9108, 6.0),
    ("Banjarmasin", "Kalimantan Selatan", -3.3194, 114.5908, 5.5),
    ("Banjarbaru", "Kalimantan Selatan", -3.4424, 114.8315, 5.5),
    ("Balikpapan", "Kalimantan Timur", -1.2379, 116.8529, 7.0),
    ("Samarinda", "Kalimantan Timur", -0.5022, 117.1536, 7.0),
    ("Bontang", "Kalimantan Timur", 0.1333, 117.5000, 4.5),
    ("Tarakan", "Kalimantan Utara", 3.3274, 117.5785, 4.5),
    ("Tanjung Selor", "Kalimantan Utara", 2.8375, 117.3653, 4.0),
    # Sulawesi
    ("Manado", "Sulawesi Utara", 1.4748, 124.8421, 5.5),
    ("Bitung", "Sulawesi Utara", 1.4451, 125.1825, 4.5),
    ("Tomohon", "Sulawesi Utara", 1.3257, 124.8390, 4.0),
    ("Gorontalo", "Gorontalo", 0.5435, 123.0568, 4.5),
    ("Palu", "Sulawesi Tengah", -0.8917, 119.8707, 5.5),
    ("Mamuju", "Sulawesi Barat", -2.6775, 118.8862, 4.5),
    ("Makassar", "Sulawesi Selatan", -5.1477, 119.4327, 7.5),
    ("Parepare", "Sulawesi Selatan", -4.0167, 119.6236, 4.0),
    ("Palopo", "Sulawesi Selatan", -2.9925, 120.1969, 4.0),
    ("Kendari", "Sulawesi Tenggara", -3.9985, 122.5129, 5.5),
    ("Baubau", "Sulawesi Tenggara", -5.4666, 122.6026, 4.5),
    # Maluku & Papua (termasuk 4 DOB Papua)
    ("Ambon", "Maluku", -3.6954, 128.1814, 5.0),
    ("Tual", "Maluku", -5.6290, 132.7484, 4.0),
    ("Ternate", "Maluku Utara", 0.7893, 127.3878, 4.5),
    ("Sofifi", "Maluku Utara", 0.7376, 127.5582, 4.0),
    ("Jayapura", "Papua", -2.5916, 140.6690, 5.5),
    ("Manokwari", "Papua Barat", -0.8615, 134.0620, 4.5),
    ("Sorong", "Papua Barat Daya", -0.8762, 131.2558, 5.0),
    ("Merauke", "Papua Selatan", -8.4932, 140.4018, 5.0),
    ("Nabire", "Papua Tengah", -3.3666, 135.4963, 4.5),
    ("Timika (Mimika)", "Papua Tengah", -4.5468, 136.8874, 5.0),
    ("Wamena (Jayawijaya)", "Papua Pegunungan", -4.0984, 138.9498, 4.5),
)

# Alias populer kota di Indonesia agar pencarian fleksibel
CITY_ALIASES: dict[str, str] = {
    "solo": "Surakarta (Solo)",
    "surakarta": "Surakarta (Solo)",
    "jogja": "Yogyakarta",
    "jogjakarta": "Yogyakarta",
    "yogya": "Yogyakarta",
    "jakarta": "Jakarta Pusat",
    "jaksel": "Jakarta Selatan",
    "jakpus": "Jakarta Pusat",
    "jakbar": "Jakarta Barat",
    "jaktim": "Jakarta Timur",
    "jakut": "Jakarta Utara",
    "tangsel": "Tangerang Selatan",
    "pwt": "Purwokerto",
    "banyumas": "Purwokerto",
    "sby": "Surabaya",
    "bdg": "Bandung",
    "smg": "Semarang",
    "ubud": "Gianyar (Ubud)",
    "kuta": "Badung (Kuta / Canggu)",
    "canggu": "Badung (Kuta / Canggu)",
    "badung": "Badung (Kuta / Canggu)",
    "timika": "Timika (Mimika)",
    "wamena": "Wamena (Jayawijaya)",
    "purwodadi": "Grobogan (Purwodadi)",
    "wonosari": "Gunungkidul (Wonosari)",
    "wates": "Kulon Progo (Wates)",
    "rangkasbitung": "Lebak (Rangkasbitung)",
    "singaraja": "Singaraja (Buleleng)",
}


def _norm_city_key(text: str) -> str:
    cleaned = re.sub(r"^(?:kota|kabupaten|kab\.?)\s+", "", text.strip(), flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", cleaned).strip().lower()


_CATALOG_BY_KEY: dict[str, tuple[str, str, float, float, float]] = {}
for _entry in INDONESIA_CITY_CATALOG:
    _CATALOG_BY_KEY[_norm_city_key(_entry[0])] = _entry
    # Juga index bagian sebelum tanda kurung, mis. "Surakarta (Solo)" -> "surakarta"
    _base = re.sub(r"\s*\([^)]*\)", "", _entry[0]).strip()
    _CATALOG_BY_KEY.setdefault(_norm_city_key(_base), _entry)


def list_indonesia_cities() -> list[dict[str, str]]:
    """Daftar kota untuk dropdown UI."""
    return [{"nama": nama, "provinsi": prov} for nama, prov, _, _, _ in INDONESIA_CITY_CATALOG]


def _geocode_custom_city(city_name: str) -> Optional[tuple[float, float, dict[str, float]]]:
    """Cari koordinat kota/kabupaten kustom di Indonesia via OpenStreetMap Nominatim."""
    query = urllib.parse.urlencode(
        {"q": f"{city_name}, Indonesia", "format": "json", "limit": 1, "countrycodes": "id"}
    )
    url = f"https://nominatim.openstreetmap.org/search?{query}"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "gmaps-scraper-indonesia/1.0 (local-desktop-tool)"},
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            items = json.loads(resp.read().decode("utf-8"))
        if not items:
            return None
        first = items[0]
        lat = float(first["lat"])
        lng = float(first["lon"])
        bb = first.get("boundingbox")
        if bb and len(bb) == 4:
            # Nominatim boundingbox order: [south, north, west, east]
            south, north, west, east = (float(x) for x in bb)
            # Jika boundingbox terlalu besar (mis. level kabupaten luas), batasi wajar di sekitar pusat kota
            if (north - south) > 0.35 or (east - west) > 0.35:
                bbox = _bbox_from_center(lat, lng, half_span_km=6.0)
            else:
                bbox = {"north": north, "south": south, "west": west, "east": east}
        else:
            bbox = _bbox_from_center(lat, lng, half_span_km=5.0)
        return lat, lng, bbox
    except Exception:
        return None


def resolve_city(
    city_input: str,
    radius_km: float = 5.0,
    allow_geocode: bool = True,
) -> CityProfile:
    """
    Selesaikan nama kota/kabupaten di Indonesia menjadi `CityProfile`.

    - Jika cocok katalog 140+ kota/kabupaten (atau aliasnya), langsung selesai secara offline.
    - Jika kota kustom di luar katalog, otomatis mencari koordinat via Nominatim (bila `allow_geocode=True`).
    - Jika geocoding gagal/offline, tetap mengembalikan `CityProfile` berbasis nama kota agar pencarian tetap berjalan.
    """
    raw = (city_input or "").strip() or "Purwokerto"
    key = _norm_city_key(raw)

    if key in CITY_ALIASES:
        key = _norm_city_key(CITY_ALIASES[key])

    if key in _CATALOG_BY_KEY:
        nama, prov, lat, lng, half_span = _CATALOG_BY_KEY[key]
        if nama == "Purwokerto":
            return CityProfile(
                nama="Purwokerto",
                provinsi="Jawa Tengah",
                lat=lat,
                lng=lng,
                bbox=dict(PURWOKERTO_BBOX),
                search_points=list(PURWOKERTO_SEARCH_POINTS),
                is_purwokerto=True,
            )
        bbox = _bbox_from_center(lat, lng, half_span_km=half_span)
        points = _grid_from_bbox(nama, lat, lng, bbox=bbox, radius_km=radius_km)
        return CityProfile(
            nama=nama,
            provinsi=prov,
            lat=lat,
            lng=lng,
            bbox=bbox,
            search_points=points,
            is_purwokerto=False,
        )

    # Kota kustom di luar katalog -> coba geocode otomatis
    if allow_geocode:
        geo = _geocode_custom_city(raw)
        if geo is not None:
            lat, lng, bbox = geo
            points = _grid_from_bbox(raw, lat, lng, bbox=bbox, radius_km=radius_km)
            return CityProfile(
                nama=raw,
                provinsi="Indonesia",
                lat=lat,
                lng=lng,
                bbox=bbox,
                search_points=points,
                is_purwokerto=False,
            )

    # Fallback tanpa koordinat (Google Maps mencari langsung berdasarkan nama kota)
    return CityProfile(
        nama=raw,
        provinsi="Indonesia",
        lat=None,
        lng=None,
        bbox=None,
        search_points=[{"nama": f"Area {raw}", "lat": None, "lng": None, "zoom": 13}],
        is_purwokerto=False,
    )


def city_slug(city_name: str) -> str:
    """Buat slug aman untuk nama file output Excel."""
    cleaned = re.sub(r"[^a-z0-9]+", "_", city_name.lower()).strip("_")
    return cleaned or "indonesia"
