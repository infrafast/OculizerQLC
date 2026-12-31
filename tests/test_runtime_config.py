import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from oculizer.light.control import Oculizer
from oculizer.runtime_config import configured_audio_input, configured_dynamic_controls, configured_fast_detection, configured_frequency_modulation, configured_master_modulation, configured_prediction, configured_scene_max_duration, configured_silence, load_runtime_config


class RuntimeConfigTests(unittest.TestCase):
    def test_scene_max_duration_defaults_and_validates(self):
        self.assertEqual(configured_scene_max_duration({}), 40.0)
        self.assertEqual(configured_scene_max_duration({
            "control": {"scene_max_duration_seconds": 75},
        }), 75.0)
        with self.assertRaisesRegex(ValueError, "scene_max_duration_seconds"):
            configured_scene_max_duration({"control": {"scene_max_duration_seconds": 0}})

    def test_loads_default_and_custom_dynamic_controls(self):
        defaults = configured_dynamic_controls({})
        self.assertEqual(defaults["normal"], {
            "cache": 15, "rate": (3, 15.0), "throttle": (2, 4.0),
        })
        self.assertEqual(defaults["calm"], {
            "cache": 5, "rate": (2, 20.0), "throttle": (1, 6.0),
        })

    def test_fast_detection_defaults_and_validation(self):
        fast = configured_fast_detection({})
        self.assertEqual(fast.speech.window_seconds, 2.0)
        self.assertEqual(fast.speech.interval_seconds, 1.0)
        with self.assertRaisesRegex(ValueError, "interval_seconds"):
            configured_fast_detection({
                "audio": {"fast_detection": {"speech": {"interval_seconds": 0.1}}}
            })
        custom = configured_dynamic_controls({
            "control": {"dynamic_controls": {"show": {
                "cache": 4, "rate": [5, 8], "throttle": None,
            }}},
        })
        self.assertEqual(custom["show"], {
            "cache": 4, "rate": (5, 8.0), "throttle": None,
        })

        self.assertEqual(
            configured_dynamic_controls({"control": {"dynamic_controls": {}}}),
            {},
        )

    def test_rejects_invalid_dynamic_control(self):
        with self.assertRaisesRegex(ValueError, "cache"):
            configured_dynamic_controls({
                "control": {"dynamic_controls": {"bad": {
                    "cache": 0, "rate": None, "throttle": None,
                }}},
            })

        with self.assertRaisesRegex(ValueError, "reserved 'off'"):
            configured_dynamic_controls({
                "control": {"dynamic_controls": {"off": {
                    "cache": 10, "rate": None, "throttle": None,
                }}},
            })

    def test_loads_audio_input_and_defaults_to_os_device(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "oculizer.json"
            path.write_text(json.dumps({"audio": {"input_device": "BlackHole"}}))
            self.assertEqual(configured_audio_input(load_runtime_config(path)), "BlackHole")

            path.write_text("{}")
            self.assertEqual(configured_audio_input(load_runtime_config(path)), "default")

    def test_rejects_invalid_audio_input(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "oculizer.json"
            path.write_text(json.dumps({"audio": {"input_device": True}}))
            with self.assertRaisesRegex(ValueError, "input_device"):
                load_runtime_config(path)

    def test_loads_configurable_silence_scene_and_hysteresis(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "oculizer.json"
            path.write_text(
                json.dumps(
                    {
                        "audio": {
                            "silence": {
                                "threshold": 0.01,
                                "resume_threshold": 0.02,
                                "duration_seconds": 3,
                                "scene": "ambient1",
                            }
                        }
                    }
                )
            )
            config = load_runtime_config(path)

        silence = configured_silence(config)
        self.assertEqual(silence.scene, "ambient1")
        self.assertEqual(silence.threshold, 0.01)
        self.assertEqual(silence.resume_threshold, 0.02)
        self.assertEqual(silence.duration_seconds, 3.0)

    def test_silence_scene_defaults_to_silent(self):
        silence = configured_silence({})
        self.assertEqual(silence.scene, "silent")

    def test_rejects_invalid_silence_hysteresis(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "oculizer.json"
            path.write_text(
                json.dumps(
                    {
                        "audio": {
                            "silence": {
                                "threshold": 0.02,
                                "resume_threshold": 0.01,
                            }
                        }
                    }
                )
            )
            with self.assertRaisesRegex(ValueError, "resume_threshold"):
                load_runtime_config(path)

    def test_loads_prediction_window(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "oculizer.json"
            path.write_text(json.dumps({"audio": {"prediction": {
                "window_seconds": 2.5,
                "interval_seconds": 1.5,
            }}}))
            config = load_runtime_config(path)
        self.assertEqual(configured_prediction(config).window_seconds, 2.5)
        self.assertEqual(configured_prediction(config).interval_seconds, 1.5)

    def test_rejects_invalid_prediction_interval(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "oculizer.json"
            path.write_text(json.dumps({"audio": {"prediction": {
                "interval_seconds": 0,
            }}}))
            with self.assertRaisesRegex(ValueError, "interval_seconds"):
                load_runtime_config(path)

    def test_loads_master_modulation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "oculizer.json"
            path.write_text(json.dumps({"audio": {"master_modulation": {
                "enabled": True,
                "rate_hz": 20,
                "input_floor": 0.002,
                "input_ceiling": 0.2,
            }}}))
            config = load_runtime_config(path)
        master = configured_master_modulation(config)
        self.assertTrue(master.enabled)
        self.assertEqual(master.rate_hz, 20.0)
        self.assertEqual(master.input_floor, 0.002)
        self.assertEqual(master.input_ceiling, 0.2)

    def test_rejects_invalid_master_modulation_range(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "oculizer.json"
            path.write_text(json.dumps({"audio": {"master_modulation": {
                "input_floor": 0.2,
                "input_ceiling": 0.1,
            }}}))
            with self.assertRaisesRegex(ValueError, "input_ceiling"):
                load_runtime_config(path)

    def test_loads_frequency_band_configuration(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "oculizer.json"
            path.write_text(json.dumps({"audio": {"frequency_modulation": {
                "enabled": True,
                "bands": {"bass": {"enabled": True, "high_hz": 300}},
            }}}))
            config = configured_frequency_modulation(load_runtime_config(path))
        self.assertTrue(config.enabled)
        self.assertTrue(config.bands["bass"].enabled)
        self.assertEqual(config.bands["bass"].high_hz, 300.0)
        self.assertEqual(config.bands["bass"].response, "transient")
        self.assertFalse(config.bands["mid"].enabled)

    def test_rejects_invalid_frequency_band(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "oculizer.json"
            path.write_text(json.dumps({"audio": {"frequency_modulation": {
                "bands": {"bass": {"low_hz": 300, "high_hz": 200}},
            }}}))
            with self.assertRaisesRegex(ValueError, "high_hz"):
                load_runtime_config(path)


class AudioDeviceResolutionTests(unittest.TestCase):
    def make_controller(self, selector):
        controller = object.__new__(Oculizer)
        controller.input_device = str(selector)
        return controller

    def test_uses_host_api_default_input(self):
        devices = [
            {"name": "System microphone", "max_input_channels": 1},
            {"name": "Speakers", "max_input_channels": 0},
        ]
        with patch("oculizer.light.control.sd.query_devices") as query_devices:
            query_devices.side_effect = [devices, {"index": 0}]
            self.assertEqual(self.make_controller("default")._get_audio_device_idx(), 0)

    def test_pipewire_selector_resolves_bridge_and_preserves_exact_target(self):
        selector = "pipewire:alsa_input.usb-Console-00.stereo"
        controller = self.make_controller(selector)
        source = {"selector": selector, "target": "alsa_input.usb-Console-00.stereo",
                  "monitor": False, "channels": 2, "sample_rate": 48000}
        with patch("oculizer.light.control.sd.query_devices", return_value=[
            {"name": "pipewire", "max_input_channels": 64}]), patch(
            "oculizer.audio.sources.sys.platform", "linux"), patch(
            "oculizer.audio.sources.list_pipewire_inputs", return_value=[source]):
            self.assertEqual(controller._get_audio_device_idx(), 0)
            self.assertEqual(controller.pipewire_input, source)

    def test_missing_explicit_pipewire_source_never_resolves_to_default(self):
        controller = self.make_controller("pipewire:missing")
        with patch("oculizer.light.control.sd.query_devices", return_value=[
            {"name": "pipewire", "max_input_channels": 64}]), patch(
            "oculizer.audio.sources.sys.platform", "linux"), patch(
            "oculizer.audio.sources.list_pipewire_inputs", return_value=[]):
            with self.assertRaisesRegex(ValueError, "unavailable"):
                controller._get_audio_device_idx()

    def test_accepts_alias_name_and_index(self):
        devices = [
            {"name": "Microphone", "max_input_channels": 1},
            {"name": "BlackHole 2ch", "max_input_channels": 2},
        ]
        for selector in ("blackhole", "BlackHole 2ch", "1"):
            with self.subTest(selector=selector), patch(
                "oculizer.light.control.sd.query_devices", return_value=devices
            ):
                self.assertEqual(self.make_controller(selector)._get_audio_device_idx(), 1)


if __name__ == "__main__":
    unittest.main()
