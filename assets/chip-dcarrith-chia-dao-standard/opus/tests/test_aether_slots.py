#!/usr/bin/env python3
"""Differential & adversarial chia_rs MEMPOOL_MODE consensus tests for the daether.to
(DAETHER-CDN-v1.0) 0-mojo Mirror Slot & Action-Layer Registry suite across BOTH:
  1. Rue v0.13.1 (`rue/dist/aether_*.clsp.hex`)
  2. Opus Chialisp 26 (`opus/aether_*.clsp.hex`)
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import sys
from typing import Any

HERE_TESTS = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE_TESTS))

from chia_rs import (  # noqa: E402
    AugSchemeMPL,
    Coin,
    CoinRecord,
    CoinSpend,
    G2Element,
    MEMPOOL_MODE,
    Program,
    SpendBundle,
    check_time_locks,
    get_conditions_from_spendbundle,
    get_flags_for_height_and_constants,
    validate_clvm_and_signature,
)
from opus_dao_sim import (  # noqa: E402
    ANYONE,
    CONSTANTS,
    LAUNCHER_HASH,
    MAINNET_GENESIS,
    MAX_COST,
    P,
    canonical,
    coin_id,
    curry,
)

OPUS_DIR = HERE_TESTS.parent
RUE_DIR = OPUS_DIR.parent / "rue"
BLUE_DIR = OPUS_DIR.parent / "blue"
SINGLETON_TOP = canonical("SINGLETON_TOP_LAYER_V1_1")
SINGLETON_MOD_HASH = bytes(SINGLETON_TOP.get_tree_hash())
CAT_PROG = canonical("CAT_PUZZLE")
CAT_MOD_HASH = bytes(CAT_PROG.get_tree_hash())
FLAGS = get_flags_for_height_and_constants(5_000_000, CONSTANTS) | MEMPOOL_MODE


def sha(*parts: bytes) -> bytes:
    h = hashlib.sha256()
    for p in parts:
        h.update(p)
    return h.digest()


def int_bytes(v: int) -> bytes:
    if v == 0:
        return b""
    bl = (v.bit_length() + 8) // 8
    b = v.to_bytes(bl, "big", signed=True)
    while len(b) > 1 and b[0] == 0 and (b[1] & 0x80) == 0:
        b = b[1:]
    return b


def mk_slot_data(
    counter: int,
    key: bytes,
    left_k: bytes | None,
    right_k: bytes | None,
    exp: int,
    op_ph: bytes,
    bond: int,
    ep_hash: bytes,
) -> Program:
    return P([counter, key, left_k, right_k, exp, op_ph, bond, ep_hash])


def singleton_full_puzzle(launcher_id: bytes, inner_puzzle: Program) -> Program:
    s_struct = (SINGLETON_MOD_HASH, (launcher_id, LAUNCHER_HASH))
    return curry(SINGLETON_TOP, s_struct, inner_puzzle)


def lineage_proof_for(parent_coin: Coin, parent_inner_ph: bytes) -> Program:
    return P([parent_coin.parent_coin_info, parent_inner_ph, parent_coin.amount])


def build_action_merkle() -> tuple[bytes, dict[int, Any]]:
    leaves = {
        aid: sha(b"\x01", sha(b"aether-action-v1", int_bytes(aid)))
        for aid in (1, 2, 3, 4)
    }
    b12 = sha(b"\x02", leaves[1], leaves[2])
    b34 = sha(b"\x02", leaves[3], leaves[4])
    root = sha(b"\x02", b12, b34)
    proofs = {
        1: [[0, leaves[2]], [0, b34]],
        2: [[1, leaves[1]], [0, b34]],
        3: [[0, leaves[4]], [1, b12]],
        4: [[1, leaves[3]], [1, b12]],
    }
    return root, proofs


def validate_bundle(
    spends: list[CoinSpend],
    known_coins: dict[bytes, CoinRecord],
    sigs: list[G2Element],
    height: int,
    timestamp: int,
) -> dict[bytes, CoinRecord]:
    agg = AugSchemeMPL.aggregate(sigs) if sigs else G2Element()
    sb = SpendBundle(spends, agg)
    validate_clvm_and_signature(sb, MAX_COST, CONSTANTS, FLAGS)
    conds = get_conditions_from_spendbundle(sb, MAX_COST, CONSTANTS, height)
    rem_dict = {}
    for cs in spends:
        cid = cs.coin.name()
        assert cid in known_coins and not known_coins[cid].spent, f"Unknown/spent coin {cid.hex()}"
        rem_dict[cid] = known_coins[cid]
    err = check_time_locks(rem_dict, conds, height, timestamp, False)
    assert err is None, f"Timelock failure: {err}"

    next_coins = dict(known_coins)
    for cs in spends:
        cid = cs.coin.name()
        cr = next_coins[cid]
        next_coins[cid] = CoinRecord(cr.coin, cr.confirmed_block_index, height, True, timestamp)
    for sc in conds.spends:
        for ph, amt, _memo in sc.create_coin:
            nc = Coin(sc.coin_id, ph, amt)
            next_coins[nc.name()] = CoinRecord(nc, height, 0, False, timestamp)
    return next_coins


def run_suite_lifecycle(label: str, slot_prog: Program, reg_prog: Program) -> None:
    slot_mod_hash = bytes(slot_prog.get_tree_hash())
    reg_mod_hash = bytes(reg_prog.get_tree_hash())
    action_root, action_proofs = build_action_merkle()

    sk_op1 = AugSchemeMPL.key_gen(sha(b"operator-1-seed-32-bytes-padding!"))
    pk_op1 = bytes(sk_op1.get_g1())
    sk_op2 = AugSchemeMPL.key_gen(sha(b"operator-2-seed-32-bytes-padding!"))
    pk_op2 = bytes(sk_op2.get_g1())

    reg_id = sha(b"registry-launcher-id")
    treasury_id = sha(b"treasury-launcher-id")
    aeth_tail = sha(b"aeth-cat2-tail-hash")
    arbiter_id = sha(b"arbiter-launcher-id")
    min_bond = 250_000
    min_lease = 604_800

    arbiter_inner = ANYONE
    arbiter_inner_ph = bytes(arbiter_inner.get_tree_hash())
    arbiter_full_puz = singleton_full_puzzle(arbiter_id, arbiter_inner)
    arb_prev = Coin(arbiter_id, bytes(arbiter_full_puz.get_tree_hash()), 1)
    arbiter_coin = Coin(arb_prev.name(), bytes(arbiter_full_puz.get_tree_hash()), 1)

    config_prog = P([
        reg_id, treasury_id, aeth_tail, slot_mod_hash, arbiter_id, min_bond, min_lease
    ])

    def mk_reg_inner(active_slots: int, total_bonded: int) -> Program:
        return curry(reg_prog, reg_mod_hash, config_prog, action_root, active_slots, total_bonded)

    def mk_slot_puz(store_id: bytes, sd: Program) -> Program:
        return curry(slot_prog, slot_mod_hash, reg_id, store_id, bytes(sd.get_tree_hash()))

    sentinel_store = bytes(32)
    sentinel_key = bytes(32)
    sentinel_op_ph = sha(b"sentinel-op")
    sentinel_ep = sha(b"sentinel-ep")
    sentinel_sd = mk_slot_data(1, sentinel_key, None, None, 0, sentinel_op_ph, 0, sentinel_ep)
    sentinel_puz = mk_slot_puz(sentinel_store, sentinel_sd)
    sentinel_coin = Coin(sha(b"sentinel-parent"), bytes(sentinel_puz.get_tree_hash()), 0)

    reg_inner_0 = mk_reg_inner(0, 0)
    reg_full_0 = singleton_full_puzzle(reg_id, reg_inner_0)
    reg_parent_0 = Coin(reg_id, bytes(reg_full_0.get_tree_hash()), 1)
    reg_coin_0 = Coin(reg_parent_0.name(), bytes(reg_full_0.get_tree_hash()), 1)

    known: dict[bytes, CoinRecord] = {
        c.name(): CoinRecord(c, 100, 0, False, 1_700_000_000)
        for c in (sentinel_coin, reg_coin_0, arbiter_coin)
    }

    store_1 = sha(b"dbrain-primary-store")
    key_high = bytes([0xcc]) + sha(b"mirror-high")[1:]
    key_mid = bytes([0x66]) + sha(b"mirror-mid")[1:]
    assert sentinel_key < key_mid < key_high

    now_1 = 1_700_001_000
    exp_high = now_1 + min_lease
    op1_ph = sha(b"op1-ph")
    ep1 = sha(b"https://m1.daether.to")

    # 1. ACT_REGISTER tail (`sentinel -> key_high`, 0-mojo Slot coin!)
    sd_high_1 = mk_slot_data(1, key_high, sentinel_key, None, exp_high, op1_ph, min_bond, ep1)
    sentinel_sd_2 = mk_slot_data(2, sentinel_key, None, key_high, 0, sentinel_op_ph, 0, sentinel_ep)

    reg_args_1 = [
        [sentinel_coin.name(), sentinel_store, sentinel_sd],
        None,
        store_1,
        sd_high_1,
        pk_op1,
        now_1,
    ]
    reg_sol_1 = P([
        lineage_proof_for(reg_parent_0, bytes(reg_inner_0.get_tree_hash())),
        1,
        [1, 1, action_proofs[1], reg_args_1],
    ])
    sentinel_sol_1 = P([
        bytes(reg_inner_0.get_tree_hash()),
        bytes(sentinel_sd_2.get_tree_hash()),
        sentinel_sd_2,
        sentinel_op_ph,
    ])
    sig_msg_1 = sha(b"aether-register-v1", store_1, bytes(sd_high_1.get_tree_hash()))
    sig_1 = AugSchemeMPL.sign(sk_op1, sig_msg_1 + reg_coin_0.name() + MAINNET_GENESIS)

    known = validate_bundle(
        [
            CoinSpend(reg_coin_0, reg_full_0, reg_sol_1),
            CoinSpend(sentinel_coin, sentinel_puz, sentinel_sol_1),
        ],
        known,
        [sig_1],
        height=105,
        timestamp=now_1 + 10,
    )

    reg_inner_1 = mk_reg_inner(1, min_bond)
    reg_full_1 = singleton_full_puzzle(reg_id, reg_inner_1)
    reg_coin_1 = Coin(reg_coin_0.name(), bytes(reg_full_1.get_tree_hash()), 1)
    sentinel_puz_2 = mk_slot_puz(sentinel_store, sentinel_sd_2)
    sentinel_coin_2 = Coin(sentinel_coin.name(), bytes(sentinel_puz_2.get_tree_hash()), 0)
    high_puz_1 = mk_slot_puz(store_1, sd_high_1)
    high_coin_1 = Coin(reg_coin_0.name(), bytes(high_puz_1.get_tree_hash()), 0)
    assert high_coin_1.name() in known

    # 2. ACT_REGISTER middle (`sentinel -> key_mid -> key_high`)
    now_2 = now_1 + 100
    exp_mid = now_2 + min_lease
    op2_ph = sha(b"op2-ph")
    ep2 = sha(b"https://m2.daether.to")
    bond_mid = 300_000

    sd_mid_1 = mk_slot_data(1, key_mid, sentinel_key, key_high, exp_mid, op2_ph, bond_mid, ep2)
    sentinel_sd_3 = mk_slot_data(3, sentinel_key, None, key_mid, 0, sentinel_op_ph, 0, sentinel_ep)
    sd_high_2 = mk_slot_data(2, key_high, key_mid, None, exp_high, op1_ph, min_bond, ep1)

    reg_args_2 = [
        [sentinel_coin_2.name(), sentinel_store, sentinel_sd_2],
        [high_coin_1.name(), store_1, sd_high_1],
        store_1,
        sd_mid_1,
        pk_op2,
        now_2,
    ]
    reg_sol_2 = P([
        lineage_proof_for(reg_coin_0, bytes(reg_inner_0.get_tree_hash())),
        1,
        [1, 1, action_proofs[1], reg_args_2],
    ])
    sentinel_sol_2 = P([
        bytes(reg_inner_1.get_tree_hash()),
        bytes(sentinel_sd_3.get_tree_hash()),
        sentinel_sd_3,
        sentinel_op_ph,
    ])
    high_sol_2 = P([
        bytes(reg_inner_1.get_tree_hash()),
        bytes(sd_high_2.get_tree_hash()),
        sd_high_2,
        op1_ph,
    ])
    sig_msg_2 = sha(b"aether-register-v1", store_1, bytes(sd_mid_1.get_tree_hash()))
    sig_2 = AugSchemeMPL.sign(sk_op2, sig_msg_2 + reg_coin_1.name() + MAINNET_GENESIS)

    known = validate_bundle(
        [
            CoinSpend(reg_coin_1, reg_full_1, reg_sol_2),
            CoinSpend(sentinel_coin_2, sentinel_puz_2, sentinel_sol_2),
            CoinSpend(high_coin_1, high_puz_1, high_sol_2),
        ],
        known,
        [sig_2],
        height=110,
        timestamp=now_2 + 10,
    )

    reg_inner_2 = mk_reg_inner(2, min_bond + bond_mid)
    reg_full_2 = singleton_full_puzzle(reg_id, reg_inner_2)
    reg_coin_2 = Coin(reg_coin_1.name(), bytes(reg_full_2.get_tree_hash()), 1)
    sentinel_puz_3 = mk_slot_puz(sentinel_store, sentinel_sd_3)
    sentinel_coin_3 = Coin(sentinel_coin_2.name(), bytes(sentinel_puz_3.get_tree_hash()), 0)
    mid_puz_1 = mk_slot_puz(store_1, sd_mid_1)
    mid_coin_1 = Coin(reg_coin_1.name(), bytes(mid_puz_1.get_tree_hash()), 0)
    high_puz_2 = mk_slot_puz(store_1, sd_high_2)
    high_coin_2 = Coin(high_coin_1.name(), bytes(high_puz_2.get_tree_hash()), 0)

    # 3. ACT_HEARTBEAT on `key_high`
    exp_high_ext = exp_high + min_lease
    ep1_rot = sha(b"https://m1-quic.daether.to")
    por_acc = sha(b"signage-point-epoch-1-por-root")
    sd_high_3 = mk_slot_data(3, key_high, key_mid, None, exp_high_ext, op1_ph, min_bond, ep1_rot)

    hb_args = [
        [high_coin_2.name(), store_1, sd_high_2],
        exp_high_ext,
        ep1_rot,
        por_acc,
        pk_op1,
    ]
    reg_sol_3 = P([
        lineage_proof_for(reg_coin_1, bytes(reg_inner_1.get_tree_hash())),
        1,
        [1, 2, action_proofs[2], hb_args],
    ])
    high_sol_3 = P([
        bytes(reg_inner_2.get_tree_hash()),
        bytes(sd_high_3.get_tree_hash()),
        sd_high_3,
        op1_ph,
    ])
    hb_msg = sha(b"aether-heartbeat-v1", key_high, int_bytes(exp_high_ext), ep1_rot, por_acc)
    sig_3 = AugSchemeMPL.sign(sk_op1, hb_msg + reg_coin_2.name() + MAINNET_GENESIS)

    known = validate_bundle(
        [
            CoinSpend(reg_coin_2, reg_full_2, reg_sol_3),
            CoinSpend(high_coin_2, high_puz_2, high_sol_3),
        ],
        known,
        [sig_3],
        height=120,
        timestamp=now_2 + 500,
    )

    reg_coin_3 = Coin(reg_coin_2.name(), bytes(reg_full_2.get_tree_hash()), 1)
    high_puz_3 = mk_slot_puz(store_1, sd_high_3)
    high_coin_3 = Coin(high_coin_2.name(), bytes(high_puz_3.get_tree_hash()), 0)

    # 4. Adversarial: Premature EXPIRE_RECLAIM before `exp_mid` MUST FAIL
    sentinel_sd_4 = mk_slot_data(4, sentinel_key, None, key_high, 0, sentinel_op_ph, 0, sentinel_ep)
    sd_high_4 = mk_slot_data(4, key_high, sentinel_key, None, exp_high_ext, op1_ph, min_bond, ep1_rot)

    evict_mid_args = [
        [sentinel_coin_3.name(), sentinel_store, sentinel_sd_3],
        [mid_coin_1.name(), store_1, sd_mid_1],
        [high_coin_3.name(), store_1, sd_high_3],
        None,
        None,
        None,
    ]
    reg_sol_4 = P([
        lineage_proof_for(reg_coin_2, bytes(reg_inner_2.get_tree_hash())),
        1,
        [1, 3, action_proofs[3], evict_mid_args],
    ])
    sentinel_sol_4 = P([
        bytes(reg_inner_2.get_tree_hash()),
        bytes(sentinel_sd_4.get_tree_hash()),
        sentinel_sd_4,
        sentinel_op_ph,
    ])
    mid_sol_4 = P([bytes(reg_inner_2.get_tree_hash()), None, None, op2_ph])
    high_sol_4 = P([
        bytes(reg_inner_2.get_tree_hash()),
        bytes(sd_high_4.get_tree_hash()),
        sd_high_4,
        op1_ph,
    ])

    premature_failed = False
    try:
        validate_bundle(
            [
                CoinSpend(reg_coin_3, reg_full_2, reg_sol_4),
                CoinSpend(sentinel_coin_3, sentinel_puz_3, sentinel_sol_4),
                CoinSpend(mid_coin_1, mid_puz_1, mid_sol_4),
                CoinSpend(high_coin_3, high_puz_3, high_sol_4),
            ],
            known,
            [],
            height=130,
            timestamp=exp_mid - 1,
        )
    except AssertionError:
        premature_failed = True
    assert premature_failed, "Premature EXPIRE_RECLAIM should have failed timelock!"

    # 5. ACT_EXPIRE_RECLAIM at `timestamp == exp_mid`
    known = validate_bundle(
        [
            CoinSpend(reg_coin_3, reg_full_2, reg_sol_4),
            CoinSpend(sentinel_coin_3, sentinel_puz_3, sentinel_sol_4),
            CoinSpend(mid_coin_1, mid_puz_1, mid_sol_4),
            CoinSpend(high_coin_3, high_puz_3, high_sol_4),
        ],
        known,
        [],
        height=500,
        timestamp=exp_mid,
    )

    reg_inner_4 = mk_reg_inner(1, min_bond)
    reg_full_4 = singleton_full_puzzle(reg_id, reg_inner_4)
    reg_coin_4 = Coin(reg_coin_3.name(), bytes(reg_full_4.get_tree_hash()), 1)
    sentinel_puz_4 = mk_slot_puz(sentinel_store, sentinel_sd_4)
    sentinel_coin_4 = Coin(sentinel_coin_3.name(), bytes(sentinel_puz_4.get_tree_hash()), 0)
    high_puz_4 = mk_slot_puz(store_1, sd_high_4)
    high_coin_4 = Coin(high_coin_3.name(), bytes(high_puz_4.get_tree_hash()), 0)

    # 6. ACT_SLASH_FRAUD via 0x12 Arbiter message
    healer_ph = sha(b"bisect-healer-bounty-ph")
    fp_root = sha(b"corrupted-chunk-merkle-bisect-proof")
    sentinel_sd_5 = mk_slot_data(5, sentinel_key, None, None, 0, sentinel_op_ph, 0, sentinel_ep)

    slash_args = [
        [sentinel_coin_4.name(), sentinel_store, sentinel_sd_4],
        [high_coin_4.name(), store_1, sd_high_4],
        None,
        arbiter_inner_ph,
        healer_ph,
        fp_root,
    ]
    reg_sol_5 = P([
        lineage_proof_for(reg_coin_3, bytes(reg_inner_2.get_tree_hash())),
        1,
        [1, 4, action_proofs[4], slash_args],
    ])
    sentinel_sol_5 = P([
        bytes(reg_inner_4.get_tree_hash()),
        bytes(sentinel_sd_5.get_tree_hash()),
        sentinel_sd_5,
        sentinel_op_ph,
    ])
    high_sol_5 = P([bytes(reg_inner_4.get_tree_hash()), None, None, healer_ph])

    slash_msg = sha(b"aether-slash-v1", key_high, healer_ph, fp_root)
    # ANYONE = P(1), so its solution IS directly the list of conditions!
    arbiter_conds = [
        [51, arbiter_inner_ph, 1],
        [66, 0x12, slash_msg, bytes(reg_full_4.get_tree_hash())],
    ]
    arbiter_sol = P([
        lineage_proof_for(arb_prev, arbiter_inner_ph),
        1,
        arbiter_conds,
    ])

    known = validate_bundle(
        [
            CoinSpend(reg_coin_4, reg_full_4, reg_sol_5),
            CoinSpend(sentinel_coin_4, sentinel_puz_4, sentinel_sol_5),
            CoinSpend(high_coin_4, high_puz_4, high_sol_5),
            CoinSpend(arbiter_coin, arbiter_full_puz, arbiter_sol),
        ],
        known,
        [],
        height=510,
        timestamp=exp_mid + 60,
    )

    sentinel_puz_5 = mk_slot_puz(sentinel_store, sentinel_sd_5)
    sentinel_coin_5 = Coin(sentinel_coin_4.name(), bytes(sentinel_puz_5.get_tree_hash()), 0)
    assert sentinel_coin_5.name() in known
    print(f"[PASS] {label}: 6-stage 0-mojo Slot lifecycle (REGISTER x2, HEARTBEAT, premature-EXPIRE reject, EXPIRE, SLASH) verified in chia_rs MEMPOOL_MODE!")


def compute_daether_constants() -> dict[str, Any]:
    rue_hashes = json.loads((RUE_DIR / "mod_hashes.json").read_text())
    opus_hashes = json.loads((OPUS_DIR / "mod_hashes.json").read_text())
    p2_dao_vault_prog = Program.fromhex((RUE_DIR / "dist" / "p2_dao_vault.clsp.hex").read_text().strip())
    dao_gov_tail_prog = Program.fromhex((RUE_DIR / "dist" / "dao_gov_tail.clsp.hex").read_text().strip())

    daether_treasury_id = coin_id(Coin(
        sha(b"daether.to:testnet11:dao_treasury:genesis:v1"),
        LAUNCHER_HASH,
        1,
    ))
    daether_registry_id = coin_id(Coin(
        sha(b"daether.to:testnet11:aether_registry_singleton:genesis:v1"),
        LAUNCHER_HASH,
        1,
    ))
    daether_arbiter_id = coin_id(Coin(
        sha(b"daether.to:testnet11:shi_arbiter_singleton:genesis:v1"),
        LAUNCHER_HASH,
        1,
    ))

    p2_vault_mod_hash = bytes.fromhex(rue_hashes["p2_dao_vault"])
    daether_vault_ph = bytes(curry(p2_dao_vault_prog, p2_vault_mod_hash, daether_treasury_id).get_tree_hash())
    aeth_cat2_asset_id = bytes(curry(dao_gov_tail_prog, daether_treasury_id, daether_vault_ph).get_tree_hash())
    daether_vault_aeth_cat_ph = bytes(
        curry(CAT_PROG, CAT_MOD_HASH, aeth_cat2_asset_id, daether_vault_ph).get_tree_hash()
    )
    action_root, _ = build_action_merkle()

    return {
        "ticker": "AETH",
        "network_name": "daether.to network",
        "aeth_cat2_asset_id": "0x" + aeth_cat2_asset_id.hex(),
        "treasury_launcher_id": "0x" + daether_treasury_id.hex(),
        "vault_inner_puzzle_hash": "0x" + daether_vault_ph.hex(),
        "vault_aeth_cat2_outer_puzzle_hash": "0x" + daether_vault_aeth_cat_ph.hex(),
        "registry_launcher_id": "0x" + daether_registry_id.hex(),
        "arbiter_launcher_id": "0x" + daether_arbiter_id.hex(),
        "action_merkle_root": "0x" + action_root.hex(),
        "min_bond_aeth_mojos": 250000,
        "min_lease_seconds": 604800,
        "genesis_supply_aeth_mojos": 100000000000,
        "rue_aether_mirror_slot_mod_hash": "0x" + rue_hashes["aether_mirror_slot"],
        "rue_aether_registry_singleton_mod_hash": "0x" + rue_hashes["aether_registry_singleton"],
        "opus_aether_mirror_slot_mod_hash": "0x" + opus_hashes["aether_mirror_slot"],
        "opus_aether_registry_singleton_mod_hash": "0x" + opus_hashes["aether_registry_singleton"],
    }


def main() -> int:
    rue_slot = Program.fromhex((RUE_DIR / "dist" / "aether_mirror_slot.clsp.hex").read_text().strip())
    rue_reg = Program.fromhex((RUE_DIR / "dist" / "aether_registry_singleton.clsp.hex").read_text().strip())
    run_suite_lifecycle("Rue v0.13.1 Suite", rue_slot, rue_reg)

    opus_slot = Program.fromhex((OPUS_DIR / "aether_mirror_slot.clsp.hex").read_text().strip())
    opus_reg = Program.fromhex((OPUS_DIR / "aether_registry_singleton.clsp.hex").read_text().strip())
    run_suite_lifecycle("Opus Chialisp 26 Suite", opus_slot, opus_reg)

    blue_slot_path = BLUE_DIR / "dist" / "aether_mirror_slot.clsp.hex"
    blue_reg_path = BLUE_DIR / "dist" / "aether_registry_singleton.clsp.hex"
    if blue_slot_path.exists() and blue_reg_path.exists():
        blue_slot = Program.fromhex(blue_slot_path.read_text().strip())
        blue_reg = Program.fromhex(blue_reg_path.read_text().strip())
        run_suite_lifecycle("Blue v0.6.0 Suite", blue_slot, blue_reg)

    print(json.dumps(compute_daether_constants(), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
