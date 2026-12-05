# Chia DAO Standard (`chia-dao-v1`) — Chialisp (`puzzles/opus`) vs. Rue (`puzzles/rue`) Performance & Benchmark Report

- **Generated:** `2026-12-05T13:48:43Z`
- **Access Classification:** `FOUNDER_DID_ONLY` (Restricted to Verified DAO Founding Members)
- **Standard:** `CHIP-dcarrith-chia-dao-standard` (`chia-dao-v1`)
- **Chialisp Toolchain:** `chialisp 0.7.0` (`*standard-cl-26*` + Bram Cohen's `chia-gaming` `shapes.clib` / `pack.clib` + `chialisp-shrincs` `shrincs.clib`)
- **Rue Toolchain:** `rue-cli v0.13.1` by Rigidity (`xch-dev/rue`, `clvmr 0.22.0` HIR/LIR optimizer)
- **Execution VM:** `clvm_rs` (`run_chia_program`, `COST_PER_BYTE = 12,000`, `MAX_COST = 11,000,000,000`)

---

## 1. Executive Summary

| Metric | Chialisp (`puzzles/opus`) | Rue (`puzzles/rue`) | Delta (`Rue vs Opus`) |
| :--- | :---: | :---: | :---: |
| **Puzzles Compiled & Verified** | `13 / 13` | `13 / 13` | `100% Parity` |
| **Automated Test Assertions** | `140 / 140 PASS (412/412 Arms)` | `140 / 140 Consensus + 14 / 14 Inline + 31 VM Spends PASS` | `100% PASS` |
| **Total Compiled CLVM Bytecode** | `31,764 bytes` | `25,554 bytes` | `-19.55%` |
| **Total Suite Compile Time (13 puzzles)** | `29035.01 ms` | `6793.88 ms` | `-22241.13 ms` |
| **Mean Runtime CLVM Execution Cost** | `1,255,659` | `1,078,410` | `-14.12%` |
| **Mean Total Mempool Cost (Exec + 12k/B)** | `40,968,691` | `34,581,635` | `-15.59%` |

---

## 2. Per-Puzzle Bytecode, AST & Compilation Benchmark (All 13 Modules)

| # | Puzzle Module | Layer | Opus Size (B) | Rue Size (B) | Size Delta | Opus Atoms/Pairs | Rue Atoms/Pairs | Opus Compile (ms) | Rue Compile (ms) |
| :---: | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 1 | `dao_treasury` | Singleton Inner | `6,156` | `4,861` | `-21.04%` | `2494/2493` | `2242/2241` | `20917.75` | `540.28` |
| 2 | `dao_proposal` | Singleton Inner | `4,701` | `3,755` | `-20.12%` | `1931/1930` | `1671/1670` | `2436.06` | `479.94` |
| 3 | `dao_vote_lockup` | CAT2 Inner | `1,703` | `1,457` | `-14.45%` | `716/715` | `645/644` | `879.59` | `456.86` |
| 4 | `dao_member_lockup` | CAT2 Inner | `1,535` | `1,314` | `-14.40%` | `635/634` | `581/580` | `1234.48` | `554.62` |
| 5 | `dao_council` | Singleton Inner | `633` | `519` | `-18.01%` | `292/291` | `260/259` | `32.19` | `441.57` |
| 6 | `p2_dao_vault` | Custody / Inner | `1,210` | `1,021` | `-15.62%` | `487/486` | `433/432` | `805.81` | `585.91` |
| 7 | `dao_vault_payout` | Delegated Puzzle | `417` | `288` | `-30.94%` | `178/177` | `144/143` | `119.73` | `472.24` |
| 8 | `dao_gov_tail` | CAT2 TAIL | `750` | `568` | `-24.27%` | `260/259` | `216/215` | `120.89` | `459.57` |
| 9 | `dao_mint_eve` | CAT2 Inner | `273` | `192` | `-29.67%` | `122/121` | `96/95` | `37.74` | `468.58` |
| 10 | `dao_allowance` | Singleton Inner | `3,091` | `2,461` | `-20.38%` | `1209/1208` | `1028/1027` | `827.36` | `755.42` |
| 11 | `dao_registry` | Singleton Inner | `3,899` | `3,237` | `-16.98%` | `1690/1689` | `1467/1466` | `482.89` | `504.33` |
| 12 | `dao_escrow` | Custody / Inner | `2,550` | `2,020` | `-20.78%` | `1037/1036` | `896/895` | `811.46` | `467.00` |
| 13 | `dao_shrincs_member` | CHIP-0043 Member | `4,846` | `3,861` | `-20.33%` | `2182/2181` | `1790/1789` | `329.06` | `607.56` |

### 2.1 Per-Module Size & Representative Spend Mempool Cost (`Opus → Rue`)

| # | Puzzle Module | Layer | Opus Size (B) | Rue Size (B) | Size Delta | Representative Spend Mempool Cost (Opus → Rue) | Mempool Delta |
| :---: | :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| 1 | `dao_treasury` | Singleton Inner | `6,156 B` | `4,861 B` | **`-21.04%`** | `81,183,683` → `65,637,744` (Gov Execute) | **`-19.15%`** |
| 2 | `dao_proposal` | Singleton Inner | `4,701 B` | `3,755 B` | **`-20.12%`** | `66,413,610` → `55,062,743` (3-Vote Tally) | **`-17.09%`** |
| 3 | `dao_vote_lockup` | CAT2 Inner | `1,703 B` | `1,457 B` | **`-14.45%`** | `23,956,038` → `21,003,892` (Cast Vote) | **`-12.32%`** |
| 4 | `dao_member_lockup` | CAT2 Inner | `1,535 B` | `1,314 B` | **`-14.40%`** | `20,991,923` → `18,340,899` (1p1v Ballot) | **`-12.63%`** |
| 5 | `dao_council` | Singleton Inner | `633 B` | `519 B` | **`-18.01%`** | `9,372,766` → `8,001,389` (2-of-2 Multisig) | **`-14.63%`** |
| 6 | `p2_dao_vault` | Custody / Inner | `1,210 B` | `1,021 B` | **`-15.62%`** | `16,637,345` → `14,369,092` (Mode `0x12`) | **`-13.63%`** |
| 7 | `dao_vault_payout` | Delegated Puzzle | `417 B` | `288 B` | **`-30.94%`** | `6,658,088` → `5,107,488` (Payout + Change) | **`-23.29%`** |
| 8 | `dao_gov_tail` | CAT2 TAIL | `750 B` | `568 B` | **`-24.27%`** | `11,582,864` → `9,399,096` (Mode `0x1a` Mint) | **`-18.85%`** |
| 9 | `dao_mint_eve` | CAT2 Inner | `273 B` | `192 B` | **`-29.67%`** | `4,240,753` → `3,267,980` (Single Mint) | **`-22.94%`** |
| 10 | `dao_allowance` | Singleton Inner | `3,091 B` | `2,461 B` | **`-20.38%`** | `41,970,594` → `34,405,567` (Epoch Payout) | **`-18.02%`** |
| 11 | `dao_registry` | Singleton Inner | `3,899 B` | `3,237 B` | **`-16.98%`** | `79,388,431` → `71,417,739` (Depth-32 IMT) | **`-10.04%`** |
| 12 | `dao_escrow` | Custody / Inner | `2,550 B` | `2,020 B` | **`-20.78%`** | `33,704,134` → `27,335,915` (Tranche Release) | **`-18.89%`** |
| 13 | `dao_shrincs_member` | CHIP-0043 Member | `4,846 B` | `3,861 B` | **`-20.33%`** | `70,728,296` → `58,242,732` (PQ Stateful) | **`-17.65%`** |

---

## 3. Compiled CLVM Module Tree Hashes (`mod_hash`)

| # | Puzzle Module | Chialisp `mod_hash` (`puzzles/opus`) | Rue `mod_hash` (`puzzles/rue`) |
| :---: | :--- | :--- | :--- |
| 1 | `dao_treasury` | `0xed0b858428edd82a844b487487f1e712da8c5f6ad0f898059f1f85d0d5c2b540` | `0x067860e9b27b5670780dab4933a351df2cc5c6d53cf141aff19c9ad484d918dc` |
| 2 | `dao_proposal` | `0x38ba8d8d96a4284cea2933b61479dfff3018413b6894b0110496780fbb1bef50` | `0x28c6d92fd131c81c322bf3736f3c2c04b5f2646f90d7ac781146bb4d183b9a3f` |
| 3 | `dao_vote_lockup` | `0x8f9c441a8b57b276059e4e354ec135b4cd70aaea225620537116ac125ae842a8` | `0x68d4763ec36064c56d138739b52c98eb4d8f74f31fb13fe1abc767d2f791f2bd` |
| 4 | `dao_member_lockup` | `0x98ac7545fcc2f3677d98f025388aec4aa5b678e409dc90b2d0b28663993c3fb7` | `0x554af9dccb11b3e13a72f05b49f95de71f92b5b00bd692d56739b49d891ffb2e` |
| 5 | `dao_council` | `0x7c4c34a7346792a5beb926d1f02ae7fa276c98ea6497fd0ad1b32cfd3e33edb3` | `0x43aa5a9837716cf0ded2d3acecc101cfcfd549578a55e07fea0a551925f80590` |
| 6 | `p2_dao_vault` | `0xeae1dff467b98157c74213386f612c18175368410f21c0489a59ee2f233a8aa1` | `0x96600fdd7ca245d2b7f6c86efbfc66fe88b9adc4881a0e8d04cff589db4919af` |
| 7 | `dao_vault_payout` | `0xcdc29022a3562282b449bf5ee8d966b9af687452ecac9cdee208842de13083c0` | `0x1e88fa27b8b2b4c2957653171ac6aa0fbeccf377f35e286b8ace2f69c2a7455e` |
| 8 | `dao_gov_tail` | `0xc84c61d9d49cf3c622b9de837930757a632ec29f560185455c9a5f187e84f074` | `0xfaaf57e2949b673ebfed5280eed3c11b9517fcc175493ec6c6efe27eaf6afcc4` |
| 9 | `dao_mint_eve` | `0x17ff95b91ff791a735eca2e6ba5642afc6124c241fe7563ccaa055269b961c03` | `0xe745920ceeb98b7692c2689944d9230b3f919861466db4509caa7b3abf8e3b2c` |
| 10 | `dao_allowance` | `0x3287563352b08e120f8b0bfd97136968269c5ef97a1d51ede0a6ec12517abb40` | `0x6dd0fb9f29228d950accfda32740be5bc0540bbe1817bd6cb6966000d05e9bd6` |
| 11 | `dao_registry` | `0x802fe5eb21cee4bac7dc17a283ff5244519aea8168639aeabc6d3af080adc3f6` | `0xf49d1e206948c7cb6c9f5460648e0a3299efac995410b74e24b599738fe23131` |
| 12 | `dao_escrow` | `0x92309316675eba3908f77a863b5daf16fca995589e503614bd281df1cd062d74` | `0x3fd2d32bc7d9dc6a17729ada301a1be62d0bcdd121661b698ae9776181e84c30` |
| 13 | `dao_shrincs_member` | `0xd74fb6b6a8edad5914efce8f0c6f43513d361bea95f7942b806b0e99ead81144` | `0x13bc482898ecc791b35701490d341add1a90dc64d6e208c82cd7e16d319e7787` |

---

## 4. Runtime CLVM Execution Cost & Latency Benchmark (31 Spend Scenarios)

Every scenario below curries the compiled puzzle with realistic governance state, executes the spend inside `clvm_rs` (`run_chia_program`), asserts 100% identical consensus condition opcodes, and measures both raw CLVM VM execution cost, total mempool cost (including `12,000 cost/byte`), and wall-clock execution time (averaged over 50 runs).

| Scenario | Puzzle | Conds | Opus Exec Cost | Rue Exec Cost | Exec Delta | Opus Mempool Cost | Rue Mempool Cost | Total Delta | Opus (µs) | Rue (µs) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Mint Eve — Single Recipient Issuance | `dao_mint_eve` | `2` | `4,753` | `3,980` | `-16.26%` | `4,240,753` | `3,267,980` | `-22.94%` | `3.1` | `2.8` |
| Mint Eve — 5-Recipient Batch Issuance | `dao_mint_eve` | `6` | `16,824` | `13,251` | `-21.24%` | `8,212,824` | `7,237,251` | `-11.88%` | `6.3` | `5.1` |
| Vault Payout — Single Grant Output + Vault Change | `dao_vault_payout` | `3` | `10,088` | `7,488` | `-25.77%` | `6,658,088` | `5,107,488` | `-23.29%` | `4.9` | `4.2` |
| Vault Payout — 4-Recipient Split + Exact Change | `dao_vault_payout` | `6` | `20,988` | `16,723` | `-20.32%` | `7,772,988` | `6,220,723` | `-19.97%` | `7.5` | `6.6` |
| P2 DAO Vault — Action 1: Treasury-Authorized Spend (Mode 0x12) | `p2_dao_vault` | `2` | `41,345` | `41,092` | `-0.61%` | `16,637,345` | `14,369,092` | `-13.63%` | `12.9` | `11.4` |
| P2 DAO Vault — Action 2: Permissionless Absorb of 2 Sibling Coins | `p2_dao_vault` | `5` | `32,572` | `32,845` | `+0.84%` | `17,108,572` | `14,840,845` | `-13.25%` | `11.4` | `10.7` |
| P2 DAO Vault — Action 3: Absorbed Sibling Coin Merge (Mode 0x17) | `p2_dao_vault` | `2` | `3,588` | `3,547` | `-1.14%` | `16,047,588` | `13,779,547` | `-14.13%` | `6.0` | `5.5` |
| Gov TAIL — 1p1v Membership Mint (Mode 0x1a Supply Verification) | `dao_gov_tail` | `1` | `26,864` | `27,096` | `+0.86%` | `11,582,864` | `9,399,096` | `-18.85%` | `8.2` | `7.7` |
| Gov TAIL — Token Eve Mint with Vault Parent Fake-Eve Defense | `dao_gov_tail` | `1` | `28,791` | `29,023` | `+0.81%` | `12,376,791` | `10,193,023` | `-17.64%` | `9.5` | `11.1` |
| Vote Lockup — Action 1: Cast Token-Weighted Vote + Prune Expired Windows | `dao_vote_lockup` | `5` | `100,038` | `99,892` | `-0.15%` | `23,956,038` | `21,003,892` | `-12.32%` | `30.1` | `23.5` |
| Vote Lockup — Action 2: Timelocked Exit After All Voting Windows Close | `dao_vote_lockup` | `3` | `25,372` | `23,785` | `-6.25%` | `23,449,372` | `20,495,785` | `-12.60%` | `13.1` | `12.7` |
| Member Lockup — Action 1: Cast Soulbound 1-Person-1-Vote Ballot (Mode 0x3a) | `dao_member_lockup` | `5` | `87,923` | `88,899` | `+1.11%` | `20,991,923` | `18,340,899` | `-12.63%` | `21.1` | `21.1` |
| Member Lockup — Action 2: Key Revocation Melt via CAT2 TAIL Magic (-113) | `dao_member_lockup` | `1` | `2,133` | `2,718` | `+27.43%` | `20,282,133` | `17,630,718` | `-13.07%` | `8.8` | `7.4` |
| DAO Council — 1-of-1 Merkle Member Spend | `dao_council` | `2` | `38,795` | `36,662` | `-5.50%` | `9,110,795` | `7,740,662` | `-15.04%` | `12.0` | `11.1` |
| DAO Council — 2-of-2 Binary Merkle Tree Multisig Spend | `dao_council` | `3` | `60,766` | `57,389` | `-5.56%` | `9,372,766` | `8,001,389` | `-14.63%` | `18.4` | `14.8` |
| DAO Allowance — XCH Council Payout Within Epoch Cap | `dao_allowance` | `5` | `210,594` | `205,567` | `-2.39%` | `41,970,594` | `34,405,567` | `-18.02%` | `53.0` | `45.1` |
| DAO Allowance — CAT2 Payout with CHIP-0014 Epoch Roll Reset | `dao_allowance` | `7` | `242,095` | `238,042` | `-1.67%` | `42,446,095` | `34,882,042` | `-17.82%` | `56.7` | `58.8` |
| DAO Escrow — Action 1: Time-Locked Tranche Release | `dao_escrow` | `5` | `104,134` | `95,915` | `-7.89%` | `33,704,134` | `27,335,915` | `-18.89%` | `31.3` | `27.2` |
| DAO Escrow — Action 1: Milestone-Approved Tranche Release + Parent Check | `dao_escrow` | `7` | `67,442` | `62,136` | `-7.87%` | `35,323,442` | `28,958,136` | `-18.02%` | `23.8` | `20.4` |
| DAO Escrow — Action 2: Treasury Clawback Cancel (Mode 0x12) | `dao_escrow` | `3` | `52,169` | `48,171` | `-7.66%` | `34,084,169` | `27,720,171` | `-18.67%` | `19.0` | `18.6` |
| DAO Registry — Depth-32 IMT Member Enrollment + Issuer Attestation | `dao_registry` | `5` | `884,431` | `857,739` | `-3.02%` | `79,388,431` | `71,417,739` | `-10.04%` | `183.7` | `189.9` |
| DAO Registry — Depth-32 IMT Member Key Revocation & Supply -1 Melt | `dao_registry` | `4` | `533,786` | `519,949` | `-2.59%` | `66,317,786` | `58,359,949` | `-12.00%` | `124.3` | `112.3` |
| DAO Registry — Depth-32 IMT Key Rotation (Reenroll Preserving Votes Hash) | `dao_registry` | `5` | `569,590` | `555,260` | `-2.52%` | `66,353,590` | `58,395,260` | `-11.99%` | `124.8` | `124.2` |
| DAO Proposal — Action 1: Eve Lineage Proof + Tally 3 Vote Records | `dao_proposal` | `9` | `365,610` | `366,743` | `+0.31%` | `66,413,610` | `55,062,743` | `-17.09%` | `82.4` | `75.2` |
| DAO Proposal — Action 2: Step Lineage Proof + Finalize Passing Proposal to QUEUED | `dao_proposal` | `5` | `248,642` | `248,034` | `-0.24%` | `62,336,642` | `50,984,034` | `-18.21%` | `62.4` | `57.8` |
| DAO Proposal — Action 3: Timelocked Execution (Mode 0x12 to Treasury + Melt) | `dao_proposal` | `7` | `184,714` | `183,403` | `-0.71%` | `62,704,714` | `51,351,403` | `-18.11%` | `54.8` | `49.4` |
| DAO Treasury — Action 3: Genesis Bootstrap + Initial Token Mint | `dao_treasury` | `5` | `211,194` | `202,388` | `-4.17%` | `79,807,194` | `64,258,388` | `-19.48%` | `64.6` | `67.5` |
| DAO Treasury — Action 1: Governance Execute + Relative Quorum Snapshot | `dao_treasury` | `5` | `291,683` | `285,744` | `-2.04%` | `81,183,683` | `65,637,744` | `-19.15%` | `131.8` | `98.7` |
| DAO Treasury — Action 2: Module Relay (Registry Supply Update + Log Prune) | `dao_treasury` | `6` | `247,906` | `240,018` | `-3.18%` | `80,515,906` | `64,968,018` | `-19.31%` | `101.5` | `79.4` |
| SHRINCS Member — Stateful FXMSS/WOTS+C Post-Quantum Spend (Depth 1, 548 B Sig) | `dao_shrincs_member` | `1` | `4,368,296` | `3,702,732` | `-15.24%` | `70,728,296` | `58,242,732` | `-17.65%` | `874.7` | `660.5` |
| SHRINCS Member — Stateless SLH-DSA Post-Quantum Spend (Height 255, 5,777 B Sig) | `dao_shrincs_member` | `1` | `29,842,304` | `25,134,480` | `-15.78%` | `158,950,304` | `142,422,480` | `-10.40%` | `5531.3` | `4642.2` |

---

## 5. Architectural Findings & Compiler Comparison

1. **Bytecode Footprint Reduction (`31,764 B` Chialisp 26 vs. `25,554 B` Rue `0.13.1`, `-19.55%` Suite Delta)**:
   - Across all 13 `chia-dao-v1` modules, upgrading to `chialisp 0.7.0` (`*standard-cl-26*`) and `rue-cli v0.13.1` (`for..in`/`for..fold` comprehensions, `assert` grouping, improper-tail struct layouts, `inline fn` leaf helpers, and LIR `#537 inline-small-functions` + `#643 const-tree-hash-release-inlining`) makes **Rue `0.13.1` smaller in `13` of `13` modules**, saving `6,210 bytes` (`-19.55%`) across the full suite.
   - **Governance & Module Highlights**: `dao_treasury` (`6,156 B` → `4,861 B`, `-21.04%`), `dao_proposal` (`4,701 B` → `3,755 B`, `-20.12%`), `dao_registry` (`3,899 B` → `3,237 B`, `-16.98%`), `dao_allowance` (`3,091 B` → `2,461 B`, `-20.38%`), `dao_escrow` (`2,550 B` → `2,020 B`, `-20.78%`), and `dao_gov_tail` (`750 B` → `568 B`, `-24.27%`). Chialisp 26 preserves human-readable `(x "...")` diagnostic raise strings on-chain, whereas Rue strips release-mode `assert` diagnostics to bare `(x)`.
   - **Post-Quantum `dao_shrincs_member` (`bramcohen/chialisp-shrincs` Port)**: `dao_shrincs_member` compiles to **`4,846 B`** in Chialisp 26 vs. **`3,861 B`** in Rue `0.13.1` (`-20.33%`), and Rue `0.13.1` reduces raw CLVM execution cost by **`~15.2%–16.6%`** across both stateful FXMSS/WOTS+C (`548–4,619 B`) and stateless SLH-DSA (`5,777 B`) verification paths by inlining `shrincs_thash`, `shrincs_address`, `shrincs_prefix`, and `shrincs_nibble` inside recursive hash loops.
2. **Compilation Speed, Static Typing & Runtime Cost Tradeoffs**:
   - **Compile-time velocity & static safety**: `rue-cli v0.13.1` compiles all 13 modules in **`6793.88 ms`** (with `unused = "deny"`, exhaustiveness checks, and 14 inline `test` blocks), compared to **`29035.01 ms`** for Chialisp 26 (`chialisp 0.7.0`, deterministic source-path CSE dominance).
   - **Runtime CLVM & mempool costs**: Across all 31 spend scenarios, mean raw CLVM execution cost drops from **`1,255,659` to `1,078,410` (`-14.12%`)**, and mean total mempool cost drops from **`40,968,691` to `34,581,635` (`-15.59%`)**.
3. **100% Consensus Condition & Adversarial Security Parity (`140/140` Suites + `31/31` Exact VM Spends)**:
   - Across all **31 benchmarked spend scenarios** and all **140 `chia_rs` consensus & adversarial test suites**, the compiled Chialisp 26 and Rue `0.13.1` programs emit 100% byte-for-byte identical consensus condition sets (`CREATE_COIN`, `SEND_MESSAGE`, `RECEIVE_MESSAGE`, `AGG_SIG_ME`, `AGG_SIG_UNSAFE`, `ASSERT_MY_*`, `ASSERT_*_ABSOLUTE`, `ASSERT_*_RELATIVE`) and enforce identical canonical-integer, byte-length, positive-allowlist, strict solution-argument, and post-quantum SHRINCS signature invariants.

---

## 6. Acknowledgments & Language Design Credits

- **Bram Cohen** — Creator of Chia, CLVM, and Chialisp, author of the compile-time shape, raw tree-packing (`pack`), inline argument-identity (`li`), and `curry_hashes` patterns in [`Chia-Network/chia-gaming`](https://github.com/Chia-Network/chia-gaming/blob/main/clsp/std/shapes.md) adapted in `puzzles/opus/include/`, and author of [`bramcohen/chialisp-shrincs`](https://github.com/bramcohen/chialisp-shrincs) (`verify.clsp`, Apache-2.0) ported into `include/shrincs.clib`, `dao_shrincs_member.clsp`, `shrincs_lib.rue`, and `dao_shrincs_member.rue`.
- **Rigidity (Brandon Haggstrom)** — Creator and lead architect of the **[Rue](https://rue-lang.com)** programming language ([`xch-dev/rue`](https://github.com/xch-dev/rue)) and the `rue-cli` HIR/LIR optimizing CLVM compiler powering the companion `puzzles/rue/` implementation, as well as foundational Chia puzzle/driver tooling across `chia_rs` and [`Chia-Network/chia-for-agents`](https://github.com/Chia-Network/chia-for-agents).
