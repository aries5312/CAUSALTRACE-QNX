import unittest
from pathlib import Path

from engine import analyse_log, load_architecture

ROOT = Path(__file__).resolve().parent
CONFIG_FILE = ROOT / "architectures" / "camera_architecture.ini"
SAMPLE_LOG = """Jan 01 00:00:01.000 usblauncher_otg.100 USB-0.2:0: vid=1d6c, did=1278: Detected
Jan 01 00:00:02.000 sensor_service.200 UsbVideoDevice::startStreaming(...): uvc_version 0x100
Jan 01 00:00:02.010 sensor_service.200 UsbVideoDevice::selectAlternateInterface(...): Selecting interface 1 and alternate 1
Jan 01 00:00:02.020 sensor_service.200 UsbVideoDevice::allocateStreamingBuffers(...): Allocating 32 frames
Jan 01 00:00:04.000 sensor_service.200 UsbVideoDevice::retrieveStreamingBuffer(...): Timeout waiting for USB buffer, index = 0
Jan 01 00:00:04.001 sensor_service.200 acquirePreviewFrame(...): Failed to get preview buffer from ISP - err = 260
Jan 01 00:00:06.000 sensor_service.200 UsbVideoDevice::stopStreaming(): Timed out waiting for transfers to complete
Jan 01 00:00:06.100 sensor_service.200 CameraStateMachine::runStateMachine(...): entered state: DISCONNECTED (err:0)
"""


class ConfigurationDrivenEngineTests(unittest.TestCase):
    def test_camera_architecture_loads(self):
        architecture = load_architecture(CONFIG_FILE)
        self.assertEqual(architecture["system"]["domain"], "camera")
        self.assertIn("usb_buffer_timeout", architecture["events"])
        self.assertGreaterEqual(len(architecture["stages"]), 1)

    def test_runtime_events_are_correlated_with_complaint_mapping(self):
        result = analyse_log(SAMPLE_LOG, "rear camera black screen", CONFIG_FILE)
        self.assertEqual(result["evidence"]["usb_device_detected"]["count"], 1)
        self.assertEqual(result["evidence"]["usb_buffer_timeout"]["count"], 1)
        self.assertEqual(result["evidence"]["preview_buffer_failed"]["count"], 1)
        self.assertEqual(result["assessment"]["relationship_status"], "RELATED")
        self.assertEqual(result["assessment"]["conclusion"]["root_cause_status"], "NOT CONFIRMED")

    def test_simulator_backend_is_identified_explicitly(self):
        log = "Jan 01 00:00:13.088 sensor_service.786466 debug: simulator camera"
        result = analyse_log(log, "rear camera black screen", CONFIG_FILE)
        self.assertEqual(result["camera_backend"]["classification"], "SIMULATOR")
        self.assertIn("not be treated as proof", result["camera_backend"]["summary"])

    def test_usb_uvc_path_is_not_misreported_as_successful_streaming(self):
        log = "Jan 01 00:00:02.000 sensor_service.200 UsbVideoDevice::startStreaming(): begin"
        result = analyse_log(log, "rear camera black screen", CONFIG_FILE)
        self.assertEqual(result["camera_backend"]["classification"], "USB UVC PATH OBSERVED")
        self.assertIn("does not by itself prove successful frame transfer", result["camera_backend"]["summary"])

    def test_usb_enumeration_alone_leaves_backend_unknown(self):
        log = "Jan 01 00:00:01.000 usb: vid=1d6c, did=1278: Detected"
        result = analyse_log(log, "rear camera black screen", CONFIG_FILE)
        self.assertEqual(result["camera_backend"]["classification"], "UNKNOWN")

    def test_unmapped_complaint_does_not_claim_relationship(self):
        result = analyse_log("No matching runtime events in this sample.", "unmapped symptom", CONFIG_FILE)
        self.assertEqual(result["assessment"]["relationship_status"], "INSUFFICIENT EVIDENCE")


if __name__ == "__main__":
    unittest.main(verbosity=2)
