#!/usr/bin/env python3
"""
Verify the local environment and committed artifacts for the Chia DAO Standard
(`puzzles/opus` Chialisp and `puzzles/rue` Rue suites).

Modeled on `Chia-Network/chia-for-agents/examples/self_check.py`.

Checks:
  1. Python >= 3.10
  2. Core Python consensus/compiler dependencies (`chia_rs`, `clvm`, `clvm_tools_rs`, `chia_puzzles_py`, `cryptography`)
  3. Rue compiler CLI (`rue --version`, optional via `RUE_BIN` or `~/.cargo/bin/rue`)
  4. All 12 `puzzles/opus/*.clsp.hex` match `puzzles/opus/mod_hashes.json` and `puzzles/constants.json`
  5. All 12 `puzzles/rue/dist/*.clsp.hex` match `puzzles/rue/mod_hashes.json` and `puzzles/constants.json`
  6. Canonical Chia outer-layer tree hashes (`SINGLETON_TOP_LAYER_V1_1`, `SINGLETON_LAUNCHER`, `CAT_PUZZLE`, `NFT_STATE_LAYER`, `NFT_OWNERSHIP_LAYER`) match `chia_puzzles_py`

Run:
    puzzles/opus/.venv/bin/python puzzles/opus/tools/self_check.py
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

PUZZLES = [
    "dao_treasury", "dao_proposal", "dao_vote_lockup", "dao_council", "p2_dao_vault",
    "dao_vault_payout", "dao_gov_tail", "dao_mint_eve", "dao_member_lockup", "dao_allowance",
    "dao_registry", "dao_escrow", "dao_shrincs_member",
    "aether_mirror_slot", "aether_registry_singleton",
]

OPUS_DIR = Path(__file__).resolve().parent.parent
PUZZLES_ROOT = OPUS_DIR.parent
RUE_DIR = PUZZLES_ROOT / "rue"
BLUE_DIR = PUZZLES_ROOT / "blue"
CONSTANTS_PATH = PUZZLES_ROOT / "constants.json"


def check(label: str, ok: bool, detail: str = "") -> bool:
    status = "PASS" if ok else "FAIL"
    msg = f"[{status}] {label}"
    if detail:
        msg += f" ({detail})"
    print(msg)
    return ok


def main() -> int:
    all_ok = True

    v = sys.version_info
    all_ok &= check("Python >= 3.10", v >= (3, 10), f"{v.major}.{v.minor}.{v.micro}")

    for pkg in ("chia_rs", "clvm", "chialisp", "chia_puzzles_py", "cryptography"):
        try:
            mod = __import__(pkg)
            ver = mod.get_version() if hasattr(mod, "get_version") else getattr(mod, "__version__", "installed")
            all_ok &= check(f"import {pkg}", True, str(ver))
        except ImportError as exc:
            all_ok &= check(f"import {pkg}", False, str(exc))

    rue_candidates = [
        os.environ.get("RUE_BIN", ""),
        shutil.which("rue") or "",
        str(Path.home() / ".cargo" / "bin" / "rue"),
    ]
    rue_bin = next((c for c in rue_candidates if c and Path(c).is_file()), None)
    if rue_bin:
        proc = subprocess.run([rue_bin, "--help"], capture_output=True, text=True, timeout=10)
        first_line = (proc.stdout.strip().splitlines() or [rue_bin])[0]
        all_ok &= check("rue compiler CLI", proc.returncode == 0, f"{rue_bin} — {first_line}")
    else:
        all_ok &= check("rue compiler CLI", False, "not found in PATH or ~/.cargo/bin/rue")

    if not CONSTANTS_PATH.exists():
        all_ok &= check("puzzles/constants.json", False, "missing")
        return 1
    constants = json.loads(CONSTANTS_PATH.read_text())
    all_ok &= check("puzzles/constants.json loaded", True, f"suite={constants.get('suite_version')}")

    try:
        from chia_rs import Program
        import chia_puzzles_py.programs as cp

        # Verify Opus committed .clsp.hex == mod_hashes.json == constants.json
        opus_hashes = json.loads((OPUS_DIR / "mod_hashes.json").read_text())
        const_opus = constants["dao_mod_hashes"]["opus_chialisp"]
        opus_mismatches: list[str] = []
        for name in PUZZLES:
            hex_file = OPUS_DIR / f"{name}.clsp.hex"
            if not hex_file.exists():
                opus_mismatches.append(f"{name}: missing .clsp.hex")
                continue
            actual = Program.fromhex(hex_file.read_text().strip()).get_tree_hash().hex()
            if actual != opus_hashes.get(name):
                opus_mismatches.append(f"{name}: hex != mod_hashes.json")
            if f"0x{actual}" != const_opus.get(name):
                opus_mismatches.append(f"{name}: mod_hashes.json != constants.json")
        all_ok &= check(
            "Opus Chialisp 15/15 .clsp.hex == mod_hashes.json == constants.json",
            not opus_mismatches,
            "; ".join(opus_mismatches) if opus_mismatches else "15/15 verified",
        )

        # Verify Rue committed dist/*.clsp.hex == mod_hashes.json == constants.json
        rue_hashes = json.loads((RUE_DIR / "mod_hashes.json").read_text())
        const_rue = constants["dao_mod_hashes"]["rue"]
        rue_mismatches: list[str] = []
        for name in PUZZLES:
            hex_file = RUE_DIR / "dist" / f"{name}.clsp.hex"
            if not hex_file.exists():
                rue_mismatches.append(f"{name}: missing dist/{name}.clsp.hex")
                continue
            actual = Program.fromhex(hex_file.read_text().strip()).get_tree_hash().hex()
            if actual != rue_hashes.get(name):
                rue_mismatches.append(f"{name}: hex != rue/mod_hashes.json")
            if f"0x{actual}" != const_rue.get(name):
                rue_mismatches.append(f"{name}: rue/mod_hashes.json != constants.json")
        all_ok &= check(
            "Rue 15/15 dist/*.clsp.hex == mod_hashes.json == constants.json",
            not rue_mismatches,
            "; ".join(rue_mismatches) if rue_mismatches else "15/15 verified",
        )

        # Verify Blue committed dist/*.clsp.hex == mod_hashes.json == constants.json
        blue_hashes = json.loads((BLUE_DIR / "mod_hashes.json").read_text())
        const_blue = constants["dao_mod_hashes"]["blue"]
        blue_mismatches: list[str] = []
        for name in PUZZLES:
            hex_file = BLUE_DIR / "dist" / f"{name}.clsp.hex"
            if not hex_file.exists():
                blue_mismatches.append(f"{name}: missing dist/{name}.clsp.hex")
                continue
            actual = Program.fromhex(hex_file.read_text().strip()).get_tree_hash().hex()
            if actual != blue_hashes.get(name):
                blue_mismatches.append(f"{name}: hex != blue/mod_hashes.json")
            if f"0x{actual}" != const_blue.get(name):
                blue_mismatches.append(f"{name}: blue/mod_hashes.json != constants.json")
        all_ok &= check(
            "Blue 15/15 dist/*.clsp.hex == mod_hashes.json == constants.json",
            not blue_mismatches,
            "; ".join(blue_mismatches) if blue_mismatches else "15/15 verified",
        )

        # Verify canonical Chia layer hashes against chia_puzzles_py
        canon_checks = {
            "singleton_top_layer_v1_1": "SINGLETON_TOP_LAYER_V1_1",
            "singleton_launcher": "SINGLETON_LAUNCHER",
            "cat_v2": "CAT_PUZZLE",
            "nft_state_layer": "NFT_STATE_LAYER",
            "nft_ownership_layer": "NFT_OWNERSHIP_LAYER",
        }
        canon_mismatches: list[str] = []
        for key, attr in canon_checks.items():
            expected = f"0x{Program.from_bytes(bytes(getattr(cp, attr))).get_tree_hash().hex()}"
            got = constants["canonical_chia_mod_hashes"].get(key)
            if expected != got:
                canon_mismatches.append(f"{key}: expected {expected}, got {got}")
        all_ok &= check(
            "Canonical Chia layer hashes match chia_puzzles_py",
            not canon_mismatches,
            "; ".join(canon_mismatches) if canon_mismatches else "5/5 verified",
        )
    except Exception as exc:  # noqa: BLE001
        all_ok &= check("Hash verification", False, str(exc))

    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
