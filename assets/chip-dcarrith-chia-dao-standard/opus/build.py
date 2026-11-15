#!/usr/bin/env python3
"""Compile every opus DAO puzzle to .clsp.hex and record its mod hash.

Usage (from puzzles/opus, using the local .venv):
    python build.py              compile, check reproducibility, write mod_hashes.json
    python build.py --runs 16    compile each puzzle 16 times (use this in CI / before release)
    python build.py --verify     also fail if any hash differs from the committed mod_hashes.json

Reproducibility. The cl-23+ optimizer in clvm_tools_rs (checked: 0.1.48 and 0.4.0) can pick
between overlapping repeated subexpressions nondeterministically, so the same source can
compile to different, semantically equivalent programs with DIFFERENT mod hashes. The sources
avoid that pattern (helpers destructure their parameters instead of repeating accessor chains
like (f (r (r X)))), and this script compiles every puzzle several times and refuses to write
hashes if any two compiles differ.

Requires: clvm_tools_rs 0.1.48, chia_rs  (pip install clvm_tools_rs==0.1.48 chia_rs chia-puzzles-py)
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

import clvm_tools_rs
from chia_rs import Program

HERE = pathlib.Path(__file__).resolve().parent
INCLUDE = HERE / "include"
PUZZLES = [
    "dao_treasury",
    "dao_proposal",
    "dao_vote_lockup",
    "dao_council",
    "p2_dao_vault",
    "dao_vault_payout",
    "dao_gov_tail",
    "dao_mint_eve",
    "dao_member_lockup",
    "dao_allowance",
    "dao_registry",
    "dao_escrow",
]


def compile_once(name: str) -> str:
    src = HERE / f"{name}.clsp"
    out = HERE / f"{name}.clsp.hex"
    clvm_tools_rs.compile_clvm(str(src), str(out), [str(INCLUDE)])
    out.chmod(0o644)
    return out.read_text().strip()


def build(runs: int = 3, verify: bool = False) -> dict[str, str]:
    hashes: dict[str, str] = {}
    failures: list[str] = []
    for name in PUZZLES:
        outputs = {compile_once(name) for _ in range(max(1, runs))}
        if len(outputs) != 1:
            failures.append(f"{name}: {len(outputs)} different outputs in {runs} compiles (non-reproducible)")
            continue
        prog = Program.fromhex(outputs.pop())
        hashes[name] = prog.get_tree_hash().hex()
        print(f"  {name:<18} {len(bytes(prog)):>6} bytes  mod_hash={hashes[name]}")
    if verify:
        committed = json.loads((HERE / "mod_hashes.json").read_text())
        for name, h in hashes.items():
            if committed.get(name) != h:
                failures.append(f"{name}: hash {h} != committed {committed.get(name)}")
    if failures:
        raise RuntimeError("\n  " + "\n  ".join(failures))
    if not verify:
        (HERE / "mod_hashes.json").write_text(json.dumps(hashes, indent=2) + "\n")
    print(f"  reproducible over {runs} compile(s) each")
    return hashes


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=3, help="compiles per puzzle (all must match)")
    ap.add_argument("--verify", action="store_true", help="compare against mod_hashes.json, don't write")
    args = ap.parse_args()
    try:
        build(args.runs, args.verify)
    except Exception as exc:  # surface compiler diagnostics verbatim
        print(f"BUILD FAILED: {exc}", file=sys.stderr)
        sys.exit(1)
