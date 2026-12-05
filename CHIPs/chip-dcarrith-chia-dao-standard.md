CHIP Number   | < Creator must leave this blank. Editor will assign a number.>
:-------------|:----
Title         | Chia DAO Standard
Description   | Singleton-based governance, proposal lifecycle, vote lockup, treasury custody, permissioned modules and sybil-resistant membership for Chia DAOs.
Author        | [Dan Carrithers](https://github.com/dcarrith)
Editor        | < Creator must leave this blank. Editor will be assigned.>
Comments-URI  | < Creator must leave this blank. Editor will assign a URI.>
Status        | < Creator must leave this blank. Editor will assign a status.>
Category      | Standards Track
Sub-Category  | Primitive
Created       | 2026-10-03
Requires      | [0011](https://github.com/Chia-Network/chips/blob/main/CHIPs/chip-0011.md), [0014](https://github.com/Chia-Network/chips/blob/main/CHIPs/chip-0014.md), [0025](https://github.com/Chia-Network/chips/blob/main/CHIPs/chip-0025.md), [0043](https://github.com/Chia-Network/chips/blob/main/CHIPs/chip-0043.md)
Replaces      | None
Superseded-By | None

## Abstract

This CHIP defines the **Chia DAO Standard (`chia-dao-v1`)**, a set of thirteen Chialisp 26 puzzles (`*standard-cl-26*`) for on-chain governance. A DAO built on it holds XCH, CATs and NFTs, and spends them only after a vote and a timelock, or through a DAO-approved **module** with explicit permissions (with optional post-quantum hybrid **SHRINCS** council, guardian, registrar, and arbiter members via `dao_shrincs_member`). Voting is either token-weighted or one-member-one-vote (1p1v). The standard ships two modules:
- **`dao_allowance`**: an M-of-N **council** may pay out XCH, any listed CAT, or NFT1 transfers, each up to a hard cap per epoch;
- **`dao_registry`**: a 1p1v membership registry. Issuer-attested identity nullifiers are stored in an on-chain indexed Merkle tree, so no identity can be enrolled twice, and a rotated key can't vote again.

It also ships an **escrow** primitive, `dao_escrow`, for grants and contractor payments in XCH, CATs or NFTs. Tranches unlock on a schedule and/or on approval by an arbiter singleton. The DAO can claw back unreleased funds only through a passed proposal. After expiry, anyone can return what remains to the vault.

An M-of-N **guardian** may veto queued proposals until a fixed sunset date.

Quorum can be **relative**: a percentage of the voting token's supply at a snapshot height. The DAO controls that supply through its own TAIL, and the treasury keeps a bounded, on-chain supply history (`SUPPLY_LOG`). The snapshot never under-counts and never decreases, so mid-flight mints and melts can't lower a proposal's bar, and a proposal that missed relative quorum can be rejected on-chain. The initial supply is a precommitted genesis payload that the treasury runs exactly once.

Each DAO is identified by a permanent singleton launcher ID (`TREASURY_ID`). The standard is built on:
- `singleton_top_layer_v1_1`
- the CAT2 layer (including custom TAILs)
- CHIP-0011 `coinid`
- CHIP-0014 `ASSERT_BEFORE_*` and `ASSERT_MY_BIRTH_HEIGHT`
- CHIP-0025 message conditions
- CHIP-0043 (MIPS) member puzzles

Every cross-coin authorization works the same way: the receiving puzzle **recomputes the sender's puzzle hash or coin ID on-chain** and binds a CHIP-25 message to it. Proposal tallies are trusted because of lineage proofs. Vote weight comes from coin IDs that the proposal rebuilds itself. The treasury checks every proposal against its own parameters.

The reference implementation compiles reproducibly with `chialisp` `0.7.0` (`*standard-cl-26*`) alongside a companion statically typed Rue `0.13.1` implementation. It passes 132 scenarios (91 of them attacks, plus 2 randomized model-checking fuzzers) and 8 branch-coverage edge suites (`140/140` suites, `412/412` = 100% bytecode branch coverage), validated by `chia_rs` consensus code in mempool mode. An internal adversarial review found no critical issues; its findings are fixed or documented. It has **not** been independently audited.

## Definitions

- **DAO / treasury singleton:** a `singleton_top_layer_v1_1` coin, amount 1, running `dao_treasury`. Its launcher ID, `TREASURY_ID`, is the DAO's identity.
- **Vault coin:** any coin whose inner puzzle is `p2_dao_vault(MOD_HASH, TREASURY_ID)`. It may be bare (XCH) or wrapped in a CAT2, NFT1, DID or DataLayer singleton layer. `VAULT_PH` is that inner puzzle hash.
- **Proposal:** a singleton running `dao_proposal` whose launcher ID is `PROPOSAL_ID`. Its amount is `PROPOSAL_BOND`.
- **Lockup:** a CAT2 coin of the voting asset (`GOV_TAIL_HASH`) whose inner puzzle is `dao_vote_lockup` (token-weighted) or `dao_member_lockup` (1p1v).
- **Module:** a singleton listed in the treasury's `MODULES` with a permission bitmask (bit 1 = vault spends, bit 2 = supply changes). `dao_allowance` and `dao_registry` are modules.
- **Council / guardian / registrar:** singletons, typically running `dao_council`, an M-of-N controller over a Merkle root of CHIP-0043 member puzzles. The council approves allowance payouts; the registrar approves registry operations.
- **Issuer:** an off-chain BLS key that attests `(nullifier, pubkey, epoch)` bindings for 1p1v identities.
- **`PARAMS`:** the governance parameter list. The same list is curried into the treasury and into every valid proposal.
- **`SUPPLY_LOG`:** the treasury's curried, bounded history of the voting token's total supply.
- **`s_eff`:** a proposal's snapshot height, `max(VOTING_START, VOTING_END − MAX_LOCK_BLOCKS)`: the first height at which any lockup could have voted on it.
- **Payload:** `(new_inner_ph supply_ops . conditions)`, the action a proposal asks the treasury to perform. `EXEC_HASH = sha256tree(payload)`.
- **Mode `0xSR`:** the CHIP-0025 message mode byte, `0b00SSSRRR`. The high three bits say what the receiver checks about the sender; the low three say what the sender checks about the receiver. Each bit selects parent (4), puzzle (2) or amount (1); `7` means a full coin ID.
- **Inner puzzle hash / full puzzle hash:** the puzzle hash before and after singleton or CAT wrapping.

## Motivation

On Chia there is no global mutable storage. A DAO therefore has to be a set of coins that check each other through conditions. That design has four hard problems:

1. **Proving state.** Anyone can create a coin with any puzzle and any curried "tally". A proposal is only trustworthy if every one of its states can be traced back to a legitimate launch through verified transitions.
2. **Proving authority.** A message is only meaningful if the receiver commits to *who sent it*. Many CHIP-25 modes commit only to the receiver.
3. **Serialization and custody.** A single coin holds one asset and can be spent once per block. A treasury that holds funds inside its singleton cannot hold CATs or NFTs, and every deposit has to compete for that one coin.
4. **Measuring the electorate.** Relative quorum and one-member-one-vote need an on-chain count of the electorate that nobody can inflate, deflate or back-date.

### Prior work

- **CHIP-0024 (DAO1)** was proposed as [PR #93](https://github.com/Chia-Network/chips/pull/93) and never merged. The proof-of-concept DAO wallet in `chia-blockchain` was removed as unused in release 2.5.3 (2025-03-25).

  Our own review of those legacy puzzles found three design limitations:
  - a proposal with a far-future end height could keep voters' locked CATs locked indefinitely;
  - changes to DAO settings applied retroactively to in-flight proposals;
  - quorum was an absolute count.

  This standard addresses all three (see [Rationale](#rationale)). It **does not claim** any specific security incident in the legacy implementation.
- **CHIP-0058 (Parallel Voting at Scale; under review, PR #202)** proposes zk-proven ballots for very large electorates. It addresses ballot aggregation rather than treasury custody. A CHIP-0058 tally could be adapted into a proposal input in the future. This CHIP does not specify that interface.

## Backwards Compatibility

No consensus changes are required. Every operator and condition used is active on mainnet:
- `coinid`
- `SEND_MESSAGE` (66) and `RECEIVE_MESSAGE` (67)
- `AGG_SIG_UNSAFE` (49) and `AGG_SIG_ME` (50)
- `ASSERT_HEIGHT_ABSOLUTE` (83), `ASSERT_BEFORE_HEIGHT_ABSOLUTE` (87)
- `ASSERT_SECONDS_ABSOLUTE` (81), `ASSERT_SECONDS_RELATIVE` (80), `ASSERT_BEFORE_SECONDS_RELATIVE` (84), `ASSERT_BEFORE_SECONDS_ABSOLUTE` (85)
- `ASSERT_MY_BIRTH_HEIGHT` (75)

The singleton, launcher, CAT2 and NFT1 layer mod hashes are hard-coded to their canonical mainnet values (see [Constants](#constants)).

Governance tokens are ordinary CAT2 tokens. Locking them is a normal CAT transfer to a lockup puzzle hash, so existing wallets can lock tokens without new code. Voting, proposing, execution and module use need driver support, described under [Wallet and driver requirements](#wallet-and-driver-requirements).

## Rationale

| Decision | Reason |
|---|---|
| Treasury singleton holds **no funds**. Assets sit in `p2_dao_vault` coins. | One authorization primitive covers XCH, every CAT, NFTs, DIDs and DataLayer stores. Deposits never contend with the singleton. Vault coins can be spent in parallel. |
| Proposals are **singletons with lineage proofs** | The eve spend must have the launcher as parent and pristine (`nil`) tallies. Each later spend rebuilds its parent's coin ID with `coinid` from the claimed previous state. By induction, tallies contain only verified votes. |
| Treasury rebuilds the proposal puzzle hash with **its own `PARAMS`** | A proposer cannot pick a weaker quorum, threshold or timelock. Changing `PARAMS` invalidates in-flight proposals instead of re-scoring them retroactively. |
| Votes use mode **`0x3a`** (sender = coin ID, receiver = puzzle hash) | The proposal rebuilds the lockup coin ID, so a vote's weight is the real CAT amount. The receiver is pinned to the proposal's singleton lineage, so a vote can't be redirected. The signature leaves out the proposal's current coin, so aggregators can move signed votes onto the newest proposal coin without re-signing. |
| `MAX_LOCK_BLOCKS` and the `ACTIVE_VOTES` list | A lockup votes at most once per proposal and cannot exit until every window it joined has closed. A proposal with an absurd `voting_end` can't attract votes, so it can't freeze tokens. |
| Review window enforced with `ASSERT_MY_BIRTH_HEIGHT` | Voting cannot open until `MIN_REVIEW_BLOCKS` after the proposal is created. This blocks surprise proposals. |
| Execution timelock, **execution window** and **finalize deadline** | The guardian and members get `TIMELOCK_SECONDS` to review. An approval older than the window expires. A passing proposal must be queued before `VOTING_END + MAX_LOCK_BLOCKS`, so it can't be executed long after its electorate and snapshot are gone. |
| Guardian veto has a **sunset** | A compromised or captured guardian cannot block the DAO forever. |
| **Permissioned modules** instead of hard-wired council logic | Spending and membership policy lives in separate singletons with the smallest permission they need. New policies don't need a new treasury; adding, removing or re-scoping a module is a governance migration. |
| Council allowances in a module, **per asset**, with CHIP-14 timelocks and a roll slack | Operational spending doesn't need a vote. A compromised council can lose at most each asset's `cap` per `EPOCH_SECONDS`. An epoch roll must be spent within 600 s of the epoch start it claims, so epochs can't be back-dated to fit two caps into one period. |
| Relative quorum against a **snapshot** from a bounded `SUPPLY_LOG` | A fixed `QUORUM` goes stale as supply changes, and a quorum read at execute time can be moved by mid-flight mints or melts. `dao_gov_tail` makes every mint or melt require a treasury message (reserved mode `0x1a`), and the treasury logs the change in the same spend. The bucketed log stays under ~100 entries however often the supply changes, and its snapshot never under-counts and never decreases. |
| **Reject** path for proposals that miss relative quorum | Without it, a proposal that clears only the absolute floor would expire with its bond refunded, so the spam deterrent wouldn't apply under relative quorum. Because the snapshot never decreases, reject and execute are mutually exclusive. |
| **Precommitted genesis** | The treasury launches with `SUPPLY_LOG = (sha256tree(genesis_payload))` and runs exactly that payload once. The initial supply is enforced on-chain, and the TAIL has no other genesis path. |
| Gov-TAIL eves must descend from a bare vault coin | CAT2 proves `parent_is_cat` only when it is true. Pinning eve parents to `VAULT_PH` stops a real CAT coin from posing as an eve and inflating the supply. |
| 1p1v via an **indexed Merkle tree of nullifiers** and issuer attestation | Enrolling needs a non-membership proof, so an identity can never be enrolled twice, even by a colluding registrar. The issuer signs `(nullifier, pubkey, epoch)`, so the registrar can't invent identities or replay an old attestation. Membership coins are minted and melted through the treasury, so the member count is exact and relative quorum works for 1p1v. |
| Immediate revoke with **inherited `ACTIVE_VOTES`** | A lost or compromised key is removed at once. The identity's next key is minted with the revoked coin's `ACTIVE_VOTES`, so it can't vote again on any proposal the old key voted on. |
| Council, guardian and registrar are **CHIP-0043 Merkle multisigs** (including post-quantum **`dao_shrincs_member`**) | BLS, secp256r1/passkey, secp256k1, nested-singleton, and post-quantum SHRINCS (stateful FXMSS/WOTS+C + stateless SLH-DSA under one 48-byte key) members all fit. Non-signing or PQ-backup members stay private and add 0 bytes until revealed. Rotation keeps the launcher ID. |
| Upgrades via `new_inner_ph` in a passed payload | Upgrades get the same vote, timelock and veto as any other action. There is no admin key. |
| Bond forfeited when quorum is missed (absolute at finalize, relative via reject) | Deters spam without punishing proposals that were honestly voted down. |

## Specification

### Constants

The reference build ([`mod_hashes.json`](../assets/chip-dcarrith-chia-dao-standard/opus/mod_hashes.json), `chialisp` 0.7.0 `*standard-cl-26*`, `build.py --runs 4`) produces these hashes. They will be frozen when this CHIP reaches Last Call. Until then, any source change changes them. All 12 core governance modules compile to identical `mod_hash`es across `*standard-cl-24*` and `*standard-cl-26*`, and `*standard-cl-26*` guarantees deterministic AST source-path ordering in CSE. Implementations SHOULD treat the hashes below, not a local compile, as normative.

| Puzzle | Mod hash (tree hash of the uncurried module) |
|---|---|
| `dao_treasury` | `ed0b858428edd82a844b487487f1e712da8c5f6ad0f898059f1f85d0d5c2b540` |
| `dao_proposal` | `38ba8d8d96a4284cea2933b61479dfff3018413b6894b0110496780fbb1bef50` |
| `dao_vote_lockup` | `8f9c441a8b57b276059e4e354ec135b4cd70aaea225620537116ac125ae842a8` |
| `dao_member_lockup` | `98ac7545fcc2f3677d98f025388aec4aa5b678e409dc90b2d0b28663993c3fb7` |
| `dao_council` | `7c4c34a7346792a5beb926d1f02ae7fa276c98ea6497fd0ad1b32cfd3e33edb3` |
| `p2_dao_vault` | `eae1dff467b98157c74213386f612c18175368410f21c0489a59ee2f233a8aa1` |
| `dao_vault_payout` | `cdc29022a3562282b449bf5ee8d966b9af687452ecac9cdee208842de13083c0` |
| `dao_gov_tail` | `c84c61d9d49cf3c622b9de837930757a632ec29f560185455c9a5f187e84f074` |
| `dao_mint_eve` | `17ff95b91ff791a735eca2e6ba5642afc6124c241fe7563ccaa055269b961c03` |
| `dao_allowance` | `3287563352b08e120f8b0bfd97136968269c5ef97a1d51ede0a6ec12517abb40` |
| `dao_registry` | `802fe5eb21cee4bac7dc17a283ff5244519aea8168639aeabc6d3af080adc3f6` |
| `dao_escrow` | `92309316675eba3908f77a863b5daf16fca995589e503614bd281df1cd062d74` |
| `dao_shrincs_member` | `d74fb6b6a8edad5914efce8f0c6f43513d361bea95f7942b806b0e99ead81144` |

These canonical mainnet hashes are hard-coded, never curried:

| Puzzle | Hash |
|---|---|
| `singleton_top_layer_v1_1` | `7faa3253bfddd1e0decb0906b2dc6247bbc4cf608f58345d173adb63e8b47c9f` |
| `singleton_launcher` | `eff07522495060c066f66f32acc2a77e3a3e737aca8baea4d1a64ea4cdc13da9` |
| `cat_v2` | `37bef360ee858133b69d595a906dc45d01af50379dad515eb9518abb7c1d2a7a` |
| NFT1 state and ownership layers | as pinned in [`include/dao_lib.clib`](../assets/chip-dcarrith-chia-dao-standard/opus/include/dao_lib.clib) |

Numeric constants: `SUPPLY_SLACK_BLOCKS = 64`, `RETENTION_FACTOR = 3`, `LOG_BUCKETS = 32` (bucket width `G = 1 + MAX_LOCK_BLOCKS / 32`), `ROLL_SLACK_SECONDS = 600`, registry tree depth 32.

Domain tags (byte strings, hashed as a prefix with `sha256`):
- `"chia-dao-v1-vote"`, `"chia-dao-v1-exit"`: AGG_SIG_ME payload prefixes
- `"chia-dao-v1-attest"`: issuer AGG_SIG_UNSAFE prefix
- `"chia-dao-v1-veto"`, `"chia-dao-v1-reject"`: proposal-closing messages
- `"chia-dao-v1-payout"`, `"chia-dao-v1-module"`, `"chia-dao-v1-registry"`: module messages
- `"chia-dao-v1-supply"`: supply message
- `"chia-dao-v1-vault-absorb"`: absorb message
- `"chia-dao-v1-escrow-release"`, `"chia-dao-v1-escrow-cancel"`: escrow milestone approval and clawback messages

The `v1` component versions the signing domain. A future, incompatible revision MUST use new tags (e.g. `chia-dao-v2-*`), so that signatures and messages from one version can never be accepted by the other.

### Governance parameters

`PARAMS` is a proper list, in this exact order:

| # | Field | Type | Meaning |
|---|---|---|---|
| 0 | `TREASURY_ID` | bytes32 | Treasury launcher ID |
| 1 | `PROPOSAL_MOD_HASH` | bytes32 | Mod hash of `dao_proposal` |
| 2 | `LOCKUP_MOD_HASH` | bytes32 | Mod hash of `dao_vote_lockup` (token-weighted) or `dao_member_lockup` (1p1v) |
| 3 | `GOV_TAIL_HASH` | bytes32 | TAIL hash of the voting CAT (`dao_gov_tail` or a foreign TAIL) |
| 4 | `MAX_LOCK_BLOCKS` | uint | Furthest ahead of "now" a votable `voting_end` may be; also sets snapshot retention and the finalize deadline |
| 5 | `VAULT_PH` | bytes32 | `curry(p2_dao_vault, MOD_HASH, TREASURY_ID)` inner puzzle hash |
| 6 | `GUARDIAN_ID` | bytes32 or `()` | Guardian launcher ID; `()` disables veto |
| 7 | `GUARDIAN_SUNSET` | uint (seconds) | Absolute timestamp after which veto is impossible |
| 8 | `QUORUM` | uint | Absolute floor for `YES + NO + ABSTAIN` |
| 9 | `PASS_BPS` | 1..10000 | Required `YES / (YES + NO)` in basis points |
| 10 | `MIN_REVIEW_BLOCKS` | uint | Minimum blocks between proposal creation and `VOTING_START` |
| 11 | `MIN_VOTING_BLOCKS` | uint | Minimum `VOTING_END - VOTING_START` for a proposal to be able to pass |
| 12 | `TIMELOCK_SECONDS` | uint | Delay between queueing and the earliest execution |
| 13 | `EXECUTION_WINDOW_SECONDS` | uint | How long after the timelock execution stays possible |
| 14 | `PROPOSAL_BOND` | odd uint (mojos) | Proposal singleton amount |

Deployment rules that the puzzles do **not** enforce (verifiers and wallets MUST check them, including on every migration):
- `0 <= QUORUM_BPS <= 10000` (enforced on-chain). If `QUORUM_BPS ≠ 0`: `blocks(TIMELOCK_SECONDS + EXECUTION_WINDOW_SECONDS) < MAX_LOCK_BLOCKS` (computed using Chia's `18.75 s` all-block average—`4,608 blocks/day`—rather than `~52 s` transaction-block spacing, since height conditions count all blocks). Otherwise late executes fail closed.
- `QUORUM_BPS` MUST be `0` when `GOV_TAIL_HASH` is a foreign TAIL; the log can't see its supply, so a relative check would be vacuous (fail open).
- `dao_registry` `CONFIG` `LOCKUP_MOD_HASH` and `MAX_LOCK_BLOCKS` MUST equal the treasury `PARAMS` values. A mismatch fails closed (member votes refused).

#### Canonical encoding and structural validation

To eliminate hash-malleability and misconfiguration pitfalls across implementations:
- **Canonical CLVM integers.** Integer atoms hashed into curried state or inter-coin messages (`VOTING_START`, `VOTING_END`, `birth_height`, `now_h`, `prune_height`, `EPOCH_START`, `new_epoch_start`, and registry leaf `epoch`) MUST be minimally encoded CLVM integers (`(= (+ 0 x) x)`). Non-canonical padded integer atoms (such as `0x0080`) are rejected on-chain.
- **Byte-length and parameter invariants.** All launcher IDs, puzzle hashes, mod hashes, and nullifier bounds in curried `CONFIG` / `PARAMS` and solutions are validated as 32-byte atoms (`()` where optional, such as `GUARDIAN_ID`, `ARBITER_ID`, or non-migration `new_inner_ph`), `OWNER_PUBKEY` / `ISSUER_PK` as 48-byte BLS G1 pubkeys, `PROPOSAL_BOND` as a positive odd integer (enforced on `dao_proposal` eve spends), and `EPOCH_SECONDS`, `MAX_LOCK_BLOCKS`, and `EXPIRY` as positive integers.
- **Strict action `args` shapes.** Single-hash actions (`execute`, `veto`, `reject`) require a 1-element list `(hash32)`, `expire` requires `()`, `finalize` accepts only `()` or `(1)` (`late`), and `p2_dao_vault` absorb rejects negative sibling amounts via consensus `coinid` bounds.

### Message catalogue

Every CHIP-25 message in the standard:

| Purpose | Sender → receiver | Mode | Body | What the receiver verifies about the sender |
|---|---|---|---|---|
| Vote | lockup → proposal | `0x3a` | `sha256tree((PROPOSAL_ID choice VOTING_END))` | Coin ID = `coinid(parent, CAT(GOV_TAIL, lockup(owner, active_votes)), amount)` |
| Execute | proposal → treasury | `0x12` | `EXEC_HASH` | Puzzle hash = `singleton(PROPOSAL_ID, proposal(PARAMS, …, STATE=1, tallies))`, using the treasury's own `PARAMS` |
| Reject | treasury → proposal | `0x13` | `sha256("chia-dao-v1-reject" PROPOSAL_ID)` | Puzzle hash = `singleton(TREASURY_ID, treasury_inner_ph)`; the treasury commits to the proposal's puzzle hash and amount `PROPOSAL_BOND` |
| Veto | guardian → proposal coin | `0x17` | `sha256("chia-dao-v1-veto" PROPOSAL_ID)` | Puzzle hash = `singleton(GUARDIAN_ID, guardian_inner_ph)` |
| Vault spend | treasury → vault coin | `0x12` | `sha256tree(delegated_puzzle)` | Puzzle hash = `singleton(TREASURY_ID, treasury_inner_ph)` |
| Module request | module → treasury | `0x12` | `sha256("chia-dao-v1-module" sha256tree(requests))` | Puzzle hash = `singleton(module_id, module_inner_ph)` for a `module_id` in `MODULES` |
| Payout approval | council → `dao_allowance` | `0x12` | `sha256("chia-dao-v1-payout" sha256tree((asset payments)))` | Puzzle hash = `singleton(COUNCIL_ID, council_inner_ph)` |
| Registry approval | registrar → `dao_registry` | `0x12` | `sha256("chia-dao-v1-registry" sha256tree(semantic_ops))` | Puzzle hash = `singleton(REGISTRAR_ID, registrar_inner_ph)` |
| Supply change | treasury → gov-token coin `CAT(GOV_TAIL, inner_ph)` | `0x1a` | `sha256("chia-dao-v1-supply" amount)` | Puzzle hash = `singleton(TREASURY_ID, treasury_inner_ph)` and amount = 1 (checked by `dao_gov_tail`) |
| Absorb | lead vault coin → sibling coin | `0x17` | `sha256("chia-dao-v1-vault-absorb")` | Puzzle hash = the sibling's own (asserted) puzzle hash |
| Escrow milestone approval | arbiter or treasury → `dao_escrow` (puzzle hash or exact coin) | `0x12` or `0x17` | `sha256("chia-dao-v1-escrow-release" sha256tree(tranche_index))` | Puzzle hash = `singleton(approver_id, approver_inner_ph)` with `approver_id ∈ {TREASURY_ID, ARBITER_ID}` |
| Escrow clawback | treasury (passed proposal) → `dao_escrow` | `0x12` or `0x17` | `sha256("chia-dao-v1-escrow-cancel")` | Puzzle hash = `singleton(TREASURY_ID, treasury_inner_ph)`; the arbiter is never accepted |

Mode `0x1a` is reserved for supply messages and mode `0x13` for rejects; the treasury never emits `0x1a` or `0x13` from payload conditions. Messages are matched 1:1: each send must be consumed by exactly one receive, and vice versa.

### Proposal lifecycle

```mermaid
stateDiagram-v2
    [*] --> Voting: launch (eve, tallies nil, review delay satisfied)
    Voting --> Voting: vote batch (inside voting window)
    Voting --> Queued: finalize, passed (after VOTING_END, before VOTING_END + MAX_LOCK_BLOCKS)
    Voting --> [*]: finalize, failed (bond to proposer if quorum met, else to vault)
    Voting --> [*]: late finalize, passed after the deadline (bond to proposer, never queued)
    Queued --> [*]: execute (after TIMELOCK, inside WINDOW), message to treasury, bond to proposer
    Queued --> [*]: veto (guardian message, before GUARDIAN_SUNSET), bond to vault
    Queued --> [*]: reject (treasury proves relative quorum failed), bond to vault
    Queued --> [*]: expire (after TIMELOCK plus WINDOW), bond to proposer
```

A proposal **passes** at finalize if all of these hold:
- `YES + NO + ABSTAIN >= QUORUM`
- `YES > 0`
- `YES × 10000 >= (YES + NO) × PASS_BPS`
- `1 <= PASS_BPS <= 10000`
- `VOTING_END − VOTING_START >= MIN_VOTING_BLOCKS`

At execute time the treasury also enforces relative quorum against the snapshot at `s_eff` (section 2). A queued proposal that fails it can't execute; anyone may reject it.

### 1. `dao_proposal` (singleton inner puzzle)

**Curried:** `PARAMS PROPOSAL_ID PROPOSER_PH EXEC_HASH VOTING_START VOTING_END STATE YES NO ABSTAIN`. `STATE` is `0`/`()` while voting and `1` once queued.

**Solution:** `(lineage action args)`

Every spend emits `ASSERT_MY_AMOUNT PROPOSAL_BOND` and one of two lineage checks:
- **Eve form, `lineage = (birth_height)`:** requires that `STATE`, `YES`, `NO` and `ABSTAIN` are all `nil`; that `PROPOSAL_ID`, `PROPOSER_PH` and `EXEC_HASH` are 32 bytes; that `PROPOSAL_BOND > 0` and odd; that `VOTING_START`, `VOTING_END` and `birth_height` are canonical integers; that `VOTING_END > VOTING_START`; that `VOTING_END − VOTING_START >= MIN_VOTING_BLOCKS`; that `1 <= PASS_BPS <= 10000`; and that `birth_height + MIN_REVIEW_BLOCKS <= VOTING_START`. It emits `ASSERT_MY_PARENT_ID PROPOSAL_ID` and `ASSERT_MY_BIRTH_HEIGHT birth_height`.
- **Normal form, `lineage = (parent_parent_id p_state p_yes p_no p_abstain)`:** emits `ASSERT_MY_PARENT_ID coinid(parent_parent_id, singleton_ph(PROPOSAL_ID, proposal_ph(…, p_state, p_yes, p_no, p_abstain)), PROPOSAL_BOND)`.

| Action | State | `args` | Conditions |
|---|---|---|---|
| `1` vote | Voting | `((lockup_parent amount owner_pubkey active_votes_hash choice) …)`, non-empty | For each record: `RECEIVE_MESSAGE 0x3a body lockup_coin_id`. Choice: 0 = no, 1 = yes, 2 = abstain. Then `ASSERT_HEIGHT_ABSOLUTE VOTING_START`, `ASSERT_BEFORE_HEIGHT_ABSOLUTE VOTING_END`, and `CREATE_COIN` to self with the new tallies, `PROPOSAL_BOND`, hint `TREASURY_ID`. |
| `2` finalize | Voting | `()` or `(1)` (late) | `ASSERT_HEIGHT_ABSOLUTE VOTING_END`. Passed, normal: `ASSERT_BEFORE_HEIGHT_ABSOLUTE VOTING_END+MAX_LOCK_BLOCKS` and `CREATE_COIN` to self with `STATE=1`. Passed, late: `ASSERT_HEIGHT_ABSOLUTE VOTING_END+MAX_LOCK_BLOCKS`, melt and pay the proposer. Failed: melt and pay the proposer if `QUORUM` was met, else `VAULT_PH`. |
| `3` execute | Queued | `(treasury_inner_ph)` | `ASSERT_SECONDS_RELATIVE TIMELOCK_SECONDS`, `ASSERT_BEFORE_SECONDS_RELATIVE TIMELOCK+WINDOW`, `SEND_MESSAGE 0x12 EXEC_HASH singleton_ph(TREASURY_ID, treasury_inner_ph)`, then melt and pay the proposer. |
| `4` veto | Queued | `(guardian_inner_ph)` | Raises if `GUARDIAN_ID` is `()`. Otherwise `RECEIVE_MESSAGE 0x17 sha256("chia-dao-v1-veto" PROPOSAL_ID) singleton_ph(GUARDIAN_ID, guardian_inner_ph)`, `ASSERT_BEFORE_SECONDS_ABSOLUTE GUARDIAN_SUNSET`, then melt and pay `VAULT_PH`. |
| `5` expire | Queued | `()` | `ASSERT_SECONDS_RELATIVE TIMELOCK+WINDOW`, then melt and pay the proposer. |
| `6` reject | Queued | `(treasury_inner_ph)` | `RECEIVE_MESSAGE 0x13 sha256("chia-dao-v1-reject" PROPOSAL_ID) singleton_ph(TREASURY_ID, treasury_inner_ph)`, then melt and pay `VAULT_PH`. |

**Melt and pay** means `CREATE_COIN dest -113` followed by `CREATE_COIN dest (BOND − 1) (TREASURY_ID)`.

### 2. `dao_treasury` (singleton inner puzzle, amount 1)

**Curried:** `MOD_HASH PARAMS MODULES QUORUM_BPS SUPPLY_LOG`.
- `MODULES = ((module_launcher_id . perms) …)`; perms bit 1 = vault, bit 2 = supply.
- `QUORUM_BPS` is the relative quorum in basis points of the snapshot (`0` = off; enforced canonical integer in `0..10000`).
- `SUPPLY_LOG` is `(genesis_payload_hash)` before bootstrap, then `((bucket supply peak) …)`, newest first, with strictly decreasing buckets. A DAO with a foreign TAIL starts at `((0 0 0))`.

**Solution:** `(action args)`. While `SUPPLY_LOG` is a genesis hash only action 3 is accepted (`"treasury: awaiting genesis"`); afterwards action 3 raises.

Every successful spend emits `ASSERT_MY_AMOUNT 1` and recreates the treasury with `CREATE_COIN next 1 (TREASURY_ID)`.

**Supply log update.** Given a nonzero `delta` and a caller-supplied `now_h`, with `G = 1 + MAX_LOCK_BLOCKS / 32` and head entry `(last_k last_supply last_peak)`:
- `k = max(now_h / G, last_k)`; `new_supply = last_supply + delta`; raises `"treasury: bad supply update"` if `new_supply < 0`;
- if `k = last_k` the head becomes `(k new_supply max(last_peak, new_supply))`; otherwise `(k new_supply max(last_supply, new_supply))` is pushed;
- older entries are pruned: keep every entry with bucket `> cutoff = (now_h − 3·MAX_LOCK_BLOCKS − 64) / G − 1`, plus the first entry at or below it;
- emits `ASSERT_HEIGHT_ABSOLUTE now_h` and `ASSERT_BEFORE_HEIGHT_ABSOLUTE now_h+64`.

The log therefore never exceeds `(3·MAX_LOCK_BLOCKS + 128) / G + 4` entries (about 100), and an update is never refused for ordering.

**Snapshot.** `supply_at(s)` walks the log newest first: it skips buckets `> s/G`, takes the maximum `peak` of every bucket in `[(s−64)/G, s/G]`, and at the first older entry returns `max(acc, supply)`. It raises `"treasury: supply snapshot unavailable"` if no entry qualifies. Properties (all fuzzed against a model):
- it never under-counts the true supply at `s`, whatever `now_h` values spenders chose;
- once the chain is past `s` it never decreases; a supply change that lands after `s` can raise it only within about `G + 64` blocks;
- every snapshot with `s > height − 3·MAX_LOCK_BLOCKS` is still available.

**Relative quorum verdict.** `met = (QUORUM_BPS × supply_at(s_eff) <= (yes + no + abstain) × 10000)`, emitted together with `ASSERT_BEFORE_HEIGHT_ABSOLUTE s_eff + 3·MAX_LOCK_BLOCKS`.

**Payload execution** (actions 1 and 3). `payload = (new_inner_ph supply_ops . conditions)`.
- `supply_ops = ((cat_inner_ph amount) …)`, each `cat_inner_ph` 32 bytes, `amount ≠ 0`, and either `amount > 0` or `cat_inner_ph = VAULT_PH` (enforced on-chain so governance melts can only burn DAO-held tokens in `VAULT_PH`, preventing a non-vault inner puzzle from consuming `0x1a` without running `dao_gov_tail` or melting a 1p1v `dao_member_lockup` coin without updating `dao_registry`). For each op: `SEND_MESSAGE 0x1a sha256("chia-dao-v1-supply" amount) cat_ph(GOV_TAIL_HASH, cat_inner_ph)`. The summed delta updates the log.
- If both `supply_ops` and `new_inner_ph` are non-nil, it raises. `next` is `new_inner_ph` if non-nil, else the treasury with the updated log.
- `conditions` are restricted to a **positive allowlist**: each element MUST be either canonical `(REMARK …)` (opcode `1` as a canonical integer atom) or canonical 4-element `(SEND_MESSAGE mode body receiver)` (opcode `66`, `mode` canonical `0x12` or `0x17`, `body` atom, `receiver` 32-byte atom). Any other opcode or shape—including `CREATE_COIN`, `AGG_SIG_*`, `RESERVE_FEE`, `RECEIVE_MESSAGE`, `SOFTFORK`, `SEND_MESSAGE` in modes `0x1a`/`0x13`, or non-canonical integer encodings (`0x0033`)—raises `"treasury: forbidden payload condition"` in both mempool and block consensus modes.
- Positive `supply_ops` (mints) MUST target inner puzzles that can't emit their own `RECEIVE_MESSAGE 0x1a` (`dao_mint_eve`).

| Action | `args` | Behaviour |
|---|---|---|
| `1` execute | `(proposal_id proposer_ph voting_start voting_end yes no abstain payload now_h)` | `proposal_ph = singleton_ph(proposal_id, proposal_inner_ph(PROPOSAL_MOD_HASH, sha256tree(PARAMS), proposal_id, proposer_ph, sha256tree(payload), voting_start, voting_end, 1, yes, no, abstain))`. Emits `RECEIVE_MESSAGE 0x12 sha256tree(payload) proposal_ph`. If `QUORUM_BPS ≠ 0`, raises `"treasury: relative quorum not met"` unless the verdict is met. Runs the payload. |
| `2` module relay | `(module_id module_inner_ph requests now_h)`, `requests` non-empty | Looks up `perms` (`"treasury: unknown module"`). Emits `RECEIVE_MESSAGE 0x12 sha256("chia-dao-v1-module" sha256tree(requests)) singleton_ph(module_id, module_inner_ph)`. Each request is `(1 vault_coin_ph delegated_puzzle_hash)` (needs bit 1; emits `SEND_MESSAGE 0x12 delegated_puzzle_hash vault_coin_ph`) or `(2 cat_inner_ph amount)` (needs bit 2; emits a supply message and updates the log). |
| `3` bootstrap | `(payload now_h)` | Only while `SUPPLY_LOG = (h)` and `sha256tree(payload) = h`. Runs the payload against the log `((0 0 0))`. |
| `4` reject | `(proposal_id proposer_ph voting_start voting_end yes no abstain exec_hash)` | Raises `"treasury: no relative quorum to fail"` if `QUORUM_BPS = 0` and `"treasury: relative quorum met"` if the verdict is met. Otherwise emits the verdict's height assertion and `SEND_MESSAGE 0x13 sha256("chia-dao-v1-reject" proposal_id) proposal_ph PROPOSAL_BOND`, and recreates itself unchanged. |

### 3. `dao_vote_lockup` (CAT2 inner puzzle)

**Curried:** `MOD_HASH MAX_LOCK_BLOCKS OWNER_PUBKEY ACTIVE_VOTES`. `ACTIVE_VOTES` is a list of `(proposal_id . voting_end)` pairs. Tokens are locked by sending them to `CAT(GOV_TAIL, lockup(MOD_HASH, MAX_LOCK_BLOCKS, pk, ()))`.

**Vote:** `(1 (proposal_id proposal_inner_ph choice voting_end prune_height my_amount))`.
- Requires `proposal_id` to be 32 bytes, `choice ∈ {0,1,2}`, `my_amount > 0`, `voting_end > 0`, `prune_height >= 0`, and `proposal_id` not already in `ACTIVE_VOTES`.
- Let `msg = sha256tree((proposal_id choice voting_end))`. It emits:
  - `AGG_SIG_ME OWNER_PUBKEY sha256("chia-dao-v1-vote" msg prune_height)`
  - `ASSERT_MY_AMOUNT my_amount`
  - `ASSERT_HEIGHT_ABSOLUTE max(prune_height, voting_end − MAX_LOCK_BLOCKS)`
  - `SEND_MESSAGE 0x3a msg singleton_ph(proposal_id, proposal_inner_ph)`
  - `CREATE_COIN lockup(…, ((proposal_id . voting_end) . prune(ACTIVE_VOTES, prune_height))) my_amount`
- `prune` drops entries with `voting_end <= prune_height`. Since `ASSERT_HEIGHT_ABSOLUTE prune_height` is enforced, a dropped entry's window has closed.
- `proposal_inner_ph` is unsigned routing data. A wrong value only causes the message to go unmatched.

**Exit:** `(2 (delegated_puzzle delegated_solution))`. Emits `ASSERT_HEIGHT_ABSOLUTE max(voting_end ∈ ACTIVE_VOTES)` and `AGG_SIG_ME OWNER_PUBKEY sha256("chia-dao-v1-exit" sha256tree(delegated_puzzle))`, then runs the delegated puzzle.

### 4. `dao_member_lockup` (CAT2 inner puzzle, 1p1v)

**Curried:** the same as `dao_vote_lockup`, so `dao_proposal` counts membership votes unchanged.

| Action | Solution | Conditions |
|---|---|---|
| `1` vote | as `dao_vote_lockup` | Identical (shared `lockup_lib`) |
| `2` revoke | `(tail_reveal tail_solution)` | Only the CAT2 TAIL-reveal magic. `dao_gov_tail` then requires a treasury supply message of `−1` addressed to this coin's exact puzzle hash, which the treasury relays only for a registry revoke. Revoke is immediate. |

There is no exit path. Any other action raises, so a membership coin can't be transferred, split or merged.

### 5. `p2_dao_vault` (bare, CAT2, NFT1, DID or DataLayer inner puzzle)

**Curried:** `MOD_HASH TREASURY_ID`.

| Path | Solution | Conditions |
|---|---|---|
| Treasury | `(1 (treasury_inner_ph delegated_puzzle delegated_solution))` | `RECEIVE_MESSAGE 0x12 sha256tree(delegated_puzzle) singleton_ph(TREASURY_ID, treasury_inner_ph)`, plus the output of the delegated puzzle |
| Absorb (permissionless) | `(2 (my_puzzle_hash my_amount ((sibling_parent sibling_amount) …)))`, non-empty | `ASSERT_MY_PUZZLEHASH`, `ASSERT_MY_AMOUNT`, `CREATE_COIN VAULT_PH (my_amount + Σ sibling_amount) (TREASURY_ID)`, and for each sibling `SEND_MESSAGE 0x17 ABSORB_MSG coinid(sibling_parent, my_puzzle_hash, sibling_amount)` |
| Absorbed | `(3 (my_puzzle_hash))` | `ASSERT_MY_PUZZLEHASH my_puzzle_hash`, `RECEIVE_MESSAGE 0x17 ABSORB_MSG my_puzzle_hash` |

Absorb merges only coins with an identical *full* puzzle hash, so they are the same asset. Value cannot leave the vault on that path.

**DataLayer store and DID singleton custody.** Because `p2_dao_vault` is a standard delegated-puzzle inner layer, a DAO can own and update any Chia DataLayer singleton (`singleton_top_layer_v1_1` wrapping `dl_metadata_updater` / ownership layer around `VAULT_PH`) or CHIP-0002 DID singleton (`did_innerpuz` around `VAULT_PH`). A passed proposal or a module with `PERM_VAULT` (bit 1) emits `SEND_MESSAGE 0x12 sha256tree(delegated_puzzle) full_singleton_ph`, authorizing the DataLayer store to commit a new Merkle root or the DID singleton to update its metadata while preserving `VAULT_PH` custody. [`tools/decode_payload.py`](../assets/chip-dcarrith-chia-dao-standard/opus/tools/decode_payload.py) supports `--dl-store` and `--did` labels so voters can inspect DataLayer and DID updates before voting.

### 6. `dao_vault_payout` (delegated puzzle)

**Curried:** `CHANGE_PH PAYMENTS`. **Solution:** `(my_amount)`.

It emits `CREATE_COIN ph amount [memos]` for each payment, where every `amount` must be greater than 0. It also emits `ASSERT_MY_AMOUNT my_amount` and, if the change is positive, `CREATE_COIN CHANGE_PH (my_amount − Σ amount)`. It raises if the payments exceed `my_amount`.

### 7. `dao_council` (singleton inner puzzle; council, guardian or registrar)

**Curried:** `M MEMBERS_ROOT`. **Solution:** `(delegated_puzzle delegated_solution member_proof)`.

**Merkle tree layout:** leaf = `sha256(1, sha256tree(member_puzzle))`; branch = `sha256(2, left, right)`. In `member_proof`, a signer's leaf is revealed as `(() member_puzzle . member_solution)`; every other subtree is given as its 32-byte hash.

**Validation.** Each revealed member runs as `(a member_puzzle (c sha256tree(delegated_puzzle) member_solution))`, following the CHIP-0043 member convention. The spend requires that the recomputed root equals `MEMBERS_ROOT`, `M > 0`, and at least `M` revealed leaves.

**Output.** Member conditions, followed by the delegated puzzle's output. The delegated puzzle MUST recreate the singleton (one odd `CREATE_COIN`). Pointing that output at a new `MEMBERS_ROOT` rotates membership.

### 8. `dao_gov_tail` (CAT2 TAIL)

**Curried:** `TREASURY_ID EVE_PARENT_PH`. `EVE_PARENT_PH = VAULT_PH` for a governance token; `()` for a membership token. **TAIL solution:** `(treasury_inner_ph vault_parent_id vault_amount)`; `vault_*` are only needed for an eve mint when `EVE_PARENT_PH` is set.

- There is no genesis or issuer path. Let `supply_change = (parent_is_cat ? 0 : my_amount) + extra_delta`. The TAIL:
  - requires `supply_change ≠ 0`;
  - when the parent isn't a CAT and `EVE_PARENT_PH` is set, requires `parent = coinid(vault_parent_id, EVE_PARENT_PH, vault_amount)`;
  - emits `RECEIVE_MESSAGE 0x1a sha256("chia-dao-v1-supply" supply_change) singleton_ph(TREASURY_ID, treasury_inner_ph) 1`.
- **Rationale for the parent check.** CAT2 proves `parent_is_cat` only when it is true. Without the check, a real CAT coin could omit its lineage proof and have its whole balance counted as new supply. A bare `VAULT_PH` parent is never a CAT and can only be spent by a DAO decision. Membership coins can't leave `dao_member_lockup`, so they can never sit at an eve puzzle hash, and a melt claimed as an eve computes `supply_change = 0`, which is refused. Any **transferable** token MUST set `EVE_PARENT_PH`.

### 9. `dao_mint_eve` (CAT2 inner puzzle, eve coins only)

**Curried:** `OUTPUTS = ((ph amount memos) …)`. **Solution:** `(tail_reveal tail_solution)`. It emits `CREATE_COIN ph amount memos` for each output, followed by the TAIL-reveal magic `CREATE_COIN () -113 tail_reveal tail_solution`. Anyone may spend the eve, but only to `OUTPUTS`. A governance mint is, in one payload:
- `supply_ops = ((tree(dao_mint_eve(OUTPUTS)) total))`;
- a vault message making a bare XCH vault coin create `CAT(GOV_TAIL, dao_mint_eve(OUTPUTS))` with amount `total`.

Voters therefore approve the exact recipients. A melt spends `CAT(GOV_TAIL, VAULT_PH)` coins with a negative `extra_delta` and `supply_ops = ((VAULT_PH −amount))`.

### 10. `dao_allowance` (module; singleton inner puzzle)

**Curried:** `MOD_HASH CONFIG EPOCH_START EPOCH_SPENT`. `CONFIG = (TREASURY_ID COUNCIL_ID PAYOUT_MOD_HASH VAULT_PH EPOCH_SECONDS ALLOWANCES)`, `ALLOWANCES = ((key cap) …)`. `EPOCH_SPENT` is aligned with `ALLOWANCES` (`()` = all zero). Listed in `MODULES` with perms `1` only.

**Solution:** `(council_inner_ph treasury_inner_ph asset payments new_epoch_start)`, `payments = ((ph amount memos) …)` non-empty, every `ph` 32 bytes and `amount > 0`.

| `asset` | Allowance key | Vault coin puzzle hash | Counted |
|---|---|---|---|
| `()` | `()` | `VAULT_PH` | Σ amount |
| `tail_hash` (32 bytes) | `tail_hash` | `cat_ph(tail_hash, VAULT_PH)` | Σ amount |
| `("nft" launcher_id metadata_hash updater_ph owner transfer_program_hash)` | `"nft"` | the full NFT1 puzzle hash, rebuilt on-chain with `VAULT_PH` as the ownership layer's inner puzzle (`launcher_id`, `metadata_hash`, `updater_ph` and `transfer_program_hash` must be 32 bytes; `owner` must be `()` or 32 bytes) | 1 per transfer; `payments` must be exactly `((recipient_ph 1 memos))` |

- The key's new spent value is `(new epoch ? 0 : spent) + counted`, which must be `≤ cap`; unlisted keys raise.
- **Same epoch** (`new_epoch_start = ()`): emits `ASSERT_BEFORE_SECONDS_ABSOLUTE EPOCH_START+EPOCH_SECONDS`.
- **New epoch:** requires `new_epoch_start >= EPOCH_START + EPOCH_SECONDS`. Emits `ASSERT_SECONDS_ABSOLUTE new_epoch_start`, `ASSERT_BEFORE_SECONDS_ABSOLUTE new_epoch_start+EPOCH_SECONDS` and `ASSERT_BEFORE_SECONDS_ABSOLUTE new_epoch_start+600`.
- It emits `RECEIVE_MESSAGE 0x12 sha256("chia-dao-v1-payout" sha256tree((asset payments))) singleton_ph(COUNCIL_ID, council_inner_ph)`, sends the treasury `module_message(((1 vault_coin_ph curry_hash(PAYOUT_MOD_HASH, VAULT_PH, payments))))` by `SEND_MESSAGE 0x12`, and recreates itself with the updated epoch state.

### 11. `dao_registry` (module; singleton inner puzzle, 1p1v)

**Curried:** `MOD_HASH CONFIG ROOT SIZE`. `CONFIG = (TREASURY_ID REGISTRAR_ID ISSUER_PK LOCKUP_MOD_HASH MINT_EVE_MOD_HASH MAX_LOCK_BLOCKS)`. Listed in `MODULES` with perms `2` only. A fresh registry has the sentinel leaf `(() () ())` at index 0 and `SIZE = 1`.

**Tree.** Depth 32. Leaf = `(value next data)`; leaf node = `sha256(1, sha256tree(leaf))`; branch = `sha256(2, left, right)`; an empty slot is the leaf node of `()`. Bit `k` of an index (LSB first) is 1 when the node at level `k` is a right child. Values compare as unsigned bytes (`>s`); `next = ()` means +infinity. `data = (1 pubkey epoch)` for an active identity, `(() votes_hash epoch)` for a revoked one. New leaves are appended at index `SIZE`.

**Solution:** `(registrar_inner_ph treasury_inner_ph ops)`, applied in order:

| Op | Form | Semantic op | Effect |
|---|---|---|---|
| enroll | `(1 nullifier pubkey low_leaf low_idx low_path new_path)` | `(1 nullifier pubkey)` | Proves `low.value < nullifier < low.next`, links `low.next = nullifier`, appends `(nullifier old_next (1 pubkey ()))`. Requires an issuer attestation for epoch `()`. Mints one member coin `dao_member_lockup(pubkey, ())`. |
| revoke | `(2 nullifier next pubkey votes_hash epoch idx path)` | `(2 nullifier)` | Proves the active leaf, stores `(() votes_hash epoch)`, and requests a `−1` supply change to `dao_member_lockup(pubkey, votes_hash)`. |
| reenroll | `(3 nullifier new_pubkey next votes_hash epoch idx path)` | `(3 nullifier new_pubkey)` | Proves the revoked leaf, stores `(1 new_pubkey epoch+1)`. Requires an issuer attestation for `epoch+1`. Mints `dao_member_lockup(new_pubkey, votes_hash)`, inheriting the revoked coin's `ACTIVE_VOTES`. |

Conditions:
- `RECEIVE_MESSAGE 0x12 sha256("chia-dao-v1-registry" sha256tree(semantic_ops)) singleton_ph(REGISTRAR_ID, registrar_inner_ph)`;
- for each enroll / reenroll, unless `ISSUER_PK = ()`: `AGG_SIG_UNSAFE ISSUER_PK sha256("chia-dao-v1-attest" TREASURY_ID nullifier pubkey epoch)`;
- `SEND_MESSAGE 0x12 module_message(requests) singleton_ph(TREASURY_ID, treasury_inner_ph)`, `requests` = `(2 mint_eve(OUTPUTS) n_mints)` if anything is minted, then `(2 member_lockup(pk, votes_hash) −1)` per revoke; `OUTPUTS = ((member_lockup(pk, votes_hash) 1 ()) …)`, newest op first;
- recreation with the new `ROOT` and `SIZE` (`SIZE < 2^32`).

The registrar approves only semantic ops; Merkle proofs are supplied by whoever builds the bundle, so a revoke can be rebuilt against a member's current coin without re-approval.

### 12. `dao_escrow` (bare, CAT2 or NFT1 p2 puzzle)

A one-sided escrow for grants, contractor payments, vesting and bounties. It is funded like any other payee: a governance payout or a council allowance payout pays its puzzle hash. It needs no treasury change.

**Curried:** `MOD_HASH CONFIG SCHEDULE`.
- `CONFIG = (NONCE TREASURY_ID ARBITER_ID BENEFICIARY_PH REFUND_PH EXPIRY)`.
  - `ARBITER_ID` is a singleton launcher ID (e.g. the council) or `()`.
  - `REFUND_PH` is normally `VAULT_PH`.
  - `EXPIRY` is an absolute timestamp in seconds.
  - `NONCE` makes escrows with otherwise identical terms distinct puzzles.
- `SCHEDULE = ((unlock_seconds amount needs_approval) …)`, in release order.
  - Every tranche MUST have `amount > 0` and `0 ≤ unlock_seconds < EXPIRY`. Otherwise release and cancel raise, and only expiry works.
  - `unlock_seconds = 0` means no time lock.
  - A non-nil `needs_approval` makes the tranche a milestone.
- An NFT escrow has exactly one tranche of amount 1.

**State and inductive lineage.** The puzzle hash never changes; the state is the coin amount. Every path asserts `ASSERT_MY_AMOUNT my_amount`. Release and cancel locate the unique `k` such that `my_amount = Σ SCHEDULE[k:].amount` (with `prev_amount = 0` at `k = 0`, or `SCHEDULE[k−1].amount` at `k > 0`), and raise if there is none. The next tranche is `SCHEDULE[k]`. Whenever `k > 0` (`prev_amount > 0`), release and cancel also require `lineage = (parent_parent_id my_outer_ph)` and emit `ASSERT_MY_PUZZLEHASH my_outer_ph` and `ASSERT_MY_PARENT_ID coinid(parent_parent_id, my_outer_ph, my_amount + prev_amount)`. Because only `release` recreates `self_inner_ph`, this inductively proves that any coin at `k > 0` descended from a full `Σ SCHEDULE` deposit at `k = 0`, preventing a cheap suffix-matching decoy coin from intercepting a mode-`0x12` cancel or milestone approval message.

**Solution:** `(my_amount action args)`, where `lineage = ()` at `k = 0` and `(parent_parent_id my_outer_ph)` at `k > 0`.

| Action | `args` | Conditions (besides `ASSERT_MY_AMOUNT` and `k > 0` parent check) |
|---|---|---|
| `1` release | `(approver_id approver_inner_ph mode . lineage)` for milestones, or `lineage` for time-only tranches | `ASSERT_BEFORE_SECONDS_ABSOLUTE EXPIRY`; `ASSERT_SECONDS_ABSOLUTE unlock_k` if non-zero; for a milestone, `approver_id ∈ {TREASURY_ID, ARBITER_ID≠()}` and `RECEIVE_MESSAGE mode sha256("chia-dao-v1-escrow-release" sha256tree(k)) singleton_ph(approver_id, approver_inner_ph)`; `CREATE_COIN BENEFICIARY_PH amount_k (BENEFICIARY_PH)`; if anything remains, `CREATE_COIN curry_hash(MOD_HASH, MOD_HASH, CONFIG, SCHEDULE) (my_amount − amount_k) (TREASURY_ID)` |
| `2` cancel | `(treasury_inner_ph mode . lineage)` | `RECEIVE_MESSAGE mode sha256("chia-dao-v1-escrow-cancel") singleton_ph(TREASURY_ID, treasury_inner_ph)`; `CREATE_COIN REFUND_PH my_amount (REFUND_PH)` |
| `3` expire | `()` | `ASSERT_SECONDS_ABSOLUTE EXPIRY`; `CREATE_COIN REFUND_PH my_amount (REFUND_PH)`. Valid for any amount with no lineage requirement, so it also sweeps dust. |

- `mode` MUST be exactly the atom `0x12` (receiver = this puzzle hash) or `0x17` (receiver = this coin ID); any other encoding raises.
- `BENEFICIARY_PH`, `REFUND_PH` and `TREASURY_ID` MUST be 32 bytes, and `EXPIRY > 0`.
- The arbiter can approve milestones but can never cancel.
- A passed proposal cancels or approves by putting the `SEND_MESSAGE` in its payload conditions.
- Payloads SHOULD use mode `0x12` to the escrow's puzzle hash: it stays valid while unlocked tranches are released during the timelock.

### 13. `dao_shrincs_member` (CHIP-0043 post-quantum SHRINCS member puzzle)

A drop-in post-quantum (or hybrid classical + post-quantum M-of-N) CHIP-0043 member puzzle for `dao_council`, guardian, 1p1v registrar, and escrow arbiter singletons, porting Bram Cohen's [`chialisp-shrincs`](https://github.com/bramcohen/chialisp-shrincs) (`verify.clsp`, pinned to SHRINCS BIP draft `a5891ec5b360a732c097e1d6af1ae59515a2560a`).

**Curried:** `PUBLIC_KEY` (`48` bytes: `pk_seed[16] || sl_root[16] || sf_root[16]`).

**Solution:** `(Delegated_Puzzle my_id signature)`. When invoked inside `dao_council`, `dao_council` supplies `sha256tree(delegated_puzzle)` as `Delegated_Puzzle` and passes `member_solution = (my_id signature)`.

| Mode (`HEIGHT = signature[0]`) | Signature Geometry | Verification & Conditions |
|---|---|---|
| `HEIGHT < 255` (stateful FXMSS / WOTS+C) | `depth = 255 − HEIGHT`, `index_bytes = depth > 64 ? 8 : ⌈depth / 8⌉`, total `531 + index_bytes + 16 × depth` bytes (`548..4,619 B`) | Requires 32-byte `Delegated_Puzzle` and 32-byte `my_id`, verifies FXMSS/WOTS+C signature against `pk_seed \|\| sf_root` over `MESSAGE_HASH = sha256(Delegated_Puzzle \|\| my_id)` (`ctx = b""`), and emits `(ASSERT_MY_COIN_ID my_id)` |
| `HEIGHT = 255` (stateless SLH-DSA fallback) | Fixed `5,777` bytes | Requires 32-byte `Delegated_Puzzle` and 32-byte `my_id`, verifies stateless SLH-DSA signature against `pk_seed \|\| sl_root` over `MESSAGE_HASH = sha256(Delegated_Puzzle \|\| my_id)` (`ctx = b""`), and emits `(ASSERT_MY_COIN_ID my_id)` |

- **Zero overhead when unrevealed:** Because `dao_council` commits member puzzles inside `MEMBERS_ROOT` (`leaf = sha256(1, sha256tree(member_puzzle))`), an unrevealed `dao_shrincs_member` backup leaf adds `0` bytes to routine classical spends while preserving quantum-safe recovery or hybrid M-of-N (`secp256r1_member` + `dao_shrincs_member`) quorums under the same launcher ID.
- **Stateful leaf non-reuse:** Signers and hardware/Ring-0 drivers MUST strictly advance the stateful FXMSS leaf index monotonically per 48-byte `PUBLIC_KEY` and NEVER sign two distinct messages at the same stateful leaf index; stateless callers MUST use the `HEIGHT = 255` SLH-DSA path (`5,777 B`).

### Deployment

1. Launch the guardian, council and (for 1p1v) registrar `dao_council` singletons. For 1p1v, choose the issuer's BLS key.
2. Choose the treasury launcher coin, which fixes `TREASURY_ID` and therefore `VAULT_PH`.
3. Choose the voting asset:
   - **Token-weighted:** `GOV_TAIL = dao_gov_tail(TREASURY_ID, VAULT_PH)`, `LOCKUP_MOD_HASH = dao_vote_lockup`.
   - **1p1v:** `GOV_TAIL = dao_gov_tail(TREASURY_ID, ())`, `LOCKUP_MOD_HASH = dao_member_lockup`.
   - **Foreign TAIL:** `QUORUM_BPS = 0`, `SUPPLY_LOG = ((0 0 0))` at launch, no bootstrap.
4. Launch the modules (`dao_allowance` with `EPOCH_START = now`, `EPOCH_SPENT = ()`; `dao_registry` with the sentinel-only root and `SIZE = 1`) and build `MODULES`.
5. Write the genesis payload (typically a vault message funding the eve `CAT(GOV_TAIL, dao_mint_eve(OUTPUTS))` plus the matching `supply_ops`; a 1p1v DAO may use `(() ())` and enroll through the registry).
6. Spend the launcher to `dao_treasury(MOD_HASH, PARAMS, MODULES, QUORUM_BPS, (sha256tree(genesis_payload)))`, amount 1. Anyone can then run action 3 once.
7. Fund `VAULT_PH`, hinted with `TREASURY_ID`. CATs go to `CAT(tail, VAULT_PH)`; NFTs are transferred to `VAULT_PH`.

### Wallet and driver requirements

- **Discovery.** Treasury, module, proposal and vault outputs are hinted with `TREASURY_ID`. Proposers SHOULD hint the proposal eve the same way.
- **Payload display.** Before asking for a vote signature, wallets MUST show the decoded payload whose `sha256tree` equals `EXEC_HASH`. That covers upgrades (including `MODULES` and perms), supply operations with their mint recipients, and vault payouts. [`tools/decode_payload.py`](../assets/chip-dcarrith-chia-dao-standard/opus/tools/decode_payload.py) is a reference decoder.
- **Vote aggregation.** Signed vote spends MAY be relayed to an aggregator, which batches them into one proposal spend and rebases them onto the current proposal coin by updating the unsigned `proposal_inner_ph`.
- **Supply stamps.** Drivers SHOULD set `now_h` to the current peak height; the spend is valid for 64 blocks.
- **Reject.** Watchers SHOULD reject queued proposals that fail relative quorum, which returns their bond to the vault.
- **Exits.** Wallets SHOULD track each lockup's `ACTIVE_VOTES` and offer exit once the latest `voting_end` has passed.

## Test Cases

[`tests/test_opus_dao.py`](../assets/chip-dcarrith-chia-dao-standard/opus/tests/test_opus_dao.py) validates every bundle with `chia_rs` (`get_conditions_from_spendbundle`, `validate_clvm_and_signature` in `MEMPOOL_MODE`, `check_time_locks`). Each attack must be rejected *for its expected reason*: the exact raised message, or the exact consensus error. Current result: **132/132 scenarios pass** (39 functional/control, 91 attacks, 2 fuzzers), plus **8 branch-coverage edge suites** (**140/140** total suites across both Opus Chialisp 26 and Rue `0.13.1`) achieving **100% Chialisp bytecode branch coverage (`412/412` branch arms)** across all 13 puzzles (`tools/clsp_coverage.py --fail-under 100`).

- **Functional flows:** full lifecycle; vault absorb; 2-of-3 council payout (BLS and secp256r1); council of a WebAuthn passkey + a sub-DAO singleton; council CAT and NFT payouts with independent caps; epoch rollover; guardian veto; bond forfeit vs. refund; expiry; late-finalize refund; treasury upgrade; module rotation; lockup exit; genesis bootstrap; relative quorum boundary; governance mint and melt; mid-flight mint vs. snapshot; bounded log under maximal churn; reject; 1p1v enroll + vote; immediate revoke; key rotation; aggregator rebase; 40-lockup batch; payload decoder (including DataLayer store, DID singletons, NFT/launcher warning, and untrusted `REMARK` sanitization).
- **Tally integrity:** forged eve tallies; forged child; vote record with no lockup; double-counted lockup; re-vote; under-reported CAT amount; zero-amount vote record or lockup spend (`amount <= 0`).
- **Timing:** early exit; late vote; far-future `voting_end`; short voting window (`< MIN_VOTING_BLOCKS`) rejected at eve spend; no review window; early finalize; early execute; stale execute; stale finalize; early late-finalize; veto after sunset; execute beyond snapshot retention.
- **Treasury and supply:** payload swap; `CREATE_COIN` smuggling (canonical and `0x0033`); payload `AGG_SIG_ME` hostage / `RESERVE_FEE` / malformed `SEND_MESSAGE` rejected by positive allowlist; impossible `QUORUM_BPS > 10000` rejected; execute without a proposal; weaker `PARAMS`; relative quorum missed (token and 1p1v); old voter base after a mint; stale `now_h`; back-dated melt to shrink a snapshot; mint without a proposal; holder inflates via `extra_delta`; fake eve; raw mode-`0x1a` message (canonical and `0x001a`); raw mode-`0x13` reject message in payload conditions; governance `supply_op` melt targeting a non-vault inner puzzle; `supply_ops` with upgrade; second bootstrap; wrong bootstrap payload; execute before genesis; reject of a proposal that met quorum; reject without a treasury verdict.
- **Modules:** unlisted module; vault-only module mints; supply-only module spends the vault.
- **Vault:** unauthorized spend; absorbed coin with no lead; lead lies about a sibling's amount.
- **Council and guardian:** allowance exceeded (XCH, CAT, NFT); asset with no allowance; approval replayed against another asset; NFT approval on an XCH coin; NFT transfer to a bad puzzle; early epoch roll; back-dated epoch; back-dated roll after an idle period (two caps); 1-of-3 signatures; payment list swapped; impostor guardian; impostor sub-DAO member.
- **Membership:** duplicate nullifier; stale non-membership proof; enroll without the issuer; enroll without the registrar; tampered eve (one identity, 3 votes); revoke + re-enroll mid-vote to double-vote; revoke with a stale votes hash; replayed issuer attestation; transfer attempt; unauthorized revoke.
- **Escrow:** proposal-funded 3-tranche grant (time, council-approved milestone, time); clawback by proposal after a tranche vests mid-flight (released + refunded = deposit); treasury milestone approval with a coin-bound `0x17` message; expiry refund; CAT2 and NFT1 escrows; council-funded escrow; dust sweep. Attacks: early release; milestone without approval; impostor arbiter (same inner puzzle, other launcher); arbiter cancel; forged treasury cancel; amount lie; approval replayed on a sibling escrow; approval for the wrong tranche; early refund; release after expiry; clawback diverted to a dust coin; clawback or release diverted to a suffix-matching decoy coin (`k > 0` parent lineage check); non-canonical mode `0x0012`. The decoder checks escrow terms and flags an escrow that can never release.
- **Fuzzers:** `dao_registry` vs. a Python indexed-Merkle-tree model (roots, requests, epoch-bound attestations, duplicate refusals); `SUPPLY_LOG` vs. a Python model (updates, pruning, bound, no under-count, monotone snapshot).

Measured mempool costs (including 12,000 per byte) are listed in the [README](../assets/chip-dcarrith-chia-dao-standard/opus/README.md#measured-costs). Highlights: vote batch of 1 / 40 lockups ≈ 135.9M / 2,271.6M; ≈ 54.8M per extra lockup (at most 98 per bundle); execute ≈ 206.4M; a treasury spend with a maximal `SUPPLY_LOG` ≈ 93.2M.

### Live `testnet11` Validation (`chia-node-0` Full Node)

All 12 `chia-dao-v1` puzzles were deployed and exercised end-to-end across 4 sequential `SpendBundle`s (54 total `CoinSpend`s) on Chia `testnet11` (`GENESIS_CHALLENGE = 0x37a90eb5185a9c4439a91ddc98bbadce7b4feba060d50116a067de66bf236615`) using [`tools/kind_testnet11_validate.py`](../assets/chip-dcarrith-chia-dao-standard/opus/tools/kind_testnet11_validate.py):

| Bundle | `testnet11` Block | Block Header Hash | Spends | CLVM Cost | Exercised Puzzles & Governance Actions |
|---|---:|---|---:|---:|---|
| **#1: Genesis & Modules** | `4,960,232` | `0xaa995604d4090ce19b7f3438841823cc93034898699fac723a8b4061ecf8ebb0` | 41 | `917,155,021` | Launched Token DAO (`0x889e85e0...7662`) & 1p1v Soulbound DAO (`0x89b45018...25e1`); genesis bootstrap (`dao_treasury`, `p2_dao_vault`, `dao_vault_payout`, `dao_mint_eve`, `dao_gov_tail`); 2-of-3 mixed-curve council (`BLS12-381`, `Secp256r1`, `Secp256k1`) payout (`dao_council`, `dao_allowance`) into `dao_escrow` + tranche release; 32-level IMT `enroll` (`dao_registry`, `dao_member_lockup`); launched two `dao_proposal` singletons (`0x8db6b1f0...b894`, `0x35d1e19b...6419`) |
| **#2: Governance Voting** | `4,960,245` | `0x8d531f53419e59be0775c2423c09b0b4185dd1dcb3b6b25290493c0e1e35c718` | 5 | `280,652,481` | Cast votes via `dao_vote_lockup` (600 CATs YES -> `0x96391eee...2c56`) and `dao_member_lockup` (1 soulbound CAT YES -> `0xfb9ade9d...b9e0`) |
| **#3: Finalize & Veto** | `4,960,253` | `0x92fd573e27b29c0731b8ea8df45d89426087c2507e29604bb08bd0fcfd57d639` | 5 | `287,535,567` | Queued Token DAO proposal (`0x9275c20f...a02a`); queued & simultaneously melted 1p1v proposal (`0x552aef5c...3ea8`) via `dao_council` guardian veto |
| **#4: Treasury Execute** | `4,960,261` | `0x18004a834b81bbfe124a361b29f5432e468429f6f77b5e16b7ab90839ce482f3` | 3 | `188,958,330` | Executed queued proposal (`dao_proposal` action 3 + `dao_treasury` action 1), advancing Token DAO treasury to `0xbc96597f...f3f5` |

## Reference Implementation

All normative Chialisp 26 files are in [`puzzles/opus/`](../assets/chip-dcarrith-chia-dao-standard/opus/), accompanied by a complete, statically typed [Rue `0.13.1` implementation](../assets/chip-dcarrith-chia-dao-standard/rue/) ([`puzzles/rue/mod_hashes.json`](../assets/chip-dcarrith-chia-dao-standard/rue/mod_hashes.json)) achieving 100% byte-for-byte condition S-expression and consensus validation parity across 31 head-to-head CLVM benchmark scenarios and all 140 test suites (`31,764 B` Opus Chialisp 26 vs. `25,554 B` Rue `0.13.1` compiled size; `-19.55%` smaller in Rue `0.13.1`):

- Puzzles: [`dao_treasury.clsp`](../assets/chip-dcarrith-chia-dao-standard/opus/dao_treasury.clsp), [`dao_proposal.clsp`](../assets/chip-dcarrith-chia-dao-standard/opus/dao_proposal.clsp), [`dao_vote_lockup.clsp`](../assets/chip-dcarrith-chia-dao-standard/opus/dao_vote_lockup.clsp), [`dao_member_lockup.clsp`](../assets/chip-dcarrith-chia-dao-standard/opus/dao_member_lockup.clsp), [`p2_dao_vault.clsp`](../assets/chip-dcarrith-chia-dao-standard/opus/p2_dao_vault.clsp), [`dao_vault_payout.clsp`](../assets/chip-dcarrith-chia-dao-standard/opus/dao_vault_payout.clsp), [`dao_council.clsp`](../assets/chip-dcarrith-chia-dao-standard/opus/dao_council.clsp), [`dao_gov_tail.clsp`](../assets/chip-dcarrith-chia-dao-standard/opus/dao_gov_tail.clsp), [`dao_mint_eve.clsp`](../assets/chip-dcarrith-chia-dao-standard/opus/dao_mint_eve.clsp), [`dao_allowance.clsp`](../assets/chip-dcarrith-chia-dao-standard/opus/dao_allowance.clsp), [`dao_registry.clsp`](../assets/chip-dcarrith-chia-dao-standard/opus/dao_registry.clsp), [`dao_escrow.clsp`](../assets/chip-dcarrith-chia-dao-standard/opus/dao_escrow.clsp), [`dao_shrincs_member.clsp`](../assets/chip-dcarrith-chia-dao-standard/opus/dao_shrincs_member.clsp)
- Companion Rue `0.13.1` suite: [`puzzles/rue/puzzles/`](../assets/chip-dcarrith-chia-dao-standard/rue/puzzles/), [`puzzles/rue/build.py`](../assets/chip-dcarrith-chia-dao-standard/rue/build.py), [`puzzles/rue/README.md`](../assets/chip-dcarrith-chia-dao-standard/rue/README.md), [`tools/benchmark_opus_vs_rue.py`](../assets/chip-dcarrith-chia-dao-standard/opus/tools/benchmark_opus_vs_rue.py)
- Libraries: [`include/dao_lib.clib`](../assets/chip-dcarrith-chia-dao-standard/opus/include/dao_lib.clib), [`include/lockup_lib.clib`](../assets/chip-dcarrith-chia-dao-standard/opus/include/lockup_lib.clib), [`include/dao_shapes.clib`](../assets/chip-dcarrith-chia-dao-standard/opus/include/dao_shapes.clib), [`include/shapes.clib`](../assets/chip-dcarrith-chia-dao-standard/opus/include/shapes.clib), [`include/pack.clib`](../assets/chip-dcarrith-chia-dao-standard/opus/include/pack.clib), [`include/condition_codes.clib`](../assets/chip-dcarrith-chia-dao-standard/opus/include/condition_codes.clib), [`include/shrincs.clib`](../assets/chip-dcarrith-chia-dao-standard/opus/include/shrincs.clib)
- Agent & Voter Tooling: [`puzzles/AGENTS.md`](../assets/chip-dcarrith-chia-dao-standard/AGENTS.md), [`puzzles/constants.json`](../assets/chip-dcarrith-chia-dao-standard/constants.json), [`tools/self_check.py`](../assets/chip-dcarrith-chia-dao-standard/opus/tools/self_check.py), [`tools/build_llms_full.py`](../assets/chip-dcarrith-chia-dao-standard/opus/tools/build_llms_full.py), [`puzzles/llms-full.txt`](../assets/chip-dcarrith-chia-dao-standard/llms-full.txt)
- Architecture walkthrough (diagrams for every feature): [`ARCHITECTURE.md`](../assets/chip-dcarrith-chia-dao-standard/opus/ARCHITECTURE.md)
- Build, test and tools: [`build.py`](../assets/chip-dcarrith-chia-dao-standard/opus/build.py), [`tests/`](../assets/chip-dcarrith-chia-dao-standard/opus/tests/), [`tools/decode_payload.py`](../assets/chip-dcarrith-chia-dao-standard/opus/tools/decode_payload.py)
- Docs: [`README.md`](../assets/chip-dcarrith-chia-dao-standard/opus/README.md) (operator guide, red-team findings)

## Security

**Trust model:**

| Actor | Can | Cannot |
|---|---|---|
| Token holder | Lock tokens, vote once per proposal, exit after the windows close | Double-vote, exit early to vote again, inflate their weight, mint or melt tokens |
| Proposer | Launch a proposal (bond at risk) | Pre-load tallies, weaken the rules, launch with a short voting window, change the payload after the vote, freeze voters' tokens, execute after the finalize deadline, recover the bond of a proposal that missed quorum |
| Anyone | Bootstrap genesis once; finalize, execute, expire or reject at the right time; absorb vault coins | Run another genesis, execute outside the window, reject a proposal that met quorum, run an unapproved payload, spend vault coins, forge a supply message, lower a snapshot by back-dating |
| Council (via `dao_allowance`) | For each asset in `ALLOWANCES` (XCH, CATs, NFT1 transfers), pay up to its `cap` per epoch | Exceed, bank or back-date allowance, pay an unlisted asset, replay an approval against another asset, alter signed payments, mint, melt or migrate |
| Guardian | Veto queued proposals until `GUARDIAN_SUNSET` | Move funds, veto after the sunset |
| Registrar (via `dao_registry`) | Enroll issuer-attested identities, revoke immediately, rotate keys | Enroll an identity twice, enroll without the issuer, replay an attestation, give a key weight above 1, let a rotated key re-vote, move funds |
| Issuer | Attest `(nullifier, pubkey, epoch)` | Enroll without the registrar, mint or move anything |
| Module | Exactly the requests its perms allow | Anything else; act once removed from `MODULES` |
| Escrow beneficiary | Receive each tranche once it unlocks (and is approved, for milestones) | Redirect funds, take a tranche early or after `EXPIRY`, skip a milestone approval, lie about the remaining amount, divert a clawback to a cheap suffix decoy coin |
| Escrow arbiter (`ARBITER_ID`) | Approve milestone tranches of escrows that name it | Cancel or claw back, approve for another escrow or tranche, move any other funds |
| DAO (passed proposal) | Any action, including upgrade via `new_inner_ph` and supply changes via `supply_ops` | Bypass the vote, the timelock, the veto window or the relative quorum |

**Internal review.** Three rounds of adversarial review of the v1 puzzles found no critical issues. All actionable findings—unbounded supply-log growth, attestation replay, back-dated epoch rolls, back-dated melts lowering a snapshot, bond refunds for proposals missing relative quorum, suffix-decoy escrow clawback diversion (`k > 0` parent lineage check), raw mode-`0x13` reject messages in payload conditions, positive payload condition allowlisting (`REMARK` + canonical 4-element `0x12`/`0x17` `SEND_MESSAGE` to 32-byte receiver), canonical `0 <= QUORUM_BPS <= 10000` bounding, zero-amount vote rejection (`my_amount > 0` / `amount > 0`), non-vault governance melts, and short-window eve proposals—are fixed on-chain and pinned by tests; informational findings are documented in the README.

**Residual risks and limitations:**

- **Unaudited.** While all 12 puzzles have been deployed and validated end-to-end on `testnet11` (blocks `4,960,232`–`4,960,261`), an independent third-party audit is recommended before Final status.
- **Identity truth is off-chain.** The registry enforces one enrollment per nullifier and one vote per identity per proposal. It can't check that the issuer gives each person one nullifier or never binds one key to two identities.
- **Vote renting.** Atomic borrow-and-vote is impossible (tokens stay locked until the window closes), but renting or buying votes for the whole window is an economic risk no bearer-key scheme prevents.
- **Conservative snapshot.** The snapshot can over-count by mints that land within about `G + 64` blocks after `s_eff`, which errs toward refusing execution. Tokens minted or members enrolled later can vote but aren't in the denominator.
- **Governance mints of membership tokens.** Governance `supply_ops` cannot melt non-vault coins on-chain (closing C6 for melts), though a passed proposal can still mint tokens via `dao_mint_eve`. The decoder flags all `supply_ops`.
- **Contention is reduced, not removed.** Each vote batch spends the proposal singleton. At most 98 lockups fit in one bundle; very large electorates may need a CHIP-0058-style tally.
- **Upgrade power.** A passed proposal can replace the treasury module. The timelock, guardian review and payload decoding are the safeguards.
- **Payload conditions** are restricted on-chain by `filter_payload` to a positive allowlist of canonical `REMARK` (`0x01`) and canonical 4-element `SEND_MESSAGE` (`0x42`) in modes `0x12` or `0x17` to a 32-byte receiver. Voters should still inspect decoded messages to vault coins, escrows, or external singletons.
- **Escrow ordering and races.** Tranches release strictly in order, so an unapproved milestone blocks later tranches until a clawback or expiry. Once a tranche has unlocked, the beneficiary can release it before a pending clawback executes. Because intermediate states (`k > 0`) verify parent lineage inductively from `k = 0`, a decoy coin cannot intercept a mode-`0x12` clawback without funding 100% of `Σ SCHEDULE` at `k = 0` (which is sent to `REFUND_PH` on cancel). Two-sided escrow is out of scope (use Offers).
- **Melted mojos** go to the bundle builder, normally as fee.

**Wyoming DUNA / IRC § 501(c)(4) note (not legal advice).** For an organization formed under the Wyoming Decentralized Unincorporated Nonprofit Association Act (Wyo. Stat. § 17-32-101 et seq.) that seeks § 501(c)(4) status, the timelock and guardian veto give elected guardians a defined window to stop payloads that could amount to private inurement or ultra vires acts. The sunset parameter limits that power to a period set out in the governing principles. Counsel should confirm how these controls map to the association's fiduciary and tax-compliance obligations.

## Additional Assets

None beyond the reference implementation files listed above.

## Acknowledgments

- **Bram Cohen** for creating Chia, CLVM, and Chialisp, for authoring the compile-time shape, `pack`, `li`, and `curry_hashes` idioms in [`Chia-Network/chia-gaming`](https://github.com/Chia-Network/chia-gaming/blob/main/clsp/std/shapes.md) adapted in `puzzles/opus/include/`, and for authoring [`bramcohen/chialisp-shrincs`](https://github.com/bramcohen/chialisp-shrincs) (`verify.clsp`, Apache-2.0) ported into `include/shrincs.clib` and `dao_shrincs_member`.
- **Rigidity (Brandon Haggstrom)** for creating the statically typed **[Rue](https://rue-lang.com)** programming language ([`xch-dev/rue`](https://github.com/xch-dev/rue)) and `rue-cli` compiler used in the companion `puzzles/rue/` implementation, as well as puzzle/simulator primitives across `chia_rs` and [`Chia-Network/chia-for-agents`](https://github.com/Chia-Network/chia-for-agents).

## Copyright

This CHIP is licensed under [CC0 1.0 Universal](https://creativecommons.org/publicdomain/zero/1.0/).
