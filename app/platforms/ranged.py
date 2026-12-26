"""Download one large file over several HTTP Range connections.

CDNs such as Bilibili's throttle each connection, so a long video's picture stream (hundreds of
MB) arrives far sooner over a few parallel ranges. This is the technique of maintained
downloaders (Bili23-Downloader's multi-thread mode, aria2c's ``-x``), done with the httpx client
the app already uses instead of an extra binary.

``download_in_parts`` returns None when the server does not offer ranges or the file is small,
so the caller can fall back to one plain request.
"""

from __future__ import annotations

import re
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

import httpx

MIN_PART_BYTES = 8 * 1024 * 1024
ATTEMPTS_PER_PART = 3

ClientFactory = Callable[[], httpx.Client]


def _range(response: httpx.Response, start: int, end: int, total: int | None) -> int:
    match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", response.headers.get("content-range", ""), re.I)
    if response.status_code != 206 or not match or response.headers.get("content-encoding", "identity") != "identity":
        raise httpx.HTTPError("missing range or encoded response")
    left, right, count = map(int, match.groups())
    if left != start or right != min(end, count - 1) or right < left or (total is not None and count != total):
        raise httpx.HTTPError("unexpected byte range or representation size")
    return count


def download_audio(client: httpx.Client, url: str, target: Path, *, block: int = 10 << 20) -> Path:
    """Bound both ends of each DASH audio request. Retry the interrupted block only."""
    if block <= 0:
        raise ValueError("block must be positive")
    temporary = tempfile.NamedTemporaryFile(dir=target.parent, suffix=".part", delete=False)
    staged = Path(temporary.name)
    try:
        with temporary as out:
            start, total, validator = 0, None, None
            failures = 0
            plain = False
            while total is None or start < total:
                end = min(start + block, total or block) - 1
                headers = {"Accept-Encoding": "identity"}
                if not plain:
                    headers["Range"] = f"bytes={start}-{end}"
                    if validator:
                        headers["If-Range"] = validator
                try:
                    with client.stream("GET", url, headers=headers) as response:
                        if response.status_code in (400, 416) and not plain and start == 0:
                            plain = True
                            continue
                        response.raise_for_status()
                        if response.status_code == 200:
                            # A server ignoring Range or replacing the resource supplies the whole file.
                            if "content-range" in response.headers or response.headers.get("content-encoding", "identity") != "identity":
                                raise httpx.HTTPError("invalid full response")
                            size = response.headers.get("content-length")
                            if size is not None and not size.isdecimal():
                                raise httpx.HTTPError("invalid content length")
                            start, total, validator = 0, None, None
                            expected = int(size) if size else None
                        else:
                            if plain:
                                raise httpx.HTTPError("unexpected partial response")
                            total = _range(response, start, end, total)
                            tag = response.headers.get("etag", "")
                            current = tag if tag.startswith('"') else response.headers.get("last-modified")
                            if start and validator and current != validator:
                                raise httpx.HTTPError("resource changed")
                            validator = current
                            expected = min(end + 1, total) - start
                        out.seek(start)
                        out.truncate()
                        received = 0
                        for chunk in response.iter_bytes():
                            received += len(chunk)
                            if expected is not None and received > expected:
                                raise httpx.HTTPError("oversized block")
                            out.write(chunk)
                        if not received or (expected is not None and received != expected):
                            raise httpx.HTTPError("short block")
                        start += received
                        if response.status_code == 200:
                            total = received
                except httpx.HTTPError as exc:
                    failures += 1
                    if failures >= ATTEMPTS_PER_PART or (isinstance(exc, httpx.HTTPStatusError)
                            and exc.response.status_code < 500 and exc.response.status_code != 429):
                        raise
        if staged.stat().st_size != total:
            raise httpx.HTTPError("incomplete audio")
        staged.replace(target)
        return target
    finally:
        staged.unlink(missing_ok=True)


def probe_size(client_factory: ClientFactory, url: str) -> int | None:
    """Total size when the server answers a one-byte Range request with 206, else None."""
    with client_factory() as client:
        with client.stream("GET", url, headers={"Accept-Encoding": "identity", "Range": "bytes=0-0"}) as response:
            if response.status_code != 206:
                return None
            return _range(response, 0, 0, None)


def split(total: int, parts: int) -> list[tuple[int, int]]:
    """Inclusive byte ranges covering 0..total-1."""
    step = -(-total // parts)
    return [(start, min(start + step, total) - 1) for start in range(0, total, step)]


def _fetch_part(client_factory: ClientFactory, url: str, start: int, end: int, path: Path, total: int) -> None:
    expected = end - start + 1
    last_error: Exception | None = None
    for _ in range(ATTEMPTS_PER_PART):
        try:
            with client_factory() as client:
                with client.stream("GET", url, headers={"Accept-Encoding": "identity", "Range": f"bytes={start}-{end}"}) as response:
                    _range(response, start, end, total)
                    with open(path, "wb") as handle:
                        for chunk in response.iter_bytes():
                            handle.write(chunk)
            if path.stat().st_size == expected:
                return
            last_error = httpx.HTTPError(f"short part: {path.stat().st_size} of {expected} bytes")
        except httpx.HTTPError as exc:
            last_error = exc
    raise last_error or httpx.HTTPError("part failed")


def download_in_parts(
    client_factory: ClientFactory,
    url: str,
    target: Path,
    *,
    parts: int = 4,
    min_part_bytes: int = MIN_PART_BYTES,
) -> Path | None:
    total = probe_size(client_factory, url)
    if not total or total < 2 * min_part_bytes:
        return None
    ranges = split(total, max(1, min(parts, total // min_part_bytes)))
    part_paths = [target.with_name(f"{target.name}.part{index}") for index in range(len(ranges))]
    try:
        with ThreadPoolExecutor(max_workers=len(ranges)) as pool:
            futures = [
                pool.submit(_fetch_part, client_factory, url, start, end, path, total)
                for (start, end), path in zip(ranges, part_paths)
            ]
            for future in futures:
                future.result()
        with open(target, "wb") as out:
            for path in part_paths:
                with open(path, "rb") as handle:
                    while chunk := handle.read(1024 * 1024):
                        out.write(chunk)
        if target.stat().st_size != total:
            target.unlink(missing_ok=True)
            raise httpx.HTTPError(f"assembled {target.stat().st_size if target.exists() else 0} of {total} bytes")
        return target
    finally:
        for path in part_paths:
            path.unlink(missing_ok=True)
