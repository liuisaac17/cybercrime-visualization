"""Cryptocurrency address validation. A string that merely *looks* like an address is not one:
Bitcoin addresses carry checksums (Base58Check, Bech32/Bech32m), so typos, truncations and
made-up strings can be rejected. Well-known documentation/example addresses are rejected too,
because text about Bitcoin often quotes them (e.g. the BIP-13 example 3J98t1Wp...)."""
from __future__ import annotations

import hashlib
import re

B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
BECH32 = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"

# Addresses that appear in specs, wikis and tutorials, not in real ransom notes.
EXAMPLE_ADDRESSES = {
    "3J98t1WpEZ73CNmQviecrnyiWrnqRhWNLy": "BIP-13 example address",
    "1BvBMSEYstWetqTFn5Au4m4GFg7xJaNVN2": "Bitcoin wiki example address",
    "1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa": "genesis block coinbase address",
    "bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq": "address widely used as an example in documentation",
    "bc1qw508d6qejxtdg4y5r3zarvary0c5xw7kv8f3t4": "BIP-173 test vector",
    "bc1p5d7rjq7g6rdk2yhzks9smlaqtedr4dekq08ge8ztwac72sfr9rusxg3297": "BIP-350 test vector",
    "0x0000000000000000000000000000000000000000": "Ethereum zero address",
}

BTC_CANDIDATE = re.compile(r"\b(bc1[ac-hj-np-z02-9]{11,71}|[13][1-9A-HJ-NP-Za-km-z]{25,34})\b")
ETH_CANDIDATE = re.compile(r"\b0x[0-9a-fA-F]{40}\b")
XMR_CANDIDATE = re.compile(r"\b[48][1-9A-HJ-NP-Za-km-z]{94}\b")


def _b58decode(s: str) -> bytes | None:
    n = 0
    for c in s:
        i = B58.find(c)
        if i < 0:
            return None
        n = n * 58 + i
    full = n.to_bytes((n.bit_length() + 7) // 8, "big") if n else b""
    pad = len(s) - len(s.lstrip("1"))
    return b"\x00" * pad + full


def valid_base58check(addr: str) -> bool:
    raw = _b58decode(addr)
    if raw is None or len(raw) != 25:
        return False
    body, chk = raw[:-4], raw[-4:]
    return hashlib.sha256(hashlib.sha256(body).digest()).digest()[:4] == chk and body[0] in (0x00, 0x05)


def _bech32_polymod(values: list[int]) -> int:
    gen = [0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3]
    chk = 1
    for v in values:
        b = chk >> 25
        chk = (chk & 0x1FFFFFF) << 5 ^ v
        for i in range(5):
            chk ^= gen[i] if ((b >> i) & 1) else 0
    return chk


def valid_bech32(addr: str) -> bool:
    if addr.lower() != addr and addr.upper() != addr:
        return False
    a = addr.lower()
    pos = a.rfind("1")
    hrp, data = a[:pos], a[pos + 1:]
    if hrp != "bc" or len(data) < 6 or any(c not in BECH32 for c in data):
        return False
    vals = [BECH32.index(c) for c in data]
    hrp_exp = [ord(c) >> 5 for c in hrp] + [0] + [ord(c) & 31 for c in hrp]
    const = _bech32_polymod(hrp_exp + vals)
    witver = vals[0]
    # Bech32 (BIP-173) for v0, Bech32m (BIP-350) for v1+
    return (witver == 0 and const == 1) or (1 <= witver <= 16 and const == 0x2BC830A3)


def keccak256(data: bytes) -> bytes:
    """Minimal Keccak-256 (Ethereum's pre-standard SHA-3) for EIP-55 checksum checks."""
    RC = [0x0000000000000001, 0x0000000000008082, 0x800000000000808A, 0x8000000080008000, 0x000000000000808B,
          0x0000000080000001, 0x8000000080008081, 0x8000000000008009, 0x000000000000008A, 0x0000000000000088,
          0x0000000080008009, 0x000000008000000A, 0x000000008000808B, 0x800000000000008B, 0x8000000000008089,
          0x8000000000008003, 0x8000000000008002, 0x8000000000000080, 0x000000000000800A, 0x800000008000000A,
          0x8000000080008081, 0x8000000000008080, 0x0000000080000001, 0x8000000080008008]
    ROT = [[0, 36, 3, 41, 18], [1, 44, 10, 45, 2], [62, 6, 43, 15, 61], [28, 55, 25, 21, 56], [27, 20, 39, 8, 14]]
    M = (1 << 64) - 1
    rate = 136
    msg = bytearray(data) + b"\x01"
    while len(msg) % rate:
        msg.append(0)
    msg[-1] |= 0x80
    st = [[0] * 5 for _ in range(5)]
    for off in range(0, len(msg), rate):
        for i in range(rate // 8):
            st[i % 5][i // 5] ^= int.from_bytes(msg[off + 8 * i: off + 8 * i + 8], "little")
        for rnd in range(24):
            c = [st[x][0] ^ st[x][1] ^ st[x][2] ^ st[x][3] ^ st[x][4] for x in range(5)]
            d = [c[(x - 1) % 5] ^ (((c[(x + 1) % 5] << 1) | (c[(x + 1) % 5] >> 63)) & M) for x in range(5)]
            st = [[st[x][y] ^ d[x] for y in range(5)] for x in range(5)]
            b = [[0] * 5 for _ in range(5)]
            for x in range(5):
                for y in range(5):
                    r = ROT[x][y]
                    b[y][(2 * x + 3 * y) % 5] = ((st[x][y] << r) | (st[x][y] >> (64 - r))) & M if r else st[x][y]
            st = [[b[x][y] ^ ((~b[(x + 1) % 5][y]) & b[(x + 2) % 5][y]) for y in range(5)] for x in range(5)]
            st[0][0] ^= RC[rnd]
    out = b"".join(st[i % 5][i // 5].to_bytes(8, "little") for i in range(4))
    return out


def valid_eth(addr: str) -> bool:
    if not re.fullmatch(r"0x[0-9a-fA-F]{40}", addr):
        return False
    body = addr[2:]
    if body.lower() == body or body.upper() == body:
        return True                     # no checksum casing to verify
    h = keccak256(body.lower().encode()).hex()
    return all((c.upper() if int(h[i], 16) >= 8 else c.lower()) == c for i, c in enumerate(body))


def classify(addr: str) -> tuple[str | None, bool, str | None]:
    """-> (chain, valid, note). chain None means it doesn't look like an address at all."""
    a = addr.strip()
    if a in EXAMPLE_ADDRESSES or a.lower() in EXAMPLE_ADDRESSES:
        chain = "eth" if a.startswith("0x") else "btc"
        return chain, False, EXAMPLE_ADDRESSES.get(a) or EXAMPLE_ADDRESSES.get(a.lower())
    if a.lower().startswith("bc1"):
        return "btc", valid_bech32(a), None if valid_bech32(a) else "bech32 checksum failed"
    if a[:1] in "13" and 26 <= len(a) <= 35:
        ok = valid_base58check(a)
        return "btc", ok, None if ok else "base58check checksum failed"
    if a.startswith("0x") and len(a) == 42:
        ok = valid_eth(a)
        return "eth", ok, None if ok else "EIP-55 checksum casing failed"
    if a[:1] in "48" and len(a) == 95 and _b58decode(a) is not None:
        return "xmr", True, "length/alphabet check only"
    return None, False, None


def normalize(chain: str, addr: str) -> str:
    a = addr.strip()
    if chain == "btc" and a.lower().startswith("bc1"):
        return a.lower()
    if chain == "eth":
        return a.lower()
    return a
