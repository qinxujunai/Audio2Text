"""Large files over several Range connections, with a plain fallback."""

from __future__ import annotations

import tempfile
import threading
import unittest
from pathlib import Path

import httpx

from app.platforms import ranged

BODY = bytes(range(256)) * 400  # 102,400 bytes


def _server(*, ranges: bool = True, fail_first: set[int] | None = None):
    calls: list[str] = []
    failures = set(fail_first or ())
    lock = threading.Lock()

    def handler(request: httpx.Request) -> httpx.Response:
        header = request.headers.get("range")
        with lock:
            calls.append(header or "")
        if not ranges or not header:
            return httpx.Response(200, content=BODY)
        start, end = (int(x) for x in header.removeprefix("bytes=").split("-"))
        with lock:
            if start in failures:
                failures.discard(start)
                return httpx.Response(500)
        return httpx.Response(
            206,
            content=BODY[start : end + 1],
            headers={"content-range": f"bytes {start}-{end}/{len(BODY)}"},
        )

    factory = lambda: httpx.Client(transport=httpx.MockTransport(handler))  # noqa: E731
    return factory, calls


class RangedDownloadTestCase(unittest.TestCase):
    def test_split_covers_every_byte_once(self) -> None:
        self.assertEqual(ranged.split(10, 3), [(0, 3), (4, 7), (8, 9)])
        self.assertEqual(ranged.split(8, 4), [(0, 1), (2, 3), (4, 5), (6, 7)])

    def test_parts_are_fetched_in_parallel_and_assembled_in_order(self) -> None:
        factory, calls = _server()
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "video.m4s"
            done = ranged.download_in_parts(factory, "https://cdn.example/v", target, parts=4, min_part_bytes=1024)
            self.assertEqual(done, target)
            self.assertEqual(target.read_bytes(), BODY)
            self.assertEqual(sorted(Path(tmp).iterdir()), [target], "part files are cleaned up")
        self.assertEqual(calls[0], "bytes=0-0")
        self.assertEqual(len(calls), 5)

    def test_a_failed_part_is_retried(self) -> None:
        factory, calls = _server(fail_first={25600})
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "video.m4s"
            ranged.download_in_parts(factory, "https://cdn.example/v", target, parts=4, min_part_bytes=1024)
            self.assertEqual(target.read_bytes(), BODY)
        self.assertEqual(calls.count("bytes=25600-51199"), 2)

    def test_no_range_support_or_small_file_means_fall_back(self) -> None:
        factory, _ = _server(ranges=False)
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "video.m4s"
            self.assertIsNone(ranged.download_in_parts(factory, "https://cdn.example/v", target, min_part_bytes=1024))
            factory, _ = _server()
            self.assertIsNone(ranged.download_in_parts(factory, "https://cdn.example/v", target, min_part_bytes=len(BODY)))
            self.assertFalse(target.exists())


class BoundedAudioTest(unittest.TestCase):
    def run_download(self, handler, expect_error=False):
        with tempfile.TemporaryDirectory() as tmp, httpx.Client(transport=httpx.MockTransport(handler)) as client:
            dest = Path(tmp) / "track.m4s"
            dest.write_bytes(b"previous")
            if expect_error:
                with self.assertRaises(httpx.HTTPError):
                    ranged.download_audio(client, "https://cdn.example/a", dest, block=4)
                self.assertEqual(dest.read_bytes(), b"previous")
            else:
                self.assertEqual(dest, ranged.download_audio(client, "https://cdn.example/a", dest, block=4))
                self.assertEqual(dest.read_bytes(), b"abcdefghij")
            self.assertEqual(list(Path(tmp).iterdir()), [dest])

    def test_short_block_retried_without_fetching_the_first_again(self):
        calls = []
        def serve(req):
            key = req.headers["range"]
            calls.append(key)
            start, end = map(int, key[6:].split("-"))
            end = min(9, end)
            data = b"abcdefghij"[start:end+1]
            if start:
                self.assertEqual(req.headers.get("if-range"), '"v1"')
            if len(calls) == 2:
                data = data[:1]
            return httpx.Response(206, content=data, headers={"content-range":f"bytes {start}-{end}/10","etag":'"v1"'})
        self.run_download(serve)
        self.assertEqual(calls, ["bytes=0-3","bytes=4-7","bytes=4-7","bytes=8-9"])

    def test_single_full_body_or_range_rejected(self):
        for first in [200, 400, 416]:
            calls = []
            def serve(req):
                calls.append(req.headers.get("range"))
                if len(calls) == 1 and first != 200:
                    return httpx.Response(first)
                return httpx.Response(200, content=b"abcdefghij")
            self.run_download(serve)
            self.assertEqual(calls, ["bytes=0-3"] if first == 200 else ["bytes=0-3", None])

    def test_full_response_midway_replaces_partial_body(self):
        def serve(req):
            if req.headers.get("range") == "bytes=0-3":
                return httpx.Response(206, content=b"xxxx", headers={"content-range":"bytes 0-3/10"})
            return httpx.Response(200, content=b"abcdefghij")
        self.run_download(serve)

    def test_wrong_range_total_or_etag_never_replaces_a_previous_track(self):
        for span, tag in [("3-6/10","one"),("4-7/12","one"),("4-7/10","two"),("0-3/*","one")]:
            def serve(req):
                if req.headers.get("range") == "bytes=0-3":
                    return httpx.Response(206, content=b"abcd", headers={"content-range":"bytes 0-3/10","etag":'"one"'})
                return httpx.Response(206, content=b"efgh", headers={"content-range":"bytes "+span,"etag":f'"{tag}"'})
            self.run_download(serve, True)

    def test_overlong_or_short_whole_body_is_rejected(self):
        self.run_download(lambda req: httpx.Response(200, content=b"abc", headers={"content-length":"12"}), True)
        self.run_download(lambda req: httpx.Response(206, content=b"abcde", headers={"content-range":"bytes 0-3/10"}), True)


if __name__ == "__main__":
    unittest.main()
