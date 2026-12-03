"""Unit tests for turnkey Linux offline Wi-Fi hotspot (`./stormlamp hotspot`)."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest

from stormlamp.hotspot import (
    HOTSPOT_CON_NAME,
    HotspotError,
    build_wifi_qr_payload,
    encode_qr_matrix,
    format_hotspot_output,
    hotspot_down,
    hotspot_status,
    hotspot_up,
    render_ascii_qr,
)


def _ok(stdout: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=[], returncode=0, stdout=stdout, stderr="")


def _err(stderr: str = "error", code: int = 1) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=[], returncode=code, stdout="", stderr=stderr)


def test_hotspot_rejects_non_linux_and_missing_nmcli(tmp_path: Path) -> None:
    with pytest.raises(HotspotError, match="Internet Sharing"):
        hotspot_up(platform_name="darwin", state_path=tmp_path / "state.json")

    with pytest.raises(HotspotError, match="Mobile hotspot"):
        hotspot_up(platform_name="win32", state_path=tmp_path / "state.json")

    with pytest.raises(HotspotError, match="nmcli"):
        hotspot_up(
            platform_name="linux",
            which_fn=lambda _: None,
            state_path=tmp_path / "state.json",
        )


def test_hotspot_checks_wifi_device_and_ap_capability(tmp_path: Path) -> None:
    def _runner_no_ap(cmd: Sequence[str]) -> subprocess.CompletedProcess[str]:
        if cmd[:3] == ["nmcli", "-t", "-f"] and cmd[3] == "RUNNING":
            return _ok("running\n")
        if "device" in cmd and "status" in cmd:
            return _ok("eth0:ethernet:connected:Wired\nwlan0:wifi:connected:HomeNet\n")
        if "WIFI-PROPERTIES.AP" in cmd:
            return _ok("WIFI-PROPERTIES.AP:no\n")
        return _ok()

    with pytest.raises(HotspotError, match="Access Point"):
        hotspot_up(
            platform_name="linux",
            which_fn=lambda c: f"/usr/bin/{c}" if c == "nmcli" else None,
            runner=_runner_no_ap,
            state_path=tmp_path / "state.json",
        )

    def _runner_no_wifi(cmd: Sequence[str]) -> subprocess.CompletedProcess[str]:
        if cmd[:3] == ["nmcli", "-t", "-f"] and cmd[3] == "RUNNING":
            return _ok("running\n")
        if "device" in cmd and "status" in cmd:
            return _ok("eth0:ethernet:connected:Wired\n")
        return _ok()

    with pytest.raises(HotspotError, match="No Wi-Fi adapter"):
        hotspot_up(
            platform_name="linux",
            which_fn=lambda c: f"/usr/bin/{c}",
            runner=_runner_no_wifi,
            state_path=tmp_path / "state.json",
        )


def test_hotspot_up_status_down_lifecycle_and_state_restore(tmp_path: Path) -> None:
    calls: list[list[str]] = []
    active = False

    def _runner(cmd: Sequence[str]) -> subprocess.CompletedProcess[str]:
        nonlocal active
        c = list(cmd)
        calls.append(c)
        if c == ["nmcli", "-t", "-f", "RUNNING", "general"]:
            return _ok("running\n")
        if c == ["nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device", "status"]:
            return _ok("wlan0:wifi:connected:Home\\:WiFi\neth0:ethernet:disconnected:--\n")
        if c == ["nmcli", "-t", "-f", "WIFI-PROPERTIES.AP", "device", "show", "wlan0"]:
            return _ok("WIFI-PROPERTIES.AP:yes\n")
        if c == ["nmcli", "connection", "up", HOTSPOT_CON_NAME]:
            active = True
            return _ok("Connection successfully activated\n")
        if c == ["nmcli", "connection", "down", HOTSPOT_CON_NAME]:
            active = False
            return _ok()
        if c == ["nmcli", "-t", "-f", "IP4.ADDRESS", "device", "show", "wlan0"]:
            return _ok("IP4.ADDRESS[1]:10.42.0.1/24\n")
        if c == ["nmcli", "-t", "-f", "NAME,TYPE,DEVICE", "connection", "show", "--active"]:
            return _ok(f"{HOTSPOT_CON_NAME}:802-11-wireless:wlan0\n") if active else _ok("")
        if c == ["nmcli", "-t", "-f", "802-11-wireless.ssid", "connection", "show", HOTSPOT_CON_NAME]:
            return _ok("802-11-wireless.ssid:Stormlamp-Lab\n")
        if c == [
            "nmcli",
            "-t",
            "-f",
            "802-11-wireless-security.key-mgmt",
            "connection",
            "show",
            HOTSPOT_CON_NAME,
        ]:
            return _ok("802-11-wireless-security.key-mgmt:wpa-psk\n")
        return _ok()

    dotenv = tmp_path / ".env"
    dotenv.write_text("BIND_IP=127.0.0.1\n", encoding="utf-8")
    state_file = tmp_path / "hotspot.json"

    st_up = hotspot_up(
        ssid="Stormlamp-Lab",
        password="backup-passphrase",
        dotenv_path=dotenv,
        state_path=state_file,
        platform_name="linux",
        which_fn=lambda c: "/usr/bin/nmcli" if c == "nmcli" else None,
        runner=_runner,
        poll_ip_attempts=1,
        poll_ip_delay_s=0.0,
    )
    assert st_up.active is True
    assert st_up.ifname == "wlan0"
    assert st_up.ssid == "Stormlamp-Lab"
    assert st_up.security == "WPA2-PSK"
    assert st_up.ip_address == "10.42.0.1"
    assert st_up.emergency_url == "http://10.42.0.1:8081/emergency"
    assert st_up.wifi_qr_payload == "WIFI:T:WPA;S:Stormlamp-Lab;P:backup-passphrase;;"
    assert "BIND_IP" in st_up.bind_ip_warning

    saved = json.loads(state_file.read_text(encoding="utf-8"))
    assert saved["previous_connection"] == "Home:WiFi"

    # Rendered output includes SSID, URL, warning, and pure-Python QR blocks
    rendered = format_hotspot_output(
        st_up,
        action="up",
        which_fn=lambda _: None,
        runner=_runner,
    )
    assert "Stormlamp-Lab" in rendered
    assert "http://10.42.0.1:8081/emergency" in rendered
    assert "█" in rendered

    # Status reports ACTIVE and clears BIND_IP warning once BIND_IP=0.0.0.0
    dotenv.write_text("BIND_IP=0.0.0.0\n", encoding="utf-8")
    st_cur = hotspot_status(
        dotenv_path=dotenv,
        state_path=state_file,
        platform_name="linux",
        which_fn=lambda c: "/usr/bin/nmcli" if c == "nmcli" else None,
        runner=_runner,
    )
    assert st_cur.active is True
    assert st_cur.ssid == "Stormlamp-Lab"
    assert st_cur.bind_ip_warning == ""

    # Down tears down hotspot, restores saved previous Wi-Fi profile, removes state file
    st_down = hotspot_down(
        state_path=state_file,
        platform_name="linux",
        which_fn=lambda c: "/usr/bin/nmcli" if c == "nmcli" else None,
        runner=_runner,
    )
    assert st_down.active is False
    assert st_down.restored_connection == "Home:WiFi"
    assert ["nmcli", "connection", "up", "Home:WiFi"] in calls
    assert not state_file.exists()

    # Status now reports INACTIVE
    st_after = hotspot_status(
        dotenv_path=dotenv,
        state_path=state_file,
        platform_name="linux",
        which_fn=lambda c: "/usr/bin/nmcli" if c == "nmcli" else None,
        runner=_runner,
    )
    assert st_after.active is False


def test_hotspot_open_mode_and_permission_error_hint(tmp_path: Path) -> None:
    mod_cmds: list[list[str]] = []

    def _runner_open(cmd: Sequence[str]) -> subprocess.CompletedProcess[str]:
        c = list(cmd)
        if c[:3] == ["nmcli", "connection", "modify"]:
            mod_cmds.append(c)
        if c == ["nmcli", "-t", "-f", "RUNNING", "general"]:
            return _ok("running\n")
        if c == ["nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device", "status"]:
            return _ok("wlp2s0:wifi:disconnected:--\n")
        if c == ["nmcli", "-t", "-f", "WIFI-PROPERTIES.AP", "device", "show", "wlp2s0"]:
            return _ok("WIFI-PROPERTIES.AP:yes\n")
        if c == ["nmcli", "-t", "-f", "IP4.ADDRESS", "device", "show", "wlp2s0"]:
            return _ok("IP4.ADDRESS[1]:10.42.0.1/24\n")
        return _ok()

    st = hotspot_up(
        ssid="Emergency-Library",
        open_network=True,
        ifname="wlp2s0",
        state_path=tmp_path / "state.json",
        platform_name="linux",
        which_fn=lambda c: "/usr/bin/nmcli" if c == "nmcli" else None,
        runner=_runner_open,
        poll_ip_attempts=1,
        poll_ip_delay_s=0.0,
    )
    assert st.security == "open"
    assert st.password == ""
    assert st.wifi_qr_payload == "WIFI:T:nopass;S:Emergency-Library;;"
    assert mod_cmds and "wifi-sec.key-mgmt" not in mod_cmds[0]

    def _runner_denied(cmd: Sequence[str]) -> subprocess.CompletedProcess[str]:
        c = list(cmd)
        if c == ["nmcli", "-t", "-f", "RUNNING", "general"]:
            return _ok("running\n")
        if c == ["nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device", "status"]:
            return _ok("wlan0:wifi:disconnected:--\n")
        if c == ["nmcli", "-t", "-f", "WIFI-PROPERTIES.AP", "device", "show", "wlan0"]:
            return _ok("WIFI-PROPERTIES.AP:yes\n")
        if c[:3] == ["nmcli", "connection", "add"]:
            return _err("Error: Not authorized to control networking.", code=4)
        return _ok()

    with pytest.raises(HotspotError, match=r"sudo \./stormlamp hotspot up"):
        hotspot_up(
            state_path=tmp_path / "state2.json",
            platform_name="linux",
            which_fn=lambda c: "/usr/bin/nmcli" if c == "nmcli" else None,
            runner=_runner_denied,
        )


def test_wifi_qr_escaping_and_matrix_structure() -> None:
    payload = build_wifi_qr_payload("My;WiFi:Net", password='p"a,s\\s123')
    assert payload == r'WIFI:T:WPA;S:My\;WiFi\:Net;P:p\"a\,s\\s123;;'

    matrix = encode_qr_matrix("WIFI:T:WPA;S:Stormlamp;P:stormlamp-offline;;")
    n = len(matrix)
    assert n in {21, 25, 29, 33, 37}
    assert all(len(row) == n for row in matrix)
    # Check 7x7 finder corners are dark on outer ring and center 3x3
    for r0, c0 in ((0, 0), (0, n - 7), (n - 7, 0)):
        assert matrix[r0][c0] is True
        assert matrix[r0 + 3][c0 + 3] is True
        assert matrix[r0 + 1][c0 + 1] is False

    ascii_qr = render_ascii_qr(payload, which_fn=lambda _: None, use_ansi=False)
    assert len(ascii_qr.splitlines()) >= 12
