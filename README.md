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
│       ├── constants.json                         # Machine-readable protocol constants & 45 mod_hashes
│       ├── llms-full.txt                          # Single-file concatenated LLM reference corpus
│       ├── benchmark-report.md                    # Chialisp 26 vs. Rue 0.13.1 CLVM cost benchmarks
│       ├── benchmark.json                         # Raw 31-scenario benchmark telemetry
│       ├── opus/                                  # Normative Chialisp 26 (*standard-cl-26*) 15-puzzle suite
│       │   ├── *.clsp / *.clsp.hex                # Reproducible compiled CLVM bytecode (31,764 B 13-core)
│       │   ├── mod_hashes.json                    # Canonical Opus sha256tree module hashes
│       │   ├── include/                           # dao_lib, dao_shapes, lockup_lib, pack, shapes, shrincs
│       │   ├── tests/                             # 140-suite chia_rs consensus, attack, fuzz & SHRINCS tests
│       │   └── tools/                             # decode_payload, clsp_coverage, self_check, 3-way bench
│       ├── rue/                                   # Statically typed Rue 0.13.1 15-puzzle companion suite
│       │   ├── Rue.toml & build.py                # Reproducible Rue 0.13.1 compiler harness
│       │   ├── mod_hashes.json                    # Canonical Rue sha256tree module hashes (25,554 B, -19.55%)
│       │   ├── puzzles/*.rue                      # Rue source modules + shrincs_lib.rue + 14 inline tests
│       │   └── dist/*.clsp.hex                    # Compiled CLVM hex artifacts
│       └── blue/                                  # Formally verified Blue 0.7.0 15-puzzle companion suite
│           ├── build.py & BENCHMARK_3WAY.md       # Reproducible Blue 0.7.0 compiler & 3-way benchmark report
│           ├── mod_hashes.json                    # Canonical Blue sha256tree module hashes (24,161 B, -23.94%)
│           ├── puzzles/*.blue                     # Blue source modules (Z3 verify + needs/fails + 0 unchecked_cast)
│           ├── dist/*.{clsp.hex,abi.json,driver.*} # Compiled CLVM hex, CHIP-0043 ABIs & Rust/TS drivers
│           └── testnet11_live_runner.py           # Live Chia testnet11 4-bundle SpendBundle execution runner
├── scripts/
│   └── export_to_chips_fork.sh                    # Syncs CHIPs/ + assets/ into a Chia-Network/chips fork
└── LICENSE                                        # CC0 1.0 Universal (per CHIP-0001 requirement)
```

## Thirteen Standard Puzzles (`chia-dao-v1`)

Compiled across **Chialisp 26** (`chialisp==0.7.0`, `*standard-cl-26*`, `31,764 B` total), **Rue `0.13.1`** (`rue-cli v0.13.1`, `25,554 B` total — `-19.55%`), and **Blue `0.7.0`** (`blue-cli v0.7.0`, **`24,161 B` total — `-23.94%` vs Chialisp 26 and `-5.45%` vs Rue across `13/13` modules**, with Z3 SMT formal invariants, E-Graph Translation Validation receipts, typed `needs`/`fails` capabilities, and `140/140` `chia_rs` `MEMPOOL_MODE` consensus parity):

| # | Puzzle | Role | Chialisp 26 `mod_hash` (`opus`) | Rue `0.13.1` `mod_hash` (`rue`) |
|---:|:---|:---|:---|:---|
| 1 | `dao_treasury` | Singleton DAO controller, `SUPPLY_LOG` snapshot quorum & module relay | `ed0b8584...d5c2b540` | `067860e9...4d918dc` |
| 2 | `dao_proposal` | Proposal singleton (vote, finalize, timelock execute, veto, reject, expire) | `38ba8d8d...bb1bef50` | `28c6d92f...4d183b9a3f` |
| 3 | `dao_vote_lockup` | Token-weighted governance CAT2 vote lockup | `8f9c441a...5ae842a8` | `68d4763e...91f2bd` |
| 4 | `dao_member_lockup` | Soulbound 1-person-1-vote (1p1v) membership lockup | `98ac7545...993c3fb7` | `554af9dc...891ffb2e` |
| 5 | `dao_council` | M-of-N privacy-preserving CHIP-0043 Merkle multisig | `7c4c34a7...e33edb3` | `43aa5a98...51925f80590` |
| 6 | `p2_dao_vault` | Universal custody inner puzzle (XCH, CAT2, NFT1, DID1, DataLayer) | `eae1dff4...233a8aa1` | `96600fdd...4919af` |
| 7 | `dao_vault_payout` | Deterministic anti-skimming vault payout delegated puzzle | `cdc29022...e13083c0` | `1e88fa27...f69c2a7455e` |
| 8 | `dao_gov_tail` | DAO-controlled CAT2 TAIL (mode `0x1a` supply messages + fake-eve defense) | `c84c61d9...7e84f074` | `faaf57e2...af6afcc4` |
| 9 | `dao_mint_eve` | Precommitted issuance eve puzzle | `17ff95b9...9b961c03` | `e745920c...abf8e3b2c` |
| 10 | `dao_allowance` | Epoch-capped operational spending module (XCH, CAT2, NFT1) | `32875633...517abb40` | `6dd0fb9f...05e9bd6` |
| 11 | `dao_registry` | Depth-32 Indexed Merkle Tree nullifier registry for Sybil-resistant 1p1v | `802fe5eb...080adc3f6` | `f49d1e20...38fe23131` |
| 12 | `dao_escrow` | Multi-tranche contractor/grant vesting, milestone sign-off & clawback escrow | `92309316...cd062d74` | `3fd2d32b...5181e84c30` |
| 13 | `dao_shrincs_member` | Post-quantum hybrid SHRINCS CHIP-0043 member (`chialisp-shrincs` FXMSS/WOTS+C + SLH-DSA) | `d74fb6b6...ead81144` | `13bc4828...e16d319e7787` |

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
# 1. Verify all 45 compiled .clsp.hex artifacts (Opus, Rue & Blue) match mod_hashes.json & constants.json
python3 -m venv .venv && .venv/bin/pip install chialisp chia_rs clvm clvm_tools_rs chia_puzzles_py cryptography
.venv/bin/python assets/chip-dcarrith-chia-dao-standard/opus/tools/self_check.py

# 2. Run all 140 chia_rs consensus & adversarial test suites across Opus, Rue, and Blue
(cd assets/chip-dcarrith-chia-dao-standard/opus/tests && ../../../../.venv/bin/python test_opus_dao.py)
(cd assets/chip-dcarrith-chia-dao-standard/opus/tests && DAO_SUITE=rue ../../../../.venv/bin/python test_opus_dao.py)
(cd assets/chip-dcarrith-chia-dao-standard/opus/tests && DAO_SUITE=blue ../../../../.venv/bin/python test_opus_dao.py)
(cd assets/chip-dcarrith-chia-dao-standard/rue && rue test)
.venv/bin/python assets/chip-dcarrith-chia-dao-standard/opus/tools/clsp_coverage.py --fail-under 100

# 3. Export directly into a local clone of Chia-Network/chips for PR submission
./scripts/export_to_chips_fork.sh /path/to/chips
```

## License

Licensed under [CC0 1.0 Universal](LICENSE) in accordance with [CHIP-0001](https://github.com/Chia-Network/chips/blob/main/CHIPs/chip-0001.md).
