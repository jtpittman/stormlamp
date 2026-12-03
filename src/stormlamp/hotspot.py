"""Turnkey Linux offline Wi-Fi hotspot manager (`./stormlamp hotspot up|down|status`).

Uses host NetworkManager (`nmcli`) with zero third-party Python dependencies so it works
directly on the host (never inside Docker), even when no `.venv` is installed.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

HOTSPOT_CON_NAME = "stormlamp-hotspot"
DEFAULT_HOTSPOT_SSID = "Stormlamp"
DEFAULT_HOTSPOT_PASSWORD = "stormlamp-offline"
DEFAULT_EMERGENCY_PORT = 8081

CommandRunner = Callable[[Sequence[str]], subprocess.CompletedProcess[str]]
WhichFn = Callable[[str], str | None]


class HotspotError(RuntimeError):
    """Actionable host hotspot configuration or NetworkManager error."""


@dataclass(frozen=True, slots=True)
class WifiDevice:
    device: str
    dev_type: str
    state: str
    connection: str


@dataclass(frozen=True, slots=True)
class HotspotStatus:
    active: bool
    connection_name: str
    ifname: str = ""
    ssid: str = ""
    security: str = ""
    password: str = ""
    ip_address: str = ""
    emergency_url: str = ""
    wifi_qr_payload: str = ""
    bind_ip_warning: str = ""
    restored_connection: str = ""


def _default_runner(cmd: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(cmd),
        capture_output=True,
        text=True,
        check=False,
    )


def _default_state_path() -> Path:
    xdg_state = os.environ.get("XDG_STATE_HOME", "").strip()
    base = Path(xdg_state).expanduser() if xdg_state else (Path.home() / ".local" / "state")
    return base / "stormlamp" / "hotspot.json"


def _split_nmcli_terse_line(line: str) -> list[str]:
    """Split a `nmcli -t` colon-delimited line while respecting `\\:` escapes."""
    parts: list[str] = []
    buf: list[str] = []
    escaped = False
    for ch in line:
        if escaped:
            buf.append(ch)
            escaped = False
        elif ch == "\\":
            escaped = True
        elif ch == ":":
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    if escaped:
        buf.append("\\")
    parts.append("".join(buf))
    return parts


def _read_dotenv_var(dotenv_path: Path | None, key: str) -> str:
    env_val = os.environ.get(key, "").strip()
    if env_val:
        return env_val
    if dotenv_path is None or not dotenv_path.is_file():
        return ""
    try:
        lines = dotenv_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    found = ""
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        lhs, _, rhs = line.partition("=")
        if lhs.strip() == key:
            val = rhs.strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in {"'", '"'}:
                val = val[1:-1]
            found = val
    return found


def _check_bind_ip_warning(dotenv_path: Path | None, ip_address: str, port: int) -> str:
    bind_ip = _read_dotenv_var(dotenv_path, "BIND_IP")
    if bind_ip in {"", "127.0.0.1", "localhost", "::1"}:
        return (
            f"Note: BIND_IP is currently '{bind_ip or '127.0.0.1'}' (loopback only). "
            f"Set BIND_IP=0.0.0.0 in .env and run `./stormlamp up` so phones connected to "
            f"this hotspot can reach http://{ip_address}:{port}/emergency."
        )
    return ""


def _require_linux_and_nmcli(
    *,
    platform_name: str | None = None,
    which_fn: WhichFn = shutil.which,
    runner: CommandRunner = _default_runner,
) -> None:
    plat = (platform_name or sys.platform).lower()
    if not plat.startswith("linux"):
        if plat == "darwin":
            raise HotspotError(
                "`./stormlamp hotspot` manages Linux NetworkManager (nmcli). "
                "On macOS, share your local library using System Settings -> General -> "
                "Sharing -> Internet Sharing with BIND_IP=0.0.0.0 in .env."
            )
        raise HotspotError(
            "`./stormlamp hotspot` is supported on Linux hosts with NetworkManager (`nmcli`). "
            "On Windows, enable Settings -> Network & internet -> Mobile hotspot "
            "with BIND_IP=0.0.0.0 in .env."
        )
    if which_fn("nmcli") is None:
        raise HotspotError(
            "NetworkManager (`nmcli`) was not found in PATH. "
            "Install and enable it first (e.g. `sudo apt install network-manager && "
            "sudo systemctl enable --now NetworkManager`)."
        )
    gen = runner(["nmcli", "-t", "-f", "RUNNING", "general"])
    if gen.returncode != 0 or "running" not in gen.stdout.lower():
        detail = (gen.stderr or gen.stdout).strip() or "NetworkManager is not running"
        raise HotspotError(
            f"NetworkManager is not active ({detail}). "
            "Start it with `sudo systemctl enable --now NetworkManager`."
        )


def _list_wifi_devices(runner: CommandRunner) -> list[WifiDevice]:
    proc = runner(["nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device", "status"])
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        raise HotspotError(f"Could not query Wi-Fi devices via nmcli: {detail}")
    devices: list[WifiDevice] = []
    for raw in proc.stdout.splitlines():
        line = raw.strip()
        if not line:
            continue
        cols = _split_nmcli_terse_line(line)
        if len(cols) < 4:
            continue
        if cols[1].strip().lower() == "wifi":
            devices.append(
                WifiDevice(
                    device=cols[0].strip(),
                    dev_type=cols[1].strip(),
                    state=cols[2].strip(),
                    connection=cols[3].strip(),
                )
            )
    return devices


def _select_wifi_device(ifname: str | None, runner: CommandRunner) -> WifiDevice:
    devices = _list_wifi_devices(runner)
    if not devices:
        raise HotspotError(
            "No Wi-Fi adapter detected by NetworkManager. "
            "Connect an AP-capable Wi-Fi adapter and verify with `nmcli device status`."
        )
    if ifname:
        for dev in devices:
            if dev.device == ifname:
                if dev.state.lower() in {"unavailable", "unmanaged"}:
                    raise HotspotError(
                        f"Wi-Fi interface '{ifname}' is currently {dev.state}. "
                        "Make sure Wi-Fi radio is enabled (`nmcli radio wifi on` / `rfkill unblock wifi`) "
                        "and managed by NetworkManager."
                    )
                return dev
        avail = ", ".join(d.device for d in devices)
        raise HotspotError(
            f"Wi-Fi interface '{ifname}' not found. Available Wi-Fi interface(s): {avail}"
        )

    usable = [d for d in devices if d.state.lower() not in {"unavailable", "unmanaged"}]
    if not usable:
        names = ", ".join(f"{d.device} ({d.state})" for d in devices)
        raise HotspotError(
            f"Wi-Fi adapter(s) are not ready: {names}. "
            "Enable Wi-Fi with `nmcli radio wifi on` (and `rfkill unblock wifi` if blocked)."
        )
    return usable[0]


def _check_ap_capability(
    ifname: str,
    *,
    runner: CommandRunner,
    which_fn: WhichFn,
) -> None:
    nm_show = runner(["nmcli", "-t", "-f", "WIFI-PROPERTIES.AP", "device", "show", ifname])
    ap_val = ""
    if nm_show.returncode == 0:
        for raw in nm_show.stdout.splitlines():
            cols = _split_nmcli_terse_line(raw.strip())
            if len(cols) >= 2 and cols[0].strip().upper() == "WIFI-PROPERTIES.AP":
                ap_val = cols[1].strip().lower()
                break
    if ap_val == "yes":
        return
    if ap_val == "no":
        raise HotspotError(
            f"Wi-Fi interface '{ifname}' reports no Access Point (AP) mode support. "
            "Check your driver or attach an AP-capable Linux USB Wi-Fi adapter."
        )
    if which_fn("iw") is not None:
        iw_proc = runner(["iw", "list"])
        if (
            iw_proc.returncode == 0
            and "Supported interface modes" in iw_proc.stdout
            and "* AP" not in iw_proc.stdout
            and "* AP/VLAN" not in iw_proc.stdout
        ):
            raise HotspotError(
                f"Wi-Fi interface '{ifname}' does not list AP mode in `iw list`. "
                "An AP-capable Wi-Fi driver or USB adapter is required for hotspot mode."
            )


def _format_nmcli_error(action: str, proc: subprocess.CompletedProcess[str]) -> HotspotError:
    detail = (proc.stderr or proc.stdout).strip() or f"exit status {proc.returncode}"
    low = detail.lower()
    if any(tok in low for tok in ("not authorized", "permission denied", "insufficient", "polkit")):
        return HotspotError(
            f"Permission denied while {action}: {detail}\n"
            "Try running with sudo: `sudo ./stormlamp hotspot up`"
        )
    return HotspotError(f"Failed while {action}: {detail}")


def _read_device_ipv4(ifname: str, runner: CommandRunner) -> str:
    proc = runner(["nmcli", "-t", "-f", "IP4.ADDRESS", "device", "show", ifname])
    if proc.returncode != 0:
        return ""
    for raw in proc.stdout.splitlines():
        cols = _split_nmcli_terse_line(raw.strip())
        if len(cols) >= 2 and cols[0].upper().startswith("IP4.ADDRESS"):
            addr = cols[1].strip()
            if addr:
                return addr.split("/", 1)[0].strip()
    return ""


def _read_connection_field(con_name: str, field: str, runner: CommandRunner) -> str:
    proc = runner(["nmcli", "-t", "-f", field, "connection", "show", con_name])
    if proc.returncode != 0:
        return ""
    for raw in proc.stdout.splitlines():
        cols = _split_nmcli_terse_line(raw.strip())
        if len(cols) >= 2 and cols[1].strip():
            return cols[1].strip()
    return ""


def _save_state(state_path: Path, data: dict[str, Any]) -> None:
    try:
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass


def _load_state(state_path: Path) -> dict[str, Any]:
    if not state_path.is_file():
        return {}
    try:
        loaded = json.loads(state_path.read_text(encoding="utf-8"))
        return loaded if isinstance(loaded, dict) else {}
    except (OSError, ValueError):
        return {}


def _escape_wifi_qr(value: str) -> str:
    out = value
    for ch in ("\\", ";", ",", ":", '"'):
        out = out.replace(ch, "\\" + ch)
    return out


def build_wifi_qr_payload(ssid: str, *, password: str = "", open_network: bool = False) -> str:
    """Format standard `WIFI:` QR payload recognized by iOS and Android cameras."""
    esc_ssid = _escape_wifi_qr(ssid)
    if open_network or not password:
        return f"WIFI:T:nopass;S:{esc_ssid};;"
    esc_pass = _escape_wifi_qr(password)
    return f"WIFI:T:WPA;S:{esc_ssid};P:{esc_pass};;"


# --- Minimal ISO/IEC 18004 QR Code encoder (Versions 1-6, Level L, Byte mode, 1 RS block) ---
# Used as a zero-dependency fallback when `qrencode` is not installed on the host.

_QR_VER_PARAMS: dict[int, tuple[int, int, tuple[int, ...]]] = {
    # version: (data_codewords, ec_codewords, alignment_centers)
    1: (19, 7, ()),
    2: (34, 10, (6, 18)),
    3: (55, 15, (6, 22)),
    4: (80, 20, (6, 26)),
    5: (108, 26, (6, 30)),
    6: (136, 18, (6, 34)),  # note: v6 has 2 blocks in ISO; kept v1-v5 single-block below
}
_SINGLE_BLOCK_VERSIONS = (1, 2, 3, 4, 5)


def _gf_mul(a: int, b: int) -> int:
    res = 0
    while b:
        if b & 1:
            res ^= a
        a <<= 1
        if a & 0x100:
            a ^= 0x11D
        b >>= 1
    return res


def _rs_encode(data: list[int], ec_count: int) -> list[int]:
    gen = [1]
    alpha_pow = 1
    for _ in range(ec_count):
        nxt = [0] * (len(gen) + 1)
        for i, coeff in enumerate(gen):
            nxt[i] ^= coeff
            nxt[i + 1] ^= _gf_mul(coeff, alpha_pow)
        gen = nxt
        alpha_pow = _gf_mul(alpha_pow, 2)

    rem = list(data) + [0] * ec_count
    for i in range(len(data)):
        factor = rem[i]
        if factor != 0:
            for j in range(1, len(gen)):
                rem[i + j] ^= _gf_mul(gen[j], factor)
    return rem[len(data) :]


def _format_bits_level_l(mask_id: int) -> int:
    # Level L indicator = 0b01; 5-bit payload = (0b01 << 3) | mask_id
    data = (0b01 << 3) | (mask_id & 0x07)
    rem = data << 10
    for shift in range(14, 9, -1):
        if rem & (1 << shift):
            rem ^= 0x537 << (shift - 10)
    return ((data << 10) | rem) ^ 0x5412


def _mask_predicate(mask_id: int, r: int, c: int) -> bool:
    if mask_id == 0:
        return (r + c) % 2 == 0
    if mask_id == 1:
        return r % 2 == 0
    if mask_id == 2:
        return c % 3 == 0
    if mask_id == 3:
        return (r + c) % 3 == 0
    if mask_id == 4:
        return ((r // 2) + (c // 3)) % 2 == 0
    if mask_id == 5:
        return ((r * c) % 2) + ((r * c) % 3) == 0
    if mask_id == 6:
        return (((r * c) % 2) + ((r * c) % 3)) % 2 == 0
    return (((r + c) % 2) + ((r * c) % 3)) % 2 == 0


def _qr_penalty(grid: list[list[bool]]) -> int:
    n = len(grid)
    score = 0
    # Rule 1: runs of 5+ same-color modules
    for line in grid:
        run = 1
        for i in range(1, n):
            if line[i] == line[i - 1]:
                run += 1
            else:
                if run >= 5:
                    score += 3 + (run - 5)
                run = 1
        if run >= 5:
            score += 3 + (run - 5)
    for c in range(n):
        run = 1
        for r in range(1, n):
            if grid[r][c] == grid[r - 1][c]:
                run += 1
            else:
                if run >= 5:
                    score += 3 + (run - 5)
                run = 1
        if run >= 5:
            score += 3 + (run - 5)
    # Rule 2: 2x2 blocks
    for r in range(n - 1):
        for c in range(n - 1):
            v = grid[r][c]
            if v == grid[r][c + 1] == grid[r + 1][c] == grid[r + 1][c + 1]:
                score += 3
    return score


def encode_qr_matrix(payload: str) -> list[list[bool]]:
    """Encode a short UTF-8 string into an ISO/IEC 18004 Level-L QR boolean matrix."""
    raw = payload.encode("utf-8")
    version = 0
    for v in _SINGLE_BLOCK_VERSIONS:
        data_cw, _, _ = _QR_VER_PARAMS[v]
        # 4 bits mode + 8 bits length + 8*len(raw) bits <= data_cw * 8
        if 12 + 8 * len(raw) <= data_cw * 8:
            version = v
            break
    if version == 0:
        raise ValueError("QR payload exceeds Version 5 byte-mode capacity (106 bytes)")

    data_cw, ec_cw, align_centers = _QR_VER_PARAMS[version]
    bits: list[int] = []

    def _push(val: int, width: int) -> None:
        for shift in range(width - 1, -1, -1):
            bits.append((val >> shift) & 1)

    _push(0b0100, 4)  # Byte mode
    _push(len(raw), 8)
    for b in raw:
        _push(b, 8)

    cap_bits = data_cw * 8
    term_len = min(4, cap_bits - len(bits))
    bits.extend([0] * term_len)
    while len(bits) % 8 != 0:
        bits.append(0)

    codewords = [
        int("".join(str(b) for b in bits[i : i + 8]), 2) for i in range(0, len(bits), 8)
    ]
    pad_bytes = (0xEC, 0x11)
    pad_idx = 0
    while len(codewords) < data_cw:
        codewords.append(pad_bytes[pad_idx % 2])
        pad_idx += 1

    full_cw = codewords + _rs_encode(codewords, ec_cw)
    all_bits: list[int] = []
    for cw in full_cw:
        for shift in range(7, -1, -1):
            all_bits.append((cw >> shift) & 1)

    size = 17 + 4 * version
    base: list[list[bool]] = [[False] * size for _ in range(size)]
    reserved: list[list[bool]] = [[False] * size for _ in range(size)]

    def _set_func(r: int, c: int, val: bool) -> None:
        if 0 <= r < size and 0 <= c < size:
            base[r][c] = val
            reserved[r][c] = True

    # Finder patterns + 1-module white separators
    for fr, fc in ((0, 0), (0, size - 7), (size - 7, 0)):
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = fr + dr, fc + dc
                if not (0 <= r < size and 0 <= c < size):
                    continue
                if dr in (-1, 7) or dc in (-1, 7):
                    _set_func(r, c, False)
                elif dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4):
                    _set_func(r, c, True)
                else:
                    _set_func(r, c, False)

    # Alignment patterns (v >= 2)
    for ar in align_centers:
        for ac in align_centers:
            if reserved[ar][ac]:
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    val = max(abs(dr), abs(dc)) != 1
                    _set_func(ar + dr, ac + dc, val)

    # Timing patterns
    for i in range(8, size - 8):
        if not reserved[6][i]:
            _set_func(6, i, i % 2 == 0)
        if not reserved[i][6]:
            _set_func(i, 6, i % 2 == 0)

    # Dark module & reserve format info areas
    _set_func(4 * version + 9, 8, True)
    for i in range(9):
        if i != 6:
            reserved[8][i] = True
            reserved[i][8] = True
    for i in range(size - 8, size):
        reserved[8][i] = True
        reserved[i][8] = True

    # Place data bits in zig-zag order
    bit_i = 0
    col = size - 1
    going_up = True
    while col > 0:
        if col == 6:
            col -= 1
        row_range = range(size - 1, -1, -1) if going_up else range(size)
        for r in row_range:
            for c in (col, col - 1):
                if not reserved[r][c]:
                    val = bool(all_bits[bit_i]) if bit_i < len(all_bits) else False
                    base[r][c] = val
                    bit_i += 1
        col -= 2
        going_up = not going_up

    def _apply_format(grid: list[list[bool]], mask_id: int) -> None:
        fmt = _format_bits_level_l(mask_id)
        f_bits = [(fmt >> (14 - i)) & 1 == 1 for i in range(15)]
        # Top-left around finder
        tl_coords = [
            (8, 0),
            (8, 1),
            (8, 2),
            (8, 3),
            (8, 4),
            (8, 5),
            (8, 7),
            (8, 8),
            (7, 8),
            (5, 8),
            (4, 8),
            (3, 8),
            (2, 8),
            (1, 8),
            (0, 8),
        ]
        for idx, (r, c) in enumerate(tl_coords):
            grid[r][c] = f_bits[idx]
        # Bottom-left (bits 0..6) & top-right (bits 7..14)
        for idx in range(7):
            grid[size - 1 - idx][8] = f_bits[idx]
        for idx in range(8):
            grid[8][size - 8 + idx] = f_bits[7 + idx]

    best_grid: list[list[bool]] | None = None
    best_pen = 10**9
    for mask_id in range(8):
        cand = [row[:] for row in base]
        for r in range(size):
            for c in range(size):
                if not reserved[r][c] and _mask_predicate(mask_id, r, c):
                    cand[r][c] = not cand[r][c]
        _apply_format(cand, mask_id)
        pen = _qr_penalty(cand)
        if pen < best_pen:
            best_pen = pen
            best_grid = cand

    assert best_grid is not None
    return best_grid


def render_ascii_qr(
    payload: str,
    *,
    which_fn: WhichFn = shutil.which,
    runner: CommandRunner = _default_runner,
    use_ansi: bool | None = None,
) -> str:
    """Render a scannable terminal QR code via `qrencode` if installed, else pure-Python UTF-8."""
    if which_fn("qrencode") is not None:
        proc = runner(["qrencode", "-t", "ANSIUTF8", "-m", "1", payload])
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.rstrip("\n")

    try:
        matrix = encode_qr_matrix(payload)
    except ValueError:
        return ""

    border = 2
    size = len(matrix)
    padded: list[list[bool]] = [[False] * (size + 2 * border) for _ in range(border)]
    for row in matrix:
        padded.append(([False] * border) + row + ([False] * border))
    padded.extend([[False] * (size + 2 * border) for _ in range(border)])
    if len(padded) % 2 == 1:
        padded.append([False] * len(padded[0]))

    ansi = sys.stdout.isatty() if use_ansi is None else use_ansi
    lines: list[str] = []
    for r in range(0, len(padded), 2):
        top = padded[r]
        bot = padded[r + 1]
        chars: list[str] = []
        for t, b in zip(top, bot, strict=True):
            # True = dark module, False = light module.
            # With black foreground on white background (ANSI 47;30), `█` is dark and ` ` is light.
            if t and b:
                chars.append("█")
            elif t and not b:
                chars.append("▀")
            elif not t and b:
                chars.append("▄")
            else:
                chars.append(" ")
        row_txt = "".join(chars)
        if ansi:
            lines.append(f"\x1b[47;30m{row_txt}\x1b[0m")
        else:
            lines.append(row_txt)
    return "\n".join(lines)


def hotspot_up(
    *,
    ssid: str = DEFAULT_HOTSPOT_SSID,
    password: str = DEFAULT_HOTSPOT_PASSWORD,
    open_network: bool = False,
    ifname: str | None = None,
    band: str = "bg",
    port: int = DEFAULT_EMERGENCY_PORT,
    dotenv_path: Path | None = None,
    state_path: Path | None = None,
    platform_name: str | None = None,
    which_fn: WhichFn = shutil.which,
    runner: CommandRunner = _default_runner,
    poll_ip_attempts: int = 6,
    poll_ip_delay_s: float = 0.5,
) -> HotspotStatus:
    """Start the Stormlamp offline Wi-Fi AP via NetworkManager (`nmcli`)."""
    clean_ssid = ssid.strip()
    if not clean_ssid or len(clean_ssid.encode("utf-8")) > 32:
        raise HotspotError("SSID must be 1 to 32 UTF-8 bytes.")
    if not open_network and (len(password) < 8 or len(password) > 63):
        raise HotspotError(
            "WPA2 passphrase must be 8 to 63 characters "
            "(or pass `--open` for an open emergency hotspot)."
        )
    if band not in {"bg", "a"}:
        raise HotspotError("Wi-Fi band must be 'bg' (2.4 GHz, widest device support) or 'a' (5 GHz).")

    _require_linux_and_nmcli(platform_name=platform_name, which_fn=which_fn, runner=runner)
    dev = _select_wifi_device(ifname, runner)
    _check_ap_capability(dev.device, runner=runner, which_fn=which_fn)

    st_path = state_path or _default_state_path()
    prev_state = _load_state(st_path)
    prev_con = (
        dev.connection
        if dev.connection and dev.connection not in {"--", HOTSPOT_CON_NAME}
        else str(prev_state.get("previous_connection") or "")
    )

    # Clean up any previous stormlamp-hotspot profile before recreating cleanly
    runner(["nmcli", "connection", "down", HOTSPOT_CON_NAME])
    runner(["nmcli", "connection", "delete", HOTSPOT_CON_NAME])

    add_proc = runner(
        [
            "nmcli",
            "connection",
            "add",
            "type",
            "wifi",
            "ifname",
            dev.device,
            "con-name",
            HOTSPOT_CON_NAME,
            "autoconnect",
            "no",
            "ssid",
            clean_ssid,
        ]
    )
    if add_proc.returncode != 0:
        raise _format_nmcli_error("creating hotspot profile", add_proc)

    mod_cmd = [
        "nmcli",
        "connection",
        "modify",
        HOTSPOT_CON_NAME,
        "802-11-wireless.mode",
        "ap",
        "802-11-wireless.band",
        band,
        "ipv4.method",
        "shared",
        "ipv6.method",
        "ignore",
    ]
    if not open_network:
        mod_cmd.extend(["wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.psk", password])

    mod_proc = runner(mod_cmd)
    if mod_proc.returncode != 0:
        runner(["nmcli", "connection", "delete", HOTSPOT_CON_NAME])
        raise _format_nmcli_error("configuring AP mode", mod_proc)

    up_proc = runner(["nmcli", "connection", "up", HOTSPOT_CON_NAME])
    if up_proc.returncode != 0:
        runner(["nmcli", "connection", "delete", HOTSPOT_CON_NAME])
        raise _format_nmcli_error("starting hotspot", up_proc)

    ip_addr = ""
    for attempt in range(max(1, poll_ip_attempts)):
        ip_addr = _read_device_ipv4(dev.device, runner)
        if ip_addr:
            break
        if attempt + 1 < poll_ip_attempts and poll_ip_delay_s > 0:
            time.sleep(poll_ip_delay_s)
    if not ip_addr:
        ip_addr = "10.42.0.1"

    _save_state(
        st_path,
        {
            "ifname": dev.device,
            "previous_connection": prev_con,
            "ssid": clean_ssid,
            "open": open_network,
            "port": port,
            "created_at": dt.datetime.now(dt.UTC).isoformat(),
        },
    )

    emergency_url = f"http://{ip_addr}:{port}/emergency"
    qr_payload = build_wifi_qr_payload(
        clean_ssid,
        password="" if open_network else password,
        open_network=open_network,
    )
    bind_warn = _check_bind_ip_warning(dotenv_path, ip_addr, port)

    return HotspotStatus(
        active=True,
        connection_name=HOTSPOT_CON_NAME,
        ifname=dev.device,
        ssid=clean_ssid,
        security="open" if open_network else "WPA2-PSK",
        password="" if open_network else password,
        ip_address=ip_addr,
        emergency_url=emergency_url,
        wifi_qr_payload=qr_payload,
        bind_ip_warning=bind_warn,
    )


def hotspot_down(
    *,
    ifname: str | None = None,
    state_path: Path | None = None,
    platform_name: str | None = None,
    which_fn: WhichFn = shutil.which,
    runner: CommandRunner = _default_runner,
) -> HotspotStatus:
    """Tear down the Stormlamp Wi-Fi hotspot and restore prior Wi-Fi networking."""
    _require_linux_and_nmcli(platform_name=platform_name, which_fn=which_fn, runner=runner)
    st_path = state_path or _default_state_path()
    saved = _load_state(st_path)
    target_if = ifname or str(saved.get("ifname") or "")
    prev_con = str(saved.get("previous_connection") or "")

    down_proc = runner(["nmcli", "connection", "down", HOTSPOT_CON_NAME])
    del_proc = runner(["nmcli", "connection", "delete", HOTSPOT_CON_NAME])
    if (
        down_proc.returncode != 0
        and del_proc.returncode != 0
        and any(
            tok in (del_proc.stderr or del_proc.stdout).lower()
            for tok in ("not authorized", "permission denied", "insufficient", "polkit")
        )
    ):
        raise _format_nmcli_error("stopping hotspot", del_proc)

    restored = ""
    if prev_con and prev_con != HOTSPOT_CON_NAME:
        up_prev = runner(["nmcli", "connection", "up", prev_con])
        if up_prev.returncode == 0:
            restored = prev_con
    elif target_if:
        runner(["nmcli", "device", "connect", target_if])

    with contextlib.suppress(OSError):
        st_path.unlink(missing_ok=True)

    return HotspotStatus(
        active=False,
        connection_name=HOTSPOT_CON_NAME,
        ifname=target_if,
        restored_connection=restored,
    )


def hotspot_status(
    *,
    port: int = DEFAULT_EMERGENCY_PORT,
    dotenv_path: Path | None = None,
    state_path: Path | None = None,
    platform_name: str | None = None,
    which_fn: WhichFn = shutil.which,
    runner: CommandRunner = _default_runner,
) -> HotspotStatus:
    """Inspect whether the Stormlamp Wi-Fi hotspot is currently active."""
    _require_linux_and_nmcli(platform_name=platform_name, which_fn=which_fn, runner=runner)
    st_path = state_path or _default_state_path()
    saved = _load_state(st_path)
    eff_port = int(saved.get("port") or port)

    act_proc = runner(["nmcli", "-t", "-f", "NAME,TYPE,DEVICE", "connection", "show", "--active"])
    if act_proc.returncode != 0:
        raise _format_nmcli_error("checking hotspot status", act_proc)

    active_dev = ""
    for raw in act_proc.stdout.splitlines():
        cols = _split_nmcli_terse_line(raw.strip())
        if len(cols) >= 3 and cols[0].strip() == HOTSPOT_CON_NAME:
            active_dev = cols[2].strip()
            break

    if not active_dev:
        return HotspotStatus(active=False, connection_name=HOTSPOT_CON_NAME)

    ssid = (
        _read_connection_field(HOTSPOT_CON_NAME, "802-11-wireless.ssid", runner)
        or str(saved.get("ssid") or DEFAULT_HOTSPOT_SSID)
    )
    key_mgmt = _read_connection_field(
        HOTSPOT_CON_NAME, "802-11-wireless-security.key-mgmt", runner
    )
    is_open = not bool(key_mgmt)
    ip_addr = _read_device_ipv4(active_dev, runner) or "10.42.0.1"
    emergency_url = f"http://{ip_addr}:{eff_port}/emergency"
    bind_warn = _check_bind_ip_warning(dotenv_path, ip_addr, eff_port)

    return HotspotStatus(
        active=True,
        connection_name=HOTSPOT_CON_NAME,
        ifname=active_dev,
        ssid=ssid,
        security="open" if is_open else "WPA2-PSK",
        ip_address=ip_addr,
        emergency_url=emergency_url,
        bind_ip_warning=bind_warn,
    )


def format_hotspot_output(
    st: HotspotStatus,
    *,
    action: str,
    which_fn: WhichFn = shutil.which,
    runner: CommandRunner = _default_runner,
) -> str:
    """Format human-friendly terminal output (with Wi-Fi QR code on `up`)."""
    lines: list[str] = []
    if action == "up":
        lines.append("Stormlamp offline Wi-Fi hotspot is LIVE.")
        lines.append("")
        lines.append(f"  Wi-Fi Name (SSID):  {st.ssid}")
        if st.security == "open":
            lines.append("  Security:           Open (no password)")
        else:
            lines.append(f"  Passphrase (WPA2):  {st.password}")
        lines.append(f"  Interface / IP:     {st.ifname} ({st.ip_address})")
        lines.append("")
        lines.append(f"  Emergency Portal:   {st.emergency_url}")
        lines.append(f"  Offline Maps:       {st.emergency_url.removesuffix('/emergency')}/maps")
        lines.append(f"  Kiwix Archives:     {st.emergency_url.removesuffix('/emergency')}/kiwix/")
        if st.bind_ip_warning:
            lines.append("")
            lines.append(f"  {st.bind_ip_warning}")
        if st.wifi_qr_payload:
            qr = render_ascii_qr(st.wifi_qr_payload, which_fn=which_fn, runner=runner)
            if qr:
                lines.append("")
                lines.append("Scan to join Wi-Fi from a phone or tablet:")
                lines.append(qr)
        lines.append("")
        lines.append("Stop the hotspot and restore normal Wi-Fi anytime with:")
        lines.append("  ./stormlamp hotspot down")
    elif action == "down":
        lines.append("Stormlamp offline Wi-Fi hotspot stopped.")
        if st.restored_connection:
            lines.append(f"  Restored Wi-Fi connection: {st.restored_connection}")
        elif st.ifname:
            lines.append(f"  Wi-Fi interface {st.ifname} returned to normal client mode.")
    else:
        if st.active:
            lines.append("Stormlamp offline Wi-Fi hotspot: ACTIVE")
            lines.append(f"  SSID:             {st.ssid} ({st.security})")
            lines.append(f"  Interface / IP:   {st.ifname} ({st.ip_address})")
            lines.append(f"  Emergency Portal: {st.emergency_url}")
            if st.bind_ip_warning:
                lines.append(f"  {st.bind_ip_warning}")
        else:
            lines.append("Stormlamp offline Wi-Fi hotspot: INACTIVE")
            lines.append("  Start with: ./stormlamp hotspot up")
    return "\n".join(lines) + "\n"


def add_hotspot_subparser(subparsers: Any) -> None:
    """Attach the `hotspot` command tree to an argparse subparsers object."""
    p_hs = subparsers.add_parser(
        "hotspot",
        help="Start, stop, or inspect a turnkey Linux offline Wi-Fi hotspot via NetworkManager (nmcli)",
    )
    hs_sub = p_hs.add_subparsers(dest="hotspot_action", required=True)

    p_up = hs_sub.add_parser("up", help="Start an offline Wi-Fi hotspot for phones and tablets")
    p_up.add_argument(
        "--ssid",
        type=str,
        default=os.environ.get("STORMLAMP_HOTSPOT_SSID", DEFAULT_HOTSPOT_SSID),
        help=f"Wi-Fi network name (default: {DEFAULT_HOTSPOT_SSID})",
    )
    p_up.add_argument(
        "--password",
        type=str,
        default=os.environ.get("STORMLAMP_HOTSPOT_PASSWORD", DEFAULT_HOTSPOT_PASSWORD),
        help=f"WPA2 passphrase, 8-63 chars (default: {DEFAULT_HOTSPOT_PASSWORD})",
    )
    p_up.add_argument(
        "--open",
        action="store_true",
        dest="open_network",
        help="Broadcast an open (passwordless) emergency Wi-Fi hotspot",
    )
    p_up.add_argument(
        "--ifname",
        type=str,
        default=None,
        help="Optional Linux Wi-Fi interface name (e.g. wlan0); auto-detected by default",
    )
    p_up.add_argument(
        "--band",
        choices=["bg", "a"],
        default="bg",
        help="Wi-Fi band: 'bg' (2.4 GHz, widest compatibility, default) or 'a' (5 GHz)",
    )
    p_up.add_argument(
        "--port",
        type=int,
        default=DEFAULT_EMERGENCY_PORT,
        help=f"Emergency HTTP port to show in LAN URL (default: {DEFAULT_EMERGENCY_PORT})",
    )
    p_up.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output")

    p_down = hs_sub.add_parser(
        "down", help="Stop the Stormlamp hotspot and restore normal Wi-Fi networking"
    )
    p_down.add_argument(
        "--ifname",
        type=str,
        default=None,
        help="Optional Wi-Fi interface to reconnect if no prior profile was saved",
    )
    p_down.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output")

    p_stat = hs_sub.add_parser("status", help="Show whether the Stormlamp hotspot is active")
    p_stat.add_argument(
        "--port",
        type=int,
        default=DEFAULT_EMERGENCY_PORT,
        help=f"Emergency HTTP port to show in LAN URL (default: {DEFAULT_EMERGENCY_PORT})",
    )
    p_stat.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output")


def run_hotspot_args(args: argparse.Namespace, *, dotenv_path: Path | None = None) -> int:
    """Execute parsed `hotspot` CLI arguments and write formatted output to stdout/stderr."""
    action = str(getattr(args, "hotspot_action", ""))
    eff_dotenv = dotenv_path
    if eff_dotenv is None:
        cand = Path.cwd() / ".env"
        if cand.is_file():
            eff_dotenv = cand
    try:
        if action == "up":
            st = hotspot_up(
                ssid=str(args.ssid),
                password=str(args.password),
                open_network=bool(args.open_network),
                ifname=args.ifname,
                band=str(args.band),
                port=int(args.port),
                dotenv_path=eff_dotenv,
            )
        elif action == "down":
            st = hotspot_down(ifname=args.ifname)
        elif action == "status":
            st = hotspot_status(port=int(args.port), dotenv_path=eff_dotenv)
        else:
            raise HotspotError(f"Unsupported hotspot action: {action!r}")
    except HotspotError as exc:
        sys.stderr.write(f"ERROR: {exc}\n")
        return 1

    if getattr(args, "as_json", False):
        sys.stdout.write(json.dumps(asdict(st), indent=2) + "\n")
    else:
        sys.stdout.write(format_hotspot_output(st, action=action))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="stormlamp hotspot",
        description="Turnkey Linux offline Wi-Fi hotspot manager via NetworkManager (nmcli)",
    )
    hs_sub = parser.add_subparsers(dest="hotspot_action", required=True)

    p_up = hs_sub.add_parser("up", help="Start an offline Wi-Fi hotspot")
    p_up.add_argument(
        "--ssid",
        type=str,
        default=os.environ.get("STORMLAMP_HOTSPOT_SSID", DEFAULT_HOTSPOT_SSID),
    )
    p_up.add_argument(
        "--password",
        type=str,
        default=os.environ.get("STORMLAMP_HOTSPOT_PASSWORD", DEFAULT_HOTSPOT_PASSWORD),
    )
    p_up.add_argument("--open", action="store_true", dest="open_network")
    p_up.add_argument("--ifname", type=str, default=None)
    p_up.add_argument("--band", choices=["bg", "a"], default="bg")
    p_up.add_argument("--port", type=int, default=DEFAULT_EMERGENCY_PORT)
    p_up.add_argument("--json", action="store_true", dest="as_json")

    p_down = hs_sub.add_parser("down", help="Stop the hotspot and restore normal Wi-Fi")
    p_down.add_argument("--ifname", type=str, default=None)
    p_down.add_argument("--json", action="store_true", dest="as_json")

    p_stat = hs_sub.add_parser("status", help="Show hotspot status")
    p_stat.add_argument("--port", type=int, default=DEFAULT_EMERGENCY_PORT)
    p_stat.add_argument("--json", action="store_true", dest="as_json")

    args = parser.parse_args(list(argv) if argv is not None else None)
    return run_hotspot_args(args)


if __name__ == "__main__":
    raise SystemExit(main())
