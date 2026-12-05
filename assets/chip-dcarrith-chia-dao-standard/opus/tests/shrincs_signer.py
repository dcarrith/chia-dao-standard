"""Deterministic pure-Python SHRINCS key generator & signer for DAO tests and benchmarks.

Produces authentic 48-byte SHRINCS public keys (`pk_seed[16] || sl_root[16] || sf_root[16]`)
and wire-format signatures matching `puzzles/opus/include/shrincs.clib` and
`puzzles/rue/puzzles/shrincs_lib.rue` (SHRINCS BIP draft `a5891ec5b360a732c097e1d6af1ae59515a2560a`,
`ctx = b""`), supporting both:
  * Stateful FXMSS + WOTS+C (`HEIGHT < 255`, dense small-depth trees or sparse deep trees)
  * Stateless SLH-DSA fallback (`HEIGHT = 255`, 5,777-byte FORS + 5-layer hypertree signature)
"""
from __future__ import annotations

import hashlib

SHRINCS_Z48 = b"\x00" * 48
SHRINCS_Z12 = b"\x00" * 12


def _be(n: int, size: int) -> bytes:
    return n.to_bytes(size, "big")


def _prefix(height: int, index: int, addr_type: int) -> bytes:
    return bytes([height]) + index.to_bytes(8, "big") + bytes([addr_type])


def _address(prefix10: bytes, w1: int, w2: int, w3: int) -> bytes:
    return prefix10 + w1.to_bytes(4, "big") + w2.to_bytes(4, "big") + w3.to_bytes(4, "big")


def _nibble(data: bytes, i: int) -> int:
    b = data[i >> 1]
    return (b >> 4) & 0xF if (i & 1) == 0 else b & 0xF


def _nibble_sum(data16: bytes) -> int:
    return sum(((b >> 4) + (b & 0xF)) for b in data16)


class ShrincsKey:
    """Test SHRINCS keypair supporting both stateful FXMSS/WOTS+C and stateless SLH-DSA.

    Pass `stateless=True` when stateless (`HEIGHT = 255`, 5,777 B) signing is needed;
    when `stateless=False`, `sl_root` is derived deterministically in O(1) for instant
    stateful-only tests, or pass `sparse_index` to test deep trees (e.g. `depth=65`)
    without enumerating `2**depth` leaves.
    """

    def __init__(
        self,
        seed: bytes = b"chia-dao-v1-shrincs-seed",
        depth: int = 2,
        stateless: bool = False,
        sparse_index: int | None = None,
    ):
        if not (1 <= depth <= 255):
            raise ValueError(f"depth must be in 1..255, got {depth}")
        material = hashlib.sha512(seed).digest()
        self.sk_seed = material[:16]
        self.sk_prf = material[16:32]
        self.pk_seed = material[32:48]
        self.depth = depth
        self.height = 255 - depth
        self.stateless_enabled = stateless
        self.sparse_index = sparse_index
        self.next_index = 0

        # Precompute the 64-byte SHA-256 block midstate for `pk_seed || Z48`.
        self._pk_midstate = hashlib.sha256(self.pk_seed + SHRINCS_Z48)
        self._sk_midstate = hashlib.sha256(self.sk_seed + SHRINCS_Z48)

        # 1. Stateless root (`sl_root` = root of hypertree LAYER=4, TREE=0)
        if stateless:
            self._top_xmss_levels = self._build_xmss_tree(layer=4, tree=0)
            self.sl_root = self._top_xmss_levels[-1][0]
        else:
            self.sl_root = hashlib.sha256(self.sk_seed + b"shrincs-sl-placeholder").digest()[:16]
            self._top_xmss_levels = None

        # 2. Stateful FXMSS root (`sf_root`)
        if sparse_index is not None:
            max_idx = 1 << min(depth, 64)
            if not (0 <= sparse_index < max_idx):
                raise ValueError(f"sparse_index {sparse_index} out of range for depth {depth}")
            self._sparse_auth = [
                hashlib.sha256(self.sk_seed + b"sparse-auth" + k.to_bytes(2, "big")).digest()[:16]
                for k in range(depth)
            ]
            node = self._fxmss_leaf(sparse_index)
            for k, sib in enumerate(self._sparse_auth):
                idx_k = sparse_index >> k
                children = (sib + node) if (idx_k & 1) else (node + sib)
                node = self._thash(_prefix(self.height + k + 1, idx_k >> 1, 18) + SHRINCS_Z12, children)
            self.sf_root = node
            self._fxmss_levels = None
        else:
            if depth > 6:
                raise ValueError("Use sparse_index for depth > 6 in unit tests")
            levels = [[self._fxmss_leaf(i) for i in range(1 << depth)]]
            for k in range(depth):
                cur = levels[-1]
                nxt = []
                for p in range(len(cur) // 2):
                    nxt.append(
                        self._thash(
                            _prefix(self.height + k + 1, p, 18) + SHRINCS_Z12,
                            cur[2 * p] + cur[2 * p + 1],
                        )
                    )
                levels.append(nxt)
            self._fxmss_levels = levels
            self._sparse_auth = None
            self.sf_root = levels[-1][0]

        self.pub = self.pk_seed + self.sl_root + self.sf_root

    def _thash(self, addr22: bytes, data: bytes) -> bytes:
        h = self._pk_midstate.copy()
        h.update(addr22)
        h.update(data)
        return h.digest()[:16]

    def _prf_sk(self, addr22: bytes) -> bytes:
        h = self._sk_midstate.copy()
        h.update(addr22)
        return h.digest()[:16]

    def _wots_chain_from_sk(self, prefix10: bytes, keypair: int, chain: int, steps: int) -> bytes:
        node = self._prf_sk(_address(prefix10, keypair, chain, 0xFFFF))
        for step in range(steps):
            node = self._thash(_address(prefix10, keypair, chain, step), node)
        return node

    # --------------------------------------------------------- stateful FXMSS + WOTS+C

    def _fxmss_leaf(self, index: int) -> bytes:
        wots_pref = _prefix(self.height, index, 16)
        tips = b"".join(self._wots_chain_from_sk(wots_pref, 0, c, 15) for c in range(32))
        return self._thash(_prefix(self.height, index, 17) + SHRINCS_Z12, tips)

    def sign_stateful(self, message_hash: bytes, index: int | None = None) -> bytes:
        if len(message_hash) != 32:
            raise ValueError("message_hash must be 32 bytes")
        if self.sparse_index is not None:
            idx = self.sparse_index if index is None else index
            if idx != self.sparse_index:
                raise ValueError("sparse key can only sign at its committed sparse_index")
            auth = self._sparse_auth
        else:
            if index is None:
                idx = self.next_index
                self.next_index += 1
            else:
                idx = index
            if not (0 <= idx < (1 << self.depth)):
                raise ValueError(f"stateful index {idx} exhausted for depth {self.depth}")
            auth = [self._fxmss_levels[k][(idx >> k) ^ 1] for k in range(self.depth)]

        index_size = 8 if self.depth > 64 else (self.depth + 7) // 8
        leaf_bytes = _be(self.height, 1) + _be(idx, 8)
        r_rand = hashlib.sha256(self.sk_prf + b"sf_r" + leaf_bytes + message_hash).digest()[:16]
        inner = hashlib.sha256(
            r_rand + self.pk_seed + self.sf_root + leaf_bytes + b"\x00\x00" + self.sl_root + message_hash
        ).digest()
        digest = hashlib.sha256(r_rand + self.pk_seed + inner + leaf_bytes).digest()

        c_pref = _prefix(self.height, idx, 22)
        digits = b""
        ctr_bytes = b""
        for ctr in range(1 << 16):
            cb = ctr.to_bytes(2, "big")
            h = self._pk_midstate.copy()
            h.update(c_pref)
            h.update(digest)
            h.update(b"\x00\x00\x00\x00")
            h.update(cb)
            cand = h.digest()[:16]
            if _nibble_sum(cand) == 240:
                digits = cand
                ctr_bytes = cb
                break
        else:
            raise RuntimeError("Failed to find WOTS+C counter summing to 240")

        wots_pref = _prefix(self.height, idx, 16)
        wots_sig = b"".join(
            self._wots_chain_from_sk(wots_pref, 0, c, _nibble(digits, c)) for c in range(32)
        )
        return bytes([self.height]) + r_rand + _be(idx, index_size) + ctr_bytes + wots_sig + b"".join(auth)

    # --------------------------------------------------------- stateless SLH-DSA

    def _xmss_leaf(self, layer: int, tree: int, kp: int) -> bytes:
        wots_pref = _prefix(layer, tree, 0)
        tips = b"".join(self._wots_chain_from_sk(wots_pref, kp, c, 15) for c in range(35))
        return self._thash(_address(_prefix(layer, tree, 1), kp, 0, 0), tips)

    def _build_xmss_tree(self, layer: int, tree: int) -> list[list[bytes]]:
        m_pref = _prefix(layer, tree, 2)
        levels = [[self._xmss_leaf(layer, tree, kp) for kp in range(512)]]
        for h in range(9):
            cur = levels[-1]
            nxt = [
                self._thash(_address(m_pref, 0, h + 1, p), cur[2 * p] + cur[2 * p + 1])
                for p in range(len(cur) // 2)
            ]
            levels.append(nxt)
        return levels

    def sign_stateless(self, message_hash: bytes) -> bytes:
        if not self.stateless_enabled or self._top_xmss_levels is None:
            raise ValueError("Construct ShrincsKey(..., stateless=True) to use sign_stateless")
        if len(message_hash) != 32:
            raise ValueError("message_hash must be 32 bytes")

        r_rand = hashlib.sha256(self.sk_prf + b"sl_r" + message_hash).digest()[:16]
        inner = hashlib.sha256(
            r_rand + self.pk_seed + self.sl_root + b"\x00\x00" + self.sf_root + message_hash
        ).digest()
        digest = hashlib.sha256(r_rand + self.pk_seed + inner + b"\x00\x00\x00\x00").digest()

        tree = int.from_bytes(digest[17:22], "big") & 0x0FFFFFFFFF
        leaf = int.from_bytes(digest[22:24], "big") & 511
        fors_digest = int.from_bytes(digest[0:17], "big") >> 6

        # 1. FORS: 10 trees of depth 13 (global indices I * 8192 + j)
        fors_pref = _prefix(0, tree, 3)
        fors_parts: list[bytes] = []
        fors_roots: list[bytes] = []
        for i in range(10):
            local_idx = (fors_digest >> (13 * (9 - i))) & 8191
            base = i * 8192
            secret_leaf = self._prf_sk(_address(fors_pref, leaf, 0xFFFF, base + local_idx))
            levels = [
                [
                    self._thash(
                        _address(fors_pref, leaf, 0, base + j),
                        self._prf_sk(_address(fors_pref, leaf, 0xFFFF, base + j)),
                    )
                    for j in range(8192)
                ]
            ]
            for h in range(13):
                cur = levels[-1]
                g_base = i * (8192 >> (h + 1))
                nxt = [
                    self._thash(_address(fors_pref, leaf, h + 1, g_base + p), cur[2 * p] + cur[2 * p + 1])
                    for p in range(len(cur) // 2)
                ]
                levels.append(nxt)
            auth = b"".join(levels[h][(local_idx >> h) ^ 1] for h in range(13))
            fors_parts.append(secret_leaf + auth)
            fors_roots.append(levels[-1][0])

        cur_msg = self._thash(_address(_prefix(0, tree, 4), leaf, 0, 0), b"".join(fors_roots))

        # 2. Hypertree: 5 layers of depth 9 (35-chain WOTS+ + 9-sibling auth path = 704 B/layer)
        ht_parts: list[bytes] = []
        cur_tree, cur_leaf = tree, leaf
        for layer in range(5):
            checksum = 480 - _nibble_sum(cur_msg)
            digits = cur_msg + _be(checksum << 4, 2)
            wots_pref = _prefix(layer, cur_tree, 0)
            wots_sig = b"".join(
                self._wots_chain_from_sk(wots_pref, cur_leaf, c, _nibble(digits, c)) for c in range(35)
            )
            levels = self._top_xmss_levels if layer == 4 else self._build_xmss_tree(layer, cur_tree)
            auth = b"".join(levels[h][(cur_leaf >> h) ^ 1] for h in range(9))
            ht_parts.append(wots_sig + auth)
            cur_msg = levels[-1][0]
            cur_leaf = cur_tree & 511
            cur_tree >>= 9

        return b"\xff" + r_rand + b"".join(fors_parts) + b"".join(ht_parts)
