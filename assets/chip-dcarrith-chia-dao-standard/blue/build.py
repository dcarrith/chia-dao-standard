#!/usr/bin/env python3
"""Reproducibly compile all 15 Blue DAO & Aether puzzles (`puzzles/*.blue`) into
`dist/*.clsp.hex` (plus off-chain `.driver.rs`, `.driver.ts`, and `.abi.json`)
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
import tempfile

from chia_rs import Program

HERE = pathlib.Path(__file__).resolve().parent
PUZZLES_DIR = HERE / "puzzles"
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


def find_blue() -> str:
    env_bin = os.environ.get("BLUE_BIN")
    if env_bin and pathlib.Path(env_bin).exists():
        return env_bin
    repo_release = HERE.parents[3] / "blue-lang" / "target" / "release" / "blue"
    if repo_release.exists():
        return str(repo_release)
    found = shutil.which("blue")
    if found:
        return found
    cargo_blue = pathlib.Path.home() / ".cargo" / "bin" / "blue"
    if cargo_blue.exists():
        return str(cargo_blue)
    raise SystemExit("blue CLI not found (set BLUE_BIN or build ../blue-lang/target/release/blue)")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--verify", action="store_true", help="verify hashes match mod_hashes.json")
    ap.add_argument("--runs", type=int, default=2, help="determinism compile runs (default: 2)")
    args = ap.parse_args()

    blue_bin = find_blue()
    DIST.mkdir(parents=True, exist_ok=True)

    first_hex: dict[str, str] = {}
    for run in range(max(1, args.runs)):
        with tempfile.TemporaryDirectory(prefix="blue_dao_build_") as tmpdir:
            tmp_out = pathlib.Path(tmpdir) / "out"
            for name in PUZZLES:
                src_file = PUZZLES_DIR / f"{name}.blue"
                subprocess.run(
                    [blue_bin, "build", str(src_file), "--out-dir", str(tmp_out)],
                    cwd=tmpdir,
                    capture_output=True,
                    text=True,
                    check=True,
                )
                hx = (tmp_out / f"{name}.clvm.hex").read_text().strip()
                if run == 0:
                    first_hex[name] = hx
                    if not args.verify:
                        for ext in ("driver.rs", "driver.ts", "abi.json"):
                            shutil.copy2(tmp_out / f"{name}.{ext}", DIST / f"{name}.{ext}")
                elif first_hex[name] != hx:
                    raise SystemExit(f"NON-REPRODUCIBLE Blue output for {name} on run {run + 1}")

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
        print(f"  {name:25s} {sz:5d} bytes  mod_hash={mh}")

    print(f"  {'TOTAL (15 modules)':25s} {total_bytes:5d} bytes")

    if args.verify:
        committed = json.loads(MOD_HASHES_PATH.read_text())
        if committed != hashes:
            print("MOD_HASH MISMATCH vs mod_hashes.json!", file=sys.stderr)
            return 1
        print("OK: all 15 Blue mod hashes match mod_hashes.json")
        return 0

    MOD_HASHES_PATH.write_text(json.dumps(hashes, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
