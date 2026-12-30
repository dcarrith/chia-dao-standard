# Chia DAO Standard (`chia-dao-v1`) — 3-Way Compiler Benchmark: Opus Chialisp 26 vs. Rue `0.13.1` vs. Blue `0.6.0`

- **Generated:** `2026-12-30T03:31:32Z`
- **Opus Toolchain:** `chialisp 0.7.0` (`*standard-cl-26*`)
- **Rue Toolchain:** `rue-cli v0.13.1` (`clvmr 0.22.0` HIR/LIR optimizer)
- **Blue Toolchain:** `blue-cli v0.6.0` (Blood capability/linear safety + Z3 SMT `verify` + Two-Sorted E-Graph + Zero-Allocation `(CODE . POOL)` Pair-Slot Threading)

## 1. Suite Summary

| Metric | Opus Chialisp 26 | Rue `0.13.1` | Blue `0.6.0` | Blue vs. Opus | Blue vs. Rue |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Consensus & Attack Suites (`chia_rs` `MEMPOOL_MODE`)** | `140 / 140 PASS` | `140 / 140 PASS` | **`140 / 140 PASS`** | `100% Parity` | `100% Parity` |
| **13 Core `chia-dao-v1` Bytecode Total** | `31,764 B` | `25,554 B` | **`25,548 B`** | **`-19.57%`** | `-0.02%` |
| **All 15 Puzzles (`chia-dao-v1` + `aether_*`) Bytecode Total** | `37,463 B` | `29,797 B` | **`30,125 B`** | **`-19.59%`** | **`+1.10%`** |
| **Mean Runtime CLVM Exec Cost (31 Scenarios)** | `1,255,659` | `1,078,410` | **`1,082,881`** | **`-13.76%`** | **`+0.41%`** |
| **Mean Total Mempool Cost (`Exec + 12k/B`, 31 Scenarios)** | `40,968,691` | `34,581,635` | **`34,485,849`** | **`-15.82%`** | **`-0.28%`** |

## 2. Per-Module Bytecode Size & Compile Latency (All 15 Puzzles)

| # | Puzzle Module | Layer | Opus (B) | Rue (B) | Blue (B) | Blue vs. Opus | Blue vs. Rue | Compile ms (Opus / Rue / Blue) |
| :---: | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| 1 | `dao_treasury` | Singleton Inner | `6,156` | `4,861` | **`4,660`** | `-24.30%` | `-4.13%` | `60122.4 / 2013.9 / 107.8` |
| 2 | `dao_proposal` | Singleton Inner | `4,701` | `3,755` | **`3,648`** | `-22.40%` | `-2.85%` | `6745.8 / 2219.2 / 93.5` |
| 3 | `dao_vote_lockup` | CAT2 Inner | `1,703` | `1,457` | **`1,534`** | `-9.92%` | `+5.28%` | `2450.7 / 1818.0 / 70.8` |
| 4 | `dao_member_lockup` | CAT2 Inner | `1,535` | `1,314` | **`1,399`** | `-8.86%` | `+6.47%` | `3713.6 / 1377.2 / 49.0` |
| 5 | `dao_council` | Singleton Inner | `633` | `519` | **`501`** | `-20.85%` | `-3.47%` | `67.8 / 1750.5 / 41.8` |
| 6 | `p2_dao_vault` | Custody / Inner | `1,210` | `1,021` | **`1,055`** | `-12.81%` | `+3.33%` | `2124.4 / 1704.8 / 76.8` |
| 7 | `dao_vault_payout` | Delegated Puzzle | `417` | `288` | **`232`** | `-44.36%` | `-19.44%` | `287.9 / 1432.0 / 29.9` |
| 8 | `dao_gov_tail` | CAT2 TAIL | `750` | `568` | **`653`** | `-12.93%` | `+14.96%` | `320.4 / 1604.5 / 27.3` |
| 9 | `dao_mint_eve` | CAT2 Inner | `273` | `192` | **`166`** | `-39.19%` | `-13.54%` | `99.9 / 1711.7 / 33.4` |
| 10 | `dao_allowance` | Singleton Inner | `3,091` | `2,461` | **`2,587`** | `-16.31%` | `+5.12%` | `2521.0 / 1656.3 / 56.1` |
| 11 | `dao_registry` | Singleton Inner | `3,899` | `3,237` | **`3,274`** | `-16.03%` | `+1.14%` | `1246.5 / 1423.2 / 92.3` |
| 12 | `dao_escrow` | Custody / Inner | `2,550` | `2,020` | **`2,010`** | `-21.18%` | `-0.50%` | `2316.9 / 1319.7 / 117.3` |
| 13 | `dao_shrincs_member` | CHIP-0043 Member | `4,846` | `3,861` | **`3,829`** | `-20.99%` | `-0.83%` | `898.3 / 1375.2 / 79.3` |
| 14 | `aether_mirror_slot` | 0-Mojo Slot Inner | `1,292` | `1,123` | **`1,179`** | `-8.75%` | `+4.99%` | `536.4 / 1490.2 / 32.4` |
| 15 | `aether_registry_singleton` | Singleton Inner | `4,407` | `3,120` | **`3,398`** | `-22.90%` | `+8.91%` | `13039.9 / 1625.3 / 154.5` |

## 3. Runtime CLVM Execution & Total Mempool Cost (All 31 Spend Scenarios)

| Scenario | Puzzle | Opus Mempool | Rue Mempool | Blue Mempool | Blue vs. Opus | Blue vs. Rue | Exec Cost (Opus / Rue / Blue) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| Mint Eve — Single Recipient Issuance | `dao_mint_eve` | `4,240,753` | `3,267,980` | **`2,955,623`** | `-30.30%` | `-9.56%` | `4,753 / 3,980 / 3,623` |
| Mint Eve — 5-Recipient Batch Issuance | `dao_mint_eve` | `8,212,824` | `7,237,251` | **`6,924,155`** | `-15.69%` | `-4.33%` | `16,824 / 13,251 / 12,155` |
| Vault Payout — Single Grant Output + Vault Change | `dao_vault_payout` | `6,658,088` | `5,107,488` | **`4,433,884`** | `-33.41%` | `-13.19%` | `10,088 / 7,488 / 5,884` |
| Vault Payout — 4-Recipient Split + Exact Change | `dao_vault_payout` | `7,772,988` | `6,220,723` | **`5,547,130`** | `-28.64%` | `-10.83%` | `20,988 / 16,723 / 15,130` |
| P2 DAO Vault — Action 1: Treasury-Authorized Spend (Mode 0x12) | `p2_dao_vault` | `16,637,345` | `14,369,092` | **`14,770,573`** | `-11.22%` | `+2.79%` | `41,345 / 41,092 / 34,573` |
| P2 DAO Vault — Action 2: Permissionless Absorb of 2 Sibling Coins | `p2_dao_vault` | `17,108,572` | `14,840,845` | **`15,242,672`** | `-10.91%` | `+2.71%` | `32,572 / 32,845 / 26,672` |
| P2 DAO Vault — Action 3: Absorbed Sibling Coin Merge (Mode 0x17) | `p2_dao_vault` | `16,047,588` | `13,779,547` | **`14,186,538`** | `-11.60%` | `+2.95%` | `3,588 / 3,547 / 2,538` |
| Gov TAIL — 1p1v Membership Mint (Mode 0x1a Supply Verification) | `dao_gov_tail` | `11,582,864` | `9,399,096` | **`10,409,105`** | `-10.13%` | `+10.75%` | `26,864 / 27,096 / 17,105` |
| Gov TAIL — Token Eve Mint with Vault Parent Fake-Eve Defense | `dao_gov_tail` | `12,376,791` | `10,193,023` | **`11,203,032`** | `-9.48%` | `+9.91%` | `28,791 / 29,023 / 19,032` |
| Vote Lockup — Action 1: Cast Token-Weighted Vote + Prune Expired Windows | `dao_vote_lockup` | `23,956,038` | `21,003,892` | **`21,912,949`** | `-8.53%` | `+4.33%` | `100,038 / 99,892 / 84,949` |
| Vote Lockup — Action 2: Timelocked Exit After All Voting Windows Close | `dao_vote_lockup` | `23,449,372` | `20,495,785` | **`21,419,096`** | `-8.66%` | `+4.50%` | `25,372 / 23,785 / 23,096` |
| Member Lockup — Action 1: Cast Soulbound 1-Person-1-Vote Ballot (Mode 0x3a) | `dao_member_lockup` | `20,991,923` | `18,340,899` | **`19,345,741`** | `-7.84%` | `+5.48%` | `87,923 / 88,899 / 73,741` |
| Member Lockup — Action 2: Key Revocation Melt via CAT2 TAIL Magic (-113) | `dao_member_lockup` | `20,282,133` | `17,630,718` | **`18,650,133`** | `-8.05%` | `+5.78%` | `2,133 / 2,718 / 2,133` |
| DAO Council — 1-of-1 Merkle Member Spend | `dao_council` | `9,110,795` | `7,740,662` | **`7,524,293`** | `-17.41%` | `-2.80%` | `38,795 / 36,662 / 36,293` |
| DAO Council — 2-of-2 Binary Merkle Tree Multisig Spend | `dao_council` | `9,372,766` | `8,001,389` | **`7,784,301`** | `-16.95%` | `-2.71%` | `60,766 / 57,389 / 56,301` |
| DAO Allowance — XCH Council Payout Within Epoch Cap | `dao_allowance` | `41,970,594` | `34,405,567` | **`35,892,317`** | `-14.48%` | `+4.32%` | `210,594 / 205,567 / 180,317` |
| DAO Allowance — CAT2 Payout with CHIP-0014 Epoch Roll Reset | `dao_allowance` | `42,446,095` | `34,882,042` | **`36,361,513`** | `-14.33%` | `+4.24%` | `242,095 / 238,042 / 205,513` |
| DAO Escrow — Action 1: Time-Locked Tranche Release | `dao_escrow` | `33,704,134` | `27,335,915` | **`27,207,518`** | `-19.28%` | `-0.47%` | `104,134 / 95,915 / 87,518` |
| DAO Escrow — Action 1: Milestone-Approved Tranche Release + Parent Check | `dao_escrow` | `35,323,442` | `28,958,136` | **`28,829,354`** | `-18.38%` | `-0.44%` | `67,442 / 62,136 / 53,354` |
| DAO Escrow — Action 2: Treasury Clawback Cancel (Mode 0x12) | `dao_escrow` | `34,084,169` | `27,720,171` | **`27,593,541`** | `-19.04%` | `-0.46%` | `52,169 / 48,171 / 41,541` |
| DAO Registry — Depth-32 IMT Member Enrollment + Issuer Attestation | `dao_registry` | `79,388,431` | `71,417,739` | **`71,829,390`** | `-9.52%` | `+0.58%` | `884,431 / 857,739 / 825,390` |
| DAO Registry — Depth-32 IMT Member Key Revocation & Supply -1 Melt | `dao_registry` | `66,317,786` | `58,359,949` | **`58,775,385`** | `-11.37%` | `+0.71%` | `533,786 / 519,949 / 491,385` |
| DAO Registry — Depth-32 IMT Key Rotation (Reenroll Preserving Votes Hash) | `dao_registry` | `66,353,590` | `58,395,260` | **`58,807,364`** | `-11.37%` | `+0.71%` | `569,590 / 555,260 / 523,364` |
| DAO Proposal — Action 1: Eve Lineage Proof + Tally 3 Vote Records | `dao_proposal` | `66,413,610` | `55,062,743` | **`53,713,289`** | `-19.12%` | `-2.45%` | `365,610 / 366,743 / 301,289` |
| DAO Proposal — Action 2: Step Lineage Proof + Finalize Passing Proposal to QUEUED | `dao_proposal` | `62,336,642` | `50,984,034` | **`49,655,813`** | `-20.34%` | `-2.61%` | `248,642 / 248,034 / 203,813` |
| DAO Proposal — Action 3: Timelocked Execution (Mode 0x12 to Treasury + Melt) | `dao_proposal` | `62,704,714` | `51,351,403` | **`50,035,257`** | `-20.20%` | `-2.56%` | `184,714 / 183,403 / 151,257` |
| DAO Treasury — Action 3: Genesis Bootstrap + Initial Token Mint | `dao_treasury` | `79,807,194` | `64,258,388` | **`61,829,339`** | `-22.53%` | `-3.78%` | `211,194 / 202,388 / 185,339` |
| DAO Treasury — Action 1: Governance Execute + Relative Quorum Snapshot | `dao_treasury` | `81,183,683` | `65,637,744` | **`63,191,784`** | `-22.16%` | `-3.73%` | `291,683 / 285,744 / 251,784` |
| DAO Treasury — Action 2: Module Relay (Registry Supply Update + Log Prune) | `dao_treasury` | `80,515,906` | `64,968,018` | **`62,530,474`** | `-22.34%` | `-3.75%` | `247,906 / 240,018 / 214,474` |
| SHRINCS Member — Stateful FXMSS/WOTS+C Post-Quantum Spend (Depth 1, 548 B Sig) | `dao_shrincs_member` | `70,728,296` | `58,242,732` | **`57,917,940`** | `-18.11%` | `-0.56%` | `4,368,296 / 3,702,732 / 3,761,940` |
| SHRINCS Member — Stateless SLH-DSA Post-Quantum Spend (Height 255, 5,777 B Sig) | `dao_shrincs_member` | `158,950,304` | `142,422,480` | **`142,581,836`** | `-10.30%` | `+0.11%` | `29,842,304 / 25,134,480 / 25,677,836` |
