# Chia DAO Standard (`chia-dao-v1`) — Rue `0.13.1` Puzzle Suite

This directory contains the complete companion implementation of the 13-puzzle **`chia-dao-v1`** (`CHIP-dcarrith-chia-dao-standard`) suite in **[Rue](https://rue-lang.com)** (`v0.13.1`, [`xch-dev/rue`](https://github.com/xch-dev/rue))—a statically typed, Rust-inspired smart-contract language created by **Rigidity (Brandon Haggstrom)** that compiles directly to optimized CLVM bytecode—benchmarked head-to-head against the [`puzzles/opus/`](../opus/) Chialisp 26 (`*standard-cl-26*`) baseline, including the full Rue `0.13.1` port of Bram Cohen's post-quantum **[`chialisp-shrincs`](https://github.com/bramcohen/chialisp-shrincs)** hybrid hash-based signature verifier ([`puzzles/shrincs_lib.rue`](puzzles/shrincs_lib.rue) & [`puzzles/dao_shrincs_member.rue`](puzzles/dao_shrincs_member.rue)).

---

## 1. Installing Rue `0.13.1`

Follow the official installation guide at **[https://rue-lang.com/docs/installation](https://rue-lang.com/docs/installation)**:

1. **Install Rust / Cargo** (if not already installed):
   ```bash
   curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh
   ```
2. **Install the Rue CLI (`0.13.1`)**:
   ```bash
   cargo install rue-cli --version 0.13.1
   ```
3. **Verify the installation**:
   ```bash
   rue --help
   ```
4. *(Optional)* Install the **Rue VS Code Extension** (`Rigidity.rue-lang`) for real-time type checking, hover types, and diagnostics.

---

## 2. Building & Testing the Rue DAO Puzzles

From this directory (`puzzles/rue/`):

```bash
# Reproducibly compile all 13 Rue puzzles -> dist/*.clsp.hex + mod_hashes.json and run `rue test`
../opus/.venv/bin/python build.py --runs 4

# Verify committed dist/*.clsp.hex and mod_hashes.json without modifying files
../opus/.venv/bin/python build.py --verify --runs 2

# Run all 140 chia_rs consensus & adversarial test suites directly against the compiled Rue puzzles
DAO_SUITE=rue ../opus/.venv/bin/python ../opus/tests/test_opus_dao.py

# Run all 14 inline unit tests across the 13 DAO puzzles + shrincs_lib.rue
rue test
```
*(Note: In release mode, `rue-cli v0.13.1` compiles `assert cond, "..."` and `raise "..."` to bare CLVM `(x)` and enables LIR small-function & constant-tree-hash inlining, saving `12,000 cost/byte` on serialized puzzle reveals while maintaining 100% consensus condition & rejection parity.)*

---

## 3. 13-Puzzle Migration Matrix (`puzzles/opus/*.clsp` → `puzzles/rue/puzzles/*.rue`)

| # | Chialisp 26 Source (`puzzles/opus/`) | Rue `0.13.1` Source (`puzzles/rue/puzzles/`) | Layer / Role | Key Rue `0.13.1` Features & Optimizations |
| :---: | :--- | :--- | :--- | :--- |
| — | [`include/dao_lib.clib`](../opus/include/dao_lib.clib) + [`include/condition_codes.clib`](../opus/include/condition_codes.clib) | [`puzzles/dao_lib.rue`](puzzles/dao_lib.rue) | Shared Library | Typed `DaoParams`, `RunTailCondition`, CHIP-0025 message mode bitmasks (`SENDER_* \| RECEIVER_*`), and `curry_tree_hash` helpers |
| — | [`include/lockup_lib.clib`](../opus/include/lockup_lib.clib) | [`puzzles/lockup_lib.rue`](puzzles/lockup_lib.rue) | Shared Library | Typed `ActiveVote`, `VoteArgs`, `tree_hash_pair`, and `for..in..if` active-vote pruning comprehension |
| — | [`include/shrincs.clib`](../opus/include/shrincs.clib) | [`puzzles/shrincs_lib.rue`](puzzles/shrincs_lib.rue) | Shared PQ Library | Full Rue `0.13.1` port of `bramcohen/chialisp-shrincs` (`s[i]` byte indexing, `s[a..b]`/`s[a..]` slices, `inline if`, `inline fn` leaf helpers, flat `opt_sha256` `+` concatenation) |
| 1 | [`dao_treasury.clsp`](../opus/dao_treasury.clsp) | [`puzzles/dao_treasury.rue`](puzzles/dao_treasury.rue) | Singleton Inner | Typed `SupplyBucket`, `TreasuryPayload`, improper-tail struct layouts, right-to-left accumulator threading (zero `merge_list`), and `assert` grouping (`-17.40%` vs. Rue `0.11.0`) |
| 2 | [`dao_proposal.clsp`](../opus/dao_proposal.clsp) | [`puzzles/dao_proposal.rue`](puzzles/dao_proposal.rue) | Singleton Inner | Typed `EveProposalLineage`, `StepProposalLineage`, `VoteRecord`, hoisted tally invariants, and grouped `assert` checks (`-26.87%` vs. Rue `0.11.0`) |
| 3 | [`dao_vote_lockup.clsp`](../opus/dao_vote_lockup.clsp) | [`puzzles/dao_vote_lockup.rue`](puzzles/dao_vote_lockup.rue) | CAT2 Inner | Token-weighted vote lockup with `for..fold` max-height reduction and `AGG_SIG_ME` exit authorization (`-19.19%` vs. Rue `0.11.0`) |
| 4 | [`dao_member_lockup.clsp`](../opus/dao_member_lockup.clsp) | [`puzzles/dao_member_lockup.rue`](puzzles/dao_member_lockup.rue) | CAT2 Inner | Soulbound 1-person-1-vote (`1p1v`) lockup with non-transferable voting and CAT2 `-113` `RunTailCondition` revocation (`-18.69%` vs. Rue `0.11.0`) |
| 5 | [`dao_council.clsp`](../opus/dao_council.clsp) | [`puzzles/dao_council.rue`](puzzles/dao_council.rue) | Singleton Inner | Privacy-preserving M-of-N Merkle multisig supporting CHIP-0043 (MIPS) member puzzles with threaded leaf condition accumulator (`-19.78%` vs. Rue `0.11.0`) |
| 6 | [`p2_dao_vault.clsp`](../opus/p2_dao_vault.clsp) | [`puzzles/p2_dao_vault.rue`](puzzles/p2_dao_vault.rue) | Custody / Inner | Universal asset vault supporting treasury-authorized `TreasurySpendArgs` and permissionless `AbsorbArgs` consolidation |
| 7 | [`dao_vault_payout.clsp`](../opus/dao_vault_payout.clsp) | [`puzzles/dao_vault_payout.rue`](puzzles/dao_vault_payout.rue) | Delegated Puzzle | Anti-skimming payout puzzle with `PayoutSpec` and on-chain change calculation (`-19.55%` vs. Rue `0.11.0`) |
| 8 | [`dao_gov_tail.clsp`](../opus/dao_gov_tail.clsp) | [`puzzles/dao_gov_tail.rue`](puzzles/dao_gov_tail.rue) | CAT2 TAIL | Supply-tracking TAIL with `CatTruths`, `GovTailSolution`, mode-`0x1a` treasury verification, and fake-eve defense |
| 9 | [`dao_mint_eve.clsp`](../opus/dao_mint_eve.clsp) | [`puzzles/dao_mint_eve.rue`](puzzles/dao_mint_eve.rue) | CAT2 Inner | Permissionless issuance eve puzzle committing to exact `List<MintOutput>` recipients (`-23.20%` vs. Rue `0.11.0`) |
| 10 | [`dao_allowance.clsp`](../opus/dao_allowance.clsp) | [`puzzles/dao_allowance.rue`](puzzles/dao_allowance.rue) | Singleton Inner | Rate-limited per-epoch council allowance module using `for..in` payment comprehensions (`-23.14%` vs. Rue `0.11.0`) |
| 11 | [`dao_registry.clsp`](../opus/dao_registry.clsp) | [`puzzles/dao_registry.rue`](puzzles/dao_registry.rue) | Singleton Inner | Single-pass depth-32 IMT proof climber (`climb_32`) + `for..in` mint-output comprehensions (`-20.76%` vs. Rue `0.11.0`) |
| 12 | [`dao_escrow.clsp`](../opus/dao_escrow.clsp) | [`puzzles/dao_escrow.rue`](puzzles/dao_escrow.rue) | Custody / Inner | Milestone + time-vesting grant escrow using improper-tail `EscrowLineage` & `for..fold` schedule validation (`-23.69%` vs. Rue `0.11.0`) |
| 13 | [`dao_shrincs_member.clsp`](../opus/dao_shrincs_member.clsp) | [`puzzles/dao_shrincs_member.rue`](puzzles/dao_shrincs_member.rue) | CHIP-0043 Member | Post-quantum hybrid SHRINCS member puzzle (48-byte `PUBLIC_KEY`: stateful FXMSS/WOTS+C + stateless SLH-DSA fallback; `-20.33%` smaller & `~15.5%` lower exec cost than Chialisp 26) |

---

## 4. Compiled `MOD_HASH` Table (`rue-cli v0.13.1`) & Parity Summary

Compiled CLVM hex artifacts live in [`dist/`](dist/) and un-curried CLVM tree hashes are pinned in [`mod_hashes.json`](mod_hashes.json):

| Puzzle | Rue `0.13.1` Size | Chialisp 26 Size | Size Delta | Rue `MOD_HASH` (`mod_hashes.json`) |
| :--- | ---: | ---: | ---: | :--- |
| `dao_treasury` | `4,861 B` | `6,156 B` | `-21.04%` | `067860e9b27b5670780dab4933a351df2cc5c6d53cf141aff19c9ad484d918dc` |
| `dao_proposal` | `3,755 B` | `4,701 B` | `-20.12%` | `28c6d92fd131c81c322bf3736f3c2c04b5f2646f90d7ac781146bb4d183b9a3f` |
| `dao_vote_lockup` | `1,457 B` | `1,703 B` | `-14.45%` | `68d4763ec36064c56d138739b52c98eb4d8f74f31fb13fe1abc767d2f791f2bd` |
| `dao_member_lockup` | `1,314 B` | `1,535 B` | `-14.40%` | `554af9dccb11b3e13a72f05b49f95de71f92b5b00bd692d56739b49d891ffb2e` |
| `dao_council` | `519 B` | `633 B` | `-18.01%` | `43aa5a9837716cf0ded2d3acecc101cfcfd549578a55e07fea0a551925f80590` |
| `p2_dao_vault` | `1,021 B` | `1,210 B` | `-15.62%` | `96600fdd7ca245d2b7f6c86efbfc66fe88b9adc4881a0e8d04cff589db4919af` |
| `dao_vault_payout` | `288 B` | `417 B` | `-30.94%` | `1e88fa27b8b2b4c2957653171ac6aa0fbeccf377f35e286b8ace2f69c2a7455e` |
| `dao_gov_tail` | `568 B` | `750 B` | `-24.27%` | `faaf57e2949b673ebfed5280eed3c11b9517fcc175493ec6c6efe27eaf6afcc4` |
| `dao_mint_eve` | `192 B` | `273 B` | `-29.67%` | `e745920ceeb98b7692c2689944d9230b3f919861466db4509caa7b3abf8e3b2c` |
| `dao_allowance` | `2,461 B` | `3,091 B` | `-20.38%` | `6dd0fb9f29228d950accfda32740be5bc0540bbe1817bd6cb6966000d05e9bd6` |
| `dao_registry` | `3,237 B` | `3,899 B` | `-16.98%` | `f49d1e206948c7cb6c9f5460648e0a3299efac995410b74e24b599738fe23131` |
| `dao_escrow` | `2,020 B` | `2,550 B` | `-20.78%` | `3fd2d32bc7d9dc6a17729ada301a1be62d0bcdd121661b698ae9776181e84c30` |
| `dao_shrincs_member` | `3,861 B` | `4,846 B` | `-20.33%` | `13bc482898ecc791b35701490d341add1a90dc64d6e208c82cd7e16d319e7787` |
| **Total (13 Puzzles)** | **`25,554 B`** (`-19.55%`) | **`31,764 B`** | **`-6,210 B`** | **100% Exact Condition & Consensus Parity** |

### Representative Spend Mempool Cost Summary (`Opus Chialisp 26 → Rue 0.13.1`)

| # | Puzzle Module | Layer | Opus Size (B) | Rue Size (B) | Size Delta | Representative Spend Mempool Cost (Opus → Rue) | Mempool Delta |
| :---: | :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| 1 | [`dao_treasury`](puzzles/dao_treasury.rue) | Singleton Inner | `6,156 B` | `4,861 B` | **`-21.04%`** | `81,183,683` → `65,637,744` (Gov Execute) | **`-19.15%`** |
| 2 | [`dao_proposal`](puzzles/dao_proposal.rue) | Singleton Inner | `4,701 B` | `3,755 B` | **`-20.12%`** | `66,413,610` → `55,062,743` (3-Vote Tally) | **`-17.09%`** |
| 3 | [`dao_vote_lockup`](puzzles/dao_vote_lockup.rue) | CAT2 Inner | `1,703 B` | `1,457 B` | **`-14.45%`** | `23,956,038` → `21,003,892` (Cast Vote) | **`-12.32%`** |
| 4 | [`dao_member_lockup`](puzzles/dao_member_lockup.rue) | CAT2 Inner | `1,535 B` | `1,314 B` | **`-14.40%`** | `20,991,923` → `18,340,899` (1p1v Ballot) | **`-12.63%`** |
| 5 | [`dao_council`](puzzles/dao_council.rue) | Singleton Inner | `633 B` | `519 B` | **`-18.01%`** | `9,372,766` → `8,001,389` (2-of-2 Multisig) | **`-14.63%`** |
| 6 | [`p2_dao_vault`](puzzles/p2_dao_vault.rue) | Custody / Inner | `1,210 B` | `1,021 B` | **`-15.62%`** | `16,637,345` → `14,369,092` (Mode `0x12`) | **`-13.63%`** |
| 7 | [`dao_vault_payout`](puzzles/dao_vault_payout.rue) | Delegated Puzzle | `417 B` | `288 B` | **`-30.94%`** | `6,658,088` → `5,107,488` (Payout + Change) | **`-23.29%`** |
| 8 | [`dao_gov_tail`](puzzles/dao_gov_tail.rue) | CAT2 TAIL | `750 B` | `568 B` | **`-24.27%`** | `11,582,864` → `9,399,096` (Mode `0x1a` Mint) | **`-18.85%`** |
| 9 | [`dao_mint_eve`](puzzles/dao_mint_eve.rue) | CAT2 Inner | `273 B` | `192 B` | **`-29.67%`** | `4,240,753` → `3,267,980` (Single Mint) | **`-22.94%`** |
| 10 | [`dao_allowance`](puzzles/dao_allowance.rue) | Singleton Inner | `3,091 B` | `2,461 B` | **`-20.38%`** | `41,970,594` → `34,405,567` (Epoch Payout) | **`-18.02%`** |
| 11 | [`dao_registry`](puzzles/dao_registry.rue) | Singleton Inner | `3,899 B` | `3,237 B` | **`-16.98%`** | `79,388,431` → `71,417,739` (Depth-32 IMT) | **`-10.04%`** |
| 12 | [`dao_escrow`](puzzles/dao_escrow.rue) | Custody / Inner | `2,550 B` | `2,020 B` | **`-20.78%`** | `33,704,134` → `27,335,915` (Tranche Release) | **`-18.89%`** |
| 13 | [`dao_shrincs_member`](puzzles/dao_shrincs_member.rue) | CHIP-0043 Member | `4,846 B` | `3,861 B` | **`-20.33%`** | `70,728,296` → `58,242,732` (PQ Stateful) | **`-17.65%`** |

### SHRINCS Post-Quantum Verifier Evaluation (`shrincs_lib.rue` vs. `bramcohen/chialisp-shrincs`)

- **Standalone `shrincs_verify` (`rue build puzzles/shrincs_lib.rue --export shrincs_verify --hex`)**: Compiles to **`3,745 B`** (`tree_hash = 58c41d31a258dd2304da1da0a4055e11fec63f51d53fb02350d11c777f82c40f`), **`-20.39%` smaller** than Chialisp 26 `verify.clsp` (`4,704 B`).
- **Execution Cost Across Upstream BIP Vectors**:
  - Stateful FXMSS/WOTS+C (`0-255-0`, `548 B` sig): `4,363,759` (Chialisp 26) → **`3,698,693`** (Rue `0.13.1`, **`-15.24%`**).
  - Stateful FXMSS/WOTS+C (`sparse-255-max-index`, `4,619 B` sig): `9,620,845` → **`8,025,431`** (**`-16.58%`**).
  - Stateless SLH-DSA fallback (`stateless-255`, `5,777 B` sig): `28,346,463` → **`23,880,041`** (**`-15.76%`**).
- **Upstream Vector & Adversarial Parity**: Passes 100% of `bramcohen/chialisp-shrincs/test_shrincs.py` (`18/18` positive vectors, `2/2` nonempty-context rejections, `36/36` bit-flip/truncation/trailing-byte mutations, and `44/44` malformed/high-bit/pair-input rejections) under `chia_rs` `MEMPOOL_MODE`.

---

## 5. Acknowledgments & Credits

- **Rigidity (Brandon Haggstrom)** — Creator of **[Rue](https://rue-lang.com)** ([`xch-dev/rue`](https://github.com/xch-dev/rue)), `rue-cli`, `Rigidity.rue-lang`, and key Chia puzzle/driver libraries across `chia_rs` and [`Chia-Network/chia-for-agents`](https://github.com/Chia-Network/chia-for-agents).
- **Bram Cohen** — Creator of Chia, CLVM, and Chialisp, author of the compile-time shape, `pack`, `li`, and `curry_hashes` patterns in [`Chia-Network/chia-gaming`](https://github.com/Chia-Network/chia-gaming/blob/main/clsp/std/shapes.md) used in [`puzzles/opus/`](../opus/), and author of [`bramcohen/chialisp-shrincs`](https://github.com/bramcohen/chialisp-shrincs) (`verify.clsp`, Apache-2.0).
