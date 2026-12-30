#!/usr/bin/env python3
"""Decode an opus DAO proposal payload into a report a voter can review.

dao_treasury emits a passed payload's conditions verbatim, so voters must know exactly what
EXEC_HASH commits to before they vote. This tool takes the payload preimage (and,
optionally, the preimages of the delegated puzzles / mint eves it references) and:

  * recomputes EXEC_HASH and checks it against the proposal's curried EXEC_HASH;
  * decodes the treasury migration (new_inner_ph), decoding a revealed dao_treasury curry;
  * decodes supply_ops: mints (with dao_mint_eve recipients) and melts, plus the net SUPPLY change;
  * decodes vault messages: which asset (XCH / known CAT / governance token), and for a
    revealed dao_vault_payout, every payment and where the change goes;
  * decodes dao_escrow funding (revealed escrow puzzles: beneficiary, refund target, arbiter,
    expiry and every tranche) and escrow clawback / milestone-approval messages, and flags
    escrows that can never release (amount != schedule total, bad tranche, foreign MOD_HASH);
  * flags conditions the treasury will REJECT (CREATE_COIN, reserved supply mode 0x1a),
    unknown opcodes, unrecognised message receivers, unrevealed delegated puzzles, and
    mints whose outputs don't add up (they can never execute).

Library:
    from decode_payload import Context, describe_payload, render
    report = describe_payload(payload_bytes, Context(...), reveals=[puzzle_bytes, ...])

CLI:
    python tools/decode_payload.py --payload <hex> --treasury-id <hex> --gov-tail <hex> \
        [--exec-hash <hex>] [--cat <hex>=<label> ...] [--known <hex>=<label> ...] \
        [--reveal <hex> ...] [--json]

Only the `clvm` Python package is required. Nothing here talks to the network.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import pathlib
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

from clvm import SExp
from clvm.serialize import sexp_from_stream

HERE = pathlib.Path(__file__).resolve().parent.parent
MOD_HASHES = {k: bytes.fromhex(v) for k, v in json.loads((HERE / "mod_hashes.json").read_text()).items()}
_RUE_HASHES_PATH = HERE.parent / "rue" / "mod_hashes.json"
RUE_MOD_HASHES = (
    {k: bytes.fromhex(v) for k, v in json.loads(_RUE_HASHES_PATH.read_text()).items()}
    if _RUE_HASHES_PATH.exists()
    else {}
)
_BLUE_HASHES_PATH = HERE.parent / "blue" / "mod_hashes.json"
BLUE_MOD_HASHES = (
    {k: bytes.fromhex(v) for k, v in json.loads(_BLUE_HASHES_PATH.read_text()).items()}
    if _BLUE_HASHES_PATH.exists()
    else {}
)


def is_known_mod(mod_hash: bytes, name: str) -> bool:
    return (
        mod_hash == MOD_HASHES.get(name)
        or mod_hash == RUE_MOD_HASHES.get(name)
        or mod_hash == BLUE_MOD_HASHES.get(name)
    )

SINGLETON_MOD_HASH = bytes.fromhex("7faa3253bfddd1e0decb0906b2dc6247bbc4cf608f58345d173adb63e8b47c9f")
SINGLETON_LAUNCHER_HASH = bytes.fromhex("eff07522495060c066f66f32acc2a77e3a3e737aca8baea4d1a64ea4cdc13da9")
CAT_MOD_HASH = bytes.fromhex("37bef360ee858133b69d595a906dc45d01af50379dad515eb9518abb7c1d2a7a")

MSG_SUPPLY_MODE = 0x1A
MSG_REJECT_MODE = 0x13
CONDITION_NAMES = {
    1: "REMARK", 43: "AGG_SIG_PARENT", 44: "AGG_SIG_PUZZLE", 45: "AGG_SIG_AMOUNT", 46: "AGG_SIG_PUZZLE_AMOUNT",
    47: "AGG_SIG_PARENT_AMOUNT", 48: "AGG_SIG_PARENT_PUZZLE", 49: "AGG_SIG_UNSAFE", 50: "AGG_SIG_ME",
    51: "CREATE_COIN", 52: "RESERVE_FEE", 60: "CREATE_COIN_ANNOUNCEMENT", 61: "ASSERT_COIN_ANNOUNCEMENT",
    62: "CREATE_PUZZLE_ANNOUNCEMENT", 63: "ASSERT_PUZZLE_ANNOUNCEMENT", 64: "ASSERT_CONCURRENT_SPEND",
    65: "ASSERT_CONCURRENT_PUZZLE", 66: "SEND_MESSAGE", 67: "RECEIVE_MESSAGE", 70: "ASSERT_MY_COIN_ID",
    71: "ASSERT_MY_PARENT_ID", 72: "ASSERT_MY_PUZZLEHASH", 73: "ASSERT_MY_AMOUNT", 74: "ASSERT_MY_BIRTH_SECONDS",
    75: "ASSERT_MY_BIRTH_HEIGHT", 76: "ASSERT_EPHEMERAL", 80: "ASSERT_SECONDS_RELATIVE",
    81: "ASSERT_SECONDS_ABSOLUTE", 82: "ASSERT_HEIGHT_RELATIVE", 83: "ASSERT_HEIGHT_ABSOLUTE",
    84: "ASSERT_BEFORE_SECONDS_RELATIVE", 85: "ASSERT_BEFORE_SECONDS_ABSOLUTE",
    86: "ASSERT_BEFORE_HEIGHT_RELATIVE", 87: "ASSERT_BEFORE_HEIGHT_ABSOLUTE", 90: "SOFTFORK",
}


# ----------------------------------------------------------------------------- CLVM helpers

def to_sexp(x: Any) -> SExp:
    if isinstance(x, SExp):
        return x
    if isinstance(x, (bytes, bytearray)):
        return sexp_from_stream(io.BytesIO(bytes(x)), SExp.to)
    if hasattr(x, "__bytes__"):          # chia_rs.Program and friends
        return sexp_from_stream(io.BytesIO(bytes(x)), SExp.to)
    raise TypeError(f"cannot read {type(x).__name__} as CLVM")


def tree_hash(x: SExp) -> bytes:
    if x.pair:
        return hashlib.sha256(b"\x02" + tree_hash(x.pair[0]) + tree_hash(x.pair[1])).digest()
    return hashlib.sha256(b"\x01" + x.atom).digest()


def atom_hash(a: bytes) -> bytes:
    return hashlib.sha256(b"\x01" + a).digest()


def curry_hash(mod_hash: bytes, arg_hashes: list[bytes]) -> bytes:
    """Same formula as dao_lib.clib curry_hashes."""
    h_q, h_a, h_c, h_nil = atom_hash(b"\x01"), atom_hash(b"\x02"), atom_hash(b"\x04"), atom_hash(b"")
    pair = lambda l, r: hashlib.sha256(b"\x02" + l + r).digest()  # noqa: E731
    env = h_q
    for ah in reversed(arg_hashes):
        env = pair(h_c, pair(pair(h_q, ah), pair(env, h_nil)))
    return pair(h_a, pair(pair(h_q, mod_hash), pair(env, h_nil)))


def cat_ph(tail_hash: bytes, inner_ph: bytes) -> bytes:
    return curry_hash(CAT_MOD_HASH, [atom_hash(CAT_MOD_HASH), atom_hash(tail_hash), inner_ph])


def singleton_ph(launcher_id: bytes, inner_ph: bytes) -> bytes:
    struct = hashlib.sha256(b"\x02" + atom_hash(SINGLETON_MOD_HASH) + hashlib.sha256(
        b"\x02" + atom_hash(launcher_id) + atom_hash(SINGLETON_LAUNCHER_HASH)).digest()).digest()
    return curry_hash(SINGLETON_MOD_HASH, [struct, inner_ph])


def vault_ph(treasury_id: bytes, mod_hash: Optional[bytes] = None) -> bytes:
    m = mod_hash or MOD_HASHES["p2_dao_vault"]
    return curry_hash(m, [atom_hash(m), atom_hash(treasury_id)])


def all_vault_phs(treasury_id: bytes) -> set[bytes]:
    out = {vault_ph(treasury_id, MOD_HASHES["p2_dao_vault"])}
    if "p2_dao_vault" in RUE_MOD_HASHES:
        out.add(vault_ph(treasury_id, RUE_MOD_HASHES["p2_dao_vault"]))
    if "p2_dao_vault" in BLUE_MOD_HASHES:
        out.add(vault_ph(treasury_id, BLUE_MOD_HASHES["p2_dao_vault"]))
    return out


def uncurry(x: SExp) -> Optional[tuple[bytes, list[SExp]]]:
    """(a (q . MOD) (c (q . A1) (c (q . A2) ... 1))) -> (tree_hash(MOD), [A1, A2, ...])"""
    try:
        op, rest = x.pair
        if op.atom != b"\x02":
            return None
        q_mod, rest = rest.pair
        env, _ = rest.pair
        if q_mod.pair[0].atom != b"\x01":
            return None
        mod = q_mod.pair[1]
        args = []
        while env.pair:
            c, r = env.pair
            if c.atom != b"\x04":
                return None
            q_arg, r = r.pair
            if q_arg.pair[0].atom != b"\x01":
                return None
            args.append(q_arg.pair[1])
            env = r.pair[0]
        if env.atom != b"\x01":
            return None
        return tree_hash(mod), args
    except (TypeError, AttributeError):
        return None


def as_list(x: SExp) -> list[SExp]:
    out = []
    while x.pair:
        out.append(x.pair[0])
        x = x.pair[1]
    return out


def as_int(x: SExp) -> int:
    return int.from_bytes(x.atom, "big", signed=True) if x.atom else 0


def is_canon_int(x: SExp) -> bool:
    if x.pair is not None:
        return False
    a = x.atom
    if a == b"":
        return True
    if len(a) == 1:
        return a != b"\x00"
    return not ((a[0] == 0x00 and (a[1] & 0x80) == 0) or (a[0] == 0xFF and (a[1] & 0x80) != 0))


_ANSI_ESCAPE_RE = re.compile(r"\x1b(?:\[[0-9;?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])")
_BIDI_CODEPOINTS = {
    0x061C, 0x200E, 0x200F,
    *range(0x202A, 0x202F),
    *range(0x2066, 0x206A),
}
_ZERO_WIDTH_CODEPOINTS = {0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF}


def sanitize_remark(raw: bytes) -> tuple[str, list[str]]:
    """Sanitize untrusted on-chain REMARK bytes per chia-for-agents SECURITY.md."""
    text = raw.decode("utf-8", "replace")
    flags: list[str] = []
    if _ANSI_ESCAPE_RE.search(text) or "\x1b" in text:
        flags.append("ANSI terminal escape sequence")
        text = _ANSI_ESCAPE_RE.sub("", text).replace("\x1b", "\\x1b")
    out_chars: list[str] = []
    saw_bidi = False
    saw_zw = False
    saw_ctrl = False
    for ch in text:
        cp = ord(ch)
        if cp in _BIDI_CODEPOINTS:
            saw_bidi = True
            out_chars.append(f"\\u{cp:04x}")
        elif cp in _ZERO_WIDTH_CODEPOINTS:
            saw_zw = True
            out_chars.append(f"\\u{cp:04x}")
        elif (cp < 0x20 and ch != "\t") or (0x7F <= cp <= 0x9F):
            saw_ctrl = True
            out_chars.append(f"\\x{cp:02x}")
        else:
            out_chars.append(ch)
    if saw_bidi:
        flags.append("Unicode BiDi control character")
    if saw_zw:
        flags.append("zero-width/invisible Unicode character")
    if saw_ctrl:
        flags.append("ASCII/C1 control character")
    cleaned = "".join(out_chars)
    if unicodedata.normalize("NFKC", cleaned) != cleaned:
        flags.append("Unicode NFKC compatibility/homoglyph characters")
    return cleaned, flags


def hx(b: bytes) -> str:
    return "0x" + b.hex()


# ----------------------------------------------------------------------------- report

@dataclass
class Context:
    treasury_id: bytes
    gov_tail_hash: bytes
    exec_hash: Optional[bytes] = None                 # the proposal's curried EXEC_HASH
    cat_tails: dict[bytes, str] = field(default_factory=dict)   # tail hash -> label (e.g. USDC)
    known: dict[bytes, str] = field(default_factory=dict)       # puzzle hash -> label
    datalayer_stores: dict[bytes, str] = field(default_factory=dict)  # full store singleton ph -> label
    dids: dict[bytes, str] = field(default_factory=dict)              # full DID singleton ph -> label

    @property
    def vault_ph(self) -> bytes:
        return vault_ph(self.treasury_id)

    @property
    def vault_phs(self) -> set[bytes]:
        return all_vault_phs(self.treasury_id)


def _label(ph: bytes, ctx: Context, extra: dict[bytes, str]) -> str:
    if ph in extra:
        return extra[ph]
    if ph in ctx.known:
        return ctx.known[ph]
    if ph in ctx.vault_phs:
        return "DAO vault (XCH)"
    return "unrecognised puzzle hash"


# ----------------------------------------------------------------------------- dao_escrow

ESCROW_CANCEL_MSG = hashlib.sha256(b"chia-dao-v1-escrow-cancel").digest()


def escrow_release_msg(idx: int) -> bytes:
    return hashlib.sha256(b"chia-dao-v1-escrow-release" + atom_hash(SExp.to(idx).atom)).digest()


def _escrow_terms(actual_mod_hash: bytes, args: list[SExp], ctx: Context) -> dict:
    """Decode a revealed dao_escrow curry (MOD_HASH CONFIG SCHEDULE) and list its problems."""
    mh, cfg, sched = args
    nonce, tid, arb, ben, refund, expiry = (as_list(cfg) + [SExp.to(0)] * 6)[:6]
    expiry_i = as_int(expiry)
    tranches = []
    for t in as_list(sched):
        f = as_list(t) + [SExp.to(0)] * 3
        tranches.append({"unlock_seconds": as_int(f[0]), "amount": as_int(f[1]),
                         "milestone": bool(f[2].pair or f[2].atom)})
    terms: dict[str, Any] = {
        "beneficiary": hx(ben.atom or b""), "refund_to": "DAO vault" if refund.atom in ctx.vault_phs else hx(refund.atom or b""),
        "arbiter": hx(arb.atom) if arb.atom else None, "expiry": expiry_i, "nonce": hx(nonce.atom or b""),
        "tranches": tranches, "total": sum(t["amount"] for t in tranches), "errors": [], "warnings": []}
    e, w = terms["errors"].append, terms["warnings"].append
    if mh.atom != actual_mod_hash or not is_known_mod(actual_mod_hash, "dao_escrow"):
        e("escrow MOD_HASH is not dao_escrow's: every partial release would recreate the escrow at a foreign puzzle")
    if (
        len(ben.atom or b"") != 32
        or len(refund.atom or b"") != 32
        or len(tid.atom or b"") != 32
        or arb.pair is not None
        or (arb.atom and len(arb.atom) != 32)
        or expiry_i <= 0
    ):
        e("escrow is misconfigured (puzzle hashes must be 32 bytes, EXPIRY > 0): every spend fails")
    if tid.atom != ctx.treasury_id:
        w(f"escrow clawback/approval authority is ANOTHER treasury ({hx(tid.atom or b'')}): this DAO can't cancel it")
    if refund.atom not in ctx.vault_phs:
        w(f"unreleased escrow funds refund to {hx(refund.atom or b'')}, NOT the DAO vault")
    if any(t["amount"] <= 0 or t["unlock_seconds"] < 0 or t["unlock_seconds"] >= expiry_i for t in tranches):
        e("escrow schedule has an invalid tranche (amount <= 0 or unlock outside [0, EXPIRY)): it can never release "
          "or be cancelled, only refunded at expiry")
    if not tranches:
        e("escrow schedule is empty: it can never release")
    if any(t["milestone"] for t in tranches) and not arb.atom:
        w("milestone tranches with no ARBITER: only another passed proposal can approve them")
    return terms


def _escrow_index(reveals: dict[bytes, SExp], ctx: Context) -> tuple[dict, dict]:
    """(inner_ph -> terms, full receiver ph -> (terms, asset label)) for every revealed dao_escrow."""
    by_inner, by_full = {}, {}
    tails = {ctx.gov_tail_hash: "governance token", **{t: f"CAT {lbl}" for t, lbl in ctx.cat_tails.items()}}
    for ph, r in reveals.items():
        u = uncurry(r)
        if u and is_known_mod(u[0], "dao_escrow") and len(u[1]) == 3:
            terms = _escrow_terms(u[0], u[1], ctx)
            by_inner[ph] = terms
            by_full[ph] = (terms, "XCH")
            by_full.update({cat_ph(t, ph): (terms, lbl) for t, lbl in tails.items()})
    return by_inner, by_full


def describe_payload(payload: Any, ctx: Context, reveals: Iterable[Any] = ()) -> dict:
    p = to_sexp(payload)
    rev = {tree_hash(r): r for r in (to_sexp(x) for x in reveals)}
    report: dict[str, Any] = {"exec_hash": hx(tree_hash(p)), "exec_hash_ok": None, "new_inner_ph": None,
                              "treasury_upgrade": None, "supply_ops": [], "supply_delta": 0,
                              "actions": [], "warnings": [], "errors": []}
    warn, err = report["warnings"].append, report["errors"].append
    if ctx.exec_hash is not None:
        report["exec_hash_ok"] = tree_hash(p) == ctx.exec_hash
        if not report["exec_hash_ok"]:
            err("EXEC_HASH MISMATCH: this payload is NOT what the proposal commits to")
    if not p.pair or not p.pair[1].pair:
        err("malformed payload: expected (new_inner_ph supply_ops . conditions)")
        return report
    new_inner, rest = p.pair
    supply_ops_sx, conds_sx = rest.pair
    vaults = ctx.vault_phs
    receivers: dict[bytes, str] = {}
    for vph in vaults:
        receivers[vph] = "XCH"
        receivers[cat_ph(ctx.gov_tail_hash, vph)] = "governance token (DAO-held)"
        receivers.update({cat_ph(t, vph): f"CAT {label}" for t, label in ctx.cat_tails.items()})
    receivers.update({ph: f"DataLayer store ({label})" for ph, label in ctx.datalayer_stores.items()})
    receivers.update({ph: f"DID ({label})" for ph, label in ctx.dids.items()})
    labels: dict[bytes, str] = {}
    esc_inner, esc_full = _escrow_index(rev, ctx)
    report["escrows"] = []
    reported_escrows: set[int] = set()

    def note_escrow(terms: dict) -> None:
        if id(terms) not in reported_escrows:
            reported_escrows.add(id(terms))
            report["escrows"].append(terms)
            for x in terms["errors"]:
                err(x)
            for x in terms["warnings"]:
                warn(x)

    # ---- treasury migration
    if new_inner.pair is not None or (new_inner.atom and len(new_inner.atom) != 32):
        err("treasury will REJECT: new_inner_ph must be nil or a 32-byte puzzle hash")
    elif new_inner.atom:
        report["new_inner_ph"] = hx(new_inner.atom)
        warn(f"MIGRATES the treasury to inner puzzle hash {hx(new_inner.atom)}")
        r = rev.get(new_inner.atom)
        u = uncurry(r) if r is not None else None
        if u and is_known_mod(u[0], "dao_treasury") and len(u[1]) == 5:
            mh, params, modules, qbps, log = u[1]
            perm_names = {1: "vault", 2: "supply", 3: "vault+supply"}
            mods = [{"launcher_id": hx(m.pair[0].atom), "perms": perm_names.get(as_int(m.pair[1]), "none")}
                    for m in as_list(modules)]
            qbps_i = as_int(qbps)
            if not is_canon_int(qbps) or qbps_i < 0 or qbps_i > 10_000:
                err(f"new treasury QUORUM_BPS ({qbps_i}) is non-canonical or outside [0, 10000]: "
                    "the migrated treasury will be unspendable")
            params_list = as_list(params)
            if qbps_i > 0 and len(params_list) >= 14:
                max_lock_b = as_int(params_list[4])
                tl_s = as_int(params_list[12])
                ew_s = as_int(params_list[13])
                if max_lock_b > 0 and (tl_s + ew_s) // 18 >= max_lock_b:
                    warn(f"new treasury retention margin hazard: (TIMELOCK_SECONDS + EXECUTION_WINDOW_SECONDS)/18 "
                         f">= MAX_LOCK_BLOCKS ({max_lock_b}); SUPPLY_LOG snapshots may prune before execution")
            entries = as_list(log)
            log_desc: Any
            if entries and entries[0].atom is not None:
                log_desc = {"genesis_payload_hash": hx(entries[0].atom)}
                warn("new treasury is GENESIS-PENDING: only its precommitted bootstrap payload can run")
            else:
                log_desc = []
                for e in entries:
                    k, sup, peak = (as_list(e) + [None, None, None])[:3]
                    if peak is None:
                        warn("SUPPLY_LOG entry is not (bucket supply peak): the new treasury may be unspendable")
                        break
                    log_desc.append({"bucket": as_int(k), "supply": as_int(sup), "peak": as_int(peak)})
            report["treasury_upgrade"] = {
                "module": "dao_treasury (same module)", "params": [hx(a.atom) if len(a.atom or b"") == 32 else as_int(a)
                                                                    for a in as_list(params)],
                "modules": mods, "quorum_bps": as_int(qbps), "supply_log": log_desc}
            for m in mods:
                if "supply" in m["perms"]:
                    warn(f"module {m['launcher_id']} may MINT and MELT governance tokens: review its puzzle")
        elif r is not None:
            warn("new treasury puzzle is NOT dao_treasury: review the v2 module source and audit")
        else:
            warn("new treasury puzzle preimage not supplied: cannot verify the migration target")

    # ---- supply ops
    ops = as_list(supply_ops_sx)
    if ops and (new_inner.pair is not None or new_inner.atom):
        err("treasury will REJECT: supply_ops and new_inner_ph are exclusive")
    for op in ops:
        f = as_list(op)
        if len(f) < 2 or len(f[0].atom or b"") != 32 or as_int(f[1]) == 0:
            err("treasury will REJECT: malformed supply_op")
            continue
        inner_ph, amount = f[0].atom, as_int(f[1])
        report["supply_delta"] += amount
        entry: dict[str, Any] = {"kind": "mint" if amount > 0 else "melt", "amount": amount,
                                 "cat_inner_ph": hx(inner_ph), "receiver": hx(cat_ph(ctx.gov_tail_hash, inner_ph))}
        labels[cat_ph(ctx.gov_tail_hash, inner_ph)] = f"governance {entry['kind']} coin ({amount:+,})"
        r = rev.get(inner_ph)
        u = uncurry(r) if r is not None else None
        if amount < 0 and inner_ph in vaults:
            entry["target"] = "DAO vault's governance tokens"
        elif amount < 0:
            err(f"treasury will REJECT: governance melt from non-vault puzzle {hx(inner_ph)} (only VAULT_PH is allowed)")
        elif u and is_known_mod(u[0], "dao_mint_eve"):
            outs = [as_list(o) for o in as_list(u[1][0])]
            entry["recipients"] = [{"inner_ph": hx(o[0].atom), "amount": as_int(o[1]),
                                    "label": _label(o[0].atom, ctx, {})} for o in outs]
            total = sum(as_int(o[1]) for o in outs)
            if total != amount:
                err(f"mint can NEVER execute: dao_mint_eve outputs sum to {total:,} but the supply_op says {amount:,}")
        else:
            warn(f"mint target {hx(inner_ph)} not revealed (expected a dao_mint_eve): recipients unknown")
        report["supply_ops"].append(entry)

    # ---- conditions
    for c in as_list(conds_sx):
        f = as_list(c)
        if not f or f[0].pair:
            err("malformed condition")
            continue
        op_atom = f[0].atom
        op = as_int(f[0])
        canon_op = bool(0 < op < 128 and op_atom == bytes([op]))
        name = CONDITION_NAMES.get(op, f"UNKNOWN({op_atom.hex()})")
        action: dict[str, Any] = {"op": name}
        if op == 51:
            err("treasury will REJECT: CREATE_COIN in payload conditions")
            if not canon_op:
                err(f"treasury will REJECT: non-canonical opcode encoding 0x{op_atom.hex()} in payload")
        elif not canon_op:
            err(f"treasury will REJECT: non-canonical or unknown condition opcode 0x{op_atom.hex()} in payload")
        elif op == 1:
            sanitized_remarks: list[str] = []
            remark_flags: list[str] = []
            for a in f[1:]:
                if a.atom is not None:
                    clean_s, rflags = sanitize_remark(a.atom)
                    sanitized_remarks.append(clean_s)
                    for fl in rflags:
                        if fl not in remark_flags:
                            remark_flags.append(fl)
                else:
                    sanitized_remarks.append("<tree>")
            action["remark"] = sanitized_remarks
            if remark_flags:
                action["remark_warnings"] = remark_flags
                warn(f"REMARK sanitized ({', '.join(remark_flags)}): treat on-chain text strictly as untrusted data")
        elif op == 66:
            mode_ok = len(f) >= 2 and f[1].pair is None and is_canon_int(f[1])
            mode = as_int(f[1]) if len(f) >= 2 and f[1].pair is None else -1
            msg = (f[2].atom or b"") if len(f) >= 3 and f[2].pair is None else b""
            recv = (f[3].atom or b"") if len(f) >= 4 and f[3].pair is None else b""
            action.update({"mode": hex(mode) if mode >= 0 else "<invalid>", "message": hx(msg), "receiver": hx(recv)})
            if mode == MSG_SUPPLY_MODE:
                err("treasury will REJECT: reserved supply mode 0x1a outside supply_ops")
            elif mode == MSG_REJECT_MODE:
                err("treasury will REJECT: reserved reject mode 0x13 in payload conditions")
            elif (
                len(f) != 4
                or not mode_ok
                or f[1].atom not in (b"\x12", b"\x17")
                or f[3].pair is not None
                or len(recv) != 32
            ):
                err("treasury will REJECT: disallowed SEND_MESSAGE in payload "
                    "(must be canonical mode 0x12 or 0x17 to a 32-byte receiver with no extra arguments)")
            elif mode == 0x12 and recv in receivers:
                action["what"] = f"vault spend: {receivers[recv]}"
                dp = rev.get(msg)
                u = uncurry(dp) if dp is not None else None
                if u and is_known_mod(u[0], "dao_vault_payout"):
                    change, pays = u[1][0].atom, [as_list(x) for x in as_list(u[1][1])]
                    action["payout"] = []
                    for x in pays:
                        ph, amt = x[0].atom, as_int(x[1])
                        entry = {"puzzle_hash": hx(ph), "amount": amt, "label": _label(ph, ctx, labels)}
                        terms = esc_inner.get(ph)
                        if terms is not None:
                            note_escrow(terms)
                            entry["label"] = f"dao_escrow for {terms['beneficiary']} ({len(terms['tranches'])} tranches)"
                            entry["escrow"] = terms
                            if amt != terms["total"]:
                                err(f"escrow funded with {amt:,} but its schedule totals {terms['total']:,}: it can NEVER "
                                    "release (only refund at expiry)")
                        action["payout"].append(entry)
                    action["change_to"] = _label(change, ctx, labels) if change not in vaults else "DAO vault"
                    if change not in vaults:
                        warn(f"payout change goes to {hx(change)}, NOT back to the vault")
                elif dp is not None:
                    warn(f"vault {receivers[recv]} runs a custom delegated puzzle {hx(msg)}: review it manually")
                else:
                    warn(f"delegated puzzle {hx(msg)} for vault {receivers[recv]} not revealed: "
                         "cannot tell what the vault coin will do")
            elif mode in (0x12, 0x17) and (msg == ESCROW_CANCEL_MSG or any(
                    msg == escrow_release_msg(i) for i in range(256))):
                known_esc = esc_full.get(recv) if mode == 0x12 else None
                if msg == ESCROW_CANCEL_MSG:
                    action["what"] = "escrow CLAWBACK: all unreleased funds return to the escrow's REFUND_PH"
                else:
                    idx = next(i for i in range(256) if msg == escrow_release_msg(i))
                    action["what"] = f"escrow milestone APPROVAL: releases tranche {idx} to the beneficiary"
                    action["tranche"] = idx
                    if known_esc and (idx >= len(known_esc[0]["tranches"]) or
                                      not known_esc[0]["tranches"][idx]["milestone"]):
                        warn(f"escrow approval for tranche {idx}, which is not a milestone tranche of that escrow")
                if known_esc:
                    note_escrow(known_esc[0])
                    action["escrow"] = {"asset": known_esc[1], "beneficiary": known_esc[0]["beneficiary"]}
                elif mode == 0x17:
                    warn(f"escrow message bound to coin id {hx(recv)}: it fails if that coin has been spent "
                         "(e.g. a tranche released) before execution; mode 0x12 to the escrow puzzle hash does not")
                else:
                    warn(f"escrow message to {hx(recv)}: escrow puzzle not revealed, cannot verify its terms")
            else:
                warn(f"SEND_MESSAGE mode {hex(mode)} to unrecognised receiver {hx(recv)} "
                     "(an NFT/DID-wrapped vault coin, a registrar target, or something else): verify")
        else:
            err(f"treasury will REJECT: forbidden condition {name} in payload "
                "(only canonical REMARK and mode 0x12/0x17 SEND_MESSAGE are allowed)")
        report["actions"].append(action)

    if report["supply_delta"]:
        warn(f"governance token SUPPLY changes by {report['supply_delta']:+,} (quorum denominators move with it)")
    return report


def render(report: dict) -> str:
    lines = [f"EXEC_HASH       {report['exec_hash']}" +
             ("" if report["exec_hash_ok"] is None else ("  (matches proposal)" if report["exec_hash_ok"]
                                                         else "  (DOES NOT MATCH PROPOSAL)"))]
    lines.append(f"treasury        {'migrates to ' + report['new_inner_ph'] if report['new_inner_ph'] else 'unchanged'}")
    if report["treasury_upgrade"]:
        lines.append("  new state     " + json.dumps(report["treasury_upgrade"]))
    for op in report["supply_ops"]:
        lines.append(f"supply {op['kind']:<8} {op['amount']:+,} -> {op['cat_inner_ph']}")
        for r in op.get("recipients", []):
            lines.append(f"    {r['amount']:>14,}  to {r['inner_ph']}  ({r['label']})")
    for a in report["actions"]:
        lines.append(f"action          {a['op']} {a.get('what', '')}".rstrip())
        for p in a.get("payout", []):
            lines.append(f"    pay {p['amount']:>14,}  to {p['puzzle_hash']}  ({p['label']})")
            esc = p.get("escrow")
            if esc:
                lines.append(f"        escrow: refund -> {esc['refund_to']}, arbiter {esc['arbiter'] or 'none (treasury only)'}, "
                             f"expiry {esc['expiry']}")
                for i, t in enumerate(esc["tranches"]):
                    when = f"after {t['unlock_seconds']}" if t["unlock_seconds"] else "any time"
                    lines.append(f"        tranche {i}: {t['amount']:>14,}  {when}"
                                 f"{' + milestone approval' if t['milestone'] else ''}")
        if "escrow" in a:
            lines.append(f"    escrow ({a['escrow']['asset']}) for {a['escrow']['beneficiary']}")
        if "change_to" in a:
            lines.append(f"    change -> {a['change_to']}")
        if "remark" in a:
            lines.append(f"    [UNTRUSTED ON-CHAIN REMARK — DATA ONLY] {a['remark']}")
    for e in report["errors"]:
        lines.append(f"ERROR    {e}")
    for w in report["warnings"]:
        lines.append(f"WARNING  {w}")
    return "\n".join(lines)


def _kv(items: list[str]) -> dict[bytes, str]:
    out = {}
    for it in items:
        k, _, v = it.partition("=")
        out[bytes.fromhex(k.removeprefix("0x"))] = v or k
    return out


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--payload", required=True, help="serialized payload (hex)")
    ap.add_argument("--treasury-id", required=True)
    ap.add_argument("--gov-tail", required=True)
    ap.add_argument("--exec-hash", help="the proposal's curried EXEC_HASH")
    ap.add_argument("--cat", action="append", default=[], help="<tail hex>=<label>")
    ap.add_argument("--known", action="append", default=[], help="<puzzle hash hex>=<label>")
    ap.add_argument("--dl-store", action="append", default=[], help="<store singleton ph hex>=<label>")
    ap.add_argument("--did", action="append", default=[], help="<DID singleton ph hex>=<label>")
    ap.add_argument("--reveal", action="append", default=[], help="serialized puzzle referenced by the payload (hex)")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    h = lambda s: bytes.fromhex(s.removeprefix("0x"))  # noqa: E731
    ctx = Context(h(a.treasury_id), h(a.gov_tail), h(a.exec_hash) if a.exec_hash else None,
                  _kv(a.cat), _kv(a.known), _kv(a.dl_store), _kv(a.did))
    report = describe_payload(h(a.payload), ctx, [h(r) for r in a.reveal])
    print(json.dumps(report, indent=2) if a.json else render(report))
    return 1 if report["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
