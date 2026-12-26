"""Offline reference tests use tiny fixed data, never a paid API or live model."""
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import local_preferences as prefs, local_tools_api as api, qwen_asr as q
from app.providers import transcription as tr


class PackTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root / "qwen"
        self.folder.mkdir()
        self.file = self.folder / "encoder.onnx"
        self.data = b"0123456789"
        self.part = self.folder / "encoder.onnx.part"
        files = {self.file.name: (10, hashlib.sha256(self.data).hexdigest())}
        for module, name, value in [(q, "FILES", files), (q, "MODEL_DIR", self.folder),
                                    (prefs, "WORKSPACE_DIR", self.root), (prefs, "TRANSCRIPTION_PROVIDER", "auto"),
                                    (api, "DEPLOYMENT_MODE", "local"), (api, "TRANSCRIPTION_PROVIDER", "auto")]:
            p = patch.object(module, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.job = q.ModelDownload(self.folder)

    def install(self, handler):
        with httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True,
                          event_hooks={"request": [q._guard]}) as client:
            self.job.install(client)

    def test_resume_and_reuse(self):
        self.part.write_bytes(self.data[:4])
        def reply(req):
            self.assertEqual(req.headers["range"], "bytes=4-9")
            return httpx.Response(206, content=self.data[4:], headers={"Content-Range": "bytes 4-9/10"})
        self.install(reply)
        self.assertTrue(q.installed(self.folder))
        self.assertFalse(self.part.exists())
        self.install(lambda req: self.fail("downloaded a second time"))
        self.assertEqual(self.job.status()["state"], "ready")
        self.assertFalse((self.root / "local-preferences.json").exists())
        self.file.write_bytes(b"x" * 10)
        self.assertFalse(q.installed(self.folder))

    def test_matching_metadata_cannot_approve_modified_weights(self):
        self.file.write_bytes(self.data)
        saved = self.file.stat()
        original = Path.stat

        def same_stamp(path, *args, **kwargs):
            if path == self.file:
                return saved
            return original(path, *args, **kwargs)

        with patch.object(Path, "stat", same_stamp):
            with patch.object(q, "_digest", wraps=q._digest) as digest:
                self.assertEqual(self.job.status()["state"], "ready")
                self.assertEqual(self.job.status()["state"], "ready")
                digest.assert_called_once()
            self.file.write_bytes(b"x" * len(self.data))
            with self.assertRaises(ValueError):
                prefs.save_section("transcription", device="cpu", engine="qwen3_asr",
                                   model_path=str(self.folder), sdk_path="")
            self.assertEqual(self.job.status()["state"], "idle")
            with self.assertRaisesRegex(RuntimeError, "模型文件不完整"):
                tr.LocalQwenProvider(self.folder)._recognizer()
            self.assertFalse((self.root / "local-preferences.json").exists())

    def test_pause_and_server_without_range(self):
        self.job.cancel()
        with self.assertRaises(InterruptedError):
            self.install(lambda req: self.fail("unexpected network"))
        self.job.stop.clear()
        self.part.write_bytes(b"abc")
        self.install(lambda req: httpx.Response(200, content=self.data))
        self.assertEqual(self.file.read_bytes(), self.data)

    def test_bad_response_never_activated(self):
        for response in [httpx.Response(200, content=b"x" * 10),
                         httpx.Response(206, content=self.data, headers={"Content-Range": "bytes 1-10/11"}),
                         httpx.Response(200, content=self.data+b"x"),
                         httpx.Response(302, headers={"Location":"https://untrusted.example/model"})]:
            with self.assertRaises(ValueError):
                self.install(lambda req: response)
            self.assertFalse(q.installed(self.folder))

    def test_incomplete_download_keeps_only_partial_file(self):
        with self.assertRaises(httpx.ReadError):
            self.install(lambda req: httpx.Response(200, content=self.data[:4]))
        self.assertEqual(self.part.read_bytes(), self.data[:4])
        self.assertFalse(self.file.exists())

    def test_invalid_model_selection_never_changes_preferences(self):
        data = dict(device="cpu", engine="qwen3_asr", model_path=str(self.folder), sdk_path="")
        with self.assertRaises(ValueError):
            prefs.save_section("transcription", **data)
        self.file.write_bytes(self.data)
        for custom in [{"device": "auto"}, {"model_path":str(self.root)}]:
            with self.assertRaises(ValueError):
                prefs.save_section("transcription", **{**data, **custom})
        prefs.save_section("transcription", **data)
        with patch.object(tr, "DEPLOYMENT_MODE", "local"), patch.object(tr, "TRANSCRIPTION_PROVIDER", "auto"):
            provider = tr.get_transcription_provider()
            self.assertIsInstance(provider, tr.LocalQwenProvider)
            self.assertEqual(provider.model_dir, self.folder)
            info = tr.transcription_runtime_status()
            self.assertEqual(info["model"], "Qwen3-ASR-0.6B-int8")
        prefs.save_section("transcription", **{**data, "engine":"sensevoice", "model_path":""})
        self.assertEqual(prefs.read_preferences()["transcription"]["engine"], "sensevoice")

    def test_route_scope_and_busy_settings(self):
        app = FastAPI()
        app.include_router(api.router)
        endpoint = "/v1/local/qwen3-asr"
        with TestClient(app) as client, patch.object(q, "download", self.job):
            self.assertEqual(client.get(endpoint).json()["state"], "idle")
            self.assertEqual(client.get(endpoint, headers={"Origin":"https://example.org"}).status_code, 403)
            self.assertEqual(client.post(endpoint, json={"action":"start","url":"https://example.org/"}).status_code, 422)
            with patch.object(api, "DEPLOYMENT_MODE", "public_preview"):
                self.assertEqual(client.post(endpoint, json={"action":"start"}).status_code, 403)
            with patch.object(api.repository, "list_pending_ids", return_value=["active"]):
                self.assertEqual(client.post(endpoint, json={"action":"start"}).status_code, 409)
            self.file.write_bytes(self.data)
            with patch.object(api, "_check_idle"):
                self.assertEqual(client.post(endpoint, json={"action":"start"}).json()["state"], "ready")

    def test_zero_samples_skip_inference_and_preserve_low_level_speech_timestamps(self):
        media = self.root / "a.wav"
        media.touch()
        provider = tr.LocalSenseVoiceProvider(self.root)
        recog = Mock()
        recog.create_stream.return_value.result.text = "声音"
        with patch.object(provider, "_decode_audio", return_value=[0.0]), patch.object(provider, "_recognizer", return_value=recog) as load:
            silent = provider.transcribe(str(media), capture_id="x", output_folder=self.root)
            self.assertEqual(silent.transcript_text, "")
            load.assert_not_called()
            with patch.object(provider, "_split_audio", return_value=[[0] * 16000, [0.000001] * 16000]):
                out = provider.transcribe(str(media), capture_id="x", output_folder=self.root)
                self.assertEqual(out.timeline_text, "1.000s -> 2.000s 声音")
                recog.decode_stream.assert_called_once()
