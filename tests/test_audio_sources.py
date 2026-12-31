import json
import queue
import subprocess
import sys
import tempfile
import threading
import unittest
import wave
from collections import deque
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

import numpy as np

from oculizer.audio.sources import SoundDeviceAudioSource, WavFileAudioSource, list_audio_input_devices
from oculizer.light.control import Oculizer
from oculizer.scenes import LogicalSceneRegistry


def write_wav(path: Path, samples, *, sample_rate=8000, channels=1):
    values = np.asarray(samples, dtype="<i2").reshape(-1, channels)
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(values.tobytes())


class WavFileAudioSourceTests(unittest.TestCase):
    def test_validates_metadata_and_averages_channels(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "stereo.wav"
            write_wav(path, [[32767, -32768], [16384, 16384]], channels=2)
            chunks = []
            source = WavFileAudioSource(path, lambda data, *_: chunks.append(data), 2, loop=False)

            source.start()
            source.join(timeout=1)

        self.assertFalse(source.is_alive())
        self.assertIsNone(source.error)
        self.assertEqual(source.sample_rate, 8000)
        self.assertEqual(source.channels, 2)
        self.assertEqual(chunks[0].shape, (2, 1))
        self.assertAlmostEqual(float(chunks[0][0, 0]), -1.0 / 65536.0, places=6)
        self.assertAlmostEqual(float(chunks[0][1, 0]), 0.5, places=4)

    def test_loops_and_calls_boundary_reset(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "loop.wav"
            write_wav(path, [1000, 2000], sample_rate=48000)
            chunks = []
            loops = []
            source = None

            def callback(data, *_):
                chunks.append(data.copy())
                if len(chunks) == 2:
                    source.stop()

            source = WavFileAudioSource(path, callback, 2, on_loop=lambda: loops.append(True))
            source.start()
            source.join(timeout=1)

        self.assertFalse(source.is_alive())
        self.assertIsNone(source.error)
        self.assertEqual(len(chunks), 2)
        self.assertEqual(len(loops), 1)

    def test_rejects_missing_and_non_wav_files(self):
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            with self.assertRaisesRegex(ValueError, "does not exist"):
                WavFileAudioSource(directory / "missing.wav", lambda *_: None, 1)
            invalid = directory / "invalid.wav"
            invalid.write_text("not audio", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Invalid WAV"):
                WavFileAudioSource(invalid, lambda *_: None, 1)

    def test_source_module_does_not_load_sounddevice(self):
        code = "import oculizer.audio.sources, sys; raise SystemExit('sounddevice' in sys.modules)"
        result = subprocess.run([sys.executable, "-c", code], check=False)
        self.assertEqual(result.returncode, 0)

    def test_oculizer_file_mode_skips_audio_device_resolution(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "input.wav"
            write_wav(path, [1000, 2000])
            qlc_config = Path(directory) / "qlc.json"
            qlc_config.write_text(json.dumps({"lighting": {
                "native": {"dry_run": True},
                "controls": {},
                "routing": {"fallback_scene": "ambient1"},
                "scene_metadata": {"ambient1": {
                    "description": "Ambient", "design_behavior": "normal",
                }},
            }}), encoding="utf-8")
            with (
                patch.object(Oculizer, "_get_audio_device_idx", side_effect=AssertionError("device lookup")),
                patch.object(Oculizer, "_init_scene_prediction"),
            ):
                engine = Oculizer(
                    LogicalSceneRegistry(qlc_config),
                    scene_prediction_enabled=True,
                    config_path=qlc_config,
                    audio_file=path,
                )

            self.assertIsNone(engine.device_idx)
            self.assertEqual(engine.audio_source.path, path.resolve())
            engine.stop()


class SoundDeviceAudioSourceTests(unittest.TestCase):
    def test_lists_only_current_input_devices_and_marks_default(self):
        module = Mock()
        module.PortAudioError = RuntimeError
        module.query_devices.side_effect = [
            [
                {"name": "Output", "max_input_channels": 0},
                {"name": "USB input", "max_input_channels": 2},
                {"name": "Microphone", "max_input_channels": 1},
            ],
            {"index": 2},
        ]
        with patch.dict(sys.modules, {"sounddevice": module}):
            result = list_audio_input_devices()

        self.assertEqual([item["index"] for item in result], [1, 2])
        self.assertFalse(result[0]["default"])
        self.assertTrue(result[1]["default"])
        self.assertEqual([item["selector"] for item in result], ["USB input", "Microphone"])

    def test_duplicate_and_reserved_names_use_indices(self):
        module = Mock()
        module.PortAudioError = RuntimeError
        module.query_devices.side_effect = [
            [
                {"name": name, "max_input_channels": 1}
                for name in ("USB", "usb", "default", "123", "Unique")
            ],
            {"index": 0},
        ]
        with patch.dict(sys.modules, {"sounddevice": module}):
            devices = list_audio_input_devices()
        self.assertEqual([device["selector"] for device in devices],
                         ["0", "1", "2", "3", "Unique"])

    def test_adapts_live_stream_to_shared_lifecycle(self):
        stream = Mock()
        stream.active = True
        module = Mock()
        module.InputStream.return_value = stream
        callback = Mock()
        source = SoundDeviceAudioSource(
            device=3,
            channels=2,
            sample_rate=48000,
            block_size=1024,
            callback=callback,
        )

        with patch.dict(sys.modules, {"sounddevice": module}):
            source.start()
            self.assertTrue(source.is_alive())
            source.stop()

        module.InputStream.assert_called_once_with(
            device=3,
            channels=2,
            samplerate=48000,
            blocksize=1024,
            callback=callback,
        )
        stream.start.assert_called_once_with()
        stream.stop.assert_called_once_with()
        stream.close.assert_called_once_with()

    def test_stop_request_does_not_close_stream_from_calling_thread(self):
        stream = Mock()
        stream.active = True
        source = SoundDeviceAudioSource(
            device=3,
            channels=2,
            sample_rate=48000,
            block_size=1024,
            callback=Mock(),
        )
        source.stream = stream

        source.request_stop()

        stream.stop.assert_not_called()
        stream.close.assert_not_called()
        self.assertIs(source.stream, stream)


class OculizerShutdownTests(unittest.TestCase):
    def test_stop_requests_shared_source_shutdown(self):
        engine = object.__new__(Oculizer)
        engine.running = Mock()
        engine.audio_source = Mock()
        engine.prediction_thread = None
        engine.backend = Mock()

        engine.stop()

        engine.running.clear.assert_called_once_with()
        engine.audio_source.request_stop.assert_called_once_with()
        engine.backend.close.assert_called_once_with()

    def test_shared_callback_feeds_prediction_and_fft_after_resampling(self):
        engine = object.__new__(Oculizer)
        engine.running = Mock()
        engine.running.is_set.return_value = True
        engine.average_dual_channels = False
        engine.capture_sample_rate = 8000
        engine.sample_rate = 16000
        engine.scene_prediction_enabled = True
        engine.prediction_audio_queue = queue.Queue(maxsize=2)
        engine.block_size = 1024
        engine.hop_length = 512
        engine.current_audio_rms = None
        engine.audio_callback_count = 0
        engine.last_audio_block_at = None
        engine.last_audio_status_log_at = float("-inf")
        engine.current_mel_spectrum = None
        engine.current_mel_sample_rate = None
        captured = np.array([0.25, -0.5], dtype=np.float32)
        spectrum = np.array([[1.0], [3.0]], dtype=np.float32)

        with (
            patch("oculizer.light.control.librosa.resample", return_value=captured) as resample,
            patch("oculizer.light.control.librosa.feature.melspectrogram", return_value=spectrum) as mel,
        ):
            engine.audio_callback(np.array([[0.1], [-0.2]], dtype=np.float32), 2, None, None)

        resample.assert_called_once()
        self.assertEqual(resample.call_args.kwargs["orig_sr"], 8000)
        self.assertEqual(resample.call_args.kwargs["target_sr"], 16000)
        np.testing.assert_array_equal(engine.prediction_audio_queue.get_nowait(), captured)
        np.testing.assert_array_equal(mel.call_args.kwargs["y"], captured)
        np.testing.assert_array_equal(engine.current_mel_spectrum, np.array([1.0, 3.0]))
        self.assertEqual(engine.current_mel_sample_rate, 16000)
        self.assertEqual(engine.audio_callback_count, 1)
        self.assertIsNotNone(engine.last_audio_block_at)

    def test_callback_status_does_not_discard_audio_and_silence_is_progress(self):
        engine = object.__new__(Oculizer)
        engine.running = threading.Event()
        engine.running.set()
        engine.audio_callback_count = 0
        engine.last_audio_block_at = None
        engine.last_audio_status_log_at = float("-inf")
        engine._process_audio_block = Mock()
        silent = np.zeros((4, 1), dtype=np.float32)
        with patch("oculizer.light.control.time.monotonic", return_value=100), self.assertLogs(
            "oculizer.light.control", level="WARNING"
        ) as logs:
            engine.audio_callback(silent, 4, None, "input overflow")
            engine.audio_callback(silent, 4, None, "input overflow")
        self.assertEqual(engine._process_audio_block.call_count, 2)
        self.assertEqual(engine.audio_callback_count, 2)
        self.assertEqual(engine.last_audio_block_at, 100)
        self.assertEqual(len(logs.output), 1)

    def test_callback_error_is_logged_without_marking_block_complete(self):
        engine = object.__new__(Oculizer)
        engine.running = threading.Event()
        engine.running.set()
        engine.audio_callback_count = 0
        engine.last_audio_block_at = None
        engine._process_audio_block = Mock(side_effect=ValueError("test failure"))
        with self.assertLogs("oculizer.light.control", level="ERROR"), self.assertRaises(ValueError):
            engine.audio_callback(np.zeros((4, 1)), 4, None, None)
        self.assertEqual(engine.audio_callback_count, 0)
        self.assertIsNone(engine.last_audio_block_at)

    def test_prediction_duration_and_cadence_use_monotonic_time(self):
        engine = object.__new__(Oculizer)
        engine.running = threading.Event()
        engine.running.set()
        engine.prediction_suspended = threading.Event()
        engine.prediction_audio_queue = queue.Queue(maxsize=100)
        engine.prediction_audio_queue.put(np.zeros(4))
        engine.prediction_audio_cache = deque(maxlen=4)
        engine.prediction_lock = threading.Lock()
        engine.max_queue_depth_seen = 0
        engine.queue_pressure_checks = 0
        engine.fast_detection_config = None
        engine.prediction_audio_sample_rate = 4
        engine.prediction_sr = 4
        engine.prediction_window_seconds = 1
        engine.prediction_interval = 1
        engine.last_prediction_time = 0
        engine.prediction_count = 9
        engine.scene_cache = deque(maxlen=5)
        engine.scene_predictor = Mock()
        def predict(*args, **kwargs):
            engine.running.clear()
            return "wave", 1
        engine.scene_predictor.predict.side_effect = predict
        with (
            patch("oculizer.light.control.time.monotonic", side_effect=[100, 100, 100.45]),
            patch("oculizer.light.control.time.time", return_value=5320000),
            self.assertLogs("oculizer.light.control", level="INFO") as logs,
        ):
            engine.prediction_processing_thread()
        self.assertEqual(engine.last_prediction_time, 100)
        self.assertEqual(engine.prediction_count, 10)
        self.assertTrue(any("Time: 450.0ms" in log for log in logs.output))
        self.assertFalse(any("exceeded" in log for log in logs.output))

    def test_live_runtime_opens_one_shared_audio_source(self):
        engine = object.__new__(Oculizer)
        engine.running = threading.Event()
        engine.audio_processing_enabled = True
        engine.audio_file = None
        engine.device_idx = 3
        engine.average_dual_channels = False
        engine.channels = 1
        engine.sample_rate = 16000
        engine.block_size = 1024
        engine.scene_prediction_enabled = True
        engine.prediction_thread = None
        engine.prediction_processing_thread = Mock()
        engine.process_audio_and_lights = Mock()
        engine.update_scene_prediction = Mock()

        source = MagicMock()
        source.__enter__.return_value = source
        def observe_active_device():
            self.assertEqual(engine.audio_device_name, "Shared input")
            engine.running.clear()
        engine.process_audio_and_lights.side_effect = observe_active_device
        source_type = Mock(return_value=source)
        with (
            patch("oculizer.light.control.sd.query_devices", return_value={
                "name": "Shared input", "default_samplerate": 48000,
            }),
            patch("oculizer.audio.sources.SoundDeviceAudioSource", source_type),
        ):
            engine.run()

        engine.process_audio_and_lights.assert_called_once_with()
        source_type.assert_called_once_with(
            device=3,
            channels=1,
            sample_rate=48000,
            block_size=3072,
            callback=engine.audio_callback,
        )
        self.assertIs(engine.audio_source, source)
        self.assertIsNone(engine.audio_device_name)
        self.assertIsNone(engine.current_audio_rms)


if __name__ == "__main__":
    unittest.main()
