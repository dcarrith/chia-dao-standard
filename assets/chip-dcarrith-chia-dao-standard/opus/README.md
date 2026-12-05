# Opus 5.5 Chia DAO puzzles (`chia-dao-v1`)

A set of Chialisp puzzles for on-chain DAO governance on Chia:
- token-weighted voting, or sybil-resistant one-member-one-vote (1p1v);
- a treasury that only moves funds through approved proposals or DAO-approved modules;
- relative (percentage-of-supply) quorum, measured against a conservative on-chain supply **snapshot**, for both token and 1p1v DAOs; a queued proposal that missed it can be closed on-chain, forfeiting its bond to the vault;
- an enforced on-chain genesis supply;
- an M-of-N council with per-asset spending caps on XCH, CATs and NFTs (supporting classical BLS/secp256r1/passkey/secp256k1/singleton and post-quantum hybrid **SHRINCS** member puzzles);
- escrowed grants (XCH, CATs or NFTs) that vest on a schedule and/or on milestone approval, can be clawed back only by a passed proposal, and refund to the vault at expiry;
- a guardian veto that expires.

Status: the puzzles compile reproducibly with `chialisp 0.7.0` (`*standard-cl-26*`, accompanied by a companion statically typed [Rue `v0.13.1` suite](../rue/)). A suite of **132 tests** checks every spend bundle with the real `chia_rs` consensus code: 39 normal-use and control flows, 91 attacks and 2 randomized model-checking fuzzers (plus 8 branch-coverage edge suites = **140/140** suites, passing on both Opus Chialisp 26 and Rue `0.13.1`). That covers CLVM, conditions, CHIP-25 message matching, BLS aggregate signatures (including `AGG_SIG_UNSAFE`), post-quantum SHRINCS signatures (stateful FXMSS/WOTS+C + stateless SLH-DSA), and CHIP-14 timelocks, in both `MEMPOOL_MODE` and block mode (`flags=0`). Every attack test pins the exact rejection reason: the raised message, or the consensus error. An internal adversarial and CHIP-readiness review (C1–C11 and S1–S10 below) found no critical issues; its actionable findings are fixed and pinned by tests, and the core 12 puzzles have been deployed and exercised end-to-end on Chia `testnet11`. **Nothing here has been independently audited.** Obtain an independent third-party audit before putting mainnet value behind it.

| Puzzle | Layer | Role |
|---|---|---|
| [dao_treasury.clsp](dao_treasury.clsp) | singleton inner | The DAO's identity (`TREASURY_ID` = launcher ID). Authorizes vault spends, upgrades and governance-token supply changes. Keeps `SUPPLY_LOG`, a bounded, bucketed history of the supply, for snapshot quorum. Relays requests from listed modules. Runs a one-time genesis payload. Certifies when a queued proposal missed relative quorum. Holds no funds itself. |
| [dao_proposal.clsp](dao_proposal.clsp) | singleton inner | One singleton per proposal. Counts votes and runs the lifecycle: voting → queued → executed / vetoed / rejected / expired. A passing proposal finalized too late is closed instead of queued. |
| [dao_vote_lockup.clsp](dao_vote_lockup.clsp) | CAT2 inner | Governance tokens locked here can vote. Each lockup votes at most once per proposal and can't exit until the voting windows it joined have closed. |
| [dao_gov_tail.clsp](dao_gov_tail.clsp) | CAT2 TAIL | TAIL for both the governance token and the membership token. Every mint or melt needs a treasury supply message, including genesis, so `SUPPLY_LOG` is exact. |
| [dao_mint_eve.clsp](dao_mint_eve.clsp) | CAT2 inner (eve) | Mint template. The recipients are curried in, so voters (or the registry) fix exactly who receives new tokens. |
| [dao_member_lockup.clsp](dao_member_lockup.clsp) | CAT2 inner | 1p1v membership coin. Uses the same vote path as `dao_vote_lockup`. It has no exit or transfer, and the registry can revoke it at any time. |
| [dao_registry.clsp](dao_registry.clsp) | singleton inner (module) | 1p1v membership registry. An indexed Merkle tree of issuer-attested identity nullifiers: no identity can be enrolled twice, and key rotation can't double-vote. Mints and melts membership coins through the treasury. |
| [dao_allowance.clsp](dao_allowance.clsp) | singleton inner (module) | Council spending module. Per-asset caps per epoch for XCH, any CAT, and NFT1 transfers. |
| [p2_dao_vault.clsp](p2_dao_vault.clsp) | bare / CAT / NFT inner | Holds every DAO asset. Spends need a treasury message. Anyone can consolidate vault coins. |
| [dao_vault_payout.clsp](dao_vault_payout.clsp) | delegated puzzle | Standard payout template: pays a fixed list and computes the change on-chain. |
| [dao_escrow.clsp](dao_escrow.clsp) | bare / CAT / NFT inner | One-sided escrow. Tranches release to a fixed beneficiary on a schedule and/or on arbiter (or treasury) approval. Only the treasury can claw back, and anyone can refund to the vault after expiry. The state is the coin amount, so the puzzle hash stays stable. |
| [dao_council.clsp](dao_council.clsp) | singleton inner | M-of-N multisig over CHIP-43 (MIPS) member puzzles (BLS, secp256r1, passkey, secp256k1, singleton, and post-quantum `dao_shrincs_member`). Used for the council, the guardian and the registrar. |
| [dao_shrincs_member.clsp](dao_shrincs_member.clsp) | CHIP-43 member | Post-quantum hybrid SHRINCS member puzzle (`PUBLIC_KEY` = 48 B: stateful FXMSS/WOTS+C `548..4,619 B` + stateless SLH-DSA fallback `5,777 B`). Enables pure PQ or hybrid classical+PQ quorums with 0 byte overhead when unrevealed in `MEMBERS_ROOT`. |
| [include/shrincs.clib](include/shrincs.clib) | library | Reusable Chialisp 26 `(shrincs_verify PUBLIC_KEY MESSAGE_HASH SIGNATURE)` library ported from Bram Cohen's [`bramcohen/chialisp-shrincs`](https://github.com/bramcohen/chialisp-shrincs) (`verify.clsp`, Apache-2.0) |
| [include/dao_lib.clib](include/dao_lib.clib) | library | Pinned mainnet mod hashes, variadic `curry_hashes`, singleton / CAT / lockup / proposal / mint-eve puzzle-hash builders, `module_message` |
| [include/dao_shapes.clib](include/dao_shapes.clib) | library | Shared cross-puzzle wire layouts (`dao-params`, `dao-payload`, `payment-row`) and accumulator shapes (`acc-pair`) |
| [include/shapes.clib](include/shapes.clib) | library | Compile-time shape macros (`defun-shape`, `make`, `invoke`, `get-field`, `if-shape`) adapted from Bram Cohen's `std.shapes` in `Chia-Network/chia-gaming` |
| [include/pack.clib](include/pack.clib) | library | Raw tree constructor (`pack`) and inline argument-identity (`li`) adapted from Bram Cohen's `std.pack` / `std.li` in `Chia-Network/chia-gaming` |
| [include/lockup_lib.clib](include/lockup_lib.clib) | library | Vote path shared by both lockup puzzles |
| [include/condition_codes.clib](include/condition_codes.clib) | library | Condition opcodes and CHIP-25 modes |
| [tools/decode_payload.py](tools/decode_payload.py) | off-chain | Decodes and checks a proposal payload against its `EXEC_HASH` for reviewers, including module upgrades, DataLayer stores, and DIDs |

Compiled hex files are next to each source file. Mod hashes are in [mod_hashes.json](mod_hashes.json).

## Architecture

This is the overview. [ARCHITECTURE.md](ARCHITECTURE.md) walks through every feature, with 20 diagrams (state machines, sequences, supply log, registry tree, escrow, trust boundaries, invariants mapped to tests).

```mermaid
flowchart LR
  subgraph Voters
    L1["vote lockup CAT (owner key)"]
    L2["member lockup CAT (1p1v)"]
  end
  P["Proposal singleton (tallies in curried state)"]
  T["Treasury singleton (PARAMS, MODULES, QUORUM_BPS, SUPPLY_LOG)"]
  V["p2_dao_vault coins (XCH, CATs, NFTs)"]
  C["Council singleton (M-of-N MIPS)"]
  A["Allowance module (per-asset epoch caps)"]
  G["Guardian singleton (M-of-N MIPS)"]
  R["Registrar singleton (M-of-N MIPS)"]
  I["Issuer key (off-chain identity checks)"]
  REG["Registry module (indexed Merkle tree)"]
  TAIL["dao_gov_tail (mint / melt)"]
  L1 -- "SEND 0x3a vote" --> P
  L2 -- "SEND 0x3a vote" --> P
  P -- "SEND 0x12 EXEC_HASH (after timelock, inside window)" --> T
  G -- "SEND 0x17 veto (before sunset)" --> P
  C -- "SEND 0x12 payout(asset, payments)" --> A
  A -- "SEND 0x12 module(vault request)" --> T
  R -- "SEND 0x12 registry(ops)" --> REG
  I -- "AGG_SIG_UNSAFE attest(nullifier, key)" --> REG
  REG -- "SEND 0x12 module(supply requests)" --> T
  T -- "SEND 0x12 tree(delegated puzzle)" --> V
  T -- "SEND 0x1a supply(amount)" --> TAIL
  E["dao_escrow (tranches, milestones)"]
  V -- "payout funds grant" --> E
  C -- "SEND 0x12 escrow-release" --> E
  T -- "SEND 0x12 escrow-cancel (passed proposal)" --> E
  E -- "refund unreleased" --> V
```

**How proposals become trustworthy.** Anyone can launch a singleton running `dao_proposal` with fake tallies. So every proposal spend has to prove its history:
- **Eve spend:** the parent must be the launcher, every tally must be exactly `nil`, `PROPOSAL_ID` / `PROPOSER_PH` / `EXEC_HASH` must be 32-byte hashes, `PROPOSAL_BOND` must be positive and odd, `VOTING_START` / `VOTING_END` / `birth_height` must be canonical integers, `VOTING_END - VOTING_START >= MIN_VOTING_BLOCKS`, and `1 <= PASS_BPS <= 10000`.
- **Later spends:** the parent's coin ID is rebuilt with `coinid` from the claimed previous state.

By induction, any live proposal coin's tallies come only from vote messages it checked.

The treasury then rebuilds the full puzzle hash of a *queued* proposal using **its own** `PARAMS` before accepting an execute message. Because of that:
- a proposal can't pick a weaker quorum or threshold for itself;
- changing DAO parameters cancels proposals already in flight instead of re-scoring them after the fact.

**How votes become trustworthy.** A vote is `SEND_MESSAGE 0x3a`: the sender is the lockup's full coin ID and the receiver is the proposal's singleton puzzle hash. The proposal rebuilds the lockup's coin ID from `(parent, CAT(GOV_TAIL, lockup(owner, active_votes)), amount)`, so a vote's weight is the coin's real CAT amount.

Messages are matched 1:1, so a duplicate vote record would need a duplicate send, and consensus rejects it.

**Quorum.** There are two checks, and both must pass:
- **Absolute floor.** The proposal checks `PARAMS QUORUM` when it finalizes.
- **Relative quorum (snapshot).** The treasury checks it at execute time: `yes + no + abstain ≥ QUORUM_BPS / 10000 × supply_at(s_eff)`, where `s_eff = max(VOTING_START, VOTING_END − MAX_LOCK_BLOCKS)`. That is the first height at which any lockup could have voted. Supply changes after `s_eff` can't lower the bar, and can raise it only within a short window (below).

The supply is exact because `dao_gov_tail` refuses every mint or melt that doesn't carry a mode-`0x1a` supply message from the treasury. The treasury emits that message only for a `supply_op` in a passed or genesis payload, or for a request from a module with the supply permission. It logs the change in the same spend. Payload conditions can't forge it: modes `0x1a` and `0x13` are filtered out, and the mode is compared numerically, so a non-canonical encoding is caught too. Negative `supply_ops` (melts) must target `VAULT_PH` on-chain (`a_gov_melt_non_vault`).

**Supply log.** `SUPPLY_LOG = ((bucket supply peak) ...)`, newest first. Heights are grouped into buckets of `G = 1 + MAX_LOCK_BLOCKS / 32` blocks. Each entry holds the supply at the end of the bucket and the highest supply seen in it. A change is stamped with a caller-supplied `now_h` that must be within 64 blocks of the real height (`ASSERT_HEIGHT_ABSOLUTE now_h`, `ASSERT_BEFORE_HEIGHT_ABSOLUTE now_h+64`). Stamps never go backwards (an older stamp merges into the newest bucket), so ordering can't brick the treasury. `supply_at(s)` returns the highest peak of every bucket that touches `[s − 64, s]`, carried in from the newest older entry. So the snapshot:
- **never under-counts** the true supply at `s`, even with back-dated stamps (red-team C4, `a_snapshot_backdated_melt`);
- may **over-count** (fail safe): a mint that lands up to about `G + 64` blocks after `s` can be included, and so can the supply before a melt in that window. A mint after that window doesn't move the bar (`t_snapshot_midflight_mint`);
- **never decreases** once taken, so an execute and a reject of the same proposal can't both succeed;
- has a **bounded size**: entries older than `3 × MAX_LOCK_BLOCKS + 64` are pruned, leaving at most about 100 entries for any `MAX_LOCK_BLOCKS`, whatever the mint or melt rate (red-team C1, `t_log_bounded`).

Execute asserts `height < s_eff + 3 × MAX_LOCK_BLOCKS`, so it never needs a pruned entry. The fuzzer `f_supply_log` checks the puzzle against a Python model and checks the first two properties on every step.

**Reject.** A proposal can pass the absolute floor and still miss relative quorum. Without a way to close it, it would wait out its window and get its bond back. Instead, anyone can run treasury action 4. It recomputes the queued proposal's puzzle hash and the snapshot, raises unless relative quorum is **not** met, and sends `SEND_MESSAGE 0x13 sha256("chia-dao-v1-reject" proposal_id)` to that proposal. The proposal (action 6) melts and pays its bond to the vault. Because the snapshot never decreases, a rejected proposal could never have executed later (red-team C5, `t_reject_relative_quorum`, `a_reject_quorum_met`, `a_reject_forged`).

**Finalize deadline.** A passing proposal can only be queued before `VOTING_END + MAX_LOCK_BLOCKS`. After that, `finalize` with the `late` flag closes it: the proposal melts and the bond goes back to the proposer, but it can't execute. This keeps a stale proposal from executing long after its supply snapshot is gone.

**Modules.** `MODULES = ((launcher_id . perms) ...)` lists DAO-approved singletons. Bit 1 lets a module authorize vault spends; bit 2 lets it mint and melt. A module sends `SEND_MESSAGE 0x12 sha256("chia-dao-v1-module" tree(requests))` to the treasury, which relays each request it is allowed to make. The policy lives in the module, so new spending or membership rules don't need a new treasury. Adding, removing or re-scoping a module is a governance migration.

**Membership (1p1v).** Each member is an *identity*, named by a 32-byte nullifier that an off-chain issuer derives from a credential (proof of personhood, KYC and so on). `dao_registry` keeps every nullifier ever enrolled in an indexed Merkle tree (a sorted linked list committed in a depth-32 Merkle tree). Enrolling needs a non-membership proof, so the same identity can never be enrolled twice, even by a colluding registrar. The issuer signs every `(nullifier, key, epoch)` binding, so the registrar can't invent identities either. Each leaf carries an enrollment epoch that goes up on every re-enrollment, so an old attestation can't be replayed to reinstate a revoked key (red-team C2, `a_registry_attest_replay`). Revoking melts the coin immediately and records its `ACTIVE_VOTES` hash in the leaf. Re-enrolling the identity under a new key carries the same `ACTIVE_VOTES`, so the new key can't vote again on a proposal the old key voted on. Every membership coin is minted and melted through the treasury, so `SUPPLY_LOG` is the exact active-member count, and relative quorum works for 1p1v too.

**Escrow.** `dao_escrow` is a payee like any other, so a governance payout or a council allowance payout can fund it with no treasury change. It pays a fixed `BENEFICIARY_PH` one tranche at a time, in order:
- a time tranche once `ASSERT_SECONDS_ABSOLUTE unlock` passes, and anyone may trigger it;
- a milestone tranche on a `chia-dao-v1-escrow-release` message from the `ARBITER_ID` singleton (e.g. the council) or the treasury.

A passed proposal can claw back every unreleased mojo to `REFUND_PH` with a `chia-dao-v1-escrow-cancel` message. The arbiter can approve but **never** cancel. After `EXPIRY`, anyone can send the remainder to `REFUND_PH`, and no release is possible. The state is the coin amount (the sum of the remaining tranches), so the puzzle hash never changes. Every release or cancel at tranche index `k > 0` also proves 1-step parent lineage (`parent_amount = my_amount + prev_tranche_amount` at the same puzzle hash), so a freshly funded suffix-amount decoy coin cannot intercept a mode `0x12` clawback or milestone release (`a_escrow_cancel_suffix_decoy`). A clawback proposal sent with mode `0x12` to that puzzle hash still executes if a tranche vests during its timelock (`t_escrow_clawback`). The same puzzle works bare, under CAT2, or as an NFT1 p2 puzzle.

**Contention.** The owner's signature covers `(proposal_id, choice, voting_end, prune_height)` but not the proposal's current coin. An aggregator can therefore rebase signed votes onto the newest proposal coin without anyone re-signing, and the test `t_aggregator_rebase` shows this. One bundle can carry up to 98 lockups (measured below), so a single aggregator spend per block absorbs a large voting burst.

## Trust model

| Actor | Can | Cannot |
|---|---|---|
| Token holder | Lock, vote once per proposal, exit after the windows close | Vote twice, exit early to vote again, under-report the amount in a CAT ring, vote after the window, mint or melt tokens |
| Proposer (anyone with the bond) | Launch a proposal after the review delay | Pre-load tallies, choose weaker rules, launch with a short voting window or out-of-range `PASS_BPS`, change the payload after the vote, freeze voters' tokens with a far-future `voting_end` (capped by `MAX_LOCK_BLOCKS`), execute a stale proposal after the finalize deadline, recover the bond of a proposal that missed relative quorum |
| Anyone | Bootstrap genesis once with the precommitted payload; finalize, execute, expire or reject a proposal at the right time; consolidate vault coins | Run a different genesis, execute early or late, reject a proposal that met relative quorum, run a payload other than the approved one, spend vault coins, send a forged supply or reject message, stamp the supply log outside the 64-block slack, lower a snapshot by back-dating |
| Council (M-of-N, via `dao_allowance`) | For each listed asset (XCH, a CAT, or NFT1 transfers), pay out up to its cap per `EPOCH_SECONDS` through `dao_vault_payout` | Go over a cap, pay an asset with no allowance, replay an approval against a different asset, start epochs early or back-date them (an epoch roll must be spent within 600 s of the new epoch start it claims, so two caps can't be squeezed into one period; red-team C3, `a_epoch_backdate_double`), send an NFT approval to a non-NFT coin, change the payment list after signing, mint, melt or migrate |
| Guardian (M-of-N) | Veto a queued proposal during its timelock, until `GUARDIAN_SUNSET` | Veto after the sunset, move funds, delay votes |
| Registrar (M-of-N, 1p1v) | Enroll issuer-attested identities, revoke a member immediately, rotate a member's key | Enroll an identity twice, enroll without the issuer's signature, replay an old attestation, give a key weight above 1, let a rotated key re-vote, forge tree proofs, act without its singleton's message, move funds |
| Issuer (off-chain key, 1p1v) | Attest `(nullifier, key, epoch)` bindings | Enroll anyone without the registrar, mint or move anything. **Trusted** to issue one nullifier per real person and not to reuse a key across identities. |
| Module (listed in `MODULES`) | Exactly the requests its perms allow | Anything outside its perms; act once removed from `MODULES` |
| Escrow beneficiary | Receive each tranche once it unlocks (and is approved, for milestones); anyone may trigger an unlocked time tranche | Redirect funds, release early or after `EXPIRY`, skip an approval, lie about the remaining amount, intercept a `k > 0` cancel with a suffix-amount decoy (`a_escrow_*`) |
| Escrow arbiter (`ARBITER_ID`) | Approve milestone tranches of escrows that name it | Cancel or claw back, approve another escrow's or another tranche's release, impersonate via a look-alike singleton |
| DAO (passed proposal) | Anything: payouts, parameter changes, module, guardian or registrar rotation, mint or melt either token, treasury upgrade via `new_inner_ph` | Skip the vote, the timelock, the guardian window or the relative quorum |

## Spend formats

`PARAMS` is one list, curried identically into the treasury and every proposal:

```
(TREASURY_ID PROPOSAL_MOD_HASH LOCKUP_MOD_HASH GOV_TAIL_HASH MAX_LOCK_BLOCKS VAULT_PH
 GUARDIAN_ID GUARDIAN_SUNSET QUORUM PASS_BPS MIN_REVIEW_BLOCKS MIN_VOTING_BLOCKS
 TIMELOCK_SECONDS EXECUTION_WINDOW_SECONDS PROPOSAL_BOND)
```

| Puzzle | Curried | Solution |
|---|---|---|
| `dao_proposal` | `PARAMS PROPOSAL_ID PROPOSER_PH EXEC_HASH VOTING_START VOTING_END STATE YES NO ABSTAIN` | `(lineage action args)`. Lineage is `(birth_height)` for the eve spend (which also enforces `VOTING_END - VOTING_START >= MIN_VOTING_BLOCKS` and `1 <= PASS_BPS <= 10000`), otherwise `(parent_parent_id p_state p_yes p_no p_abstain)`. Actions: `1` vote `((lockup_parent amount owner_pk active_votes_hash choice) ...)`, `2` finalize `()` or `(1)` (late), `3` execute `(treasury_inner_ph)`, `4` veto `(guardian_inner_ph)`, `5` expire, `6` reject `(treasury_inner_ph)` |
| `dao_treasury` | `MOD_HASH PARAMS MODULES QUORUM_BPS SUPPLY_LOG`. `MODULES = ((launcher_id . perms) ...)`. `QUORUM_BPS` canonical `0..10000`. `SUPPLY_LOG = ((bucket supply peak) ...)` newest first, or `(genesis_payload_hash)` before bootstrap. | `(1 (proposal_id proposer_ph voting_start voting_end yes no abstain payload now_h))` execute, `(2 (module_id module_inner_ph requests now_h))` module relay, `(3 (payload now_h))` bootstrap, or `(4 (proposal_id proposer_ph voting_start voting_end yes no abstain exec_hash))` reject. `payload = (new_inner_ph supply_ops . conditions)`, with `supply_ops = ((cat_inner_ph amount) ...)`. Module requests: `(1 vault_coin_ph delegated_puzzle_hash)` (both 32 bytes) or `(2 cat_inner_ph amount)`. `conditions` are restricted to a **positive allowlist**: canonical `(REMARK ...)` or canonical 4-element `(SEND_MESSAGE mode body receiver_32b)` with `mode` in `{0x12, 0x17}` (blocking `CREATE_COIN`, `AGG_SIG_*`, `RESERVE_FEE`, `RECEIVE_MESSAGE`, `SOFTFORK`, `0x1a`/`0x13` sends, and non-canonical opcodes in both block and mempool mode). `supply_ops` can't be combined with `new_inner_ph`. Negative `supply_ops` (melts) must target `VAULT_PH` on-chain; positive `supply_ops` must target inner puzzles that can't emit their own `RECEIVE_MESSAGE 0x1a` (`dao_mint_eve`, `dao_member_lockup`, `p2_dao_vault`; red-team C6/C7). |
| `dao_allowance` | `MOD_HASH CONFIG EPOCH_START EPOCH_SPENT`. `CONFIG = (TREASURY_ID COUNCIL_ID PAYOUT_MOD_HASH VAULT_PH EPOCH_SECONDS ALLOWANCES)`, `ALLOWANCES = ((key cap) ...)`, key `()` (XCH), a TAIL hash, or `"nft"` | `(council_inner_ph treasury_inner_ph asset payments new_epoch_start)`. `asset` is `()`, a TAIL hash, or `("nft" launcher_id metadata_hash updater_ph owner transfer_program_hash)` (all hashes 32 bytes; `owner` is `()` or 32 bytes). |
| `dao_registry` | `MOD_HASH CONFIG ROOT SIZE`. `CONFIG = (TREASURY_ID REGISTRAR_ID ISSUER_PK LOCKUP_MOD_HASH MINT_EVE_MOD_HASH MAX_LOCK_BLOCKS)`. Leaf `(value next data)`, `data = (1 pk epoch)` active or `(() votes_hash epoch)` revoked | `(registrar_inner_ph treasury_inner_ph ops)`. Ops: enroll `(1 n pk low_leaf low_idx low_path new_path)`, revoke `(2 n next pk votes_hash epoch idx path)`, reenroll `(3 n new_pk next votes_hash epoch idx path)` (stores and attests `epoch + 1`) |
| `dao_vote_lockup` | `MOD_HASH MAX_LOCK_BLOCKS OWNER_PUBKEY ACTIVE_VOTES` | `(1 (proposal_id proposal_inner_ph choice voting_end prune_height my_amount))` or `(2 (delegated_puzzle delegated_solution))`. Choice: 0 = no, 1 = yes, 2 = abstain. |
| `dao_member_lockup` | same as `dao_vote_lockup` | `(1 ...)` vote, same as above, or `(2 tail_reveal tail_solution)` revoke. There is no exit. |
| `dao_gov_tail` | `TREASURY_ID EVE_PARENT_PH`. `EVE_PARENT_PH = VAULT_PH` for a governance token, `()` for a membership token. | `(treasury_inner_ph vault_parent_id vault_amount)`. `vault_*` are only needed for an eve mint when `EVE_PARENT_PH` is set; otherwise pass `()`. |
| `dao_mint_eve` | `OUTPUTS = ((ph amount memos) ...)` | `(tail_reveal tail_solution)` |
| `p2_dao_vault` | `MOD_HASH TREASURY_ID` | `(1 (treasury_inner_ph delegated_puzzle delegated_solution))`, `(2 (my_puzzle_hash my_amount ((sibling_parent sibling_amount) ...)))`, or `(3 (my_puzzle_hash))` |
| `dao_vault_payout` | `CHANGE_PH PAYMENTS` | `(my_amount)` |
| `dao_escrow` | `MOD_HASH CONFIG SCHEDULE`. `CONFIG = (NONCE TREASURY_ID ARBITER_ID BENEFICIARY_PH REFUND_PH EXPIRY)`, `ARBITER_ID` a launcher ID or `()`. `SCHEDULE = ((unlock_seconds amount needs_approval) ...)` in release order; every `amount > 0` and `0 ≤ unlock < EXPIRY`. | `(my_amount action args)`: `1` release `(approver_id approver_inner_ph mode . lineage)` (`approver_id`/`inner_ph`/`mode` read only for milestone tranches; `lineage = (parent_parent_id my_puzzle_hash)` required when tranche index `k > 0`), `2` cancel `(treasury_inner_ph mode . lineage)` (`lineage` required when `k > 0`), `3` expire `()`. `mode` is `0x12` (receiver = escrow puzzle hash) or `0x17` (receiver = escrow coin ID). |
| `dao_council` | `M MEMBERS_ROOT` | `(delegated_puzzle delegated_solution member_proof)`. Leaf = `sha256(1, tree(member))`. A revealed signer is `(() member_puzzle . member_solution)`. |
| `dao_shrincs_member` | `PUBLIC_KEY` (48-byte SHRINCS key: `pk_seed[16] \|\| sl_root[16] \|\| sf_root[16]`) | `(Delegated_Puzzle my_id signature)` (under `dao_council`, `member_solution` is `(my_id signature)`). Verifies `sha256(Delegated_Puzzle \|\| my_id)` via stateful FXMSS/WOTS+C (`HEIGHT < 255`) or stateless SLH-DSA (`HEIGHT = 255`) and returns `((ASSERT_MY_COIN_ID my_id))`. |

Signed and message tags all use the `chia-dao-v1-` prefix:

| Tag | Carried by | Mode |
|---|---|---|
| `chia-dao-v1-vote`, `chia-dao-v1-exit` | lockup owner signature | AGG_SIG_ME |
| `chia-dao-v1-veto` | guardian → proposal | 0x17 |
| `chia-dao-v1-payout` | council → allowance module, body `tree((asset payments))` | 0x12 |
| `chia-dao-v1-module` | module → treasury, body `tree(requests)` | 0x12 |
| `chia-dao-v1-registry` | registrar → registry, body `tree(semantic_ops)` | 0x12 |
| `chia-dao-v1-attest` | issuer signature over `TREASURY_ID nullifier pubkey epoch` | AGG_SIG_UNSAFE |
| `chia-dao-v1-supply` | treasury → gov-token coin, body `amount` | 0x1a |
| `chia-dao-v1-reject` | treasury → proposal, body `proposal_id` | 0x13 |
| `chia-dao-v1-escrow-release` | arbiter or treasury → escrow, body `sha256(1, tranche_index)` | 0x12 or 0x17 |
| `chia-dao-v1-escrow-cancel` | treasury (passed proposal) → escrow, no body | 0x12 or 0x17 |

## Deployment order

1. **Council, guardian and (for 1p1v) registrar.** Launch `dao_council` singletons with your M and Merkle roots of member puzzles. For 1p1v, also pick the issuer's BLS key. Note the launcher IDs.
2. **Treasury launcher.** Pick the treasury launcher coin now, so `TREASURY_ID`, and therefore `VAULT_PH = curry(p2_dao_vault, MOD_HASH, TREASURY_ID)`, are known ahead of time.
3. **Voting token.** Pick one of these:
   - **Token-weighted:** `GOV_TAIL = dao_gov_tail(TREASURY_ID, VAULT_PH)`, `LOCKUP_MOD_HASH = dao_vote_lockup`.
   - **1p1v:** `GOV_TAIL = dao_gov_tail(TREASURY_ID, ())`, `LOCKUP_MOD_HASH = dao_member_lockup`.
   - **Foreign TAIL** (for example, an existing token): set `QUORUM_BPS = 0`, start with `SUPPLY_LOG = ((0 0 0))`, and rely on the absolute `QUORUM`. (With a foreign TAIL the log can't see supply changes, so a nonzero `QUORUM_BPS` would be meaningless.)
4. **Modules.** Launch `dao_allowance` (with `EPOCH_START = now`, `EPOCH_SPENT = ()`) and/or `dao_registry` (with the empty-tree `ROOT` holding only the sentinel leaf, `SIZE = 1`). Note their launcher IDs, and build `MODULES`: allowance gets perms `1`, registry gets perms `2`.
5. **Genesis payload.** Fund an XCH vault coin with the initial supply. Write the payload: a vault message that makes that coin create the eve `CAT(GOV_TAIL, dao_mint_eve(OUTPUTS))`, plus `supply_ops = ((tree(dao_mint_eve(OUTPUTS)) total))`. `OUTPUTS` are usually the initial vote lockups. A 1p1v DAO can use an empty genesis `(() ())` and enroll through the registry.
6. **Treasury eve.** Spend the treasury launcher to `singleton(TREASURY_ID, dao_treasury(MOD_HASH, PARAMS, MODULES, QUORUM_BPS, (sha256tree(genesis_payload))))` with amount **1**. Anyone can now run action 3 once. It mints exactly the committed supply and starts `SUPPLY_LOG`. Until then, execute and module relays are refused.
7. **Fund the vault.** Send assets to `VAULT_PH`, hinted with `TREASURY_ID`. For CATs, use `CAT(tail, VAULT_PH)`. For NFTs, transfer ownership to `VAULT_PH`.
8. **Proposals.** Launch each proposal as a singleton with amount `PROPOSAL_BOND`. Its eve state must be `STATE = YES = NO = ABSTAIN = ()`, and `VOTING_START` must be at least `birth_height + MIN_REVIEW_BLOCKS`.

**Governance mint.** The payload's vault message makes a bare XCH vault coin create the eve coin `CAT(gov, dao_mint_eve(OUTPUTS))` with amount `total`. That vault coin is the eve's parent, which is what `dao_gov_tail` requires. The payload also carries `supply_ops = ((tree(dao_mint_eve(OUTPUTS)), total))`. The eve spend then creates exactly `OUTPUTS`. **Melt:** the payload's vault message spends `CAT(gov, VAULT_PH)` coins with a negative `extra_delta` and `supply_ops = ((VAULT_PH, -amount))`. The melted mojos go to whoever assembles the bundle, normally as fee.

## Parameter guidance

- `PROPOSAL_BOND` **must be odd.** The singleton amount is odd, and when the proposal melts, `BOND - 1` (even) is paid out. Under singleton v1.1, any odd output after a `-113` melt raises.
- `PASS_BPS` is between 1 and 10000. It applies to `YES / (YES + NO)`. Abstain counts toward quorum only.
- `QUORUM_BPS` is turnout as basis points of the supply snapshot, and `QUORUM` is the absolute floor. The supply includes tokens held by the DAO itself, so allow for them when picking `QUORUM_BPS` (or melt them).
- **Constraint when `QUORUM_BPS ≠ 0`:** `0 <= QUORUM_BPS <= 10000` (enforced on-chain), and the timelock plus the execution window, in blocks, must be less than `MAX_LOCK_BLOCKS` (convert seconds using Chia's `18.75 s` all-block average—`4,608 blocks/day`—because height conditions count all blocks even though transaction blocks average `~52 s`). Then any proposal queued before its finalize deadline can execute while its snapshot is still retained. If the constraint is broken, late executions fail closed (`a_execute_beyond_retention`); they never read a wrong snapshot.
- `MAX_LOCK_BLOCKS` should be at least `MIN_REVIEW_BLOCKS + max expected voting length`. Larger values let fake proposals lock tokens for longer, and make `SUPPLY_LOG` keep more entries.
- `TIMELOCK_SECONDS` is the guardian's review window. `EXECUTION_WINDOW_SECONDS` limits how long a passed proposal stays valid.
- `GUARDIAN_SUNSET` is an absolute timestamp. After it passes, the DAO is fully autonomous unless a proposal installs a new guardian. Set `GUARDIAN_ID = ()` to have no guardian.
- Each `ALLOWANCES` entry's `cap / EPOCH_SECONDS` is the most a compromised council can drain of that asset before the DAO rotates it. The `"nft"` cap counts NFT transfers per epoch.
- Give modules the smallest perms they need. A module with the supply bit can change the quorum denominator; the decoder warns about it.
- **Not enforced on-chain (red-team C11); the deployer and every reviewer of a migration must check:** the registry's `CONFIG MAX_LOCK_BLOCKS` and `LOCKUP_MOD_HASH` equal the treasury's `PARAMS` values; `QUORUM_BPS = 0` with a foreign TAIL; the timelock-plus-window constraint above. (`PROPOSAL_BOND` oddness and `CONFIG` 32/48-byte & positive-bound checks are now enforced on-chain.) A registry mismatch or a broken timelock constraint fails closed (votes refused or refused executes), which can strand a DAO until a migration. A nonzero `QUORUM_BPS` with a foreign TAIL fails **open**: the log never sees the supply, so the relative check is vacuous and only the absolute `QUORUM` protects.
- **Escrows:**
  - Fund each escrow with exactly `sum(SCHEDULE)`. Any other amount can't release and is only refundable at expiry; the decoder flags it as an error.
  - Keep every `unlock < EXPIRY`.
  - Use a fresh `NONCE` per escrow.
  - Set `REFUND_PH = VAULT_PH`.
  - Order the tranches by when you expect to release them, because a pending milestone blocks the tranches after it.
  - In clawback payloads, prefer mode `0x12` to the escrow puzzle hash: it survives releases during the timelock.

## Measured costs

Mempool CLVM cost, including 12,000 per byte, from the test suite. The block limit is 11,000,000,000 and the per-bundle mempool limit is half of that.

| Bundle | Cost |
|---|---|
| Genesis bootstrap (treasury + vault + eve) | 168.4M |
| Launch proposal (launcher spend) | 5.0M |
| Vote batch, 1 / 2 / 3 / 40 lockups | 133.7M / 187.7M / 242.5M / 2,269.5M |
| Marginal cost per extra lockup in a batch | 54.8M (at most 98 lockups per bundle) |
| Finalize | 79.0M |
| Execute (proposal + treasury + vault payout) | 203.5M |
| Reject (treasury + proposal melt) | 175.9M |
| Governance mint (proposal + treasury + vault + eve) | 246.1M |
| Governance melt (proposal + treasury + CAT vault) | 232.3M |
| Council payout, XCH / CAT / NFT | 214.3M / 241.2M / 267.8M |
| Council payout, passkey + sub-DAO members | 267.2M |
| Registry enroll, 3 / 5 members (issuer-attested) | 329.8M / 395.5M |
| Registry revoke / key rotation | 266.9M / 327.6M |
| Treasury module relay with a full `SUPPLY_LOG` (98 entries) | 92.2M |
| Guardian veto | 108.0M |
| Vault absorb (3 coins) | 52.5M |
| Escrow time release, XCH / CAT (escrow coin only) | 37.9M / 65.6M |
| Escrow milestone release (council arbiter + escrow) | 72.8M |
| Escrow NFT release (council arbiter + NFT) | 122.3M |
| Escrow clawback (proposal + treasury + escrow) | 213.7M |
| Escrow expiry refund (escrow coin only) | 36.0M |

## Resolved roadmap items

| Former limitation | Resolution | Evidence (tests) |
|---|---|---|
| Absolute quorum only | `QUORUM_BPS` relative quorum against an exact on-chain supply (`dao_gov_tail` + treasury supply messages) | `c_relative_quorum_ok`, `a_relative_quorum`, `t_gov_mint`, `t_gov_melt`, `a_mint_*`, `a_raw_supply_message*`, `a_supply_with_upgrade` |
| Quorum read at execute time (a mid-flight mint moved the bar) | Supply **snapshot** at `s_eff` from a pruned `SUPPLY_LOG`, plus a finalize deadline so stale proposals can't outlive their snapshot | `t_snapshot_midflight_mint`, `a_supply_slack`, `a_execute_beyond_retention`, `a_stale_finalize`, `t_late_finalize_refund`, `a_early_late_finalize`, `f_supply_log` |
| Genesis supply only asserted by the deployer | One-time precommitted bootstrap payload; the TAIL has no genesis path | `t_bootstrap`, `a_bootstrap_twice`, `a_bootstrap_wrong_payload`, `a_before_genesis` |
| 1p1v needed a fully trusted registrar, no relative quorum | `dao_registry`: indexed-Merkle-tree nullifiers + issuer attestation; membership supply tracked, so relative quorum works | `t_registry_enroll_vote`, `a_1p1v_relative_quorum`, `a_registry_duplicate`, `a_registry_forged_proof`, `a_registry_no_issuer`, `a_registry_no_registrar`, `a_registry_inflate`, `f_registry_imt` |
| A member could delay revocation by voting | Immediate revoke; `ACTIVE_VOTES` carried into re-enrollment so a rotated key can't re-vote | `t_registry_revoke_immediate`, `a_registry_reenroll_doublevote`, `a_registry_revoke_stale_votes`, `t_registry_rekey`, `a_membership_revoke_unauthorized` |
| Council caps were fungible-only and hard-wired into the treasury | Generic permissioned modules; `dao_allowance` caps XCH, CATs and NFT1 transfers | `t_council_nft`, `a_council_nft_cap`, `a_council_nft_on_xch_coin`, `a_council_nft_bad_transfer`, `t_council_cat`, `a_council_cat_cap`, `a_council_asset_swap`, `a_module_unlisted`, `a_module_perm_vault`, `a_module_perm_supply`, `t_module_rotation` |
| Proposal-coin contention | Vote rebasing without re-signing; batch capacity measured at 98 lockups per bundle | `t_aggregator_rebase`, `t_large_batch` |
| Passkey / singleton members untested | A council of a WebAuthn passkey + a sub-DAO singleton pays out; an impostor sub-DAO is rejected | `t_council_passkey_subdao`, `a_council_fake_subdao` |
| Quantum-vulnerable elliptic-curve council / guardian / registrar keys | `dao_shrincs_member` + `include/shrincs.clib` (Chialisp 26) & `shrincs_lib.rue` (Rue `0.13.1`): CHIP-0043 post-quantum SHRINCS member supporting both stateful FXMSS/WOTS+C (`548..4,619 B`) and stateless SLH-DSA (`5,777 B`) under one 48-byte key | `t_council_shrincs_post_quantum`, `t_shrincs_reference_vectors`, `a_council_shrincs_tamper`, `cov_shrincs_member_edges` |
| No payload decoder | [tools/decode_payload.py](tools/decode_payload.py) checks `EXEC_HASH` and decodes upgrades (including `MODULES` and their perms), supply ops, mint recipients, vault payouts, DataLayer stores and DIDs. It flags forbidden or unknown conditions and supply-capable modules. | `t_decoder` |
| Grants were all-or-nothing payouts: no vesting, milestones or clawback | `dao_escrow`: time and milestone tranches for XCH, CATs and NFTs; treasury-only clawback; 1-step parent check for `k > 0`; expiry refund; decoder support | `t_escrow_*` (8), `a_escrow_*` (13), `t_decoder_escrow` |

## Internal red-team review

An adversarial review of every v1 puzzle found no critical issues. Each actionable finding is fixed and pinned by a test that checks the exact rejection reason:

| # | Finding | Severity | Fix | Evidence |
|---|---|---|---|---|
| C1 | Unbounded `SUPPLY_LOG` growth under frequent mints/melts could push treasury spends past the cost limit and brick the treasury | High (conditional) | Bucketed log, ≤ ~100 entries for any `MAX_LOCK_BLOCKS`; ordering never refuses | `t_log_bounded` (98 entries under a change every block; full-log spend 92M), `f_supply_log` |
| C2 | A kept issuer attestation could be replayed to reinstate a revoked key | Low–medium | Leaf epoch, signed by the issuer, +1 on every re-enroll | `a_registry_attest_replay`, `f_registry_imt` |
| C3 | Back-dating an epoch roll after an idle period gave two caps minutes apart | Medium–low | Roll must be spent within 600 s of the claimed epoch start | `a_epoch_backdate_double` |
| C4 | A back-dated `now_h` could slip a melt in before `s_eff` and lower the snapshot | Low | Conservative peak/window snapshot that never under-counts | `a_snapshot_backdated_melt`, `f_supply_log` |
| C5 | A proposal clearing the absolute floor but not relative quorum got its bond back (free spam) | Low | Treasury action 4 / proposal action 6: reject, bond forfeited to the vault | `t_reject_relative_quorum`, `a_reject_quorum_met`, `a_reject_forged` |
| C6 | A governance `supply_op` can melt a member coin without the registry; the leaf stays active with no coin, so that identity can never be revoked or re-enrolled | Low | Fixed for melts: negative `supply_ops` must target `VAULT_PH` on-chain; decoder flags non-vault melts as `ERROR`. Positive mints still require a passed vote and are visible in the decoder | `a_gov_melt_non_vault`, `t_decoder` |
| C7 | With `EVE_PARENT_PH = ()`, or a `supply_op` aimed at a free-form inner puzzle, a holder could fake an eve or consume the supply message without the TAIL, so the log over-counts (fail-safe direction) | Info | Negative `supply_ops` restricted to `VAULT_PH` on-chain; positive `supply_ops` documented and checked by decoder (`dao_mint_eve` / `dao_member_lockup` / `p2_dao_vault`); set `EVE_PARENT_PH` for any transferable token | `a_gov_melt_non_vault`, `t_decoder` |
| C8 | One pubkey bound to two identities would share a lockup | Info | Documented issuer duty | — |
| C9 | A member can stall a pending revoke by re-voting on cheap fake proposals (changing its coin's puzzle hash) | Info | By design: the registrar approves only the semantic op `(2 nullifier)`, so anyone can rebuild the revoke against the member's new coin without re-approval, and a revoke already in the mempool wins replace-by-fee. Only a farmer can censor it | — |
| C10 | README out of date | Info | Rewritten | — |
| C11 | Some parameter rules aren't enforced on-chain | Info | Proposal eve now enforces `MIN_VOTING_BLOCKS` and `1 <= PASS_BPS <= 10000` (`a_short_voting_window`); remaining deployer rules documented under parameter guidance | `a_short_voting_window` |
| S1 | A freshly funded suffix-amount decoy coin at the escrow puzzle hash could intercept a mode `0x12` clawback or milestone release after tranche 0 | Low–medium | `dao_escrow` requires a 1-step parent `coinid` check (`parent_amount = my_amount + prev_tranche_amount` at the same puzzle hash) on every release/cancel with `k > 0`, and makes `args` destructuring lazy on time releases | `a_escrow_cancel_suffix_decoy`, `t_escrow_clawback` |
| S2 | A passed payload could emit a raw `SEND_MESSAGE` in mode `0x13` (`MSG_REJECT_MODE`) to forge a relative-quorum rejection | Low | `dao_treasury` `filter_payload` rejects both `0x1a` and `0x13` | `a_payload_forged_reject_mode`, `t_decoder` |
| S3 | A migration payload with a non-32-byte `new_inner_ph` could brick the treasury singleton on upgrade; an even `PROPOSAL_BOND` could strand a proposal | Low–medium | `dao_treasury` validates `new_inner_ph` is `()` or 32 bytes (`decode_payload.py` flags errors); `dao_proposal` eve enforces odd `PROPOSAL_BOND > 0` | `a_treasury_bad_new_inner_ph`, `a_proposal_bad_args_and_even_bond`, `t_decoder` |
| S4 | Non-canonical CLVM integer atoms (`0x0080`, padded heights/epochs) in curried state or vote solutions could diverge from `curry_hashes` / `sha256` messages | Low | Canonical integer guards (`(= (+ 0 x) x)`) enforced on heights, epochs, timestamps, `voting_end`, and `prune_height` across lockups, proposals, treasury, allowance, registry, and escrow | `a_lockup_noncanonical_voting_end` |
| S5 | Lax action `args` parsing (`finalize` non-`(1)` truthy atoms, trailing `args` items on `execute`/`veto`/`expire`/`reject` and escrow `expire`) | Low | Strict `one_hash`, `parse_late`, and empty-`args` guards enforced across `dao_proposal`, `dao_treasury`, and `dao_escrow` | `a_proposal_bad_args_and_even_bond` |
| S6 | Misconfigured `CONFIG` field lengths or non-positive `EPOCH_SECONDS` / `MAX_LOCK_BLOCKS` / `EXPIRY` were not rejected on-chain | Informational | `dao_registry`, `dao_allowance`, and `dao_escrow` validate 32/48-byte `CONFIG` fields and positive bounds on every spend; `dao_gov_tail` validates 32-byte `EVE_PARENT_PH` when set; `dao_treasury` validates 32-byte `REQ_VAULT` hashes | `a_registry_and_allowance_misconfigured`, `cov_treasury_edges`, `cov_small_puzzle_edges` |
| S7 | Negative-denylist `filter_payload` permitted execution-gating conditions (`AGG_SIG_ME`, `RESERVE_FEE`, `RECEIVE_MESSAGE`, `SOFTFORK`) and relied on `MEMPOOL_MODE` (`NO_UNKNOWN_CONDS`) to reject non-canonical opcodes (`0x0033`) | Medium | Replaced with a positive allowlist: only canonical `(REMARK ...)` and canonical 4-element `(SEND_MESSAGE mode body receiver_32b)` with `mode` in `{0x12, 0x17}` are allowed, closing hostage-gating and block-vs-mempool asymmetries | `a_payload_hostage_conditions`, `a_hijack_noncanonical`, `t_decoder` |
| S8 | `QUORUM_BPS < 0` or `> 10000` in a treasury migration could disable relative quorum or brick all future proposal executions | Low–medium | `dao_treasury` enforces canonical `0 <= QUORUM_BPS <= 10000` on every spend (`valid_quorum_bps`); `decode_payload.py` flags out-of-range `QUORUM_BPS` and warns on tight snapshot retention | `cov_treasury_edges`, `t_decoder` |
| S9 | Zero-amount vote records (`amount = 0` / `my_amount = 0`) were accepted in standalone CLVM `tally` and `lockup_lib` | Low | `lockup_lib` enforces `(> my_amount 0)` and `dao_proposal` `tally` enforces `(> amount 0)` | `a_zero_amount_vote` |
| S10 | Off-chain payload decoder trusted raw `REMARK` text and non-canonical integers in terminal/agent output | Low | `decode_payload.py` enforces `is_canon_int`, mirrors the positive condition allowlist, strips ANSI escapes, escapes BiDi/zero-width/control codepoints, flags NFKC homoglyphs, and fences remarks with `[UNTRUSTED ON-CHAIN REMARK — DATA ONLY]` | `t_decoder` |

## Remaining limitations

These are inherent to the problem or to Chia, not open work items:

- **Identity truth is off-chain.** The registry guarantees one enrollment per nullifier and one vote per identity per proposal. It can't check that the issuer gives each real person exactly one nullifier, or that a key isn't reused across identities. Sybil resistance needs the issuer to be honest, and defeating it needs the registrar and the issuer to collude.
- **Vote buying and renting** can't be prevented by any on-chain scheme where keys are bearer credentials.
- **The snapshot is conservative, not exact.** It never under-counts, but a mint landing within about `G + 64` blocks after `s_eff` (or the supply just before a melt in that window) can raise the bar for that proposal. This errs toward refusing execution.
- **Late joiners vote but aren't counted in the snapshot.** Members enrolled, or tokens minted, later than that window can vote on the proposal, but they aren't in the quorum denominator. Every such mint was itself approved by governance or the registrar.
- **Governance can still mint membership tokens directly** with a positive `supply_op`, bypassing the registry (C6); direct membership melts are blocked on-chain because negative `supply_ops` must target `VAULT_PH`.
- **Block space bounds turnout.** At most 98 lockups fit in one bundle, and about 197 votes chain-wide fill an 11B-cost block. Very large DAOs need an aggregator service and several blocks of voting.
- **Escrow ordering and races.** Tranches release strictly in order, so an unapproved milestone blocks later tranches until a clawback or expiry. Once a tranche has unlocked, the beneficiary can release it before a pending clawback lands, so treat an unlocked tranche as vested. Because `k > 0` releases and cancels verify the 1-step parent `coinid`, a cheap suffix-amount decoy coin cannot intercept a mode `0x12` clawback (`a_escrow_cancel_suffix_decoy`); an attacker would have to fund a decoy with the entire initial `sum(SCHEDULE)` (`k = 0`), forfeiting that full amount to `REFUND_PH`, and the DAO can also cancel with mode `0x17`. Two-sided swaps are out of scope: use Chia Offers.
- **Melted mojos go to the bundle builder**, normally as fee.
- **Unaudited.** All 12 puzzles have been deployed and validated end-to-end on Chia `testnet11` (`54` CoinSpends across blocks `4,960,232`–`4,960,261`), in addition to the `chia_rs` consensus simulator suite. An independent third-party audit is still required before mainnet deployment.

## Build and test

```bash
cd puzzles/opus
python3 -m venv .venv && .venv/bin/python -m pip install chialisp==0.7.0 chia_rs==0.50.0 clvm chia-puzzles-py cryptography
.venv/bin/python tools/self_check.py                # fast toolchain + 26/26 mod_hash + layer-hash check
.venv/bin/python build.py                          # compile -> *.clsp.hex + mod_hashes.json (3 compiles each, must match)
.venv/bin/python build.py --runs 4 --verify        # release check: identical compiles per puzzle, hashes == mod_hashes.json
cd tests && ../.venv/bin/python test_opus_dao.py   # 132 consensus-validated scenarios + 8 branch-coverage edge tests
DAO_SUITE=rue ../.venv/bin/python test_opus_dao.py # run all 140 suites against the companion Rue 0.13.1 puzzles
../.venv/bin/python test_opus_dao.py registry      # optional: only tests whose name contains "registry"
cd .. && .venv/bin/python tools/decode_payload.py --help   # payload decoder CLI
.venv/bin/python tools/clsp_coverage.py --fail-under 100  # Chialisp branch coverage of the whole 13-puzzle suite
.venv/bin/python tools/benchmark_opus_vs_rue.py    # 31-scenario CLVM cost & exact-condition benchmark (Chialisp 26 vs Rue 0.13.1)
.venv/bin/python tools/build_llms_full.py          # regenerate puzzles/llms-full.txt context bundle
```

**Branch coverage.** Chialisp has no standard coverage tool, so `tools/clsp_coverage.py` measures it directly on the deployed bytecode. It records every (puzzle, solution) the suite runs, including rejected spends, and replays them in an instrumented CLVM interpreter. It credits both arms of every compiled `i` (if) node in the 13 committed puzzles (`*.clsp.hex`, whose hashes are checked against `mod_hashes.json`), and maps each node back to its source `if` with the compiler's symbol table. Each replay is cross-checked against `chia_rs`; a run whose result differs is not credited, and the tool exits 2. Current result: **412/412 branch arms (100%)**. The `cov_*` tests drive the defensive raises and data shapes the scenarios never reach, and each pins its exact raise message or output conditions. This is branch coverage, not MC/DC: `all` / `any` are CLVM operators, so the individual conjuncts of one condition are not tracked separately.

**Reproducible mod hashes.** Every puzzle targets `*standard-cl-26*` under `chialisp 0.7.0` (`Chia-Network/chialisp`), which introduces deterministic AST source-path ordering in CSE (`cse.rs`) and removes 64-bit path truncation on CLVM environment paths (`codegen.rs`). Helpers also destructure `CONFIG` / `PARAMS` / payloads via declared shapes or in their parameter lists instead of repeating accessor chains, so all 12 core governance puzzles preserve their exact historical `mod_hash`es across `*standard-cl-24*` and `*standard-cl-26*`. `build.py` compiles every puzzle multiple times and refuses to write hashes if any two compiles differ.

## Companion Rue `0.13.1` suite & acknowledgments

`tools/benchmark_opus_vs_rue.py` benchmarks all 13 Chialisp 26 puzzles (`puzzles/opus/`, **`31,764 B`** total compiled bytecode, **`40,968,691`** mean mempool cost) head-to-head against the companion statically typed [Rue `v0.13.1` suite](../rue/) (`puzzles/rue/`, **`25,554 B`** total compiled bytecode, **`34,581,635`** mean mempool cost) across 31 representative `chia_rs` spend scenarios and 140 consensus suites, verifying 100% byte-for-byte identical CLVM condition sets (**`-19.55%` suite size reduction**, **`-15.59%` mean mempool cost reduction**; see [`reports/dao-benchmark-report.md`](../../reports/dao-benchmark-report.md)).

| # | Puzzle Module | Layer | Opus Size (B) | Rue `0.13.1` Size (B) | Size Delta | Representative Spend Mempool Cost (Opus → Rue) | Mempool Delta |
| :---: | :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| 1 | [dao_treasury](dao_treasury.clsp) | Singleton Inner | `6,156 B` | `4,861 B` | **`-21.04%`** | `81,183,683` → `65,637,744` (Gov Execute) | **`-19.15%`** |
| 2 | [dao_proposal](dao_proposal.clsp) | Singleton Inner | `4,701 B` | `3,755 B` | **`-20.12%`** | `66,413,610` → `55,062,743` (3-Vote Tally) | **`-17.09%`** |
| 3 | [dao_vote_lockup](dao_vote_lockup.clsp) | CAT2 Inner | `1,703 B` | `1,457 B` | **`-14.45%`** | `23,956,038` → `21,003,892` (Cast Vote) | **`-12.32%`** |
| 4 | [dao_member_lockup](dao_member_lockup.clsp) | CAT2 Inner | `1,535 B` | `1,314 B` | **`-14.40%`** | `20,991,923` → `18,340,899` (1p1v Ballot) | **`-12.63%`** |
| 5 | [dao_council](dao_council.clsp) | Singleton Inner | `633 B` | `519 B` | **`-18.01%`** | `9,372,766` → `8,001,389` (2-of-2 Multisig) | **`-14.63%`** |
| 6 | [p2_dao_vault](p2_dao_vault.clsp) | Custody / Inner | `1,210 B` | `1,021 B` | **`-15.62%`** | `16,637,345` → `14,369,092` (Mode `0x12`) | **`-13.63%`** |
| 7 | [dao_vault_payout](dao_vault_payout.clsp) | Delegated Puzzle | `417 B` | `288 B` | **`-30.94%`** | `6,658,088` → `5,107,488` (Payout + Change) | **`-23.29%`** |
| 8 | [dao_gov_tail](dao_gov_tail.clsp) | CAT2 TAIL | `750 B` | `568 B` | **`-24.27%`** | `11,582,864` → `9,399,096` (Mode `0x1a` Mint) | **`-18.85%`** |
| 9 | [dao_mint_eve](dao_mint_eve.clsp) | CAT2 Inner | `273 B` | `192 B` | **`-29.67%`** | `4,240,753` → `3,267,980` (Single Mint) | **`-22.94%`** |
| 10 | [dao_allowance](dao_allowance.clsp) | Singleton Inner | `3,091 B` | `2,461 B` | **`-20.38%`** | `41,970,594` → `34,405,567` (Epoch Payout) | **`-18.02%`** |
| 11 | [dao_registry](dao_registry.clsp) | Singleton Inner | `3,899 B` | `3,237 B` | **`-16.98%`** | `79,388,431` → `71,417,739` (Depth-32 IMT) | **`-10.04%`** |
| 12 | [dao_escrow](dao_escrow.clsp) | Custody / Inner | `2,550 B` | `2,020 B` | **`-20.78%`** | `33,704,134` → `27,335,915` (Tranche Release) | **`-18.89%`** |
| 13 | [dao_shrincs_member](dao_shrincs_member.clsp) | CHIP-0043 Member | `4,846 B` | `3,861 B` | **`-20.33%`** | `70,728,296` → `58,242,732` (PQ Stateful) | **`-17.65%`** |

- **Bram Cohen** — Creator of Chia, CLVM, and Chialisp, author of the compile-time shape, raw tree-packing (`pack`), inline argument-identity (`li`), and `curry_hashes` idioms in [`Chia-Network/chia-gaming`](https://github.com/Chia-Network/chia-gaming/blob/main/clsp/std/shapes.md) (`shapes.clinc`, `pack.clinc`, `li.clinc`, `curry.clinc`) adapted in `include/{shapes,pack,dao_shapes,dao_lib}.clib`, and author of [`bramcohen/chialisp-shrincs`](https://github.com/bramcohen/chialisp-shrincs) (`verify.clsp`, Apache-2.0) ported into `include/shrincs.clib` and `dao_shrincs_member.clsp`.
- **Rigidity (Brandon Haggstrom)** — Creator of the statically typed **[Rue](https://rue-lang.com)** programming language ([`xch-dev/rue`](https://github.com/xch-dev/rue)) and `rue-cli` HIR/LIR optimizing CLVM compiler powering `puzzles/rue/`, as well as foundational puzzle, simulator, and agent-readiness tooling across `chia_rs` and [`Chia-Network/chia-for-agents`](https://github.com/Chia-Network/chia-for-agents).
