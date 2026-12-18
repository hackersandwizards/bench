"""Cookie extraction, merging, Chromium v24 crypto, and Playwright export.

Runs both locally (imported by bench-migrate and bench-browser-profile) and on
the remote migration target via `python3 -I -c "<source>" --apply-stdin` with
zero external dependencies.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import signal
import sqlite3
import struct
import subprocess as sp
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

UNIX_TO_WEBKIT = 11_644_473_600
COCOA_TO_UNIX = 978_307_200
COCOA_TO_WEBKIT = UNIX_TO_WEBKIT + COCOA_TO_UNIX

LINUX_ITERATIONS = 1
MACOS_ITERATIONS = 1003
LINUX_MOCK_PASSWORD = b"peanuts"
MACOS_MOCK_PASSWORD = b"mock_password"
MOCK_PASSWORD = LINUX_MOCK_PASSWORD
CHROMIUM_SALT = b"saltysalt"
CHROMIUM_IV = b" " * 16


def mock_crypto_params(platform_name: str | None = None) -> tuple[bytes, int]:
    plat = sys.platform if platform_name is None else platform_name
    if plat == "darwin":
        return MACOS_MOCK_PASSWORD, MACOS_ITERATIONS
    return LINUX_MOCK_PASSWORD, LINUX_ITERATIONS

CHROMIUM_V24_DDL = """
CREATE TABLE cookies(
    creation_utc INTEGER NOT NULL,
    host_key TEXT NOT NULL,
    top_frame_site_key TEXT NOT NULL,
    name TEXT NOT NULL,
    value TEXT NOT NULL,
    encrypted_value BLOB NOT NULL,
    path TEXT NOT NULL,
    expires_utc INTEGER NOT NULL,
    is_secure INTEGER NOT NULL,
    is_httponly INTEGER NOT NULL,
    last_access_utc INTEGER NOT NULL,
    has_expires INTEGER NOT NULL,
    is_persistent INTEGER NOT NULL,
    priority INTEGER NOT NULL,
    samesite INTEGER NOT NULL,
    source_scheme INTEGER NOT NULL,
    source_port INTEGER NOT NULL,
    last_update_utc INTEGER NOT NULL,
    source_type INTEGER NOT NULL,
    has_cross_site_ancestor INTEGER NOT NULL
);
CREATE UNIQUE INDEX cookies_unique_index ON cookies(
    host_key, top_frame_site_key, has_cross_site_ancestor,
    name, path, source_scheme, source_port
);
CREATE TABLE meta(key LONGVARCHAR NOT NULL UNIQUE PRIMARY KEY, value LONGVARCHAR);
"""

COOKIE_COLUMNS = (
    "creation_utc",
    "host_key",
    "top_frame_site_key",
    "name",
    "value",
    "encrypted_value",
    "path",
    "expires_utc",
    "is_secure",
    "is_httponly",
    "last_access_utc",
    "has_expires",
    "is_persistent",
    "priority",
    "samesite",
    "source_scheme",
    "source_port",
    "last_update_utc",
    "source_type",
    "has_cross_site_ancestor",
)

COLUMN_DEFAULTS: dict[str, Any] = {
    "creation_utc": 0,
    "host_key": "",
    "top_frame_site_key": "",
    "name": "",
    "value": "",
    "encrypted_value": b"",
    "path": "/",
    "expires_utc": 0,
    "is_secure": 0,
    "is_httponly": 0,
    "last_access_utc": 0,
    "has_expires": 0,
    "is_persistent": 0,
    "priority": 1,
    "samesite": -1,
    "source_scheme": 2,
    "source_port": 443,
    "last_update_utc": 0,
    "source_type": 0,
    "has_cross_site_ancestor": 1,
}


class CookieError(RuntimeError):
    """Base error for cookie migration operations."""


class CookieCryptoError(CookieError):
    """Raised when cookie decryption or integrity verification fails."""


class ProfileLockedError(CookieError):
    """Raised when a target browser holds the profile open."""


# ---------------------------------------------------------------------------
# Pure-Python AES-128-CBC (FIPS-197) — zero external dependencies for python3 -I
# ---------------------------------------------------------------------------

_SBOX = (
    0x63, 0x7C, 0x77, 0x7B, 0xF2, 0x6B, 0x6F, 0xC5, 0x30, 0x01, 0x67, 0x2B, 0xFE, 0xD7, 0xAB, 0x76,
    0xCA, 0x82, 0xC9, 0x7D, 0xFA, 0x59, 0x47, 0xF0, 0xAD, 0xD4, 0xA2, 0xAF, 0x9C, 0xA4, 0x72, 0xC0,
    0xB7, 0xFD, 0x93, 0x26, 0x36, 0x3F, 0xF7, 0xCC, 0x34, 0xA5, 0xE5, 0xF1, 0x71, 0xD8, 0x31, 0x15,
    0x04, 0xC7, 0x23, 0xC3, 0x18, 0x96, 0x05, 0x9A, 0x07, 0x12, 0x80, 0xE2, 0xEB, 0x27, 0xB2, 0x75,
    0x09, 0x83, 0x2C, 0x1A, 0x1B, 0x6E, 0x5A, 0xA0, 0x52, 0x3B, 0xD6, 0xB3, 0x29, 0xE3, 0x2F, 0x84,
    0x53, 0xD1, 0x00, 0xED, 0x20, 0xFC, 0xB1, 0x5B, 0x6A, 0xCB, 0xBE, 0x39, 0x4A, 0x4C, 0x58, 0xCF,
    0xD0, 0xEF, 0xAA, 0xFB, 0x43, 0x4D, 0x33, 0x85, 0x45, 0xF9, 0x02, 0x7F, 0x50, 0x3C, 0x9F, 0xA8,
    0x51, 0xA3, 0x40, 0x8F, 0x92, 0x9D, 0x38, 0xF5, 0xBC, 0xB6, 0xDA, 0x21, 0x10, 0xFF, 0xF3, 0xD2,
    0xCD, 0x0C, 0x13, 0xEC, 0x5F, 0x97, 0x44, 0x17, 0xC4, 0xA7, 0x7E, 0x3D, 0x64, 0x5D, 0x19, 0x73,
    0x60, 0x81, 0x4F, 0xDC, 0x22, 0x2A, 0x90, 0x88, 0x46, 0xEE, 0xB8, 0x14, 0xDE, 0x5E, 0x0B, 0xDB,
    0xE0, 0x32, 0x3A, 0x0A, 0x49, 0x06, 0x24, 0x5C, 0xC2, 0xD3, 0xAC, 0x62, 0x91, 0x95, 0xE4, 0x79,
    0xE7, 0xC8, 0x37, 0x6D, 0x8D, 0xD5, 0x4E, 0xA9, 0x6C, 0x56, 0xF4, 0xEA, 0x65, 0x7A, 0xAE, 0x08,
    0xBA, 0x78, 0x25, 0x2E, 0x1C, 0xA6, 0xB4, 0xC6, 0xE8, 0xDD, 0x74, 0x1F, 0x4B, 0xBD, 0x8B, 0x8A,
    0x70, 0x3E, 0xB5, 0x66, 0x48, 0x03, 0xF6, 0x0E, 0x61, 0x35, 0x57, 0xB9, 0x86, 0xC1, 0x1D, 0x9E,
    0xE1, 0xF8, 0x98, 0x11, 0x69, 0xD9, 0x8E, 0x94, 0x9B, 0x1E, 0x87, 0xE9, 0xCE, 0x55, 0x28, 0xDF,
    0x8C, 0xA1, 0x89, 0x0D, 0xBF, 0xE6, 0x42, 0x68, 0x41, 0x99, 0x2D, 0x0F, 0xB0, 0x54, 0xBB, 0x16,
)

_INV_SBOX = tuple(
    next(i for i, v in enumerate(_SBOX) if v == x) for x in range(256)
)
_RCON = (0x00, 0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1B, 0x36)


def _gmul(a: int, b: int) -> int:
    p = 0
    for _ in range(8):
        if b & 1:
            p ^= a
        hi = a & 0x80
        a = (a << 1) & 0xFF
        if hi:
            a ^= 0x1B
        b >>= 1
    return p


_MUL2 = tuple(_gmul(i, 2) for i in range(256))
_MUL3 = tuple(_gmul(i, 3) for i in range(256))
_MUL9 = tuple(_gmul(i, 9) for i in range(256))
_MUL11 = tuple(_gmul(i, 11) for i in range(256))
_MUL13 = tuple(_gmul(i, 13) for i in range(256))
_MUL14 = tuple(_gmul(i, 14) for i in range(256))


def _expand_key_128(key: bytes) -> tuple[tuple[int, ...], ...]:
    if len(key) != 16:
        raise ValueError("AES-128 requires a 16-byte key")
    w = list(key)
    for r in range(1, 11):
        t0, t1, t2, t3 = w[-4], w[-3], w[-2], w[-1]
        t0, t1, t2, t3 = _SBOX[t1] ^ _RCON[r], _SBOX[t2], _SBOX[t3], _SBOX[t0]
        for i in range(4):
            base = len(w) - 16
            if i == 0:
                w.extend((w[base] ^ t0, w[base + 1] ^ t1, w[base + 2] ^ t2, w[base + 3] ^ t3))
            else:
                w.extend(
                    (
                        w[base] ^ w[-4],
                        w[base + 1] ^ w[-3],
                        w[base + 2] ^ w[-2],
                        w[base + 3] ^ w[-1],
                    )
                )
    return tuple(tuple(w[i : i + 16]) for i in range(0, 176, 16))


def _encrypt_block(block: bytes | list[int], rks: tuple[tuple[int, ...], ...]) -> bytes:
    rk0 = rks[0]
    s0 = block[0] ^ rk0[0]
    s1 = block[1] ^ rk0[1]
    s2 = block[2] ^ rk0[2]
    s3 = block[3] ^ rk0[3]
    s4 = block[4] ^ rk0[4]
    s5 = block[5] ^ rk0[5]
    s6 = block[6] ^ rk0[6]
    s7 = block[7] ^ rk0[7]
    s8 = block[8] ^ rk0[8]
    s9 = block[9] ^ rk0[9]
    s10 = block[10] ^ rk0[10]
    s11 = block[11] ^ rk0[11]
    s12 = block[12] ^ rk0[12]
    s13 = block[13] ^ rk0[13]
    s14 = block[14] ^ rk0[14]
    s15 = block[15] ^ rk0[15]
    sb, m2, m3 = _SBOX, _MUL2, _MUL3
    for r in range(1, 10):
        rk = rks[r]
        # SubBytes + ShiftRows
        a0, a1, a2, a3 = sb[s0], sb[s5], sb[s10], sb[s15]
        b0, b1, b2, b3 = sb[s4], sb[s9], sb[s14], sb[s3]
        c0, c1, c2, c3 = sb[s8], sb[s13], sb[s2], sb[s7]
        d0, d1, d2, d3 = sb[s12], sb[s1], sb[s6], sb[s11]
        # MixColumns + AddRoundKey
        s0 = m2[a0] ^ m3[a1] ^ a2 ^ a3 ^ rk[0]
        s1 = a0 ^ m2[a1] ^ m3[a2] ^ a3 ^ rk[1]
        s2 = a0 ^ a1 ^ m2[a2] ^ m3[a3] ^ rk[2]
        s3 = m3[a0] ^ a1 ^ a2 ^ m2[a3] ^ rk[3]
        s4 = m2[b0] ^ m3[b1] ^ b2 ^ b3 ^ rk[4]
        s5 = b0 ^ m2[b1] ^ m3[b2] ^ b3 ^ rk[5]
        s6 = b0 ^ b1 ^ m2[b2] ^ m3[b3] ^ rk[6]
        s7 = m3[b0] ^ b1 ^ b2 ^ m2[b3] ^ rk[7]
        s8 = m2[c0] ^ m3[c1] ^ c2 ^ c3 ^ rk[8]
        s9 = c0 ^ m2[c1] ^ m3[c2] ^ c3 ^ rk[9]
        s10 = c0 ^ c1 ^ m2[c2] ^ m3[c3] ^ rk[10]
        s11 = m3[c0] ^ c1 ^ c2 ^ m2[c3] ^ rk[11]
        s12 = m2[d0] ^ m3[d1] ^ d2 ^ d3 ^ rk[12]
        s13 = d0 ^ m2[d1] ^ m3[d2] ^ d3 ^ rk[13]
        s14 = d0 ^ d1 ^ m2[d2] ^ m3[d3] ^ rk[14]
        s15 = m3[d0] ^ d1 ^ d2 ^ m2[d3] ^ rk[15]
    rk = rks[10]
    return bytes(
        (
            sb[s0] ^ rk[0], sb[s5] ^ rk[1], sb[s10] ^ rk[2], sb[s15] ^ rk[3],
            sb[s4] ^ rk[4], sb[s9] ^ rk[5], sb[s14] ^ rk[6], sb[s3] ^ rk[7],
            sb[s8] ^ rk[8], sb[s13] ^ rk[9], sb[s2] ^ rk[10], sb[s7] ^ rk[11],
            sb[s12] ^ rk[12], sb[s1] ^ rk[13], sb[s6] ^ rk[14], sb[s11] ^ rk[15],
        )
    )


def _decrypt_block(block: bytes, rks: tuple[tuple[int, ...], ...]) -> bytes:
    rk = rks[10]
    s0 = block[0] ^ rk[0]
    s1 = block[1] ^ rk[1]
    s2 = block[2] ^ rk[2]
    s3 = block[3] ^ rk[3]
    s4 = block[4] ^ rk[4]
    s5 = block[5] ^ rk[5]
    s6 = block[6] ^ rk[6]
    s7 = block[7] ^ rk[7]
    s8 = block[8] ^ rk[8]
    s9 = block[9] ^ rk[9]
    s10 = block[10] ^ rk[10]
    s11 = block[11] ^ rk[11]
    s12 = block[12] ^ rk[12]
    s13 = block[13] ^ rk[13]
    s14 = block[14] ^ rk[14]
    s15 = block[15] ^ rk[15]
    isb = _INV_SBOX
    m9, m11, m13, m14 = _MUL9, _MUL11, _MUL13, _MUL14
    for r in range(9, 0, -1):
        rk = rks[r]
        # InvShiftRows + InvSubBytes + AddRoundKey
        a0 = isb[s0] ^ rk[0]
        a1 = isb[s13] ^ rk[1]
        a2 = isb[s10] ^ rk[2]
        a3 = isb[s7] ^ rk[3]
        b0 = isb[s4] ^ rk[4]
        b1 = isb[s1] ^ rk[5]
        b2 = isb[s14] ^ rk[6]
        b3 = isb[s11] ^ rk[7]
        c0 = isb[s8] ^ rk[8]
        c1 = isb[s5] ^ rk[9]
        c2 = isb[s2] ^ rk[10]
        c3 = isb[s15] ^ rk[11]
        d0 = isb[s12] ^ rk[12]
        d1 = isb[s9] ^ rk[13]
        d2 = isb[s6] ^ rk[14]
        d3 = isb[s3] ^ rk[15]
        # InvMixColumns
        s0 = m14[a0] ^ m11[a1] ^ m13[a2] ^ m9[a3]
        s1 = m9[a0] ^ m14[a1] ^ m11[a2] ^ m13[a3]
        s2 = m13[a0] ^ m9[a1] ^ m14[a2] ^ m11[a3]
        s3 = m11[a0] ^ m13[a1] ^ m9[a2] ^ m14[a3]
        s4 = m14[b0] ^ m11[b1] ^ m13[b2] ^ m9[b3]
        s5 = m9[b0] ^ m14[b1] ^ m11[b2] ^ m13[b3]
        s6 = m13[b0] ^ m9[b1] ^ m14[b2] ^ m11[b3]
        s7 = m11[b0] ^ m13[b1] ^ m9[b2] ^ m14[b3]
        s8 = m14[c0] ^ m11[c1] ^ m13[c2] ^ m9[c3]
        s9 = m9[c0] ^ m14[c1] ^ m11[c2] ^ m13[c3]
        s10 = m13[c0] ^ m9[c1] ^ m14[c2] ^ m11[c3]
        s11 = m11[c0] ^ m13[c1] ^ m9[c2] ^ m14[c3]
        s12 = m14[d0] ^ m11[d1] ^ m13[d2] ^ m9[d3]
        s13 = m9[d0] ^ m14[d1] ^ m11[d2] ^ m13[d3]
        s14 = m13[d0] ^ m9[d1] ^ m14[d2] ^ m11[d3]
        s15 = m11[d0] ^ m13[d1] ^ m9[d2] ^ m14[d3]
    rk = rks[0]
    return bytes(
        (
            isb[s0] ^ rk[0], isb[s13] ^ rk[1], isb[s10] ^ rk[2], isb[s7] ^ rk[3],
            isb[s4] ^ rk[4], isb[s1] ^ rk[5], isb[s14] ^ rk[6], isb[s11] ^ rk[7],
            isb[s8] ^ rk[8], isb[s5] ^ rk[9], isb[s2] ^ rk[10], isb[s15] ^ rk[11],
            isb[s12] ^ rk[12], isb[s9] ^ rk[13], isb[s6] ^ rk[14], isb[s3] ^ rk[15],
        )
    )


def aes128_cbc_encrypt(plaintext: bytes, rks: tuple[tuple[int, ...], ...], iv: bytes = CHROMIUM_IV) -> bytes:
    pad = 16 - (len(plaintext) % 16)
    padded = plaintext + bytes((pad,)) * pad
    out = bytearray()
    prev = iv
    for i in range(0, len(padded), 16):
        xored = bytes(padded[i + j] ^ prev[j] for j in range(16))
        prev = _encrypt_block(xored, rks)
        out.extend(prev)
    return bytes(out)


def aes128_cbc_decrypt(ciphertext: bytes, rks: tuple[tuple[int, ...], ...], iv: bytes = CHROMIUM_IV) -> bytes:
    if not ciphertext or len(ciphertext) % 16 != 0:
        raise CookieCryptoError("invalid AES-CBC ciphertext length")
    out = bytearray()
    prev = iv
    for i in range(0, len(ciphertext), 16):
        blk = ciphertext[i : i + 16]
        dec = _decrypt_block(blk, rks)
        out.extend(dec[j] ^ prev[j] for j in range(16))
        prev = blk
    pad = out[-1]
    if pad < 1 or pad > 16 or any(b != pad for b in out[-pad:]):
        raise CookieCryptoError("invalid PKCS#7 padding")
    return bytes(out[:-pad])


def derive_chromium_rks(password: bytes, iterations: int) -> tuple[tuple[int, ...], ...]:
    key = hashlib.pbkdf2_hmac("sha1", password, CHROMIUM_SALT, iterations, 16)
    return _expand_key_128(key)


def encrypt_chromium_v24(host_key: str, value: str, rks: tuple[tuple[int, ...], ...]) -> bytes:
    digest = hashlib.sha256(host_key.encode("utf-8")).digest()
    pt = digest + value.encode("utf-8")
    return b"v10" + aes128_cbc_encrypt(pt, rks)


def decrypt_chromium_value(
    host_key: str,
    plain_value: str,
    encrypted_value: bytes,
    rks: tuple[tuple[int, ...], ...],
    schema_version: int = 24,
) -> str:
    if not encrypted_value:
        return plain_value
    if len(encrypted_value) < 3 or encrypted_value[:3] not in (b"v10", b"v11"):
        raise CookieCryptoError(f"unsupported cookie prefix: {encrypted_value[:3]!r}")
    pt = aes128_cbc_decrypt(encrypted_value[3:], rks)
    if schema_version >= 24:
        expected = hashlib.sha256(host_key.encode("utf-8")).digest()
        if len(pt) < 32 or pt[:32] != expected:
            raise CookieCryptoError("v24 host_key SHA-256 verification failed")
        pt = pt[32:]
    try:
        return pt.decode("utf-8")
    except UnicodeDecodeError as error:
        raise CookieCryptoError("decrypted cookie is not valid UTF-8") from error


def now_webkit_us() -> int:
    return int((time.time() + UNIX_TO_WEBKIT) * 1_000_000)


# ---------------------------------------------------------------------------
# Safari Cookies.binarycookies reader (macOS)
# ---------------------------------------------------------------------------

def _read_cstr(buf: bytes, start: int, end: int) -> str:
    if start < 0 or start >= end:
        return ""
    nul = buf.find(b"\x00", start, end)
    stop = end if nul == -1 else nul
    return buf[start:stop].decode("utf-8", errors="replace")


def read_safari_cookies(path: Path, now_us: int | None = None) -> tuple[list[dict[str, Any]], dict[str, int]]:
    stats = {"read": 0, "valid": 0, "expired": 0, "undecryptable": 0}
    if not path.exists():
        return [], stats
    try:
        data = path.read_bytes()
    except PermissionError as error:
        raise CookieError(
            f"cannot read Safari cookies ({path}): grant Full Disk Access to the terminal "
            "in System Settings -> Privacy & Security -> Full Disk Access"
        ) from error
    if len(data) < 8 or data[:4] != b"cook":
        raise CookieError(f"unexpected Safari binarycookies header in {path}")
    now_us = now_webkit_us() if now_us is None else now_us
    num_pages = struct.unpack_from(">I", data, 4)[0]
    header_end = 8 + 4 * num_pages
    if header_end > len(data):
        raise CookieError(f"truncated Safari binarycookies header in {path}")
    page_sizes = struct.unpack_from(f">{num_pages}I", data, 8)
    cookies: list[dict[str, Any]] = []
    pos = header_end
    for page_size in page_sizes:
        page = data[pos : pos + page_size]
        pos += page_size
        if len(page) < 8:
            continue
        if page[:4] != b"\x00\x00\x01\x00":
            continue
        num_cookies = struct.unpack_from("<I", page, 4)[0]
        if 8 + 4 * num_cookies > len(page):
            continue
        offsets = struct.unpack_from(f"<{num_cookies}I", page, 8)
        for off in offsets:
            if off + 56 > len(page):
                continue
            size, _u1, flags, _u2, url_off, name_off, path_off, val_off = struct.unpack_from(
                "<8I", page, off
            )
            rec_end = min(off + size, len(page))
            if size < 56 or rec_end < off + 56:
                continue
            expiry_cocoa, creation_cocoa = struct.unpack_from("<dd", page, off + 40)
            host_key = _read_cstr(page, off + url_off, rec_end)
            name = _read_cstr(page, off + name_off, rec_end)
            cookie_path = _read_cstr(page, off + path_off, rec_end) or "/"
            value = _read_cstr(page, off + val_off, rec_end)
            if not host_key or not name:
                continue
            stats["read"] += 1
            if expiry_cocoa > 0:
                expires_utc = round((expiry_cocoa + COCOA_TO_WEBKIT) * 1_000_000)
                has_expires = 1
                is_persistent = 1
            else:
                expires_utc = 0
                has_expires = 0
                is_persistent = 0
            if expires_utc > 0 and expires_utc <= now_us:
                stats["expired"] += 1
                continue
            creation_utc = (
                round((creation_cocoa + COCOA_TO_WEBKIT) * 1_000_000)
                if creation_cocoa > 0
                else now_us
            )
            is_secure = 1 if (flags & 1) else 0
            is_httponly = 1 if (flags & 4) else 0
            cookies.append(
                {
                    "creation_utc": creation_utc,
                    "host_key": host_key,
                    "top_frame_site_key": "",
                    "name": name,
                    "value": value,
                    "path": cookie_path,
                    "expires_utc": expires_utc,
                    "is_secure": is_secure,
                    "is_httponly": is_httponly,
                    "last_access_utc": creation_utc,
                    "has_expires": has_expires,
                    "is_persistent": is_persistent,
                    "priority": 1,
                    "samesite": -1,
                    "source_scheme": 2 if is_secure else 1,
                    "source_port": 443 if is_secure else 80,
                    "last_update_utc": creation_utc,
                    "source_type": 0,
                    "has_cross_site_ancestor": 1,
                    "source": "mac-safari",
                }
            )
            stats["valid"] += 1
    return cookies, stats


# ---------------------------------------------------------------------------
# Chromium SQLite v24 reader (read-only snapshot)
# ---------------------------------------------------------------------------

def macos_chrome_keychain_password() -> bytes:
    for cmd in (
        ["security", "find-generic-password", "-w", "-s", "Chrome Safe Storage", "-a", "Chrome"],
        ["security", "find-generic-password", "-w", "-s", "Chrome Safe Storage"],
    ):
        res = sp.run(cmd, capture_output=True, check=False)
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()
    raise CookieCryptoError(
        "could not read 'Chrome Safe Storage' from macOS Keychain"
    )


def _snapshot_sqlite(db_path: Path, tmp_dir: Path) -> Path:
    dst = tmp_dir / db_path.name
    shutil.copy2(db_path, dst)
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = db_path.with_name(db_path.name + suffix)
        if sidecar.exists():
            shutil.copy2(sidecar, tmp_dir / sidecar.name)
    return dst


def read_chromium_cookies(
    db_path: Path,
    password: bytes,
    iterations: int,
    source_name: str,
    now_us: int | None = None,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    stats = {"read": 0, "valid": 0, "expired": 0, "undecryptable": 0}
    if not db_path.is_file():
        return [], stats
    now_us = now_webkit_us() if now_us is None else now_us
    rks = derive_chromium_rks(password, iterations)
    cookies: list[dict[str, Any]] = []
    encrypted_seen = 0
    with tempfile.TemporaryDirectory(prefix="bench-cookies-read-") as tmp:
        os.chmod(tmp, 0o700)
        snap = _snapshot_sqlite(db_path, Path(tmp))
        conn = sqlite3.connect(str(snap))
        try:
            meta = dict(conn.execute("SELECT key, value FROM meta").fetchall())
            schema_version = int(meta.get("version", "24"))
            existing_cols = {
                row[1] for row in conn.execute("PRAGMA table_info(cookies)").fetchall()
            }
            select_cols = [c for c in COOKIE_COLUMNS if c in existing_cols]
            query = f"SELECT {', '.join(select_cols)} FROM cookies"
            for raw in conn.execute(query).fetchall():
                stats["read"] += 1
                row = dict(COLUMN_DEFAULTS)
                row.update(zip(select_cols, raw))
                expires_utc = int(row["expires_utc"])
                if expires_utc > 0 and expires_utc <= now_us:
                    stats["expired"] += 1
                    continue
                enc = row["encrypted_value"]
                if isinstance(enc, memoryview):
                    enc = bytes(enc)
                if enc:
                    encrypted_seen += 1
                try:
                    value = decrypt_chromium_value(
                        str(row["host_key"]),
                        str(row["value"]),
                        enc,
                        rks,
                        schema_version=schema_version,
                    )
                except CookieCryptoError:
                    stats["undecryptable"] += 1
                    continue
                record = {k: row[k] for k in COOKIE_COLUMNS if k != "encrypted_value"}
                record["value"] = value
                record["source"] = source_name
                cookies.append(record)
                stats["valid"] += 1
        finally:
            conn.close()
    if encrypted_seen > 0 and stats["valid"] == 0 and stats["undecryptable"] == encrypted_seen:
        raise CookieCryptoError(
            f"{source_name}: failed to decrypt all {encrypted_seen} encrypted cookies in {db_path}"
        )
    return cookies, stats


# ---------------------------------------------------------------------------
# Priority merge (lowest -> highest; Safari > Chrome > Mac-T3)
# ---------------------------------------------------------------------------

def _full_key(c: dict[str, Any]) -> tuple[Any, ...]:
    return (
        c["host_key"],
        c["top_frame_site_key"],
        int(c["has_cross_site_ancestor"]),
        c["name"],
        c["path"],
        int(c["source_scheme"]),
        int(c["source_port"]),
    )


def _base_key(c: dict[str, Any]) -> tuple[Any, ...]:
    return (
        c["host_key"],
        c["top_frame_site_key"],
        int(c["has_cross_site_ancestor"]),
        c["name"],
        c["path"],
    )


def merge_cookies(
    ordered_sources: list[tuple[str, list[dict[str, Any]]]],
    now_us: int | None = None,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Merge sources from lowest priority to highest priority."""
    now_us = now_webkit_us() if now_us is None else now_us
    merged: dict[tuple[Any, ...], dict[str, Any]] = {}
    by_base: dict[tuple[Any, ...], list[tuple[Any, ...]]] = {}
    overridden = 0

    for source_name, items in ordered_sources:
        is_safari = source_name == "mac-safari"
        for item in items:
            expires_utc = int(item["expires_utc"])
            if expires_utc > 0 and expires_utc <= now_us:
                continue
            cookie = dict(item)
            cookie["source"] = source_name
            bkey = _base_key(cookie)
            if is_safari:
                prior_fkeys = by_base.get(bkey, [])
                if prior_fkeys:
                    # Inherit Chromium metadata (SameSite/scheme/port/priority) when security matches.
                    for fk in reversed(prior_fkeys):
                        prior = merged.get(fk)
                        if prior and int(prior["is_secure"]) == int(cookie["is_secure"]):
                            if int(cookie["samesite"]) == -1 and int(prior["samesite"]) != -1:
                                cookie["samesite"] = int(prior["samesite"])
                            cookie["priority"] = int(prior["priority"])
                            cookie["source_scheme"] = int(prior["source_scheme"])
                            cookie["source_port"] = int(prior["source_port"])
                            break
                    for fk in prior_fkeys:
                        if fk in merged:
                            del merged[fk]
                            overridden += 1
                    by_base[bkey] = []
                fkey = _full_key(cookie)
                merged[fkey] = cookie
                by_base.setdefault(bkey, []).append(fkey)
            else:
                fkey = _full_key(cookie)
                if fkey in merged:
                    overridden += 1
                merged[fkey] = cookie
                fkeys = by_base.setdefault(bkey, [])
                if fkey not in fkeys:
                    fkeys.append(fkey)

    winners: dict[str, int] = {}
    for c in merged.values():
        winners[c["source"]] = winners.get(c["source"], 0) + 1
    return list(merged.values()), {"merged": len(merged), "overridden": overridden, **winners}


# ---------------------------------------------------------------------------
# Process / SingletonLock detection & targeted browser stop
# ---------------------------------------------------------------------------

def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


_CHROMIUM_EXES = frozenset(
    {
        "chrome",
        "chromium",
        "chromium-browser",
        "google-chrome",
        "google-chrome-stable",
        "google-chrome-beta",
        "google-chrome-unstable",
        "chrome-headless-shell",
        "google chrome",
        "google chrome for testing",
    }
)


def _is_chromium_cmdline(argv: list[str]) -> bool:
    if not argv:
        return False
    return os.path.basename(argv[0]).lower() in _CHROMIUM_EXES


def _list_processes() -> list[tuple[int, list[str]]]:
    procs: list[tuple[int, list[str]]] = []
    if sys.platform.startswith("linux") and Path("/proc").is_dir():
        for entry in os.listdir("/proc"):
            if not entry.isdigit():
                continue
            pid = int(entry)
            try:
                raw = Path(f"/proc/{pid}/cmdline").read_bytes()
            except OSError:
                continue
            if not raw:
                continue
            argv = [a.decode("utf-8", errors="replace") for a in raw.split(b"\x00") if a]
            procs.append((pid, argv))
        return procs
    res = sp.run(["ps", "-eo", "pid=,args="], capture_output=True, text=True, check=False)
    if res.returncode != 0:
        return procs
    for line in res.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        pid_s, _, rest = line.partition(" ")
        if pid_s.isdigit() and rest:
            procs.append((int(pid_s), rest.split()))
    return procs


def _proc_home(pid: int) -> str | None:
    if not sys.platform.startswith("linux"):
        return None
    try:
        raw = Path(f"/proc/{pid}/environ").read_bytes()
    except OSError:
        return None
    for entry in raw.split(b"\x00"):
        if entry.startswith(b"HOME="):
            return entry[5:].decode("utf-8", errors="replace")
    return None


def _cmdline_uses_profile(
    pid: int, argv: list[str], profile_dir: Path, is_default_chrome: bool
) -> bool:
    if not _is_chromium_cmdline(argv):
        return False
    target = str(profile_dir)
    saw_udd = False
    for i, arg in enumerate(argv[1:], 1):
        if arg.startswith("--user-data-dir="):
            saw_udd = True
            udd = arg.split("=", 1)[1]
            try:
                if Path(udd).expanduser().resolve() == profile_dir:
                    return True
            except OSError:
                if udd.rstrip("/") == target:
                    return True
        elif arg == "--user-data-dir" and i + 1 < len(argv):
            saw_udd = True
            udd = argv[i + 1]
            try:
                if Path(udd).expanduser().resolve() == profile_dir:
                    return True
            except OSError:
                if udd.rstrip("/") == target:
                    return True
    # Only system Google Chrome without --user-data-dir uses $HOME/.config/google-chrome.
    if (
        is_default_chrome
        and not saw_udd
        and not any(a.startswith("--type=") for a in argv[1:])
        and argv[0].startswith(("/opt/google/chrome/", "/usr/bin/google-chrome"))
    ):
        proc_home = _proc_home(pid)
        return proc_home is None or Path(proc_home).resolve() == profile_dir.parents[1]
    return False


def running_profile_pids(profile_dir: Path) -> tuple[list[int], list[int]]:
    """Return (main_pids, all_pids) of running Chromium processes using profile_dir."""
    resolved = profile_dir.expanduser().resolve()
    default_linux_chrome = (Path.home() / ".config/google-chrome").resolve()
    is_default_chrome = sys.platform.startswith("linux") and resolved == default_linux_chrome

    all_pids: set[int] = set()
    main_pids: set[int] = set()
    my_pid = os.getpid()
    procs = _list_processes()

    # Check SingletonLock symlink (<hostname>-<pid>).
    lock = resolved / "SingletonLock"
    if lock.is_symlink():
        try:
            target = os.readlink(lock)
            pid_part = target.rsplit("-", 1)[-1]
            if pid_part.isdigit():
                pid = int(pid_part)
                if pid != my_pid and _pid_alive(pid):
                    # Confirm it is actually a Chromium process (not recycled PID).
                    for p, argv in procs:
                        if p == pid and _is_chromium_cmdline(argv):
                            all_pids.add(pid)
                            main_pids.add(pid)
                            break
        except OSError:
            pass

    for pid, argv in procs:
        if pid == my_pid:
            continue
        if _cmdline_uses_profile(pid, argv, resolved, is_default_chrome):
            all_pids.add(pid)
            if not any(a.startswith("--type=") for a in argv[1:]):
                main_pids.add(pid)

    return sorted(main_pids or all_pids), sorted(all_pids)


def ensure_profile_unlocked(
    target_name: str,
    profile_dir: Path,
    restart_browser: bool = False,
) -> list[int]:
    main_pids, all_pids = running_profile_pids(profile_dir)
    if not all_pids:
        return []
    if not restart_browser:
        pid_list = ", ".join(str(p) for p in main_pids)
        raise ProfileLockedError(
            f"{target_name}: browser holds {profile_dir} open (PID {pid_list}); "
            "close it or re-run with --restart-browser"
        )
    for pid in main_pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        _, remaining = running_profile_pids(profile_dir)
        if not remaining:
            return main_pids
        time.sleep(0.1)
    _, remaining = running_profile_pids(profile_dir)
    raise ProfileLockedError(
        f"{target_name}: browser PID(s) {remaining} did not exit within 5s after SIGTERM"
    )


# ---------------------------------------------------------------------------
# Chromium SQLite v24 writer (merge-upsert + private backup)
# ---------------------------------------------------------------------------

def _init_empty_cookies_db(conn: sqlite3.Connection) -> None:
    conn.executescript(CHROMIUM_V24_DDL)
    conn.executemany(
        "INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)",
        [("mmap_status", "-1"), ("version", "24"), ("last_compatible_version", "24")],
    )


def _target_iterations(platform_name: str) -> int:
    return MACOS_ITERATIONS if platform_name == "darwin" else LINUX_ITERATIONS


def apply_cookies_to_target(
    target_name: str,
    profile_dir: Path,
    cookies: list[dict[str, Any]],
    *,
    platform_name: str | None = None,
    now_us: int | None = None,
    dry_run: bool = False,
    restart_browser: bool = False,
    domains: list[str] | None = None,
) -> dict[str, Any]:
    platform_name = sys.platform if platform_name is None else platform_name
    now_us = now_webkit_us() if now_us is None else now_us
    profile_dir = profile_dir.expanduser()
    default_dir = profile_dir / "Default"
    db_path = default_dir / "Cookies"

    main_pids, all_pids = running_profile_pids(profile_dir)
    stopped_pids: list[int] = []
    if not dry_run and all_pids:
        stopped_pids = ensure_profile_unlocked(
            target_name, profile_dir, restart_browser=restart_browser
        )

    password, iterations = mock_crypto_params(platform_name)
    rks = derive_chromium_rks(password, iterations)

    if dry_run:
        existing_full: set[tuple[Any, ...]] = set()
        existing_by_base: dict[tuple[Any, ...], set[tuple[Any, ...]]] = {}
        pruned_expired = 0
        if db_path.is_file():
            with tempfile.TemporaryDirectory(prefix="bench-cookies-dry-") as tmp:
                os.chmod(tmp, 0o700)
                snap = _snapshot_sqlite(db_path, Path(tmp))
                conn = sqlite3.connect(str(snap))
                try:
                    for row in conn.execute(
                        "SELECT host_key, top_frame_site_key, has_cross_site_ancestor, "
                        "name, path, source_scheme, source_port, expires_utc FROM cookies"
                    ):
                        exp = int(row[7])
                        if exp > 0 and exp <= now_us and _domain_matches(row[0], domains):
                            pruned_expired += 1
                            continue
                        fk = tuple(row[:7])
                        bk = tuple(row[:5])
                        existing_full.add(fk)
                        existing_by_base.setdefault(bk, set()).add(fk)
                finally:
                    conn.close()
        existing_valid = len(existing_full)
        updated = 0
        inserted = 0
        touched_existing: set[tuple[Any, ...]] = set()
        final_keys = set(existing_full)
        for c in cookies:
            exp = int(c["expires_utc"])
            if exp > 0 and exp <= now_us:
                continue
            fk = _full_key(c)
            bk = _base_key(c)
            if c.get("source") == "mac-safari":
                prior = existing_by_base.get(bk, set())
                if prior:
                    updated += 1
                    touched_existing.update(prior)
                    final_keys.difference_update(prior)
                else:
                    inserted += 1
                final_keys.add(fk)
            else:
                if fk in existing_full:
                    updated += 1
                    touched_existing.add(fk)
                else:
                    inserted += 1
                final_keys.add(fk)
        return {
            "target": target_name,
            "db": str(db_path),
            "dry_run": True,
            "locked_pids": main_pids,
            "existing_valid": existing_valid,
            "pruned_expired": pruned_expired,
            "inserted": inserted,
            "updated": updated,
            "kept_target_only": existing_valid - len(touched_existing),
            "total_after": len(final_keys),
        }

    # Real write: create Default/ if missing, back up existing DB, write atomically.
    default_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(default_dir, 0o700)

    # Remove stale SingletonLock if no live browser owns it.
    lock = profile_dir / "SingletonLock"
    if lock.is_symlink() and not running_profile_pids(profile_dir)[1]:
        try:
            lock.unlink()
        except OSError:
            pass

    backup_path = db_path.with_name("Cookies.bench-migrate.bak")
    tmp_fd, tmp_name = tempfile.mkstemp(prefix=".Cookies.bench-migrate.", dir=str(default_dir))
    os.close(tmp_fd)
    os.chmod(tmp_name, 0o600)
    tmp_path = Path(tmp_name)

    try:
        if db_path.is_file():
            # Backup raw file privately (0o600) and copy via SQLite backup API to fold any WAL.
            bak_fd = os.open(backup_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            try:
                with os.fdopen(bak_fd, "wb") as out:
                    out.write(db_path.read_bytes())
            except Exception:
                backup_path.unlink(missing_ok=True)
                raise
            os.chmod(backup_path, 0o600)

            src_conn = sqlite3.connect(str(db_path))
            dst_conn = sqlite3.connect(str(tmp_path))
            try:
                src_conn.backup(dst_conn)
            finally:
                src_conn.close()
                dst_conn.close()
        else:
            init_conn = sqlite3.connect(str(tmp_path))
            try:
                _init_empty_cookies_db(init_conn)
                init_conn.commit()
            finally:
                init_conn.close()

        conn = sqlite3.connect(str(tmp_path))
        try:
            conn.execute("PRAGMA journal_mode=DELETE")
            meta = dict(conn.execute("SELECT key, value FROM meta").fetchall())
            if int(meta.get("version", "24")) < 24:
                raise CookieError(
                    f"{target_name}: unsupported target Cookies schema version {meta.get('version')}"
                )
            conn.create_function("allowed_host", 1, lambda host: _domain_matches(host, domains))
            cur = conn.execute(
                "DELETE FROM cookies WHERE expires_utc > 0 AND expires_utc <= ? AND allowed_host(host_key)",
                (now_us,),
            )
            pruned_expired = cur.rowcount

            existing_rows = conn.execute(
                "SELECT host_key, top_frame_site_key, has_cross_site_ancestor, "
                "name, path, source_scheme, source_port, is_secure, samesite FROM cookies"
            ).fetchall()
            existing_full: set[tuple[Any, ...]] = set()
            existing_by_base: dict[tuple[Any, ...], list[tuple[Any, ...]]] = {}
            for r in existing_rows:
                fk = tuple(r[:7])
                bk = tuple(r[:5])
                existing_full.add(fk)
                existing_by_base.setdefault(bk, []).append(r)

            existing_valid = len(existing_full)
            inserted = 0
            updated = 0
            touched_existing: set[tuple[Any, ...]] = set()

            insert_sql = (
                f"INSERT OR REPLACE INTO cookies ({', '.join(COOKIE_COLUMNS)}) "
                f"VALUES ({', '.join('?' for _ in COOKIE_COLUMNS)})"
            )
            for c in cookies:
                exp = int(c["expires_utc"])
                if exp > 0 and exp <= now_us:
                    continue
                row = dict(COLUMN_DEFAULTS)
                row.update(c)
                bk = _base_key(row)
                fk = _full_key(row)
                if c.get("source") == "mac-safari":
                    prior_list = existing_by_base.get(bk, [])
                    if prior_list:
                        if int(row["samesite"]) == -1:
                            for pr in prior_list:
                                if int(pr[7]) == int(row["is_secure"]) and int(pr[8]) != -1:
                                    row["samesite"] = int(pr[8])
                                    break
                        conn.execute(
                            "DELETE FROM cookies WHERE host_key=? AND top_frame_site_key=? "
                            "AND has_cross_site_ancestor=? AND name=? AND path=?",
                            bk,
                        )
                        updated += 1
                        for pr in prior_list:
                            touched_existing.add(tuple(pr[:7]))
                    else:
                        inserted += 1
                else:
                    if fk in existing_full:
                        updated += 1
                        touched_existing.add(fk)
                    else:
                        inserted += 1

                enc = encrypt_chromium_v24(str(row["host_key"]), str(row["value"]), rks)
                row["value"] = ""
                row["encrypted_value"] = enc
                conn.execute(insert_sql, tuple(row[col] for col in COOKIE_COLUMNS))

            total_after = conn.execute("SELECT COUNT(*) FROM cookies").fetchone()[0]
            conn.commit()
        finally:
            conn.close()

        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, db_path)
        for suffix in ("-wal", "-shm", "-journal"):
            db_path.with_name(db_path.name + suffix).unlink(missing_ok=True)
    finally:
        tmp_path.unlink(missing_ok=True)

    return {
        "target": target_name,
        "db": str(db_path),
        "dry_run": False,
        "stopped_pids": stopped_pids,
        "existing_valid": existing_valid,
        "pruned_expired": pruned_expired,
        "inserted": inserted,
        "updated": updated,
        "kept_target_only": existing_valid - len(touched_existing),
        "total_after": total_after,
    }


# ---------------------------------------------------------------------------
# Playwright storageState export & seeded profile helper
# ---------------------------------------------------------------------------

def default_t3_profile(home: Path | None = None) -> Path:
    base = Path.home() if home is None else home
    return base / ".t3/userdata/server-browser/profiles/default"


def default_chrome_profile(home: Path | None = None) -> Path:
    base = Path.home() if home is None else home
    if sys.platform == "darwin":
        return base / "Library/Application Support/Google/Chrome"
    return base / ".config/google-chrome"


def default_safari_cookies(home: Path | None = None) -> Path:
    base = Path.home() if home is None else home
    return base / "Library/Containers/com.apple.Safari/Data/Library/Cookies/Cookies.binarycookies"


def parse_domains(value: str) -> list[str]:
    domains = [d.strip().lower().lstrip(".") for d in value.split(",")]
    label = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    if not all(re.fullmatch(rf"{label}(?:\.{label})+", d) for d in domains):
        raise ValueError("Provide a comma-separated allowlist of full DNS domains, without wildcards.")
    return domains


def _domain_matches(host_key: str, patterns: list[str] | None) -> bool:
    if not patterns:
        return True
    host = host_key.lstrip(".").lower()
    for pat in patterns:
        p = pat.lstrip(".").lower()
        if host == p or host.endswith("." + p):
            return True
    return False


def export_storage_state(
    db_path: Path,
    *,
    domains: list[str] | None = None,
    platform_name: str | None = None,
    now_us: int | None = None,
) -> dict[str, Any]:
    platform_name = sys.platform if platform_name is None else platform_name
    password, iterations = mock_crypto_params(platform_name)
    cookies, _ = read_chromium_cookies(
        db_path,
        password,
        iterations,
        "local-store",
        now_us=now_us,
    )
    patterns = domains or []
    pw_cookies = []
    for c in cookies:
        if not _domain_matches(str(c["host_key"]), patterns):
            continue
        exp_us = int(c["expires_utc"])
        expires = -1 if exp_us <= 0 else (exp_us / 1_000_000.0) - UNIX_TO_WEBKIT
        is_secure = bool(c["is_secure"])
        ss = int(c["samesite"])
        if ss == 0 and is_secure:
            same_site = "None"
        elif ss == 2:
            same_site = "Strict"
        else:
            same_site = "Lax"
        pw_cookies.append(
            {
                "name": str(c["name"]),
                "value": str(c["value"]),
                "domain": str(c["host_key"]),
                "path": str(c["path"]),
                "expires": expires,
                "httpOnly": bool(c["is_httponly"]),
                "secure": is_secure,
                "sameSite": same_site,
            }
        )
    return {"cookies": pw_cookies, "origins": []}


def seed_temp_profile(
    source_db: Path, *, domains: list[str] | None = None
) -> Path:
    """Seed a private Chromium profile, selecting allowed rows before writing."""
    if domains == []:
        raise CookieError("Provide at least one cookie domain to seed a filtered profile.")
    if not source_db.is_file():
        raise CookieError(f"cookie database not found: {source_db}")
    profile = Path(tempfile.mkdtemp(prefix="bench-browser-profile-"))
    default_dir = profile / "Default"
    dst = default_dir / "Cookies"
    try:
        default_dir.mkdir(mode=0o700)
        dst.touch(mode=0o600)
        with (
            contextlib.closing(sqlite3.connect(source_db.resolve().as_uri() + "?mode=ro", uri=True)) as src,
            contextlib.closing(sqlite3.connect(dst)) as out,
        ):
            if domains is None:
                src.backup(out)
            else:
                src.execute("BEGIN")
                schema = src.execute(
                    "SELECT sql FROM sqlite_master WHERE tbl_name IN ('cookies', 'meta') "
                    "AND type IN ('table', 'index') AND sql IS NOT NULL ORDER BY type DESC"
                )
                for (statement,) in schema:
                    out.execute(statement)
                out.executemany("INSERT INTO meta VALUES (?, ?)", src.execute("SELECT * FROM meta"))
                hosts = [col[1] for col in src.execute("PRAGMA table_info(cookies)")]
                src.create_function("allowed_host", 1, lambda host: _domain_matches(host, domains))
                placeholders = ", ".join("?" for _ in hosts)
                out.executemany(
                    f"INSERT INTO cookies VALUES ({placeholders})",
                    src.execute("SELECT * FROM cookies WHERE allowed_host(host_key)"),
                )
                out.commit()
    except Exception:
        shutil.rmtree(profile)
        raise
    return profile


# ---------------------------------------------------------------------------
# Remote target entrypoint (invoked over SSH stdin by bench-migrate cookies)
# ---------------------------------------------------------------------------

def _apply_stdin() -> None:
    payload = json.load(sys.stdin)
    domains = parse_domains(",".join(payload.get("domains") or []))
    cookies = [c for c in payload["cookies"] if _domain_matches(c["host_key"], domains)]
    targets = payload["targets"]
    dry_run = bool(payload.get("dry_run", False))
    restart_browser = bool(payload.get("restart_browser", False))
    now_us = int(payload.get("now_us", now_webkit_us()))
    home = Path.home()
    target_paths = {
        "remote-t3": default_t3_profile(home),
        "remote-chrome": default_chrome_profile(home),
    }
    results = []
    for name in targets:
        if name not in target_paths:
            raise CookieError(f"unknown remote target: {name}")
        results.append(
            apply_cookies_to_target(
                name,
                target_paths[name],
                cookies,
                platform_name=sys.platform,
                now_us=now_us,
                dry_run=dry_run,
                restart_browser=restart_browser,
                domains=domains,
            )
        )
    print(json.dumps({"platform": sys.platform, "results": results}))


if __name__ == "__main__":
    if sys.argv[1:] == ["--apply-stdin"]:
        try:
            _apply_stdin()
        except (CookieError, OSError, ValueError, sqlite3.Error) as err:
            sys.exit(str(err))
    else:
        sys.exit("usage: _cookies.py --apply-stdin")
