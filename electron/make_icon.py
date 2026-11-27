"""Generate the Ruhit 2 tray/app icon (orange orb) without any image library."""

from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

SIZE = 256
OUT = Path(__file__).resolve().parent / "assets"


def pixel(x: int, y: int) -> tuple[int, int, int, int]:
    cx = cy = SIZE / 2
    dx, dy = (x - cx) / cx, (y - cy) / cy
    r = math.hypot(dx, dy)

    # Core orb: bright amber centre fading out.
    core = max(0.0, 1.0 - r / 0.62) ** 1.6
    # Halo ring.
    ring = math.exp(-((r - 0.62) ** 2) / 0.012) * 0.55
    # Outer soft glow.
    glow = max(0.0, 1.0 - r) ** 3 * 0.35

    intensity = min(1.0, core * 1.25 + ring + glow)
    red = int(255 * min(1.0, intensity * 1.0))
    green = int(150 * min(1.0, intensity * 1.05))
    blue = int(48 * min(1.0, intensity * 0.9))
    alpha = int(255 * min(1.0, intensity * 1.15))
    return red, green, blue, alpha


def png_bytes() -> bytes:
    raw = bytearray()
    for y in range(SIZE):
        raw.append(0)  # filter type 0
        for x in range(SIZE):
            raw.extend(pixel(x, y))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", SIZE, SIZE, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
        + chunk(b"IEND", b"")
    )


def ico_bytes(png: bytes) -> bytes:
    """ICO container embedding a PNG (supported on Windows Vista+)."""
    header = struct.pack("<HHH", 0, 1, 1)
    entry = struct.pack("<BBBBHHII", 0, 0, 0, 0, 1, 32, len(png), 22)
    return header + entry + png


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    data = png_bytes()
    (OUT / "icon.png").write_bytes(data)
    (OUT / "icon.ico").write_bytes(ico_bytes(data))
    print(f"wrote {OUT / 'icon.png'} ({len(data)} bytes) and icon.ico")


if __name__ == "__main__":
    main()
