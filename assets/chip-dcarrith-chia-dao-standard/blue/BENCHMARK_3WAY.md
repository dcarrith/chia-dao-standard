# Chia DAO Standard (`chia-dao-v1`) — 3-Way Compiler Benchmark: Opus Chialisp 26 vs. Rue `0.13.1` vs. Blue `0.7.0`

- **Generated:** `2026-12-30T16:45:21Z`
- **Opus Toolchain:** `chialisp 0.7.0` (`*standard-cl-26*`)
- **Rue Toolchain:** `rue-cli v0.13.1` (`clvmr 0.22.0` HIR/LIR optimizer)
- **Blue Toolchain:** `blue-cli v0.7.0` (Blood capability/linear safety + Z3 SMT `verify` & Translation Validation + Two-Sorted E-Graph + Unified `Q_CURRY` + `(CODE . POOL)` Pair-Slot Threading)

## 1. Suite Summary

| Metric | Opus Chialisp 26 | Rue `0.13.1` | Blue `0.7.0` | Blue vs. Opus | Blue vs. Rue |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Consensus & Attack Suites (`chia_rs` `MEMPOOL_MODE`)** | `140 / 140 PASS` | `140 / 140 PASS` | **`140 / 140 PASS`** | `100% Parity` | `100% Parity` |
| **13 Core `chia-dao-v1` Bytecode Total** | `31,764 B` | `25,554 B` | **`24,161 B`** | **`-23.94%`** | `-5.45%` |
| **All 15 Puzzles (`chia-dao-v1` + `aether_*`) Bytecode Total** | `37,463 B` | `29,797 B` | **`28,466 B`** | **`-24.02%`** | **`-4.47%`** |
| **Mean Runtime CLVM Exec Cost (31 Scenarios)** | `1,255,659` | `1,078,410` | **`1,096,839`** | **`-12.65%`** | **`+1.71%`** |
| **Mean Total Mempool Cost (`Exec + 12k/B`, 31 Scenarios)** | `40,968,691` | `34,581,635` | **`33,131,420`** | **`-19.13%`** | **`-4.19%`** |

## 2. Per-Module Bytecode Size & Compile Latency (All 15 Puzzles)

| # | Puzzle Module | Layer | Opus (B) | Rue (B) | Blue (B) | Blue vs. Opus | Blue vs. Rue | Compile ms (Opus / Rue / Blue) |
| :---: | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| 1 | `dao_treasury` | Singleton Inner | `6,156` | `4,861` | **`4,519`** | `-26.59%` | `-7.04%` | `75182.3 / 1558.2 / 213.1` |
| 2 | `dao_proposal` | Singleton Inner | `4,701` | `3,755` | **`3,481`** | `-25.95%` | `-7.30%` | `8914.7 / 2434.0 / 173.8` |
| 3 | `dao_vote_lockup` | CAT2 Inner | `1,703` | `1,457` | **`1,367`** | `-19.73%` | `-6.18%` | `2891.7 / 1380.1 / 90.2` |
| 4 | `dao_member_lockup` | CAT2 Inner | `1,535` | `1,314` | **`1,232`** | `-19.74%` | `-6.24%` | `4329.8 / 2521.4 / 101.0` |
| 5 | `dao_council` | Singleton Inner | `633` | `519` | **`501`** | `-20.85%` | `-3.47%` | `93.8 / 1825.3 / 48.6` |
| 6 | `p2_dao_vault` | Custody / Inner | `1,210` | `1,021` | **`916`** | `-24.30%` | `-10.28%` | `2542.5 / 2841.2 / 134.6` |
| 7 | `dao_vault_payout` | Delegated Puzzle | `417` | `288` | **`232`** | `-44.36%` | `-19.44%` | `381.4 / 1936.5 / 68.0` |
| 8 | `dao_gov_tail` | CAT2 TAIL | `750` | `568` | **`528`** | `-29.60%` | `-7.04%` | `584.0 / 2159.8 / 40.5` |
| 9 | `dao_mint_eve` | CAT2 Inner | `273` | `192` | **`166`** | `-39.19%` | `-13.54%` | `103.0 / 1741.1 / 42.1` |
| 10 | `dao_allowance` | Singleton Inner | `3,091` | `2,461` | **`2,420`** | `-21.71%` | `-1.67%` | `2755.9 / 1981.6 / 104.1` |
| 11 | `dao_registry` | Singleton Inner | `3,899` | `3,237` | **`3,099`** | `-20.52%` | `-4.26%` | `1636.7 / 1964.5 / 218.3` |
| 12 | `dao_escrow` | Custody / Inner | `2,550` | `2,020` | **`1,871`** | `-26.63%` | `-7.38%` | `2797.9 / 2126.7 / 292.4` |
| 13 | `dao_shrincs_member` | CHIP-0043 Member | `4,846` | `3,861` | **`3,829`** | `-20.99%` | `-0.83%` | `1299.9 / 1655.3 / 113.4` |
| 14 | `aether_mirror_slot` | 0-Mojo Slot Inner | `1,292` | `1,123` | **`1,040`** | `-19.50%` | `-7.39%` | `796.7 / 1639.2 / 54.2` |
| 15 | `aether_registry_singleton` | Singleton Inner | `4,407` | `3,120` | **`3,265`** | `-25.91%` | `+4.65%` | `16625.5 / 1933.8 / 670.2` |

## 3. Runtime CLVM Execution & Total Mempool Cost (All 31 Spend Scenarios)

| Scenario | Puzzle | Opus Mempool | Rue Mempool | Blue Mempool | Blue vs. Opus | Blue vs. Rue | Exec Cost (Opus / Rue / Blue) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| Mint Eve — Single Recipient Issuance | `dao_mint_eve` | `4,240,753` | `3,267,980` | **`2,955,623`** | `-30.30%` | `-9.56%` | `4,753 / 3,980 / 3,623` |
| Mint Eve — 5-Recipient Batch Issuance | `dao_mint_eve` | `8,212,824` | `7,237,251` | **`6,924,155`** | `-15.69%` | `-4.33%` | `16,824 / 13,251 / 12,155` |
| Vault Payout — Single Grant Output + Vault Change | `dao_vault_payout` | `6,658,088` | `5,107,488` | **`4,433,884`** | `-33.41%` | `-13.19%` | `10,088 / 7,488 / 5,884` |
| Vault Payout — 4-Recipient Split + Exact Change | `dao_vault_payout` | `7,772,988` | `6,220,723` | **`5,547,130`** | `-28.64%` | `-10.83%` | `20,988 / 16,723 / 15,130` |
| P2 DAO Vault — Action 1: Treasury-Authorized Spend (Mode 0x12) | `p2_dao_vault` | `16,637,345` | `14,369,092` | **`13,107,763`** | `-21.21%` | `-8.78%` | `41,345 / 41,092 / 39,763` |
| P2 DAO Vault — Action 2: Permissionless Absorb of 2 Sibling Coins | `p2_dao_vault` | `17,108,572` | `14,840,845` | **`13,580,016`** | `-20.62%` | `-8.50%` | `32,572 / 32,845 / 32,016` |
| P2 DAO Vault — Action 3: Absorbed Sibling Coin Merge (Mode 0x17) | `p2_dao_vault` | `16,047,588` | `13,779,547` | **`12,518,538`** | `-21.99%` | `-9.15%` | `3,588 / 3,547 / 2,538` |
| Gov TAIL — 1p1v Membership Mint (Mode 0x1a Supply Verification) | `dao_gov_tail` | `11,582,864` | `9,399,096` | **`8,918,452`** | `-23.00%` | `-5.11%` | `26,864 / 27,096 / 26,452` |
| Gov TAIL — Token Eve Mint with Vault Parent Fake-Eve Defense | `dao_gov_tail` | `12,376,791` | `10,193,023` | **`9,712,363`** | `-21.53%` | `-4.72%` | `28,791 / 29,023 / 28,363` |
| Vote Lockup — Action 1: Cast Token-Weighted Vote + Prune Expired Windows | `dao_vote_lockup` | `23,956,038` | `21,003,892` | **`19,923,297`** | `-16.83%` | `-5.14%` | `100,038 / 99,892 / 99,297` |
| Vote Lockup — Action 2: Timelocked Exit After All Voting Windows Close | `dao_vote_lockup` | `23,449,372` | `20,495,785` | **`19,415,096`** | `-17.20%` | `-5.27%` | `25,372 / 23,785 / 23,096` |
| Member Lockup — Action 1: Cast Soulbound 1-Person-1-Vote Ballot (Mode 0x3a) | `dao_member_lockup` | `20,991,923` | `18,340,899` | **`17,356,089`** | `-17.32%` | `-5.37%` | `87,923 / 88,899 / 88,089` |
| Member Lockup — Action 2: Key Revocation Melt via CAT2 TAIL Magic (-113) | `dao_member_lockup` | `20,282,133` | `17,630,718` | **`16,646,133`** | `-17.93%` | `-5.58%` | `2,133 / 2,718 / 2,133` |
| DAO Council — 1-of-1 Merkle Member Spend | `dao_council` | `9,110,795` | `7,740,662` | **`7,524,293`** | `-17.41%` | `-2.80%` | `38,795 / 36,662 / 36,293` |
| DAO Council — 2-of-2 Binary Merkle Tree Multisig Spend | `dao_council` | `9,372,766` | `8,001,389` | **`7,784,301`** | `-16.95%` | `-2.71%` | `60,766 / 57,389 / 56,301` |
| DAO Allowance — XCH Council Payout Within Epoch Cap | `dao_allowance` | `41,970,594` | `34,405,567` | **`33,913,207`** | `-19.20%` | `-1.43%` | `210,594 / 205,567 / 205,207` |
| DAO Allowance — CAT2 Payout with CHIP-0014 Epoch Roll Reset | `dao_allowance` | `42,446,095` | `34,882,042` | **`34,389,386`** | `-18.98%` | `-1.41%` | `242,095 / 238,042 / 237,386` |
| DAO Escrow — Action 1: Time-Locked Tranche Release | `dao_escrow` | `33,704,134` | `27,335,915` | **`25,546,497`** | `-24.20%` | `-6.55%` | `104,134 / 95,915 / 94,497` |
| DAO Escrow — Action 1: Milestone-Approved Tranche Release + Parent Check | `dao_escrow` | `35,323,442` | `28,958,136` | **`27,166,544`** | `-23.09%` | `-6.19%` | `67,442 / 62,136 / 58,544` |
| DAO Escrow — Action 2: Treasury Clawback Cancel (Mode 0x12) | `dao_escrow` | `34,084,169` | `27,720,171` | **`25,930,731`** | `-23.92%` | `-6.46%` | `52,169 / 48,171 / 46,731` |
| DAO Registry — Depth-32 IMT Member Enrollment + Issuer Attestation | `dao_registry` | `79,388,431` | `71,417,739` | **`69,761,215`** | `-12.13%` | `-2.32%` | `884,431 / 857,739 / 857,215` |
| DAO Registry — Depth-32 IMT Member Key Revocation & Supply -1 Melt | `dao_registry` | `66,317,786` | `58,359,949` | **`56,702,969`** | `-14.50%` | `-2.84%` | `533,786 / 519,949 / 518,969` |
| DAO Registry — Depth-32 IMT Key Rotation (Reenroll Preserving Votes Hash) | `dao_registry` | `66,353,590` | `58,395,260` | **`56,738,637`** | `-14.49%` | `-2.84%` | `569,590 / 555,260 / 554,637` |
| DAO Proposal — Action 1: Eve Lineage Proof + Tally 3 Vote Records | `dao_proposal` | `66,413,610` | `55,062,743` | **`51,775,036`** | `-22.04%` | `-5.97%` | `365,610 / 366,743 / 367,036` |
| DAO Proposal — Action 2: Step Lineage Proof + Finalize Passing Proposal to QUEUED | `dao_proposal` | `62,336,642` | `50,984,034` | **`47,693,851`** | `-23.49%` | `-6.45%` | `248,642 / 248,034 / 245,851` |
| DAO Proposal — Action 3: Timelocked Execution (Mode 0x12 to Treasury + Melt) | `dao_proposal` | `62,704,714` | `51,351,403` | **`48,060,061`** | `-23.35%` | `-6.41%` | `184,714 / 183,403 / 180,061` |
| DAO Treasury — Action 3: Genesis Bootstrap + Initial Token Mint | `dao_treasury` | `79,807,194` | `64,258,388` | **`60,154,575`** | `-24.63%` | `-6.39%` | `211,194 / 202,388 / 202,575` |
| DAO Treasury — Action 1: Governance Execute + Relative Quorum Snapshot | `dao_treasury` | `81,183,683` | `65,637,744` | **`61,533,505`** | `-24.20%` | `-6.25%` | `291,683 / 285,744 / 285,505` |
| DAO Treasury — Action 2: Module Relay (Registry Supply Update + Log Prune) | `dao_treasury` | `80,515,906` | `64,968,018` | **`60,860,904`** | `-24.41%` | `-6.32%` | `247,906 / 240,018 / 236,904` |
| SHRINCS Member — Stateful FXMSS/WOTS+C Post-Quantum Spend (Depth 1, 548 B Sig) | `dao_shrincs_member` | `70,728,296` | `58,242,732` | **`57,917,940`** | `-18.11%` | `-0.56%` | `4,368,296 / 3,702,732 / 3,761,940` |
| SHRINCS Member — Stateless SLH-DSA Post-Quantum Spend (Height 255, 5,777 B Sig) | `dao_shrincs_member` | `158,950,304` | `142,422,480` | **`142,581,836`** | `-10.30%` | `+0.11%` | `29,842,304 / 25,134,480 / 25,677,836` |
