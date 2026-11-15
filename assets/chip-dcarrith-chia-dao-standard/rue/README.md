# Chia DAO Standard (`chia-dao-v1`) — Rue Puzzle Suite

This directory contains the complete migration of the 12-puzzle **`chia-dao-v1`** (`CHIP-dcarrith-chia-dao-standard`) Chialisp suite from [`puzzles/opus/`](../opus/) to **[Rue](https://rue-lang.com)** (`v0.11.0`), a statically typed, Rust-inspired smart-contract language that compiles directly to CLVM bytecode.

---

## 1. Installing Rue

Follow the official installation guide at **[https://rue-lang.com/docs/installation](https://rue-lang.com/docs/installation)**:

1. **Install Rust / Cargo** (if not already installed):
   ```bash
   curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh
   ```
2. **Install the Rue CLI**:
   ```bash
   cargo install rue-cli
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
# Reproducibly compile all 12 Rue puzzles -> dist/*.clsp.hex + mod_hashes.json and run `rue test`
../opus/.venv/bin/python build.py --runs 4

# Verify committed dist/*.clsp.hex and mod_hashes.json without modifying files
../opus/.venv/bin/python build.py --verify --runs 2

# Run all 136 chia_rs consensus & adversarial test suites directly against the compiled Rue puzzles
DAO_SUITE=rue ../opus/.venv/bin/python ../opus/tests/test_opus_dao.py

# Run all inline unit tests across the 12 DAO puzzles
rue test
```
*(Note: In release mode, `rue-cli v0.11.0` compiles `raise "..."` to bare CLVM `(x)` to save 12,000 cost/byte on serialized puzzle reveals while maintaining 100% consensus condition & rejection parity.)*

---

## 3. 12-Puzzle Migration Matrix (`puzzles/opus/*.clsp` → `puzzles/rue/puzzles/*.rue`)

| # | Chialisp Source (`puzzles/opus/`) | Rue Source (`puzzles/rue/puzzles/`) | Layer / Role | Key Rue Type-System Enhancements |
| :---: | :--- | :--- | :--- | :--- |
| — | [`include/dao_lib.clib`](../opus/include/dao_lib.clib) + [`include/condition_codes.clib`](../opus/include/condition_codes.clib) | [`puzzles/dao_lib.rue`](puzzles/dao_lib.rue) | Shared Library | Typed `DaoParams`, `RunTailCondition`, CHIP-0025 message mode bitmasks (`SENDER_* \| RECEIVER_*`), and `curry_tree_hash` helpers |
| — | [`include/lockup_lib.clib`](../opus/include/lockup_lib.clib) | [`puzzles/lockup_lib.rue`](puzzles/lockup_lib.rue) | Shared Library | Typed `ActiveVote` (`(proposal_id . voting_end)`) and `VoteArgs` structs shared by both lockup puzzles |
| 1 | [`dao_treasury.clsp`](../opus/dao_treasury.clsp) | [`puzzles/dao_treasury.rue`](puzzles/dao_treasury.rue) | Singleton Inner | Typed `SupplyBucket`, `TreasuryPayload`, `ExecuteArgs`, `ModuleRelayArgs`, `BootstrapArgs`, and `RejectArgs` |
| 2 | [`dao_proposal.clsp`](../opus/dao_proposal.clsp) | [`puzzles/dao_proposal.rue`](puzzles/dao_proposal.rue) | Singleton Inner | Typed `EveProposalLineage`, `StepProposalLineage`, and `VoteRecord` structs with CHIP-0011 `coinid` parent proofs |
| 3 | [`dao_vote_lockup.clsp`](../opus/dao_vote_lockup.clsp) | [`puzzles/dao_vote_lockup.rue`](puzzles/dao_vote_lockup.rue) | CAT2 Inner | Token-weighted vote lockup with typed `ExitLockupArgs` and `AGG_SIG_ME` domain-separated exit authorization |
| 4 | [`dao_member_lockup.clsp`](../opus/dao_member_lockup.clsp) | [`puzzles/dao_member_lockup.rue`](puzzles/dao_member_lockup.rue) | CAT2 Inner | Soulbound 1-person-1-vote (`1p1v`) lockup with non-transferable voting and CAT2 `-113` `RunTailCondition` revocation |
| 5 | [`dao_council.clsp`](../opus/dao_council.clsp) | [`puzzles/dao_council.rue`](puzzles/dao_council.rue) | Singleton Inner | Privacy-preserving M-of-N Merkle multisig supporting CHIP-0043 (MIPS) member puzzles (`RevealedLeaf`) |
| 6 | [`p2_dao_vault.clsp`](../opus/p2_dao_vault.clsp) | [`puzzles/p2_dao_vault.rue`](puzzles/p2_dao_vault.rue) | Custody / Inner | Universal asset vault supporting treasury-authorized `TreasurySpendArgs` and permissionless `AbsorbArgs` consolidation |
| 7 | [`dao_vault_payout.clsp`](../opus/dao_vault_payout.clsp) | [`puzzles/dao_vault_payout.rue`](puzzles/dao_vault_payout.rue) | Delegated Puzzle | Anti-skimming payout puzzle with typed `PayoutSpec` and on-chain change calculation |
| 8 | [`dao_gov_tail.clsp`](../opus/dao_gov_tail.clsp) | [`puzzles/dao_gov_tail.rue`](puzzles/dao_gov_tail.rue) | CAT2 TAIL | Supply-tracking TAIL with `CatTruths`, `GovTailSolution`, mode-`0x1a` treasury verification, and fake-eve defense |
| 9 | [`dao_mint_eve.clsp`](../opus/dao_mint_eve.clsp) | [`puzzles/dao_mint_eve.rue`](puzzles/dao_mint_eve.rue) | CAT2 Inner | Permissionless issuance eve puzzle committing to exact `List<MintOutput>` recipients |
| 10 | [`dao_allowance.clsp`](../opus/dao_allowance.clsp) | [`puzzles/dao_allowance.rue`](puzzles/dao_allowance.rue) | Singleton Inner | Rate-limited per-epoch council allowance module supporting XCH, CAT2, and NFT1 (`NftAssetSpec`) |
| 11 | [`dao_registry.clsp`](../opus/dao_registry.clsp) | [`puzzles/dao_registry.rue`](puzzles/dao_registry.rue) | Singleton Inner | Depth-32 Indexed Merkle Tree (IMT) nullifier registry (`EnrollOp`, `RevokeOp`, `ReenrollOp`) for Sybil-resistant 1p1v DAOs |
| 12 | [`dao_escrow.clsp`](../opus/dao_escrow.clsp) | [`puzzles/dao_escrow.rue`](puzzles/dao_escrow.rue) | Custody / Inner | Milestone + time-vesting grant escrow (`EscrowConfig`, `Tranche`, `EscrowLineage`) with treasury clawback |

---

## 4. Compiled `MOD_HASH` Table (`rue-cli v0.11.0`) & Parity Summary

Compiled CLVM hex artifacts live in [`dist/`](dist/) and un-curried CLVM tree hashes are pinned in [`mod_hashes.json`](mod_hashes.json):

| Puzzle | Rue Compiled Size | Opus Chialisp Size | Rue `MOD_HASH` (`mod_hashes.json`) |
| :--- | ---: | ---: | :--- |
| `dao_treasury` | `5,885 B` | `6,666 B` | `4a24d9d6d7f4bb266b08e609c1e236415a6e9cc9ccf5fa8c0f80c3ca6b3ee6b5` |
| `dao_proposal` | `5,102 B` | `5,174 B` | `e261bf55474ae0f8ac021a344efae3bf4e40030af397a54a229da908fcdd0e30` |
| `dao_vote_lockup` | `1,803 B` | `1,777 B` | `7c2d62bc329ff328148c25444848b79ae92fa57eaf36aff8eb3ee0c69ef0fd6d` |
| `dao_member_lockup` | `1,616 B` | `1,595 B` | `4fed47849c4796980c30ab4d3f2ce2e7fb6910128590817b3543b220f51a1495` |
| `dao_council` | `647 B` | `669 B` | `a5c80b3e9e423755673e1a2b8f535e82c439f01baaea83534a5e94831559ae2a` |
| `p2_dao_vault` | `1,047 B` | `1,256 B` | `231c45fac44d58ce454f722497368a2d30941586d036707f5663196a613dbeee` |
| `dao_vault_payout` | `358 B` | `441 B` | `611ea70fb34d24c0cadaa35da50b14dc7486f3345620f46bd07b4fe13daee323` |
| `dao_gov_tail` | `580 B` | `876 B` | `516adeaf5f4c0ede273aaef0272c1119c7dd1b17869f356ff6d6b42fd01c8c03` |
| `dao_mint_eve` | `250 B` | `291 B` | `510a374dd42b607615d02c577057d7da6ada1d53434c00c836a157e3c4ce10d7` |
| `dao_allowance` | `3,202 B` | `3,131 B` | `214c36463709c1b88a36675e7f30f14e25e256b211b9a4b5d16603667693d569` |
| `dao_registry` | `4,085 B` | `4,021 B` | `92adec9a102b1cda61f7a69304a2010b0e3bcde65788890cbc93cc390d3a025e` |
| `dao_escrow` | `2,647 B` | `2,700 B` | `32d40d9e723e19c74ce23e0733a920441918ccc01b637deaa6b3603e7faf64f8` |
| **Total (12 Puzzles)** | **`27,222 B`** (`-4.81%`) | **`28,597 B`** | **100% Exact Condition & Consensus Parity** |

### Verification & Benchmarking

- **Inline Unit Tests**: `rue test` executes 12 inline unit tests across all 12 `.rue` contracts with zero compiler warnings.
- **Full 136-Suite `chia_rs` Differential Consensus Parity**: `DAO_SUITE=rue python test_opus_dao.py` passes **136/136** `chia_rs` (`MEMPOOL_MODE` + block-mode asymmetry) suites across token-weighted and 1p1v governance lifecycles, positive allowlist payload filtering (`REMARK` + `0x12`/`0x17` `SEND_MESSAGE`), canonical integer encoding, strict 32/48-byte parameter checks, positive vote weights, odd `PROPOSAL_BOND`, and randomized model-checking fuzzers.
- **CLVM Benchmark (`tools/benchmark_opus_vs_rue.py`)**: Across 29 head-to-head `chia_rs` spend scenarios (asserting 100% byte-for-byte condition S-expression set equality), the Rue suite achieves **`-4.81%` total compiled bytes** (`27,222 B` vs. `28,597 B`) and **`-4.14%` lower mean mempool CLVM cost** (`36,229,927` vs. `37,794,039`), with `+5.64%` mean raw CLVM execution cost (`163,306` vs. `154,591`).

