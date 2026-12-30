#!/usr/bin/env python3
"""Live Chia testnet11 execution & verification runner for the 13-puzzle Blue v0.6.0 chia-dao-v1 suite.

Executes a complete 4-bundle governance lifecycle across ALL 13 core `chia-dao-v1` puzzles
compiled by `blue-lang v0.6.0` (`DAO_SUITE=blue`) on live Chia `testnet11` via Coinset RPC
(`https://testnet11.api.coinset.org`):
  * Bundle 1 (B1):
      - `dao_treasury` (Action 3 Genesis Bootstrap + Action 2 Module Relay)
      - `dao_gov_tail` (CAT2 governance & 1p1v membership supply controller)
      - `dao_mint_eve` (precommitted CAT2 issuance eve)
      - `p2_dao_vault` (Action 1 treasury-authorized spend)
      - `dao_vault_payout` (anti-skimming deterministic payout)
      - `dao_council` (2-of-3 CHIP-0043 Merkle multisig)
      - `dao_shrincs_member` (Post-Quantum SHRINCS FXMSS/WOTS+C stateful council member!)
      - `dao_allowance` (epoch-capped council allowance singleton)
      - `dao_escrow` (grant tranche vesting release)
      - `dao_registry` (Depth-32 Indexed Merkle Tree 1p1v enrollment + issuer attestation)
  * Bundle 2 (B2):
      - `dao_vote_lockup` (token-weighted vote cast)
      - `dao_member_lockup` (soulbound 1p1v vote cast)
      - `dao_proposal` (Action 1 Eve lineage proof + vote tally on Token DAO & Membership DAO)
  * Bundle 3 (B3):
      - `dao_proposal` (Action 2 Finalize -> QUEUED + Action 4 Guardian Veto on Membership DAO)
  * Bundle 4 (B4):
      - `dao_proposal` (Action 3 Timelocked Execute with REMARK "chia-dao-v1-blue-v0.6.0-testnet11-verified")
      - `dao_treasury` (Action 1 Governance Execute + relative-quorum SUPPLY_LOG snapshot verification)

Every SpendBundle is pre-validated locally in `chia_rs` `MEMPOOL_MODE` (`TESTNET11_CONSTANTS`)
before broadcasting to `https://testnet11.api.coinset.org/push_tx`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import sys
import urllib.request
from typing import Any

os.environ["DAO_SUITE"] = "blue"

BLUE_DIR = pathlib.Path(__file__).resolve().parent
OPUS_DIR = BLUE_DIR.parent / "opus"
sys.path.insert(0, str(OPUS_DIR / "tests"))
sys.path.insert(0, str(OPUS_DIR / "tools"))

import opus_dao_sim as sim_mod  # noqa: E402
from opus_dao_sim import (  # noqa: E402
    BLS_MEMBER,
    SECP256R1_MEMBER,
    Coin,
    CoinRecord,
    CoinSpend,
    MODS,
    MOD_HASH,
    P,
    Sim,
    canonical,
    coin_id,
    curry,
    shrincs_member_puzzle,
    spend,
    th,
)
from shrincs_signer import ShrincsKey  # noqa: E402
import test_opus_dao as tod  # noqa: E402
from test_opus_dao import DAO, _escrow, mk_payload  # noqa: E402
from kind_testnet11_validate import (  # noqa: E402
    P2_STD,
    TESTNET11_GENESIS,
    activate_testnet11,
    sign_and_validate_bundle,
    spend_bundle_to_json_dict,
)

COINSET_RPC = os.environ.get("TESTNET11_RPC_URL", "https://testnet11.api.coinset.org")


def rpc_post(endpoint: str, payload: dict[str, Any]) -> dict[str, Any]:
    req = urllib.request.Request(
        f"{COINSET_RPC.rstrip('/')}/{endpoint.lstrip('/')}",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "User-Agent": "blue-lang-v0.6.0-chia-dao-v1/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def get_live_chain_tip() -> tuple[int, int]:
    st = rpc_post("get_blockchain_state", {})["blockchain_state"]
    peak = st["peak"]
    height = int(peak["height"])
    tx_h = int(peak["prev_transaction_block_height"] or (height - 1))
    if peak.get("timestamp"):
        ts = int(peak["timestamp"])
    else:
        blk = rpc_post("get_block_record_by_height", {"height": tx_h})["block_record"]
        ts = int(blk["timestamp"])
    return height, ts


def build_blue_13puzzle_lifecycle(
    funding_parent_id: bytes,
    funding_amount: int,
    funding_sk: Any,
    funding_pk: bytes,
    base_height: int,
    base_timestamp: int,
    seed_tag: str = "blue-v060-testnet11-r1",
    voting_start_offset: int = 1,
    voting_blocks: int = 12,
    bundle_fee: int = 100_000,
    b2_birth_height: int | None = None,
    b2_mprop_birth_height: int | None = None,
    b2_vote_height: int | None = None,
    b3_finalize_height: int | None = None,
    b4_execute_height: int | None = None,
) -> dict[str, Any]:
    activate_testnet11()
    from cryptography.hazmat.primitives.asymmetric import ec

    seq_counter = [0]

    class DeterministicSecpKey(tod.SecpKey):
        def __init__(self, curve):
            self.curve = curve
            seq_counter[0] += 1
            seed_int = int.from_bytes(
                hashlib.sha256(f"{seed_tag}-secp-{seq_counter[0]}".encode()).digest(), "big"
            )
            self.order = (
                0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
                if isinstance(curve, ec.SECP256R1)
                else 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
            )
            priv_val = 1 + (seed_int % (self.order - 1))
            self.sk = ec.derive_private_key(priv_val, curve)

    tod.SecpKey = DeterministicSecpKey

    sim = Sim(height=base_height, timestamp=base_timestamp)
    sim.keys[funding_pk] = funding_sk

    funding_puz = curry(P2_STD, funding_pk)
    funding_ph = th(funding_puz)
    funding_coin = Coin(funding_parent_id, funding_ph, funding_amount)
    funding_cid = coin_id(funding_coin)

    seed_specs: list[tuple[Coin, Any, CoinSpend | None]] = []

    def seeded_farm(puzzle_hash: bytes, amount: int) -> Coin:
        sim.nonce += 1
        _, seed_pk = sim.new_key(f"{seed_tag}-seed-{sim.nonce}")
        seed_puz = curry(P2_STD, seed_pk)
        seed_ph = th(seed_puz)
        seed_coin = Coin(funding_cid, seed_ph, amount)
        seed_cid = coin_id(seed_coin)
        sim.coins[seed_cid] = CoinRecord(seed_coin, base_height, 0, False, base_timestamp)
        delegated = (1, [[51, puzzle_hash, amount]])
        seed_cs = spend(seed_coin, seed_puz, [0, delegated, 0])
        child_coin = Coin(seed_cid, puzzle_hash, amount)
        sim.coins[coin_id(child_coin)] = CoinRecord(child_coin, base_height, 0, False, base_timestamp)
        seed_specs.append((seed_coin, seed_puz, seed_cs))
        return child_coin

    sim.farm = seeded_farm

    _, proposer_pk = sim.new_key(f"{seed_tag}-proposer")
    proposer_ph = th(curry(P2_STD, proposer_pk))
    _, beneficiary_pk = sim.new_key(f"{seed_tag}-beneficiary")
    beneficiary_ph = th(curry(P2_STD, beneficiary_pk))

    fee_spends: dict[str, CoinSpend] = {}
    for step_name in ("b2", "b3", "b4"):
        _, f_pk = sim.new_key(f"{seed_tag}-fee-{step_name}")
        f_puz = curry(P2_STD, f_pk)
        f_ph = th(f_puz)
        f_coin = Coin(funding_cid, f_ph, bundle_fee)
        sim.coins[coin_id(f_coin)] = CoinRecord(f_coin, base_height, 0, False, base_timestamp)
        fee_spends[step_name] = spend(f_coin, f_puz, [0, (1, [[52, bundle_fee]]), 0])
        seed_specs.append((f_coin, f_puz, None))

    b1_dao_spends: list[CoinSpend] = []

    def make_recorder(target: list[CoinSpend]):
        def _rec(spends, **kw):
            spends_list = list(spends)
            h0, t0 = sim.height, sim.timestamp
            res = Sim.push(sim, spends_list, **kw)
            sim.height, sim.timestamp = h0, t0
            target.extend(spends_list)
            return res

        return _rec

    sim.push = make_recorder(b1_dao_spends)

    p_ovr = {
        "proposal_bond": 1,
        "min_review_blocks": 0,
        "min_voting_blocks": voting_blocks,
        "timelock_seconds": 0,
    }

    # Include post-quantum `dao_shrincs_member` (depth=1 FXMSS/WOTS+C) inside Token DAO's 2-of-3 `dao_council`!
    _, council_bls_pk = sim.new_key(f"{seed_tag}-council-bls")
    council_r1 = DeterministicSecpKey(ec.SECP256R1())
    pq_member_key = ShrincsKey(f"{seed_tag}-shrincs-pq".encode(), depth=1, stateless=False)
    council_members = [
        curry(BLS_MEMBER, council_bls_pk),
        shrincs_member_puzzle(pq_member_key.pub),
        curry(SECP256R1_MEMBER, council_r1.pub),
    ]

    def pq_council_signers(dph: bytes, cid: bytes):
        digest = hashlib.sha256(dph + cid).digest()
        return {
            0: P(0),
            1: P([cid, pq_member_key.sign_stateful(digest, 0)]),
        }, []

    # 1. Token Governance DAO + 2-of-3 Post-Quantum SHRINCS Council + Allowance + Escrow + Proposal
    dao = DAO(sim, membership=False, params_override=p_ovr, council_members=council_members, council_m=2)
    vc = dao.deposit(100)
    esc = _escrow(sim, dao, schedule=[[0, 100, 0]], beneficiary=beneficiary_ph)
    dao.council_payout([(esc.ph, 100)], vault_coin=vc, signers=pq_council_signers)
    esc.coin = Coin(coin_id(vc), esc.ph, 100)
    sim.push([esc.spend(1)])
    prop = dao.propose(
        mk_payload(conds=[[1, b"chia-dao-v1-blue-v0.6.0-testnet11-verified"]]),
        proposer_ph,
        start_delay=voting_start_offset,
        voting_blocks=voting_blocks,
    )
    prop_eve_cid = coin_id(prop.h.coin)

    # 2. Soulbound 1-Member-1-Vote DAO (dao_registry Depth-32 IMT + dao_member_lockup + Proposal)
    mdao = DAO(sim, membership=True, params_override={**p_ovr, "quorum": 1}, quorum_bps=0)
    mdao.registry_batch([("enroll", "m1")])
    mprop = mdao.propose(
        mk_payload(),
        proposer_ph,
        start_delay=voting_start_offset,
        voting_blocks=voting_blocks,
    )
    mprop_eve_cid = coin_id(mprop.h.coin)
    b1_treasury_cid = coin_id(dao.treasury.coin)
    b1_mtreasury_cid = coin_id(mdao.treasury.coin)

    total_seeded = sum(sc.amount for sc, _, _ in seed_specs) + bundle_fee
    change_amount = funding_amount - total_seeded
    if change_amount < 0:
        raise RuntimeError(f"Insufficient funding_amount {funding_amount} < {total_seeded}")
    change_coin = Coin(funding_cid, funding_ph, change_amount)
    change_cid = coin_id(change_coin)
    funding_conds = (
        [[51, funding_ph, change_amount], [52, bundle_fee]]
        + [[51, bytes(sc.puzzle_hash), int(sc.amount)] for sc, _, _ in seed_specs]
    )
    funding_delegated = (1, funding_conds)
    funding_cs = spend(funding_coin, funding_puz, [0, funding_delegated, 0])
    b1_spends = [funding_cs] + [cs for _, _, cs in seed_specs if cs is not None] + b1_dao_spends

    # Bundle 2: Cast votes using dao_vote_lockup (Alice, 600 CATs) and dao_member_lockup (m1, 1 soulbound CAT)
    eff_birth_h = b2_birth_height if b2_birth_height is not None else (base_height + 1)
    eff_m_birth_h = b2_mprop_birth_height if b2_mprop_birth_height is not None else eff_birth_h
    eff_vote_h = b2_vote_height if b2_vote_height is not None else max(eff_birth_h, eff_m_birth_h, prop.st.voting_start)
    sim.coins[prop_eve_cid] = sim.coins[prop_eve_cid].replace(confirmed_block_index=eff_birth_h)
    sim.coins[mprop_eve_cid] = sim.coins[mprop_eve_cid].replace(confirmed_block_index=eff_m_birth_h)
    sim.height = eff_vote_h
    sim.timestamp = base_timestamp + 19
    prop.lineage = [eff_birth_h]
    mprop.lineage = [eff_m_birth_h]

    b2_spends: list[CoinSpend] = [fee_spends["b2"]]
    sim.push = make_recorder(b2_spends)
    prop.vote([("alice", 1)])
    mprop.vote([("m1", 1)])
    prop_voted_cid = coin_id(prop.h.coin)
    mprop_voted_cid = coin_id(mprop.h.coin)

    # Bundle 3: Finalize both proposals + Guardian Veto mprop
    eff_fin_h = b3_finalize_height if b3_finalize_height is not None else max(eff_vote_h + 1, prop.st.voting_end)
    sim.height = eff_fin_h
    sim.timestamp = base_timestamp + 38
    b3_spends: list[CoinSpend] = [fee_spends["b3"]]
    sim.push = make_recorder(b3_spends)
    prop.finalize()
    mprop.finalize()
    prop_queued_cid = coin_id(prop.h.coin)
    mprop_queued_cid = coin_id(mprop.h.coin)
    mprop.veto()

    # Bundle 4: Execute passing proposal on Token DAO Treasury (dao_proposal Action 3 + dao_treasury Action 1)
    eff_exec_h = b4_execute_height if b4_execute_height is not None else (eff_fin_h + 1)
    sim.height = eff_exec_h
    sim.timestamp = base_timestamp + 57
    b4_spends: list[CoinSpend] = [fee_spends["b4"]]
    sim.push = make_recorder(b4_spends)
    p_cs, t_cs = prop.execute_spends(now_h=eff_exec_h)
    sim.push([p_cs, t_cs])
    dao_treasury_after_b4 = dao.treasury.advance(dao._treasury_inner())
    b4_treasury_cid = coin_id(dao_treasury_after_b4.coin)

    core_13 = [
        "dao_treasury", "dao_proposal", "dao_vote_lockup", "dao_member_lockup",
        "dao_council", "p2_dao_vault", "dao_vault_payout", "dao_gov_tail",
        "dao_mint_eve", "dao_allowance", "dao_registry", "dao_escrow",
        "dao_shrincs_member",
    ]
    all_spends = b1_spends + b2_spends + b3_spends + b4_spends
    all_bytes = b"".join(bytes(s.puzzle_reveal) + bytes(s.solution) for s in all_spends)
    exercised = [name for name in core_13 if MOD_HASH[name] in all_bytes or bytes(MODS[name]) in all_bytes]

    return {
        "sim": sim,
        "funding_coin": funding_coin,
        "funding_cid": funding_cid,
        "change_cid": change_cid,
        "total_seeded": total_seeded,
        "change_amount": change_amount,
        "spends": {"b1": b1_spends, "b2": b2_spends, "b3": b3_spends, "b4": b4_spends},
        "heights": {"b1": base_height, "b2": eff_vote_h, "b3": eff_fin_h, "b4": eff_exec_h},
        "timestamps": {
            "b1": base_timestamp,
            "b2": base_timestamp + 19,
            "b3": base_timestamp + 38,
            "b4": base_timestamp + 57,
        },
        "watch_coins": {
            "b1_prop_eve": "0x" + prop_eve_cid.hex(),
            "b1_mprop_eve": "0x" + mprop_eve_cid.hex(),
            "b1_change": "0x" + change_cid.hex(),
            "b2_prop_voted": "0x" + prop_voted_cid.hex(),
            "b2_mprop_voted": "0x" + mprop_voted_cid.hex(),
            "b3_prop_queued": "0x" + prop_queued_cid.hex(),
            "b4_treasury": "0x" + b4_treasury_cid.hex(),
        },
        "metadata": {
            "suite": "blue",
            "blue_version": "0.6.0",
            "network": "testnet11",
            "genesis_challenge": "0x" + TESTNET11_GENESIS.hex(),
            "exercised_puzzles": exercised,
            "exercised_count": len(exercised),
            "voting_start": prop.st.voting_start,
            "voting_end": prop.st.voting_end,
            "token_dao_treasury_launcher_id": "0x" + dao.treasury_id.hex(),
            "token_dao_b1_treasury_coin_id": "0x" + b1_treasury_cid.hex(),
            "token_dao_b4_treasury_coin_id": "0x" + b4_treasury_cid.hex(),
            "membership_dao_treasury_launcher_id": "0x" + mdao.treasury_id.hex(),
            "membership_dao_b1_treasury_coin_id": "0x" + b1_mtreasury_cid.hex(),
            "shrincs_pq_pubkey": "0x" + pq_member_key.pub.hex(),
        },
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--step", choices=["prevalidate", "precheck", "b1", "b2", "b3", "b4", "status"], required=True)
    ap.add_argument(
        "--state",
        type=pathlib.Path,
        default=pathlib.Path("/tmp/blue_v060_testnet11_live_state.json"),
    )
    ap.add_argument(
        "--funding-seed",
        type=str,
        default=os.environ.get("TESTNET11_FUNDING_SEED", "chia-dao-v1-blue-testnet11-faucet"),
        help="Deterministic testnet11 harness key seed (or set TESTNET11_FUNDING_SEED)",
    )
    ap.add_argument("--seed-tag", type=str, default="blue-v060-testnet11-r1")
    ap.add_argument("--voting-blocks", type=int, default=12)
    ap.add_argument("--bundle-fee", type=int, default=100_000)
    args = ap.parse_args()

    activate_testnet11()
    probe_sim = Sim()
    funding_sk, funding_pk = probe_sim.new_key(args.funding_seed)
    funding_ph = "0x" + th(curry(P2_STD, funding_pk)).hex()

    if args.step == "prevalidate":
        parent_id = hashlib.sha256(b"chia-dao-v1-blue-v060-prevalidate-parent").digest()
        amt = 10_000_000_000
        ctx = build_blue_13puzzle_lifecycle(
            funding_parent_id=parent_id,
            funding_amount=amt,
            funding_sk=funding_sk,
            funding_pk=funding_pk,
            base_height=4_086_000,
            base_timestamp=1_767_065_000,
            seed_tag=args.seed_tag,
            voting_blocks=args.voting_blocks,
            bundle_fee=args.bundle_fee,
        )
        known = {ctx["funding_cid"]: CoinRecord(ctx["funding_coin"], 4_086_000, 0, False, 1_767_065_000)}
        costs = {}
        for s in ("b1", "b2", "b3", "b4"):
            _, cost, known = sign_and_validate_bundle(
                spends=ctx["spends"][s],
                keys=ctx["sim"].keys,
                known_coins=known,
                height=ctx["heights"][s],
                timestamp=ctx["timestamps"][s],
            )
            costs[s] = {"spends": len(ctx["spends"][s]), "cost": cost}
        print(json.dumps({
            "status": "PREVALIDATE_PASSED",
            "funding_puzzle_hash": funding_ph,
            "exercised_count": ctx["metadata"]["exercised_count"],
            "exercised_puzzles": ctx["metadata"]["exercised_puzzles"],
            "costs": costs,
        }, indent=2))
        return

    if args.step == "precheck":
        tip_h, tip_ts = get_live_chain_tip()
        recs = rpc_post(
            "get_coin_records_by_puzzle_hash",
            {"puzzle_hash": funding_ph, "include_spent_coins": False},
        ).get("coin_records", [])
        if not recs:
            raise SystemExit(f"No unspent test-harness coin found at {funding_ph}")
        rec = max(recs, key=lambda r: int(r["coin"]["amount"]))
        parent_id = bytes.fromhex(rec["coin"]["parent_coin_info"].removeprefix("0x"))
        amt = int(rec["coin"]["amount"])
        ctx = build_blue_13puzzle_lifecycle(
            funding_parent_id=parent_id,
            funding_amount=amt,
            funding_sk=funding_sk,
            funding_pk=funding_pk,
            base_height=tip_h,
            base_timestamp=tip_ts,
            seed_tag=args.seed_tag,
            voting_blocks=args.voting_blocks,
            bundle_fee=args.bundle_fee,
        )
        known = {ctx["funding_cid"]: CoinRecord(ctx["funding_coin"], tip_h, 0, False, tip_ts)}
        costs = {}
        for s in ("b1", "b2", "b3", "b4"):
            _, cost, known = sign_and_validate_bundle(
                spends=ctx["spends"][s],
                keys=ctx["sim"].keys,
                known_coins=known,
                height=ctx["heights"][s],
                timestamp=ctx["timestamps"][s],
            )
            costs[s] = {"spends": len(ctx["spends"][s]), "cost": cost}
        print(json.dumps({
            "status": "PRECHECK_PASSED",
            "tip_height": tip_h,
            "tip_timestamp": tip_ts,
            "funding_coin_id": "0x" + ctx["funding_cid"].hex(),
            "funding_amount": amt,
            "total_seeded_mojos": ctx["total_seeded"],
            "change_returned_mojos": ctx["change_amount"],
            "exercised_count": ctx["metadata"]["exercised_count"],
            "exercised_puzzles": ctx["metadata"]["exercised_puzzles"],
            "costs": costs,
        }, indent=2))
        return

    if args.step == "b1":
        tip_h, tip_ts = get_live_chain_tip()
        recs = rpc_post(
            "get_coin_records_by_puzzle_hash",
            {"puzzle_hash": funding_ph, "include_spent_coins": False},
        ).get("coin_records", [])
        if not recs:
            raise SystemExit(f"No unspent test-harness coin found at {funding_ph}")
        rec = max(recs, key=lambda r: int(r["coin"]["amount"]))
        parent_id = bytes.fromhex(rec["coin"]["parent_coin_info"].removeprefix("0x"))
        amt = int(rec["coin"]["amount"])
        ctx = build_blue_13puzzle_lifecycle(
            funding_parent_id=parent_id,
            funding_amount=amt,
            funding_sk=funding_sk,
            funding_pk=funding_pk,
            base_height=tip_h,
            base_timestamp=tip_ts,
            seed_tag=args.seed_tag,
            voting_blocks=args.voting_blocks,
            bundle_fee=args.bundle_fee,
        )
        known = {ctx["funding_cid"]: CoinRecord(ctx["funding_coin"], tip_h, 0, False, tip_ts)}
        sb1, cost1, _ = sign_and_validate_bundle(
            spends=ctx["spends"]["b1"],
            keys=ctx["sim"].keys,
            known_coins=known,
            height=ctx["heights"]["b1"],
            timestamp=ctx["timestamps"]["b1"],
        )
        push_res = rpc_post("push_tx", {"spend_bundle": spend_bundle_to_json_dict(sb1)})
        state = {
            "seed_tag": args.seed_tag,
            "voting_blocks": args.voting_blocks,
            "bundle_fee": args.bundle_fee,
            "parent_coin_id": "0x" + parent_id.hex(),
            "funding_amount": amt,
            "base_height": tip_h,
            "base_timestamp": tip_ts,
            "watch_coins": ctx["watch_coins"],
            "metadata": ctx["metadata"],
            "submissions": {
                "b1": {
                    "spends": len(ctx["spends"]["b1"]),
                    "cost": cost1,
                    "agg_sig": "0x" + bytes(sb1.aggregated_signature).hex(),
                    "push_tx": push_res,
                }
            },
        }
        args.state.write_text(json.dumps(state, indent=2))
        print(json.dumps({"step": "b1", "cost": cost1, "push_tx": push_res, "watch_coins": ctx["watch_coins"], "metadata": ctx["metadata"]}, indent=2))
        return

    state = json.loads(args.state.read_text())
    tip_h, tip_ts = get_live_chain_tip()

    if args.step == "status":
        names = list(state["watch_coins"].values())
        res = rpc_post("get_coin_records_by_names", {"names": names, "include_spent_coins": True})
        by_id = {}
        for r in res.get("coin_records", []):
            c = r["coin"]
            cid = "0x" + coin_id(Coin(
                bytes.fromhex(c["parent_coin_info"].removeprefix("0x")),
                bytes.fromhex(c["puzzle_hash"].removeprefix("0x")),
                int(c["amount"]),
            )).hex()
            by_id[cid] = {
                "confirmed_block_index": r["confirmed_block_index"],
                "spent_block_index": r["spent_block_index"],
                "spent": r["spent"],
            }
        watch_report = {k: {"coin_id": v, "record": by_id.get(v)} for k, v in state["watch_coins"].items()}
        state["last_status"] = {"tip_height": tip_h, "watch": watch_report}
        args.state.write_text(json.dumps(state, indent=2))
        print(json.dumps({
            "tip_height": tip_h,
            "voting_start": state["metadata"]["voting_start"],
            "voting_end": state["metadata"]["voting_end"],
            "watch": watch_report,
        }, indent=2))
        return

    parent_id = bytes.fromhex(state["parent_coin_id"].removeprefix("0x"))
    amt = int(state["funding_amount"])

    # Fetch B1 confirmed birth heights from Coinset
    b1_check = rpc_post(
        "get_coin_records_by_names",
        {
            "names": [state["watch_coins"]["b1_prop_eve"], state["watch_coins"]["b1_mprop_eve"]],
            "include_spent_coins": True,
        },
    ).get("coin_records", [])
    if len(b1_check) < 2:
        raise SystemExit(f"B1 coins not yet confirmed on testnet11 (found {len(b1_check)}/2 at tip {tip_h})")

    birth_by_cid = {}
    for r in b1_check:
        c = r["coin"]
        cid = "0x" + coin_id(Coin(
            bytes.fromhex(c["parent_coin_info"].removeprefix("0x")),
            bytes.fromhex(c["puzzle_hash"].removeprefix("0x")),
            int(c["amount"]),
        )).hex()
        birth_by_cid[cid] = int(r["confirmed_block_index"])

    prop_birth_h = birth_by_cid[state["watch_coins"]["b1_prop_eve"]]
    mprop_birth_h = birth_by_cid[state["watch_coins"]["b1_mprop_eve"]]
    state["prop_birth_h"] = prop_birth_h
    state["mprop_birth_h"] = mprop_birth_h

    b2_vote_h = state.get("b2_vote_height") or max(tip_h, prop_birth_h, mprop_birth_h, state["metadata"]["voting_start"])
    if args.step == "b2":
        state["b2_vote_height"] = b2_vote_h
    b3_fin_h = state.get("b3_finalize_height") or max(tip_h, state["metadata"]["voting_end"])
    if args.step == "b3":
        if tip_h < state["metadata"]["voting_end"]:
            raise SystemExit(f"Wait for voting_end={state['metadata']['voting_end']} (current tip_h={tip_h})")
        b3_fin_h = tip_h
        state["b3_finalize_height"] = b3_fin_h
    b4_exec_h = state.get("b4_execute_height") or max(tip_h, b3_fin_h)
    if args.step == "b4":
        b4_exec_h = tip_h
        state["b4_execute_height"] = b4_exec_h

    ctx = build_blue_13puzzle_lifecycle(
        funding_parent_id=parent_id,
        funding_amount=amt,
        funding_sk=funding_sk,
        funding_pk=funding_pk,
        base_height=state["base_height"],
        base_timestamp=state["base_timestamp"],
        seed_tag=state["seed_tag"],
        voting_blocks=state["voting_blocks"],
        bundle_fee=state["bundle_fee"],
        b2_birth_height=prop_birth_h,
        b2_mprop_birth_height=mprop_birth_h,
        b2_vote_height=b2_vote_h,
        b3_finalize_height=b3_fin_h,
        b4_execute_height=b4_exec_h,
    )
    state["watch_coins"] = ctx["watch_coins"]
    state["metadata"] = ctx["metadata"]

    known = {ctx["funding_cid"]: CoinRecord(ctx["funding_coin"], state["base_height"], 0, False, state["base_timestamp"])}
    _, _, known = sign_and_validate_bundle(
        spends=ctx["spends"]["b1"],
        keys=ctx["sim"].keys,
        known_coins=known,
        height=ctx["heights"]["b1"],
        timestamp=ctx["timestamps"]["b1"],
        confirmed_height=prop_birth_h,
    )

    sb2, cost2, known = sign_and_validate_bundle(
        spends=ctx["spends"]["b2"],
        keys=ctx["sim"].keys,
        known_coins=known,
        height=ctx["heights"]["b2"],
        timestamp=ctx["timestamps"]["b2"],
    )
    if args.step == "b2":
        push_res = rpc_post("push_tx", {"spend_bundle": spend_bundle_to_json_dict(sb2)})
        state["submissions"]["b2"] = {"spends": len(ctx["spends"]["b2"]), "cost": cost2, "push_tx": push_res}
        args.state.write_text(json.dumps(state, indent=2))
        print(json.dumps({"step": "b2", "cost": cost2, "push_tx": push_res, "watch_coins": ctx["watch_coins"]}, indent=2))
        return

    sb3, cost3, known = sign_and_validate_bundle(
        spends=ctx["spends"]["b3"],
        keys=ctx["sim"].keys,
        known_coins=known,
        height=ctx["heights"]["b3"],
        timestamp=ctx["timestamps"]["b3"],
    )
    if args.step == "b3":
        push_res = rpc_post("push_tx", {"spend_bundle": spend_bundle_to_json_dict(sb3)})
        state["submissions"]["b3"] = {"spends": len(ctx["spends"]["b3"]), "cost": cost3, "push_tx": push_res}
        args.state.write_text(json.dumps(state, indent=2))
        print(json.dumps({"step": "b3", "cost": cost3, "push_tx": push_res, "watch_coins": ctx["watch_coins"]}, indent=2))
        return

    sb4, cost4, known = sign_and_validate_bundle(
        spends=ctx["spends"]["b4"],
        keys=ctx["sim"].keys,
        known_coins=known,
        height=ctx["heights"]["b4"],
        timestamp=ctx["timestamps"]["b4"],
    )
    if args.step == "b4":
        push_res = rpc_post("push_tx", {"spend_bundle": spend_bundle_to_json_dict(sb4)})
        state["submissions"]["b4"] = {"spends": len(ctx["spends"]["b4"]), "cost": cost4, "push_tx": push_res}
        args.state.write_text(json.dumps(state, indent=2))
        print(json.dumps({"step": "b4", "cost": cost4, "push_tx": push_res, "watch_coins": ctx["watch_coins"]}, indent=2))
        return


if __name__ == "__main__":
    main()
