"""Ekspor data hasil pencarian Google Maps ke berkas Excel (.xlsx) dan CSV (.csv)."""

from __future__ import annotations

import csv
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

HEADER_FILL = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
HEADER_FONT = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
ZEBRA_FILL = PatternFill(start_color="F5F8FC", end_color="F5F8FC", fill_type="solid")
LINK_FONT = Font(name="Calibri", size=10, color="0563C1", underline="single")
BODY_FONT = Font(name="Calibri", size=10, color="1F2937")
TITLE_FONT = Font(name="Calibri", size=13, bold=True, color="1F4E78")
SUBTITLE_FONT = Font(name="Calibri", size=11, bold=True, color="1F4E78")
THIN_BORDER_SIDE = Side(border_style="thin", color="D1D5DB")
CELL_BORDER = Border(
    left=THIN_BORDER_SIDE,
    right=THIN_BORDER_SIDE,
    top=THIN_BORDER_SIDE,
    bottom=THIN_BORDER_SIDE,
)

HEADERS = [
    ("nama_usaha", "Nama Usaha", 32),
    ("kategori_gmaps", "Kategori Usaha", 24),
    ("rating", "Rating", 10),
    ("jumlah_ulasan", "Jumlah Ulasan", 15),
    ("status_operasional", "Status Operasional", 20),
    ("alamat", "Alamat", 46),
    ("kecamatan", "Kecamatan", 22),
    ("kelurahan", "Kelurahan", 22),
    ("nomor_telepon", "Nomor Telepon", 20),
    ("nomor_wa", "Nomor WhatsApp", 18),
    ("link_whatsapp", "Tautan WhatsApp", 32),
    ("website", "Situs Web / Media Sosial", 36),
    ("link_gmaps", "Tautan Google Maps", 42),
    ("kategori_pencarian", "Kata Kunci", 20),
    ("status_area", "Status Area", 26),
    ("jarak_luar_km", "Jarak Luar Area (km)", 22),
    ("latitude", "Latitude", 14),
    ("longitude", "Longitude", 14),
    ("area_pencarian", "Area Pencarian", 26),
]


def _display_header(key: str, default_title: str, city_name: str) -> str:
    if key == "jarak_luar_km":
        return f"Jarak Luar {city_name} (km)"
    return default_title


def _write_data_sheet(
    ws: Any,
    rows: list[dict[str, Any]],
    city_name: str = "Indonesia",
) -> None:
    ws.views.sheetView[0].showGridLines = True
    ws.freeze_panes = "A2"

    # Header
    for col_idx, (key, title, width) in enumerate(HEADERS, start=1):
        display_title = _display_header(key, title, city_name)
        cell = ws.cell(row=1, column=col_idx, value=display_title)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = CELL_BORDER
        ws.column_dimensions[get_column_letter(col_idx)].width = width
    ws.row_dimensions[1].height = 28

    # Rows
    for row_idx, item in enumerate(rows, start=2):
        is_zebra = row_idx % 2 == 1
        for col_idx, (key, _, _) in enumerate(HEADERS, start=1):
            value = item.get(key, "")
            cell = ws.cell(row=row_idx, column=col_idx, value=value)
            cell.border = CELL_BORDER
            cell.font = BODY_FONT
            if is_zebra:
                cell.fill = ZEBRA_FILL

            if key in ("nomor_telepon", "nomor_wa"):
                # Simpan sebagai teks agar angka 0 di depan dan nomor 628... tidak rusak di Excel.
                cell.value = str(value) if value else ""
                cell.number_format = "@"
                cell.alignment = Alignment(horizontal="left", vertical="center")
            elif key in ("link_gmaps", "link_whatsapp", "website"):
                url = str(value or "").strip()
                if url.startswith("http"):
                    cell.hyperlink = url
                    cell.font = LINK_FONT
                cell.alignment = Alignment(horizontal="left", vertical="center")
            elif key == "alamat":
                cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
            elif key == "rating":
                cell.alignment = Alignment(horizontal="right", vertical="center")
                if isinstance(value, (int, float)):
                    cell.number_format = "0.0"
            elif key == "jumlah_ulasan":
                cell.alignment = Alignment(horizontal="right", vertical="center")
                if isinstance(value, int):
                    cell.number_format = "#,##0"
            elif key in ("jarak_luar_km", "latitude", "longitude"):
                cell.alignment = Alignment(horizontal="right", vertical="center")
                if key == "jarak_luar_km" and isinstance(value, (int, float)):
                    cell.number_format = "0.00"
                elif key in ("latitude", "longitude") and isinstance(value, (int, float)):
                    cell.number_format = "0.000000"
            elif key in ("status_area", "status_operasional"):
                cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            else:
                cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)

    last_col = get_column_letter(len(HEADERS))
    last_row = max(len(rows) + 1, 1)
    ws.auto_filter.ref = f"A1:{last_col}{last_row}"


def export_to_excel(
    output_path: str | Path,
    included_rows: list[dict[str, Any]],
    excluded_rows: list[dict[str, Any]] | None = None,
    keywords: list[str] | None = None,
    max_radius_km: float = 5.0,
    city_name: str = "Indonesia",
) -> Path:
    """Simpan hasil pencarian ke buku kerja Excel dengan lembar data dan ringkasan."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    excluded_rows = excluded_rows or []
    city_label = (city_name or "Indonesia").strip()

    wb = Workbook()

    # Sheet 1: Data Usaha (dalam radius)
    ws_data = wb.active
    ws_data.title = "Data Usaha"
    _write_data_sheet(ws_data, included_rows, city_name=city_label)

    # Sheet 2: Di Luar Radius (jika ada, untuk audit)
    if excluded_rows:
        ws_out = wb.create_sheet(title="Di Luar Radius")
        _write_data_sheet(ws_out, excluded_rows, city_name=city_label)

    # Sheet 3: Ringkasan
    ws_sum = wb.create_sheet(title="Ringkasan")
    ws_sum.column_dimensions["A"].width = 38
    ws_sum.column_dimensions["B"].width = 32
    ws_sum.column_dimensions["C"].width = 18

    ws_sum["A1"] = f"Ringkasan Hasil Pencarian Google Maps — {city_label}"
    ws_sum["A1"].font = TITLE_FONT
    ws_sum.merge_cells("A1:C1")
    ws_sum.row_dimensions[1].height = 28

    dalam_kota = sum(1 for r in included_rows if r.get("status_area") == f"Dalam {city_label}")
    luar_radius_ok = sum(
        1 for r in included_rows if str(r.get("status_area", "")).startswith(f"Luar {city_label}")
    )
    tanpa_coord = sum(
        1 for r in included_rows if "Koordinat Tidak Ditemukan" in str(r.get("status_area", ""))
    )
    punya_telp = sum(1 for r in included_rows if str(r.get("nomor_telepon", "")).strip())
    punya_wa = sum(1 for r in included_rows if str(r.get("link_whatsapp", "")).strip())
    punya_web = sum(1 for r in included_rows if str(r.get("website", "")).strip())
    ratings = [float(r["rating"]) for r in included_rows if isinstance(r.get("rating"), (int, float))]
    avg_rating = f"{sum(ratings) / len(ratings):.2f}" if ratings else "-"

    summary_items = [
        ("Waktu Ekspor", datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        ("Kota/Wilayah", city_label),
        ("Kata Kunci", ", ".join(keywords or []) or "-"),
        (f"Maks. Radius di Luar {city_label} (km)", max_radius_km),
        ("Total Usaha Masuk Filter", len(included_rows)),
        (f"  - Dalam {city_label}", dalam_kota),
        (f"  - Luar {city_label} (<= {max_radius_km:g} km)", luar_radius_ok),
        ("  - Koordinat Belum Terbaca", tanpa_coord),
        ("Total Usaha dengan Nomor Telepon", punya_telp),
        ("Total Usaha dengan Tautan WhatsApp", punya_wa),
        ("Total Usaha dengan Situs Web / Media Sosial", punya_web),
        ("Rata-Rata Rating Usaha", avg_rating),
        ("Total Usaha Tanpa Nomor Telepon", len(included_rows) - punya_telp),
        (f"Disaring (Di Luar > {max_radius_km:g} km)", len(excluded_rows)),
    ]

    for idx, (label, val) in enumerate(summary_items, start=3):
        c_label = ws_sum.cell(row=idx, column=1, value=label)
        c_val = ws_sum.cell(row=idx, column=2, value=val)
        c_label.font = Font(name="Calibri", size=10, bold=(not label.startswith(" ")))
        c_val.font = Font(name="Calibri", size=10)
        c_label.border = CELL_BORDER
        c_val.border = CELL_BORDER
        c_label.alignment = Alignment(horizontal="left", vertical="center")
        c_val.alignment = Alignment(horizontal="left", vertical="center")

    # Sebaran per Kecamatan & Kelurahan (Masuk Filter)
    if included_rows:
        breakdown_title_row = len(summary_items) + 5
        ws_sum.cell(
            row=breakdown_title_row,
            column=1,
            value="Sebaran per Kecamatan dan Kelurahan (Masuk Filter)",
        ).font = SUBTITLE_FONT
        ws_sum.merge_cells(
            start_row=breakdown_title_row,
            start_column=1,
            end_row=breakdown_title_row,
            end_column=3,
        )

        header_row = breakdown_title_row + 1
        for col_idx, title in enumerate(("Kecamatan", "Kelurahan", "Jumlah Usaha"), start=1):
            cell = ws_sum.cell(row=header_row, column=col_idx, value=title)
            cell.fill = HEADER_FILL
            cell.font = HEADER_FONT
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = CELL_BORDER
        ws_sum.row_dimensions[header_row].height = 24

        counts: Counter[tuple[str, str]] = Counter()
        for r in included_rows:
            kec = str(r.get("kecamatan") or "").strip() or "(Belum Teridentifikasi)"
            kel = str(r.get("kelurahan") or "").strip() or "(Belum Teridentifikasi)"
            counts[(kec, kel)] += 1

        sorted_counts = sorted(
            counts.items(),
            key=lambda kv: (
                kv[0][0] == "(Belum Teridentifikasi)",
                kv[0][0],
                kv[0][1] == "(Belum Teridentifikasi)",
                kv[0][1],
            ),
        )

        for offset, ((kec, kel), jumlah) in enumerate(sorted_counts, start=1):
            row_idx = header_row + offset
            is_zebra = offset % 2 == 0
            for col_idx, val in enumerate((kec, kel, jumlah), start=1):
                cell = ws_sum.cell(row=row_idx, column=col_idx, value=val)
                cell.font = BODY_FONT
                cell.border = CELL_BORDER
                if is_zebra:
                    cell.fill = ZEBRA_FILL
                cell.alignment = Alignment(
                    horizontal="right" if col_idx == 3 else "left",
                    vertical="center",
                )

    wb.save(path)
    return path


def export_to_csv(
    output_path: str | Path,
    included_rows: list[dict[str, Any]],
    city_name: str = "Indonesia",
) -> Path:
    """Simpan hasil pencarian ke berkas CSV (UTF-8 BOM agar rapi dibuka di Excel/CRM)."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    city_label = (city_name or "Indonesia").strip()

    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([_display_header(key, title, city_label) for key, title, _ in HEADERS])
        for item in included_rows:
            row_values: list[Any] = []
            for key, _, _ in HEADERS:
                val = item.get(key, "")
                if val is None:
                    val = ""
                row_values.append(val)
            writer.writerow(row_values)

    return path
