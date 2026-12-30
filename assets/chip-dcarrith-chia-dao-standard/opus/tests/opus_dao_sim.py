"""Consensus-accurate mini simulator + puzzle drivers for the opus DAO suite.

Every bundle is validated by chia_rs, the same Rust consensus code the full node runs:
  * validate_clvm_and_signature  -> CLVM execution, condition parsing, CHIP-25 message
                                    matching, conservation, BLS aggregate signature
  * check_time_locks             -> absolute/relative/before/birth timelocks vs coin records
MEMPOOL_MODE flags are used, so strict-argument and unknown-opcode rules apply too.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import pathlib
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

from clvm import SExp
from clvm.serialize import sexp_from_stream

import chia_puzzles_py.programs as cp
from chia_rs import (
    AugSchemeMPL,
    Coin,
    CoinRecord,
    CoinSpend,
    ConsensusConstants,
    G1Element,
    G2Element,
    MEMPOOL_MODE,
    PrivateKey,
    Program,
    SpendBundle,
    check_time_locks,
    get_flags_for_height_and_constants,
    validate_clvm_and_signature,
)

HERE = pathlib.Path(__file__).resolve().parent.parent

# ----------------------------------------------------------------------------- constants

MAINNET_GENESIS = bytes.fromhex("ccd5bb71183532bff220ba46c268991a3ff07eb358e8255a65c30a2dce0e5fbb")


def _agg_sig_data(op: int) -> bytes:
    return hashlib.sha256(MAINNET_GENESIS + bytes([op])).digest()


CONSTANTS = ConsensusConstants(
    SLOT_BLOCKS_TARGET=32, MIN_BLOCKS_PER_CHALLENGE_BLOCK=16, MAX_SUB_SLOT_BLOCKS=128,
    NUM_SPS_SUB_SLOT=64, SUB_SLOT_ITERS_STARTING=2**27, DIFFICULTY_CONSTANT_FACTOR=2**67,
    DIFFICULTY_STARTING=7, DIFFICULTY_CHANGE_MAX_FACTOR=3, SUB_EPOCH_BLOCKS=384,
    EPOCH_BLOCKS=4608, SIGNIFICANT_BITS=8, DISCRIMINANT_SIZE_BITS=1024,
    NUMBER_ZERO_BITS_PLOT_FILTER_V1=9, NUMBER_ZERO_BITS_PLOT_FILTER_V2=9,
    MIN_PLOT_SIZE_V1=32, MAX_PLOT_SIZE_V1=50, PLOT_SIZE_V2=28, SUB_SLOT_TIME_TARGET=600,
    NUM_SP_INTERVALS_EXTRA=3, MAX_FUTURE_TIME2=120, NUMBER_OF_TIMESTAMPS=11,
    GENESIS_CHALLENGE=MAINNET_GENESIS,
    AGG_SIG_ME_ADDITIONAL_DATA=MAINNET_GENESIS,
    AGG_SIG_PARENT_ADDITIONAL_DATA=_agg_sig_data(43),
    AGG_SIG_PUZZLE_ADDITIONAL_DATA=_agg_sig_data(44),
    AGG_SIG_AMOUNT_ADDITIONAL_DATA=_agg_sig_data(45),
    AGG_SIG_PUZZLE_AMOUNT_ADDITIONAL_DATA=_agg_sig_data(46),
    AGG_SIG_PARENT_AMOUNT_ADDITIONAL_DATA=_agg_sig_data(47),
    AGG_SIG_PARENT_PUZZLE_ADDITIONAL_DATA=_agg_sig_data(48),
    GENESIS_PRE_FARM_POOL_PUZZLE_HASH=bytes(32), GENESIS_PRE_FARM_FARMER_PUZZLE_HASH=bytes(32),
    MAX_VDF_WITNESS_SIZE=64, MEMPOOL_BLOCK_BUFFER=10, MAX_COIN_AMOUNT=2**64 - 1,
    MAX_BLOCK_COST_CLVM=11_000_000_000, COST_PER_BYTE=12_000, WEIGHT_PROOF_THRESHOLD=2,
    WEIGHT_PROOF_RECENT_BLOCKS=1000, MAX_BLOCK_COUNT_PER_REQUESTS=32, BLOCKS_CACHE_SIZE=4608 + 128 * 4,
    MAX_GENERATOR_REF_LIST_SIZE=512, POOL_SUB_SLOT_ITERS=37_600_000_000,
    # Mainnet today: 2.0 hard fork active, SOFT_FORK8/9 active, HARD_FORK2 still in the future.
    HARD_FORK_HEIGHT=0, HARD_FORK2_HEIGHT=0xFFFFFFFA, SOFT_FORK8_HEIGHT=0, SOFT_FORK9_HEIGHT=0,
    PLOT_V1_PHASE_OUT_EPOCH_BITS=8, PLOT_FILTER_128_HEIGHT=10_542_000, PLOT_FILTER_64_HEIGHT=15_592_000,
    PLOT_FILTER_32_HEIGHT=20_643_000, MIN_PLOT_STRENGTH=2, MAX_PLOT_STRENGTH=32,
    PLOT_FILTER_V2_RELATIVE_HEIGHT=[0] * 9, FILTER_WINDOW_SIZE=1, MAX_EFFECTIVE_PLOT_FILTER_BITS=16,
    TESTNET=False,
)
MAX_COST = 11_000_000_000 // 2

# ----------------------------------------------------------------------------- CLVM helpers


def _to_sexp(x: Any):
    if isinstance(x, Program):
        return sexp_from_stream(io.BytesIO(bytes(x)), SExp.to)
    if isinstance(x, SExp):
        return x
    if isinstance(x, tuple):
        assert len(x) == 2
        return SExp.to((_to_sexp(x[0]), _to_sexp(x[1])))
    if isinstance(x, list):
        acc = SExp.null()
        for item in reversed(x):
            acc = SExp.to((_to_sexp(item), acc))
        return acc
    if x is None:
        return SExp.null()
    return SExp.to(bytes(x) if isinstance(x, (bytes, bytearray)) else x)


def P(x: Any) -> Program:
    """Build a chia_rs Program. NOTE: chia_rs Program.to() flattens nested pair Programs
    into atoms, so trees are assembled with the reference `clvm` library instead."""
    if isinstance(x, Program):
        return x
    return Program.from_bytes(_to_sexp(x).as_bin())


DAO_SUITE = os.environ.get("DAO_SUITE", "opus").strip().lower()
if DAO_SUITE not in ("opus", "rue", "blue"):
    raise ValueError(f"Unsupported DAO_SUITE={DAO_SUITE!r}; expected 'opus', 'rue', or 'blue'")
RUE_DIST = HERE.parent / "rue" / "dist"
BLUE_DIST = HERE.parent / "blue" / "dist"


def load_hex(name: str) -> Program:
    if DAO_SUITE == "rue":
        hex_path = RUE_DIST / f"{name}.clsp.hex"
    elif DAO_SUITE == "blue":
        hex_path = BLUE_DIST / f"{name}.clsp.hex"
    else:
        hex_path = HERE / f"{name}.clsp.hex"
    return Program.fromhex(hex_path.read_text().strip())


def canonical(name: str) -> Program:
    return Program.from_bytes(bytes(getattr(cp, name)))


def curry(mod: Program, *args: Any) -> Program:
    env_bytes = b"\x01"
    for a in reversed(args):
        env_bytes = b"\xff\x04\xff\xff\x01" + bytes(P(a)) + b"\xff" + env_bytes + b"\x80"
    return Program.from_bytes(b"\xff\x02\xff\xff\x01" + bytes(P(mod)) + b"\xff" + env_bytes + b"\x80")


def th(x: Any) -> bytes:
    return bytes(P(x).get_tree_hash())


def to_py(node) -> Any:
    """LazyNode -> nested python (bytes atoms, tuples for pairs)."""
    if node.pair is not None:
        return (to_py(node.pair[0]), to_py(node.pair[1]))
    return node.atom


# Every (puzzle, solution) the suite executes is offered to these callables as serialized
# bytes. Empty in normal runs; tools/clsp_coverage.py installs a recorder to measure
# Chialisp branch coverage by replaying the captured spends in an instrumented interpreter.
TRACE_HOOKS: list = []


def _trace(puzzle: Program, solution: Any) -> None:
    if TRACE_HOOKS:
        pz, sol = bytes(puzzle), bytes(P(solution))
        for hook in TRACE_HOOKS:
            hook(pz, sol)


def run_raw(puzzle: Program, solution: Program):
    """puzzle.run_rust() that is visible to TRACE_HOOKS. Returns (cost, LazyNode)."""
    _trace(puzzle, solution)
    return puzzle.run_rust(MAX_COST, 0, solution)


def run(puzzle: Program, solution: Program):
    cost, node = run_raw(puzzle, solution)
    return to_py(node)


def coin_id(c: Coin) -> bytes:
    return bytes(c.name())


def int_to_bytes(v: int) -> bytes:
    if v == 0:
        return b""
    n = (v.bit_length() + 8) // 8
    return v.to_bytes(n, "big", signed=True)


# ----------------------------------------------------------------------------- puzzles

MODS = {n: load_hex(n) for n in
        ["dao_treasury", "dao_proposal", "dao_vote_lockup", "dao_council", "p2_dao_vault", "dao_vault_payout",
         "dao_gov_tail", "dao_mint_eve", "dao_member_lockup", "dao_allowance", "dao_registry", "dao_escrow",
         "dao_shrincs_member"]}
MOD_HASH = {n: bytes(p.get_tree_hash()) for n, p in MODS.items()}

SINGLETON_MOD = canonical("SINGLETON_TOP_LAYER_V1_1")
SINGLETON_LAUNCHER = canonical("SINGLETON_LAUNCHER")
CAT_MOD = canonical("CAT_PUZZLE")
GENESIS_BY_COIN_ID = canonical("GENESIS_BY_COIN_ID")
BLS_MEMBER = canonical("BLS_MEMBER")
SECP256R1_MEMBER = canonical("SECP256R1_MEMBER")
SECP256K1_MEMBER = canonical("SECP256K1_MEMBER")
PASSKEY_MEMBER = canonical("PASSKEY_MEMBER")
SINGLETON_MEMBER = canonical("SINGLETON_MEMBER")
NFT_STATE_LAYER = canonical("NFT_STATE_LAYER")
NFT_OWNERSHIP_LAYER = canonical("NFT_OWNERSHIP_LAYER")
NFT_ROYALTY_TRANSFER = canonical("NFT_OWNERSHIP_TRANSFER_PROGRAM_ONE_WAY_CLAIM_WITH_ROYALTIES")
NFT_METADATA_UPDATER = canonical("NFT_METADATA_UPDATER_DEFAULT")
SINGLETON_MOD_HASH = bytes(SINGLETON_MOD.get_tree_hash())
LAUNCHER_HASH = bytes(SINGLETON_LAUNCHER.get_tree_hash())
CAT_MOD_HASH = bytes(CAT_MOD.get_tree_hash())

ANYONE = P(1)  # "conditions = solution" test puzzle for funding coins
ANYONE_PH = bytes(ANYONE.get_tree_hash())


def atom(v: int) -> bytes:
    """Minimal CLVM encoding of an integer (what `sha256` sees for a numeric argument)."""
    return SExp.to(v).atom


def sha(*parts: bytes) -> bytes:
    return hashlib.sha256(b"".join(parts)).digest()


def singleton_struct(launcher_id: bytes):
    return (SINGLETON_MOD_HASH, (launcher_id, LAUNCHER_HASH))


def singleton_puzzle(launcher_id: bytes, inner: Program) -> Program:
    return curry(SINGLETON_MOD, singleton_struct(launcher_id), inner)


def cat_puzzle(tail_hash: bytes, inner: Program) -> Program:
    return curry(CAT_MOD, CAT_MOD_HASH, tail_hash, inner)


def lockup_puzzle(max_lock: int, owner_pk: bytes, active_votes: list, mod: str = "dao_vote_lockup") -> Program:
    return curry(MODS[mod], MOD_HASH[mod], max_lock, owner_pk, P([(pid, end) for pid, end in active_votes]))


def member_lockup_puzzle(max_lock: int, owner_pk: bytes, active_votes: list) -> Program:
    return lockup_puzzle(max_lock, owner_pk, active_votes, mod="dao_member_lockup")


def vault_puzzle(treasury_id: bytes) -> Program:
    return curry(MODS["p2_dao_vault"], MOD_HASH["p2_dao_vault"], treasury_id)


def payout_puzzle(change_ph: bytes, payments: list) -> Program:
    return curry(MODS["dao_vault_payout"], change_ph, P(payments))


def escrow_puzzle(config: list, schedule: list) -> Program:
    """dao_escrow. config = [nonce, treasury_id, arbiter_id|0, beneficiary_ph, refund_ph, expiry];
    schedule = [[unlock_seconds, amount, needs_approval], ...] in release order."""
    return curry(MODS["dao_escrow"], MOD_HASH["dao_escrow"], P(config), P(schedule))


def escrow_release_msg(idx: int) -> bytes:
    return hashlib.sha256(b"chia-dao-v1-escrow-release" + hashlib.sha256(b"\x01" + SExp.to(idx).atom).digest()).digest()


ESCROW_CANCEL_MSG = hashlib.sha256(b"chia-dao-v1-escrow-cancel").digest()


def council_puzzle(m: int, root: bytes) -> Program:
    return curry(MODS["dao_council"], m, root)


def shrincs_member_puzzle(public_key: bytes) -> Program:
    return curry(MODS["dao_shrincs_member"], public_key)


def gov_tail(treasury_id: bytes, eve_parent_ph: bytes | int = 0) -> Program:
    """dao_gov_tail. eve_parent_ph = VAULT_PH for token DAOs, 0 (nil) for membership tokens."""
    return curry(MODS["dao_gov_tail"], treasury_id, eve_parent_ph)


def mint_eve_puzzle(outputs: list) -> Program:
    """outputs = [(inner_ph, amount, memos_or_0), ...]"""
    return curry(MODS["dao_mint_eve"], P([[ph, amt, memos] for ph, amt, memos in outputs]))


def nft_inner(metadata: Any, owner: bytes | int, transfer_program: Program, p2: Program,
              updater: Program = None) -> Program:
    """Canonical NFT1 singleton inner: state_layer(metadata, updater, ownership_layer(owner, tp, p2))."""
    updater_ph = bytes((updater or NFT_METADATA_UPDATER).get_tree_hash())
    own = curry(NFT_OWNERSHIP_LAYER, NFT_OWNERSHIP_LAYER.get_tree_hash(), owner, transfer_program, p2)
    return curry(NFT_STATE_LAYER, NFT_STATE_LAYER.get_tree_hash(), P(metadata), updater_ph, own)


def nft_puzzle(launcher_id: bytes, metadata: Any, owner: bytes | int, transfer_program: Program,
               p2: Program, updater: Program = None) -> Program:
    return singleton_puzzle(launcher_id, nft_inner(metadata, owner, transfer_program, p2, updater))


def royalty_transfer_program(launcher_id: bytes, royalty_ph: bytes, royalty_bps: int) -> Program:
    return curry(NFT_ROYALTY_TRANSFER, singleton_struct(launcher_id), royalty_ph, royalty_bps)


@dataclass
class Params:
    treasury_id: bytes
    gov_tail_hash: bytes
    max_lock_blocks: int
    guardian_id: bytes
    guardian_sunset: int
    quorum: int
    pass_bps: int
    min_review_blocks: int
    min_voting_blocks: int
    timelock_seconds: int
    execution_window_seconds: int
    proposal_bond: int
    proposal_mod_hash: bytes = MOD_HASH["dao_proposal"]
    lockup_mod_hash: bytes = MOD_HASH["dao_vote_lockup"]

    @property
    def vault_ph(self) -> bytes:
        return bytes(vault_puzzle(self.treasury_id).get_tree_hash())

    def as_list(self) -> list:
        return [self.treasury_id, self.proposal_mod_hash, self.lockup_mod_hash, self.gov_tail_hash,
                self.max_lock_blocks, self.vault_ph, self.guardian_id, self.guardian_sunset, self.quorum,
                self.pass_bps, self.min_review_blocks, self.min_voting_blocks, self.timelock_seconds,
                self.execution_window_seconds, self.proposal_bond]


@dataclass
class ProposalState:
    proposal_id: bytes
    proposer_ph: bytes
    exec_hash: bytes
    voting_start: int
    voting_end: int
    state: int = 0
    yes: int = 0
    no: int = 0
    abstain: int = 0


def proposal_inner(params: Params, s: ProposalState) -> Program:
    return curry(MODS["dao_proposal"], P(params.as_list()), s.proposal_id, s.proposer_ph, s.exec_hash,
                 s.voting_start, s.voting_end, s.state, s.yes, s.no, s.abstain)


# ----------------------------------------------------------------------------- treasury model

SUPPLY_SLACK = 64
RETENTION_FACTOR = 3
LOG_BUCKETS = 32


def log_to_clvm(log: Any) -> Program:
    """SUPPLY_LOG: list of (bucket, supply, peak) newest first, or a bytes genesis payload hash."""
    if isinstance(log, (bytes, bytearray)):
        return P([bytes(log)])
    return P([[k, s, p] for k, s, p in log])


def treasury_inner(params: Params, modules: list, quorum_bps: int, log: Any) -> Program:
    """modules = [(launcher_id, perms), ...]"""
    return curry(MODS["dao_treasury"], MOD_HASH["dao_treasury"], P(params.as_list()),
                 P([(lid, perms) for lid, perms in modules]), quorum_bps, log_to_clvm(log))


GENESIS_LOG = [(0, 0, 0)]


def log_bucket(max_lock: int) -> int:
    return 1 + max_lock // LOG_BUCKETS


def log_supply_at(log: list, s: int, max_lock: int) -> int:
    """Python mirror of dao_treasury supply_at: max of peaks in buckets [(s-SLACK)//G, s//G],
    else the value carried in from the newest older entry."""
    g = log_bucket(max_lock)
    b, wlo = s // g, (s - SUPPLY_SLACK) // g
    acc = -1
    for k, sup, peak in log:
        if k > b:
            continue
        if k < wlo:
            return max(acc, sup)
        acc = max(acc, peak)
    if acc < 0:
        raise LookupError("supply snapshot unavailable")
    return acc


def log_update(log: list, delta: int, now_h: int, max_lock: int) -> list:
    """Python mirror of dao_treasury log_update (raises ValueError where the puzzle raises)."""
    if delta == 0:
        return list(log)
    g = log_bucket(max_lock)
    lk, ls, lp = log[0]
    new_s = ls + delta
    if new_s < 0:
        raise ValueError("bad supply update")
    k = max(now_h // g, lk)
    if k == lk:
        head, base = (k, new_s, max(lp, new_s)), log[1:]
    else:
        head, base = (k, new_s, max(ls, new_s)), list(log)
    cutoff = (now_h - RETENTION_FACTOR * max_lock - SUPPLY_SLACK) // g - 1
    kept = []
    for e in base:
        kept.append(e)
        if e[0] <= cutoff:
            break
    return [head] + kept


def allowance_inner(config: list, epoch_start: int, epoch_spent: list) -> Program:
    """config = [treasury_id, council_id, payout_mod_hash, vault_ph, epoch_seconds, allowances]"""
    return curry(MODS["dao_allowance"], MOD_HASH["dao_allowance"], P(config), epoch_start, P(list(epoch_spent)))


def next_epoch_spent(allowances: list, spent: list, key: Any, total: int, reset: bool) -> list:
    """Python mirror of dao_allowance update_spent (without the cap check)."""
    out = []
    for i, (k, _cap) in enumerate(allowances):
        base = 0 if reset else (spent[i] if i < len(spent) else 0)
        out.append(base + total if k == key else base)
    return out


def module_message(requests: list) -> bytes:
    return sha(b"chia-dao-v1-module", th(requests))


# ----------------------------------------------------------------------------- indexed merkle tree

IMT_DEPTH = 32
H_NIL = sha(b"\x01")
IMT_EMPTY = sha(b"\x01", H_NIL)
_ZEROS = [IMT_EMPTY]
for _ in range(IMT_DEPTH):
    _ZEROS.append(sha(b"\x02", _ZEROS[-1], _ZEROS[-1]))


def imt_leaf_node(leaf: list) -> bytes:
    return sha(b"\x01", th(leaf))


def _key(v: bytes) -> bytes:
    return v  # values compare as unsigned big-endian byte strings (CLVM >s); b"" is the minimum


class IMT:
    """Sparse Python model of dao_registry's indexed Merkle tree."""

    def __init__(self):
        self.leaves: list[list] = [[b"", b"", b""]]       # sentinel (() () ())
        self.nodes: dict[tuple[int, int], bytes] = {}
        self._set(0, imt_leaf_node(self._clvm_leaf(0)))

    # leaves hold python values: [value(bytes), next(bytes, b"" = +inf), data(list or b"")]
    def _clvm_leaf(self, i: int):
        v, n, d = self.leaves[i]
        return [v or 0, n or 0, d or 0]

    def _node(self, level: int, idx: int) -> bytes:
        return self.nodes.get((level, idx), _ZEROS[level])

    def _set(self, idx: int, leaf_node: bytes) -> None:
        self.nodes[(0, idx)] = leaf_node
        for level in range(IMT_DEPTH):
            idx >>= 1
            self.nodes[(level + 1, idx)] = sha(b"\x02", self._node(level, 2 * idx), self._node(level, 2 * idx + 1))

    @property
    def root(self) -> bytes:
        return self._node(IMT_DEPTH, 0)

    @property
    def size(self) -> int:
        return len(self.leaves)

    def path(self, idx: int) -> list[bytes]:
        out = []
        for level in range(IMT_DEPTH):
            out.append(self._node(level, idx ^ 1))
            idx >>= 1
        return out

    def find(self, value: bytes) -> int | None:
        for i, (v, _, _) in enumerate(self.leaves):
            if v == value and i:
                return i
        return None

    def low_index(self, value: bytes) -> int:
        for i, (v, n, _) in enumerate(self.leaves):
            if _key(v) < _key(value) and (n == b"" or _key(value) < _key(n)):
                return i
        raise ValueError("value already present")

    def _put(self, idx: int, leaf: list) -> None:
        if idx == len(self.leaves):
            self.leaves.append(leaf)
        else:
            self.leaves[idx] = leaf
        self._set(idx, imt_leaf_node(self._clvm_leaf(idx)))

    # -- ops: each returns the on-chain op (with proofs) and applies it
    # leaf data: [1, pk, epoch] active / [0, votes_hash, epoch] revoked; epoch 0 encodes as ()
    def enroll(self, nullifier: bytes, pk: bytes) -> list:
        lo = self.low_index(nullifier)
        low_leaf = self._clvm_leaf(lo)
        low_path = self.path(lo)
        lv, ln, ld = self.leaves[lo]
        self._put(lo, [lv, nullifier, ld])
        new_idx = self.size
        new_path = self.path(new_idx)
        self._put(new_idx, [nullifier, ln, [1, pk, 0]])
        return [1, nullifier, pk, low_leaf, lo, low_path, new_path]

    def revoke(self, nullifier: bytes, votes_hash: bytes) -> list:
        i = self.find(nullifier)
        v, n, d = self.leaves[i]
        assert d and d[0] == 1, "not active"
        op = [2, nullifier, n or 0, d[1], votes_hash, d[2], i, self.path(i)]
        self._put(i, [v, n, [0, votes_hash, d[2]]])
        return op

    def reenroll(self, nullifier: bytes, new_pk: bytes) -> list:
        i = self.find(nullifier)
        v, n, d = self.leaves[i]
        assert d and d[0] == 0, "not revoked"
        op = [3, nullifier, new_pk, n or 0, d[1], d[2], i, self.path(i)]
        self._put(i, [v, n, [1, new_pk, d[2] + 1]])
        return op

    def epoch_of(self, nullifier: bytes) -> int:
        return self.leaves[self.find(nullifier)][2][2]

    def votes_hash_of(self, nullifier: bytes) -> bytes:
        return self.leaves[self.find(nullifier)][2][1]


def registry_inner(config: list, root: bytes, size: int) -> Program:
    """config = [treasury_id, registrar_id, issuer_pk_or_0, member_lockup_mod_hash, mint_eve_mod_hash, max_lock]"""
    return curry(MODS["dao_registry"], MOD_HASH["dao_registry"], P(config), root, size)


def registry_semantic(ops: list) -> list:
    return [[2, op[1]] if op[0] == 2 else [op[0], op[1], op[2]] for op in ops]


def registry_effects(ops: list, max_lock: int) -> tuple[list, list]:
    """(OUTPUTS for dao_mint_eve, treasury requests) produced by a registry batch.
    OUTPUTS are newest-op-first, as the puzzle's fold builds them."""
    outputs, revokes = [], []
    for op in ops:
        if op[0] == 1:
            outputs.insert(0, [member_lockup_ph(max_lock, op[2], H_NIL), 1, 0])
        elif op[0] == 2:
            revokes.insert(0, [2, member_lockup_ph(max_lock, op[3], op[4]), -1])
        else:
            outputs.insert(0, [member_lockup_ph(max_lock, op[2], op[4]), 1, 0])
    reqs = ([[2, th(mint_eve_puzzle(outputs)), len(outputs)]] if outputs else []) + revokes
    return outputs, reqs


def member_lockup_ph(max_lock: int, pk: bytes, votes_hash: bytes) -> bytes:
    """Puzzle hash of dao_member_lockup curried with an ACTIVE_VOTES whose tree hash is votes_hash."""
    mh = MOD_HASH["dao_member_lockup"]
    return curry_hashes(mh, [sha(b"\x01", mh), sha(b"\x01", atom(max_lock)), sha(b"\x01", pk), votes_hash])


def curry_hashes(mod_hash: bytes, arg_hashes: list[bytes]) -> bytes:
    h_q, h_c, h_a = sha(b"\x01", b"\x01"), sha(b"\x01", b"\x04"), sha(b"\x01", b"\x02")
    env = h_q
    for ah in reversed(arg_hashes):
        env = sha(b"\x02", h_c, sha(b"\x02", sha(b"\x02", h_q, ah), sha(b"\x02", env, H_NIL)))
    return sha(b"\x02", h_a, sha(b"\x02", sha(b"\x02", h_q, mod_hash), sha(b"\x02", env, H_NIL)))


# ----------------------------------------------------------------------------- merkle (council)


def leaf_hash(member_puzzle: Program) -> bytes:
    return hashlib.sha256(b"\x01" + bytes(member_puzzle.get_tree_hash())).digest()


@dataclass(frozen=True)
class _Leaf:
    index: int
    puzzle: Program


def _tree(items: list):
    if len(items) == 1:
        return items[0]
    mid = (len(items) + 1) // 2
    return (_tree(items[:mid]), _tree(items[mid:]))


def merkle_root(members: list[Program]) -> bytes:
    def h(t):
        if isinstance(t, tuple):
            return hashlib.sha256(b"\x02" + h(t[0]) + h(t[1])).digest()
        return leaf_hash(t)
    return h(_tree(members))


def merkle_proof(members: list[Program], reveal: dict[int, Program]) -> Any:
    """Build a member_proof revealing leaves at the given indices with their solutions.
    Unrevealed subtrees are pruned to their 32-byte hash."""

    def contains_reveal(t) -> bool:
        if isinstance(t, tuple):
            return contains_reveal(t[0]) or contains_reveal(t[1])
        return t.index in reveal

    def hash_of(t) -> bytes:
        if isinstance(t, tuple):
            return hashlib.sha256(b"\x02" + hash_of(t[0]) + hash_of(t[1])).digest()
        return leaf_hash(t.puzzle)

    def build(t):
        if not contains_reveal(t):
            return hash_of(t)
        if isinstance(t, tuple):
            return (build(t[0]), build(t[1]))
        return (0, (t.puzzle, reveal[t.index]))  # (() member_puzzle . member_solution)

    return build(_tree([_Leaf(i, m) for i, m in enumerate(members)]))


# ----------------------------------------------------------------------------- simulator


class SpendFailure(Exception):
    pass


def _explain_raise(spends: list, err: Exception) -> str:
    """For a 'clvm raise', re-run each spend alone and report the raised message (e.g.
    "treasury: allowance exceeded"), so tests can pin WHY a puzzle refused. An empty
    message means a bare (x), e.g. a CAT-layer assert."""
    if "clvm raise" not in str(err):
        return ""
    for s in spends:
        try:
            s.puzzle_reveal.run_rust(MAX_COST, 0, s.solution)
        except ValueError as e:
            if len(e.args) >= 2 and e.args[0] == "clvm raise":
                v = sexp_from_stream(io.BytesIO(bytes.fromhex(e.args[1])), SExp.to)
                while v.pair:
                    v = v.pair[0]
                msg = v.atom.decode("utf-8", "replace") if v.atom else "(bare x)"
                return f" [raised by {coin_id(s.coin).hex()[:8]}: {msg}]"
    return ""


@dataclass
class Sim:
    height: int = 1000
    timestamp: int = 1_760_000_000
    coins: dict[bytes, CoinRecord] = field(default_factory=dict)
    keys: dict[bytes, PrivateKey] = field(default_factory=dict)
    nonce: int = 0
    last_cost: int = 0

    # -- keys
    def new_key(self, seed: str) -> tuple[PrivateKey, bytes]:
        sk = AugSchemeMPL.key_gen(hashlib.sha256(seed.encode()).digest())
        pk = bytes(sk.get_g1())
        self.keys[pk] = sk
        return sk, pk

    # -- coin store
    def farm(self, puzzle_hash: bytes, amount: int) -> Coin:
        self.nonce += 1
        parent = hashlib.sha256(b"farm" + self.nonce.to_bytes(8, "big")).digest()
        c = Coin(parent, puzzle_hash, amount)
        self.coins[coin_id(c)] = CoinRecord(c, self.height, 0, False, self.timestamp)
        return c

    def record(self, c: Coin) -> CoinRecord:
        return self.coins[coin_id(c)]

    def unspent(self, puzzle_hash: bytes) -> list[Coin]:
        return [r.coin for r in self.coins.values() if r.spent_block_index == 0 and bytes(r.coin.puzzle_hash) == puzzle_hash]

    def pass_blocks(self, n: int, seconds_per_block: int = 19) -> None:
        self.height += n
        self.timestamp += n * seconds_per_block

    def pass_time(self, seconds: int) -> None:
        self.timestamp += seconds
        self.height += max(1, seconds // 19)

    # -- spending
    def push(self, spends: Iterable[CoinSpend], extra_sigs: Iterable[G2Element] = (),
             auto_sign: bool = True, skip_keys: Iterable[bytes] = (),
             mempool_mode: bool = True) -> list[Coin]:
        """Validate and apply a bundle. Coins created by one spend may be spent by another
        spend in the same bundle (ephemeral), as on mainnet. With auto_sign=False only
        EXTRA_SIGS are used, which proves a pre-made signature is still valid. Keys in
        SKIP_KEYS are never used, to prove a missing signature is rejected."""
        skip_keys = {bytes(k) for k in skip_keys}
        spends = list(spends)
        for s in spends:
            _trace(s.puzzle_reveal, s.solution)
        for s in spends:
            rec = self.coins.get(coin_id(s.coin))
            if rec is not None and rec.spent_block_index != 0:
                raise SpendFailure("double spend")
        flags = get_flags_for_height_and_constants(self.height, CONSTANTS) | (MEMPOOL_MODE if mempool_mode else 0)
        sigs = list(extra_sigs)
        if auto_sign:
            # pass 1: collect AGG_SIG_ME requirements (signature not yet valid)
            try:
                unsigned = SpendBundle(spends, G2Element())
                from chia_rs import get_conditions_from_spendbundle
                conds = get_conditions_from_spendbundle(unsigned, MAX_COST, CONSTANTS, self.height)
            except Exception as e:  # noqa: BLE001
                raise SpendFailure(f"conditions: {e}{_explain_raise(spends, e)}") from None
            for sc in conds.spends:
                for pk, msg in sc.agg_sig_me:
                    if bytes(pk) in skip_keys:
                        continue
                    sk = self.keys.get(bytes(pk))
                    if sk is None:
                        raise SpendFailure("missing key for AGG_SIG_ME")
                    sigs.append(AugSchemeMPL.sign(sk, bytes(msg) + bytes(sc.coin_id) + MAINNET_GENESIS))
            for pk, msg in conds.agg_sig_unsafe:
                if bytes(pk) in skip_keys:
                    continue
                sk = self.keys.get(bytes(pk))
                if sk is None:
                    raise SpendFailure("missing key for AGG_SIG_UNSAFE")
                sigs.append(AugSchemeMPL.sign(sk, bytes(msg)))
        bundle = SpendBundle(spends, AugSchemeMPL.aggregate(sigs) if sigs else G2Element())
        # pass 2: full validation with signature
        try:
            conds, _, _ = validate_clvm_and_signature(bundle, MAX_COST, CONSTANTS, flags)
        except Exception as e:  # noqa: BLE001
            raise SpendFailure(f"validate: {e}{_explain_raise(spends, e)}") from None
        if conds.addition_amount > conds.removal_amount:
            raise SpendFailure("minting")
        additions = {}
        for sc in conds.spends:
            for ph, amount, _hint in sc.create_coin:
                c = Coin(sc.coin_id, ph, amount)
                additions[coin_id(c)] = c
        removal_records = {}
        for s in spends:
            cid = coin_id(s.coin)
            if cid in self.coins:
                removal_records[cid] = self.coins[cid]
            elif cid in additions:   # ephemeral: born and spent in this block
                removal_records[cid] = CoinRecord(s.coin, self.height + 1, 0, False, self.timestamp + 19)
            else:
                raise SpendFailure(f"unknown coin {cid.hex()[:16]}")
        err = check_time_locks(removal_records, conds, self.height, self.timestamp, False)
        if err is not None:
            raise SpendFailure(f"timelock error {err}")
        self.last_cost = conds.cost
        # apply in the next block
        self.height += 1
        self.timestamp += 19
        created = []
        for cid, c in additions.items():
            self.coins[cid] = CoinRecord(c, self.height, 0, False, self.timestamp)
            created.append(c)
        for s in spends:
            cid = coin_id(s.coin)
            self.coins[cid] = removal_records[cid].replace(spent_block_index=self.height)
        return created


# ----------------------------------------------------------------------------- spend builders


def spend(c: Coin, puzzle: Program, solution: Any) -> CoinSpend:
    assert bytes(puzzle.get_tree_hash()) == bytes(c.puzzle_hash), "puzzle reveal does not match coin"
    return CoinSpend(c, puzzle, P(solution))


def launch_singleton(sim: Sim, inner: Program, amount: int = 1, launcher_coin: Optional[Coin] = None):
    """Returns (launcher_id, eve_coin, launcher_coin)."""
    launcher = launcher_coin or sim.farm(LAUNCHER_HASH, amount)
    lid = coin_id(launcher)
    full = singleton_puzzle(lid, inner)
    sim.push([spend(launcher, SINGLETON_LAUNCHER, [full.get_tree_hash(), amount, 0])])
    eve = Coin(lid, full.get_tree_hash(), amount)
    return lid, eve, launcher


@dataclass
class SingletonHandle:
    launcher_id: bytes
    coin: Coin
    inner: Program
    lineage: Any  # (launcher_parent launcher_amount) for eve, else (pp_id parent_inner_ph parent_amount)

    def spend(self, inner_solution: Any) -> CoinSpend:
        return spend(self.coin, singleton_puzzle(self.launcher_id, self.inner),
                     [P(list(self.lineage)), self.coin.amount, inner_solution])

    def advance(self, new_inner: Program, amount: Optional[int] = None) -> "SingletonHandle":
        amount = self.coin.amount if amount is None else amount
        full = singleton_puzzle(self.launcher_id, new_inner)
        child = Coin(coin_id(self.coin), full.get_tree_hash(), amount)
        lineage = (bytes(self.coin.parent_coin_info), bytes(self.inner.get_tree_hash()), self.coin.amount)
        return SingletonHandle(self.launcher_id, child, new_inner, lineage)


def new_singleton(sim: Sim, inner: Program, amount: int = 1, launcher_coin: Optional[Coin] = None) -> SingletonHandle:
    lid, eve, launcher = launch_singleton(sim, inner, amount, launcher_coin)
    return SingletonHandle(lid, eve, inner, (bytes(launcher.parent_coin_info), launcher.amount))


@dataclass
class CatHandle:
    tail_hash: bytes
    coin: Coin
    inner: Program
    lineage: Any  # (parent_parent parent_inner_ph parent_amount)

    @property
    def puzzle(self) -> Program:
        return cat_puzzle(self.tail_hash, self.inner)


def cat_spend_single(h: CatHandle, inner_solution: Any, extra_delta: int = 0,
                     lineage: Any = "default") -> CoinSpend:
    """A CAT ring of exactly one coin. outputs = inputs + EXTRA_DELTA (mint > 0, melt < 0).
    lineage=None omits the lineage proof (an eve spend, or a fake-eve attempt)."""
    c = h.coin
    lin = P(list(h.lineage)) if lineage == "default" else (P(list(lineage)) if lineage else 0)
    sol = [inner_solution, lin, coin_id(c),
           [bytes(c.parent_coin_info), bytes(c.puzzle_hash), c.amount],
           [bytes(c.parent_coin_info), bytes(h.inner.get_tree_hash()), c.amount], 0, extra_delta]
    return spend(c, h.puzzle, sol)


def cat_child(h: CatHandle, new_inner: Program, amount: Optional[int] = None) -> CatHandle:
    amount = h.coin.amount if amount is None else amount
    full = cat_puzzle(h.tail_hash, new_inner)
    return CatHandle(h.tail_hash, Coin(coin_id(h.coin), full.get_tree_hash(), amount), new_inner,
                     (bytes(h.coin.parent_coin_info), bytes(h.inner.get_tree_hash()), h.coin.amount))


def issue_cat(sim: Sim, outputs: list[tuple[Program, int]], tail_builder=None) -> tuple[bytes, list[CatHandle]]:
    """Mint a CAT straight into the given inner puzzles from a one-time genesis coin.
    tail_builder(genesis_coin_id) -> TAIL program; default genesis_by_coin_id."""
    total = sum(a for _, a in outputs)
    genesis = sim.farm(ANYONE_PH, total)
    tail = tail_builder(coin_id(genesis)) if tail_builder else curry(GENESIS_BY_COIN_ID, coin_id(genesis))
    tail_hash = bytes(tail.get_tree_hash())
    eve_full = cat_puzzle(tail_hash, ANYONE)
    sim.push([spend(genesis, ANYONE, [[51, eve_full.get_tree_hash(), total]])])
    eve = Coin(coin_id(genesis), eve_full.get_tree_hash(), total)
    conds = [[51, inner.get_tree_hash(), amt] for inner, amt in outputs]
    conds.append([51, 0, -113, tail, 0])
    sol = [conds, 0, coin_id(eve), [coin_id(genesis), eve_full.get_tree_hash(), total],
           [coin_id(genesis), ANYONE_PH, total], 0, 0]
    sim.push([spend(eve, eve_full, sol)])
    handles = []
    for inner, amt in outputs:
        full = cat_puzzle(tail_hash, inner)
        handles.append(CatHandle(tail_hash, Coin(coin_id(eve), full.get_tree_hash(), amt), inner,
                                 (coin_id(genesis), ANYONE_PH, total)))
    return tail_hash, handles
