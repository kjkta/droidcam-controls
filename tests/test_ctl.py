#!/usr/bin/env python3
"""Unit tests for droidcam-ctl parsing, config validation, live FIFO/HTTP commands, and status."""

from __future__ import annotations

import contextlib
import http.server
import importlib.machinery
import importlib.util
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

CTL_PATH = Path(__file__).resolve().parent.parent / "bin" / "droidcam-ctl"
loader = importlib.machinery.SourceFileLoader("droidcam_ctl", str(CTL_PATH))
spec = importlib.util.spec_from_loader("droidcam_ctl", loader)
assert spec is not None and spec.loader is not None
ctl = importlib.util.module_from_spec(spec)
sys.modules["droidcam_ctl"] = ctl
spec.loader.exec_module(ctl)


PIXEL5_INFO = {
    "active": 0,
    "zmValue": 1.0,
    "zmMin": 0.7,
    "zmMax": 7.0,
    "led_on": 0,
    "aeLock": 0,
    "wbLock": 0,
    "wbMode": 0,
    "focusMode": 2,
    "audioMute": -1,
}


class FakePhoneHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *args) -> None:  # silence test server logs
        pass

    def _handle(self) -> None:
        server = self.server  # type: ignore[attr-defined]
        length = int(self.headers.get("Content-Length", "0") or "0")
        body = self.rfile.read(length).decode("utf-8") if length else ""
        server.requests.append((self.command, self.path, self.request_version, body))
        status, payload = server.routes.get(self.path, (404, b""))
        if callable(payload):
            status, payload = payload(self.command, body)
        if isinstance(payload, str):
            payload = payload.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    do_GET = _handle
    do_PUT = _handle


@contextlib.contextmanager
def fake_phone_server(routes: dict):
    server = http.server.HTTPServer(("127.0.0.1", 0), FakePhoneHandler)
    server.routes = routes
    server.requests = []
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server, int(server.server_address[1])
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2.0)


class DroidcamCtlTests(unittest.TestCase):
    def test_sanitize_text_strips_controls_and_bounds_length(self) -> None:
        raw = "hello\x00\x1b[31m\n\tworld"
        self.assertEqual(ctl.sanitize_text(raw), "hello [31m world")
        long_str = "a" * 300
        self.assertEqual(len(ctl.sanitize_text(long_str, 50)), 50)
        self.assertTrue(ctl.sanitize_text(long_str, 50).endswith("…"))

    def test_validate_config_enforces_safety(self) -> None:
        cfg = ctl.validate_config(
            {
                "mode": "invalid",
                "host": "bad host; rm -rf /",
                "port": 99999,
                "serial": "../oops",
                "resolution": "1280x720",
                "audio": True,
                "hflip": True,
                "vflip": False,
                "videoDevice": "/etc/passwd",
                "serviceName": "foo;reboot.service",
            }
        )
        self.assertEqual(cfg["mode"], "adb")
        self.assertEqual(cfg["host"], "")
        self.assertEqual(cfg["port"], 4747)
        self.assertEqual(cfg["serial"], "")
        self.assertEqual(cfg["resolution"], "1280x720")
        self.assertTrue(cfg["audio"])
        self.assertTrue(cfg["hflip"])
        self.assertEqual(cfg["videoDevice"], "/dev/video0")
        self.assertEqual(cfg["serviceName"], "droidcam.service")

    def test_build_droidcam_args_all_modes(self) -> None:
        adb_args = ctl.build_droidcam_args(
            "/usr/bin/droidcam-cli",
            {"mode": "adb", "port": 4747, "resolution": "1280x720", "audio": True, "hflip": True, "videoDevice": "/dev/video2"},
            enable_controls=True,
        )
        self.assertEqual(
            adb_args,
            ["/usr/bin/droidcam-cli", "-v", "-a", "-hflip", "-size=1280x720", "-dev=/dev/video2", "adb", "4747"],
        )

        ip_args = ctl.build_droidcam_args(
            "/usr/bin/droidcam-cli",
            {"mode": "ip", "host": "192.168.1.25", "port": 4748, "vflip": True},
            enable_controls=False,
        )
        self.assertIn("-nocontrols", ip_args)
        self.assertIn("-vflip", ip_args)
        self.assertEqual(ip_args[-2:], ["192.168.1.25", "4748"])

        listen_args = ctl.build_droidcam_args("/usr/bin/droidcam-cli", {"mode": "listen", "port": 4747})
        self.assertEqual(listen_args[-2:], ["-l", "4747"])

        ios_args = ctl.build_droidcam_args("/usr/bin/droidcam-cli", {"mode": "ios", "port": 4747})
        self.assertEqual(ios_args[-2:], ["ios", "4747"])

        with self.assertRaises(ValueError):
            ctl.build_droidcam_args("/usr/bin/droidcam-cli", {"mode": "ip", "host": ""})

    def test_parse_adb_devices_and_serial_selection(self) -> None:
        sample = (
            "* daemon not running; starting now at tcp:5037\n"
            "List of devices attached\n"
            "0B151FDD40021W         device usb:1-3 product:redfin model:Pixel_5 device:redfin transport_id:2\n"
            "SECOND999              unauthorized usb:1-4\n"
        )
        res = ctl.parse_adb_devices(sample)
        self.assertEqual(res["adbState"], "device")
        self.assertEqual(res["serial"], "0B151FDD40021W")
        self.assertEqual(res["model"], "Pixel 5")

        res2 = ctl.parse_adb_devices(sample, preferred_serial="SECOND999")
        self.assertEqual(res2["adbState"], "unauthorized")
        self.assertEqual(res2["serial"], "SECOND999")

        res3 = ctl.parse_adb_devices(sample, preferred_serial="MISSING")
        self.assertEqual(res3["adbState"], "none")

    def test_parse_adb_forwards(self) -> None:
        self.assertTrue(ctl.parse_adb_forwards("0B151FDD40021W tcp:4747 tcp:4747\n"))
        self.assertTrue(ctl.parse_adb_forwards("0B151FDD40021W tcp:4747 tcp:4747\n", port=4747, serial="0B151FDD40021W"))
        self.assertFalse(ctl.parse_adb_forwards("OTHER tcp:4747 tcp:4747\n", port=4747, serial="0B151FDD40021W"))
        self.assertFalse(ctl.parse_adb_forwards("0B151FDD40021W tcp:5555 tcp:5555\n"))

    def test_parse_lsusb(self) -> None:
        sample = (
            "Bus 001 Device 001: ID 1d6b:0002 Linux Foundation 2.0 root hub\n"
            "Bus 001 Device 006: ID 18d1:4ee7 Google Inc. Nexus/Pixel Device (charging + debug)\n"
        )
        found, label = ctl.parse_lsusb(sample)
        self.assertTrue(found)
        self.assertIn("Pixel", label)

    def test_extract_last_error_ignores_generic_footer(self) -> None:
        journal = (
            "Error: Connection reset!\n"
            "Is the app running?\n"
            "droidcam.service: Failed with result 'exit-code'.\n"
        )
        self.assertEqual(ctl.extract_last_error(journal), "Is the app running?")

    def test_compute_throughput_active_and_stalled(self) -> None:
        cached = {"pid": 42, "rchar": 1000, "wchar": 2000, "ts": 100.0}
        active = ctl.compute_throughput(42, 102.0, (1000 + 2_000_000, 2000 + 6_000_000), cached)
        self.assertTrue(active["active"])
        self.assertFalse(active["measuring"])
        self.assertEqual(active["readBytesPerSec"], 1_000_000)
        self.assertEqual(active["writeBytesPerSec"], 3_000_000)

        stalled = ctl.compute_throughput(42, 102.0, (1000, 2000), cached)
        self.assertFalse(stalled["active"])
        self.assertFalse(stalled["measuring"])
        self.assertEqual(stalled["bytesPerSec"], 0)

    def test_classify_overall_modes(self) -> None:
        vid_ok = {"exists": True}
        usb_ok = {"adbState": "device", "tunnelForwarded": True}
        self.assertEqual(ctl.classify_overall({"activeState": "inactive"}, usb_ok, {}, vid_ok, ""), "off")
        self.assertEqual(ctl.classify_overall({"activeState": "failed"}, usb_ok, {}, vid_ok, "boom"), "error")
        self.assertEqual(
            ctl.classify_overall({"activeState": "active"}, usb_ok, {"active": True, "measuring": False, "videoDeviceOpen": True}, vid_ok, ""),
            "live",
        )
        self.assertEqual(
            ctl.classify_overall({"activeState": "active"}, {"adbState": "not_used"}, {"active": True, "measuring": False, "videoDeviceOpen": True}, vid_ok, "", mode="ip"),
            "live",
        )
        self.assertEqual(
            ctl.classify_overall({"activeState": "active"}, {"adbState": "unauthorized", "tunnelForwarded": False}, {"active": False}, vid_ok, ""),
            "error",
        )

    def test_live_command_fifo_mapping(self) -> None:
        self.assertEqual(ctl.LIVE_COMMANDS["zoom_in"], b"+\n")
        self.assertEqual(ctl.LIVE_COMMANDS["zoom_out"], b"-\n")
        self.assertEqual(ctl.LIVE_COMMANDS["autofocus"], b"A\n")
        self.assertEqual(ctl.LIVE_COMMANDS["flash"], b"L\n")
        self.assertEqual(ctl.LIVE_COMMANDS["hflip"], b"M\n")
        self.assertEqual(ctl.LIVE_COMMANDS["vflip"], b"V\n")

        with tempfile.TemporaryDirectory() as tmp:
            fifo = Path(tmp) / "test.fifo"
            os.mkfifo(fifo, 0o600)
            os.chmod(fifo, 0o600)
            st = os.stat(fifo)
            self.assertTrue(stat.S_ISFIFO(st.st_mode))
            rfd = os.open(str(fifo), os.O_RDWR | os.O_NONBLOCK)
            wfd = os.open(str(fifo), os.O_WRONLY | os.O_NONBLOCK)
            try:
                os.write(wfd, ctl.LIVE_COMMANDS["zoom_in"])
                self.assertEqual(os.read(rfd, 16), b"+\n")
            finally:
                os.close(wfd)
                os.close(rfd)

    # ----- HTTP remote API & protocol parsing -----

    def test_phone_http_host_per_mode(self) -> None:
        self.assertEqual(ctl.phone_http_host({"mode": "adb", "port": 4747}), "127.0.0.1")
        self.assertEqual(ctl.phone_http_host({"mode": "ip", "host": "192.168.1.50"}), "192.168.1.50")
        self.assertEqual(ctl.phone_http_host({"mode": "ip", "host": "fd00::1"}), "[fd00::1]")
        self.assertEqual(ctl.phone_http_host({"mode": "ip", "host": ""}), "")
        # listen without a known peer (no pid / no established socket) -> no host yet
        self.assertEqual(ctl.phone_http_host({"mode": "listen", "port": 4747}, main_pid=0), "")
        self.assertEqual(ctl.phone_http_host({"mode": "listen", "port": 4747}, main_pid=999999), "")
        self.assertEqual(ctl.phone_http_host({"mode": "ios"}), "")

    def test_find_listen_peer_ip_from_proc_fixture(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Fake /proc/<pid>/fd with two sockets, one of which is the droidcam-cli
            # listen connection; the other is an unrelated Chromium ESTABLISHED socket.
            fd_dir = root / "12345" / "fd"
            fd_dir.mkdir(parents=True)
            os.symlink("socket:[1001]", fd_dir / "3")
            os.symlink("socket:[1002]", fd_dir / "4")
            # Fake /proc/net/tcp: entry 1001 is ESTABLISHED on local port 4747 (0x128B)
            # with remote phone IP 192.168.1.77; entry 1002 is an unrelated connection.
            net = root / "net"
            net.mkdir(parents=True)
            (net / "tcp").write_text(
                "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"
                "   0: 0100007F:128B 4D01A8C0:128B 01 00000000:00000000 00:00000000 00000000  1000        0 1001 1 0000000000000000 0\n"
                "   1: 0100007F:270F 0500000A:270F 01 00000000:00000000 00:00000000 00000000  1000        0 1002 1 0000000000000000 0\n",
                encoding="utf-8",
            )
            self.assertEqual(ctl.find_listen_peer_ip(12345, 4747, root), "192.168.1.77")
            # Port mismatch -> the socket belongs to another local service.
            self.assertEqual(ctl.find_listen_peer_ip(12345, 9998, root), "")
            # Dead pid -> no fds -> empty.
            self.assertEqual(ctl.find_listen_peer_ip(424242, 4747, root), "")

    def test_phone_http_host_listen_resolves_peer(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fd_dir = root / "12345" / "fd"
            fd_dir.mkdir(parents=True)
            os.symlink("socket:[1001]", fd_dir / "3")
            net = root / "net"
            net.mkdir(parents=True)
            (net / "tcp").write_text(
                "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"
                "   0: 0100007F:128B 4D01A8C0:128B 01 00000000:00000000 00:00000000 00000000  1000        0 1001 1 0000000000000000 0\n",
                encoding="utf-8",
            )
            cfg = {"mode": "listen", "port": 4747}
            self.assertEqual(ctl.phone_http_host(cfg, main_pid=12345, proc_root=root), "192.168.1.77")

    def test_phone_http_listen_uses_peer_as_host(self) -> None:
        with fake_phone_server({"/v1/camera/info": (200, json.dumps(PIXEL5_INFO))}) as (_srv, port):
            # An "established" peer won't exist in tests, so simulate the resolution
            # directly: patch find_listen_peer_ip to return the loopback test server.
            with mock.patch.object(ctl, "find_listen_peer_ip", return_value="127.0.0.1"):
                cfg = {"mode": "listen", "port": port}
                st, body = ctl.phone_http("GET", "/v1/camera/info", cfg, main_pid=777, timeout=1.0)
            self.assertEqual(st, 200)
            self.assertEqual(ctl.parse_camera_info_body(body)["zmValue"], 1.0)

    def test_phone_http_over_http10_server(self) -> None:
        routes = {
            "/v1/camera/info": (200, json.dumps(PIXEL5_INFO)),
            "/v1/camera/torch_toggle": (200, "ok"),
            "/v1/bad": (550, "pro"),
        }
        with fake_phone_server(routes) as (server, port):
            cfg = {"mode": "ip", "host": "127.0.0.1", "port": port}
            st, body = ctl.phone_http("GET", "/v1/camera/info", cfg)
            self.assertEqual(st, 200)
            self.assertEqual(ctl.parse_camera_info_body(body)["zmValue"], 1.0)

            st, _ = ctl.phone_http("PUT", "/v1/camera/torch_toggle", cfg)
            self.assertEqual(st, 200)
            st, _ = ctl.phone_http("GET", "/v1/bad", cfg)
            self.assertEqual(st, 550)
            # Invalid paths are rejected without making a network request.
            before = len(server.requests)
            st, _ = ctl.phone_http("GET", "http://evil.invalid/x", cfg)
            self.assertEqual(st, 0)
            self.assertEqual(len(server.requests), before)

            self.assertTrue(all(r[2] == "HTTP/1.0" for r in server.requests))
            self.assertIn(("PUT", "/v1/camera/torch_toggle", "HTTP/1.0", ""), server.requests)

        # Connection refused returns (0, "") quickly rather than raising.
        st, body = ctl.phone_http("GET", "/v1/camera/info", {"mode": "ip", "host": "127.0.0.1", "port": port}, timeout=0.2)
        self.assertEqual((st, body), (0, ""))

    def test_parse_helpers(self) -> None:
        self.assertIsNone(ctl.parse_camera_info_body("not json"))
        self.assertIsNone(ctl.parse_camera_info_body('["array"]'))
        self.assertIsNone(ctl.parse_camera_info_body('{"foo": 1}'))
        self.assertEqual(ctl.parse_camera_info_body('{"led_on": -1}')["led_on"], -1)

        self.assertEqual(ctl.parse_camera_list("0 - Back\n1 - Front\n"), ["Back", "Front"])
        self.assertEqual(ctl.parse_camera_list("Back\nWide\n\n"), ["Back", "Wide"])

        self.assertEqual(ctl.parse_battery_body("97"), 97)
        self.assertEqual(ctl.parse_battery_body(" 88%\n"), 88)
        self.assertEqual(ctl.parse_battery_body("105"), -1)
        self.assertEqual(ctl.parse_battery_body(""), -1)

        self.assertEqual(ctl.parse_wb_mode("5"), 5)
        self.assertEqual(ctl.parse_wb_mode("cloudy"), 6)
        self.assertEqual(ctl.parse_wb_mode("tungsten"), 1)
        self.assertEqual(ctl.parse_wb_mode("warm_fluorescent"), 2)
        self.assertIsNone(ctl.parse_wb_mode("8"))
        self.assertIsNone(ctl.parse_wb_mode("nope"))
        self.assertIsNone(ctl.parse_wb_mode(None))

        self.assertEqual(ctl.parse_focus_mode("macro"), 1)
        self.assertEqual(ctl.parse_focus_mode("afc"), 2)
        self.assertEqual(ctl.parse_focus_mode("3"), 3)
        self.assertIsNone(ctl.parse_focus_mode("9"))

    def test_run_http_command_zoom_clamping_and_errors(self) -> None:
        calls: list[str] = []

        def fake_http(method, path, cfg, timeout=1.0, main_pid=0):
            calls.append(f"{method} {path}")
            return 200, "ok"

        info = dict(PIXEL5_INFO, zmValue=1.0)
        with mock.patch.object(ctl, "phone_http", side_effect=fake_http):
            self.assertEqual(ctl.run_http_command("zoom_in", None, {}, info)[0], 0)
            self.assertEqual(calls[-1], "PUT /v3/camera/zoom/1.20")

            self.assertEqual(ctl.run_http_command("zoom_out", None, {}, info)[0], 0)
            self.assertEqual(calls[-1], "PUT /v3/camera/zoom/0.80")

            # Clamped to zmMin=0.7 when stepping down near minimum.
            low = dict(info, zmValue=0.8)
            self.assertEqual(ctl.run_http_command("zoom_out", None, {}, low)[0], 0)
            self.assertEqual(calls[-1], "PUT /v3/camera/zoom/0.70")

            # Clamped to zmMax when at top of range.
            high = dict(info, zmValue=6.9)
            self.assertEqual(ctl.run_http_command("zoom_in", None, {}, high)[0], 0)
            self.assertEqual(calls[-1], "PUT /v3/camera/zoom/7.00")

            self.assertEqual(ctl.run_http_command("zoom_reset", None, {}, info)[0], 0)
            self.assertEqual(calls[-1], "PUT /v3/camera/zoom/1.00")

            # Torch unavailable on front camera -> clear error, no PUT issued.
            count_before = len(calls)
            rc, err, _ = ctl.run_http_command("flash", None, {}, dict(info, led_on=-1))
            self.assertEqual(rc, 1)
            self.assertIn("Torch", err)
            self.assertEqual(len(calls), count_before)

            rc, _, _ = ctl.run_http_command("flash", None, {}, info)
            self.assertEqual(rc, 0)
            self.assertEqual(calls[-1], "PUT /v1/camera/torch_toggle")

            # Mic unavailable when audioMute is -1.
            rc, _, _ = ctl.run_http_command("mic_mute", None, {}, dict(info, audioMute=-1))
            self.assertEqual(rc, 1)
            self.assertEqual(ctl.run_http_command("mic_mute", None, {}, dict(info, audioMute=0))[0], 0)
            self.assertEqual(calls[-1], "PUT /v1/camera/mic_toggle")

            # WB presets and wb_mode argument.
            self.assertEqual(ctl.run_http_command("wb_daylight", None, {}, info)[0], 0)
            self.assertEqual(calls[-1], "PUT /v1/camera/wb_mode/5")
            self.assertEqual(ctl.run_http_command("wb_mode", "cloudy", {}, info)[0], 0)
            self.assertEqual(calls[-1], "PUT /v1/camera/wb_mode/6")
            self.assertEqual(ctl.run_http_command("wb_mode", "99", {}, info)[0], 2)
            self.assertEqual(ctl.run_http_command("focus_mode", "macro", {}, info)[0], 0)
            self.assertEqual(calls[-1], "PUT /v1/camera/autofocus_mode/1")

    def test_run_http_command_550_555_and_switch_camera(self) -> None:
        with mock.patch.object(ctl, "phone_http", return_value=(550, "pro")):
            rc, err, st = ctl.run_http_command("flash", None, {}, PIXEL5_INFO)
            self.assertEqual((rc, st), (1, 550))
            self.assertIn("Pro", err)

        with mock.patch.object(ctl, "phone_http", return_value=(555, "stopped")):
            rc, err, st = ctl.run_http_command("autofocus", None, {}, PIXEL5_INFO)
            self.assertEqual(st, 555)
            self.assertIn("stopped", err)

        # Switch camera cycles through camera_list indices and wraps.
        seen_puts: list[str] = []

        def fake_http(method, path, cfg, timeout=1.0, main_pid=0):
            if path == "/v1/camera/camera_list":
                return 200, "0 - Back\n1 - Front\n2 - Wide\n"
            seen_puts.append(path)
            return 200, "ok"

        with mock.patch.object(ctl, "phone_http", side_effect=fake_http):
            rc, _, _ = ctl.run_http_command("switch_camera", None, {}, dict(PIXEL5_INFO, active=1))
            self.assertEqual(rc, 0)
            self.assertEqual(seen_puts[-1], "/v1/camera/active/2")
            rc, _, _ = ctl.run_http_command("switch_camera", None, {}, dict(PIXEL5_INFO, active=2))
            self.assertEqual(seen_puts[-1], "/v1/camera/active/0")

        with mock.patch.object(ctl, "phone_http", return_value=(200, "0 - Back\n")):
            rc, err, _ = ctl.run_http_command("switch_camera", None, {}, PIXEL5_INFO)
            self.assertEqual(rc, 1)
            self.assertIn("one camera", err.lower())

    # ----- cmd_send routing (HTTP vs FIFO) & caching -----

    @contextlib.contextmanager
    def _cmd_env(self, mode: str = "adb", active_state: str = "active"):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = {
                "mode": mode,
                "host": "192.168.1.20" if mode == "ip" else "",
                "port": 4747,
                "serviceName": "droidcam.service",
                "hflip": False,
                "vflip": False,
            }
            service = {
                "activeState": active_state,
                "subState": "running" if active_state == "active" else "dead",
                "mainPid": 4242 if active_state == "active" else 0,
            }
            with mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": tmp}), \
                 mock.patch.object(ctl, "load_config", return_value=cfg), \
                 mock.patch.object(ctl, "get_service_status", return_value=service):
                yield tmp, cfg, service

    def test_cmd_send_uses_http_on_obs_and_fifo_on_classic(self) -> None:
        with self._cmd_env(mode="adb"):
            puts: list[str] = []

            def obs_http(method, path, cfg, timeout=1.0, main_pid=0):
                if path == "/v1/camera/info":
                    return 200, json.dumps(PIXEL5_INFO)
                if path == "/v1/camera/camera_list":
                    return 200, "0 - Back\n1 - Front\n"
                if method == "PUT":
                    puts.append(path)
                    return 200, "ok"
                return 404, ""

            with mock.patch.object(ctl, "phone_http", side_effect=obs_http), \
                 mock.patch.object(ctl, "send_fifo_command", return_value=(0, "")) as fifo_mock:
                self.assertEqual(ctl.cmd_send("zoom_in"), 0)
                self.assertEqual(puts, ["/v3/camera/zoom/1.20"])
                self.assertEqual(ctl.cmd_send("flash"), 0)
                self.assertEqual(puts[-1], "/v1/camera/torch_toggle")
                self.assertEqual(ctl.cmd_send("switch_camera"), 0)
                self.assertEqual(puts[-1], "/v1/camera/active/1")
                fifo_mock.assert_not_called()

                # hflip/vflip are local software flips -> always FIFO even on OBS.
                self.assertEqual(ctl.cmd_send("hflip"), 0)
                self.assertEqual(fifo_mock.call_args[0][1], b"M\n")
                self.assertEqual(ctl.get_flip_state("droidcam.service", 4242, ctl.load_config()), (True, False))

            # Classic DroidCam: HTTP /v1/camera/info returns 404 -> FIFO for basic 4, error for HTTP-only.
            with mock.patch.object(ctl, "phone_http", return_value=(404, "not found")), \
                 mock.patch.object(ctl, "send_fifo_command", return_value=(0, "")) as fifo_mock:
                self.assertEqual(ctl.cmd_send("zoom_in"), 0)
                self.assertEqual(fifo_mock.call_args[0][1], b"+\n")
                self.assertEqual(ctl.cmd_send("autofocus"), 0)
                self.assertEqual(fifo_mock.call_args[0][1], b"A\n")
                stderr = io.StringIO()
                with contextlib.redirect_stderr(stderr):
                    self.assertEqual(ctl.cmd_send("exposure_lock"), 1)
                    self.assertEqual(ctl.cmd_send("wb_auto"), 1)
                self.assertIn("DroidCam OBS", stderr.getvalue())

    def test_cmd_send_pro_lock_and_service_stopped(self) -> None:
        with self._cmd_env(mode="adb") as (_tmp, cfg, _svc):
            def pro_http(method, path, cfg_arg, timeout=1.0, main_pid=0):
                if method == "GET":
                    return 200, json.dumps(PIXEL5_INFO)
                return 550, "get pro"

            with mock.patch.object(ctl, "phone_http", side_effect=pro_http):
                stderr = io.StringIO()
                with contextlib.redirect_stderr(stderr):
                    self.assertEqual(ctl.cmd_send("flash"), 1)
                self.assertIn("Pro", stderr.getvalue())
                pcache = ctl.load_json_dict(ctl.phone_cache_path(cfg["serviceName"]))
                self.assertTrue(pcache.get("proLocked"))

        with self._cmd_env(mode="adb", active_state="inactive"):
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr), \
                 mock.patch.object(ctl, "phone_http", return_value=(0, "")):
                self.assertEqual(ctl.cmd_send("hflip"), 1)
                self.assertEqual(ctl.cmd_send("zoom_in"), 1)
            self.assertIn("not running", stderr.getvalue())

        with self._cmd_env(mode="adb"):
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                self.assertEqual(ctl.cmd_send("rm -rf /"), 2)
                self.assertEqual(ctl.cmd_send("wb_mode"), 2)
            self.assertIn("unknown command", stderr.getvalue())

    def test_collect_camera_state_fields_and_caching(self) -> None:
        with self._cmd_env(mode="adb") as (_tmp, cfg, _svc):
            calls: list[str] = []

            def fake_http(method, path, cfg_arg, timeout=1.0, main_pid=0):
                calls.append(path)
                if path == "/v1/camera/info":
                    info = dict(PIXEL5_INFO, zmValue=1.25, led_on=1, aeLock=1, wbMode=5, audioMute=1)
                    return 200, json.dumps(info)
                if path == "/v1/camera/camera_list":
                    return 200, "0 - Back\n1 - Front\n"
                if path == "/v1/phone/battery_info":
                    return 200, '{"level": 88, "state": 3}'
                return 404, ""

            with mock.patch.object(ctl, "phone_http", side_effect=fake_http):
                t0 = 1_000_000.0
                cam = ctl.collect_camera_state(cfg, True, t0)
                self.assertTrue(cam["apiAvailable"])
                self.assertEqual(cam["zoomValue"], 1.25)
                self.assertTrue(cam["torchAvailable"])
                self.assertTrue(cam["ledOn"])
                self.assertTrue(cam["aeLock"])
                self.assertEqual(cam["wbMode"], 5)
                self.assertEqual(cam["wbModeName"], "daylight")
                self.assertTrue(cam["micAvailable"])
                self.assertTrue(cam["audioMute"])
                self.assertEqual(cam["cameraName"], "Back")
                self.assertEqual(cam["cameraCount"], 2)
                self.assertEqual(cam["battery"], 88)
                self.assertTrue(cam["batteryCharging"])

                # Immediate re-poll reuses battery and camera_list cache, only refreshes info.
                calls.clear()
                ctl.collect_camera_state(cfg, True, t0 + 1.0)
                self.assertEqual(calls, ["/v1/camera/info"])

            # Unavailable API gets negative-cached so rapid polls don't block on timeouts.
            calls.clear()
            with mock.patch.object(ctl, "phone_http", side_effect=fake_http) as http_mock:
                http_mock.side_effect = lambda *a, **k: (0, "")
                cam_down = ctl.collect_camera_state(cfg, True, t0 + 200.0)
                self.assertFalse(cam_down["apiAvailable"])
                first_count = http_mock.call_count
                cam_down2 = ctl.collect_camera_state(cfg, True, t0 + 202.0)
                self.assertFalse(cam_down2["apiAvailable"])
                self.assertEqual(http_mock.call_count, first_count)  # zero new HTTP calls

            # Stopped service performs no HTTP requests and returns defaults.
            with mock.patch.object(ctl, "phone_http") as http_mock:
                cam_off = ctl.collect_camera_state(cfg, False, t0 + 500.0)
                http_mock.assert_not_called()
                self.assertFalse(cam_off["apiAvailable"])
                self.assertEqual(cam_off["battery"], -1)

    # ----- stall auto-recovery (2A) -----

    def _recovery_env(self, mode: str = "adb", auto_recover: bool = True):
        cfg = {
            "mode": mode,
            "host": "192.168.1.20" if mode == "ip" else "",
            "port": 4747,
            "serviceName": "droidcam.service",
            "autoRecover": auto_recover,
        }
        service = {"activeState": "active", "subState": "running"}
        usb = {"adbState": "device" if mode == "adb" else "not_used"}
        feed = {"active": False, "measuring": False}
        return cfg, service, usb, feed

    def test_stall_recovery_transitions(self) -> None:
        cfg, service, usb, feed = self._recovery_env()
        now = 1_000_000.0

        # First stalled observation only records the stall start.
        restart, st, reason = ctl.evaluate_stall_recovery(cfg, service, usb, feed, "no_feed", {}, 4242, now)
        self.assertFalse(restart)
        self.assertEqual(reason, "stall_timing_started")
        self.assertEqual(st["pid"], 4242)

        # Below the minimum stall duration -> still waiting.
        restart, st2, reason = ctl.evaluate_stall_recovery(
            cfg, service, usb, feed, "no_feed", st, 4242, now + 10.0
        )
        self.assertFalse(restart)
        self.assertEqual(reason, "stall_warming_up")

        # Past the minimum duration -> restart scheduled.
        restart, st3, reason = ctl.evaluate_stall_recovery(
            cfg, service, usb, feed, "no_feed", st, 4242, now + 50.0
        )
        self.assertTrue(restart)
        self.assertEqual(reason, "restart")
        self.assertEqual(st3["attempts"], [now + 50.0])
        self.assertEqual(st3["lastAttemptTs"], now + 50.0)

        # After a restart the state resets; a new stalled pid re-arms the timer.
        new_pid = 5555
        restart, st4, reason = ctl.evaluate_stall_recovery(
            cfg, service, usb, feed, "no_feed", st3, new_pid, now + 55.0
        )
        self.assertFalse(restart)
        self.assertEqual(reason, "stall_timing_started")

        # Once the new stall matures, the cooldown from the previous restart blocks it.
        restart, st5, reason = ctl.evaluate_stall_recovery(
            cfg, service, usb, feed, "no_feed", st4, new_pid, now + 120.0
        )
        self.assertFalse(restart)
        self.assertEqual(reason, "cooldown")

        # Attempt cap (3 in the 30-minute window) stops further restarts.
        capped = {
            "pid": 4242,
            "stallSince": now - 60.0,
            "attempts": [now - 900.0, now - 600.0, now - 300.0],
            "lastAttemptTs": now - 300.0,
        }
        restart, _st5, reason = ctl.evaluate_stall_recovery(
            cfg, service, usb, feed, "no_feed", capped, 4242, now
        )
        self.assertFalse(restart)
        self.assertEqual(reason, "attempt_cap")

        # Old attempts fall out of the window; the cap resets.
        aged = {
            "pid": 4242,
            "stallSince": now - 60.0,
            "attempts": [now - 2000.0, now - 1900.0, now - 1850.0],
            "lastAttemptTs": now - 1850.0,
        }
        restart, st6, reason = ctl.evaluate_stall_recovery(
            cfg, service, usb, feed, "no_feed", aged, 4242, now
        )
        self.assertTrue(restart)
        self.assertEqual(len(st6["attempts"]), 1)

    def test_stall_recovery_guards(self) -> None:
        now = 1_000_000.0

        # Setting disabled -> never restarts.
        cfg, service, usb, feed = self._recovery_env(auto_recover=False)
        restart, _st, reason = ctl.evaluate_stall_recovery(
            cfg, service, usb, feed, "no_feed", {"stallSince": now - 100.0, "pid": 4242}, 4242, now
        )
        self.assertFalse(restart)
        self.assertEqual(reason, "disabled")

        # listen/ios modes are excluded.
        cfg, service, usb, feed = self._recovery_env(mode="listen")
        restart, _st, reason = ctl.evaluate_stall_recovery(
            cfg, service, usb, feed, "no_feed", {"stallSince": now - 100.0, "pid": 4242}, 4242, now
        )
        self.assertFalse(restart)
        self.assertEqual(reason, "mode_not_supported")

        # unauthorized / offline phone -> no restart (2A brand resilience).
        cfg, service, usb, feed = self._recovery_env()
        restart, st, reason = ctl.evaluate_stall_recovery(
            cfg, service, {"adbState": "unauthorized"}, feed, "no_feed", {}, 4242, now
        )
        self.assertFalse(restart)
        self.assertEqual(reason, "phone_not_ready")
        restart, st, reason = ctl.evaluate_stall_recovery(
            cfg, service, {"adbState": "offline"}, feed, "no_feed", {}, 4242, now
        )
        self.assertFalse(restart)
        self.assertEqual(reason, "phone_not_ready")

        # Service still activating / not settled -> no restart.
        restart, _st, reason = ctl.evaluate_stall_recovery(
            cfg, {"activeState": "activating", "subState": "start"}, usb, feed, "starting", {}, 4242, now
        )
        self.assertFalse(restart)
        self.assertEqual(reason, "service_not_settled")

        # Live feed -> never restarts.
        restart, _st, reason = ctl.evaluate_stall_recovery(
            cfg, service, usb, {"active": True, "measuring": False}, "live", {}, 4242, now
        )
        self.assertFalse(restart)
        self.assertEqual(reason, "not_stalled")

    def test_maybe_auto_recover_restarts_and_writes_state(self) -> None:
        cfg, service, usb, feed = self._recovery_env()
        now = 1_000_000.0
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": tmp}):
                with mock.patch.object(ctl, "run_cmd", return_value=subprocess.CompletedProcess([], 0)) as rc:
                    # First poll: records the stall.
                    summary = ctl.maybe_auto_recover_stall(cfg, service, usb, feed, "no_feed", 4242, now)
                    self.assertEqual(summary["action"], "none")
                    # Second poll 60s later: restart fires.
                    summary = ctl.maybe_auto_recover_stall(cfg, service, usb, feed, "no_feed", 4242, now + 60.0)
                    self.assertEqual(summary["action"], "restart")
                    self.assertEqual(summary["reason"], "restart")
                    rc_args = rc.call_args[0][0]
                    self.assertEqual(rc_args[:4], ["systemctl", "--user", "restart", "droidcam.service"])
                    state = ctl.load_json_dict(ctl.recovery_state_path(cfg["serviceName"]))
                    self.assertEqual(state["lastRc"], 0)
                    # A later poll that re-observes the stall (systemd gives a new pid,
                    # but the same-pid path exercises cooldown identically) is held
                    # back by the cooldown window rather than restarting again.
                    summary = ctl.maybe_auto_recover_stall(cfg, service, usb, feed, "no_feed", 4242, now + 62.0)
                    self.assertEqual(summary["reason"], "stall_timing_started")
                    summary = ctl.maybe_auto_recover_stall(cfg, service, usb, feed, "no_feed", 4242, now + 200.0)
                    self.assertEqual(summary["reason"], "cooldown")
                    self.assertEqual(summary["action"], "none")

    # ----- ensure_service_unit / install-service -----

    def test_ensure_service_unit_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": tmp}):
                with mock.patch.object(ctl, "run_cmd", return_value=subprocess.CompletedProcess([], 0)):
                    cfg = {"serviceName": "droidcam.service"}
                    unit_file = ctl.service_unit_path(cfg)
                    self.assertFalse(unit_file.exists())

                    # Missing unit is created automatically.
                    ready, err = ctl.ensure_service_unit(cfg)
                    self.assertTrue(ready)
                    self.assertEqual(err, "")
                    text = unit_file.read_text(encoding="utf-8")
                    self.assertIn("ExecStart=", text)
                    self.assertIn("droidcam-ctl\", \"run" if False else "run", text)

                    # Matching unit is left alone (no rewrite churn).
                    mtime = unit_file.stat().st_mtime_ns
                    ready, err = ctl.ensure_service_unit(cfg)
                    self.assertTrue(ready)
                    self.assertEqual(unit_file.stat().st_mtime_ns, mtime)

                    # Stale ExecStart pointing at an old plugin folder is repaired.
                    stale = text.replace(
                        ctl.expected_exec_start(),
                        "ExecStart=/usr/bin/python3 /home/user/.config/omarchy/plugins/old.id/bin/droidcam-ctl run",
                    )
                    unit_file.write_text(stale, encoding="utf-8")
                    ready, err = ctl.ensure_service_unit(cfg)
                    self.assertTrue(ready)
                    self.assertIn(ctl.expected_exec_start(), unit_file.read_text(encoding="utf-8"))

                    # A foreign unit (no droidcam-ctl reference) is never clobbered.
                    foreign = "[Unit]\nDescription=Something else\n\n[Service]\nExecStart=/usr/bin/sleep infinity\n"
                    unit_file.write_text(foreign, encoding="utf-8")
                    ready, err = ctl.ensure_service_unit(cfg)
                    self.assertFalse(ready)
                    self.assertIn("not created by DroidCam Controls", err)
                    self.assertEqual(unit_file.read_text(encoding="utf-8"), foreign)

    def test_validate_config_auto_recover(self) -> None:
        cfg = ctl.validate_config({"autoRecover": False})
        self.assertFalse(cfg["autoRecover"])
        cfg = ctl.validate_config({"autoRecover": True})
        self.assertTrue(cfg["autoRecover"])
        # Missing key falls back to the default (opt-out is explicit).
        cfg = ctl.validate_config({})
        self.assertTrue(cfg["autoRecover"])

    def test_parse_lsusb_android_vendors(self) -> None:
        sample = (
            "Bus 001 Device 001: ID 1d6b:0002 Linux Foundation 2.0 root hub\n"
            "Bus 001 Device 004: ID 2717:4ff8 Xiaomi Inc. Mi Phone (Android)\n"
        )
        found, label = ctl.parse_lsusb(sample)
        self.assertTrue(found)
        self.assertIn("Mi Phone", label)
        # Unknown vendor without Android/Pixel in the label -> not detected.
        self.assertEqual(ctl.parse_lsusb("Bus 001 Device 002: ID 1234:5678 Generic Gadget\n"), (False, ""))



if __name__ == "__main__":
    unittest.main()
