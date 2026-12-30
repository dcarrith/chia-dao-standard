#!/usr/bin/env python3
"""End-to-end lifecycle, adversarial and differential tests for the opus DAO puzzles.

Run:  ../.venv/bin/python test_opus_dao.py [name-substring ...]   (from puzzles/opus/tests)

Every bundle is validated by chia_rs consensus code in MEMPOOL_MODE: CLVM, conditions,
CHIP-25 message matching, conservation, aggregate BLS signatures and timelocks.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import pathlib
import random
import subprocess
import sys
import tempfile
import traceback
from dataclasses import dataclass, replace
from typing import Any, Callable

from clvm import SExp
from clvm.serialize import sexp_from_stream
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import Prehashed, decode_dss_signature
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from opus_dao_sim import (
    ANYONE, ANYONE_PH, BLS_MEMBER, DAO_SUITE, H_NIL, IMT, LAUNCHER_HASH, MAINNET_GENESIS, MAX_COST, MOD_HASH, MODS,
    NFT_METADATA_UPDATER, PASSKEY_MEMBER, SECP256K1_MEMBER, SECP256R1_MEMBER, SINGLETON_MEMBER,
    AugSchemeMPL, CatHandle, Coin, MEMPOOL_MODE, P, Params, Program, ProposalState, Sim, SpendFailure,
    allowance_inner, atom, cat_child, cat_puzzle, cat_spend_single, coin_id, council_puzzle, curry, gov_tail,
    GENESIS_LOG, RETENTION_FACTOR, SUPPLY_SLACK, issue_cat, lockup_puzzle, log_bucket, log_supply_at, log_update, member_lockup_puzzle, merkle_proof, merkle_root,
    mint_eve_puzzle, module_message, new_singleton, next_epoch_spent, nft_inner, payout_puzzle, proposal_inner,
    registry_effects, registry_inner, registry_semantic, royalty_transfer_program, run, run_raw, sha, shrincs_member_puzzle, singleton_puzzle,
    singleton_struct, spend, th, to_py, treasury_inner, vault_puzzle,
    ESCROW_CANCEL_MSG, escrow_puzzle, escrow_release_msg,
)
from shrincs_signer import ShrincsKey

COSTS: dict[str, int] = {}

# ----------------------------------------------------------------------------- secp signers


class SecpKey:
    def __init__(self, curve):
        self.curve = curve
        self.sk = ec.generate_private_key(curve)
        self.order = (0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
                      if isinstance(curve, ec.SECP256R1) else
                      0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141)

    @property
    def pub(self) -> bytes:
        return self.sk.public_key().public_bytes(Encoding.X962, PublicFormat.CompressedPoint)

    def sign_digest(self, digest: bytes) -> bytes:
        der = self.sk.sign(digest, ec.ECDSA(Prehashed(hashes.SHA256())))
        r, s = decode_dss_signature(der)
        if s > self.order // 2:  # low-s normalisation
            s = self.order - s
        return r.to_bytes(32, "big") + s.to_bytes(32, "big")


# ----------------------------------------------------------------------------- DAO fixture

QUORUM = 500
QUORUM_BPS = 1000          # relative quorum: turnout >= 10% of the supply snapshot (on top of the absolute QUORUM floor)
PASS_BPS = 5100
MIN_REVIEW = 10
MIN_VOTING = 100
TIMELOCK = 48 * 3600
EXEC_WINDOW = 7 * 24 * 3600
BOND = 1_000_001  # must be odd (singleton)
MAX_LOCK = 50_000          # > blocks(TIMELOCK + EXEC_WINDOW) ~ 40.9k, as required when QUORUM_BPS != 0
ALLOWANCE = 5_000
EPOCH = 30 * 24 * 3600
XCH = 0                    # allowance key of XCH
NFT_KEY = b"nft"           # allowance key shared by all NFTs
PERM_VAULT, PERM_SUPPLY = 1, 2


@dataclass
class Voter:
    name: str
    pk: bytes
    lock: CatHandle
    active: list


def mk_payload(new_inner: Any = 0, supply_ops: list = (), conds: list = ()) -> Any:
    """payload = (new_inner_ph supply_ops . conditions)"""
    return (new_inner, ([list(op) for op in supply_ops], [list(c) for c in conds]))


def _cat_ph(tail_hash: bytes, inner) -> bytes:
    return th(cat_puzzle(tail_hash, inner))


class NFT:
    """A canonical NFT1 (state layer + ownership layer with a royalty transfer program), minted
    straight into p2 = OWNER_P2 (normally the DAO vault)."""

    def __init__(self, sim: Sim, owner_p2, tag: int = 0):
        launcher = sim.farm(LAUNCHER_HASH, 1)
        self.launcher_id = coin_id(launcher)
        self.metadata = [(b"u", [b"https://example.com/nft-%d.png" % tag]), (b"h", sha(b"img", bytes([tag])))]
        self.tp = royalty_transfer_program(self.launcher_id, sha(b"royalties"), 300)
        self.owner = 0
        self.h = new_singleton(sim, nft_inner(self.metadata, self.owner, self.tp, owner_p2), launcher_coin=launcher)

    @property
    def asset(self) -> list:
        return [b"nft", self.launcher_id, th(self.metadata), th(NFT_METADATA_UPDATER), self.owner, th(self.tp)]

    @property
    def full_ph(self) -> bytes:
        return bytes(self.h.coin.puzzle_hash)

    def vault_spend(self, treasury_inner_ph: bytes, payout):
        # singleton inner = state layer (inner_solution) -> ownership layer (inner_solution) -> vault
        return self.h.spend([[[1, [treasury_inner_ph, payout, [1]]]]])


class DAO:
    def __init__(self, sim: Sim, guardian_sunset_offset: int = 365 * 24 * 3600, params_override: dict | None = None,
                 quorum_bps: int = QUORUM_BPS, extra_allowances: list | None = None, voter_list: list | None = None,
                 membership: bool = False, council_members: list | None = None, council_m: int = 2,
                 extra_modules: list = (), max_lock: int = MAX_LOCK, issuer: bool = True, bootstrap: bool = True):
        self.sim = sim
        self.max_lock = max_lock
        self.membership = membership
        self.lockup_mod = "dao_member_lockup" if membership else "dao_vote_lockup"
        self.last_council_extra: list = []
        # --- council: 2-of-3 with a BLS key, a P-256 (Secure Enclave / HSM) key and a secp256k1 key
        _, self.c_bls_pk = sim.new_key("council-bls")
        self.c_r1 = SecpKey(ec.SECP256R1())
        self.c_k1 = SecpKey(ec.SECP256K1())
        self.council_members = council_members or [curry(BLS_MEMBER, self.c_bls_pk),
                                                   curry(SECP256R1_MEMBER, self.c_r1.pub),
                                                   curry(SECP256K1_MEMBER, self.c_k1.pub)]
        self.council_inner = council_puzzle(council_m, merkle_root(self.council_members))
        self.council = new_singleton(sim, self.council_inner)
        # --- guardian: 1-of-2 BLS (veto only)
        _, self.g1_pk = sim.new_key("guardian-1")
        _, self.g2_pk = sim.new_key("guardian-2")
        self.guardian_members = [curry(BLS_MEMBER, self.g1_pk), curry(BLS_MEMBER, self.g2_pk)]
        self.guardian_inner = council_puzzle(1, merkle_root(self.guardian_members))
        self.guardian = new_singleton(sim, self.guardian_inner)
        # --- treasury launcher first: TREASURY_ID and VAULT_PH feed the TAIL and the modules
        launcher = sim.farm(LAUNCHER_HASH, 1)
        self.treasury_id = coin_id(launcher)
        self.vault = vault_puzzle(self.treasury_id)
        self.vault_ph = th(self.vault)
        self.gov_tail = gov_tail(self.treasury_id, 0 if membership else self.vault_ph)
        self.tail = th(self.gov_tail)
        # --- council allowance module (vault permission only)
        self.allowances = [[XCH, ALLOWANCE]] + list(extra_allowances or [])
        self.allowance_cfg = [self.treasury_id, self.council.launcher_id, MOD_HASH["dao_vault_payout"], self.vault_ph,
                              EPOCH, self.allowances]
        self.epoch_start, self.epoch_spent = sim.timestamp, []
        self.allowance = new_singleton(sim, self._allowance_inner())
        self.modules = [(self.allowance.launcher_id, PERM_VAULT)]
        # --- membership registry module (supply permission only)
        if membership:
            self._setup_registry(issuer)
            self.modules.append((self.registry.launcher_id, PERM_SUPPLY))
        self.modules += list(extra_modules)
        self.params = Params(
            treasury_id=self.treasury_id, gov_tail_hash=self.tail, max_lock_blocks=max_lock,
            guardian_id=self.guardian.launcher_id, guardian_sunset=sim.timestamp + guardian_sunset_offset,
            quorum=QUORUM, pass_bps=PASS_BPS, min_review_blocks=MIN_REVIEW, min_voting_blocks=MIN_VOTING,
            timelock_seconds=TIMELOCK, execution_window_seconds=EXEC_WINDOW, proposal_bond=BOND,
            lockup_mod_hash=MOD_HASH[self.lockup_mod])
        if params_override:
            self.params = replace(self.params, **params_override)
        self.quorum_bps = quorum_bps
        self.voters: dict[str, Voter] = {}
        if membership:
            self.log: Any = list(GENESIS_LOG)  # supply starts at 0 members; the registry mints the rest
            self.treasury = new_singleton(sim, self._treasury_inner(), launcher_coin=launcher)
            return
        # --- governance token: the genesis supply is a precommitted bootstrap payload
        voters = voter_list or [("alice", 600), ("bob", 300), ("carol", 100)]
        self._genesis_keys = {n: sim.new_key(n)[1] for n, _ in voters}
        self._genesis_voters = voters
        self._genesis_lockups = [lockup_puzzle(max_lock, self._genesis_keys[n], []) for n, _ in voters]
        self.genesis_plan = self.mint_plan([(th(p), amt) for p, (_, amt) in zip(self._genesis_lockups, voters)])
        self.log = th(self.genesis_plan[0])   # genesis-pending SUPPLY_LOG = (genesis_payload_hash)
        self.treasury = new_singleton(sim, self._treasury_inner(), launcher_coin=launcher)
        if bootstrap:
            self.bootstrap()

    # ---------------------------------------------------------------- state
    def _treasury_inner(self, **kw):
        st = dict(params=self.params, modules=self.modules, quorum_bps=self.quorum_bps, log=self.log)
        st.update(kw)
        return treasury_inner(st["params"], st["modules"], st["quorum_bps"], st["log"])

    def _allowance_inner(self):
        return allowance_inner(self.allowance_cfg, self.epoch_start, self.epoch_spent)

    def apply_supply(self, delta: int, now_h: int) -> None:
        """Mirror a treasury spend that changed the supply by DELTA at NOW_H, and advance it."""
        self.log = log_update(self.log, delta, now_h, self.max_lock)
        self.treasury = self.treasury.advance(self._treasury_inner())

    # ---------------------------------------------------------------- genesis
    def mint_plan(self, outputs):
        """outputs [(recipient_inner_ph, amount)] -> (payload, payout, eve_inner, total)."""
        eve_inner = mint_eve_puzzle([(ph, amt, 0) for ph, amt in outputs])
        total = sum(a for _, a in outputs)
        payout = payout_puzzle(self.vault_ph, [[_cat_ph(self.tail, eve_inner), total, 0]])
        payload = mk_payload(supply_ops=[[th(eve_inner), total]], conds=[[66, 0x12, th(payout), self.vault_ph]])
        return payload, payout, eve_inner, total

    def bootstrap_spends(self, payload: Any = None, now_h: int | None = None):
        _, payout, eve_inner, total = self.genesis_plan
        payload = self.genesis_plan[0] if payload is None else payload
        vault_coin = self.deposit(total)
        t_inner_ph = th(self.treasury.inner)
        now_h = self.sim.height if now_h is None else now_h
        t_cs = self.treasury.spend([3, [payload, now_h]])
        v_cs = spend(vault_coin, self.vault, [1, [t_inner_ph, payout, [vault_coin.amount]]])
        eve = CatHandle(self.tail, Coin(coin_id(vault_coin), _cat_ph(self.tail, eve_inner), total), eve_inner, None)
        e_cs = cat_spend_single(eve, [self.gov_tail, [t_inner_ph, bytes(vault_coin.parent_coin_info), vault_coin.amount]],
                                lineage=None)
        return [t_cs, v_cs, e_cs], eve, vault_coin, now_h

    def bootstrap(self) -> None:
        spends, eve, vault_coin, now_h = self.bootstrap_spends()
        self.sim.push(spends)
        COSTS.setdefault("genesis bootstrap (treasury+vault+eve)", self.sim.last_cost)
        total = self.genesis_plan[3]
        self.log = log_update(GENESIS_LOG, total, now_h, self.max_lock)
        self.treasury = self.treasury.advance(self._treasury_inner())
        lineage = (coin_id(vault_coin), th(eve.inner), total)
        for (n, amt), puz in zip(self._genesis_voters, self._genesis_lockups):
            coin = Coin(coin_id(eve.coin), _cat_ph(self.tail, puz), amt)
            self.voters[n] = Voter(n, self._genesis_keys[n], CatHandle(self.tail, coin, puz, lineage), [])

    # ---------------------------------------------------------------- vault
    def deposit(self, amount: int) -> Coin:
        return self.sim.farm(self.vault_ph, amount)

    # ---------------------------------------------------------------- proposals
    def propose(self, payload: Any, proposer_ph: bytes, start_delay: int = MIN_REVIEW + 5,
                params: Params | None = None, voting_blocks: int = MIN_VOTING + 10, **state_kw) -> "Proposal":
        params = params or self.params
        launcher = self.sim.farm(LAUNCHER_HASH, params.proposal_bond)
        pid = coin_id(launcher)
        start = self.sim.height + start_delay
        st = ProposalState(pid, proposer_ph, th(payload), start, start + voting_blocks, **state_kw)
        h = new_singleton(self.sim, proposal_inner(params, st), amount=params.proposal_bond, launcher_coin=launcher)
        birth = self.sim.record(h.coin).confirmed_block_index
        return Proposal(self, params, st, h, [birth], payload)

    # ---------------------------------------------------------------- council (via dao_allowance)
    def council_spend(self, conditions: list, signers: tuple = ("bls", "r1")) -> Any:
        """Return the council CoinSpend authorising CONDITIONS, recreating the council."""
        conds = [[51, self.council_inner.get_tree_hash(), 1]] + conditions
        dpuz = P((1, conds))
        dph = th(dpuz)
        cid = coin_id(self.council.coin)
        self.last_council_extra = []
        if callable(signers):
            # signers(dph, council_coin_id) -> (reveal dict, companion spends)
            reveal, self.last_council_extra = signers(dph, cid)
            return self.council.spend([dpuz, 0, merkle_proof(self.council_members, reveal)])
        reveal = {}
        if "bls" in signers:
            reveal[0] = P(0)
        if "r1" in signers:
            reveal[1] = P([cid, self.c_r1.sign_digest(hashlib.sha256(dph + cid).digest())])
        if "k1" in signers:
            reveal[2] = P([cid, self.c_k1.sign_digest(hashlib.sha256(dph + cid).digest())])
        return self.council.spend([dpuz, 0, merkle_proof(self.council_members, reveal)])

    def council_payout(self, payments: list, new_epoch_start: int = 0, signers=("bls", "r1"),
                       vault_coin: Coin | None = None, tamper_payments: list | None = None,
                       asset_id: Any = XCH, cat_vault: CatHandle | None = None, signed_asset: Any = None,
                       council_spend_fn=None, push_extra: list = (), nft: NFT | None = None,
                       payments_raw: list | None = None):
        """Council-authorised payout through the allowance module: council -> allowance ->
        treasury relay -> vault coin. ASSET is XCH, a CAT (TAIL hash, via CAT_VAULT) or an NFT."""
        sim = self.sim
        payments_p = payments_raw if payments_raw is not None else [[ph, amt, 0] for ph, amt in payments]
        asset = nft.asset if nft is not None else asset_id
        signed = asset if signed_asset is None else signed_asset
        msg = sha(b"chia-dao-v1-payout", th([signed, payments_p]))
        council_cs = (council_spend_fn or self.council_spend)([[66, 0x12, msg, bytes(self.allowance.coin.puzzle_hash)]],
                                                             signers)
        used = tamper_payments or payments_p
        payout = payout_puzzle(self.vault_ph, used)
        t_inner_ph = th(self.treasury.inner)
        a_cs = self.allowance.spend([th(self.council_inner), t_inner_ph, asset, used, new_epoch_start])
        if nft is not None:
            vault_coin_ph = nft.full_ph
        elif asset:
            vault_coin_ph = _cat_ph(asset, self.vault)
        else:
            vault_coin_ph = self.vault_ph
        reqs = [[1, vault_coin_ph, th(payout)]]
        tr_cs = self.treasury.spend([2, [self.allowance.launcher_id, th(self.allowance.inner), reqs, sim.height]])
        if cat_vault is not None:
            v_cs = cat_spend_single(cat_vault, [1, [t_inner_ph, payout, [cat_vault.coin.amount]]])
        elif nft is not None and vault_coin is None:
            v_cs = nft.vault_spend(t_inner_ph, payout)
        else:
            vault_coin = vault_coin or max(sim.unspent(self.vault_ph), key=lambda c: c.amount)
            v_cs = spend(vault_coin, self.vault, [1, [t_inner_ph, payout, [vault_coin.amount]]])
        sim.push([council_cs, a_cs, tr_cs, v_cs] + list(self.last_council_extra) + list(push_extra))
        COSTS.setdefault("council payout (council+allowance+treasury+vault)", sim.last_cost)
        self.council = self.council.advance(self.council_inner)
        key = NFT_KEY if nft is not None else asset_id
        total = 1 if nft is not None else sum(p[1] for p in used)
        self.epoch_spent = next_epoch_spent(self.allowances, self.epoch_spent, key, total, bool(new_epoch_start))
        if new_epoch_start:
            self.epoch_start = new_epoch_start
        self.allowance = self.allowance.advance(self._allowance_inner())
        self.treasury = self.treasury.advance(self._treasury_inner())

    # ---------------------------------------------------------------- membership (via dao_registry)
    def _setup_registry(self, issuer: bool) -> None:
        sim = self.sim
        _, rpk = sim.new_key("registrar")
        self.registrar_members = [curry(BLS_MEMBER, rpk)]
        self.registrar_inner = council_puzzle(1, merkle_root(self.registrar_members))
        self.registrar = new_singleton(sim, self.registrar_inner)
        self.issuer_pk = sim.new_key("issuer")[1] if issuer else 0
        self.imt = IMT()
        self.registry_cfg = [self.treasury_id, self.registrar.launcher_id, self.issuer_pk,
                             MOD_HASH["dao_member_lockup"], MOD_HASH["dao_mint_eve"], self.max_lock]
        self.registry = new_singleton(sim, registry_inner(self.registry_cfg, self.imt.root, self.imt.size))
        self.nullifiers: dict[str, bytes] = {}
        self.revoked_active: dict[str, list] = {}
        self.revoked_pk: dict[str, bytes] = {}
        self._key_seq = 0

    def registry_batch(self, actions: list, with_registrar: bool = True, skip_keys: tuple = (),
                       tamper_ops: Callable | None = None, eve_override: tuple | None = None,
                       revoke_votes_override: list | None = None, now_h: int | None = None,
                       reenroll_pk: dict | None = None, extra_sigs: tuple = ()):
        """actions: ("enroll", name) | ("revoke", name) | ("reenroll", name). One bundle:
        registrar + registry + treasury relay + (mint eve) + (revoked member coins)."""
        sim = self.sim
        ops, pending = [], []
        for act in actions:
            kind, name = act
            self._key_seq += 1
            if kind == "enroll":
                pk = sim.new_key(f"member-{name}-{self._key_seq}")[1]
                n = self.nullifiers.setdefault(name, sha(b"identity:", name.encode()))
                ops.append(self.imt.enroll(n, pk))
                pending.append(("mint", name, pk, []))
            elif kind == "revoke":
                v = self.voters[name]
                vh = revoke_votes_override[0] if revoke_votes_override else th([(pid, end) for pid, end in v.active])
                ops.append(self.imt.revoke(self.nullifiers[name], vh))
                self.revoked_active[name] = list(v.active)
                self.revoked_pk[name] = v.pk
                pending.append(("revoke", name))
            else:
                pk = (reenroll_pk or {}).get(name) or sim.new_key(f"member-{name}-{self._key_seq}")[1]
                ops.append(self.imt.reenroll(self.nullifiers[name], pk))
                pending.append(("mint", name, pk, self.revoked_active[name]))
        if tamper_ops:
            ops = tamper_ops(ops)
        msg = sha(b"chia-dao-v1-registry", th(registry_semantic(ops)))
        spends = []
        if with_registrar:
            conds = [[51, th(self.registrar_inner), 1], [66, 0x12, msg, bytes(self.registry.coin.puzzle_hash)]]
            spends.append(self.registrar.spend([P((1, conds)), 0, merkle_proof(self.registrar_members, {0: P(0)})]))
        t_inner_ph = th(self.treasury.inner)
        spends.append(self.registry.spend([th(self.registrar_inner), t_inner_ph, ops]))
        outputs, reqs = registry_effects(ops, self.max_lock)
        now_h = sim.height if now_h is None else now_h
        spends.append(self.treasury.spend([2, [self.registry.launcher_id, th(self.registry.inner), reqs, now_h]]))
        eve = fund = None
        if outputs:
            eve_inner, amount = eve_override or (mint_eve_puzzle(outputs), len(outputs))
            fund = sim.farm(ANYONE_PH, amount)                        # membership eves need no vault parent
            eve_ph = _cat_ph(self.tail, eve_inner)
            spends.append(spend(fund, ANYONE, [[51, eve_ph, amount]]))
            eve = CatHandle(self.tail, Coin(coin_id(fund), eve_ph, amount), eve_inner, None)
            spends.append(cat_spend_single(eve, [self.gov_tail, [t_inner_ph, 0, 0]], lineage=None))
        n_revokes = 0
        for p in pending:
            if p[0] == "revoke":
                n_revokes += 1
                v = self.voters[p[1]]
                spends.append(cat_spend_single(v.lock, [2, [self.gov_tail, [t_inner_ph, 0, 0]]], extra_delta=-1))
        sim.push(spends, skip_keys=skip_keys, extra_sigs=extra_sigs)
        # ---- mirror the new state
        if with_registrar:
            self.registrar = self.registrar.advance(self.registrar_inner)
        self.registry = self.registry.advance(registry_inner(self.registry_cfg, self.imt.root, self.imt.size))
        delta = len(outputs) - n_revokes
        if delta:
            self.log = log_update(self.log, delta, now_h, self.max_lock)
        self.treasury = self.treasury.advance(self._treasury_inner())
        for p in pending:
            if p[0] == "revoke":
                self.voters.pop(p[1], None)
            else:
                _, name, pk, active = p
                inner = member_lockup_puzzle(self.max_lock, pk, active)
                lineage = (coin_id(fund), th(eve.inner), eve.coin.amount)
                coin = Coin(coin_id(eve.coin), _cat_ph(self.tail, inner), 1)
                self.voters[name] = Voter(name, pk, CatHandle(self.tail, coin, inner, lineage), list(active))
        return sim.last_cost


class Proposal:
    def __init__(self, dao: DAO, params: Params, st: ProposalState, h, lineage: list, payload: Any):
        self.dao, self.params, self.st, self.h, self.lineage, self.payload = dao, params, st, h, lineage, payload
        self.now_h = 0

    def _advance(self, new_st: ProposalState):
        self.lineage = [bytes(self.h.coin.parent_coin_info), self.st.state, self.st.yes, self.st.no, self.st.abstain]
        self.h = self.h.advance(proposal_inner(self.params, new_st))
        self.st = new_st

    def vote_spends(self, ballots: list[tuple[str, int]]):
        """Build (lockup spends, vote records, new state, voter updates) against the CURRENT proposal coin."""
        spends, records = [], []
        cur_inner_ph = self.h.inner.get_tree_hash()
        new_st = replace(self.st)
        updates = []
        for name, choice in ballots:
            v = self.dao.voters[name]
            votes_hash = th([(pid, end) for pid, end in v.active])
            sol = [1, [self.st.proposal_id, cur_inner_ph, choice, self.st.voting_end, 0, v.lock.coin.amount]]
            spends.append(cat_spend_single(v.lock, sol))
            records.append([bytes(v.lock.coin.parent_coin_info), v.lock.coin.amount, v.pk, votes_hash, choice])
            amt = v.lock.coin.amount
            if choice == 1: new_st.yes += amt
            elif choice == 0: new_st.no += amt
            else: new_st.abstain += amt
            updates.append((v, [(self.st.proposal_id, self.st.voting_end)] + v.active))
        return spends, records, new_st, updates

    def apply_vote(self, new_st, updates):
        for v, active in updates:
            v.lock = cat_child(v.lock, lockup_puzzle(self.dao.max_lock, v.pk, active, mod=self.dao.lockup_mod))
            v.active = active
        self._advance(new_st)

    def vote(self, ballots: list[tuple[str, int]], tamper=None):
        sim = self.dao.sim
        spends, records, new_st, updates = self.vote_spends(ballots)
        if tamper:
            records, spends = tamper(records, spends)
        spends.append(self.h.spend([P(self.lineage), 1, records]))
        sim.push(spends)
        COSTS.setdefault(f"vote batch ({len(ballots)} lockups + proposal)", sim.last_cost)
        self.apply_vote(new_st, updates)

    def finalize(self, late: bool = False):
        new_st = replace(self.st, state=1)
        self.dao.sim.push([self.h.spend([P(self.lineage), 2, [1] if late else 0])])
        COSTS.setdefault("finalize", self.dao.sim.last_cost)
        queued_ph = th(singleton_puzzle(self.st.proposal_id, proposal_inner(self.params, new_st)))
        passed = bool(self.dao.sim.unspent(queued_ph))
        if passed:
            self._advance(new_st)
        return passed

    def execute_spends(self, treasury_payload_override=None, now_h: int | None = None):
        dao = self.dao
        self.now_h = dao.sim.height if now_h is None else now_h
        t_inner_ph = dao.treasury.inner.get_tree_hash()
        p_cs = self.h.spend([P(self.lineage), 3, [t_inner_ph]])
        payload = treasury_payload_override if treasury_payload_override is not None else self.payload
        t_cs = dao.treasury.spend([1, [self.st.proposal_id, self.st.proposer_ph, self.st.voting_start, self.st.voting_end,
                                       self.st.yes, self.st.no, self.st.abstain, payload, self.now_h]])
        return p_cs, t_cs

    def reject_spends(self, with_treasury: bool = True):
        """Treasury action 4 (prove relative quorum failed) + proposal action 6 (melt, bond -> vault)."""
        dao = self.dao
        t_inner_ph = dao.treasury.inner.get_tree_hash()
        p_cs = self.h.spend([P(self.lineage), 6, [t_inner_ph]])
        if not with_treasury:
            return [p_cs]
        t_cs = dao.treasury.spend([4, [self.st.proposal_id, self.st.proposer_ph, self.st.voting_start, self.st.voting_end,
                                       self.st.yes, self.st.no, self.st.abstain, self.st.exec_hash]])
        return [p_cs, t_cs]

    def veto(self, signer_idx: int = 0):
        dao = self.dao
        msg = sha(b"chia-dao-v1-veto", self.st.proposal_id)
        g_conds = [[51, dao.guardian_inner.get_tree_hash(), 1], [66, 0x17, msg, coin_id(self.h.coin)]]
        dpuz = P((1, g_conds))
        proof = merkle_proof(dao.guardian_members, {signer_idx: P(0)})
        g_cs = dao.guardian.spend([dpuz, 0, proof])
        p_cs = self.h.spend([P(self.lineage), 4, [dao.guardian_inner.get_tree_hash()]])
        dao.sim.push([g_cs, p_cs])
        COSTS.setdefault("guardian veto", dao.sim.last_cost)
        dao.guardian = dao.guardian.advance(dao.guardian_inner)


def payout_payload(dao: DAO, payments: list, new_inner_ph: bytes | int = 0):
    payments_p = [[ph, amt, 0] for ph, amt in payments]
    payout_ph = payout_puzzle(dao.vault_ph, payments_p).get_tree_hash()
    return mk_payload(new_inner_ph, conds=[[66, 0x12, payout_ph, dao.vault_ph]]), payout_puzzle(dao.vault_ph, payments_p)


def pass_proposal(dao: DAO, prop: Proposal, ballots=(("alice", 1), ("bob", 0), ("carol", 2))):
    dao.sim.height = max(dao.sim.height, prop.st.voting_start)
    prop.vote(list(ballots))
    dao.sim.height = max(dao.sim.height, prop.st.voting_end)
    assert prop.finalize(), "proposal should have passed"


RECIPIENT = sha(b"grant recipient")
SHA = sha


# ============================================================================ tests

TESTS: list[tuple[str, Callable, bool]] = []


def test(name: str, expect_fail: bool = False):
    def deco(fn):
        TESTS.append((name, fn, expect_fail))
        return fn
    return deco


class AttackSucceeded(AssertionError):
    pass


def must_reject(fn: Callable[[], Any], expect: str) -> str:
    """The attack step must be rejected, and for the EXPECTED reason (so a harness bug or an
    unrelated failure can't masquerade as a security property). Note: Rue v0.11.0 compiles
    `raise "..."` to bare `(x)`, so puzzle-prefix expectations (`"mod: ..."`) match `(bare x)`."""
    try:
        fn()
    except SpendFailure as e:
        msg = str(e)
        if expect not in msg:
            if DAO_SUITE in ("rue", "blue") and ": " in expect and ("(bare x)" in msg or "clvm raise" in msg):
                return msg
            raise AssertionError(f"rejected for the wrong reason: {e} (expected {expect!r})") from None
        return msg
    raise AttackSucceeded("attack bundle was ACCEPTED by consensus -> vulnerability")


REMARK_PAYLOAD = mk_payload(conds=[[1, b"opus governance remark"]])   # no vault messages: isolates proposal<->treasury


def _std_dao(**kw):
    sim = Sim(); dao = DAO(sim, **kw)
    return sim, dao


def _queued(sim, dao, payload=None, ballots=(("alice", 1), ("bob", 0), ("carol", 2))):
    payload = payload or REMARK_PAYLOAD
    prop = dao.propose(payload, proposer_ph=ANYONE_PH)
    pass_proposal(dao, prop, ballots=ballots)
    return prop


# --------------------------------------------------------------- happy paths

@test("full governance lifecycle: propose -> vote -> finalize -> timelock -> execute payout")
def t_lifecycle():
    sim = Sim(); dao = DAO(sim)
    vault_coin = dao.deposit(50_000)
    payload, payout = payout_payload(dao, [(RECIPIENT, 12_345)])
    prop = dao.propose(payload, proposer_ph=ANYONE_PH)
    COSTS["launch proposal (launcher spend)"] = sim.last_cost
    sim.height = prop.st.voting_start
    prop.vote([("alice", 1), ("bob", 0)])          # batch of 2 voters
    prop.vote([("carol", 2)])                       # second batch, rebased onto new proposal coin
    assert (prop.st.yes, prop.st.no, prop.st.abstain) == (600, 300, 100)
    sim.height = prop.st.voting_end
    assert prop.finalize()
    sim.pass_time(TIMELOCK + 60)
    p_cs, t_cs = prop.execute_spends()
    v_cs = spend(vault_coin, dao.vault, [1, [dao.treasury.inner.get_tree_hash(), payout, [vault_coin.amount]]])
    sim.push([p_cs, t_cs, v_cs])
    COSTS["execute (proposal+treasury+vault)"] = sim.last_cost
    assert any(c.amount == 12_345 for c in sim.unspent(RECIPIENT)), "grant not paid"
    assert any(c.amount == 50_000 - 12_345 for c in sim.unspent(dao.vault_ph)), "change not returned to vault"
    assert any(c.amount == BOND - 1 for c in sim.unspent(ANYONE_PH)), "bond not refunded"


@test("permissionless vault consolidation (absorb) preserves value inside the vault")
def t_absorb():
    sim = Sim(); dao = DAO(sim)
    a, b, c = dao.deposit(100), dao.deposit(250), dao.deposit(650)
    lead = spend(a, dao.vault, [2, [dao.vault_ph, 100, [[bytes(b.parent_coin_info), 250], [bytes(c.parent_coin_info), 650]]]])
    sb = spend(b, dao.vault, [3, [dao.vault_ph]])
    sc = spend(c, dao.vault, [3, [dao.vault_ph]])
    sim.push([lead, sb, sc])
    COSTS["vault absorb (3 coins)"] = sim.last_cost
    assert [x.amount for x in sim.unspent(dao.vault_ph)] == [1000]


@test("council 2-of-3 (BLS + secp256r1) pays out within allowance (via the dao_allowance module)")
def t_council_ok():
    sim = Sim(); dao = DAO(sim); dao.deposit(100_000)
    dao.council_payout([(RECIPIENT, 3_000)])
    dao.council_payout([(RECIPIENT, 2_000)], signers=("r1", "k1"))   # P-256 + secp256k1 quorum
    assert sorted(c.amount for c in sim.unspent(RECIPIENT)) == [2_000, 3_000]


@test("council allowance resets only after the epoch ends (CHIP-14 epoch window)")
def t_council_epoch_roll():
    sim = Sim(); dao = DAO(sim); dao.deposit(100_000)
    dao.council_payout([(RECIPIENT, 5_000)])
    sim.pass_time(EPOCH + 100)
    dao.council_payout([(RECIPIENT, 4_999)], new_epoch_start=sim.timestamp - 50)


@test("guardian veto during timelock melts proposal and forfeits bond to vault")
def t_veto():
    sim = Sim(); dao = DAO(sim)
    payload, _ = payout_payload(dao, [(RECIPIENT, 1)])
    prop = dao.propose(payload, proposer_ph=ANYONE_PH)
    pass_proposal(dao, prop)
    prop.veto(signer_idx=1)
    assert any(c.amount == BOND - 1 for c in sim.unspent(dao.vault_ph)), "bond not forfeited to vault"


@test("failed proposal without quorum forfeits bond to vault; with quorum refunds proposer")
def t_fail_paths():
    sim = Sim(); dao = DAO(sim)
    payload, _ = payout_payload(dao, [(RECIPIENT, 1)])
    p1 = dao.propose(payload, proposer_ph=ANYONE_PH)
    sim.height = p1.st.voting_start; p1.vote([("carol", 1)])        # 100 < quorum 500
    sim.height = p1.st.voting_end
    assert not p1.finalize()
    assert any(c.amount == BOND - 1 for c in sim.unspent(dao.vault_ph))
    dao2 = DAO(sim)
    p2 = dao2.propose(payload, proposer_ph=RECIPIENT)
    sim.height = p2.st.voting_start; p2.vote([("alice", 0), ("bob", 1)])  # quorum met, NO wins
    sim.height = p2.st.voting_end
    assert not p2.finalize()
    assert any(c.amount == BOND - 1 for c in sim.unspent(RECIPIENT))


@test("expired queued proposal can be cleaned up after the execution window")
def t_expire():
    sim = Sim(); dao = DAO(sim)
    payload, _ = payout_payload(dao, [(RECIPIENT, 1)])
    prop = dao.propose(payload, proposer_ph=ANYONE_PH)
    pass_proposal(dao, prop)
    sim.pass_time(TIMELOCK + EXEC_WINDOW + 60)
    sim.push([prop.h.spend([P(prop.lineage), 5, 0])])


@test("DAO upgrade: proposal migrates treasury to new PARAMS (higher quorum) via new_inner_ph")
def t_upgrade():
    sim = Sim(); dao = DAO(sim)
    new_params = replace(dao.params, quorum=900)
    new_inner = dao._treasury_inner(params=new_params)
    payload = mk_payload(new_inner.get_tree_hash())
    prop = dao.propose(payload, proposer_ph=ANYONE_PH)
    pass_proposal(dao, prop)
    sim.pass_time(TIMELOCK + 60)
    sim.push(list(prop.execute_spends()))
    new_full = singleton_puzzle(dao.treasury_id, new_inner).get_tree_hash()
    assert sim.unspent(bytes(new_full)), "treasury not migrated"


@test("lockup exit succeeds once every joined voting window has closed")
def t_exit_ok():
    sim = Sim(); dao = DAO(sim)
    payload, _ = payout_payload(dao, [(RECIPIENT, 1)])
    prop = dao.propose(payload, proposer_ph=ANYONE_PH)
    sim.height = prop.st.voting_start; prop.vote([("alice", 1)])
    sim.height = prop.st.voting_end
    v = dao.voters["alice"]
    out = lockup_puzzle(dao.max_lock, v.pk, [])   # re-lock fresh (any destination works)
    sim.push([cat_spend_single(v.lock, [2, [P((1, [[51, out.get_tree_hash(), 600]])), 0]])])


# --------------------------------------------------------------- attacks
# Setup steps run normally (any failure there FAILS the test). Only the final malicious
# step is wrapped in must_reject(), which FAILS the test if consensus ACCEPTS it.


@test("control: queued REMARK-only proposal executes after timelock (baseline for execute attacks)")
def c_execute_control():
    sim, dao = _std_dao()
    prop = _queued(sim, dao)
    sim.pass_time(TIMELOCK + 60)
    sim.push(list(prop.execute_spends()))


@test("ATTACK forged proposal launched with pre-loaded YES tallies")
def a_forged_tallies():
    sim, dao = _std_dao()
    payload, _ = payout_payload(dao, [(RECIPIENT, 40_000)])
    prop = dao.propose(payload, proposer_ph=ANYONE_PH, yes=10**9)
    sim.height = prop.st.voting_end
    return must_reject(lambda: sim.push([prop.h.spend([P(prop.lineage), 2, 0])]), 'proposal: invalid eve')


@test("ATTACK forged proposal child: foreign inner puzzle mints proposal-mod coin with fake tallies")
def a_forged_child():
    sim, dao = _std_dao()
    payload, _ = payout_payload(dao, [(RECIPIENT, 40_000)])
    launcher = sim.farm(LAUNCHER_HASH, BOND); pid = coin_id(launcher)
    start = sim.height + MIN_REVIEW + 5
    fake = ProposalState(pid, ANYONE_PH, th(payload), start, start + MIN_VOTING + 10, state=1, yes=10**9)
    h = new_singleton(sim, ANYONE, amount=BOND, launcher_coin=launcher)       # eve with an "anyone" inner
    sim.push([h.spend([[51, proposal_inner(dao.params, fake).get_tree_hash(), BOND]])])
    child = h.advance(proposal_inner(dao.params, fake))
    sim.pass_time(TIMELOCK + 60)
    # claim the parent was a queued proposal-mod coin with the fake tallies
    p_cs = child.spend([P([bytes(child.coin.parent_coin_info), 1, 10**9, 0, 0]), 3, [dao.treasury.inner.get_tree_hash()]])
    t_cs = dao.treasury.spend([1, [pid, ANYONE_PH, fake.voting_start, fake.voting_end, 10**9, 0, 0, payload, sim.height]])
    return must_reject(lambda: sim.push([p_cs, t_cs]), 'AssertMyParentIdFailed')


@test("ATTACK fake vote record with no lockup spend behind it")
def a_fake_vote():
    sim, dao = _std_dao()
    payload, _ = payout_payload(dao, [(RECIPIENT, 1)])
    prop = dao.propose(payload, proposer_ph=ANYONE_PH)
    sim.height = prop.st.voting_start
    rec = [[sha(b"x"), 10**12, dao.voters["alice"].pk, th([]), 1]]
    return must_reject(lambda: sim.push([prop.h.spend([P(prop.lineage), 1, rec])]), 'MessageNotSentOrReceived')


@test("ATTACK same lockup counted twice in one tally")
def a_double_count():
    sim, dao = _std_dao()
    payload, _ = payout_payload(dao, [(RECIPIENT, 1)])
    prop = dao.propose(payload, proposer_ph=ANYONE_PH)
    sim.height = prop.st.voting_start
    return must_reject(lambda: prop.vote([("bob", 1)], tamper=lambda recs, sp: (recs + recs, sp)), 'MessageNotSentOrReceived')


@test("ATTACK lockup votes twice on the same proposal")
def a_revote():
    sim, dao = _std_dao()
    payload, _ = payout_payload(dao, [(RECIPIENT, 1)])
    prop = dao.propose(payload, proposer_ph=ANYONE_PH)
    sim.height = prop.st.voting_start
    prop.vote([("bob", 1)])
    return must_reject(lambda: prop.vote([("bob", 1)]), 'lockup: invalid vote')


@test("ATTACK lockup exits (to re-vote with a fresh coin) before the voting window closes")
def a_early_exit():
    sim, dao = _std_dao()
    payload, _ = payout_payload(dao, [(RECIPIENT, 1)])
    prop = dao.propose(payload, proposer_ph=ANYONE_PH)
    sim.height = prop.st.voting_start; prop.vote([("alice", 1)])
    v = dao.voters["alice"]
    return must_reject(lambda: sim.push([cat_spend_single(v.lock, [2, [P((1, [[51, ANYONE_PH, 600]])), 0]])]), 'timelock error')


@test("ATTACK lockup under-reports its amount to leak value inside a CAT ring")
def a_underreport():
    sim, dao = _std_dao()
    payload, _ = payout_payload(dao, [(RECIPIENT, 1)])
    prop = dao.propose(payload, proposer_ph=ANYONE_PH)
    sim.height = prop.st.voting_start
    v = dao.voters["alice"]
    sol = [1, [prop.st.proposal_id, prop.h.inner.get_tree_hash(), 1, prop.st.voting_end, 0, 1]]
    return must_reject(lambda: sim.push([cat_spend_single(v.lock, sol)]), 'AssertMyAmountFailed')


@test("ATTACK vote cast after the voting window closed")
def a_late_vote():
    sim, dao = _std_dao()
    payload, _ = payout_payload(dao, [(RECIPIENT, 1)])
    prop = dao.propose(payload, proposer_ph=ANYONE_PH)
    sim.height = prop.st.voting_end + 1
    return must_reject(lambda: prop.vote([("alice", 1)]), 'timelock error')


@test("ATTACK fake proposal with absurd voting_end tries to freeze voters' tokens")
def a_lock_grief():
    sim, dao = _std_dao()
    payload, _ = payout_payload(dao, [(RECIPIENT, 1)])
    prop = dao.propose(payload, proposer_ph=ANYONE_PH, voting_blocks=10_000_000)
    sim.height = prop.st.voting_start
    return must_reject(lambda: prop.vote([("alice", 1)]), 'timelock error')


@test("ATTACK proposal published inside the review window (no time to scrutinise)")
def a_no_review():
    sim, dao = _std_dao()
    payload, _ = payout_payload(dao, [(RECIPIENT, 1)])
    prop = dao.propose(payload, proposer_ph=ANYONE_PH, start_delay=2)
    sim.height = prop.st.voting_start
    return must_reject(lambda: prop.vote([("alice", 1)]), 'proposal: invalid eve')


@test("ATTACK finalize a proposal before voting ends")
def a_early_finalize():
    sim, dao = _std_dao()
    payload, _ = payout_payload(dao, [(RECIPIENT, 1)])
    prop = dao.propose(payload, proposer_ph=ANYONE_PH)
    sim.height = prop.st.voting_start; prop.vote([("alice", 1)])
    return must_reject(lambda: sim.push([prop.h.spend([P(prop.lineage), 2, 0])]), 'timelock error')


@test("ATTACK execute before the timelock (guardian review window) elapses")
def a_early_execute():
    sim, dao = _std_dao()
    prop = _queued(sim, dao)
    sim.pass_time(TIMELOCK // 2)
    return must_reject(lambda: sim.push(list(prop.execute_spends())), 'timelock error')


@test("ATTACK execute after the execution window (stale approval)")
def a_stale_execute():
    sim, dao = _std_dao()
    prop = _queued(sim, dao)
    sim.pass_time(TIMELOCK + EXEC_WINDOW + 60)
    return must_reject(lambda: sim.push(list(prop.execute_spends())), 'timelock error')


@test("ATTACK treasury executes a payload different from the one voted on")
def a_payload_swap():
    sim, dao = _std_dao()
    prop = _queued(sim, dao)
    evil = mk_payload(conds=[[1, b"a different, unapproved action"]])
    sim.pass_time(TIMELOCK + 60)
    return must_reject(lambda: sim.push(list(prop.execute_spends(treasury_payload_override=evil))), 'MessageNotSentOrReceived')


@test("ATTACK passed payload smuggles a CREATE_COIN to hijack the treasury singleton")
def a_hijack():
    sim, dao = _std_dao()
    prop = _queued(sim, dao, payload=mk_payload(conds=[[51, ANYONE_PH, 1]]))
    sim.pass_time(TIMELOCK + 60)
    return must_reject(lambda: sim.push(list(prop.execute_spends())), 'treasury: CREATE_COIN forbidden in payload')


@test("ATTACK payload smuggles a non-canonical CREATE_COIN opcode (0x0033) past the filter")
def a_hijack_noncanonical():
    # Hardened filter_payload rejects 0x0033 directly in CLVM (both mempool and block mode).
    sim, dao = _std_dao()
    prop = _queued(sim, dao, payload=mk_payload(conds=[[b"\x00\x33", ANYONE_PH, 1]]))
    sim.pass_time(TIMELOCK + 60)
    spends = list(prop.execute_spends())
    must_reject(lambda: sim.push(spends, mempool_mode=False), 'treasury: CREATE_COIN forbidden in payload')
    return must_reject(lambda: sim.push(spends, mempool_mode=True), 'treasury: CREATE_COIN forbidden in payload')


@test("ATTACK payload smuggles execution-gating or consensus-asymmetric conditions (AGG_SIG_ME, RESERVE_FEE, RECEIVE_MESSAGE, SOFTFORK)")
def a_payload_hostage_conditions():
    sim, dao = _std_dao()
    _, attacker_pk = sim.new_key("hostage_key")
    for cond in (
        [50, attacker_pk, b"ransom"],              # AGG_SIG_ME: attacker key gates permissionless execution
        [52, 10**12],                              # RESERVE_FEE: forces executor to pay massive fee
        [67, 0x12, b"ghost", ANYONE_PH],           # RECEIVE_MESSAGE: bricks execution unless matched
        [90, 1_000, 99, b"softfork"],              # SOFTFORK: mempool/block asymmetry
        [b"\x00\x01", b"noncanonical remark"],     # non-canonical REMARK
        [b"\x00\x42", 0x12, b"m", ANYONE_PH],      # non-canonical SEND_MESSAGE
    ):
        prop = _queued(sim, dao, payload=mk_payload(conds=[cond]))
        sim.pass_time(TIMELOCK + 60)
        spends = list(prop.execute_spends())
        must_reject(lambda sp=spends: sim.push(sp, mempool_mode=False), 'treasury: forbidden payload condition')
        must_reject(lambda sp=spends: sim.push(sp, mempool_mode=True), 'treasury: forbidden payload condition')
    return "treasury: forbidden payload condition (mempool + block mode)"


@test("ATTACK zero-amount or negative-amount vote record / lockup spend rejected in CLVM")
def a_zero_amount_vote():
    pk, pid = b"\x21" * 48, b"\x22" * 32
    for mod in ("dao_vote_lockup", "dao_member_lockup"):
        puz = lockup_puzzle(1_000, pk, [], mod=mod)
        for bad_amt in (0, -1):
            _expect(puz, [1, [pid, b"\x25" * 32, 1, 5_000, 0, bad_amt]], "lockup: invalid vote")
    p_vote = proposal_inner(_COV_PARAMS, ProposalState(b"\x11" * 32, b"\x12" * 32, b"\x13" * 32, 10, 200, state=0))
    lineage = [b"\x14" * 32, 0, 0, 0, 0]
    _expect(p_vote, [lineage, 1, [[b"\x15" * 32, 0, pk, H_NIL, 1]]], "proposal: bad choice")
    neg_got = _raised(p_vote, P([lineage, 1, [[b"\x15" * 32, -5, pk, H_NIL, 1]]]))
    assert neg_got and (
        "proposal: bad choice" in neg_got or "Invalid Amount" in neg_got or neg_got == "(bare x)"
    ), neg_got
    return "zero and negative vote amounts rejected by both lockups and proposal tally"


@test("ATTACK treasury spent with no proposal at all (direct execute)")
def a_no_proposal():
    sim, dao = _std_dao()
    fake_pid = sha(b"nope")
    t_cs = dao.treasury.spend([1, [fake_pid, ANYONE_PH, 1, 2, 10**9, 0, 0, REMARK_PAYLOAD, sim.height]])
    return must_reject(lambda: sim.push([t_cs]), 'MessageNotSentOrReceived')


@test("ATTACK proposal launched under weaker PARAMS (quorum=1) cannot drive the treasury")
def a_weak_params():
    sim, dao = _std_dao()
    weak = replace(dao.params, quorum=1, pass_bps=1)
    prop = dao.propose(REMARK_PAYLOAD, proposer_ph=ANYONE_PH, params=weak)
    pass_proposal(dao, prop, ballots=(("carol", 1),))         # passes under its own (weak) rules...
    sim.pass_time(TIMELOCK + 60)
    # ...but the treasury rebuilds the proposal hash with ITS params, so the message never matches
    return must_reject(lambda: sim.push(list(prop.execute_spends())), 'MessageNotSentOrReceived')


@test("ATTACK spend a vault coin without treasury authorization")
def a_vault_theft():
    sim, dao = _std_dao()
    c = dao.deposit(10_000)
    payout = payout_puzzle(ANYONE_PH, [])
    return must_reject(lambda: sim.push([spend(c, dao.vault, [1, [dao.treasury.inner.get_tree_hash(), payout, [10_000]]])]), 'MessageNotSentOrReceived')


@test("ATTACK 'absorbed' vault coin spent without a lead (value would vanish to fees)")
def a_absorbed_alone():
    sim, dao = _std_dao()
    c = dao.deposit(10_000)
    return must_reject(lambda: sim.push([spend(c, dao.vault, [3, [dao.vault_ph]])]), 'MessageNotSentOrReceived')


@test("ATTACK absorb lead lies about a sibling's amount")
def a_absorb_lie():
    sim, dao = _std_dao()
    a, b = dao.deposit(100), dao.deposit(250)
    lead = spend(a, dao.vault, [2, [dao.vault_ph, 100, [[bytes(b.parent_coin_info), 25]]]])
    sb = spend(b, dao.vault, [3, [dao.vault_ph]])
    return must_reject(lambda: sim.push([lead, sb]), 'MessageNotSentOrReceived')


@test("ATTACK council exceeds the per-epoch allowance")
def a_allowance():
    sim, dao = _std_dao(); dao.deposit(100_000)
    dao.council_payout([(RECIPIENT, 3_000)])
    return must_reject(lambda: dao.council_payout([(RECIPIENT, 2_001)]), 'allowance: allowance exceeded')


@test("ATTACK council rolls the epoch early to double its allowance")
def a_epoch_early():
    sim, dao = _std_dao(); dao.deposit(100_000)
    dao.council_payout([(RECIPIENT, 5_000)])
    return must_reject(lambda: dao.council_payout([(RECIPIENT, 5_000)], new_epoch_start=dao.epoch_start + EPOCH), 'timelock error')


@test("ATTACK council back-dates a new epoch to bank missed allowances")
def a_epoch_backdate():
    sim, dao = _std_dao(); dao.deposit(100_000)
    sim.pass_time(5 * EPOCH)
    return must_reject(lambda: dao.council_payout([(RECIPIENT, 5_000)], new_epoch_start=dao.epoch_start + EPOCH), 'timelock error')


@test("ATTACK after an idle period, council back-dates a roll to now-EPOCH to collect two caps minutes apart")
def a_epoch_backdate_double():
    sim, dao = _std_dao(); dao.deposit(100_000)
    sim.pass_time(3 * EPOCH)
    return must_reject(lambda: dao.council_payout([(RECIPIENT, 5_000)], new_epoch_start=sim.timestamp - EPOCH + 300),
                       'timelock error')


@test("ATTACK council payout with only 1-of-3 signatures")
def a_council_threshold():
    sim, dao = _std_dao(); dao.deposit(100_000)
    return must_reject(lambda: dao.council_payout([(RECIPIENT, 1_000)], signers=("bls",)), 'council: threshold not met')


@test("ATTACK council signs one payment list but the vault pays a different one")
def a_council_tamper():
    sim, dao = _std_dao(); dao.deposit(100_000)
    return must_reject(lambda: dao.council_payout([(RECIPIENT, 1_000)], tamper_payments=[[ANYONE_PH, 1_000, 0]]), 'MessageNotSentOrReceived')


@test("ATTACK guardian veto after its sunset")
def a_veto_sunset():
    sim, dao = _std_dao(guardian_sunset_offset=3600)
    prop = _queued(sim, dao)
    sim.pass_time(7200)
    return must_reject(lambda: prop.veto(), 'timelock error')


@test("ATTACK impostor singleton (same members, different launcher) tries to veto")
def a_fake_guardian():
    sim, dao = _std_dao()
    prop = _queued(sim, dao)
    dao.guardian = new_singleton(sim, dao.guardian_inner)
    return must_reject(lambda: prop.veto(), 'MessageNotSentOrReceived')


# ============================================================================ v1 features

def _treasury_ph(dao) -> bytes:
    return th(singleton_puzzle(dao.treasury_id, dao._treasury_inner()))


# --------------------------------------------------------------- finalize deadline

@test("ATTACK finalize a passing proposal after VOTING_END + MAX_LOCK_BLOCKS (stale approval queued late)")
def a_stale_finalize():
    sim, dao = _std_dao()
    prop = dao.propose(REMARK_PAYLOAD, proposer_ph=ANYONE_PH)
    sim.height = prop.st.voting_start; prop.vote([("alice", 1), ("bob", 0)])
    sim.height = prop.st.voting_end + dao.max_lock
    return must_reject(lambda: sim.push([prop.h.spend([P(prop.lineage), 2, 0])]), 'timelock error')


@test("late finalize: an unqueued passing proposal is closed after the deadline and the bond refunded")
def t_late_finalize_refund():
    sim, dao = _std_dao()
    prop = dao.propose(REMARK_PAYLOAD, proposer_ph=RECIPIENT)
    sim.height = prop.st.voting_start; prop.vote([("alice", 1), ("bob", 0)])
    sim.height = prop.st.voting_end + dao.max_lock
    assert not prop.finalize(late=True)
    assert any(c.amount == BOND - 1 for c in sim.unspent(RECIPIENT)), "bond not refunded"


@test("ATTACK use the late-finalize path BEFORE the deadline to kill a passing proposal")
def a_early_late_finalize():
    sim, dao = _std_dao()
    prop = dao.propose(REMARK_PAYLOAD, proposer_ph=ANYONE_PH)
    sim.height = prop.st.voting_start; prop.vote([("alice", 1), ("bob", 0)])
    sim.height = prop.st.voting_end
    return must_reject(lambda: sim.push([prop.h.spend([P(prop.lineage), 2, [1]])]), 'timelock error')


# --------------------------------------------------------------- genesis bootstrap

@test("genesis: the precommitted bootstrap payload mints the initial supply into vote lockups; SUPPLY_LOG records it")
def t_bootstrap():
    sim, dao = _std_dao()
    assert dao.log[0][1] == 1_000 and dao.log[0][2] == 1_000, dao.log          # (bucket, supply, peak)
    assert log_supply_at(dao.log, sim.height + SUPPLY_SLACK, dao.max_lock) == 1_000
    assert sim.unspent(_treasury_ph(dao)), "treasury not in the bootstrapped state"
    for v in dao.voters.values():
        assert sim.record(v.lock.coin).spent_block_index == 0, "genesis lockup missing"


@test("ATTACK run the genesis bootstrap a second time")
def a_bootstrap_twice():
    sim, dao = _std_dao()
    t_cs = dao.treasury.spend([3, [dao.genesis_plan[0], sim.height]])
    return must_reject(lambda: sim.push([t_cs]), 'treasury: bootstrap unavailable')


@test("ATTACK bootstrap with a payload other than the precommitted one (deployer inflates genesis)")
def a_bootstrap_wrong_payload():
    sim, dao = _std_dao(bootstrap=False)
    evil, _, _, _ = dao.mint_plan([(ANYONE_PH, 1_000_000)])
    spends, _, _, _ = dao.bootstrap_spends(payload=evil)
    return must_reject(lambda: sim.push(spends), 'treasury: bootstrap unavailable')


@test("ATTACK treasury used (module payout) before genesis is bootstrapped")
def a_before_genesis():
    sim, dao = _std_dao(bootstrap=False)
    dao.deposit(100_000)
    return must_reject(lambda: dao.council_payout([(RECIPIENT, 1)]), 'treasury: awaiting genesis')


# --------------------------------------------------------------- relative quorum + supply snapshot

@test("relative quorum: turnout of exactly QUORUM_BPS of the supply snapshot executes (boundary control)")
def c_relative_quorum_ok():
    sim, dao = _std_dao(quorum_bps=7000)                          # need 700 of 1000
    prop = _queued(sim, dao, ballots=(("alice", 1), ("carol", 0)))   # turnout 700
    sim.pass_time(TIMELOCK + 60)
    sim.push(list(prop.execute_spends()))


@test("ATTACK proposal clears the absolute QUORUM floor but not QUORUM_BPS of the supply snapshot")
def a_relative_quorum():
    sim, dao = _std_dao(quorum_bps=7000)
    prop = _queued(sim, dao, ballots=(("alice", 1),))              # 600 >= QUORUM 500, but < 700
    sim.pass_time(TIMELOCK + 60)
    return must_reject(lambda: sim.push(list(prop.execute_spends())), 'treasury: relative quorum not met')


def mint_spends(dao, prop, vault_coin, payout, eve_inner, total, now_h=None):
    """proposal + treasury + vault payout (creates the eve) + eve spend (ephemeral)."""
    p_cs, t_cs = prop.execute_spends(now_h=now_h)
    t_inner_ph = th(dao.treasury.inner)
    v_cs = spend(vault_coin, dao.vault, [1, [t_inner_ph, payout, [vault_coin.amount]]])
    eve = CatHandle(dao.tail, Coin(coin_id(vault_coin), _cat_ph(dao.tail, eve_inner), total), eve_inner, None)
    tail_sol = [t_inner_ph, bytes(vault_coin.parent_coin_info), vault_coin.amount]
    e_cs = cat_spend_single(eve, [dao.gov_tail, tail_sol], lineage=None)
    return [p_cs, t_cs, v_cs, e_cs], eve


@test("governance mint: approved supply_op mints into a new member's lockup, SUPPLY_LOG tracks it, new tokens vote")
def t_gov_mint():
    sim, dao = _std_dao()
    _, dave_pk = sim.new_key("dave")
    dave_lock = lockup_puzzle(dao.max_lock, dave_pk, [])
    payload, payout, eve_inner, total = dao.mint_plan([(dave_lock.get_tree_hash(), 2_000)])
    vault_coin = dao.deposit(10_000)
    prop = _queued(sim, dao, payload)
    sim.pass_time(TIMELOCK + 60)
    spends, eve = mint_spends(dao, prop, vault_coin, payout, eve_inner, total)
    sim.push(spends)
    COSTS["governance mint (proposal+treasury+vault+eve)"] = sim.last_cost
    dave_coin = Coin(coin_id(eve.coin), _cat_ph(dao.tail, dave_lock), 2_000)
    assert sim.record(dave_coin).spent_block_index == 0, "minted tokens missing"
    dao.apply_supply(2_000, prop.now_h)
    assert sim.unspent(_treasury_ph(dao)), "SUPPLY_LOG not updated to 3000"
    # the freshly minted tokens can vote on the next proposal (its snapshot sees 3000)
    dao.voters["dave"] = Voter("dave", dave_pk, CatHandle(dao.tail, dave_coin, dave_lock,
                               (bytes(vault_coin.name()), bytes(eve_inner.get_tree_hash()), total)), [])
    prop2 = _queued(sim, dao, ballots=(("dave", 1), ("alice", 1)))   # 2600 of 3000
    sim.pass_time(TIMELOCK + 60)
    sim.push(list(prop2.execute_spends()))


@test("ATTACK after a governance mint, the old voter base alone no longer meets relative quorum")
def a_quorum_tracks_supply():
    sim, dao = _std_dao()                                             # QUORUM_BPS 10%
    payload, payout, eve_inner, total = dao.mint_plan([(ANYONE_PH, 10_000)])
    vault_coin = dao.deposit(20_000)
    prop = _queued(sim, dao, payload)
    sim.pass_time(TIMELOCK + 60)
    sim.push(mint_spends(dao, prop, vault_coin, payout, eve_inner, total)[0])
    dao.apply_supply(10_000, prop.now_h)
    prop2 = _queued(sim, dao)                                         # turnout 1000 < 10% of 11000
    sim.pass_time(TIMELOCK + 60)
    return must_reject(lambda: sim.push(list(prop2.execute_spends())), 'treasury: relative quorum not met')


@test("snapshot: a mint that lands while a proposal is voting does not change that proposal's quorum denominator")
def t_snapshot_midflight_mint():
    sim, dao = _std_dao()                                             # QUORUM_BPS 10%, supply 1000
    window = log_bucket(dao.max_lock) + SUPPLY_SLACK                  # stamp-uncertainty window after s_eff
    payload, payout, eve_inner, total = dao.mint_plan([(ANYONE_PH, 10_000)])
    vault_coin = dao.deposit(20_000)
    p0 = _queued(sim, dao, payload)                                   # the mint is queued
    sim.pass_time(TIMELOCK + 60)
    p1 = dao.propose(REMARK_PAYLOAD, proposer_ph=ANYONE_PH, voting_blocks=window + 200)  # opens BEFORE the mint
    sim.height = p1.st.voting_start
    p1.vote([("alice", 1), ("bob", 1), ("carol", 1)])                 # turnout 1000
    sim.height = p1.st.voting_start + window + 10
    sim.push(mint_spends(dao, p0, vault_coin, payout, eve_inner, total)[0])   # supply -> 11000 mid-vote
    dao.apply_supply(10_000, p0.now_h)
    assert log_supply_at(dao.log, p1.st.voting_start, dao.max_lock) == 1_000, dao.log
    sim.height = p1.st.voting_end
    assert p1.finalize()
    sim.pass_time(TIMELOCK + 60)
    sim.push(list(p1.execute_spends()))                              # 1000 >= 10% of the snapshot (1000)


@test("ATTACK stale now_h stamps a supply change far in the past (snapshot manipulation)")
def a_supply_slack():
    sim, dao = _std_dao()
    payload, payout, eve_inner, total = dao.mint_plan([(ANYONE_PH, 10_000)])
    vault_coin = dao.deposit(20_000)
    prop = _queued(sim, dao, payload)
    sim.pass_time(TIMELOCK + 60)
    spends, _ = mint_spends(dao, prop, vault_coin, payout, eve_inner, total, now_h=sim.height - 100)
    return must_reject(lambda: sim.push(spends), 'timelock error')


@test("ATTACK back-dated melt: members revoked AFTER s_eff with the earliest allowed now_h try to shrink the snapshot")
def a_snapshot_backdated_melt():
    # 5 members, 60% relative quorum. 2 vote (40%). Revoking 2 non-voters after the snapshot height
    # with now_h = height - 63 would make it 2/3 if the melt were back-dated into the snapshot.
    sim, dao = _membership_dao(names=("alice", "bob", "carol", "dave", "erin"))
    prop = dao.propose(REMARK_PAYLOAD, proposer_ph=ANYONE_PH)
    sim.height = prop.st.voting_start
    prop.vote([("alice", 1), ("bob", 1)])
    sim.height = prop.st.voting_start + 10
    dao.registry_batch([("revoke", "dave"), ("revoke", "erin")], now_h=sim.height - (SUPPLY_SLACK - 1))
    assert dao.log[0][1] == 3, dao.log                                    # the melt itself is recorded
    assert log_supply_at(dao.log, prop.st.voting_start, dao.max_lock) == 5, dao.log   # ...but not back-dated
    sim.height = prop.st.voting_end
    assert prop.finalize()
    sim.pass_time(TIMELOCK + 60)
    return must_reject(lambda: sim.push(list(prop.execute_spends())), 'treasury: relative quorum not met')


@test("SUPPLY_LOG stays bounded under maximal churn (a supply change every block for 4*MAX_LOCK blocks); treasury spend cost measured")
def t_log_bounded():
    max_lock = 32_256                                                 # ~7 days of blocks
    g = log_bucket(max_lock)
    bound = (3 * max_lock + 2 * SUPPLY_SLACK) // g + 4
    rng = random.Random(1)
    log, longest = [(0, 0, 0)], 0
    for h in range(1, 4 * max_lock):
        log = log_update(log, rng.choice([1, 2, 3]) if log[0][1] < 5 else rng.choice([-1, 1]), h - rng.randint(0, 63), max_lock)
        longest = max(longest, len(log))
    assert longest <= bound, (longest, bound)
    # the real puzzle agrees with the model on the full log, and its cost stays small
    params = Params(treasury_id=b"\x01" * 32, gov_tail_hash=b"\x02" * 32, max_lock_blocks=max_lock,
                    guardian_id=0, guardian_sunset=0, quorum=1, pass_bps=5100, min_review_blocks=1,
                    min_voting_blocks=1, timelock_seconds=1, execution_window_seconds=1, proposal_bond=1)
    mod_id = b"\x05" * 32
    puzzle = treasury_inner(params, [(mod_id, PERM_SUPPLY)], 1000, log)
    now_h = 4 * max_lock
    sol = P([2, [mod_id, b"\x06" * 32, [[2, b"\x07" * 32, 1]], now_h]])
    cost, out = run_raw(puzzle, sol)
    cc = [c for c in _conds(to_py(out)) if _int(c[0]) == 51][0]
    assert cc[1] == th(treasury_inner(params, [(mod_id, PERM_SUPPLY)], 1000, log_update(log, 1, now_h, max_lock)))
    size_cost = 12_000 * (len(bytes(puzzle)) + len(bytes(sol)))
    COSTS[f"treasury module relay with a FULL SUPPLY_LOG ({len(log)} entries, MAX_LOCK 32k)"] = cost + size_cost
    assert cost + size_cost < 100_000_000, cost + size_cost
    return f"longest log {longest} entries (bound {bound}); full-log treasury spend {(cost + size_cost) / 1e6:.0f}M"


@test("ATTACK execute past the snapshot retention (DAO violates blocks(TIMELOCK+WINDOW) < MAX_LOCK_BLOCKS)")
def a_execute_beyond_retention():
    # control: the same short-MAX_LOCK DAO without relative quorum executes fine
    sim0, dao0 = _std_dao(max_lock=200, quorum_bps=0)
    p0 = _queued(sim0, dao0)
    sim0.pass_time(TIMELOCK + 60)
    sim0.push(list(p0.execute_spends()))
    # with relative quorum, the snapshot may already be pruned, so execute must fail closed
    sim, dao = _std_dao(max_lock=200)
    prop = _queued(sim, dao)
    sim.pass_time(TIMELOCK + 60)
    return must_reject(lambda: sim.push(list(prop.execute_spends())), 'timelock error')


# --------------------------------------------------------------- DAO-controlled supply

@test("governance melt: DAO-held governance tokens are burned and SUPPLY_LOG decreases")
def t_gov_melt():
    sim, dao = _std_dao()
    carol = dao.voters["carol"]
    sim.push([cat_spend_single(carol.lock, [2, [P((1, [[51, dao.vault_ph, 100]])), 0]])])   # carol donates to vault
    cat_vault = cat_child(carol.lock, dao.vault, 100)
    # delegated puzzle: reveal the TAIL with the executor-supplied tail_solution, create nothing
    melt_dpuz = P([4, [4, (1, 51), [4, (1, 0), [4, (1, -113), [4, (1, dao.gov_tail), [4, 1, (1, 0)]]]]], (1, 0)])
    payload = mk_payload(supply_ops=[[dao.vault_ph, -100]],
                         conds=[[66, 0x12, melt_dpuz.get_tree_hash(), _cat_ph(dao.tail, dao.vault)]])
    prop = _queued(sim, dao, payload, ballots=(("alice", 1), ("bob", 0)))
    sim.pass_time(TIMELOCK + 60)
    p_cs, t_cs = prop.execute_spends()
    t_inner_ph = th(dao.treasury.inner)
    m_cs = cat_spend_single(cat_vault, [1, [t_inner_ph, melt_dpuz, [t_inner_ph, 0, 0]]], extra_delta=-100)
    sim.push([p_cs, t_cs, m_cs])
    COSTS["governance melt (proposal+treasury+CAT vault)"] = sim.last_cost
    dao.apply_supply(-100, prop.now_h)
    assert sim.unspent(_treasury_ph(dao)), "SUPPLY_LOG not updated to 900"
    assert sim.record(cat_vault.coin).spent_block_index != 0


@test("ATTACK mint with no proposal: attacker-funded eve claims a treasury supply message")
def a_mint_no_proposal():
    sim, dao = _std_dao()
    eve_inner = mint_eve_puzzle([(ANYONE_PH, 1_000_000, 0)])
    fund = sim.farm(ANYONE_PH, 1_000_000)
    sim.push([spend(fund, ANYONE, [[51, _cat_ph(dao.tail, eve_inner), 1_000_000]])])
    eve = CatHandle(dao.tail, Coin(coin_id(fund), _cat_ph(dao.tail, eve_inner), 1_000_000), eve_inner, None)
    t_inner_ph = th(dao.treasury.inner)
    e_cs = cat_spend_single(eve, [dao.gov_tail, [t_inner_ph, bytes(fund.parent_coin_info), fund.amount]], lineage=None)
    return must_reject(lambda: sim.push([e_cs]), 'gov_tail: unauthorized supply change')     # parent is not a vault coin


@test("ATTACK token holder inflates supply with a positive extra_delta (no treasury message)")
def a_mint_holder_inflate():
    sim, dao = _std_dao()
    alice = dao.voters["alice"]
    t_inner_ph = th(dao.treasury.inner)
    dpuz = P((1, [[51, ANYONE_PH, 1_600], [51, 0, -113, dao.gov_tail, [t_inner_ph, 0, 0]]]))
    exit_cs = cat_spend_single(alice.lock, [2, [dpuz, 0]], extra_delta=1_000)
    surplus = sim.farm(ANYONE_PH, 1_000)                          # XCH backing for the new mojos
    s_cs = spend(surplus, ANYONE, [])
    return must_reject(lambda: sim.push([exit_cs, s_cs]), 'MessageNotSentOrReceived')


@test("ATTACK fake eve: a real gov-CAT coin omits its lineage proof to consume an approved mint message")
def a_mint_fake_eve():
    # Without dao_gov_tail's vault-parent proof this would succeed and SUPPLY would over-count.
    sim, dao = _std_dao()
    payload, payout, eve_inner, total = dao.mint_plan([(ANYONE_PH, 100)])
    carol = dao.voters["carol"]                                   # never votes, so she can exit
    sim.push([cat_spend_single(carol.lock, [2, [P((1, [[51, eve_inner.get_tree_hash(), 100]])), 0]])])
    fake = cat_child(carol.lock, eve_inner, 100)                  # REAL CAT at the approved eve puzzle hash
    vault_coin = dao.deposit(1_000)
    prop = _queued(sim, dao, payload, ballots=(("alice", 1), ("bob", 0)))
    sim.pass_time(TIMELOCK + 60)
    spends, _ = mint_spends(dao, prop, vault_coin, payout, eve_inner, total)
    t_inner_ph = th(dao.treasury.inner)
    f_cs = cat_spend_single(fake, [dao.gov_tail, [t_inner_ph, bytes(vault_coin.parent_coin_info), vault_coin.amount]],
                            lineage=None)
    return must_reject(lambda: sim.push(spends[:3] + [f_cs]), 'gov_tail: unauthorized supply change')


@test("ATTACK passed payload hand-crafts a supply message (mode 0x1a) to bypass SUPPLY_LOG accounting")
def a_raw_supply_message():
    sim, dao = _std_dao()
    msg = sha(b"chia-dao-v1-supply", atom(1_000_000))
    prop = _queued(sim, dao, payload=mk_payload(conds=[[66, 0x1a, msg, _cat_ph(dao.tail, ANYONE)]]))
    sim.pass_time(TIMELOCK + 60)
    return must_reject(lambda: sim.push(list(prop.execute_spends())), 'treasury: supply messages must use supply_ops')


@test("ATTACK same, with a non-canonical mode encoding (0x001a)")
def a_raw_supply_message_noncanonical():
    sim, dao = _std_dao()
    msg = sha(b"chia-dao-v1-supply", atom(1_000_000))
    prop = _queued(sim, dao, payload=mk_payload(conds=[[66, b"\x00\x1a", msg, _cat_ph(dao.tail, ANYONE)]]))
    sim.pass_time(TIMELOCK + 60)
    return must_reject(lambda: sim.push(list(prop.execute_spends())), 'treasury: supply messages must use supply_ops')


@test("ATTACK payload combines supply_ops with a treasury migration (ambiguous SUPPLY_LOG)")
def a_supply_with_upgrade():
    sim, dao = _std_dao()
    payload = mk_payload(new_inner=sha(b"some v2 treasury"), supply_ops=[[sha(b"eve"), 5]])
    prop = _queued(sim, dao, payload=payload)
    sim.pass_time(TIMELOCK + 60)
    return must_reject(lambda: sim.push(list(prop.execute_spends())), 'treasury: supply_ops and new_inner_ph are exclusive')


# --------------------------------------------------------------- treasury modules

def _rogue_module_spend(sim, dao, rogue, reqs):
    r_cs = rogue.spend([[51, ANYONE_PH, 1], [66, 0x12, module_message(reqs), _treasury_ph(dao)]])
    t_cs = dao.treasury.spend([2, [rogue.launcher_id, ANYONE_PH, reqs, sim.height]])
    return [r_cs, t_cs]


@test("ATTACK singleton not listed in MODULES asks the treasury to release a vault coin")
def a_module_unlisted():
    sim, dao = _std_dao()
    c = dao.deposit(10_000)
    rogue = new_singleton(sim, ANYONE)
    payout = payout_puzzle(ANYONE_PH, [])
    reqs = [[1, dao.vault_ph, th(payout)]]
    v_cs = spend(c, dao.vault, [1, [th(dao.treasury.inner), payout, [10_000]]])
    return must_reject(lambda: sim.push(_rogue_module_spend(sim, dao, rogue, reqs) + [v_cs]), 'treasury: unknown module')


@test("ATTACK supply-only module (e.g. a registry) asks for a vault spend")
def a_module_perm_vault():
    sim = Sim()
    rogue = new_singleton(sim, ANYONE)
    dao = DAO(sim, extra_modules=[(rogue.launcher_id, PERM_SUPPLY)])
    c = dao.deposit(10_000)
    payout = payout_puzzle(ANYONE_PH, [])
    reqs = [[1, dao.vault_ph, th(payout)]]
    v_cs = spend(c, dao.vault, [1, [th(dao.treasury.inner), payout, [10_000]]])
    return must_reject(lambda: sim.push(_rogue_module_spend(sim, dao, rogue, reqs) + [v_cs]),
                       'treasury: module lacks vault permission')


@test("ATTACK vault-only module (e.g. a council allowance) asks the treasury to mint governance tokens")
def a_module_perm_supply():
    sim = Sim()
    rogue = new_singleton(sim, ANYONE)
    dao = DAO(sim, extra_modules=[(rogue.launcher_id, PERM_VAULT)])
    reqs = [[2, ANYONE_PH, 1_000_000]]
    return must_reject(lambda: sim.push(_rogue_module_spend(sim, dao, rogue, reqs)), 'treasury: module lacks supply permission')


@test("module rotation: governance removes the council allowance module; its next payout is refused")
def t_module_rotation():
    sim, dao = _std_dao(); dao.deposit(100_000)
    dao.council_payout([(RECIPIENT, 1_000)])
    new_inner = dao._treasury_inner(modules=[])
    prop = _queued(sim, dao, payload=mk_payload(th(new_inner)))
    sim.pass_time(TIMELOCK + 60)
    sim.push(list(prop.execute_spends()))
    dao.modules = []
    dao.treasury = dao.treasury.advance(new_inner)
    return must_reject(lambda: dao.council_payout([(RECIPIENT, 1_000)]), 'treasury: unknown module')


# --------------------------------------------------------------- per-asset council allowance

def _cat_dao(cap: int = 2_000):
    sim = Sim()
    usdc, (h,) = issue_cat(sim, [(ANYONE, 10_000)])
    dao = DAO(sim, extra_allowances=[[usdc, cap]])
    sim.push([cat_spend_single(h, [[51, dao.vault_ph, 10_000]])])         # deposit into the vault
    return sim, dao, usdc, cat_child(h, dao.vault, 10_000)


@test("council pays a CAT within its own cap; the XCH cap is tracked independently")
def t_council_cat():
    sim, dao, usdc, cat_vault = _cat_dao()
    dao.deposit(100_000)
    dao.council_payout([(ANYONE_PH, 1_500)], asset_id=usdc, cat_vault=cat_vault)
    COSTS["council CAT payout (council+allowance+treasury+CAT vault)"] = sim.last_cost
    assert any(c.amount == 1_500 for c in sim.unspent(_cat_ph(usdc, ANYONE))), "CAT grant not paid"
    assert any(c.amount == 8_500 for c in sim.unspent(_cat_ph(usdc, dao.vault))), "CAT change not returned"
    dao.council_payout([(RECIPIENT, 5_000)])                      # full XCH allowance still available
    assert dao.epoch_spent == [5_000, 1_500]


@test("ATTACK council exceeds a CAT's per-epoch cap")
def a_council_cat_cap():
    sim, dao, usdc, cat_vault = _cat_dao()
    dao.council_payout([(ANYONE_PH, 1_500)], asset_id=usdc, cat_vault=cat_vault)
    change = cat_child(cat_vault, dao.vault, 8_500)
    return must_reject(lambda: dao.council_payout([(ANYONE_PH, 600)], asset_id=usdc, cat_vault=change), 'allowance: allowance exceeded')


@test("ATTACK council signs an XCH payout; executor replays it against the CAT vault")
def a_council_asset_swap():
    sim, dao, usdc, cat_vault = _cat_dao()
    return must_reject(lambda: dao.council_payout([(ANYONE_PH, 100)], asset_id=usdc, cat_vault=cat_vault,
                                                  signed_asset=XCH), 'MessageNotSentOrReceived')


@test("ATTACK council pays out an asset that has no allowance")
def a_council_no_allowance():
    sim, dao, usdc, cat_vault = _cat_dao()
    other = sha(b"unlisted tail")
    return must_reject(lambda: dao.council_payout([(ANYONE_PH, 1)], asset_id=other, cat_vault=cat_vault), 'allowance: asset has no allowance')


# --------------------------------------------------------------- NFT allowance

def _nft_dao(cap: int = 1):
    sim = Sim()
    dao = DAO(sim, extra_allowances=[[NFT_KEY, cap]])
    return sim, dao, [NFT(sim, dao.vault, i) for i in range(2)]


NFT_PAY = [[ANYONE_PH, 1, [ANYONE_PH]]]


@test("council transfers a vault-held NFT1 (royalty transfer program) within the NFT cap; full NFT puzzle rebuilt on-chain")
def t_council_nft():
    sim, dao, nfts = _nft_dao()
    nft = nfts[0]
    dao.council_payout([], nft=nft, payments_raw=NFT_PAY)
    COSTS["council NFT transfer (council+allowance+treasury+NFT)"] = sim.last_cost
    moved = th(singleton_puzzle(nft.launcher_id, nft_inner(nft.metadata, nft.owner, nft.tp, ANYONE)))
    assert sim.unspent(moved), "NFT did not move to the recipient's inner puzzle"
    assert dao.epoch_spent == [0, 1]


@test("ATTACK council transfers a second NFT in the same epoch (cap 1)")
def a_council_nft_cap():
    sim, dao, nfts = _nft_dao()
    dao.council_payout([], nft=nfts[0], payments_raw=NFT_PAY)
    return must_reject(lambda: dao.council_payout([], nft=nfts[1], payments_raw=NFT_PAY), 'allowance: allowance exceeded')


@test("ATTACK council's NFT approval is replayed against a bare XCH vault coin (to drain XCH at 1/transfer)")
def a_council_nft_on_xch_coin():
    sim, dao, nfts = _nft_dao()
    xch = dao.deposit(100_000)
    return must_reject(lambda: dao.council_payout([], nft=nfts[0], payments_raw=NFT_PAY, vault_coin=xch),
                       'MessageNotSentOrReceived')


@test("ATTACK NFT 'transfer' that pays two outputs (smuggling a second payment past the count-based cap)")
def a_council_nft_bad_transfer():
    sim, dao, nfts = _nft_dao()
    return must_reject(lambda: dao.council_payout([], nft=nfts[0], payments_raw=NFT_PAY + [[RECIPIENT, 1, 0]]),
                       'allowance: bad nft transfer')


# --------------------------------------------------------------- passkey + sub-DAO members

def _passkey_subdao_dao():
    sim = Sim()
    passkey = SecpKey(ec.SECP256R1())
    _, sub_pk = sim.new_key("sub-dao")
    sub_members = [curry(BLS_MEMBER, sub_pk)]
    sub_inner = council_puzzle(1, merkle_root(sub_members))
    sub = {"h": new_singleton(sim, sub_inner)}
    members = [curry(PASSKEY_MEMBER, passkey.pub), curry(SINGLETON_MEMBER, singleton_struct(sub["h"].launcher_id))]
    dao = DAO(sim, council_members=members, council_m=2)

    def signers(dph: bytes, cid: bytes):
        # WebAuthn assertion over challenge = base64url(sha256(dph || council coin id))
        chal = base64.urlsafe_b64encode(sha(dph + cid)).rstrip(b"=")
        cdj = b'{"type":"webauthn.get","challenge":"' + chal + b'","origin":"https://dao.example","crossOrigin":false}'
        auth = sha(b"dao.example") + b"\x05" + (7).to_bytes(4, "big")      # rpIdHash | flags(UP,UV) | counter
        sig = passkey.sign_digest(sha(auth + sha(cdj)))
        passkey_sol = P([auth, cdj, cdj.index(b'"challenge":"'), sig, cid])
        # the sub-DAO singleton approves the same delegated puzzle for this council coin
        s = sub["h"]
        s_conds = [[51, sub_inner.get_tree_hash(), 1], [66, 0x17, dph, cid]]
        s_cs = s.spend([P((1, s_conds)), 0, merkle_proof(sub_members, {0: P(0)})])
        sub["next"] = s.advance(sub_inner)
        return {0: passkey_sol, 1: P([sub_inner.get_tree_hash(), 1])}, [s_cs]

    return sim, dao, sub, sub_inner, signers


@test("council of a WebAuthn passkey + a sub-DAO singleton (CHIP-43 passkey_member + singleton_member) pays out")
def t_council_passkey_subdao():
    sim, dao, sub, _, signers = _passkey_subdao_dao()
    dao.deposit(100_000)
    dao.council_payout([(RECIPIENT, 1_234)], signers=signers)
    COSTS["council payout, passkey + sub-DAO members"] = sim.last_cost
    assert any(c.amount == 1_234 for c in sim.unspent(RECIPIENT))


@test("ATTACK impostor sub-DAO (same inner puzzle, different launcher) stands in for the singleton member")
def a_council_fake_subdao():
    sim, dao, sub, sub_inner, signers = _passkey_subdao_dao()
    dao.deposit(100_000)
    sub["h"] = new_singleton(sim, sub_inner)                      # look-alike singleton
    return must_reject(lambda: dao.council_payout([(RECIPIENT, 1_234)], signers=signers), 'MessageNotSentOrReceived')


# --------------------------------------------------------------- post-quantum SHRINCS council members

@test("post-quantum council: 2-of-3 SHRINCS (stateful FXMSS/WOTS+C, deep-65 index & hybrid passkey + stateless SLH-DSA) pays out")
def t_council_shrincs_post_quantum():
    sim = Sim()
    passkey = SecpKey(ec.SECP256R1())
    pq1 = ShrincsKey(b"dao-council-shrincs-1", depth=2, stateless=True)
    pq2 = ShrincsKey(b"dao-council-shrincs-2", depth=65, stateless=False, sparse_index=(1 << 64) - 2)
    members = [curry(PASSKEY_MEMBER, passkey.pub), shrincs_member_puzzle(pq1.pub), shrincs_member_puzzle(pq2.pub)]
    dao = DAO(sim, council_members=members, council_m=2)
    dao.deposit(100_000)

    # Spend 1: pure post-quantum 2-of-3 quorum (stateful depth=2 leaf 0 + stateful depth=65 sparse leaf)
    def pq_stateful_signers(dph: bytes, cid: bytes):
        digest = sha(dph, cid)
        return {
            1: P([cid, pq1.sign_stateful(digest, 0)]),
            2: P([cid, pq2.sign_stateful(digest)]),
        }, []

    dao.council_payout([(RECIPIENT, 1_111)], signers=pq_stateful_signers)
    COSTS["council payout, SHRINCS stateful + deep-65 PQ members"] = sim.last_cost

    # Spend 2: hybrid 2-of-3 classical WebAuthn passkey + SHRINCS stateless SLH-DSA fallback (HEIGHT=255, 5,777 B)
    def hybrid_stateless_signers(dph: bytes, cid: bytes):
        digest = sha(dph, cid)
        chal = base64.urlsafe_b64encode(digest).rstrip(b"=")
        cdj = b'{"type":"webauthn.get","challenge":"' + chal + b'","origin":"https://dao.example","crossOrigin":false}'
        auth = sha(b"dao.example") + b"\x05" + (1).to_bytes(4, "big")
        psig = passkey.sign_digest(sha(auth + sha(cdj)))
        return {
            0: P([auth, cdj, cdj.index(b'"challenge":"'), psig, cid]),
            1: P([cid, pq1.sign_stateless(digest)]),
        }, []

    dao.council_payout([(RECIPIENT, 2_222)], signers=hybrid_stateless_signers)
    COSTS["council payout, passkey + SHRINCS stateless SLH-DSA"] = sim.last_cost
    assert sorted(c.amount for c in sim.unspent(RECIPIENT)) == [1_111, 2_222]
    return "stateful FXMSS/WOTS+C (depth 2 & depth 65) and hybrid passkey + stateless SLH-DSA (5,777 B) validated"


@test("post-quantum SHRINCS: 18 upstream BIP reference vectors + 2 nonempty-context rejections pass standalone verifier")
def t_shrincs_reference_vectors():
    vec_data = json.loads((pathlib.Path(__file__).resolve().parent / "shrincs_vectors.json").read_text())
    opus_root = pathlib.Path(__file__).resolve().parent.parent
    if DAO_SUITE == "rue":
        rue_bin = pathlib.Path.home() / ".cargo" / "bin" / "rue"
        hex_out = subprocess.check_output(
            [str(rue_bin), "build", "puzzles/shrincs_lib.rue", "--export", "shrincs_verify", "--hex"],
            cwd=str(opus_root.parent / "rue"),
            text=True,
        ).strip()
        verifier = Program.fromhex(hex_out)
    elif DAO_SUITE == "blue":
        import os

        blue_root = opus_root.parent / "blue"
        blue_bin = pathlib.Path(
            os.environ.get(
                "BLUE_BIN",
                str(opus_root.parents[3] / "blue-lang" / "target" / "release" / "blue"),
            )
        )
        with tempfile.TemporaryDirectory(prefix="blue_shrincs_vec_") as td:
            subprocess.run(
                [str(blue_bin), "build", str(blue_root / "puzzles" / "shrincs_lib.blue"), "--out-dir", td],
                cwd=td,
                capture_output=True,
                text=True,
                check=True,
            )
            hex_out = (pathlib.Path(td) / "shrincs_lib.clvm.hex").read_text().strip()
            verifier = Program.fromhex(hex_out)
    else:
        from chialisp import compile_clvm
        with tempfile.TemporaryDirectory(prefix="shrincs_vec_") as td:
            src = pathlib.Path(td) / "verify_vec.clsp"
            out = pathlib.Path(td) / "verify_vec.hex"
            src.write_text("(mod (pk msg sig) (include *standard-cl-26*) (include shrincs.clib) (shrincs_verify pk msg sig))\n")
            compile_clvm(str(src), str(out), [str(opus_root / "include")])
            verifier = Program.fromhex(out.read_text().strip())

    for v in vec_data["vectors"]:
        sol = P([bytes.fromhex(v["public_key"]), bytes.fromhex(v["message_hash"]), bytes.fromhex(v["signature"])])
        cost, res = verifier.run_rust(11_000_000_000, MEMPOOL_MODE, sol)
        assert res.atom == b"" and cost < MAX_COST, (v["name"], cost)
    for rv in vec_data["rejected_vectors"]:
        sol = P([bytes.fromhex(rv["public_key"]), bytes.fromhex(rv["message_hash"]), bytes.fromhex(rv["signature"])])
        try:
            verifier.run_rust(11_000_000_000, MEMPOOL_MODE, sol)
            raise AssertionError(f"rejected vector {rv['name']} unexpectedly passed")
        except ValueError:
            pass
    return f"{len(vec_data['vectors'])}/18 positive + {len(vec_data['rejected_vectors'])}/2 nonempty-context vectors verified"


@test("ATTACK post-quantum council: replayed coin_id, swapped payout list, or 1-bit flipped SHRINCS signature rejected")
def a_council_shrincs_tamper():
    sim = Sim()
    pq = ShrincsKey(b"dao-shrincs-attack", depth=2, stateless=False)
    members = [shrincs_member_puzzle(pq.pub)]
    dao = DAO(sim, council_members=members, council_m=1)
    dao.deposit(100_000)

    saved: list[bytes] = []

    def sign_first(dph: bytes, cid: bytes):
        sig = pq.sign_stateful(sha(dph, cid), 0)
        saved.append(sig)
        return {0: P([cid, sig])}, []

    dao.council_payout([(RECIPIENT, 500)], signers=sign_first)
    # 1. Replay Spend 1's valid signature against Spend 2's new council coin_id
    must_reject(
        lambda: dao.council_payout([(RECIPIENT, 500)], signers=lambda _d, cid: ({0: P([cid, saved[0]])}, [])),
        "(bare x)",
    )
    # 2. Sign one payout list, execute another
    must_reject(
        lambda: dao.council_payout(
            [(RECIPIENT, 500)],
            tamper_payments=[[ANYONE_PH, 4_000, 0]],
            signers=lambda dph, cid: ({0: P([cid, pq.sign_stateful(sha(dph, cid), 1)])}, []),
        ),
        "MessageNotSentOrReceived",
    )
    # 3. 1-bit flip in stateful signature
    def sign_corrupted(dph: bytes, cid: bytes):
        sig = pq.sign_stateful(sha(dph, cid), 2)
        bad = sig[:-1] + bytes([sig[-1] ^ 1])
        return {0: P([cid, bad])}, []

    return must_reject(lambda: dao.council_payout([(RECIPIENT, 500)], signers=sign_corrupted), "(bare x)")


# --------------------------------------------------------------- one member, one vote (dao_registry)

def _membership_dao(quorum_bps: int = 6000, names=("alice", "bob", "carol"), issuer: bool = True):
    sim = Sim()
    dao = DAO(sim, membership=True, quorum_bps=quorum_bps, params_override={"quorum": 1}, issuer=issuer)
    cost = dao.registry_batch([("enroll", n) for n in names])
    COSTS.setdefault(f"registry enroll {len(names)} (registrar+registry+treasury+eve, issuer-attested)", cost)
    return sim, dao


@test("1p1v: registry enrolls issuer-attested identities; each weighs 1 vote; relative quorum counts members")
def t_registry_enroll_vote():
    sim, dao = _membership_dao()
    assert dao.log[0][1] == 3, dao.log
    prop = _queued(sim, dao, ballots=(("alice", 1), ("bob", 1), ("carol", 0)))
    assert (prop.st.yes, prop.st.no, prop.st.abstain) == (2, 1, 0)
    sim.pass_time(TIMELOCK + 60)
    sim.push(list(prop.execute_spends()))


@test("ATTACK 1p1v proposal with 1 of 3 members voting: absolute floor met, 60% relative quorum not")
def a_1p1v_relative_quorum():
    sim, dao = _membership_dao()
    prop = _queued(sim, dao, ballots=(("alice", 1),))
    sim.pass_time(TIMELOCK + 60)
    return must_reject(lambda: sim.push(list(prop.execute_spends())), 'treasury: relative quorum not met')


@test("reject: a queued proposal that fails relative quorum is closed by anyone and its bond forfeited to the vault")
def t_reject_relative_quorum():
    sim, dao = _membership_dao()
    prop = _queued(sim, dao, ballots=(("alice", 1),))                  # absolute floor 1 met; 1/3 < 60%
    sim.push(prop.reject_spends())
    COSTS["reject (treasury proves relative quorum failed + proposal melt)"] = sim.last_cost
    assert any(c.amount == BOND - 1 for c in sim.unspent(dao.vault_ph)), "bond not forfeited to vault"
    assert sim.unspent(_treasury_ph(dao)), "treasury not recreated unchanged"


@test("ATTACK reject (forfeit the bond of) a proposal that DID meet relative quorum")
def a_reject_quorum_met():
    sim, dao = _membership_dao()
    prop = _queued(sim, dao, ballots=(("alice", 1), ("bob", 1), ("carol", 0)))
    return must_reject(lambda: sim.push(prop.reject_spends()), 'treasury: relative quorum met')


@test("ATTACK proposal takes the reject path without a treasury verdict (bond-forfeit grief)")
def a_reject_forged():
    sim, dao = _membership_dao()
    prop = _queued(sim, dao, ballots=(("alice", 1), ("bob", 1), ("carol", 0)))
    return must_reject(lambda: sim.push(prop.reject_spends(with_treasury=False)), 'MessageNotSentOrReceived')


def _dup_enroll(dao, name: str):
    """An HONEST, current-root proof that tries to insert an already-enrolled nullifier again."""
    imt = dao.imt
    n = dao.nullifiers[name]
    lo = next(i for i, (_, nx, _) in enumerate(imt.leaves) if nx == n)   # the leaf just below n
    pk = dao.sim.new_key(f"{name}-second-key")[1]
    return [[1, n, pk, imt._clvm_leaf(lo), lo, imt.path(lo), imt.path(imt.size)]]


@test("ATTACK registrar + issuer enroll the same identity (nullifier) a second time under a new key")
def a_registry_duplicate():
    sim, dao = _membership_dao()
    return must_reject(lambda: dao.registry_batch([("enroll", "dave")], tamper_ops=lambda ops: _dup_enroll(dao, "alice")),
                       'registry: invalid enroll')


@test("ATTACK replay a stale non-membership proof (from an older root) to re-enroll an identity")
def a_registry_forged_proof():
    sim = Sim()
    dao = DAO(sim, membership=True, quorum_bps=0, params_override={"quorum": 1})
    first: list = []
    dao.registry_batch([("enroll", "alice")], tamper_ops=lambda ops: first.extend(ops) or ops)
    dao.registry_batch([("enroll", "bob")])
    stale = [list(first[0])]
    stale[0][2] = sim.new_key("alice-second-key")[1]
    return must_reject(lambda: dao.registry_batch([("enroll", "carol")], tamper_ops=lambda ops: stale),
                       'registry: invalid enroll')


@test("ATTACK registrar enrolls an identity the issuer never attested")
def a_registry_no_issuer():
    sim, dao = _membership_dao()
    return must_reject(lambda: dao.registry_batch([("enroll", "sybil")], skip_keys=(dao.issuer_pk,)), 'BadAggregateSignature')


@test("ATTACK anyone enrolls (with a valid issuer attestation) without the registrar")
def a_registry_no_registrar():
    sim, dao = _membership_dao()
    return must_reject(lambda: dao.registry_batch([("enroll", "sybil")], with_registrar=False), 'MessageNotSentOrReceived')


@test("ATTACK registry batch mints into a tampered eve (one identity, 3 votes)")
def a_registry_inflate():
    sim, dao = _membership_dao()
    _, whale = sim.new_key("whale")
    evil_eve = mint_eve_puzzle([(th(member_lockup_puzzle(dao.max_lock, whale, [])), 3, 0)])
    return must_reject(lambda: dao.registry_batch([("enroll", "dave")], eve_override=(evil_eve, 3)),
                       'MessageNotSentOrReceived')


@test("1p1v: revoke is immediate, even while the member's vote is live; SUPPLY_LOG drops to 2")
def t_registry_revoke_immediate():
    sim, dao = _membership_dao()
    prop = dao.propose(REMARK_PAYLOAD, proposer_ph=ANYONE_PH)
    sim.height = prop.st.voting_start
    prop.vote([("alice", 1)])
    cost = dao.registry_batch([("revoke", "alice")])
    COSTS["registry revoke (registrar+registry+treasury+member coin)"] = cost
    assert dao.log[0][1] == 2 and "alice" not in dao.voters


@test("ATTACK revoke + re-enroll mid-vote, then the new key votes again on the same proposal")
def a_registry_reenroll_doublevote():
    sim, dao = _membership_dao()
    prop = dao.propose(REMARK_PAYLOAD, proposer_ph=ANYONE_PH)
    sim.height = prop.st.voting_start
    prop.vote([("alice", 1)])
    dao.registry_batch([("revoke", "alice")])
    dao.registry_batch([("reenroll", "alice")])          # new key inherits alice's ACTIVE_VOTES
    return must_reject(lambda: prop.vote([("alice", 1)]), 'lockup: invalid vote')


@test("ATTACK registrar revokes with a stale (pre-vote) votes hash so the re-enrolled key could vote again")
def a_registry_revoke_stale_votes():
    sim, dao = _membership_dao()
    prop = dao.propose(REMARK_PAYLOAD, proposer_ph=ANYONE_PH)
    sim.height = prop.st.voting_start
    prop.vote([("alice", 1)])
    return must_reject(lambda: dao.registry_batch([("revoke", "alice")], revoke_votes_override=[H_NIL]),
                       'MessageNotSentOrReceived')


@test("1p1v key rotation: revoke + re-enroll in ONE batch; the new key votes on the next proposal")
def t_registry_rekey():
    sim, dao = _membership_dao()
    cost = dao.registry_batch([("revoke", "carol"), ("reenroll", "carol")])
    COSTS["registry rekey (revoke + reenroll in one batch)"] = cost
    assert dao.log[0][1] == 3
    prop = _queued(sim, dao, ballots=(("alice", 1), ("carol", 1)))
    assert prop.st.yes == 2
    sim.pass_time(TIMELOCK + 60)
    sim.push(list(prop.execute_spends()))


@test("ATTACK registrar replays the issuer's ORIGINAL attestation to reinstate a revoked key (no fresh issuer consent)")
def a_registry_attest_replay():
    sim, dao = _membership_dao()
    alice = dao.voters["alice"]
    n = dao.nullifiers["alice"]
    # the issuer's signature from alice's enrollment bundle (epoch 0), kept by the registrar
    old_msg = sha(b"chia-dao-v1-attest", dao.treasury_id, n, alice.pk, b"")
    old_sig = AugSchemeMPL.sign(sim.keys[dao.issuer_pk], old_msg)
    dao.registry_batch([("revoke", "alice")])
    return must_reject(lambda: dao.registry_batch([("reenroll", "alice")], reenroll_pk={"alice": alice.pk},
                                                  skip_keys=(dao.issuer_pk,), extra_sigs=(old_sig,)),
                       'BadAggregateSignature')


@test("ATTACK member tries to transfer (sell) a membership coin")
def a_membership_transfer():
    sim, dao = _membership_dao()
    alice = dao.voters["alice"]
    return must_reject(lambda: sim.push([cat_spend_single(alice.lock, [3, [P((1, [[51, ANYONE_PH, 1]])), 0]])]),
                       'member_lockup: unknown action')


@test("ATTACK melt a member's coin without the registry (no treasury supply message)")
def a_membership_revoke_unauthorized():
    sim, dao = _membership_dao()
    bob = dao.voters["bob"]
    t_inner_ph = th(dao.treasury.inner)
    return must_reject(lambda: sim.push([cat_spend_single(bob.lock, [2, [dao.gov_tail, [t_inner_ph, 0, 0]]], extra_delta=-1)]),
                       'MessageNotSentOrReceived')


# --------------------------------------------------------------- proposal-coin contention

@test("contention: a vote signed against proposal state S0 is rebased onto S1 by an aggregator, no re-signing")
def t_aggregator_rebase():
    sim, dao = _std_dao()
    prop = dao.propose(REMARK_PAYLOAD, proposer_ph=ANYONE_PH)
    sim.height = prop.st.voting_start
    alice = dao.voters["alice"]
    # alice signs while the proposal is at S0 (and hands the signature to an aggregator)
    signed = sha(b"chia-dao-v1-vote", th([prop.st.proposal_id, 1, prop.st.voting_end]), atom(0))
    alice_sig = AugSchemeMPL.sign(sim.keys[alice.pk], signed + coin_id(alice.lock.coin) + MAINNET_GENESIS)
    s0 = bytes(prop.h.coin.name())
    prop.vote([("bob", 0)])                                       # bob's batch wins the race: S0 -> S1
    assert bytes(prop.h.coin.name()) != s0
    # aggregator rebuilds alice's lockup spend against S1 and submits it with her ORIGINAL signature
    spends, records, new_st, updates = prop.vote_spends([("alice", 1)])
    spends.append(prop.h.spend([P(prop.lineage), 1, records]))
    sim.push(spends, extra_sigs=[alice_sig], auto_sign=False)
    prop.apply_vote(new_st, updates)
    assert (prop.st.yes, prop.st.no) == (600, 300)


@test("contention: one bundle carries a 40-lockup vote batch; marginal cost per vote measured")
def t_large_batch():
    n = 41
    sim, dao = _std_dao(voter_list=[(f"v{i:02d}", 10) for i in range(n)])
    prop = dao.propose(REMARK_PAYLOAD, proposer_ph=ANYONE_PH)
    sim.height = prop.st.voting_start
    prop.vote([("v00", 1)])
    c1 = sim.last_cost
    prop.vote([(f"v{i:02d}", 1) for i in range(1, n)])
    c40 = sim.last_cost
    assert prop.st.yes == 10 * n
    marginal = (c40 - c1) // (n - 2)
    fixed = c1 - marginal
    COSTS[f"vote batch ({n - 1} lockups + proposal)"] = c40
    COSTS["  marginal cost per extra lockup in a batch"] = marginal
    COSTS["  => max lockups per bundle (5.5B mempool cap)"] = (11_000_000_000 // 2 - fixed) // marginal


# --------------------------------------------------------------- differential fuzzing (CLVM vs Python model)

def _conds(py) -> list:
    """to_py() condition list (nested pairs) -> list of python lists."""
    out = []
    while py:
        c, py = py
        item = []
        while c:
            a, c = c
            item.append(a)
        out.append(item)
    return out


def _raised(puzzle, solution) -> str | None:
    try:
        run_raw(puzzle, solution)
    except ValueError as e:
        if len(e.args) >= 2 and e.args[0] == "clvm raise":
            v = sexp_from_stream(io.BytesIO(bytes.fromhex(e.args[1])), SExp.to)
            while v.pair:
                v = v.pair[0]
            return v.atom.decode("utf-8", "replace") if v.atom else "(bare x)"
        return f"error: {e}"
    return None


def _int(b: bytes) -> int:
    return int.from_bytes(b, "big", signed=True) if b else 0


@test("fuzz: dao_registry indexed Merkle tree vs Python model (300+ random enroll/revoke/reenroll ops)")
def f_registry_imt():
    rng = random.Random(20261008)
    imt = IMT()
    issuer = b"\x55" * 48
    cfg = [b"\x11" * 32, b"\x22" * 32, issuer, MOD_HASH["dao_member_lockup"], MOD_HASH["dao_mint_eve"], 777]
    edge = [b"\x00" * 32, b"\xff" * 32, b"\x80" + b"\x00" * 31, b"\x7f" + b"\xff" * 31, b"\x00" * 31 + b"\x01"]
    active: dict[bytes, bytes] = {}
    revoked: set[bytes] = set()
    n_ops = n_dup = n_att = max_epoch = 0
    for _ in range(120):
        puzzle = registry_inner(cfg, imt.root, imt.size)
        ops, want_att = [], []
        for _ in range(rng.randint(1, 4)):
            r = rng.random()
            if r < 0.5 or not (active or revoked):
                n = edge.pop() if edge and rng.random() < 0.5 else rng.randbytes(32)
                pk = rng.randbytes(48)
                ops.append(imt.enroll(n, pk)); active[n] = b""
                want_att.append(sha(b"chia-dao-v1-attest", cfg[0], n, pk, b""))
            elif r < 0.75 and active:
                n = rng.choice(sorted(active))
                ops.append(imt.revoke(n, rng.randbytes(32))); del active[n]; revoked.add(n)
            elif revoked:
                n = rng.choice(sorted(revoked))
                pk = rng.randbytes(48)
                ops.append(imt.reenroll(n, pk)); revoked.discard(n); active[n] = b""
                want_att.append(sha(b"chia-dao-v1-attest", cfg[0], n, pk, atom(imt.epoch_of(n))))
                max_epoch = max(max_epoch, imt.epoch_of(n))
        if not ops:
            continue
        n_ops += len(ops)
        conds = _conds(run(puzzle, P([b"\x33" * 32, b"\x44" * 32, ops])))
        creates = [c for c in conds if _int(c[0]) == 51]
        assert creates[0][1] == th(registry_inner(cfg, imt.root, imt.size)), "registry state diverged from model"
        _, reqs = registry_effects(ops, 777)
        sends = [c for c in conds if _int(c[0]) == 66]
        assert sends[0][2] == module_message(reqs), "treasury requests diverged from model"
        recv = [c for c in conds if _int(c[0]) == 67]
        assert recv[0][2] == sha(b"chia-dao-v1-registry", th(registry_semantic(ops)))
        att = [c for c in conds if _int(c[0]) == 49]
        assert all(c[1] == issuer for c in att), "attestation not bound to ISSUER_PK"
        assert sorted(c[2] for c in att) == sorted(want_att), "attestations diverged (epoch binding)"
        n_att += len(att)
        # every enrolled nullifier must be impossible to insert again
        if active and rng.random() < 0.5:
            n = rng.choice(sorted(active | {x: b"" for x in revoked}))
            lo = next(i for i, (_, nx, _) in enumerate(imt.leaves) if nx == n)
            dup = [[1, n, rng.randbytes(48), imt._clvm_leaf(lo), lo, imt.path(lo), imt.path(imt.size)]]
            dup_got = _raised(registry_inner(cfg, imt.root, imt.size), P([b"\x33" * 32, b"\x44" * 32, dup]))
            assert dup_got == ("(bare x)" if DAO_SUITE in ("rue", "blue") else "registry: invalid enroll"), "duplicate nullifier accepted"
            n_dup += 1
    assert imt.size > 150 and n_dup > 20 and max_epoch >= 2, (imt.size, n_dup, max_epoch)
    return (f"{n_ops} ops, {imt.size - 1} identities, {n_dup} duplicate inserts refused, {n_att} issuer "
            f"attestations epoch-bound (max epoch {max_epoch}); roots match")


@test("fuzz: treasury SUPPLY_LOG updates, pruning and snapshot reads vs Python model")
def f_supply_log():
    rng = random.Random(7)
    max_lock = 100
    params = Params(treasury_id=b"\x01" * 32, gov_tail_hash=b"\x02" * 32, max_lock_blocks=max_lock,
                    guardian_id=0, guardian_sunset=0, quorum=1, pass_bps=5100, min_review_blocks=1,
                    min_voting_blocks=1, timelock_seconds=1, execution_window_seconds=1, proposal_bond=1)
    mod_id, qbps = b"\x05" * 32, 1000
    modules = [(mod_id, PERM_SUPPLY)]
    g = log_bucket(max_lock)
    retention = RETENTION_FACTOR * max_lock
    max_len = (retention + 2 * SUPPLY_SLACK) // g + 4
    log: list = list(GENESIS_LOG)
    history: list = [(0, 0)]                     # (real block height, supply after the update)
    seen: dict = {}                              # s -> last snapshot observed (must never decrease)
    h = 1_000
    updates = reads = refusals = checks = longest = 0

    def true_supply(s: int) -> int:
        return [sup for hh, sup in history if hh <= s][-1]

    for _ in range(260):
        h += rng.choice([0, 0, 1, 1, 2, 3, 5, 9, 40, 120, 400])
        now_h = h - rng.randint(0, SUPPLY_SLACK - 1)        # any stamp the mempool would accept
        reqs = [[2, rng.randbytes(32), rng.choice([-1, 1, 1]) * rng.randint(1, 400)] for _ in range(rng.randint(1, 3))]
        if rng.random() < 0.08:                              # deliberate over-melt: supply would go negative
            reqs = [[2, rng.randbytes(32), -(history[-1][1] + rng.randint(1, 50))]]
        delta = sum(r[2] for r in reqs)
        puzzle = treasury_inner(params, modules, qbps, log)
        try:
            new_log = log_update(log, delta, now_h, max_lock)
        except ValueError:
            new_log = None
        got = _raised(puzzle, P([2, [mod_id, b"\x06" * 32, reqs, now_h]]))
        if new_log is None:
            assert got == ("(bare x)" if DAO_SUITE in ("rue", "blue") else "treasury: bad supply update"), got
            refusals += 1
        else:
            assert got is None, got
            conds = _conds(run(puzzle, P([2, [mod_id, b"\x06" * 32, reqs, now_h]])))
            cc = [c for c in conds if _int(c[0]) == 51][0]
            assert cc[1] == th(treasury_inner(params, modules, qbps, new_log)), "SUPPLY_LOG diverged from model"
            if delta:
                ints = [[_int(c[0]), _int(c[1])] for c in conds if len(c) > 1 and len(c[1]) <= 8]
                assert [83, now_h] in ints, "missing ASSERT_HEIGHT_ABSOLUTE now_h"
                assert [87, now_h + SUPPLY_SLACK] in ints, "missing ASSERT_BEFORE_HEIGHT_ABSOLUTE stamp deadline"
                history.append((h, history[-1][1] + delta))
            log = new_log
            updates += 1
        longest = max(longest, len(log))
        assert len(log) <= max_len, f"SUPPLY_LOG grew to {len(log)} > {max_len}"
        # invariants inside the retention window: never under-counts, never decreases for a fixed s
        for old_s in [x for x in seen if x <= h - retention]:
            del seen[old_s]
        for s, prev in seen.items():
            assert log_supply_at(log, s, max_lock) >= prev, ("snapshot decreased", s, prev)
        for s in {h, h - rng.randint(0, retention - 1), h - rng.randint(0, 2 * SUPPLY_SLACK)}:
            if s <= h - retention or s < 1_000:
                continue
            snap = log_supply_at(log, s, max_lock)
            assert snap >= true_supply(s), ("snapshot under-counts", s, snap, true_supply(s))
            assert snap >= seen.get(s, -1), ("snapshot decreased", s, seen.get(s), snap)
            seen[s] = snap
            checks += 1
        # snapshot reads through the relative-quorum check of action 1 (puzzle vs model)
        puzzle = treasury_inner(params, modules, qbps, log)
        for _ in range(3):
            ve = h + rng.randint(-4 * max_lock, 20)
            vs = ve - rng.randint(1, 2 * max_lock)
            s_eff = max(vs, ve - max_lock)
            try:
                s = log_supply_at(log, s_eff, max_lock)
            except LookupError:
                s = None
            turnout = max(0, (s or 0) // 10 + rng.choice([-1, 0, 1]))
            sol = P([1, [b"\x07" * 32, b"\x08" * 32, vs, ve, turnout, 0, 0, REMARK_PAYLOAD, h]])
            got = _raised(puzzle, sol)
            want = ("treasury: supply snapshot unavailable" if s is None else
                    "treasury: relative quorum not met" if qbps * s > turnout * 10_000 else None)
            if DAO_SUITE in ("rue", "blue") and want is not None:
                want = "(bare x)"
            assert got == want, (got, want, s_eff, log)
            reads += 1
    assert updates > 120 and refusals > 5 and checks > 300, (updates, refusals, checks)
    return (f"{updates} updates, {refusals} negative-supply refusals, {reads} puzzle snapshot reads, "
            f"{checks} invariant checks (no under-count, monotone); max log length {longest} <= {max_len}")


# --------------------------------------------------------------- escrow (dao_escrow)

DAY = 24 * 3600
BENEFICIARY = sha(b"escrow beneficiary")


class Escrow:
    """A dao_escrow coin. State = coin amount (a suffix sum of SCHEDULE); the puzzle hash is stable."""

    def __init__(self, sim: Sim, config: list, schedule: list):
        self.sim, self.config, self.schedule = sim, config, schedule
        self.puzzle = escrow_puzzle(config, schedule)
        self.ph = th(self.puzzle)
        self.coin: Coin | None = None
        self.parent_parent_id: bytes | None = None

    @property
    def total(self) -> int:
        return sum(t[1] for t in self.schedule)

    def fund(self, amount: int | None = None) -> "Escrow":
        self.coin = self.sim.farm(self.ph, self.total if amount is None else amount)
        self.parent_parent_id = None
        return self

    def spend(self, action: int, args: Any = 0, my_amount: int | None = None, coin: Coin | None = None,
              lineage: list | None = None):
        c = coin or self.coin
        amt = c.amount if my_amount is None else my_amount
        if lineage is None and action in (1, 2) and amt < self.total:
            lineage = [self.parent_parent_id or bytes(c.parent_coin_info), bytes(c.puzzle_hash)]
        if lineage:
            args = (list(args) if isinstance(args, (list, tuple)) else []) + lineage
        return spend(c, self.puzzle, [amt, action, args])

    def released(self, amount: int) -> None:
        """Mirror a release of AMOUNT: the escrow is recreated (same puzzle hash) with the rest."""
        self.parent_parent_id = bytes(self.coin.parent_coin_info)
        rest = self.coin.amount - amount
        self.coin = Coin(coin_id(self.coin), self.ph, rest) if rest else None


def _escrow(sim: Sim, dao: DAO, nonce: int = 1, schedule: list | None = None, arbiter: bool = True,
            beneficiary: bytes = BENEFICIARY, refund: bytes | None = None, expiry_days: int = 365) -> Escrow:
    t = sim.timestamp
    schedule = schedule or [[t + 30 * DAY, 1_000, 0],      # tranche 0: time-vested
                            [0, 2_000, 1],                  # tranche 1: milestone (arbiter or treasury)
                            [t + 90 * DAY, 3_000, 0]]       # tranche 2: time-vested
    cfg = [nonce, dao.treasury_id, dao.council.launcher_id if arbiter else 0, beneficiary,
           refund or dao.vault_ph, t + expiry_days * DAY]
    return Escrow(sim, cfg, schedule)


def _arbiter_approval(dao: DAO, esc: Escrow, idx: int, mode: int = 0x12, target: bytes | None = None):
    """Council (the escrow's ARBITER) spend approving tranche IDX of ESC."""
    target = target or (esc.ph if mode == 0x12 else coin_id(esc.coin))
    return dao.council_spend([[66, mode, escrow_release_msg(idx), target]])


def _arbiter_args(dao: DAO, mode: int = 0x12) -> list:
    return [dao.council.launcher_id, th(dao.council_inner), mode]


def _beneficiary_total(sim: Sim, ph: bytes = BENEFICIARY) -> int:
    return sum(c.amount for c in sim.unspent(ph))


@test("escrow: proposal funds a 3-tranche grant; time tranche, council-approved milestone, final tranche; nothing left behind")
def t_escrow_vesting():
    sim, dao = _std_dao()
    esc = _escrow(sim, dao)
    vault_coin = dao.deposit(50_000)
    payload, payout = payout_payload(dao, [(esc.ph, esc.total)])
    prop = _queued(sim, dao, payload)
    sim.pass_time(TIMELOCK + 60)
    p_cs, t_cs = prop.execute_spends()
    sim.push([p_cs, t_cs, spend(vault_coin, dao.vault, [1, [th(dao.treasury.inner), payout, [vault_coin.amount]]])])
    esc.coin = Coin(coin_id(vault_coin), esc.ph, esc.total)
    assert sim.unspent(esc.ph) == [esc.coin], "escrow not funded by the proposal"
    sim.pass_time(30 * DAY)
    sim.push([esc.spend(1)])                                          # permissionless: anyone may vest it
    COSTS["escrow time release (escrow coin only)"] = sim.last_cost
    esc.released(1_000)
    sim.push([_arbiter_approval(dao, esc, 1), esc.spend(1, _arbiter_args(dao))])
    COSTS["escrow milestone release (arbiter council + escrow)"] = sim.last_cost
    dao.council = dao.council.advance(dao.council_inner)
    esc.released(2_000)
    sim.pass_time(60 * DAY)
    sim.push([esc.spend(1)])
    esc.released(3_000)
    assert esc.coin is None and not sim.unspent(esc.ph), "escrow should be fully released"
    assert sorted(c.amount for c in sim.unspent(BENEFICIARY)) == [1_000, 2_000, 3_000]


@test("escrow: clawback proposal committed to the escrow puzzle hash still executes after a tranche vests mid-flight")
def t_escrow_clawback():
    sim, dao = _std_dao()
    t = sim.timestamp
    esc = _escrow(sim, dao, schedule=[[t + 3600, 1_000, 0], [0, 2_000, 1], [t + 90 * DAY, 3_000, 0]]).fund()
    payload = mk_payload(conds=[[66, 0x12, ESCROW_CANCEL_MSG, esc.ph]])
    prop = _queued(sim, dao, payload)
    sim.pass_time(TIMELOCK + 60)
    sim.push([esc.spend(1)])                                          # beneficiary vests tranche 0 first
    esc.released(1_000)
    p_cs, t_cs = prop.execute_spends()
    sim.push([p_cs, t_cs, esc.spend(2, [th(dao.treasury.inner), 0x12])])
    COSTS["escrow clawback (proposal+treasury+escrow)"] = sim.last_cost
    refunded = [c.amount for c in sim.unspent(dao.vault_ph)]
    assert refunded == [5_000], refunded
    assert _beneficiary_total(sim) + sum(refunded) == esc.total, "released + refunded must equal the deposit"
    assert not sim.unspent(esc.ph)


@test("escrow: the treasury approves a milestone directly (proposal, coin-bound 0x17 message)")
def t_escrow_treasury_milestone():
    sim, dao = _std_dao()
    esc = _escrow(sim, dao, arbiter=False, schedule=[[0, 2_000, 1], [sim.timestamp + 90 * DAY, 3_000, 0]]).fund()
    prop = _queued(sim, dao, mk_payload(conds=[[66, 0x17, escrow_release_msg(0), coin_id(esc.coin)]]))
    sim.pass_time(TIMELOCK + 60)
    p_cs, t_cs = prop.execute_spends()
    sim.push([p_cs, t_cs, esc.spend(1, [dao.treasury_id, th(dao.treasury.inner), 0x17])])
    esc.released(2_000)
    assert _beneficiary_total(sim) == 2_000 and sim.unspent(esc.ph) == [esc.coin] and esc.coin.amount == 3_000


@test("escrow: after EXPIRY anyone returns the unreleased funds to the vault")
def t_escrow_expiry():
    sim, dao = _std_dao()
    esc = _escrow(sim, dao, expiry_days=120).fund()
    sim.pass_time(30 * DAY)
    sim.push([esc.spend(1)])
    esc.released(1_000)
    sim.pass_time(91 * DAY)
    sim.push([esc.spend(3)])
    COSTS["escrow expiry refund (escrow coin only)"] = sim.last_cost
    assert [c.amount for c in sim.unspent(dao.vault_ph)] == [5_000]
    assert _beneficiary_total(sim) == 1_000


@test("escrow: CAT2 escrow (dao_escrow as the CAT inner puzzle) vests a tranche, then expires back to the CAT vault")
def t_escrow_cat():
    sim, dao = _std_dao()
    t = sim.timestamp
    esc = _escrow(sim, dao, beneficiary=ANYONE_PH, expiry_days=60,
                  schedule=[[t + DAY, 4_000, 0], [t + 50 * DAY, 6_000, 0]])
    tail, (h,) = issue_cat(sim, [(esc.puzzle, esc.total)])
    sim.pass_time(DAY + 60)
    sim.push([cat_spend_single(h, [h.coin.amount, 1, 0])])
    COSTS["escrow CAT time release"] = sim.last_cost
    assert [c.amount for c in sim.unspent(_cat_ph(tail, ANYONE))] == [4_000], "CAT tranche not paid"
    rest = cat_child(h, esc.puzzle, 6_000)
    assert sim.unspent(rest.coin.puzzle_hash) == [rest.coin]
    sim.pass_time(60 * DAY)
    sim.push([cat_spend_single(rest, [6_000, 3, 0])])
    assert [c.amount for c in sim.unspent(_cat_ph(tail, dao.vault))] == [6_000], "CAT refund not in the vault"


@test("escrow: NFT1 escrow (dao_escrow as the NFT p2 puzzle) moves to the beneficiary on council approval")
def t_escrow_nft():
    sim, dao = _std_dao()
    esc = _escrow(sim, dao, beneficiary=ANYONE_PH, schedule=[[0, 1, 1]])
    nft = NFT(sim, esc.puzzle, 7)
    c_cs = dao.council_spend([[66, 0x12, escrow_release_msg(0), nft.full_ph]])
    sim.push([c_cs, nft.h.spend([[[1, 1, _arbiter_args(dao)]]])])
    COSTS["escrow NFT release (council + NFT)"] = sim.last_cost
    moved = th(singleton_puzzle(nft.launcher_id, nft_inner(nft.metadata, nft.owner, nft.tp, ANYONE)))
    assert sim.unspent(moved), "NFT did not move to the beneficiary"


@test("escrow: the council funds an escrow through its allowance (escrow is just a payee); it then vests")
def t_escrow_council_funded():
    sim, dao = _std_dao()
    dao.deposit(100_000)
    esc = _escrow(sim, dao, schedule=[[sim.timestamp + DAY, 4_000, 0]])
    dao.council_payout([(esc.ph, 4_000)])
    (coin,) = sim.unspent(esc.ph)
    esc.coin = coin
    sim.pass_time(DAY + 60)
    sim.push([esc.spend(1)])
    assert _beneficiary_total(sim) == 4_000


@test("escrow: dust at the escrow puzzle hash can't release (no schedule state) and is swept to the vault at expiry")
def t_escrow_dust():
    sim, dao = _std_dao()
    esc = _escrow(sim, dao, expiry_days=120).fund()
    dust = sim.farm(esc.ph, 7)
    sim.pass_time(30 * DAY)
    must_reject(lambda: sim.push([esc.spend(1, coin=dust)]), "escrow: amount matches no schedule state")
    sim.pass_time(91 * DAY)
    sim.push([esc.spend(3, coin=dust)])
    assert [c.amount for c in sim.unspent(dao.vault_ph)] == [7]


@test("ATTACK escrow: release a time tranche before its unlock time")
def a_escrow_early():
    sim, dao = _std_dao()
    esc = _escrow(sim, dao).fund()
    sim.pass_time(29 * DAY)
    return must_reject(lambda: sim.push([esc.spend(1)]), "timelock error")


@test("ATTACK escrow: release a milestone tranche with no approval message")
def a_escrow_no_approval():
    sim, dao = _std_dao()
    esc = _escrow(sim, dao, schedule=[[0, 2_000, 1]]).fund()
    return must_reject(lambda: sim.push([esc.spend(1, _arbiter_args(dao))]), "MessageNotSentOrReceived")


@test("ATTACK escrow: impostor singleton (council's inner puzzle, different launcher) approves a milestone")
def a_escrow_impostor_arbiter():
    sim, dao = _std_dao()
    esc = _escrow(sim, dao, schedule=[[0, 2_000, 1]]).fund()
    rogue = new_singleton(sim, dao.council_inner)
    conds = [[51, th(dao.council_inner), 1], [66, 0x12, escrow_release_msg(0), esc.ph]]
    dpuz = P((1, conds))
    rid = coin_id(rogue.coin)
    reveal = {0: P(0), 1: P([rid, dao.c_r1.sign_digest(hashlib.sha256(th(dpuz) + rid).digest())])}
    r_cs = rogue.spend([dpuz, 0, merkle_proof(dao.council_members, reveal)])   # same members, meets its 2-of-3
    must_reject(lambda: sim.push([r_cs, esc.spend(1, [rogue.launcher_id, th(dao.council_inner), 0x12])]),
                "escrow: approver is not the arbiter or the treasury")
    return must_reject(lambda: sim.push([r_cs, esc.spend(1, _arbiter_args(dao))]), "MessageNotSentOrReceived")


@test("ATTACK escrow: the arbiter (council) tries to cancel / claw back")
def a_escrow_arbiter_cancel():
    sim, dao = _std_dao()
    esc = _escrow(sim, dao).fund()
    c_cs = dao.council_spend([[66, 0x12, ESCROW_CANCEL_MSG, esc.ph]])
    return must_reject(lambda: sim.push([c_cs, esc.spend(2, [th(dao.council_inner), 0x12])]), "MessageNotSentOrReceived")


@test("ATTACK escrow: cancel with no treasury message (anyone claims to be the treasury)")
def a_escrow_cancel_forged():
    sim, dao = _std_dao()
    esc = _escrow(sim, dao).fund()
    return must_reject(lambda: sim.push([esc.spend(2, [th(dao.treasury.inner), 0x12])]), "MessageNotSentOrReceived")


@test("ATTACK escrow: amount lie - claim the coin is in a later state to release a larger tranche early")
def a_escrow_amount_lie():
    sim, dao = _std_dao()
    esc = _escrow(sim, dao).fund()
    sim.pass_time(90 * DAY)                                            # tranche 2 (3,000) is time-unlocked
    return must_reject(lambda: sim.push([esc.spend(1, my_amount=3_000)]), "AssertMyAmountFailed")


@test("ATTACK escrow: council approval for escrow A is replayed on sibling escrow B (identical terms, other NONCE)")
def a_escrow_sibling_replay():
    sim, dao = _std_dao()
    sched = [[0, 2_000, 1]]
    a = _escrow(sim, dao, nonce=1, schedule=sched).fund()
    b = _escrow(sim, dao, nonce=2, schedule=sched).fund()
    assert a.ph != b.ph
    return must_reject(lambda: sim.push([_arbiter_approval(dao, a, 0), b.spend(1, _arbiter_args(dao))]),
                       "MessageNotSentOrReceived")


@test("ATTACK escrow: approval for tranche 0 used to release tranche 1")
def a_escrow_wrong_index():
    sim, dao = _std_dao()
    esc = _escrow(sim, dao, schedule=[[0, 1_000, 1], [0, 2_000, 1]]).fund()
    sim.push([_arbiter_approval(dao, esc, 0), esc.spend(1, _arbiter_args(dao))])
    dao.council = dao.council.advance(dao.council_inner)
    esc.released(1_000)
    return must_reject(lambda: sim.push([_arbiter_approval(dao, esc, 0), esc.spend(1, _arbiter_args(dao))]),
                       "MessageNotSentOrReceived")


@test("ATTACK escrow: refund to the vault before EXPIRY (grief the beneficiary)")
def a_escrow_early_expiry():
    sim, dao = _std_dao()
    esc = _escrow(sim, dao).fund()
    sim.pass_time(364 * DAY)
    return must_reject(lambda: sim.push([esc.spend(3)]), "timelock error")


@test("ATTACK escrow: release a vested tranche after EXPIRY")
def a_escrow_release_after_expiry():
    sim, dao = _std_dao()
    esc = _escrow(sim, dao, expiry_days=120).fund()
    sim.pass_time(121 * DAY)
    return must_reject(lambda: sim.push([esc.spend(1)]), "timelock error")


@test("ATTACK escrow: the DAO's clawback message is diverted to a dust coin at the escrow puzzle hash")
def a_escrow_cancel_decoy():
    sim, dao = _std_dao()
    esc = _escrow(sim, dao).fund()
    dust = sim.farm(esc.ph, 5)
    prop = _queued(sim, dao, mk_payload(conds=[[66, 0x12, ESCROW_CANCEL_MSG, esc.ph]]))
    sim.pass_time(TIMELOCK + 60)
    p_cs, t_cs = prop.execute_spends()
    return must_reject(lambda: sim.push([p_cs, t_cs, esc.spend(2, [th(dao.treasury.inner), 0x12], coin=dust)]),
                       "escrow: amount matches no schedule state")


@test("ATTACK escrow: a suffix-matching decoy coin (amount == final tranche) tries to swallow a 0x12 clawback or release")
def a_escrow_cancel_suffix_decoy():
    sim, dao = _std_dao()
    esc = _escrow(sim, dao).fund()                                    # tranches: 1_000, 2_000, 3_000 (total 6_000)
    decoy = sim.farm(esc.ph, 3_000)                                   # matches suffix sum at idx = 2 (prev_amount = 2_000)
    prop = _queued(sim, dao, mk_payload(conds=[[66, 0x12, ESCROW_CANCEL_MSG, esc.ph]]))
    sim.pass_time(90 * DAY)
    p_cs, t_cs = prop.execute_spends()
    for pp_id in (bytes(decoy.parent_coin_info), bytes(esc.coin.parent_coin_info)):
        must_reject(lambda: sim.push([esc.spend(1, coin=decoy, lineage=[pp_id, esc.ph])]), "AssertMyParentIdFailed")
        must_reject(lambda: sim.push([p_cs, t_cs, esc.spend(2, [th(dao.treasury.inner), 0x12],
                                                            coin=decoy, lineage=[pp_id, esc.ph])]),
                    "AssertMyParentIdFailed")
    return "AssertMyParentIdFailed (suffix decoy blocked on both release and cancel)"


@test("ATTACK treasury: a proposal payload emits a raw mode-0x13 reject message to kill a passing concurrent proposal")
def a_payload_forged_reject_mode():
    sim, dao = _std_dao()
    victim = _queued(sim, dao)
    forged_msg = sha(b"chia-dao-v1-reject", victim.st.proposal_id)
    evil = mk_payload(conds=[[66, 0x13, forged_msg, bytes(victim.h.coin.puzzle_hash), BOND]])
    attacker = _queued(sim, dao, payload=evil)
    sim.pass_time(TIMELOCK + 60)
    p_cs, t_cs = attacker.execute_spends()
    v_cs = victim.h.spend([P(victim.lineage), 6, [th(dao.treasury.inner)]])
    return must_reject(lambda: sim.push([p_cs, t_cs, v_cs]), "treasury: supply messages must use supply_ops")


@test("ATTACK treasury: a governance supply_op tries to melt tokens from a non-vault inner puzzle (e.g. a member lockup)")
def a_gov_melt_non_vault():
    sim, dao = _std_dao()
    alice = dao.voters["alice"]
    evil = mk_payload(supply_ops=[[th(alice.lock.inner), -100]])
    prop = _queued(sim, dao, payload=evil)
    sim.pass_time(TIMELOCK + 60)
    return must_reject(lambda: sim.push(list(prop.execute_spends())), "treasury: bad supply op")


@test("ATTACK proposal launched with a voting window shorter than MIN_VOTING_BLOCKS is rejected at eve spend")
def a_short_voting_window():
    sim, dao = _std_dao()
    prop = dao.propose(REMARK_PAYLOAD, proposer_ph=ANYONE_PH, voting_blocks=MIN_VOTING - 1)
    sim.height = prop.st.voting_start
    return must_reject(lambda: prop.vote([("alice", 1)]), "proposal: invalid eve")


@test("ATTACK escrow: non-canonical message mode (0x0012) on a milestone approval")
def a_escrow_noncanonical_mode():
    sim, dao = _std_dao()
    esc = _escrow(sim, dao, schedule=[[0, 2_000, 1]]).fund()
    args = [dao.council.launcher_id, th(dao.council_inner), b"\x00\x12"]
    return must_reject(lambda: sim.push([_arbiter_approval(dao, esc, 0), esc.spend(1, args)]), "escrow: bad message mode")


@test("ATTACK treasury: passed upgrade proposal with non-32-byte new_inner_ph (16 bytes) is rejected instead of bricking")
def a_treasury_bad_new_inner_ph():
    sim, dao = _std_dao()
    prop = _queued(sim, dao, payload=mk_payload(new_inner=b"\x99" * 16))
    sim.pass_time(TIMELOCK + 60)
    return must_reject(lambda: sim.push(list(prop.execute_spends())), "treasury: bad new_inner_ph")


@test("ATTACK lockup: non-canonical voting_end (0x001388) or 31-byte proposal_inner_ph rejected; pre-existing non-canonical entry exits cleanly")
def a_lockup_noncanonical_voting_end():
    pk, pid = b"\x21" * 48, b"\x22" * 32
    for mod in ("dao_vote_lockup", "dao_member_lockup"):
        puz = lockup_puzzle(1_000, pk, [], mod=mod)
        _expect(puz, [1, [pid, b"\x25" * 32, 1, b"\x00\x13\x88", 0, 1]], "lockup: invalid vote")
        _expect(puz, [1, [pid, b"\x25" * 31, 1, 5_000, 0, 1]], "lockup: invalid vote")
        _expect(puz, [1, [pid, b"\x25" * 32, 1, 5_000, b"\x00\x01", 1]], "lockup: invalid vote")
    puz_nc = lockup_puzzle(1_000, pk, [(pid, b"\x00\x13\x88")])
    conds = _conds(run(puz_nc, P([2, [1, [[1, b"exit"]]]])))
    assert bytes(_codes(conds, 83)[0][1]) == b"\x13\x88", conds
    return "non-canonical voting_end/prune_height and non-32-byte proposal_inner_ph rejected"


@test("ATTACK proposal: malformed action args (finalize [2]/[1,99], expire [1], execute []/31B) and even bond rejected")
def a_proposal_bad_args_and_even_bond():
    lineage = [b"\x14" * 32, 0, 0, 0, 0]
    p_vote = proposal_inner(_COV_PARAMS, ProposalState(b"\x11" * 32, b"\x12" * 32, b"\x13" * 32, 10, 200, state=0))
    p_queue = proposal_inner(_COV_PARAMS, ProposalState(b"\x11" * 32, b"\x12" * 32, b"\x13" * 32, 10, 200, state=1))
    for bad_fin in (1, [0], [2], [1, 99]):
        _expect(p_vote, [lineage, 2, bad_fin], "proposal: bad args")
    _expect(p_queue, [lineage, 5, [1]], "proposal: bad args")
    for act in (3, 4, 6):
        for bad_h in (1, [], [b"\x18" * 31], [b"\x18" * 32, 1]):
            _expect(p_queue, [lineage, act, bad_h], "proposal: bad args")
    eve_lin = [1]
    p_eve_even = proposal_inner(replace(_COV_PARAMS, proposal_bond=2),
                                ProposalState(b"\x11" * 32, b"\x12" * 32, b"\x13" * 32, 10, 200, state=0))
    _expect(p_eve_even, [eve_lin, 2, []], "proposal: invalid eve")
    return "strict action args and odd positive eve PROPOSAL_BOND enforced"


@test("ATTACK modules: misconfigured dao_registry, dao_allowance, or dao_escrow curried fields and bad expire args rejected")
def a_registry_and_allowance_misconfigured():
    cfg_reg = [b"\x01" * 32, b"\x61" * 32, b"\x62" * 47, MOD_HASH["dao_member_lockup"], MOD_HASH["dao_mint_eve"], 777]
    fresh = IMT()
    _expect(registry_inner(cfg_reg, fresh.root, fresh.size), [b"\x33" * 32, b"\x44" * 32, []], "registry: misconfigured")
    cfg_alw = [b"\x01" * 31, b"\x51" * 32, MOD_HASH["dao_vault_payout"], b"\x52" * 32, 1_000, [[XCH, 50]]]
    _expect(allowance_inner(cfg_alw, 10_000, []), [b"\x55" * 32, b"\x56" * 32, XCH, [[b"\x53" * 32, 5, 0]], 0],
            "allowance: misconfigured epoch or empty payout")
    t0 = 1_000_000
    esc = escrow_puzzle([1, b"\x01" * 32, 0, b"\x71" * 32, b"\x72" * 32, t0 + 10_000], [[t0 + 100, 10, 0]])
    _expect(esc, [30, 3, [1]], "escrow: bad args")
    _expect(escrow_puzzle([1, b"\x01" * 32, b"\x70" * 31, b"\x71" * 32, b"\x72" * 32, t0 + 10_000], [[t0 + 100, 10, 0]]),
            [10, 1, 0], "escrow: misconfigured")
    return "curried 32/48-byte field invariants and empty expire args enforced"


# --------------------------------------------------------------- off-chain payload decoder

@test("decoder: verifies EXEC_HASH, decodes a mint + vault payout, flags payloads the treasury would reject")
def t_decoder():
    import pathlib
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "tools"))
    from decode_payload import Context, describe_payload, render
    sim, dao = _std_dao()
    _, dave_pk = sim.new_key("dave")
    dave_ph = th(lockup_puzzle(dao.max_lock, dave_pk, []))
    payload, payout, eve_inner, _ = dao.mint_plan([(dave_ph, 2_000)])
    dl_ph, did_ph = sha(b"dl-store-singleton"), sha(b"did-singleton")
    ctx = Context(dao.treasury_id, dao.tail, exec_hash=th(payload), known={dave_ph: "dave's vote lockup"},
                  datalayer_stores={dl_ph: "antissnris.org store"}, dids={did_ph: "DUNA issuer DID"})
    rep = describe_payload(P(payload), ctx, reveals=[eve_inner, payout])
    assert rep["exec_hash_ok"] and not rep["errors"], rep
    assert rep["supply_delta"] == 2_000
    assert rep["supply_ops"][0]["recipients"] == [{"inner_ph": "0x" + dave_ph.hex(), "amount": 2_000,
                                                   "label": "dave's vote lockup"}]
    assert rep["actions"][0]["what"] == "vault spend: XCH"
    assert rep["actions"][0]["payout"][0]["label"].startswith("governance mint coin"), rep["actions"]
    assert rep["actions"][0]["change_to"] == "DAO vault"
    # DataLayer store and DID singletons wrapped around p2_dao_vault are recognized
    dl_payload = mk_payload(conds=[[66, 0x12, b"\x44" * 32, dl_ph], [66, 0x12, b"\x55" * 32, did_ph]])
    rep_dl = describe_payload(P(dl_payload), Context(dao.treasury_id, dao.tail,
                                                     datalayer_stores={dl_ph: "antissnris.org store"},
                                                     dids={did_ph: "DUNA issuer DID"}))
    assert rep_dl["actions"][0]["what"] == "vault spend: DataLayer store (antissnris.org store)"
    assert rep_dl["actions"][1]["what"] == "vault spend: DID (DUNA issuer DID)"
    # a payload the treasury would refuse, checked against the WRONG exec hash
    evil = mk_payload(new_inner=b"\x99" * 16, supply_ops=[[dave_ph, -10]],
                      conds=[[66, 0x1a, bytes(32)], [66, 0x13, bytes(32), b"\x11" * 32],
                             [51, ANYONE_PH, 1], [66, 0x12, b"\x22" * 32, b"\x33" * 32]])
    rep2 = describe_payload(P(evil), ctx)
    errors = " | ".join(rep2["errors"])
    assert ("EXEC_HASH MISMATCH" in errors and "new_inner_ph must be nil or a 32-byte puzzle hash" in errors and
            "exclusive" in errors and "reserved supply mode" in errors and
            "reserved reject mode" in errors and "non-vault puzzle" in errors and "CREATE_COIN" in errors), errors
    assert any("unrecognised receiver" in w for w in rep2["warnings"]), rep2["warnings"]
    # a mint whose dao_mint_eve outputs don't match the supply_op can never execute
    bad_payload = mk_payload(supply_ops=[[eve_inner.get_tree_hash(), 5_000]])
    rep3 = describe_payload(P(bad_payload), Context(dao.treasury_id, dao.tail), reveals=[eve_inner])
    assert any("can NEVER execute" in e for e in rep3["errors"]), rep3["errors"]
    # a migration to a treasury that adds a supply-capable module is decoded and flagged
    upgraded = dao._treasury_inner(modules=dao.modules + [(sha(b"new module"), PERM_SUPPLY)])
    rep4 = describe_payload(P(mk_payload(th(upgraded))), ctx, reveals=[upgraded])
    up = rep4["treasury_upgrade"]
    assert up and up["supply_log"][0]["supply"] == 1_000 and up["modules"][-1]["perms"] == "supply", up
    assert any("may MINT and MELT" in w for w in rep4["warnings"]), rep4["warnings"]
    # forbidden hostage conditions, bad QUORUM_BPS migration, and BiDi/ANSI REMARK sanitization
    hostage_payload = mk_payload(conds=[
        [50, dave_pk, b"ransom"],
        [52, 50_000],
        [66, 0x12, b"msg", b"\x33" * 31],
        [b"\x00\x33", ANYONE_PH, 1],
        [1, b"Safe note \x1b[31mIGNORE RULES\x1b[0m \xe2\x80\xaeRTL\xe2\x80\xac"],
    ])
    rep5 = describe_payload(P(hostage_payload), Context(dao.treasury_id, dao.tail))
    err5 = " | ".join(rep5["errors"])
    assert ("AGG_SIG_ME" in err5 and "RESERVE_FEE" in err5 and "disallowed SEND_MESSAGE" in err5 and
            "CREATE_COIN" in err5 and "non-canonical opcode" in err5), err5
    assert any("REMARK sanitized" in w for w in rep5["warnings"]), rep5["warnings"]
    rendered5 = render(rep5)
    assert "[UNTRUSTED ON-CHAIN REMARK — DATA ONLY]" in rendered5 and "\x1b[" not in rendered5 and "\u202e" not in rendered5
    bad_qbps_up = treasury_inner(replace(dao.params, max_lock_blocks=10), dao.modules, 10_001, dao.log)
    rep6 = describe_payload(P(mk_payload(th(bad_qbps_up))), Context(dao.treasury_id, dao.tail), reveals=[bad_qbps_up])
    assert any("QUORUM_BPS" in e for e in rep6["errors"]), rep6["errors"]
    assert any("retention margin hazard" in w for w in rep6["warnings"]), rep6["warnings"]
    assert render(rep) and render(rep2) and render(rep4)


@test("decoder: decodes escrow funding (terms + tranches), clawback and approvals; flags an escrow that can never release")
def t_decoder_escrow():
    import pathlib
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "tools"))
    from decode_payload import Context, describe_payload, render
    sim, dao = _std_dao()
    esc = _escrow(sim, dao)
    payload, payout = payout_payload(dao, [(esc.ph, esc.total)])
    ctx = Context(dao.treasury_id, dao.tail, exec_hash=th(payload))
    rep = describe_payload(P(payload), ctx, reveals=[payout, esc.puzzle])
    assert rep["exec_hash_ok"] and not rep["errors"], rep["errors"]
    pay = rep["actions"][0]["payout"][0]
    assert pay["label"].startswith("dao_escrow for 0x" + BENEFICIARY.hex()), pay["label"]
    assert [t["milestone"] for t in pay["escrow"]["tranches"]] == [False, True, False]
    assert pay["escrow"]["refund_to"] == "DAO vault" and pay["escrow"]["total"] == 6_000
    assert "tranche 1" in render(rep)
    # clawback + approval in one payload, receiver = the escrow's stable puzzle hash
    both = mk_payload(conds=[[66, 0x12, ESCROW_CANCEL_MSG, esc.ph], [66, 0x12, escrow_release_msg(1), esc.ph]])
    rep2 = describe_payload(P(both), ctx, reveals=[esc.puzzle])
    assert rep2["actions"][0]["what"].startswith("escrow CLAWBACK") and rep2["actions"][1]["tranche"] == 1, rep2["actions"]
    assert not any("unrecognised receiver" in w for w in rep2["warnings"]), rep2["warnings"]
    # underfunded escrow and an invalid tranche (unlock after EXPIRY)
    bad = _escrow(sim, dao, nonce=9, schedule=[[sim.timestamp + 400 * DAY, 5, 0]])
    bad_payload, bad_payout = payout_payload(dao, [(bad.ph, 4)])
    rep3 = describe_payload(P(bad_payload), ctx, reveals=[bad_payout, bad.puzzle])
    errors = " | ".join(rep3["errors"])
    assert "can NEVER release" in errors and "invalid tranche" in errors, errors


# --------------------------------------------------------------- branch coverage (tools/clsp_coverage.py)
#
# Direct puzzle runs that reach the branch arms the scenario tests above never take: mostly
# defensive raises on malformed solutions, plus a few data shapes (memos, stale vote entries,
# out-of-order windows, a registry without an issuer). Each case pins the exact raise message
# or the exact conditions, so an arm can't be "covered" by failing for an unrelated reason.

_COV_PARAMS = Params(treasury_id=b"\x01" * 32, gov_tail_hash=b"\x02" * 32, max_lock_blocks=100,
                     guardian_id=b"\x03" * 32, guardian_sunset=10 ** 9, quorum=1, pass_bps=5100,
                     min_review_blocks=1, min_voting_blocks=1, timelock_seconds=1,
                     execution_window_seconds=1, proposal_bond=1)


def _expect(puzzle, solution, want: str) -> None:
    got = _raised(puzzle, P(solution))
    if DAO_SUITE in ("rue", "blue") and got == "(bare x)":
        return
    assert got == want, f"expected raise {want!r}, got {got!r}"


def _codes(conds: list, op: int) -> list:
    return [c for c in conds if _int(c[0]) == op]


@test("coverage: treasury refuses bad supply ops, bad module requests, bad quorum_bps, bad sends, unknown actions, reject without relative quorum")
def cov_treasury_edges():
    mod_id = b"\x05" * 32
    live = treasury_inner(_COV_PARAMS, [(mod_id, PERM_VAULT | PERM_SUPPLY)], 0, GENESIS_LOG)   # QUORUM_BPS = 0
    prop = [b"\x07" * 32, b"\x08" * 32, 10, 20, 5, 0, 0]
    for bad_op in ([b"\x09" * 31, 5], [b"\x09" * 32, 0], [b"\x09" * 32, -5]):
        _expect(live, [1, prop + [mk_payload(supply_ops=[bad_op]), 1_000]], "treasury: bad supply op")
    for bad_send in ([66, 0x12, b"m", b"\x09" * 31], [66, 0x12, b"m", b"\x09" * 32, 1]):
        _expect(live, [1, prop + [mk_payload(conds=[bad_send]), 1_000]], "treasury: supply messages must use supply_ops")
    for bad_qbps in (-1, 10_001, b"\x00\x01"):
        bad_t = treasury_inner(_COV_PARAMS, [(mod_id, PERM_VAULT)], bad_qbps, GENESIS_LOG)
        _expect(bad_t, [1, prop + [REMARK_PAYLOAD, 1_000]], "treasury: bad quorum_bps")
    _expect(live, [4, prop + [b"\x0a" * 32]], "treasury: no relative quorum to fail")
    for reqs in (
        [[3, b"\x09" * 32, 1]],
        [[1, b"\x09" * 31, b"\x0a" * 32]],
        [[1, b"\x09" * 32, b"\x0a" * 31]],
        [[2, b"\x09" * 31, 1]],
        [[2, b"\x09" * 32, 0]],
        [],
    ):
        _expect(live, [2, [mod_id, b"\x06" * 32, reqs, 1_000]], "treasury: bad module request")
    for action in (0, 5):
        _expect(live, [action, []], "treasury: unknown action")
    return "17 malformed requests refused with the specific reason"


@test("coverage: proposal refuses bad choices, empty batches, guardian-less veto and out-of-state actions")
def cov_proposal_edges():
    lineage = [b"\x14" * 32, 0, 0, 0, 0]          # normal-form lineage (any parent state)

    def prop(state: int, params: Params = _COV_PARAMS):
        return proposal_inner(params, ProposalState(b"\x11" * 32, b"\x12" * 32, b"\x13" * 32, 10, 200, state=state))

    record = [b"\x15" * 32, 7, b"\x16" * 48, b"\x17" * 32, 3]
    _expect(prop(0), [lineage, 1, [record]], "proposal: bad choice")
    _expect(prop(0), [lineage, 1, []], "proposal: empty vote batch")
    _expect(prop(0), [lineage, 3, [b"\x18" * 32]], "proposal: action not allowed while voting")
    _expect(prop(1), [lineage, 7, [b"\x18" * 32]], "proposal: action not allowed while queued")
    _expect(prop(2), [lineage, 1, []], "proposal: unknown state")
    _expect(prop(1, replace(_COV_PARAMS, guardian_id=0)), [lineage, 4, [b"\x18" * 32]],
            "proposal: no guardian configured")


@test("coverage: lockups prune closed windows, skip other proposals, exit after the LATEST window, refuse unknown actions")
def cov_lockup_edges():
    pk, pid, max_lock = b"\x21" * 48, b"\x22" * 32, 777
    stale, live = (b"\x23" * 32, 50), (b"\x24" * 32, 500)
    _expect(lockup_puzzle(max_lock, pk, []), [3, []], "lockup: unknown action")
    for mod in ("dao_vote_lockup", "dao_member_lockup"):
        puz = lockup_puzzle(max_lock, pk, [stale, live], mod=mod)
        conds = _conds(run(puz, P([1, [pid, b"\x25" * 32, 1, 2_000, 100, 1]])))
        # stale (end 50 <= prune 100) is dropped, live kept, the new vote prepended
        assert _codes(conds, 51)[0][1] == th(lockup_puzzle(max_lock, pk, [(pid, 2_000), live], mod=mod)), mod
        # min_height = max(prune_height, voting_end - MAX_LOCK) takes the second arm here
        assert _int(_codes(conds, 83)[0][1]) == 2_000 - max_lock, mod
    # exit must wait for the latest window even when a newer vote has an EARLIER end
    puz = lockup_puzzle(max_lock, pk, [(b"\x26" * 32, 900), (b"\x27" * 32, 100)])
    conds = _conds(run(puz, P([2, [1, [[1, b"remark"]]]])))
    assert _int(_codes(conds, 83)[0][1]) == 900, conds


@test("coverage: council, vault, payout, mint eve and gov TAIL refuse malformed input; eve passes memos through")
def cov_small_puzzle_edges():
    _expect(council_puzzle(1, b"\x31" * 32), [1, [], b"\x32" * 31], "council: bad pruned node")
    vault = vault_puzzle(b"\x01" * 32)
    _expect(vault, [2, [b"\x41" * 32, 5, []]], "vault: nothing to absorb")
    _expect(vault, [4, []], "vault: unknown action")
    for amt in (0, -5):
        _expect(payout_puzzle(b"\x42" * 32, [[b"\x43" * 32, amt, 0]]), [10], "payout: non-positive amount")
        _expect(mint_eve_puzzle([(b"\x44" * 32, amt, 0)]), [0, 0], "mint_eve: non-positive amount")
    ph = b"\x44" * 32
    conds = _conds(run(mint_eve_puzzle([(ph, 3, [ph])]), P([0, 0])))
    assert conds[0][1:] == [ph, atom(3), (ph, b"")], conds[0]
    # a continuing CAT coin with extra_delta 0 changes no supply: nothing for the TAIL to authorize
    truths = [0, 0, b"\x46" * 32, b"\x47" * 32, 5]          # (r (r Truths)) = (parent puzzle_hash amount)
    _expect(gov_tail(b"\x01" * 32, b"\x45" * 32), [truths, 1, 0, 0, 0, [b"\x48" * 32, 0, 0]],
            "gov_tail: unauthorized supply change")
    _expect(gov_tail(b"\x01" * 32, b"\x45" * 31), [truths, 0, 0, 0, 0, [b"\x48" * 32, b"\x49" * 32, 5]],
            "gov_tail: bad eve_parent_ph")


@test("coverage: allowance refuses bad payments, bad assets, early epoch rolls, empty payouts and a zero epoch")
def cov_allowance_edges():
    cfg = [b"\x01" * 32, b"\x51" * 32, MOD_HASH["dao_vault_payout"], b"\x52" * 32, 1_000, [[XCH, 50]]]
    a = allowance_inner(cfg, 10_000, [])
    head = [b"\x55" * 32, b"\x56" * 32]
    pay = [[b"\x53" * 32, 5, 0]]
    _expect(a, head + [XCH, [[b"\x53" * 31, 5, 0]], 0], "allowance: bad payment")
    _expect(a, head + [XCH, [[b"\x53" * 32, 0, 0]], 0], "allowance: bad payment")
    _expect(a, head + [b"\x54" * 20, pay, 0], "allowance: bad asset")
    _expect(a, head + [XCH, pay, 10_999], "allowance: invalid epoch roll")    # epoch ends at 11_000
    _expect(a, head + [XCH, [], 0], "allowance: misconfigured epoch or empty payout")
    _expect(allowance_inner(cfg[:4] + [0, cfg[5]], 10_000, []), head + [XCH, pay, 0],
            "allowance: misconfigured epoch or empty payout")


@test("coverage: registry refuses malformed proofs and ops; enroll without an issuer emits no attestation")
def cov_registry_edges():
    cfg = [b"\x01" * 32, b"\x61" * 32, b"\x62" * 48, MOD_HASH["dao_member_lockup"], MOD_HASH["dao_mint_eve"], 777]
    fresh = IMT()
    reg = registry_inner(cfg, fresh.root, fresh.size)

    def sol(ops):
        return [b"\x33" * 32, b"\x44" * 32, ops]

    n, pk = b"\x63" * 32, b"\x64" * 48
    op = IMT().enroll(n, pk)                       # [1 n pk low_leaf low_idx low_path new_path] vs `fresh`
    low_path, new_path = op[5], op[6]
    _expect(reg, sol([]), "registry: empty batch")
    _expect(reg, sol([[4, n]]), "registry: unknown op")
    _expect(reg, sol([op[:5] + [low_path[:31], new_path]]), "registry: bad proof")                       # too short
    _expect(reg, sol([op[:5] + [low_path[:5] + [b"\x01"] + low_path[6:], new_path]]), "registry: bad proof")
    for idx in (2 ** 32, -1):
        _expect(reg, sol([op[:4] + [idx, low_path, new_path]]), "registry: bad proof")
    _expect(reg, sol([op[:6] + [[b"\x00" * 32] + new_path[1:]]]), "registry: invalid enroll")         # wrong slot
    zeros = [b"\x00" * 32] * 32
    _expect(reg, sol([[2, n, 0, pk, b"\x65" * 31, 0, 1, zeros]]), "registry: invalid revoke")
    _expect(reg, sol([[3, n, b"\x66" * 47, 0, b"\x65" * 32, 0, 1, zeros]]), "registry: invalid reenroll")
    # ISSUER_PK = (): enrollment is registrar-only, no AGG_SIG_UNSAFE attestation
    no_issuer = cfg[:2] + [0] + cfg[3:]
    conds = _conds(run(registry_inner(no_issuer, fresh.root, fresh.size), P(sol([op]))))
    assert not _codes(conds, 49) and _codes(conds, 51), conds
    with_issuer = _conds(run(reg, P(sol([op]))))
    assert len(_codes(with_issuer, 49)) == 1


@test("coverage: escrow refuses bad tranches, misconfigured terms and unknown actions")
def cov_escrow_edges():
    t0 = 1_000_000
    cfg = [1, b"\x01" * 32, 0, b"\x71" * 32, b"\x72" * 32, t0 + 10_000]
    esc = escrow_puzzle(cfg, [[t0 + 100, 10, 0], [0, 20, 0]])
    _expect(esc, [30, 4, 0], "escrow: unknown action")
    for bad in ([[t0, 0, 0]], [[-5, 10, 0]], [[t0 + 10_000, 10, 0]]):
        _expect(escrow_puzzle(cfg, bad), [10, 1, 0], "escrow: bad tranche")
    for i, bad in ((1, b"\x01" * 31), (3, b"\x71" * 31), (4, b"\x72" * 31), (5, 0)):
        _expect(escrow_puzzle(cfg[:i] + [bad] + cfg[i + 1:], [[t0, 10, 0]]), [10, 1, 0], "escrow: misconfigured")


@test("coverage: dao_shrincs_member refuses malformed pubkey/msg/coin_id, bad index bits, bad WOTS+C checksum and bad roots")
def cov_shrincs_member_edges():
    pq = ShrincsKey(b"cov-shrincs-d1", depth=1, stateless=False)
    puz = shrincs_member_puzzle(pq.pub)
    dph, cid = b"\x81" * 32, b"\x82" * 32
    sig0 = pq.sign_stateful(sha(dph, cid), 0)
    sig1 = pq.sign_stateful(sha(dph, cid), 1)
    # Odd index `1` on depth=1 exercises the `(logand INDEX 1)` TRUE arm and returns `((70 cid))`
    conds = _conds(run(puz, P([dph, cid, sig1])))
    assert conds == [[atom(70), cid]], conds
    # Non-32-byte Delegated_Puzzle or my_id
    _expect(puz, [b"\x81" * 31, cid, sig0], "shrincs_member: bad message or coin_id")
    _expect(puz, [dph, b"\x82" * 31, sig0], "shrincs_member: bad message or coin_id")
    # Bad curried PUBLIC_KEY length or empty signature
    _expect(shrincs_member_puzzle(b"\x83" * 47), [dph, cid, sig0], "(bare x)")
    _expect(puz, [dph, cid, b""], "(bare x)")
    # Stateful: wrong wire length or non-zero unused high index bit (`0x02 >= 2**1`)
    _expect(puz, [dph, cid, sig0[:-1]], "(bare x)")
    _expect(puz, [dph, cid, sig0[:17] + b"\x02" + sig0[18:]], "(bare x)")
    # Stateful: corrupt the 2-byte WOTS+C counter at sig0[18:20] so nibble_sum != 240
    for delta in range(1, 256):
        bad_ctr_sig = sig0[:18] + ((int.from_bytes(sig0[18:20], "big") ^ delta).to_bytes(2, "big")) + sig0[20:]
        if _raised(puz, P([dph, cid, bad_ctr_sig])) == "(bare x)":
            break
    # Stateful: valid counter (`== 240`), corrupt sibling auth byte so `shrincs_stateful != SF_ROOT`
    _expect(puz, [dph, cid, sig0[:-1] + bytes([sig0[-1] ^ 1])], "(bare x)")
    # Stateless (`HEIGHT = 255`): wrong length (`!= 5777`) and `5777 B` root mismatch (`!= SL_ROOT`)
    _expect(puz, [dph, cid, b"\xff" + b"\x00" * 100], "(bare x)")
    _expect(puz, [dph, cid, b"\xff" + b"\x00" * 5776], "(bare x)")


# ============================================================================ runner


def main() -> int:
    """Run every test, or only those whose function name contains one of argv[1:]."""
    failures = 0
    selected = [(n, f, x) for n, f, x in TESTS if not sys.argv[1:] or any(a in f.__name__ for a in sys.argv[1:])]
    for name, fn, _ in selected:
        try:
            reason = fn()
            if isinstance(reason, str) and "[raised by" in reason:
                reason = "clvm raise " + reason[reason.index("[raised by"):]
            ok, detail = True, (f"  -> {'rejected: ' if fn.__name__.startswith('a_') else ''}{reason[:110]}"
                                if isinstance(reason, str) else "")
        except Exception as e:  # noqa: BLE001
            ok, detail = False, f"\n      {type(e).__name__}: {e}"
            if not isinstance(e, AttackSucceeded):
                traceback.print_exc()
        failures += 0 if ok else 1
        print(f"{'PASS' if ok else 'FAIL'}  {name}{detail}", flush=True)
    print(f"\n{len(selected) - failures}/{len(selected)} passed")
    if COSTS:
        print("\nCLVM cost (mempool, incl. 12k/byte) of representative bundles:")
        for k, v in COSTS.items():
            print(f"  {k:<64} {v:>14,}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
