#!/usr/bin/env python3
"""Reproducibly compile all 12 Rue DAO puzzles (`puzzles/*.rue`) into `dist/*.clsp.hex`
and update (or `--verify`) `mod_hashes.json`.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import shutil
import subprocess
import sys

from chia_rs import Program

HERE = pathlib.Path(__file__).resolve().parent
DIST = HERE / "dist"
MOD_HASHES_PATH = HERE / "mod_hashes.json"

PUZZLES = [
    "dao_treasury",
    "dao_proposal",
    "dao_vote_lockup",
    "dao_member_lockup",
    "dao_council",
    "p2_dao_vault",
    "dao_vault_payout",
    "dao_gov_tail",
    "dao_mint_eve",
    "dao_allowance",
    "dao_registry",
    "dao_escrow",
    "dao_shrincs_member",
    "aether_mirror_slot",
    "aether_registry_singleton",
]


def find_rue() -> str:
    found = shutil.which("rue")
    if found:
        return found
    cargo_rue = pathlib.Path.home() / ".cargo" / "bin" / "rue"
    if cargo_rue.exists():
        return str(cargo_rue)
    raise SystemExit("rue CLI not found on PATH or ~/.cargo/bin/rue")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--verify", action="store_true", help="verify hashes match mod_hashes.json")
    ap.add_argument("--runs", type=int, default=2, help="determinism compile runs (default: 2)")
    args = ap.parse_args()

    rue_bin = find_rue()
    DIST.mkdir(parents=True, exist_ok=True)

    # 1. Run inline Rue unit tests
    subprocess.run([rue_bin, "test"], cwd=HERE, check=True)

    # 2. Compile N times and verify bit-for-bit determinism
    first_hex: dict[str, str] = {}
    for run in range(max(1, args.runs)):
        subprocess.run([rue_bin, "build", "-a", "-x"], cwd=HERE, check=True)
        for name in PUZZLES:
            rue_hex_file = DIST / f"{name}.rue.hex"
            hx = rue_hex_file.read_text().strip()
            rue_hex_file.unlink()
            if run == 0:
                first_hex[name] = hx
            elif first_hex[name] != hx:
                raise SystemExit(f"NON-REPRODUCIBLE Rue output for {name} on run {run + 1}")

    hashes: dict[str, str] = {}
    total_bytes = 0
    for name in PUZZLES:
        hx = first_hex[name]
        prog = Program.fromhex(hx)
        mh = prog.get_tree_hash().hex()
        sz = len(bytes(prog))
        total_bytes += sz
        hashes[name] = mh
        if not args.verify:
            (DIST / f"{name}.clsp.hex").write_text(hx + "\n")
        print(f"  {name:20s} {sz:5d} bytes  mod_hash={mh}")

    print(f"  {'TOTAL':20s} {total_bytes:5d} bytes")

    if args.verify:
        committed = json.loads(MOD_HASHES_PATH.read_text())
        if committed != hashes:
            print("MOD_HASH MISMATCH vs mod_hashes.json!", file=sys.stderr)
            return 1
        print("OK: all 12 Rue mod hashes match mod_hashes.json")
        return 0

    MOD_HASHES_PATH.write_text(json.dumps(hashes, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
