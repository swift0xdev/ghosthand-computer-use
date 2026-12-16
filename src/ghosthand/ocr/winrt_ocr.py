"""Native offline Windows.Media.Ocr engine with optional in-process WinRT projection & zero-temp-file fallback."""

from __future__ import annotations

import asyncio
import base64
import importlib.util
import io
import json
import re
import subprocess
import threading
import time
from typing import Any

from PIL import Image

from ghosthand.errors import OCRError
from ghosthand.types import OCRLine, OCRResult, OCRWord, Rect
from ghosthand.win32.dpi import physical_to_normalized_rect

_BCP47_RE = re.compile(r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$")

_PS_WORKER_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.InMemoryRandomAccessStream, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.DataWriter, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Foundation, ContentType=WindowsRuntime]

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

function Await-WinRT($AsyncOp, $ResultType) {
    $netTask = $asTaskGeneric.MakeGenericMethod($ResultType).Invoke($null, @($AsyncOp))
    $netTask.Wait(-1) | Out-Null
    return $netTask.Result
}

$avail = @([Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages | ForEach-Object { $_.LanguageTag })
$engineCache = @{}
Write-Output (@{ ready = $true; languages = $avail } | ConvertTo-Json -Compress)

while ($true) {
    $line = [Console]::In.ReadLine()
    if ($null -eq $line) { break }
    $line = $line.Trim()
    if (-not $line) { continue }
    try {
        $req = $line | ConvertFrom-Json
        if ($req.cmd -eq 'quit') { break }
        $pngB64 = [string]$req.png_b64
        $langTag = [string]$req.language

        if ($avail.Count -eq 0) {
            Write-Output (@{ available = $false; language = ''; text = ''; lines = @(); note = 'No Windows OCR language packs installed.' } | ConvertTo-Json -Compress)
            continue
        }

        $cacheKey = if ($langTag -and ($avail -contains $langTag)) { $langTag } else { '__default__' }
        $engine = $engineCache[$cacheKey]
        if ($null -eq $engine) {
            if ($langTag -and ($avail -contains $langTag)) {
                $langObj = [Windows.Globalization.Language]::new($langTag)
                $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($langObj)
            }
            if ($null -eq $engine) {
                $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
            }
            if ($null -eq $engine) {
                $langObj = [Windows.Globalization.Language]::new($avail[0])
                $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($langObj)
            }
            if ($null -ne $engine) {
                $engineCache[$cacheKey] = $engine
            }
        }

        $bytes = [Convert]::FromBase64String($pngB64)
        $memStream = [Windows.Storage.Streams.InMemoryRandomAccessStream]::new()
        try {
            $writer = [Windows.Storage.Streams.DataWriter]::new($memStream.GetOutputStreamAt(0))
            $writer.WriteBytes($bytes)
            $storeOp = $writer.StoreAsync()
            $null = Await-WinRT $storeOp ([UInt32])
            $writer.DetachStream() | Out-Null
            $writer.Dispose()
            $memStream.Seek(0)

            $decoder = Await-WinRT ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($memStream)) ([Windows.Graphics.Imaging.BitmapDecoder])
            $swBitmap = Await-WinRT ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
            try {
                $ocrRes = Await-WinRT ($engine.RecognizeAsync($swBitmap)) ([Windows.Media.Ocr.OcrResult])
            } finally {
                $swBitmap.Dispose()
            }
        } finally {
            $memStream.Dispose()
        }

        $outLines = @()
        foreach ($ol in $ocrRes.Lines) {
            $words = @()
            $minX = [int]::MaxValue; $minY = [int]::MaxValue; $maxX = 0; $maxY = 0
            foreach ($w in $ol.Words) {
                $r = $w.BoundingRect
                $l = [int][Math]::Floor($r.X)
                $t = [int][Math]::Floor($r.Y)
                $ri = [int][Math]::Ceiling($r.X + $r.Width)
                $bo = [int][Math]::Ceiling($r.Y + $r.Height)
                if ($l -lt $minX) { $minX = $l }
                if ($t -lt $minY) { $minY = $t }
                if ($ri -gt $maxX) { $maxX = $ri }
                if ($bo -gt $maxY) { $maxY = $bo }
                $words += @{ text = $w.Text; left = $l; top = $t; right = $ri; bottom = $bo }
            }
            if ($words.Count -eq 0) { continue }
            $outLines += @{ text = $ol.Text; left = $minX; top = $minY; right = $maxX; bottom = $maxY; words = $words }
        }

        $payload = @{
            available = $true
            language = $engine.RecognizerLanguage.LanguageTag
            text = $ocrRes.Text
            lines = $outLines
        }
        Write-Output ($payload | ConvertTo-Json -Depth 6 -Compress)
    } catch {
        Write-Output (@{ available = $false; language = ''; text = ''; lines = @(); note = $_.Exception.Message } | ConvertTo-Json -Compress)
    }
}
"""


def _spec_exists(module_name: str) -> bool:
    try:
        return importlib.util.find_spec(module_name) is not None
    except (ModuleNotFoundError, ValueError):
        return False


def _has_inprocess_winrt() -> bool:
    required = (
        "winrt.windows.media.ocr",
        "winrt.windows.graphics.imaging",
        "winrt.windows.storage.streams",
        "winrt.windows.globalization",
    )
    return all(_spec_exists(mod) for mod in required)


class _InProcessWinRTOCR:
    """Zero-subprocess WinRT Windows.Media.Ocr projection when `[ocr]` extra is installed."""

    def __init__(self) -> None:
        from winrt.windows.globalization import Language
        from winrt.windows.graphics.imaging import BitmapDecoder
        from winrt.windows.media.ocr import OcrEngine
        from winrt.windows.storage.streams import DataWriter, InMemoryRandomAccessStream

        self._Language = Language
        self._BitmapDecoder = BitmapDecoder
        self._OcrEngine = OcrEngine
        self._DataWriter = DataWriter
        self._InMemoryRandomAccessStream = InMemoryRandomAccessStream
        self._engine_cache: dict[str, Any] = {}
        self._languages = [str(lang.language_tag) for lang in OcrEngine.available_recognizer_languages]

    def available_languages(self) -> list[str]:
        return list(self._languages)

    def _get_engine(self, lang_tag: str) -> Any:
        key = lang_tag if (lang_tag and lang_tag in self._languages) else "__default__"
        cached = self._engine_cache.get(key)
        if cached is not None:
            return cached
        engine = None
        if lang_tag and lang_tag in self._languages:
            engine = self._OcrEngine.try_create_from_language(self._Language(lang_tag))
        if engine is None:
            engine = self._OcrEngine.try_create_from_user_profile_languages()
        if engine is None and self._languages:
            engine = self._OcrEngine.try_create_from_language(self._Language(self._languages[0]))
        if engine is not None:
            self._engine_cache[key] = engine
        return engine

    def recognize_png_bytes(self, png_bytes: bytes, lang_tag: str) -> dict[str, Any]:
        if not self._languages:
            return {
                "available": False,
                "language": "",
                "text": "",
                "lines": [],
                "note": "No Windows OCR language packs installed.",
            }
        engine = self._get_engine(lang_tag)
        if engine is None:
            return {
                "available": False,
                "language": "",
                "text": "",
                "lines": [],
                "note": "Failed to create WinRT OcrEngine.",
            }

        async def _run() -> dict[str, Any]:
            stream = self._InMemoryRandomAccessStream()
            writer = self._DataWriter(stream.get_output_stream_at(0))
            writer.write_bytes(png_bytes)
            await writer.store_async()
            writer.detach_stream()
            stream.seek(0)
            decoder = await self._BitmapDecoder.create_async(stream)
            sw_bitmap = await decoder.get_software_bitmap_async()
            ocr_res = await engine.recognize_async(sw_bitmap)
            out_lines: list[dict[str, Any]] = []
            for ol in ocr_res.lines:
                words: list[dict[str, Any]] = []
                min_x, min_y, max_x, max_y = 10**9, 10**9, 0, 0
                for w in ol.words:
                    r = w.bounding_rect
                    left = int(r.x)
                    top = int(r.y)
                    right = int(r.x + r.width + 0.9999)
                    bottom = int(r.y + r.height + 0.9999)
                    min_x = min(min_x, left)
                    min_y = min(min_y, top)
                    max_x = max(max_x, right)
                    max_y = max(max_y, bottom)
                    words.append({"text": str(w.text), "left": left, "top": top, "right": right, "bottom": bottom})
                if words:
                    out_lines.append(
                        {
                            "text": str(ol.text),
                            "left": min_x,
                            "top": min_y,
                            "right": max_x,
                            "bottom": max_y,
                            "words": words,
                        }
                    )
            return {
                "available": True,
                "language": str(engine.recognizer_language.language_tag),
                "text": str(ocr_res.text),
                "lines": out_lines,
            }

        return asyncio.run(_run())


class WinRTOCREngine:
    """Thread-safe offline Windows.Media.Ocr engine (in-process WinRT when installed, zero-temp-file PS fallback)."""

    def __init__(self, *, prefer_inprocess: bool = True) -> None:
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._languages: list[str] = []
        self._inproc: _InProcessWinRTOCR | None = None
        if prefer_inprocess and _has_inprocess_winrt():
            try:
                self._inproc = _InProcessWinRTOCR()
                self._languages = self._inproc.available_languages()
            except Exception:
                self._inproc = None

    @property
    def backend_name(self) -> str:
        return "inprocess_winrt" if self._inproc is not None else "powershell_winrt_memstream"

    def warm_async(self) -> None:
        """Optionally pre-warm the persistent OCR worker on a background daemon thread."""
        if self._inproc is not None:
            return

        def _warm() -> None:
            try:
                with self._lock:
                    self._ensure_worker()
            except Exception:
                pass

        threading.Thread(target=_warm, name="ghosthand-ocr-warmup", daemon=True).start()

    def available_languages(self) -> list[str]:
        with self._lock:
            if self._inproc is not None:
                return self._inproc.available_languages()
            self._ensure_worker()
            return list(self._languages)

    def recognize(
        self,
        image: Image.Image,
        *,
        origin: tuple[int, int] = (0, 0),
        reference_bounds: Rect | None = None,
        language: str | None = None,
    ) -> OCRResult:
        t0 = time.perf_counter()
        safe_lang = (language or "").strip()
        if safe_lang and not _BCP47_RE.fullmatch(safe_lang):
            raise OCRError(
                f"Invalid BCP-47 OCR language tag '{language}'",
                hint="Use standard language tags such as 'en-US', 'fr-FR', or 'ar-SA'.",
            )
        ref = reference_bounds or Rect(
            left=origin[0],
            top=origin[1],
            right=origin[0] + image.width,
            bottom=origin[1] + image.height,
        )

        # Encode to in-memory PNG bytes — zero temporary files on disk
        buf = io.BytesIO()
        image.save(buf, format="PNG")
        png_bytes = buf.getvalue()

        if self._inproc is not None:
            with self._lock:
                data = self._inproc.recognize_png_bytes(png_bytes, safe_lang)
        else:
            png_b64 = base64.b64encode(png_bytes).decode("ascii")
            req = json.dumps({"cmd": "ocr", "png_b64": png_b64, "language": safe_lang})
            with self._lock:
                self._ensure_worker()
                assert self._proc is not None and self._proc.stdin and self._proc.stdout
                self._proc.stdin.write(req + "\n")
                self._proc.stdin.flush()
                raw_line = self._proc.stdout.readline()
                if not raw_line:
                    self._restart_worker()
                    assert self._proc is not None and self._proc.stdin and self._proc.stdout
                    self._proc.stdin.write(req + "\n")
                    self._proc.stdin.flush()
                    raw_line = self._proc.stdout.readline()
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            if not raw_line:
                return OCRResult(
                    language=safe_lang,
                    text="",
                    elapsed_ms=elapsed_ms,
                    available=False,
                    note="WinRT OCR worker returned empty response.",
                )
            data = json.loads(raw_line)

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        ox, oy = origin
        lines: list[OCRLine] = []
        for raw_l in data.get("lines") or []:
            words: list[OCRWord] = []
            for raw_w in raw_l.get("words") or []:
                wb = Rect(
                    left=ox + int(raw_w["left"]),
                    top=oy + int(raw_w["top"]),
                    right=ox + int(raw_w["right"]),
                    bottom=oy + int(raw_w["bottom"]),
                )
                words.append(
                    OCRWord(
                        text=str(raw_w["text"]),
                        bounds=wb,
                        normalized_bounds=physical_to_normalized_rect(wb, ref),
                    )
                )
            lb = Rect(
                left=ox + int(raw_l["left"]),
                top=oy + int(raw_l["top"]),
                right=ox + int(raw_l["right"]),
                bottom=oy + int(raw_l["bottom"]),
            )
            lines.append(
                OCRLine(
                    text=str(raw_l["text"]),
                    bounds=lb,
                    normalized_bounds=physical_to_normalized_rect(lb, ref),
                    words=tuple(words),
                )
            )

        return OCRResult(
            language=str(data.get("language") or ""),
            text=str(data.get("text") or ""),
            lines=tuple(lines),
            elapsed_ms=elapsed_ms,
            available=bool(data.get("available", False)),
            note=data.get("note"),
        )

    def _shutdown_proc(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        try:
            if proc.stdin and not proc.stdin.closed:
                proc.stdin.write(json.dumps({"cmd": "quit"}) + "\n")
                proc.stdin.flush()
                proc.stdin.close()
        except Exception:
            pass
        try:
            proc.wait(timeout=1.2)
        except Exception:
            try:
                proc.terminate()
                proc.wait(timeout=0.8)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        for pipe in (proc.stdin, proc.stdout, proc.stderr):
            if pipe is not None:
                try:
                    pipe.close()
                except Exception:
                    pass

    def close(self) -> None:
        with self._lock:
            self._shutdown_proc()

    def _restart_worker(self) -> None:
        self._shutdown_proc()
        self._ensure_worker()

    def _ensure_worker(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            return
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self._proc = subprocess.Popen(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-Command",
                _PS_WORKER_SCRIPT,
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=creationflags,
        )
        assert self._proc.stdout is not None
        ready_line = self._proc.stdout.readline()
        if ready_line:
            info = json.loads(ready_line)
            self._languages = [str(x) for x in (info.get("languages") or [])]
