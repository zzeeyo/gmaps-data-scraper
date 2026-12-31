"""Server web lokal (tanpa library eksternal) untuk GMaps Scraper Indonesia.

Menyajikan antarmuka dashboard obsidian di http://127.0.0.1:8765 dan menjalankan
scraper.py di latar belakang tanpa membuka jendela CMD di Windows.
"""

from __future__ import annotations

import json
import os
import platform
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import webbrowser
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional
from urllib.parse import parse_qs, urlparse

_THIS_DIR = str(Path(__file__).resolve().parent)
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

from browser_utils import find_system_browser
from cities_indonesia import list_indonesia_cities

IS_FROZEN = bool(getattr(sys, "frozen", False))
SCRIPT_DIR = Path(__file__).resolve().parent


def _resolve_app_dir() -> Path:
    if IS_FROZEN:
        return Path(sys.executable).resolve().parent
    if SCRIPT_DIR.name.lower() == "app":
        return SCRIPT_DIR.parent
    return SCRIPT_DIR


def _resolve_output_dir(app_dir: Path) -> Path:
    env_dir = os.environ.get("GMAPS_OUTPUT_DIR", "").strip()
    if env_dir:
        return Path(env_dir).resolve()
    return app_dir / "Hasil_Scraping"


APP_DIR = _resolve_app_dir()
OUTPUT_DIR = _resolve_output_dir(APP_DIR)
RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", SCRIPT_DIR))
WEB_DIR = RESOURCE_DIR / "web"
SCRAPER_PATH = SCRIPT_DIR / "scraper.py"
EXCEL_LINE_RE = re.compile(r"(?:File|Berkas) Excel\s*:\s*(.+\.xlsx)\s*$", re.IGNORECASE)
CSV_LINE_RE = re.compile(r"(?:File|Berkas) CSV\s*:\s*(.+\.csv)\s*$", re.IGNORECASE)
APP_ID = "gmaps-scraper-indonesia"


def _ensure_stdio_for_windowless() -> None:
    """Pada Windows pythonw.exe / .exe tanpa konsol, sys.stdout/stderr bernilai None; alihkan ke devnull agar aman."""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


class ScraperState:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.status: str = "idle"  # idle | setup | running | stopping | done | error
        self.logs: list[str] = []
        self.last_excel: str = ""
        self.last_csv: str = ""
        self.exit_code: Optional[int] = None
        self.waiting_verification: bool = False
        self._system_browser = find_system_browser()
        self._chromium_ready: bool = self._system_browser is not None
        self._proc: Optional[subprocess.Popen[str]] = None
        self._stop_file: Optional[Path] = None
        self._live_json_file: Optional[Path] = None
        self._last_live: dict[str, Any] = {}

    def _read_live_json(self, path: Optional[Path]) -> dict[str, Any]:
        if path is None or not path.is_file():
            return self._last_live
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                self._last_live = data
        except Exception:
            pass
        return self._last_live

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            excel_exists = bool(self.last_excel and Path(self.last_excel).is_file())
            csv_exists = bool(self.last_csv and Path(self.last_csv).is_file())
            live = self._read_live_json(self._live_json_file)
            return {
                "app": APP_ID,
                "mode": "exe" if IS_FROZEN else "python",
                "browser": self._system_browser[1] if self._system_browser else "Chromium",
                "status": self.status,
                "logs": list(self.logs),
                "last_excel": self.last_excel,
                "last_excel_name": Path(self.last_excel).name if self.last_excel else "",
                "excel_exists": excel_exists,
                "last_csv": self.last_csv,
                "last_csv_name": Path(self.last_csv).name if self.last_csv else "",
                "csv_exists": csv_exists,
                "exit_code": self.exit_code,
                "waiting_verification": self.waiting_verification,
                "live": live,
            }

    def _append_log(self, line: str) -> None:
        with self._lock:
            self.logs.append(line)
            if len(self.logs) > 2500:
                self.logs = self.logs[-2000:]
            if "halaman verifikasi/CAPTCHA" in line or "selesaikan secara manual" in line:
                self.waiting_verification = True
            m = EXCEL_LINE_RE.search(line)
            if m:
                self.last_excel = m.group(1).strip()
            mc = CSV_LINE_RE.search(line)
            if mc:
                self.last_csv = mc.group(1).strip()

    def _runtime_python_path(self) -> Path:
        if os.name == "nt":
            return SCRIPT_DIR / ".runtime" / "python.exe"
        for name in ("python3", "python"):
            cand = SCRIPT_DIR / ".runtime" / "bin" / name
            if cand.is_file():
                return cand
        return SCRIPT_DIR / ".runtime" / "bin" / "python3"

    def _venv_python_path(self) -> Path:
        if os.name == "nt":
            return SCRIPT_DIR / ".venv" / "Scripts" / "python.exe"
        for name in ("python3", "python"):
            cand = SCRIPT_DIR / ".venv" / "bin" / name
            if cand.is_file():
                return cand
        return SCRIPT_DIR / ".venv" / "bin" / "python3"

    def _preferred_python_path(self) -> Optional[Path]:
        rt_py = self._runtime_python_path()
        if rt_py.is_file():
            return rt_py
        venv_py = self._venv_python_path()
        if venv_py.is_file():
            return venv_py
        return None

    def _setup_marker_path(self) -> Path:
        if self._runtime_python_path().is_file():
            return SCRIPT_DIR / ".runtime" / ".setup_done"
        return SCRIPT_DIR / ".venv" / ".setup_done"

    def _resolve_base_python(self) -> str:
        """Gunakan python.exe pada Windows (dipadukan dengan CREATE_NO_WINDOW) agar pipe stabil."""
        exe = Path(sys.executable)
        if os.name == "nt" and exe.name.lower() == "pythonw.exe":
            sibling = exe.with_name("python.exe")
            if sibling.is_file():
                return str(sibling)
        return str(exe)

    def _subprocess_kwargs(self) -> dict[str, Any]:
        env = dict(os.environ)
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env["GMAPS_OUTPUT_DIR"] = str(OUTPUT_DIR)
        kwargs: dict[str, Any] = {
            "cwd": str(APP_DIR),
            "stdin": subprocess.PIPE,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "bufsize": 1,
            "env": env,
        }
        if os.name == "nt":
            kwargs["creationflags"] = (
                getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
                | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
            )
        return kwargs

    def _check_chromium_frozen(self) -> bool:
        if find_system_browser() is not None:
            return True
        try:
            res = subprocess.run(
                [sys.executable, "--check-chromium"],
                capture_output=True,
                timeout=30,
                cwd=str(APP_DIR),
                creationflags=(getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if os.name == "nt" else 0),
            )
            return res.returncode == 0
        except Exception:
            return False

    def _is_env_ready(self) -> bool:
        if IS_FROZEN:
            return self._chromium_ready
        runner_py = self._preferred_python_path()
        if runner_py is None or not runner_py.is_file():
            return False
        marker = self._setup_marker_path()
        if marker.is_file():
            return True
        try:
            res = subprocess.run(
                [str(runner_py), "-c", "import playwright, openpyxl"],
                capture_output=True,
                timeout=10,
                creationflags=(getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if os.name == "nt" else 0),
            )
            if res.returncode == 0:
                try:
                    marker.write_text("ok", encoding="utf-8")
                except Exception:
                    pass
                return True
        except Exception:
            pass
        return False

    def _start_frozen_setup_locked(self) -> None:
        if self.status == "setup":
            return
        self.status = "setup"
        self.logs = [
            "[SETUP] Chrome/Edge tidak terdeteksi — memeriksa ketersediaan Chromium lokal...",
        ]
        threading.Thread(target=self._run_frozen_setup, daemon=True).start()

    def ensure_ready_async(self) -> None:
        """Pastikan browser siap. Pada Windows dengan Chrome/Edge bawaan, mode .exe langsung SIAP (0 download)."""
        if IS_FROZEN:
            with self._lock:
                if self._chromium_ready:
                    return
                if find_system_browser() is not None:
                    self._system_browser = find_system_browser()
                    self._chromium_ready = True
                    return
                if self.status == "setup":
                    return
                self._start_frozen_setup_locked()
            return

        if self._is_env_ready():
            return
        with self._lock:
            if self.status == "setup":
                return
            self.status = "setup"
            self.logs = [
                "[SETUP] Pertama kali dijalankan — menyiapkan Playwright & OpenPyXL...",
                "[SETUP] Proses ini hanya sekali. Harap tunggu hingga status berubah menjadi 'SIAP'.",
            ]
        threading.Thread(target=self._run_auto_setup, daemon=True).start()

    def _run_step(self, label: str, cmd: list[str]) -> bool:
        self._append_log(f"\n{label}")
        kwargs = self._subprocess_kwargs()
        kwargs.pop("stdin", None)
        try:
            proc = subprocess.Popen(cmd, **kwargs)
            assert proc.stdout is not None
            for line in proc.stdout:
                cleaned = line.rstrip("\r\n")
                if cleaned:
                    self._append_log(cleaned)
            rc = proc.wait()
            if rc != 0:
                self._append_log(f"[ERROR] Langkah gagal (kode keluar {rc}).")
                return False
            return True
        except Exception as exc:
            self._append_log(f"[ERROR] Gagal menjalankan langkah setup: {exc}")
            return False

    def _run_frozen_setup(self) -> None:
        if self._check_chromium_frozen():
            with self._lock:
                self._chromium_ready = True
                self.status = "idle"
                self.logs = []
            return

        self._append_log(
            "[SETUP] Google Chrome/Microsoft Edge tidak ditemukan; mengunduh Chromium cadangan sekali saja..."
        )
        ok = self._run_step(
            "[1/1] Mengunduh browser Chromium cadangan...",
            [sys.executable, "--install-chromium"],
        )
        if ok:
            ok = self._check_chromium_frozen()

        with self._lock:
            if ok:
                self._chromium_ready = True
                self.status = "idle"
                self.logs.append(
                    "\n[OK] Browser siap! Silakan pilih kota dan masukkan kata kunci lalu klik 'Mulai Scraping'."
                )
            else:
                self._chromium_ready = False
                self.status = "error"
                self.logs.append(
                    "\n[ERROR] Gagal menyiapkan browser. Pastikan Google Chrome / Microsoft Edge terpasang atau koneksi internet aktif."
                )

    def _run_auto_setup(self) -> None:
        base_py = self._resolve_base_python()
        rt_py = self._runtime_python_path()
        venv_py = self._venv_python_path()
        req_file = SCRIPT_DIR / "requirements.txt"
        sys_browser = find_system_browser()

        ok = True
        if rt_py.is_file():
            target_py = rt_py
            ok = self._run_step(
                "[1/2] Memasang Playwright & OpenPyXL ke runtime portable...",
                [str(target_py), "-m", "pip", "install", "--no-warn-script-location", "-r", str(req_file)],
            )
            if ok:
                if sys_browser is not None:
                    self._append_log(
                        f"\n[2/2] Browser sistem terdeteksi ({sys_browser[1]}) — tidak perlu mengunduh Chromium!"
                    )
                else:
                    ok = self._run_step(
                        "[2/2] Mengunduh browser Chromium cadangan...",
                        [str(target_py), "-m", "playwright", "install", "chromium"],
                    )
        else:
            target_py = venv_py
            if not venv_py.is_file():
                ok = self._run_step(
                    "[1/4] Membuat virtual environment (.venv)...",
                    [base_py, "-m", "venv", str(SCRIPT_DIR / ".venv")],
                )
            if ok:
                ok = self._run_step(
                    "[2/4] Memperbarui pip...",
                    [str(target_py), "-m", "pip", "install", "--upgrade", "pip"],
                )
            if ok:
                ok = self._run_step(
                    "[3/4] Memasang Playwright & OpenPyXL...",
                    [str(target_py), "-m", "pip", "install", "-r", str(req_file)],
                )
            if ok:
                if sys_browser is not None:
                    self._append_log(
                        f"\n[4/4] Browser sistem terdeteksi ({sys_browser[1]}) — tidak perlu mengunduh Chromium!"
                    )
                else:
                    ok = self._run_step(
                        "[4/4] Mengunduh browser Chromium untuk Playwright...",
                        [str(target_py), "-m", "playwright", "install", "chromium"],
                    )

        with self._lock:
            if ok:
                try:
                    self._setup_marker_path().write_text("ok", encoding="utf-8")
                except Exception:
                    pass
                self.status = "idle"
                self.logs.append(
                    "\n[OK] Setup selesai! Silakan pilih kota dan masukkan kata kunci lalu klik 'Mulai Scraping'."
                )
            else:
                self.status = "error"
                self.logs.append(
                    "\n[ERROR] Setup awal gagal. Pastikan koneksi internet aktif, lalu buka ulang aplikasi."
                )

    def start(
        self,
        keywords: list[str],
        city: str = "Jakarta",
        multi_area: bool = True,
        radius_km: float = 5.0,
        max_per_area: int = 60,
        output_name: str = "",
        headless: bool = False,
        delay_min: float = 1.5,
        delay_max: float = 3.0,
        only_wa: bool = False,
        skip_closed: bool = True,
        min_rating: float = 0.0,
        min_reviews: int = 0,
        export_format: str = "both",
    ) -> tuple[bool, str]:
        with self._lock:
            if self.status == "setup":
                return False, "Persiapan awal masih berjalan. Tunggu sampai status menjadi 'SIAP'."
            if IS_FROZEN and not self._chromium_ready:
                self._start_frozen_setup_locked()
                return False, "Peramban sedang disiapkan otomatis — tunggu sampai status menjadi 'SIAP'."
            if self._proc is not None and self._proc.poll() is None:
                return False, "Pencarian masih berjalan. Hentikan terlebih dahulu sebelum memulai yang baru."

            self.status = "running"
            self.logs = []
            self.last_excel = ""
            self.last_csv = ""
            self.exit_code = None
            self.waiting_verification = False
            self._last_live = {}

            stamp = f"{os.getpid()}_{int(time.time() * 1000)}"
            stop_file = Path(tempfile.gettempdir()) / f"gmaps_scraper_stop_{stamp}.flag"
            live_file = Path(tempfile.gettempdir()) / f"gmaps_scraper_live_{stamp}.json"
            for f in (stop_file, live_file):
                try:
                    f.unlink(missing_ok=True)
                except Exception:
                    pass
            self._stop_file = stop_file
            self._live_json_file = live_file

            city_clean = (city or "Jakarta").strip() or "Jakarta"
            fmt_clean = export_format if export_format in ("both", "excel", "csv") else "both"
            scraper_args = [
                "-c",
                city_clean,
                "-k",
                *keywords,
                "-r",
                str(radius_km),
                "--max-per-area",
                str(max_per_area),
                "--delay-min",
                str(delay_min),
                "--delay-max",
                str(delay_max),
                "--export-format",
                fmt_clean,
                "--stop-file",
                str(stop_file),
                "--live-json",
                str(live_file),
                "--no-window",
            ]
            if multi_area:
                scraper_args.append("--multi-area")
            if headless:
                scraper_args.append("--headless")
            if only_wa:
                scraper_args.append("--only-wa")
            if skip_closed:
                scraper_args.append("--skip-closed")
            if min_rating > 0:
                scraper_args.extend(["--min-rating", str(min_rating)])
            if min_reviews > 0:
                scraper_args.extend(["--min-reviews", str(min_reviews)])
            OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
            if output_name:
                safe_stem = Path(output_name).stem
                scraper_args.extend(["-o", str(OUTPUT_DIR / f"{safe_stem}.xlsx")])

            if IS_FROZEN:
                cmd = [sys.executable, "--run-scraper", *scraper_args]
            else:
                preferred_py = self._preferred_python_path()
                runner_py = str(preferred_py) if preferred_py is not None else self._resolve_base_python()
                cmd = [runner_py, "-u", str(SCRAPER_PATH), *scraper_args]

            popen_kwargs = self._subprocess_kwargs()
            try:
                proc = subprocess.Popen(cmd, **popen_kwargs)
            except Exception as exc:
                self.status = "error"
                self.logs.append(f"[ERROR] Gagal menjalankan scraper: {exc}")
                return False, str(exc)

            self._proc = proc
            self.logs.append(f"[INFO] Memulai scraping ({city_clean}): {', '.join(keywords)}")

        thread = threading.Thread(target=self._watch_process, args=(proc, stop_file, live_file), daemon=True)
        thread.start()
        return True, "Scraper dimulai."

    def _watch_process(self, proc: subprocess.Popen[str], stop_file: Path, live_file: Path) -> None:
        assert proc.stdout is not None
        try:
            for raw_line in proc.stdout:
                self._append_log(raw_line.rstrip("\r\n"))
        finally:
            rc = proc.wait()
            with self._lock:
                self._read_live_json(live_file)
                self.exit_code = rc
                self.waiting_verification = False
                if self.status != "error":
                    self.status = "done" if rc == 0 else "error"
                self._proc = None
                self._stop_file = None
            for f in (stop_file, live_file):
                try:
                    f.unlink(missing_ok=True)
                except Exception:
                    pass

    def stop(self) -> tuple[bool, str]:
        with self._lock:
            proc = self._proc
            stop_file = self._stop_file
            if proc is None or proc.poll() is not None:
                return False, "Tidak ada proses scraping yang sedang berjalan."
            self.status = "stopping"
            self.logs.append("[INFO] Mengirim sinyal berhenti — menunggu penyimpanan hasil ke Excel...")

        if stop_file is not None:
            try:
                stop_file.write_text("stop", encoding="utf-8")
            except Exception:
                pass

        if os.name != "nt":
            try:
                proc.send_signal(signal.SIGINT)
            except Exception:
                pass

        return True, "Permintaan berhenti dikirim. Data sementara sedang disimpan ke Excel."

    def continue_after_captcha(self) -> tuple[bool, str]:
        with self._lock:
            proc = self._proc
            if proc is None or proc.poll() is not None or proc.stdin is None:
                return False, "Proses tidak sedang menunggu verifikasi."
            self.waiting_verification = False
            self.logs.append("[INFO] Melanjutkan scraping setelah verifikasi manual...")
        try:
            proc.stdin.write("\n")
            proc.stdin.flush()
            return True, "Melanjutkan proses."
        except Exception as exc:
            return False, f"Gagal mengirim sinyal lanjut: {exc}"


STATE = ScraperState()
SERVER_REF: list[ThreadingHTTPServer] = []


def _list_excel_files() -> list[dict[str, Any]]:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    candidates = [
        p for p in OUTPUT_DIR.iterdir()
        if p.is_file() and p.suffix.lower() in (".xlsx", ".csv")
    ]
    files: list[dict[str, Any]] = []
    for p in sorted(candidates, key=lambda x: x.stat().st_mtime, reverse=True):
        st = p.stat()
        size_kb = st.st_size / 1024.0
        size_label = f"{size_kb:.1f} KB" if size_kb < 1024 else f"{size_kb / 1024.0:.2f} MB"
        files.append(
            {
                "name": p.name,
                "ext": p.suffix.lower().lstrip("."),
                "size_bytes": st.st_size,
                "size_label": size_label,
                "modified": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
            }
        )
    return files


def _reveal_in_os(target: Path, reveal_file: bool = False) -> None:
    system = platform.system()
    if system == "Darwin":
        cmd = ["open", "-R", str(target)] if reveal_file else ["open", str(target)]
        subprocess.Popen(cmd)
    elif system == "Windows":
        if reveal_file:
            subprocess.Popen(["explorer", f"/select,{target}"])
        else:
            subprocess.Popen(["explorer", str(target)])
    else:
        subprocess.Popen(["xdg-open", str(target.parent if reveal_file else target)])


def _is_existing_instance_alive(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status", timeout=0.6) as resp:
            if resp.status == 200:
                payload = json.loads(resp.read().decode("utf-8"))
                return payload.get("app") == APP_ID
    except Exception:
        return False
    return False


class AppHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send_bytes(self, raw: bytes, content_type: str, status: int = HTTPStatus.OK) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _send_json(self, payload: dict[str, Any], status: int = HTTPStatus.OK) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(raw, "application/json; charset=utf-8", status=status)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:
            return {}

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        static_map = {
            "/": ("index.html", "text/html; charset=utf-8"),
            "/index.html": ("index.html", "text/html; charset=utf-8"),
            "/styles.css": ("styles.css", "text/css; charset=utf-8"),
            "/app.js": ("app.js", "application/javascript; charset=utf-8"),
        }
        if path in static_map:
            fname, mime = static_map[path]
            fpath = WEB_DIR / fname
            if not fpath.is_file():
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            self._send_bytes(fpath.read_bytes(), mime)
            return

        if path == "/api/cities":
            self._send_json({"cities": list_indonesia_cities()})
            return

        if path == "/api/files":
            self._send_json({"files": _list_excel_files()})
            return

        if path == "/api/status":
            self._send_json(STATE.snapshot())
            return

        if path == "/api/download":
            qs = parse_qs(parsed.query)
            requested = (qs.get("file") or [""])[0].strip()
            fmt = (qs.get("format") or [""])[0].strip().lower()
            if requested:
                out_path = OUTPUT_DIR / Path(requested).name
            else:
                snap = STATE.snapshot()
                if fmt == "csv":
                    out_path = Path(snap["last_csv"]) if snap["last_csv"] else None
                else:
                    raw_path = snap["last_excel"] or snap["last_csv"]
                    out_path = Path(raw_path) if raw_path else None
            if not out_path or not out_path.is_file() or out_path.suffix.lower() not in (".xlsx", ".csv"):
                self.send_error(HTTPStatus.NOT_FOUND, "Berkas hasil belum tersedia.")
                return
            data = out_path.read_bytes()
            mime = (
                "text/csv; charset=utf-8"
                if out_path.suffix.lower() == ".csv"
                else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            )
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Disposition", f'attachment; filename="{out_path.name}"')
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        body = self._read_json()

        if path == "/api/start":
            keywords = [str(k).strip() for k in (body.get("keywords") or []) if str(k).strip()]
            if not keywords:
                self._send_json({"ok": False, "message": "Kata kunci tidak boleh kosong."}, HTTPStatus.BAD_REQUEST)
                return
            ok, msg = STATE.start(
                keywords=keywords,
                city=str(body.get("city", "Jakarta") or "Jakarta").strip(),
                multi_area=bool(body.get("multi_area", True)),
                radius_km=float(body.get("radius_km", 5.0)),
                max_per_area=int(body.get("max_per_area", 60)),
                output_name=str(body.get("output_name", "") or "").strip(),
                headless=bool(body.get("headless", False)),
                delay_min=float(body.get("delay_min", 1.5)),
                delay_max=float(body.get("delay_max", 3.0)),
                only_wa=bool(body.get("only_wa", False)),
                skip_closed=bool(body.get("skip_closed", True)),
                min_rating=float(body.get("min_rating", 0.0) or 0.0),
                min_reviews=int(body.get("min_reviews", 0) or 0),
                export_format=str(body.get("export_format", "both") or "both").strip().lower(),
            )
            self._send_json({"ok": ok, "message": msg})
            return

        if path == "/api/stop":
            ok, msg = STATE.stop()
            self._send_json({"ok": ok, "message": msg})
            return

        if path == "/api/continue":
            ok, msg = STATE.continue_after_captcha()
            self._send_json({"ok": ok, "message": msg})
            return

        if path == "/api/open-folder":
            try:
                OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
                _reveal_in_os(OUTPUT_DIR, reveal_file=False)
                self._send_json({"ok": True})
            except Exception as exc:
                self._send_json({"ok": False, "message": str(exc)})
            return

        if path == "/api/reveal-excel":
            snap = STATE.snapshot()
            raw_path = snap["last_excel"] or snap["last_csv"]
            target_path = Path(raw_path) if raw_path else None
            if not target_path or not target_path.is_file():
                self._send_json({"ok": False, "message": "Berkas hasil belum ditemukan."})
                return
            try:
                _reveal_in_os(target_path, reveal_file=True)
                self._send_json({"ok": True})
            except Exception as exc:
                self._send_json({"ok": False, "message": str(exc)})
            return

        if path == "/api/reveal-file":
            fname = str(body.get("filename", "") or "").strip()
            target = OUTPUT_DIR / Path(fname).name if fname else None
            if not target or not target.is_file():
                self._send_json({"ok": False, "message": "File tidak ditemukan."})
                return
            try:
                _reveal_in_os(target, reveal_file=True)
                self._send_json({"ok": True})
            except Exception as exc:
                self._send_json({"ok": False, "message": str(exc)})
            return

        if path == "/api/shutdown":
            STATE.stop()
            self._send_json({"ok": True})
            if SERVER_REF:
                threading.Thread(target=SERVER_REF[0].shutdown, daemon=True).start()
            return

        self.send_error(HTTPStatus.NOT_FOUND)


def create_server(preferred_port: int = 8765) -> ThreadingHTTPServer:
    try:
        return ThreadingHTTPServer(("127.0.0.1", preferred_port), AppHandler)
    except OSError:
        return ThreadingHTTPServer(("127.0.0.1", 0), AppHandler)


def main() -> None:
    _ensure_stdio_for_windowless()

    preferred_port = 8765
    if _is_existing_instance_alive(preferred_port):
        webbrowser.open(f"http://127.0.0.1:{preferred_port}")
        return

    server = create_server(preferred_port)
    SERVER_REF.clear()
    SERVER_REF.append(server)
    port = server.server_address[1]
    url = f"http://127.0.0.1:{port}"

    STATE.ensure_ready_async()

    print("=== GMaps Scraper Indonesia (Web Lokal) ===")
    print(f"Membuka tampilan di browser: {url}\n")

    threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
