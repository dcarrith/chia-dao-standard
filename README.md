# Chia DAO Standard (`chia-dao-v1`)

Canonical Chia Improvement Proposal (**CHIP**) submission repository and reference implementation for the **Chia DAO Standard (`chia-dao-v1`)**, structured strictly per **[CHIP-0001](https://github.com/Chia-Network/chips/blob/main/CHIPs/chip-0001.md)** for direct submission to [`Chia-Network/chips`](https://github.com/Chia-Network/chips) and clean `git submodule` consumption by downstream Chia dApps, DAOs, and agentic gateways.

## Repository Layout (CHIP-0001 Compliant)

```text
chia-dao-standard/
├── CHIPs/
│   └── chip-dcarrith-chia-dao-standard.md         # Formal CHIP specification (CC0-1.0)
├── assets/
│   └── chip-dcarrith-chia-dao-standard/           # Reference implementations, tests & tooling
│       ├── AGENTS.md                              # Chia-for-Agents LLM & driver integration guide
│       ├── constants.json                         # Machine-readable protocol constants & 24 mod_hashes
│       ├── llms-full.txt                          # Single-file concatenated LLM reference corpus
│       ├── benchmark-report.md                    # Opus Chialisp vs. Rue v0.11.0 CLVM cost benchmarks
│       ├── benchmark.json                         # Raw benchmark telemetry
│       ├── opus/                                  # Normative Chialisp (*standard-cl-24*) 12-puzzle suite
│       │   ├── *.clsp / *.clsp.hex                # Reproducible 16-run compiled CLVM bytecode
│       │   ├── mod_hashes.json                    # Canonical Opus sha256tree module hashes
│       │   ├── include/                           # Shared dao_lib, lockup_lib, condition_codes
│       │   ├── tests/                             # 136-suite chia_rs consensus, attack & fuzz tests
│       │   └── tools/                             # decode_payload, clsp_coverage, self_check, testnet11
│       └── rue/                                   # Statically typed Rue v0.11.0 12-puzzle companion suite
│           ├── Rue.toml & build.py                # Reproducible Rue compiler harness
│           ├── mod_hashes.json                    # Canonical Rue sha256tree module hashes
│           ├── puzzles/*.rue                      # Rue source modules + inline tests
│           └── dist/*.clsp.hex                    # Compiled CLVM hex artifacts
├── scripts/
│   └── export_to_chips_fork.sh                    # Syncs CHIPs/ + assets/ into a Chia-Network/chips fork
└── LICENSE                                        # CC0 1.0 Universal (per CHIP-0001 requirement)
```

## Twelve Standard Puzzles (`chia-dao-v1`)

| # | Puzzle | Role | Opus `mod_hash` | Rue `mod_hash` |
|---:|:---|:---|:---|:---|
| 1 | `dao_treasury` | Singleton DAO controller, `SUPPLY_LOG` snapshot quorum & module relay | `71130b28...fb4ea09` | `4a24d9d6...6b3ee6b5` |
| 2 | `dao_proposal` | Proposal singleton (vote, finalize, timelock execute, veto, reject, expire) | `0ffcd5a1...588d7ed0` | `e261bf55...fcdd0e30` |
| 3 | `dao_vote_lockup` | Token-weighted governance CAT2 vote lockup | `7540e04e...3315265a` | `7c2d62bc...69ef0fd6d` |
| 4 | `dao_member_lockup` | Soulbound 1-person-1-vote (1p1v) membership lockup | `dcb70ed5...a116f871` | `4fed4784...f51a1495` |
| 5 | `dao_council` | M-of-N privacy-preserving CHIP-0043 Merkle multisig (BLS / Passkey / Secp256k1) | `df1d14d1...e7d6d454f` | `a5c80b3e...31559ae2a` |
| 6 | `p2_dao_vault` | Universal custody inner puzzle (XCH, CAT2, NFT1, DID1, DataLayer) | `352a689a...57c2eafe` | `231c45fa...613dbeee` |
| 7 | `dao_vault_payout` | Deterministic anti-skimming vault payout delegated puzzle | `265bbfbc...643b4f72` | `611ea70f...13daee323` |
| 8 | `dao_gov_tail` | DAO-controlled CAT2 TAIL (mode `0x1a` supply messages + fake-eve defense) | `e0f00ca0...5c97bfc3` | `516adeaf...d01c8c03` |
| 9 | `dao_mint_eve` | Precommitted issuance eve puzzle | `81b320be...bcf06fc1` | `510a374d...3c4ce10d7` |
| 10 | `dao_allowance` | Epoch-capped operational spending module (XCH, CAT2, NFT1) | `e694a73e...716ae80a` | `214c3646...67693d569` |
| 11 | `dao_registry` | Depth-32 Indexed Merkle Tree nullifier registry for Sybil-resistant 1p1v | `c83e30d5...8779e23a7` | `92adec9a...0d3a025e` |
| 12 | `dao_escrow` | Multi-tranche contractor/grant vesting, milestone sign-off & clawback escrow | `5ee15b5e...498d0ca3` | `32d40d9e...7faf64f8` |

*(Full 32-byte hex values are pinned in [`assets/chip-dcarrith-chia-dao-standard/constants.json`](assets/chip-dcarrith-chia-dao-standard/constants.json)).*

## Using as a Git Submodule

Add to any downstream repository:

```bash
git submodule add https://github.com/dcarrith/chia-dao-standard.git puzzles/chia-dao-standard
git submodule update --init --recursive
```

Pull upstream puzzle or specification updates:

```bash
git submodule update --remote --merge puzzles/chia-dao-standard
```

## Verification & Exporting to `Chia-Network/chips`

```bash
# 1. Verify all 24 compiled .clsp.hex artifacts match mod_hashes.json & constants.json
python3 -m venv .venv && .venv/bin/pip install chia_rs clvm clvm_tools_rs chia_puzzles_py cryptography
.venv/bin/python assets/chip-dcarrith-chia-dao-standard/opus/tools/self_check.py

# 2. Run all 136 chia_rs consensus & adversarial test suites (Opus & Rue) + 100% branch coverage
(cd assets/chip-dcarrith-chia-dao-standard/opus/tests && ../../../../.venv/bin/python test_opus_dao.py)
(cd assets/chip-dcarrith-chia-dao-standard/opus/tests && DAO_SUITE=rue ../../../../.venv/bin/python test_opus_dao.py)
.venv/bin/python assets/chip-dcarrith-chia-dao-standard/opus/tools/clsp_coverage.py --fail-under 100

# 3. Export directly into a local clone of Chia-Network/chips for PR submission
./scripts/export_to_chips_fork.sh /path/to/chips
```

## License

Licensed under [CC0 1.0 Universal](LICENSE) in accordance with [CHIP-0001](https://github.com/Chia-Network/chips/blob/main/CHIPs/chip-0001.md).
