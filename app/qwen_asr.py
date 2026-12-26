"""Opt-in, resumable Qwen3-ASR runtime for the local desktop, never part of startup."""
from __future__ import annotations

import hashlib
import shutil
import threading
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from scripts.config import MODELS_DIR

REVISION = "68818b2313fe77bd06f6a7c5068ff3ef59d02b8a"
BASE = "https://huggingface.co/csukuangfj2/sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25/resolve/" + REVISION + "/"
MODEL_DIR = MODELS_DIR / "qwen3-asr" / ("0.6b-int8-" + REVISION[:8])
# Only these six data files are downloaded. No remote code or archive extraction.
FILES = {
    "tokenizer/tokenizer_config.json": (12487, "4942d005604266809309cabc9f4e9cb89ce855d59b14681fdc0e1cc62ea26c4c"),
    "tokenizer/merges.txt": (1671853, "8831e4f1a044471340f7c0a83d7bd71306a5b867e95fd870f74d0c5308a904d5"),
    "tokenizer/vocab.json": (2776833, "ca10d7e9fb3ed18575dd1e277a2579c16d108e32f27439684afa0e10b1440910"),
    "conv_frontend.onnx": (44148281, "d22dc4423e0940e49884e903d2ea2f7e5567c14fc1aed97e4e26d6b8f208ef9e"),
    "encoder.int8.onnx": (182491662, "60748d3e6744a57c9c91e1b17424a6c2990567e8adceb0783940c03ed98fa9d9"),
    "decoder.int8.onnx": (755914231, "4f6885be5959ae26af3089d38ee7972c5fafbeeb1cf8d5e76eab6d8b61ca5771"),
}


def _guard(request: httpx.Request):
    parsed = urlsplit(str(request.url))
    host = parsed.hostname or ""
    if (parsed.scheme != "https" or parsed.username or parsed.password or parsed.port not in (None, 443)
            or not (host == "huggingface.co" or host.endswith((".huggingface.co", ".hf.co")))):
        raise ValueError("unexpected download location")


def _digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


@lru_cache(maxsize=32)
def _display_digest(path: Path, identity: tuple) -> str:
    # Metadata is useful for frequent status polls, never proof of file contents.
    return _digest(path)


def _valid(path: Path, size: int, digest: str, *, display_only: bool = False) -> bool:
    try:
        stat = path.stat()
        if path.is_symlink() or not path.is_file() or stat.st_size != size:
            return False
        if display_only:
            stamp = (stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
            return _display_digest(path, stamp) == digest
        # Windows Python 3.11 ctime is creation time. A same-length rewrite
        # can retain every timestamp, including mtime on coarse filesystems.
        valid = _digest(path) == digest
        if not valid:
            _display_digest.cache_clear()
        return valid
    except OSError:
        return False


def installed(directory: Path) -> bool:
    """Always read the bytes before installing, selecting or loading weights."""
    return all(_valid(directory / name, size, digest) for name, (size, digest) in FILES.items())


def available_for_display(directory: Path) -> bool:
    """Only for status endpoints. A positive hint never authorizes a model load."""
    return all(_valid(directory / name, size, digest, display_only=True)
               for name, (size, digest) in FILES.items())


class ModelDownload:
    def __init__(self, root: Path):
        self.root = root
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.state = "idle"
        self.done = 0
        self.total = sum(size for size, _ in FILES.values())

    def status(self):
        with self.lock:
            state = self.state
            if state in {"idle", "ready"}:
                state = "ready" if available_for_display(self.root) else "idle"
            return {"state": state, "bytes": self.total if state == "ready" else self.done,
                    "total": self.total}

    def start(self):
        with self.lock:
            if self.state != "downloading" and installed(self.root):
                self.state = "ready"
            elif self.state != "downloading":
                self.stop.clear()
                self.state, self.done = "downloading", 0
                threading.Thread(target=self._run, name="qwen-asr-download", daemon=True).start()
            return self.status()

    def cancel(self):
        self.stop.set()
        return self.status()

    def _run(self):
        state = "error"
        try:
            with httpx.Client(timeout=30, follow_redirects=True, max_redirects=5,
                              event_hooks={"request": [_guard]}) as client:
                self.install(client)
            if installed(self.root):
                state = "ready"
        except InterruptedError:
            state = "paused"
        except (OSError, ValueError, httpx.HTTPError):
            # Never expose a signed CDN URL or any system proxy details in the local API.
            state = "paused" if self.stop.is_set() else "error"
        finally:
            with self.lock:
                self.state = state

    def install(self, client: httpx.Client):
        self.root.mkdir(parents=True, exist_ok=True)
        done = 0
        for name, (size, digest) in FILES.items():
            if self.stop.is_set():
                raise InterruptedError
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            part = target.with_name(target.name + ".part")
            if (not target.resolve().is_relative_to(self.root.resolve()) or target.is_symlink()
                    or part.is_symlink() or (part.exists() and part.stat().st_nlink != 1)):
                raise ValueError("invalid managed file")
            if not _valid(target, size, digest):
                offset = part.stat().st_size if part.is_file() else 0
                if offset >= size and not _valid(part, size, digest):
                    part.unlink()
                    offset = 0
                if shutil.disk_usage(self.root).free < size - offset + (32 << 20):
                    raise OSError("insufficient disk space")
                if offset < size:
                    self._fetch(client, name, part, offset, size, done)
                if not _valid(part, size, digest):
                    part.unlink(missing_ok=True)
                    raise ValueError("model checksum failed")
                part.replace(target)
                _display_digest.cache_clear()
            done += size
            self.done = done

    def _fetch(self, client, name, part, offset, size, done):
        headers = {"Accept-Encoding": "identity"}
        if offset:
            headers["Range"] = f"bytes={offset}-{size - 1}"
        with client.stream("GET", BASE + name, headers=headers) as response:
            response.raise_for_status()
            if response.status_code == 200:
                offset = 0
            elif response.status_code != 206 or response.headers.get("content-range") != f"bytes {offset}-{size-1}/{size}":
                raise ValueError("unexpected range")
            if response.headers.get("content-encoding", "identity") != "identity":
                raise ValueError("unexpected encoding")
            with part.open("ab" if offset else "wb") as out:
                for chunk in response.iter_bytes(256 << 10):
                    if self.stop.is_set():
                        raise InterruptedError
                    if offset + len(chunk) > size:
                        raise ValueError("unexpected model size")
                    out.write(chunk)
                    offset += len(chunk)
                    self.done = done + offset
                if offset != size:
                    raise httpx.ReadError("download incomplete")


download = ModelDownload(MODEL_DIR)
