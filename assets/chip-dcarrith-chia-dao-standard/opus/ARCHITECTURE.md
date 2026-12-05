# `chia-dao-v1` architecture

This document maps every feature of the proposed DAO standard to the puzzles and messages that enforce it. It covers the reference Chialisp 26 puzzles in [puzzles/opus](.) (plus the companion Rue `v0.13.1` suite in [puzzles/rue](../rue)) and the [CHIP draft](../../chips/chip-dcarrith-chia-dao-standard.md).

**Legend.**
- `0x12`, `0x3a`, `0x17`, `0x13` and `0x1a` are CHIP-25 message modes. See [§17](#17-message-signature-and-mode-catalogue) for the bit layout.
- **Bold** text means a check enforced on-chain.
- Dotted arrows are permissionless actions that anyone can take.

---

## 1. System map

```mermaid
flowchart TB
  subgraph OFF["Off-chain actors"]
    HOLD["Token holders / members - BLS owner keys"]
    AGG["Vote aggregator - optional, untrusted"]
    PROPOSER["Proposer - posts PROPOSAL_BOND"]
    ISSUER["Issuer key - identity checks for 1p1v"]
    ANY["Anyone - finalize, execute, expire, reject, bootstrap, absorb"]
  end

  subgraph GOV["Governance plane"]
    VL["dao_vote_lockup - CAT2 inner, token-weighted"]
    ML["dao_member_lockup - CAT2 inner, 1 member = 1 mojo"]
    P["dao_proposal singleton - one per proposal, tallies in curried state"]
    GUARD["Guardian - dao_council singleton, M-of-N"]
  end

  subgraph CTRL["Control plane"]
    T["dao_treasury singleton - TREASURY_ID = launcher id - PARAMS, MODULES, QUORUM_BPS, SUPPLY_LOG"]
  end

  subgraph MODS["Modules - listed in MODULES with a perms bitmask"]
    ALLOW["dao_allowance singleton - perm 1 vault - per-asset epoch caps"]
    REG["dao_registry singleton - perm 2 supply - indexed Merkle tree of nullifiers"]
    COUNCIL["Council - dao_council singleton, M-of-N"]
    REGISTRAR["Registrar - dao_council singleton, M-of-N"]
  end

  subgraph ASSETS["Asset plane - all share VAULT_PH = curry(p2_dao_vault, MOD_HASH, TREASURY_ID)"]
    VX["p2_dao_vault - bare XCH"]
    VC["CAT2(any TAIL) around p2_dao_vault"]
    VN["NFT1 state + ownership layers around p2_dao_vault"]
    PAYOUT["dao_vault_payout - delegated puzzle, pays list + change"]
  end

  subgraph SUPPLY["Supply plane"]
    TAIL["dao_gov_tail(TREASURY_ID, EVE_PARENT_PH) - TAIL of gov or membership CAT"]
    EVE["dao_mint_eve(OUTPUTS) - mint template"]
  end

  HOLD -->|"AGG_SIG_ME chia-dao-v1-vote"| AGG
  AGG -->|"batches lockup spends + proposal spend"| VL
  VL -->|"0x3a vote: coin id to proposal ph"| P
  ML -->|"0x3a vote: coin id to proposal ph"| P
  PROPOSER -->|"launch with bond"| P
  GUARD -->|"0x17 chia-dao-v1-veto, before sunset"| P
  P -->|"0x12 EXEC_HASH after timelock, inside window"| T
  T -->|"0x13 chia-dao-v1-reject + bond amount"| P

  COUNCIL -->|"0x12 chia-dao-v1-payout"| ALLOW
  ALLOW -->|"0x12 chia-dao-v1-module: vault request"| T
  REGISTRAR -->|"0x12 chia-dao-v1-registry"| REG
  ISSUER -->|"AGG_SIG_UNSAFE chia-dao-v1-attest"| REG
  REG -->|"0x12 chia-dao-v1-module: supply requests"| T

  T -->|"0x12 tree(delegated puzzle)"| VX
  T -->|"0x12 tree(delegated puzzle)"| VC
  T -->|"0x12 tree(delegated puzzle)"| VN
  VX -->|"runs"| PAYOUT
  VC -->|"runs"| PAYOUT

  T -->|"0x1a chia-dao-v1-supply(amount)"| TAIL
  TAIL -->|"authorizes eve"| EVE
  EVE -->|"creates exactly OUTPUTS"| VL
  EVE -->|"creates exactly OUTPUTS"| ML

  ANY -.->|"finalize / execute / expire"| P
  ANY -.->|"bootstrap / reject"| T
  ANY -.->|"absorb"| VX

  ESC["dao_escrow - bare / CAT / NFT inner - tranches, milestones, clawback, expiry"]
  PAYOUT -->|"pays a grant into"| ESC
  COUNCIL -->|"0x12 chia-dao-v1-escrow-release (as ARBITER)"| ESC
  T -->|"0x12 / 0x17 chia-dao-v1-escrow-cancel or -release (passed proposal)"| ESC
  ESC -->|"refund unreleased funds to REFUND_PH"| VX
  ANY -.->|"vest unlocked tranche / expire"| ESC
```

**Design in one paragraph.** The treasury singleton is the DAO's identity, and it **holds no funds**. Every asset sits in `p2_dao_vault` coins, which only move when the treasury sends them a CHIP-25 message committing to the exact delegated puzzle. The treasury acts on three kinds of authority:
1. A **passed proposal**. It rebuilds the proposal's full puzzle hash under its *own* `PARAMS`.
2. A **listed module**, limited to that module's perms.
3. A **one-time genesis payload**, whose hash is committed at launch.

It also owns the governance-token supply: the TAIL accepts only treasury supply messages, so the treasury's `SUPPLY_LOG` is exact by construction.

---

## 2. Coin anatomy: layers and curried state

```mermaid
flowchart LR
  subgraph TREAS["Treasury coin, amount 1"]
    direction LR
    S1["singleton_top_layer_v1_1 - SINGLETON_STRUCT(TREASURY_ID)"] --> T1["dao_treasury - MOD_HASH, PARAMS, MODULES, QUORUM_BPS, SUPPLY_LOG"]
  end
  subgraph PROPC["Proposal coin, amount PROPOSAL_BOND (odd)"]
    direction LR
    S2["singleton_top_layer_v1_1 - SINGLETON_STRUCT(PROPOSAL_ID)"] --> P1["dao_proposal - PARAMS, PROPOSAL_ID, PROPOSER_PH, EXEC_HASH, VOTING_START, VOTING_END, STATE, YES, NO, ABSTAIN"]
  end
  subgraph LOCK["Vote lockup coin, amount = voting weight"]
    direction LR
    C1["CAT2 - GOV_TAIL hash"] --> L1["dao_vote_lockup - MOD_HASH, MAX_LOCK_BLOCKS, OWNER_PUBKEY, ACTIVE_VOTES"]
  end
  subgraph MEMB["Membership coin, amount 1"]
    direction LR
    C2["CAT2 - membership GOV_TAIL hash"] --> M1["dao_member_lockup - same curry as vote lockup, no exit"]
  end
  subgraph EVEC["Mint eve coin, amount = total minted"]
    direction LR
    C3["CAT2 - GOV_TAIL hash"] --> E1["dao_mint_eve - OUTPUTS = ((ph amount memos) ...)"]
  end
  subgraph VAULT["Vault coins"]
    direction LR
    V0["p2_dao_vault - MOD_HASH, TREASURY_ID"]
    C4["CAT2 - any TAIL"] --> V1["p2_dao_vault"]
    N1["NFT1 state layer"] --> N2["NFT1 ownership layer"] --> V2["p2_dao_vault"]
  end
  subgraph MODC["Module coins, amount 1"]
    direction LR
    S3["singleton_top_layer_v1_1 - allowance launcher id"] --> A1["dao_allowance - MOD_HASH, CONFIG, EPOCH_START, EPOCH_SPENT"]
    S4["singleton_top_layer_v1_1 - registry launcher id"] --> R1["dao_registry - MOD_HASH, CONFIG, ROOT, SIZE"]
  end
  subgraph COUNC["Council / guardian / registrar coins, amount 1"]
    direction LR
    S5["singleton_top_layer_v1_1"] --> K1["dao_council - M, MEMBERS_ROOT"]
  end
```

| Puzzle | Layer | Curried state | Solution (summary) |
|---|---|---|---|
| `dao_treasury` | singleton inner | `MOD_HASH PARAMS MODULES QUORUM_BPS SUPPLY_LOG` | `(1 execute) (2 module relay) (3 bootstrap) (4 reject)` |
| `dao_proposal` | singleton inner | `PARAMS PROPOSAL_ID PROPOSER_PH EXEC_HASH VOTING_START VOTING_END STATE YES NO ABSTAIN` | `(lineage action args)`, actions 1 vote, 2 finalize, 3 execute, 4 veto, 5 expire, 6 reject |
| `dao_vote_lockup` | CAT2 inner | `MOD_HASH MAX_LOCK_BLOCKS OWNER_PUBKEY ACTIVE_VOTES` | `(1 vote)` / `(2 exit)` |
| `dao_member_lockup` | CAT2 inner | same | `(1 vote)` / `(2 revoke)` (no exit or transfer) |
| `dao_gov_tail` | CAT2 TAIL | `TREASURY_ID EVE_PARENT_PH` | `(treasury_inner_ph vault_parent_id vault_amount)` |
| `dao_mint_eve` | CAT2 inner | `OUTPUTS` | `(tail_reveal tail_solution)` |
| `dao_allowance` | singleton inner (module) | `MOD_HASH CONFIG EPOCH_START EPOCH_SPENT` | `(council_inner_ph treasury_inner_ph asset payments new_epoch_start)` |
| `dao_registry` | singleton inner (module) | `MOD_HASH CONFIG ROOT SIZE` | `(registrar_inner_ph treasury_inner_ph ops)` |
| `p2_dao_vault` | bare / CAT / NFT inner | `MOD_HASH TREASURY_ID` | `(1 treasury) (2 absorb) (3 absorbed)` |
| `dao_vault_payout` | delegated puzzle | `CHANGE_PH PAYMENTS` | `(my_amount)` |
| `dao_council` | singleton inner | `M MEMBERS_ROOT` | `(delegated_puzzle delegated_solution member_proof)` |

---

## 3. Identity binding: what pins what

Every puzzle hash in the system derives from `TREASURY_ID`. That is why no actor can substitute a look-alike coin.

```mermaid
flowchart TB
  LID["Treasury launcher coin id = TREASURY_ID"]
  LID --> VPH["VAULT_PH = curry(p2_dao_vault, MOD_HASH, TREASURY_ID)"]
  LID --> GT["GOV_TAIL = curry(dao_gov_tail, TREASURY_ID, EVE_PARENT_PH)"]
  VPH --> GT
  LID --> PARAMS["PARAMS list: TREASURY_ID, PROPOSAL_MOD_HASH, LOCKUP_MOD_HASH, GOV_TAIL_HASH, MAX_LOCK_BLOCKS, VAULT_PH, GUARDIAN_ID, GUARDIAN_SUNSET, QUORUM, PASS_BPS, MIN_REVIEW_BLOCKS, MIN_VOTING_BLOCKS, TIMELOCK_SECONDS, EXECUTION_WINDOW_SECONDS, PROPOSAL_BOND"]
  GT --> PARAMS
  VPH --> PARAMS
  PARAMS -->|"curried identically"| TCUR["dao_treasury(MOD_HASH, PARAMS, ...)"]
  PARAMS -->|"curried identically"| PCUR["dao_proposal(PARAMS, ...)"]
  TCUR -->|"rebuilds queued proposal ph with ITS OWN PARAMS"| PCUR
  GT -->|"lockup coin id rebuilt from CAT(GOV_TAIL, lockup(owner, votes))"| LOCKS["vote / member lockups"]
  LID -->|"MODULES entries are launcher ids"| MODS2["module singletons"]
  LID -->|"CONFIG TREASURY_ID"| MODS2
  GID["GUARDIAN_ID, COUNCIL_ID, REGISTRAR_ID = council launcher ids"] --> PARAMS
  GID --> MODS2
```

Consequences:
- **A proposal can't choose weaker rules.** The treasury only accepts a proposal whose puzzle hash it rebuilds from its own `PARAMS`.
- **Changing `PARAMS` cancels in-flight proposals.** It doesn't re-score them after the fact.
- **Council membership can rotate without touching the treasury.** Only a launcher ID is pinned, so the council singleton can change its own `MEMBERS_ROOT`.

---

## 4. Proposal lifecycle

```mermaid
stateDiagram-v2
  state "Eve spend: parent = launcher, all tallies nil, born at least MIN_REVIEW_BLOCKS before VOTING_START, window >= MIN_VOTING_BLOCKS, 1 <= PASS_BPS <= 10000" as Eve
  state "VOTING (STATE 0)" as Voting
  state "QUEUED (STATE 1)" as Queued
  state "Executed: treasury runs payload, bond to proposer" as Executed
  state "Failed, quorum met: bond to proposer" as FailRefund
  state "Failed, quorum missed: bond to vault (spam deterrent)" as FailForfeit
  state "Late close: passed but not queued before VOTING_END + MAX_LOCK_BLOCKS, bond to proposer" as Late
  state "Vetoed: guardian 0x17 before GUARDIAN_SUNSET, bond to vault" as Vetoed
  state "Expired: TIMELOCK + WINDOW elapsed, bond to proposer" as Expired
  state "Rejected: treasury 0x13 proves relative quorum failed, bond to vault" as Rejected

  [*] --> Eve: launcher creates singleton with amount PROPOSAL_BOND
  Eve --> Voting
  Voting --> Voting: vote batch, height before VOTING_END, lineage proof
  Voting --> Queued: finalize, passed, before deadline
  Voting --> FailRefund: finalize, not passed, turnout at least QUORUM
  Voting --> FailForfeit: finalize, turnout below QUORUM
  Voting --> Late: finalize late flag, after deadline
  Queued --> Executed: execute, after TIMELOCK_SECONDS, before TIMELOCK + EXECUTION_WINDOW
  Queued --> Vetoed: veto
  Queued --> Expired: expire
  Queued --> Rejected: reject
  Executed --> [*]
  FailRefund --> [*]
  FailForfeit --> [*]
  Late --> [*]
  Vetoed --> [*]
  Expired --> [*]
  Rejected --> [*]
```

**Pass rule, checked at finalize:**
- `YES + NO + ABSTAIN ≥ QUORUM` (the absolute floor);
- `YES > 0`;
- `YES / (YES + NO) ≥ PASS_BPS / 10000`;
- `VOTING_END − VOTING_START ≥ MIN_VOTING_BLOCKS`.

The **relative** quorum is checked later by the treasury ([§7](#7-relative-quorum-supply_log-and-the-snapshot)).

**Lineage, so tallies can be trusted.**
- The eve spend asserts `ASSERT_MY_PARENT_ID PROPOSAL_ID` with canonical nil tallies, `VOTING_END − VOTING_START ≥ MIN_VOTING_BLOCKS`, and `1 ≤ PASS_BPS ≤ 10000`.
- Every later spend rebuilds its parent's coin ID with `coinid` from the claimed previous state.

By induction, the tallies come only from verified vote messages. A melt uses the singleton `-113` magic and pays `BOND − 1` (even), so `PROPOSAL_BOND` must be odd.

---

## 5. Voting

```mermaid
sequenceDiagram
  autonumber
  actor Owner as Lockup owner
  participant Agg as Aggregator (untrusted)
  participant Lock as Lockup coin - CAT2(GOV_TAIL) + dao_vote_lockup
  participant Prop as Proposal singleton (VOTING)
  Owner->>Agg: AGG_SIG_ME over chia-dao-v1-vote (proposal_id, choice, voting_end, prune_height)
  Note over Agg: Signature is NOT bound to the proposal's current coin, so the aggregator can rebase it onto the newest proposal coin
  Agg->>Lock: spend action 1 (proposal_id, proposal_inner_ph, choice, voting_end, prune_height, my_amount)
  Note over Lock: proposal_id not in ACTIVE_VOTES (no re-vote)
  Note over Lock: ASSERT_HEIGHT_ABSOLUTE voting_end - MAX_LOCK_BLOCKS (no far-future lock grief)
  Note over Lock: prune entries with end at or below prune_height, proven by ASSERT_HEIGHT_ABSOLUTE
  Note over Lock: ASSERT_MY_AMOUNT (no CAT-ring under-report)
  Lock->>Prop: SEND_MESSAGE 0x3a vote(choice), sender = full coin id, receiver = singleton_ph(proposal_id, inner)
  Lock->>Lock: recreate with ACTIVE_VOTES + (proposal_id . voting_end), same amount
  Agg->>Prop: spend action 1 with records (lockup_parent amount owner_pk active_votes_hash choice) ...
  Note over Prop: rebuild each lockup coin id = coinid(parent, CAT(GOV_TAIL, lockup(owner, votes_hash)), amount)
  Note over Prop: RECEIVE_MESSAGE 0x3a from that exact coin, matched 1 to 1 by consensus
  Note over Prop: height before VOTING_END, voter's voting_end equals curried VOTING_END
  Note over Prop: add amount to YES, NO or ABSTAIN, recreate with lineage proof
  Note over Lock: EXIT (vote lockup only): ASSERT_HEIGHT_ABSOLUTE max(voting_end in ACTIVE_VOTES) + AGG_SIG_ME chia-dao-v1-exit(tree(delegated puzzle))
```

**Capacity.** A vote batch costs ≈ 133M for one lockup, plus ≈ 54.8M for each additional lockup. So **up to 98 lockups fit in one bundle**, under the 5.5B per-bundle mempool limit. **1p1v** uses the same vote path through `lockup_lib.clib`. The membership coin's amount is 1, so each identity carries a weight of 1.

---

## 6. Finalize and execute

```mermaid
sequenceDiagram
  autonumber
  participant Any as Anyone
  participant Prop as Proposal singleton
  participant Tre as Treasury singleton
  participant Vault as p2_dao_vault coin(s)
  participant Pay as dao_vault_payout
  Any->>Prop: finalize (height at or after VOTING_END)
  Prop->>Prop: passed and before VOTING_END + MAX_LOCK_BLOCKS, recreate as QUEUED (STATE 1)
  Note over Prop: TIMELOCK_SECONDS - guardian review window - veto possible
  Any->>Prop: execute (treasury_inner_ph)
  Note over Prop: ASSERT_SECONDS_RELATIVE TIMELOCK
  Note over Prop: ASSERT_BEFORE_SECONDS_RELATIVE TIMELOCK + EXECUTION_WINDOW
  Prop->>Tre: SEND_MESSAGE 0x12 EXEC_HASH to singleton_ph(TREASURY_ID, treasury_inner_ph)
  Prop-->>Any: melt, bond to proposer
  Any->>Tre: action 1 (proposal_id proposer_ph voting_start voting_end yes no abstain payload now_h)
  Note over Tre: exec_hash = tree(payload)
  Note over Tre: rebuild QUEUED proposal full ph with OWN PARAMS
  Note over Tre: RECEIVE_MESSAGE 0x12 exec_hash from that ph
  Note over Tre: if QUORUM_BPS: relative quorum vs snapshot (section 7)
  Note over Tre: payload = (new_inner_ph supply_ops . conditions)
  Note over Tre: conditions: CREATE_COIN forbidden, SEND_MESSAGE modes 0x1a / 0x13 forbidden (numeric compare)
  Note over Tre: supply_ops: one 0x1a message each + SUPPLY_LOG update (melts must target VAULT_PH)
  Note over Tre: new_inner_ph: migrate (exclusive with supply_ops)
  Tre->>Vault: SEND_MESSAGE 0x12 tree(delegated_puzzle) to vault coin ph
  Tre->>Tre: recreate (same or migrated inner), ASSERT_MY_AMOUNT 1
  Vault->>Pay: run delegated puzzle with executor-chosen solution
  Pay-->>Any: CREATE_COIN each payment + change to VAULT_PH (computed on-chain)
```

---

## 7. Relative quorum, `SUPPLY_LOG` and the snapshot

```mermaid
flowchart TB
  subgraph WRITE["Write path - any supply change (supply_op or module supply request)"]
    W1["delta = sum of mint / melt amounts"] --> W2["caller supplies now_h - ASSERT_HEIGHT_ABSOLUTE now_h and ASSERT_BEFORE_HEIGHT_ABSOLUTE now_h + 64"]
    W2 --> W3["G = 1 + MAX_LOCK_BLOCKS / 32 - bucket k = max(now_h / G, newest k), never backwards"]
    W3 --> W4{"k equals newest bucket?"}
    W4 -->|"yes"| W5["update entry: supply += delta, peak = max(peak, new supply)"]
    W4 -->|"no"| W6["prepend (k, new supply, max(old supply, new supply))"]
    W5 --> W7["prune entries older than 3 x MAX_LOCK_BLOCKS + 64, keep one carry-in entry"]
    W6 --> W7
    W7 --> W8["log bounded at about 100 entries for ANY MAX_LOCK_BLOCKS - supply below 0 raises"]
  end
  subgraph READ["Read path - execute (action 1) and reject (action 4)"]
    R1["s_eff = max(VOTING_START, VOTING_END - MAX_LOCK_BLOCKS) - first height any lockup could vote"] --> R2["supply_at(s_eff) = max peak over buckets touching [s_eff - 64, s_eff], and the supply carried in from the newest entry older than that window"]
    R2 --> R3["turnout = YES + NO + ABSTAIN"]
    R3 --> R4{"QUORUM_BPS x snapshot at most turnout x 10000?"}
    R4 -->|"met"| R5["execute allowed - reject raises"]
    R4 -->|"not met"| R6["execute raises - reject allowed"]
    R1 --> R7["ASSERT_BEFORE_HEIGHT_ABSOLUTE s_eff + 3 x MAX_LOCK_BLOCKS - never reads a pruned entry"]
  end
  W8 -.->|"SUPPLY_LOG curried into next treasury coin"| R2
```

| Property | Why it holds | Evidence |
|---|---|---|
| **Never under-counts** the supply at `s_eff` | Every bucket that could hold a change on either side of `s` contributes its peak. A melt can't be back-dated below a height it landed after. | `a_snapshot_backdated_melt`, `f_supply_log` |
| **Never decreases** once `s_eff` is past | Later changes only add peaks; pruning keeps everything inside the retention window | `f_supply_log`, `t_reject_relative_quorum` |
| Over-count is bounded | Only changes within about `G + 64` blocks after `s_eff` can raise the bar | `t_snapshot_midflight_mint` |
| **Bounded size** | Bucketing plus pruning | `t_log_bounded` |
| Exact supply | `dao_gov_tail` refuses any mint or melt without a treasury `0x1a` message | `a_mint_no_proposal`, `a_raw_supply_message*`, `a_quorum_tracks_supply` |
| Stamp honesty | `now_h` is within 64 blocks of the real height | `a_supply_slack` |

Before bootstrap, `SUPPLY_LOG = (genesis_payload_hash)`. A DAO with a foreign TAIL starts at `((0 0 0))` with `QUORUM_BPS = 0`.

---

## 8. Reject: closing a proposal that can never execute

```mermaid
sequenceDiagram
  autonumber
  participant Any as Anyone
  participant Tre as Treasury singleton
  participant Prop as Proposal singleton (QUEUED)
  Any->>Tre: action 4 (proposal_id proposer_ph voting_start voting_end yes no abstain exec_hash)
  Note over Tre: requires QUORUM_BPS nonzero
  Note over Tre: rebuild QUEUED proposal ph with OWN PARAMS
  Note over Tre: verdict = relative quorum vs snapshot, raises if MET
  Tre->>Prop: SEND_MESSAGE 0x13 sha256(chia-dao-v1-reject, proposal_id), receiver = proposal ph + amount PROPOSAL_BOND
  Tre->>Tre: recreate unchanged + ASSERT_BEFORE_HEIGHT_ABSOLUTE s_eff + RETENTION
  Any->>Prop: action 6 reject (treasury_inner_ph)
  Prop->>Prop: RECEIVE_MESSAGE 0x13 from singleton_ph(TREASURY_ID, treasury_inner_ph)
  Prop-->>Any: melt, bond to VAULT_PH (forfeit)
```

The snapshot never decreases, so exactly one of execute and reject can ever succeed for a given proposal. Mode `0x13` is filtered from payload conditions and used by no module relay, so a reject message can't be forged or confused with anything else (`a_reject_quorum_met`, `a_reject_forged`, `a_payload_forged_reject_mode`).

---

## 9. Genesis bootstrap: an enforced initial supply

```mermaid
sequenceDiagram
  autonumber
  participant Dep as Deployer
  participant L as Treasury launcher
  participant Tre as Treasury singleton (genesis-pending)
  participant V as Bare XCH vault coin
  participant E as Eve CAT(GOV_TAIL, dao_mint_eve(OUTPUTS))
  participant TL as dao_gov_tail
  Dep->>L: launch singleton(TREASURY_ID, dao_treasury(..., SUPPLY_LOG = (sha256tree(genesis_payload)))), amount 1
  Dep->>V: fund VAULT_PH with the initial supply in XCH
  Note over Tre: actions 1, 2 and 4 refused - awaiting genesis
  Dep->>Tre: action 3 (payload now_h) - anyone may run it, ONCE
  Note over Tre: tree(payload) must equal the committed hash
  Note over Tre: run payload against log ((0 0 0))
  Tre->>V: 0x12 delegated puzzle that creates the eve CAT coin with amount = total
  Tre->>E: 0x1a chia-dao-v1-supply(total) to CAT(GOV_TAIL, mint_eve(OUTPUTS))
  V->>E: creates eve (parent = a vault coin, as EVE_PARENT_PH = VAULT_PH requires)
  E->>TL: TAIL runs: receives 0x1a from treasury, checks eve parent puzzle is VAULT_PH
  E-->>Dep: creates exactly OUTPUTS (usually initial vote lockups)
  Tre->>Tre: recreate with SUPPLY_LOG recording (bucket, total, total) - the genesis hash is gone, so bootstrap can never run again
```

A 1p1v DAO can use an empty genesis `(() ())` and enroll members through the registry (`t_bootstrap`, `a_bootstrap_twice`, `a_bootstrap_wrong_payload`, `a_before_genesis`).

---

## 10. Governance mint and melt

```mermaid
flowchart LR
  subgraph MINT["Mint - passed payload"]
    M1["payload vault message: bare XCH vault coin creates eve CAT(gov, mint_eve(OUTPUTS)) amount total"] --> M2["supply_ops = ((tree(mint_eve(OUTPUTS)) total))"]
    M2 --> M3["treasury: 0x1a supply(total) to that CAT ph + SUPPLY_LOG += total"]
    M3 --> M4["dao_gov_tail: needs the 0x1a message and, if EVE_PARENT_PH set, a vault-coin parent"]
    M4 --> M5["eve creates exactly OUTPUTS - voters fixed the recipients"]
  end
  subgraph MELT["Melt - passed payload"]
    X1["payload vault message: spend CAT(gov, VAULT_PH) with negative extra_delta"] --> X2["supply_ops = ((VAULT_PH -amount))"]
    X2 --> X3["treasury: 0x1a supply(-amount) + SUPPLY_LOG -= amount"]
    X3 --> X4["dao_gov_tail accepts the melt - mojos go to the bundle builder as fee"]
  end
```

Guards:
- Negative `supply_ops` (melts) must target `VAULT_PH` on-chain (`a_gov_melt_non_vault`, closing C6/negative-C7); positive `supply_ops` may only target inner puzzles that can't emit their own `RECEIVE_MESSAGE 0x1a`: `dao_mint_eve`, `dao_member_lockup`, `p2_dao_vault` (red-team C7).
- `supply_ops` and `new_inner_ph` are mutually exclusive (`a_supply_with_upgrade`).
- A fake eve and holder inflation are refused (`a_mint_fake_eve`, `a_mint_holder_inflate`).

---

## 11. Module relay and the council allowance

```mermaid
sequenceDiagram
  autonumber
  actor Members as Council members (MIPS keys)
  participant Cou as Council singleton - dao_council(M, MEMBERS_ROOT)
  participant Al as dao_allowance module
  participant Tre as Treasury singleton
  participant V as Vault coin (XCH, CAT or NFT)
  participant Pay as dao_vault_payout
  Members->>Cou: M distinct member proofs + signatures approve delegated puzzle
  Cou->>Al: SEND_MESSAGE 0x12 sha256(chia-dao-v1-payout, tree((asset payments)))
  Note over Al: asset = () XCH, a TAIL hash, or (nft launcher_id metadata_hash updater_ph owner transfer_program_hash)
  Note over Al: key must be in ALLOWANCES, else raise
  Note over Al: epoch roll: new_epoch_start at least EPOCH_START + EPOCH_SECONDS and within 600 s of now
  Note over Al: EPOCH_SPENT[key] + total at most cap (NFT cap counts transfers)
  Al->>Al: vault_coin_ph = VAULT_PH, CAT(tail, VAULT_PH) or the NFT full ph rebuilt on-chain
  Al->>Tre: SEND_MESSAGE 0x12 sha256(chia-dao-v1-module, tree(((1 vault_coin_ph tree(payout)))))
  Note over Tre: action 2: module_id must be in MODULES
  Note over Tre: request kind 1 needs perm bit 1, kind 2 needs perm bit 2
  Note over Tre: RECEIVE_MESSAGE from singleton_ph(module_id, module_inner_ph)
  Tre->>V: SEND_MESSAGE 0x12 tree(dao_vault_payout(VAULT_PH, payments))
  V->>Pay: run payout
  Pay-->>Members: payments + change back to VAULT_PH
  Al->>Al: recreate with updated EPOCH_START / EPOCH_SPENT
```

**Module request grammar**, relayed by treasury action 2:
- `(1 vault_coin_ph delegated_puzzle_hash)` needs **perm bit 1**. The treasury sends `0x12` to that vault coin.
- `(2 cat_inner_ph amount)` needs **perm bit 2**. The treasury sends `0x1a` to `CAT(GOV_TAIL, cat_inner_ph)` and logs `amount`.

A module that isn't listed, or that lacks the perm bit, is refused (`a_module_unlisted`, `a_module_perm_vault`, `a_module_perm_supply`). Modules are added, removed or re-scoped only by a governance migration of `MODULES` (`t_module_rotation`).

---

## 12. 1p1v membership registry

### 12a. Indexed Merkle tree (depth 32)

```mermaid
flowchart TB
  ROOT["ROOT (curried)"] --> B0["sha256(2, left, right)"]
  ROOT --> B1["sha256(2, left, right)"]
  B0 --> L0["leaf 0 - sentinel: value (), next n1, data ()"]
  B0 --> L1["leaf 1: value n1, next n3, data (1 pk1 epoch)"]
  B1 --> L2["leaf 2: value n3, next () = +infinity, data (() votes_hash epoch) - revoked"]
  B1 --> L3["slot SIZE: empty = sha256(1, tree(nil))"]
  L0 -.->|"sorted linked list by unsigned value"| L1
  L1 -.-> L2
```

**Enrolling `n2` with `n1 < n2 < n3`:**
1. Prove that the low leaf `(n1, n3, d)` is at `low_idx`, and check `n1 < n2 < n3` (or `next = ()`). This proves `n2` was never enrolled.
2. Rewrite the low leaf to `(n1, n2, d)`.
3. Prove slot `SIZE` is empty under the intermediate root, then write `(n2, n3, (1 pk ()))` there and set `SIZE += 1`.

A leaf node is `sha256(1, tree(leaf))`; a branch is `sha256(2, L, R)`. The index bits are read LSB first and `idx < 2^32`.

### 12b. Enroll, revoke and re-enroll

```mermaid
sequenceDiagram
  autonumber
  actor Iss as Issuer (off-chain)
  participant Rr as Registrar singleton (M-of-N)
  participant Reg as dao_registry module
  participant Tre as Treasury singleton
  participant Eve as Eve CAT(member GOV_TAIL, mint_eve(OUTPUTS))
  participant Mem as Membership coin - dao_member_lockup
  Iss->>Reg: AGG_SIG_UNSAFE ISSUER_PK sha256(chia-dao-v1-attest, TREASURY_ID, nullifier, pk, epoch)
  Rr->>Reg: SEND_MESSAGE 0x12 sha256(chia-dao-v1-registry, tree(semantic ops))
  Note over Reg: ENROLL (1 n pk low_leaf low_idx low_path new_path): non-membership proof + append, epoch ()
  Note over Reg: REVOKE (2 n next pk votes_hash epoch idx path): data becomes (() votes_hash epoch)
  Note over Reg: REENROLL (3 n new_pk next votes_hash epoch idx path): data becomes (1 new_pk epoch+1), attested at epoch+1
  Reg->>Tre: 0x12 module message: (2 mint_eve(OUTPUTS) n_mints) and (2 member_lockup(pk, votes_hash) -1) per revoke
  Note over Tre: perm bit 2 - log delta - SUPPLY_LOG = exact active member count
  Tre->>Eve: 0x1a supply(n_mints)
  Eve-->>Mem: OUTPUTS: member_lockup(pk, ACTIVE_VOTES) amount 1 each - re-enrolled keys INHERIT the revoked coin's ACTIVE_VOTES
  Tre->>Mem: 0x1a supply(-1) for each revoked coin
  Mem->>Mem: action 2 revoke: runs TAIL, melts immediately
  Reg->>Reg: recreate with new ROOT and SIZE
```

| Guarantee | Mechanism | Evidence |
|---|---|---|
| **No identity enrolled twice**, even by a colluding registrar | IMT non-membership proof | `a_registry_duplicate`, `f_registry_imt` |
| The registrar can't invent identities | Issuer `AGG_SIG_UNSAFE` on every (re)enrollment | `a_registry_no_issuer` |
| An old attestation can't reinstate a key | The epoch is in the signed message and increments on every re-enrollment | `a_registry_attest_replay`, `f_registry_imt` |
| A rotated key can't re-vote | The new lockup inherits `ACTIVE_VOTES` | `a_registry_reenroll_doublevote`, `t_registry_rekey` |
| Revocation is immediate | The member coin melts in the same bundle | `t_registry_revoke_immediate`, `a_registry_revoke_stale_votes` |
| Weight is 1 and membership is non-transferable | Amount 1, no exit or transfer path | `a_registry_inflate`, `a_membership_transfer`, `a_membership_revoke_unauthorized` |
| Relative quorum works for 1p1v | Membership supply flows through `SUPPLY_LOG` | `a_1p1v_relative_quorum` |

---

## 13. Vault spend paths

```mermaid
flowchart LR
  VC["p2_dao_vault coin (bare, CAT or NFT inner)"]
  VC -->|"path 1 treasury"| P1["RECEIVE_MESSAGE 0x12 tree(delegated_puzzle) from singleton_ph(TREASURY_ID, any inner) - then run delegated puzzle"]
  VC -->|"path 2 absorb - permissionless"| P2["lead coin: sum siblings with the SAME puzzle hash - recreate one coin at VAULT_PH - send each sibling 0x17 bound to its exact coinid"]
  VC -->|"path 3 absorbed"| P3["sibling: receive absorb message from a coin with its own puzzle hash - create nothing"]
  P1 --> D1["dao_vault_payout(CHANGE_PH, PAYMENTS) or any approved delegated puzzle"]
  P2 --> D2["value can't leave the vault on this path"]
```

Evidence: `t_absorb`, `a_absorbed_alone`, `a_absorb_lie`, `a_vault_theft`. Deposits are plain payments to `VAULT_PH` (hint `TREASURY_ID`), so they **never contend** with the treasury singleton.

---

## 13a. Escrow (`dao_escrow`): vesting, milestones, clawback, expiry

`dao_escrow(MOD_HASH, CONFIG, SCHEDULE)` is a one-sided escrow for grants, contractor payments, vesting and bounties.
- `CONFIG = (NONCE TREASURY_ID ARBITER_ID BENEFICIARY_PH REFUND_PH EXPIRY)`.
- `SCHEDULE = ((unlock_seconds amount needs_approval) ...)`, listed in release order.

The same puzzle works bare (XCH), as a CAT2 inner puzzle, or as an NFT1 p2 puzzle. Funding it needs no new treasury feature: the escrow puzzle hash is just a payee of a governance payout (`dao_vault_payout`) or of a council allowance payout.

**The coin amount is the state.** The puzzle hash never changes, so a proposal can commit to the escrow's identity long before it executes.

```mermaid
stateDiagram-v2
  [*] --> S0: funded with sum(SCHEDULE) at the escrow ph
  S0 --> S1: release tranche 0 - amount drops by a0, same puzzle hash
  S1 --> S2: release tranche 1
  S2 --> Done: release last tranche - no recreation
  S0 --> Refunded: cancel - treasury message only
  S1 --> Refunded: cancel
  S2 --> Refunded: cancel
  S0 --> Refunded: expire - anyone, after EXPIRY
  S1 --> Refunded: expire
  S2 --> Refunded: expire
  Done --> [*]
  Refunded --> [*]
  note right of S1
    state k = the coin amount equals the sum of SCHEDULE from k onward
    amounts are positive, so suffix sums strictly decrease and k is unique
    for k > 0, release and cancel also assert 1-step parent coinid at the same ph
    an amount matching no suffix (dust) may only expire
  end note
```

```mermaid
sequenceDiagram
  autonumber
  actor Any as Anyone
  participant Arb as Arbiter singleton (e.g. council) or treasury
  participant E as dao_escrow coin (XCH, CAT or NFT)
  participant B as BENEFICIARY_PH
  participant Tre as Treasury (passed proposal)
  participant R as REFUND_PH (vault)
  Note over E: every path: ASSERT_MY_AMOUNT, locate state k from the amount (and 1-step parent coinid when k > 0)
  Any->>E: action 1 release (time tranche)
  Note over E: ASSERT_SECONDS_ABSOLUTE unlock_k and ASSERT_BEFORE_SECONDS_ABSOLUTE EXPIRY
  E->>B: CREATE_COIN amount_k (hint BENEFICIARY_PH)
  E->>E: CREATE_COIN same inner ph, amount - amount_k (hint TREASURY_ID)
  Arb->>E: SEND_MESSAGE 0x12 (escrow ph) or 0x17 (coin id): sha256(chia-dao-v1-escrow-release, sha256(1, k))
  Note over E: milestone tranche: approver_id must be TREASURY_ID or ARBITER_ID, sender = singleton_ph(approver_id, inner)
  E->>B: CREATE_COIN amount_k, then recreate the rest
  Tre->>E: SEND_MESSAGE 0x12 / 0x17: sha256(chia-dao-v1-escrow-cancel)
  Note over E: action 2: only the TREASURY singleton - the arbiter can NOT cancel
  E->>R: CREATE_COIN all unreleased funds
  Any->>E: action 3 expire, ASSERT_SECONDS_ABSOLUTE EXPIRY
  E->>R: CREATE_COIN the whole coin
```

| Guarantee | Mechanism | Evidence |
|---|---|---|
| **The beneficiary can't redirect funds** | Every destination is curried; the spender only picks the action | all `a_escrow_*` |
| **Released + refunded = deposit** | `ASSERT_MY_AMOUNT`; change computed on-chain | `t_escrow_clawback`, `t_escrow_expiry` |
| Time tranches can't vest early or after expiry | CHIP-14 absolute timelocks | `a_escrow_early`, `a_escrow_release_after_expiry` |
| Milestones need the real arbiter or treasury | Sender puzzle rebuilt from the launcher ID | `a_escrow_no_approval`, `a_escrow_impostor_arbiter` |
| Only governance can claw back | Cancel accepts only `singleton_ph(TREASURY_ID, ·)` | `a_escrow_arbiter_cancel`, `a_escrow_cancel_forged` |
| An approval can't be replayed on another escrow or tranche | Receiver = escrow ph (unique by `NONCE`) or coin id; body = tranche index | `a_escrow_sibling_replay`, `a_escrow_wrong_index` |
| No amount lies | `ASSERT_MY_AMOUNT` | `a_escrow_amount_lie` |
| A clawback survives a tranche vesting mid-flight | The puzzle hash is stable, so mode `0x12` still matches | `t_escrow_clawback` |
| A clawback can't be diverted to dust or a suffix-amount decoy | Cancel needs a genuine schedule state and, for `k > 0`, a 1-step parent `coinid` check | `a_escrow_cancel_decoy`, `a_escrow_cancel_suffix_decoy`, `t_escrow_dust` |
| Beneficiary isn't griefed by an early refund | Expire asserts `EXPIRY` | `a_escrow_early_expiry` |
| CAT / NFT escrows | Same puzzle under the CAT2 / NFT ownership layers | `t_escrow_cat`, `t_escrow_nft` |

**Design limits.** Tranches release strictly in order, so an unapproved milestone blocks the tranches after it until a clawback or expiry. A clawback races with releases that are already unlocked: once a tranche has unlocked it counts as vested. Because `k > 0` releases and cancels verify the 1-step parent `coinid`, a freshly funded suffix-amount decoy coin cannot intercept a mode `0x12` clawback (`a_escrow_cancel_suffix_decoy`); an attacker would have to fund a decoy with the entire initial `sum(SCHEDULE)` (`k = 0`), forfeiting that full amount to `REFUND_PH`, and the DAO can also use mode `0x17` against the exact coin. Two-sided swaps are out of scope: use Chia Offers.

---

## 14. Council, guardian and registrar: CHIP-43 (MIPS) M-of-N

```mermaid
flowchart TB
  CS["dao_council(M, MEMBERS_ROOT) singleton"] --> MR["MEMBERS_ROOT = Merkle root of leaves sha256(1, tree(member puzzle))"]
  MR --> BLS["bls_member - Chia wallets, Ledger / Keystone"]
  MR --> R1["secp256r1_member - P-256, Secure Enclave, HSM"]
  MR --> PK["passkey_member - WebAuthn, Face ID, YubiKey"]
  MR --> K1["secp256k1_member - Ethereum-style keys"]
  MR --> SG["singleton_member - another DAO or sub-council (sub-DAO)"]
  CS --> SOL["solution: delegated_puzzle, delegated_solution, member_proof"]
  SOL --> CHK["at least M distinct revealed members, root recomputed, each member approves tree(delegated_puzzle)"]
  CHK --> OUT["delegated puzzle emits SEND_MESSAGEs: payout approval, veto, registry ops, or self-rotation of MEMBERS_ROOT"]
```

One puzzle serves three roles:
- **Council:** pays out through `dao_allowance`.
- **Guardian:** vetoes queued proposals until `GUARDIAN_SUNSET`.
- **Registrar:** approves registry ops.

Evidence: `t_council_ok`, `t_council_passkey_subdao`, `a_council_threshold`, `a_council_tamper`, `a_council_fake_subdao`, `t_veto`, `a_veto_sunset`, `a_fake_guardian`.

---

## 15. Upgrades and migrations

```mermaid
flowchart TB
  PP["Passed proposal payload"] --> NI{"new_inner_ph set?"}
  NI -->|"no"| SAME["treasury recreated with the same PARAMS / MODULES / QUORUM_BPS - log updated by supply_ops"]
  NI -->|"yes"| MIG["treasury recreated with new_inner_ph - supply_ops must be empty"]
  MIG --> M1["same module, new PARAMS: in-flight proposals cancelled, since their ph no longer matches"]
  MIG --> M2["same module, new MODULES: add, remove or re-scope modules"]
  MIG --> M3["same module, new QUORUM_BPS"]
  MIG --> M4["future v2 treasury module - TREASURY_ID, VAULT_PH and GOV_TAIL unchanged"]
  ROT["council / guardian / registrar rotation"] --> ROT2["each council singleton changes its own MEMBERS_ROOT - nothing in the treasury changes"]
  ROT3["replace guardian or registrar identity"] --> PP
```

The decoder [`tools/decode_payload.py`](tools/decode_payload.py) checks a payload against `EXEC_HASH` and prints any migration as a diff of `PARAMS`, `MODULES`, `QUORUM_BPS` and `SUPPLY_LOG`. It warns about supply-perm modules and malformed logs (`t_upgrade`, `t_decoder`).

---

## 16. Trust boundaries

```mermaid
flowchart LR
  subgraph TRUSTED["Trusted (off-chain)"]
    ISS2["Issuer: one nullifier per real person, no key reuse across identities"]
  end
  subgraph BOUNDED["Bounded by on-chain caps"]
    COU2["Council: at most cap per EPOCH_SECONDS per listed asset"]
    GUA2["Guardian: veto only, only until GUARDIAN_SUNSET"]
    REGR["Registrar: only issuer-attested, never-seen nullifiers"]
    MODX["Modules: only their perm bits"]
  end
  subgraph TRUSTLESS["Trustless / permissionless"]
    AGG2["Aggregator: can't alter votes, only rebase"]
    ANY2["Anyone: finalize, execute, expire, reject, bootstrap, absorb at the right time"]
  end
  subgraph SOVEREIGN["Sovereign"]
    DAO2["Token holders via passed proposals: anything, but never skipping vote, timelock, guardian window or relative quorum"]
  end
  TRUSTED --> BOUNDED --> TRUSTLESS --> SOVEREIGN
```

---

## 17. Message, signature and mode catalogue

**CHIP-25 mode.** Six bits, sender bits then receiver bits, each `(parent, puzzle, amount)`.

| Mode | Sender → receiver | Used for |
|---|---|---|
| `0x3a` = `111 010` | full coin ID → puzzle hash | lockup → proposal **vote** (weight = real CAT amount) |
| `0x12` = `010 010` | puzzle hash → puzzle hash | proposal → treasury (`EXEC_HASH`), treasury → vault, module → treasury, council → allowance, registrar → registry, arbiter / treasury → escrow (stable escrow ph) |
| `0x17` = `010 111` | puzzle hash → full coin ID | guardian → proposal **veto**; vault lead → sibling **absorb**; arbiter / treasury → exact escrow coin |
| `0x13` = `010 011` | puzzle hash → puzzle hash + amount | treasury → proposal **reject** (amount = bond; reserved, filtered from payload conditions) |
| `0x1a` = `011 010` | puzzle hash + amount → puzzle hash | treasury → gov CAT **supply** (reserved; filtered from payload conditions) |

| Tag (`chia-dao-v1-*`) | Carried by | Mode / signature |
|---|---|---|
| `vote`, `exit` | lockup owner | `AGG_SIG_ME` |
| `veto` | guardian → proposal, body `proposal_id` | `0x17` |
| `payout` | council → allowance, body `tree((asset payments))` | `0x12` |
| `module` | module → treasury, body `tree(requests)` | `0x12` |
| `registry` | registrar → registry, body `tree(semantic_ops)` | `0x12` |
| `attest` | issuer over `TREASURY_ID nullifier pubkey epoch` | `AGG_SIG_UNSAFE` |
| `supply` | treasury → gov-token coin, body `amount` | `0x1a` |
| `reject` | treasury → proposal, body `proposal_id` | `0x13` |
| `vault-absorb` | vault lead → sibling | `0x17` |
| `escrow-release` | arbiter or treasury → escrow, body `sha256(1, tranche_index)` | `0x12` or `0x17` |
| `escrow-cancel` | treasury (passed proposal) → escrow, no body | `0x12` or `0x17` |

---

## 18. Invariants → enforcement → tests

| # | Invariant | Enforced by | Pinned by |
|---|---|---|---|
| 1 | Tallies come only from verified votes | proposal lineage (`coinid`), canonical-nil eve | `a_forged_tallies`, `a_forged_child` |
| 2 | One vote per lockup per proposal; weight = real amount | `ACTIVE_VOTES`, `0x3a` coin-ID sender, `ASSERT_MY_AMOUNT` | `a_fake_vote`, `a_double_count`, `a_revote`, `a_underreport` |
| 3 | No exit-and-revote; no far-future lock grief | exit `ASSERT_HEIGHT_ABSOLUTE max_end`; `MAX_LOCK_BLOCKS` cap | `a_early_exit`, `a_lock_grief` |
| 4 | Timing: review, voting, finalize, timelock, window | birth height, `MIN_VOTING_BLOCKS`, `VOTING_END`, deadline, relative seconds | `a_no_review`, `a_short_voting_window`, `a_late_vote`, `a_early_finalize`, `a_stale_finalize`, `a_early_execute`, `a_stale_execute` |
| 5 | Only the approved payload runs, under the DAO's own rules | `EXEC_HASH` + treasury-side ph rebuild | `a_payload_swap`, `a_weak_params`, `a_no_proposal` |
| 6 | The singleton can't be hijacked | `CREATE_COIN` filter, `ASSERT_MY_AMOUNT 1` | `a_hijack`, `a_hijack_noncanonical` |
| 7 | Vault funds move only by treasury message | `p2_dao_vault` path 1 | `a_vault_theft` |
| 8 | Supply is exact, melts must target `VAULT_PH`, and quorum tracks it | TAIL + `0x1a` + log + `VAULT_PH` melt check | `a_quorum_tracks_supply`, `a_raw_supply_message*`, `a_gov_melt_non_vault`, `a_mint_*` |
| 9 | Snapshot never under-counts and never decreases | bucketed peaks, slack, retention | `a_snapshot_backdated_melt`, `f_supply_log`, `a_execute_beyond_retention` |
| 10 | Exactly one of execute / reject | monotone snapshot, `0x13` payload filter | `t_reject_relative_quorum`, `a_reject_quorum_met`, `a_reject_forged`, `a_payload_forged_reject_mode` |
| 11 | Council caps per asset per epoch | `dao_allowance` + 600 s roll slack | `a_allowance`, `a_epoch_early`, `a_epoch_backdate*`, `a_council_*` |
| 12 | 1p1v uniqueness and no double vote across rekeys | IMT + attest epoch + inherited `ACTIVE_VOTES` | `a_registry_*`, `f_registry_imt` |
| 13 | Genesis supply is exactly as committed, once | committed hash in `SUPPLY_LOG` | `a_bootstrap_twice`, `a_bootstrap_wrong_payload`, `a_before_genesis` |
| 14 | Escrowed funds go only to the beneficiary (on schedule / approval) or back to `REFUND_PH`; only governance claws back | curried destinations, amount-encoded state + 1-step parent `coinid` on `k > 0`, CHIP-14 timelocks, launcher-bound senders | `a_escrow_*`, `t_escrow_*` |
| 15 | Post-quantum council / guardian / registrar members bind `(Delegated_Puzzle, my_id)` under SHRINCS stateful FXMSS/WOTS+C or stateless SLH-DSA | `dao_shrincs_member` + `include/shrincs.clib` (`ASSERT_MY_COIN_ID`, `shrincs_verify`) | `t_council_shrincs_post_quantum`, `t_shrincs_reference_vectors`, `a_council_shrincs_tamper`, `cov_shrincs_member_edges` |

The suite has 132 consensus-validated tests (`chia_rs` mempool + block modes): 39 normal/control, 91 attacks and 2 fuzzers (plus 8 branch-coverage edge suites = 140/140 suites covering 412/412 CLVM bytecode branch arms, and 140/140 differential consensus parity on the companion Rue `v0.13.1` suite). Every attack pins its exact rejection reason.

---

## 19. Build and verification pipeline

```mermaid
flowchart LR
  SRC["13 .clsp sources + include/*.clib"] --> B["build.py: compile each puzzle N times with chialisp 0.7.0 (*standard-cl-26*)"]
  B --> D{"all N outputs identical?"}
  D -->|"no"| FAIL["BUILD FAILED - non-reproducible mod hash"]
  D -->|"yes"| H["*.clsp.hex + mod_hashes.json"]
  H --> V["build.py --runs 4 --verify: equals committed hashes and the CHIP table"]
  H --> TS["tests/test_opus_dao.py: 132 scenarios + 8 coverage suites against chia_rs consensus"]
  H --> DEC["tools/decode_payload.py: reviewer tooling"]
  V --> CHIP["CHIP Constants table - frozen at Last Call"]
```

The sources use Bram Cohen's compile-time shape and tree-packing macros from [`Chia-Network/chia-gaming`](https://github.com/Chia-Network/chia-gaming/blob/main/clsp/std/shapes.md) (`include/pack.clib`, `include/shapes.clib`, `include/dao_shapes.clib`), `include/shrincs.clib` from [`bramcohen/chialisp-shrincs`](https://github.com/bramcohen/chialisp-shrincs), and `*standard-cl-26*` (`chialisp 0.7.0`), which guarantees deterministic AST source-path ordering in CSE. All 13 puzzles compile deterministically across repeated runs and maintain 100% consensus condition parity with the companion [Rue `v0.13.1` suite](../rue/) (`rue-cli` by Rigidity).

---

## 20. Inherent limits (by design, not bugs)

- **Identity truth is off-chain.** The issuer is trusted, and Sybil resistance needs the issuer and the registrar not to collude.
- **Vote buying and renting** can't be prevented while keys are bearer credentials.
- **The snapshot is conservative.** It may over-count within about `G + 64` blocks after `s_eff`, and late joiners vote but aren't in the denominator.
- **Governance can mint membership directly** with a positive `supply_op` (C6); direct membership melts are blocked on-chain because negative `supply_ops` must target `VAULT_PH`.
- **Block space:** at most 98 lockups per bundle, and about 197 votes fill an 11B-cost block.
- **Unaudited.** All 12 puzzles have been validated both in the `chia_rs` consensus simulator and end-to-end on Chia `testnet11`, but an independent third-party audit is still required before mainnet deployment.
