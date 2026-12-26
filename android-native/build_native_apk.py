#!/usr/bin/env python3
"""Build an unsigned native APK with AndroidX and Firebase via Gradle 8.14.3."""

from __future__ import annotations

import os
import shutil
import struct
import subprocess
import json
import zlib
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent
SDK_DIR = Path.home() / "Library/Android/sdk"
JBR_HOME = Path("/Applications/Android Studio.app/Contents/jbr/Contents/Home")

LIME = (0xDF, 0xFF, 0x00, 0xFF)
INK = (0x07, 0x07, 0x0A, 0xFF)

M_POLY = [
    (398.0, 388.0), (421.0, 388.0), (517.0, 555.0), (613.0, 388.0),
    (636.0, 388.0), (636.0, 615.0), (612.0, 615.0), (612.0, 429.0),
    (529.0, 576.0), (505.0, 576.0), (422.0, 429.0), (422.0, 615.0),
    (398.0, 615.0),
]


def point_in_poly(x: float, y: float, poly) -> bool:
    inside = False
    n = len(poly)
    px1, py1 = poly[0]
    for i in range(1, n + 1):
        px2, py2 = poly[i % n]
        if ((py1 > y) != (py2 > y)) and (x < (px2 - px1) * (y - py1) / (py2 - py1) + px1):
            inside = not inside
        px1, py1 = px2, py2
    return inside


def point_in_monogram(vx: float, vy: float) -> bool:
    if 313.0 <= vx <= 337.0 and 346.0 <= vy <= 688.0:
        return True
    if 697.0 <= vx <= 721.0 and 346.0 <= vy <= 688.0:
        return True
    if 398.0 <= vx <= 636.0 and 388.0 <= vy <= 615.0:
        return point_in_poly(vx, vy, M_POLY)
    return False


def point_in_rrect(vx: float, vy: float, x0: float, y0: float, w: float, h: float, r: float) -> bool:
    if vx < x0 or vx > x0 + w or vy < y0 or vy > y0 + h:
        return False
    cx = min(max(vx, x0 + r), x0 + w - r)
    cy = min(max(vy, y0 + r), y0 + h - r)
    dx = vx - cx
    dy = vy - cy
    return (dx * dx + dy * dy) <= (r * r)


def encode_png_rgba(width: int, height: int, rgba_bytes: bytes) -> bytes:
    raw = bytearray()
    stride = width * 4
    for y in range(height):
        raw.append(0)
        raw.extend(rgba_bytes[y * stride : (y + 1) * stride])

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(raw), 9)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def render_icon_png(size: int, *, mode: str, inset_ratio: float) -> bytes:
    """mode: 'rrect' | 'circle' | 'foreground_only'"""
    ss = 3 if size <= 324 else 2
    buf = bytearray(size * size * 4)
    vb_min = 245.0
    vb_span = 544.0
    pad = size * inset_ratio
    inner = size - 2.0 * pad
    offsets = [(i + 0.5) / ss for i in range(ss)]
    total_samples = ss * ss

    for py in range(size):
        for px in range(size):
            r_acc = g_acc = b_acc = a_acc = 0
            for oy in offsets:
                sy = py + oy
                for ox in offsets:
                    sx = px + ox
                    if sx < pad or sx > size - pad or sy < pad or sy > size - pad:
                        continue
                    nx = (sx - pad) / inner
                    ny = (sy - pad) / inner
                    vx = vb_min + nx * vb_span
                    vy = vb_min + ny * vb_span
                    if mode == "foreground_only":
                        if not point_in_monogram(vx, vy):
                            continue
                        c = INK
                    elif mode == "circle":
                        dx = nx - 0.5
                        dy = ny - 0.5
                        if dx * dx + dy * dy > 0.25:
                            continue
                        c = INK if point_in_monogram(vx, vy) else LIME
                    else:
                        if not point_in_rrect(vx, vy, 245.0, 245.0, 544.0, 544.0, 118.0):
                            continue
                        c = INK if point_in_monogram(vx, vy) else LIME
                    r_acc += c[0]
                    g_acc += c[1]
                    b_acc += c[2]
                    a_acc += 255
            idx = (py * size + px) * 4
            if a_acc == 0:
                buf[idx : idx + 4] = b"\x00\x00\x00\x00"
            elif a_acc == 255 * total_samples:
                buf[idx] = r_acc // total_samples
                buf[idx + 1] = g_acc // total_samples
                buf[idx + 2] = b_acc // total_samples
                buf[idx + 3] = 255
            else:
                alpha = a_acc // total_samples
                vis = a_acc // 255
                buf[idx] = r_acc // vis
                buf[idx + 1] = g_acc // vis
                buf[idx + 2] = b_acc // vis
                buf[idx + 3] = alpha
    return encode_png_rgba(size, size, bytes(buf))


def generate_icons() -> None:
    densities = [
        ("mdpi", 48, 108),
        ("hdpi", 72, 162),
        ("xhdpi", 96, 216),
        ("xxhdpi", 144, 324),
        ("xxxhdpi", 192, 432),
    ]
    for bucket, leg_px, fg_px in densities:
        mdir = PROJECT_DIR / "res" / f"mipmap-{bucket}"
        mdir.mkdir(parents=True, exist_ok=True)
        if not (mdir / "ic_launcher.png").exists():
            (mdir / "ic_launcher.png").write_bytes(render_icon_png(leg_px, mode="rrect", inset_ratio=0.04))
            (mdir / "ic_launcher_round.png").write_bytes(render_icon_png(leg_px, mode="circle", inset_ratio=0.04))
            (mdir / "ic_foreground.png").write_bytes(render_icon_png(fg_px, mode="foreground_only", inset_ratio=0.22))
            print(f"Generated icons for mipmap-{bucket} ({leg_px}px / {fg_px}px)")


def main() -> None:
    config = PROJECT_DIR / "google-services.json"
    if not config.is_file():
        raise SystemExit("Download google-services.json from malesthetic-android-503759 into android-native/.")
    settings = json.loads(config.read_text())
    if settings["project_info"]["project_id"] != "malesthetic-android-503759":
        raise SystemExit("Unexpected Firebase project")
    env = os.environ.copy()
    if SDK_DIR.is_dir():
        env.setdefault("ANDROID_HOME", str(SDK_DIR))
    if JBR_HOME.is_dir():
        env.setdefault("JAVA_HOME", str(JBR_HOME))
    cached = list((Path.home()/".gradle/wrapper/dists").glob("gradle-8.14.3-*/*/gradle-8.14.3/bin/gradle"))
    gradle = env.get("GRADLE_BIN") or (str(cached[0]) if cached else shutil.which("gradle"))
    if not gradle:
        raise SystemExit("Set GRADLE_BIN to the path of Gradle 8.14.3.")
    generate_icons()
    subprocess.run([gradle, "--console=plain", "assembleRelease"], cwd=PROJECT_DIR, env=env, check=True)
    apk = PROJECT_DIR / "build/outputs/apk/release/Malesthetic-release-unsigned.apk"
    print("Unsigned release, use the existing signing certificate:", apk, apk.stat().st_size)


if __name__ == "__main__":
    main()
