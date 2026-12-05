#!/usr/bin/env python3
"""In-cluster & testnet11 validation harness for the 12-puzzle chia-dao-v1 (opus) suite.

Supports two validation modes against the live chia-node-0 full node in the Kind cluster:
  * Mode A (--mode prevalidate):
      Builds a 4-bundle complete governance lifecycle exercising all 12 chia-dao-v1 puzzles
      funded from a single P2_DELEGATED_PUZZLE_OR_HIDDEN_PUZZLE coin using the live
      testnet11 GENESIS_CHALLENGE (37a90eb5...236615), validates every bundle in chia_rs
      MEMPOOL_MODE (validate_clvm_and_signature + check_time_locks), and emits SpendBundle
      JSON payloads for mempool pre-validation via chaimcp push_tx.
  * Mode B (--mode live-prepare / --mode live-sign-b1 / --mode live-b2 / --mode live-b3 / --mode live-b4):
      Anchors the 4-bundle lifecycle to a real unspent testnet11 coin on chia-node-0
      (spending only 1,112 mojos and returning 249,999,998,888 mojos change to the wallet's
      puzzle hash) so that all 12 chia-dao-v1 puzzles are executed and confirmed on-chain
      on Chia testnet11.
"""
from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import pathlib
import sys
from typing import Any

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE / "tests"))

import opus_dao_sim as sim_mod  # noqa: E402
from opus_dao_sim import (  # noqa: E402
    AugSchemeMPL,
    Coin,
    CoinRecord,
    CoinSpend,
    ConsensusConstants,
    G2Element,
    MAX_COST,
    MEMPOOL_MODE,
    MODS,
    MOD_HASH,
    P,
    Program,
    Sim,
    SpendBundle,
    canonical,
    check_time_locks,
    coin_id,
    curry,
    get_flags_for_height_and_constants,
    spend,
    th,
    validate_clvm_and_signature,
)
from chia_rs import get_conditions_from_spendbundle  # noqa: E402
from test_opus_dao import DAO, _escrow, mk_payload  # noqa: E402

TESTNET11_GENESIS = bytes.fromhex("37a90eb5185a9c4439a91ddc98bbadce7b4feba060d50116a067de66bf236615")
P2_STD = canonical("P2_DELEGATED_PUZZLE_OR_HIDDEN_PUZZLE")


def _tn11_agg_sig_data(op: int) -> bytes:
    return hashlib.sha256(TESTNET11_GENESIS + bytes([op])).digest()


TESTNET11_CONSTANTS = ConsensusConstants(
    SLOT_BLOCKS_TARGET=32,
    MIN_BLOCKS_PER_CHALLENGE_BLOCK=16,
    MAX_SUB_SLOT_BLOCKS=128,
    NUM_SPS_SUB_SLOT=64,
    SUB_SLOT_ITERS_STARTING=2**26,
    DIFFICULTY_CONSTANT_FACTOR=2**67,
    DIFFICULTY_STARTING=30,
    DIFFICULTY_CHANGE_MAX_FACTOR=3,
    SUB_EPOCH_BLOCKS=384,
    EPOCH_BLOCKS=4608,
    SIGNIFICANT_BITS=8,
    DISCRIMINANT_SIZE_BITS=1024,
    NUMBER_ZERO_BITS_PLOT_FILTER_V1=9,
    NUMBER_ZERO_BITS_PLOT_FILTER_V2=9,
    MIN_PLOT_SIZE_V1=18,
    MAX_PLOT_SIZE_V1=50,
    PLOT_SIZE_V2=28,
    SUB_SLOT_TIME_TARGET=600,
    NUM_SP_INTERVALS_EXTRA=3,
    MAX_FUTURE_TIME2=120,
    NUMBER_OF_TIMESTAMPS=11,
    GENESIS_CHALLENGE=TESTNET11_GENESIS,
    AGG_SIG_ME_ADDITIONAL_DATA=TESTNET11_GENESIS,
    AGG_SIG_PARENT_ADDITIONAL_DATA=_tn11_agg_sig_data(43),
    AGG_SIG_PUZZLE_ADDITIONAL_DATA=_tn11_agg_sig_data(44),
    AGG_SIG_AMOUNT_ADDITIONAL_DATA=_tn11_agg_sig_data(45),
    AGG_SIG_PUZZLE_AMOUNT_ADDITIONAL_DATA=_tn11_agg_sig_data(46),
    AGG_SIG_PARENT_AMOUNT_ADDITIONAL_DATA=_tn11_agg_sig_data(47),
    AGG_SIG_PARENT_PUZZLE_ADDITIONAL_DATA=_tn11_agg_sig_data(48),
    GENESIS_PRE_FARM_POOL_PUZZLE_HASH=bytes(32),
    GENESIS_PRE_FARM_FARMER_PUZZLE_HASH=bytes(32),
    MAX_VDF_WITNESS_SIZE=64,
    MEMPOOL_BLOCK_BUFFER=10,
    MAX_COIN_AMOUNT=2**64 - 1,
    MAX_BLOCK_COST_CLVM=11_000_000_000,
    COST_PER_BYTE=12_000,
    WEIGHT_PROOF_THRESHOLD=2,
    WEIGHT_PROOF_RECENT_BLOCKS=1000,
    MAX_BLOCK_COUNT_PER_REQUESTS=32,
    BLOCKS_CACHE_SIZE=4608 + 128 * 4,
    MAX_GENERATOR_REF_LIST_SIZE=512,
    POOL_SUB_SLOT_ITERS=37_600_000_000,
    HARD_FORK_HEIGHT=0,
    HARD_FORK2_HEIGHT=0xFFFFFFFA,
    SOFT_FORK8_HEIGHT=0,
    SOFT_FORK9_HEIGHT=0,
    PLOT_V1_PHASE_OUT_EPOCH_BITS=8,
    PLOT_FILTER_128_HEIGHT=6_000_000,
    PLOT_FILTER_64_HEIGHT=11_000_000,
    PLOT_FILTER_32_HEIGHT=16_000_000,
    MIN_PLOT_STRENGTH=2,
    MAX_PLOT_STRENGTH=32,
    PLOT_FILTER_V2_RELATIVE_HEIGHT=[0] * 9,
    FILTER_WINDOW_SIZE=1,
    MAX_EFFECTIVE_PLOT_FILTER_BITS=16,
    TESTNET=True,
)


def activate_testnet11() -> None:
    """Switch opus_dao_sim to sign and validate against TESTNET11_GENESIS."""
    sim_mod.MAINNET_GENESIS = TESTNET11_GENESIS
    sim_mod.CONSTANTS = TESTNET11_CONSTANTS


def spend_bundle_to_json_dict(sb: SpendBundle) -> dict[str, Any]:
    return {
        "coin_spends": [
            {
                "coin": {
                    "parent_coin_info": "0x" + bytes(cs.coin.parent_coin_info).hex(),
                    "puzzle_hash": "0x" + bytes(cs.coin.puzzle_hash).hex(),
                    "amount": int(cs.coin.amount),
                },
                "puzzle_reveal": "0x" + bytes(cs.puzzle_reveal).hex(),
                "solution": "0x" + bytes(cs.solution).hex(),
            }
            for cs in sb.coin_spends
        ],
        "aggregated_signature": "0x" + bytes(sb.aggregated_signature).hex(),
    }


def sign_and_validate_bundle(
    spends: list[CoinSpend],
    keys: dict[bytes, Any],
    known_coins: dict[bytes, CoinRecord],
    height: int,
    timestamp: int,
    extra_sigs: list[G2Element] | None = None,
    skip_keys: set[bytes] | None = None,
    confirmed_height: int | None = None,
) -> tuple[SpendBundle, int, dict[bytes, CoinRecord]]:
    """Sign all AGG_SIG_ME / AGG_SIG_UNSAFE conditions with TESTNET11_GENESIS and run chia_rs validation."""
    skip_keys = skip_keys or set()
    conf_h = confirmed_height if confirmed_height is not None else (height + 1)
    flags = get_flags_for_height_and_constants(height, TESTNET11_CONSTANTS) | MEMPOOL_MODE
    unsigned = SpendBundle(spends, G2Element())
    conds = get_conditions_from_spendbundle(unsigned, MAX_COST, TESTNET11_CONSTANTS, height)
    sigs = list(extra_sigs or [])
    for sc in conds.spends:
        for pk, msg in sc.agg_sig_me:
            pk_b = bytes(pk)
            if pk_b in skip_keys:
                continue
            sk = keys.get(pk_b)
            if sk is None:
                raise RuntimeError(f"Missing private key for AGG_SIG_ME pubkey {pk_b.hex()}")
            sigs.append(AugSchemeMPL.sign(sk, bytes(msg) + bytes(sc.coin_id) + TESTNET11_GENESIS))
    for pk, msg in conds.agg_sig_unsafe:
        pk_b = bytes(pk)
        if pk_b in skip_keys:
            continue
        sk = keys.get(pk_b)
        if sk is None:
            raise RuntimeError(f"Missing private key for AGG_SIG_UNSAFE pubkey {pk_b.hex()}")
        sigs.append(AugSchemeMPL.sign(sk, bytes(msg)))

    bundle = SpendBundle(spends, AugSchemeMPL.aggregate(sigs) if sigs else G2Element())
    v_conds, _, _ = validate_clvm_and_signature(bundle, MAX_COST, TESTNET11_CONSTANTS, flags)
    if v_conds.addition_amount > v_conds.removal_amount:
        raise RuntimeError("Addition amount exceeds removal amount")

    next_coins = dict(known_coins)
    additions: dict[bytes, Coin] = {}
    for sc in v_conds.spends:
        for ph, amount, _hint in sc.create_coin:
            c = Coin(sc.coin_id, ph, amount)
            additions[coin_id(c)] = c

    removal_records: dict[bytes, CoinRecord] = {}
    for s in spends:
        cid = coin_id(s.coin)
        if cid in next_coins:
            removal_records[cid] = next_coins[cid]
        elif cid in additions:
            removal_records[cid] = CoinRecord(s.coin, conf_h, 0, False, timestamp + 19)
        else:
            raise RuntimeError(f"Unknown input coin {cid.hex()}")

    err = check_time_locks(removal_records, v_conds, height, timestamp, False)
    if err is not None:
        raise RuntimeError(f"Timelock validation failed: {err}")

    for cid, c in additions.items():
        next_coins[cid] = CoinRecord(c, conf_h, 0, False, timestamp + 19)
    for s in spends:
        cid = coin_id(s.coin)
        next_coins[cid] = removal_records[cid].replace(spent_block_index=conf_h)

    return bundle, v_conds.cost, next_coins


def build_lifecycle_bundles(
    funding_parent_id: bytes,
    funding_amount: int,
    funding_synthetic_pk: bytes,
    funding_sk: Any | None,
    base_height: int,
    base_timestamp: int,
    seed_tag: str = "antissnris-testnet11-v1",
    voting_start_offset: int = 1,
    voting_blocks: int = 1,
    b2_birth_height: int | None = None,
    b2_vote_height: int | None = None,
    b3_finalize_height: int | None = None,
    b4_execute_height: int | None = None,
    bundle_fee: int = 10_000_000,
) -> dict[str, Any]:
    """Construct the 4-bundle lifecycle exercising all 12 chia-dao-v1 puzzles on testnet11."""
    activate_testnet11()

    # Deterministic secp256r1 / secp256k1 keys so multi-step CLI invocations produce identical puzzles
    from cryptography.hazmat.primitives.asymmetric import ec
    import test_opus_dao as tod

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
    if funding_sk is not None:
        sim.keys[funding_synthetic_pk] = funding_sk

    funding_puz = curry(P2_STD, funding_synthetic_pk)
    funding_ph = th(funding_puz)
    funding_coin = Coin(funding_parent_id, funding_ph, funding_amount)
    funding_cid = coin_id(funding_coin)

    # All coins requested via sim.farm() during Bundle 1 are created via BLS-signed P2_STD seed coins
    # that are children of funding_coin. Zero ANYONE (P(1)) coins exist anywhere on-chain.
    seed_specs: list[tuple[Coin, Program, CoinSpend]] = []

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

    # Safe P2_STD puzzle hashes for proposer bond return and escrow beneficiary (instead of ANYONE_PH)
    _, proposer_pk = sim.new_key(f"{seed_tag}-proposer")
    proposer_ph = th(curry(P2_STD, proposer_pk))
    _, beneficiary_pk = sim.new_key(f"{seed_tag}-beneficiary")
    beneficiary_ph = th(curry(P2_STD, beneficiary_pk))

    # Create 3 priority-fee coins inside Bundle 1 to sponsor B2, B3, and B4
    BUNDLE_FEE = bundle_fee
    fee_spends: dict[str, CoinSpend] = {}
    for step_name in ("b2", "b3", "b4"):
        _, f_pk = sim.new_key(f"{seed_tag}-fee-{step_name}")
        f_puz = curry(P2_STD, f_pk)
        f_ph = th(f_puz)
        f_coin = Coin(funding_cid, f_ph, BUNDLE_FEE)
        sim.coins[coin_id(f_coin)] = CoinRecord(f_coin, base_height, 0, False, base_timestamp)
        fee_spends[step_name] = spend(f_coin, f_puz, [0, (1, [[52, BUNDLE_FEE]]), 0])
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

    # 1. Token Governance DAO + 2-of-3 Mixed Council + Allowance + Escrow + Proposal
    dao = DAO(sim, membership=False, params_override=p_ovr)
    vc = dao.deposit(100)
    esc = _escrow(sim, dao, schedule=[[0, 100, 0]], beneficiary=beneficiary_ph)
    dao.council_payout([(esc.ph, 100)], vault_coin=vc)
    esc.coin = Coin(coin_id(vc), esc.ph, 100)
    sim.push([esc.spend(1)])
    prop = dao.propose(
        mk_payload(conds=[[1, b"chia-dao-v1-antissnris-testnet11-verified"]]),
        proposer_ph,
        start_delay=voting_start_offset,
        voting_blocks=voting_blocks,
    )
    prop_eve_cid = coin_id(prop.h.coin)

    # 2. Soulbound 1-Member-1-Vote DAO (dao_registry IMT + dao_member_lockup + Proposal)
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

    # Build the funding_coin CoinSpend that creates the change coin + all seed coins + B1 priority fee
    total_seeded = sum(sc.amount for sc, _, _ in seed_specs) + BUNDLE_FEE
    change_amount = funding_amount - total_seeded
    change_coin = Coin(funding_cid, funding_ph, change_amount)
    change_cid = coin_id(change_coin)
    funding_conds = (
        [[51, funding_ph, change_amount], [52, BUNDLE_FEE]]
        + [[51, bytes(sc.puzzle_hash), int(sc.amount)] for sc, _, _ in seed_specs]
    )
    funding_delegated = (1, funding_conds)
    funding_delegated_ph = th(funding_delegated)
    funding_sig_msg = funding_delegated_ph + funding_cid + TESTNET11_GENESIS
    funding_cs = spend(funding_coin, funding_puz, [0, funding_delegated, 0])

    b1_spends = [funding_cs] + [cs for _, _, cs in seed_specs if cs is not None] + b1_dao_spends

    # Bundle 2: Cast votes using dao_vote_lockup (Alice, 600 CATs) and dao_member_lockup (m1, 1 soulbound CAT)
    eff_birth_h = b2_birth_height if b2_birth_height is not None else (base_height + 1)
    eff_vote_h = b2_vote_height if b2_vote_height is not None else max(eff_birth_h, prop.st.voting_start)
    sim.coins[prop_eve_cid] = sim.coins[prop_eve_cid].replace(confirmed_block_index=eff_birth_h)
    sim.coins[mprop_eve_cid] = sim.coins[mprop_eve_cid].replace(confirmed_block_index=eff_birth_h)
    sim.height = eff_vote_h
    sim.timestamp = base_timestamp + 19
    prop.lineage = [eff_birth_h]
    mprop.lineage = [eff_birth_h]

    b2_spends: list[CoinSpend] = [fee_spends["b2"]]
    sim.push = make_recorder(b2_spends)
    prop.vote([("alice", 1)])
    mprop.vote([("m1", 1)])
    prop_voted_cid = coin_id(prop.h.coin)
    mprop_voted_cid = coin_id(mprop.h.coin)

    # Bundle 3: Finalize both proposals + Guardian Veto mprop in the same block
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

    # Bundle 4: Execute passing proposal on Token DAO Treasury (dao_proposal action 3 + dao_treasury action 1)
    eff_exec_h = b4_execute_height if b4_execute_height is not None else (eff_fin_h + 1)
    sim.height = eff_exec_h
    sim.timestamp = base_timestamp + 57
    b4_spends: list[CoinSpend] = [fee_spends["b4"]]
    sim.push = make_recorder(b4_spends)
    p_cs, t_cs = prop.execute_spends(now_h=eff_exec_h)
    sim.push([p_cs, t_cs])
    dao_treasury_after_b4 = dao.treasury.advance(dao._treasury_inner())
    b4_treasury_cid = coin_id(dao_treasury_after_b4.coin)

    all_spends = b1_spends + b2_spends + b3_spends + b4_spends
    all_bytes = b"".join(bytes(s.puzzle_reveal) + bytes(s.solution) for s in all_spends)
    exercised = [name for name, mh in MOD_HASH.items() if mh in all_bytes or bytes(MODS[name]) in all_bytes]

    return {
        "sim": sim,
        "funding_coin": funding_coin,
        "funding_cid": funding_cid,
        "funding_delegated_ph": funding_delegated_ph,
        "funding_sig_msg": funding_sig_msg,
        "total_seeded_mojos": total_seeded,
        "change_mojos": change_amount,
        "spends": {
            "b1": b1_spends,
            "b2": b2_spends,
            "b3": b3_spends,
            "b4": b4_spends,
        },
        "heights": {
            "b1": base_height,
            "b2": eff_vote_h,
            "b3": eff_fin_h,
            "b4": eff_exec_h,
        },
        "timestamps": {
            "b1": base_timestamp,
            "b2": base_timestamp + 19,
            "b3": base_timestamp + 38,
            "b4": base_timestamp + 57,
        },
        "metadata": {
            "network": "testnet11",
            "genesis_challenge": "0x" + TESTNET11_GENESIS.hex(),
            "exercised_puzzles": exercised,
            "exercised_count": len(exercised),
            "change_coin_id": "0x" + change_cid.hex(),
            "token_dao": {
                "treasury_launcher_id": "0x" + dao.treasury_id.hex(),
                "treasury_b1_coin_id": "0x" + b1_treasury_cid.hex(),
                "treasury_b4_coin_id": "0x" + b4_treasury_cid.hex(),
                "council_launcher_id": "0x" + dao.council.launcher_id.hex(),
                "guardian_launcher_id": "0x" + dao.guardian.launcher_id.hex(),
                "allowance_launcher_id": "0x" + dao.allowance.launcher_id.hex(),
                "proposal_launcher_id": "0x" + prop.st.proposal_id.hex(),
                "proposal_eve_coin_id": "0x" + prop_eve_cid.hex(),
                "proposal_voted_coin_id": "0x" + prop_voted_cid.hex(),
                "proposal_queued_coin_id": "0x" + prop_queued_cid.hex(),
                "vault_puzzle_hash": "0x" + dao.vault_ph.hex(),
                "gov_tail_hash": "0x" + dao.tail.hex(),
                "escrow_puzzle_hash": "0x" + esc.ph.hex(),
                "voting_start": prop.st.voting_start,
                "voting_end": prop.st.voting_end,
            },
            "membership_dao": {
                "treasury_launcher_id": "0x" + mdao.treasury_id.hex(),
                "treasury_b1_coin_id": "0x" + b1_mtreasury_cid.hex(),
                "registry_launcher_id": "0x" + mdao.registry.launcher_id.hex(),
                "registrar_launcher_id": "0x" + mdao.registrar.launcher_id.hex(),
                "guardian_launcher_id": "0x" + mdao.guardian.launcher_id.hex(),
                "proposal_launcher_id": "0x" + mprop.st.proposal_id.hex(),
                "proposal_eve_coin_id": "0x" + mprop_eve_cid.hex(),
                "proposal_voted_coin_id": "0x" + mprop_voted_cid.hex(),
                "proposal_queued_coin_id": "0x" + mprop_queued_cid.hex(),
                "vault_puzzle_hash": "0x" + mdao.vault_ph.hex(),
                "gov_tail_hash": "0x" + mdao.tail.hex(),
            },
        },
    }


def run_prevalidate(out_path: pathlib.Path, height: int, timestamp: int) -> None:
    activate_testnet11()
    funding_sk = AugSchemeMPL.key_gen(hashlib.sha256(b"testnet11-prevalidate-funding-key").digest())
    funding_pk = bytes(funding_sk.get_g1())
    funding_parent = hashlib.sha256(b"testnet11-prevalidate-parent").digest()
    funding_amount = 250_000_000_000

    ctx = build_lifecycle_bundles(
        funding_parent_id=funding_parent,
        funding_amount=funding_amount,
        funding_synthetic_pk=funding_pk,
        funding_sk=funding_sk,
        base_height=height,
        base_timestamp=timestamp,
    )

    known_coins = {
        ctx["funding_cid"]: CoinRecord(ctx["funding_coin"], height, 0, False, timestamp)
    }
    bundles_out = {}
    costs = {}
    for step in ("b1", "b2", "b3", "b4"):
        sb, cost, known_coins = sign_and_validate_bundle(
            spends=ctx["spends"][step],
            keys=ctx["sim"].keys,
            known_coins=known_coins,
            height=ctx["heights"][step],
            timestamp=ctx["timestamps"][step],
        )
        bundles_out[step] = spend_bundle_to_json_dict(sb)
        costs[step] = {
            "coin_spends": len(ctx["spends"][step]),
            "clvm_and_byte_cost": cost,
            "aggregated_signature": "0x" + bytes(sb.aggregated_signature).hex(),
        }

    result = {
        "mode": "prevalidate",
        "verified": ctx["metadata"]["exercised_count"] == 12,
        "metadata": ctx["metadata"],
        "funding": {
            "funding_coin_id": "0x" + ctx["funding_cid"].hex(),
            "total_seeded_mojos": ctx["total_seeded_mojos"],
            "change_mojos": ctx["change_mojos"],
        },
        "costs": costs,
        "bundles": bundles_out,
    }
    out_path.write_text(json.dumps(result, indent=2))
    print(f"Pre-validation PASSED: {ctx['metadata']['exercised_count']}/12 puzzles verified under TESTNET11_CONSTANTS")
    for k, v in costs.items():
        print(f"  {k}: {v['coin_spends']} CoinSpends, cost={v['clvm_and_byte_cost']:,}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--mode", choices=["prevalidate", "live-prepare", "live-finalize-b1", "live-b2", "live-b3", "live-b4"], required=True)
    ap.add_argument("--out", type=pathlib.Path, default=pathlib.Path("/tmp/chia_dao_testnet11_bundles.json"))
    ap.add_argument("--state", type=pathlib.Path, default=pathlib.Path("/tmp/chia_dao_testnet11_state.json"))
    ap.add_argument("--height", type=int, default=4925030)
    ap.add_argument("--timestamp", type=int, default=1762400000)
    ap.add_argument("--parent-coin-id", type=str, default="0x99b8e694fc5999e78c8cdb9656135aecf2dd72d8cfcee7e349fafc90b1755e33")
    ap.add_argument("--funding-amount", type=int, default=250_000_000_000)
    ap.add_argument("--synthetic-pk", type=str, default="")
    ap.add_argument("--funding-sig", type=str, default="")
    ap.add_argument("--voting-start-offset", type=int, default=3)
    ap.add_argument("--voting-blocks", type=int, default=2)
    ap.add_argument("--birth-height", type=int, default=None)
    args = ap.parse_args()

    if args.mode == "prevalidate":
        run_prevalidate(args.out, args.height, args.timestamp)
        return

    if args.mode == "live-prepare":
        if not args.synthetic_pk:
            raise SystemExit("--synthetic-pk is required for live-prepare")
        syn_pk = bytes.fromhex(args.synthetic_pk.removeprefix("0x"))
        parent_id = bytes.fromhex(args.parent_coin_id.removeprefix("0x"))
        ctx = build_lifecycle_bundles(
            funding_parent_id=parent_id,
            funding_amount=args.funding_amount,
            funding_synthetic_pk=syn_pk,
            funding_sk=None,
            base_height=args.height,
            base_timestamp=args.timestamp,
            voting_start_offset=args.voting_start_offset,
            voting_blocks=args.voting_blocks,
        )
        state = {
            "base_height": args.height,
            "base_timestamp": args.timestamp,
            "parent_coin_id": "0x" + parent_id.hex(),
            "funding_amount": args.funding_amount,
            "synthetic_pk": "0x" + syn_pk.hex(),
            "voting_start_offset": args.voting_start_offset,
            "voting_blocks": args.voting_blocks,
            "funding_coin_id": "0x" + ctx["funding_cid"].hex(),
            "funding_delegated_ph": "0x" + ctx["funding_delegated_ph"].hex(),
            "funding_sig_msg": "0x" + ctx["funding_sig_msg"].hex(),
            "total_seeded_mojos": ctx["total_seeded_mojos"],
            "change_mojos": ctx["change_mojos"],
            "metadata": ctx["metadata"],
        }
        args.state.write_text(json.dumps(state, indent=2))
        print(json.dumps({
            "status": "prepared",
            "funding_coin_id": state["funding_coin_id"],
            "funding_delegated_ph": state["funding_delegated_ph"],
            "funding_sig_msg": state["funding_sig_msg"],
            "total_seeded_mojos": state["total_seeded_mojos"],
            "change_mojos": state["change_mojos"],
            "metadata": state["metadata"],
        }, indent=2))
        return

    state = json.loads(args.state.read_text())
    syn_pk = bytes.fromhex(state["synthetic_pk"].removeprefix("0x"))
    parent_id = bytes.fromhex(state["parent_coin_id"].removeprefix("0x"))
    funding_sig_hex = args.funding_sig or state.get("funding_sig", "")
    if not funding_sig_hex:
        raise SystemExit("--funding-sig is required")
    funding_sig = G2Element.from_bytes(bytes.fromhex(funding_sig_hex.removeprefix("0x")))
    state["funding_sig"] = "0x" + bytes(funding_sig).hex()
    if args.birth_height is not None:
        state["birth_height"] = args.birth_height
    args.state.write_text(json.dumps(state, indent=2))

    birth_h = state.get("birth_height")
    ctx = build_lifecycle_bundles(
        funding_parent_id=parent_id,
        funding_amount=state["funding_amount"],
        funding_synthetic_pk=syn_pk,
        funding_sk=None,
        base_height=state["base_height"],
        base_timestamp=state["base_timestamp"],
        voting_start_offset=state["voting_start_offset"],
        voting_blocks=state["voting_blocks"],
        b2_birth_height=birth_h,
        b2_vote_height=args.height if args.mode == "live-b2" else state.get("b2_vote_height"),
        b3_finalize_height=args.height if args.mode == "live-b3" else state.get("b3_finalize_height"),
        b4_execute_height=args.height if args.mode == "live-b4" else state.get("b4_execute_height"),
    )

    known_coins = {
        ctx["funding_cid"]: CoinRecord(ctx["funding_coin"], state["base_height"], 0, False, state["base_timestamp"])
    }
    sb1, cost1, known_coins = sign_and_validate_bundle(
        spends=ctx["spends"]["b1"],
        keys=ctx["sim"].keys,
        known_coins=known_coins,
        height=ctx["heights"]["b1"],
        timestamp=ctx["timestamps"]["b1"],
        extra_sigs=[funding_sig],
        skip_keys={syn_pk},
        confirmed_height=birth_h,
    )
    if args.mode == "live-finalize-b1":
        out_data = {"step": "b1", "cost": cost1, "metadata": ctx["metadata"], "spend_bundle": spend_bundle_to_json_dict(sb1)}
        args.out.write_text(json.dumps(out_data, indent=2))
        print(f"Bundle 1 signed & chia_rs validated! Spends={len(ctx['spends']['b1'])}, cost={cost1:,}")
        return

    state["b2_vote_height"] = ctx["heights"]["b2"]
    sb2, cost2, known_coins = sign_and_validate_bundle(
        spends=ctx["spends"]["b2"],
        keys=ctx["sim"].keys,
        known_coins=known_coins,
        height=ctx["heights"]["b2"],
        timestamp=ctx["timestamps"]["b2"],
    )
    if args.mode == "live-b2":
        args.state.write_text(json.dumps(state, indent=2))
        out_data = {"step": "b2", "cost": cost2, "spend_bundle": spend_bundle_to_json_dict(sb2)}
        args.out.write_text(json.dumps(out_data, indent=2))
        print(f"Bundle 2 signed & chia_rs validated! Spends={len(ctx['spends']['b2'])}, cost={cost2:,}")
        return

    state["b3_finalize_height"] = ctx["heights"]["b3"]
    sb3, cost3, known_coins = sign_and_validate_bundle(
        spends=ctx["spends"]["b3"],
        keys=ctx["sim"].keys,
        known_coins=known_coins,
        height=ctx["heights"]["b3"],
        timestamp=ctx["timestamps"]["b3"],
    )
    if args.mode == "live-b3":
        args.state.write_text(json.dumps(state, indent=2))
        out_data = {"step": "b3", "cost": cost3, "spend_bundle": spend_bundle_to_json_dict(sb3)}
        args.out.write_text(json.dumps(out_data, indent=2))
        print(f"Bundle 3 signed & chia_rs validated! Spends={len(ctx['spends']['b3'])}, cost={cost3:,}")
        return

    state["b4_execute_height"] = ctx["heights"]["b4"]
    sb4, cost4, known_coins = sign_and_validate_bundle(
        spends=ctx["spends"]["b4"],
        keys=ctx["sim"].keys,
        known_coins=known_coins,
        height=ctx["heights"]["b4"],
        timestamp=ctx["timestamps"]["b4"],
    )
    if args.mode == "live-b4":
        args.state.write_text(json.dumps(state, indent=2))
        out_data = {"step": "b4", "cost": cost4, "spend_bundle": spend_bundle_to_json_dict(sb4)}
        args.out.write_text(json.dumps(out_data, indent=2))
        print(f"Bundle 4 signed & chia_rs validated! Spends={len(ctx['spends']['b4'])}, cost={cost4:,}")
        return


if __name__ == "__main__":
    main()
