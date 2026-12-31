"""Hardware-independent tests of explicit PipeWire source selection."""
import json
import os
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

from oculizer.audio.sources import (
    SoundDeviceAudioSource, list_audio_input_devices, list_pipewire_inputs,
)


CAPTURE = "alsa_input.usb-Console-00.stereo"
SINK = "alsa_output.usb-Console-00.stereo"
SOURCES = [
    {"name": SINK + ".monitor", "description": "Monitor of Console",
     "driver": "PipeWire", "sample_specification": "s16le 2ch 48000Hz"},
    {"name": CAPTURE, "description": "Console input",
     "driver": "PipeWire", "sample_specification": "s16le 2ch 48000Hz"},
]


class PipeWireInputsTests(unittest.TestCase):
    def test_inventory_lists_physical_source_before_monitor_with_stable_names(self):
        with patch("oculizer.audio.sources.sys.platform", "linux"), patch(
            "oculizer.audio.sources.subprocess.run",
            return_value=Mock(stdout=json.dumps(SOURCES)),
        ) as command:
            inputs = list_pipewire_inputs()
        self.assertEqual([x["selector"] for x in inputs], [
            "pipewire:" + CAPTURE, "pipewire:" + SINK + ".monitor",
        ])
        self.assertEqual([x["target"] for x in inputs], [CAPTURE, SINK])
        self.assertEqual([x["monitor"] for x in inputs], [False, True])
        self.assertEqual([x["channels"] for x in inputs], [2, 2])
        self.assertEqual(inputs[0]["sample_rate"], 48000)
        self.assertIsNone(inputs[0]["index"])
        self.assertEqual(command.call_args.args[0], ["pactl", "--format=json", "list", "sources"])

    def test_portaudio_inventory_keeps_legacy_devices_and_appends_pipewire_sources(self):
        module = Mock()
        module.PortAudioError = RuntimeError
        module.query_devices.side_effect = [
            [{"name": "pipewire", "max_input_channels": 64},
             {"name": "default", "max_input_channels": 64}],
            {"index": 1},
        ]
        with patch.dict(sys.modules, {"sounddevice": module}), patch(
            "oculizer.audio.sources.sys.platform", "linux"
        ), patch("oculizer.audio.sources.subprocess.run", return_value=Mock(stdout=json.dumps(SOURCES))):
            inputs = list_audio_input_devices()
        self.assertEqual([x["selector"] for x in inputs], [
            "pipewire", "1", "pipewire:" + CAPTURE, "pipewire:" + SINK + ".monitor",
        ])

    def test_missing_pactl_or_non_linux_returns_no_extras(self):
        with patch("oculizer.audio.sources.sys.platform", "darwin"), patch(
            "oculizer.audio.sources.subprocess.run"
        ) as command:
            self.assertEqual(list_pipewire_inputs(), [])
            command.assert_not_called()
        with patch("oculizer.audio.sources.sys.platform", "linux"), patch(
            "oculizer.audio.sources.subprocess.run", side_effect=FileNotFoundError
        ):
            self.assertEqual(list_pipewire_inputs(), [])

    def test_source_open_sets_target_and_capture_mode_only_during_open(self):
        for target, monitor in ((CAPTURE, False), (SINK, True)):
            with self.subTest(monitor=monitor):
                module = Mock()
                def open_stream(**kwargs):
                    self.assertEqual(os.environ["PIPEWIRE_NODE"], target)
                    self.assertIn("stream.capture.sink=" + str(monitor).lower(), os.environ["PIPEWIRE_ALSA"])
                    return Mock()
                module.InputStream.side_effect = open_stream
                with patch.dict(sys.modules, {"sounddevice": module}), patch.dict(
                    os.environ, {"PIPEWIRE_NODE": "previous", "PIPEWIRE_ALSA": "{ custom=true }"}
                ):
                    source = SoundDeviceAudioSource(device=0, channels=1, sample_rate=48000,
                        block_size=2048, callback=Mock(), pipewire_target=target, pipewire_monitor=monitor)
                    source.start()
                    self.assertEqual(os.environ["PIPEWIRE_NODE"], "previous")
                    self.assertEqual(os.environ["PIPEWIRE_ALSA"], "{ custom=true }")
                    source.stream.start.assert_called_once()

    def test_environment_restored_on_open_failure(self):
        module = Mock()
        module.InputStream.side_effect = RuntimeError("open failed")
        with patch.dict(sys.modules, {"sounddevice": module}), patch.dict(os.environ, {}, clear=True):
            source = SoundDeviceAudioSource(device=0, channels=1, sample_rate=48000,
                block_size=2048, callback=Mock(), pipewire_target=CAPTURE)
            with self.assertRaises(RuntimeError):
                source.start()
            self.assertNotIn("PIPEWIRE_NODE", os.environ)
            self.assertNotIn("PIPEWIRE_ALSA", os.environ)


if __name__ == "__main__":
    unittest.main()
