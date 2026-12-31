# Chia DAO Standard (`chia-dao-v1`) — Blue `v0.7.0` Verified Puzzle Suite

Statically typed, capability-checked (`needs` / `fails`), Z3-verified (`verify` + E-Graph Translation Validation), and e-graph superoptimized **Blue `v0.7.0`** (`[Bl]ood + R[ue]`) implementation of all **13 core `chia-dao-v1` puzzles** (**`24,161 B`** total — `13/13` smaller than both Rue `0.13.1` `25,554 B` `-5.45%` and Opus Chialisp 26 `31,764 B` `-23.94%`) plus the **2 `DAETHER-CDN-v1.0` (`aether_*`) companion puzzles** (`15/15` modules total, **`28,466 B`** vs Rue `29,797 B` `-4.47%` and Opus `37,463 B` `-24.02%`).

## Highlights

- **100% Consensus & Adversarial Security Parity (`140 / 140 PASS`):** Passes every single `chia_rs` `MEMPOOL_MODE` consensus lifecycle, adversarial attack, depth-32 Indexed Merkle Tree property fuzzer, `SUPPLY_LOG` fuzzer, post-quantum SHRINCS (`FXMSS/WOTS+C` + `SLH-DSA`) vector suite, and off-chain payload decoder test in `DAO_SUITE=blue test_opus_dao.py`, plus `test_aether_slots.py`.
- **Zero `unchecked_cast` Across All 18 `.blue` Source Files:** Flow-sensitive union narrowing and Z3 SMT `verify` proof obligations eliminate unsafe type coercions while declaring explicit Blood-style `needs { ... }` consensus condition capabilities and `fails { ... }` failure contracts on every puzzle entrypoint.
- **Smaller 13-Core `chia-dao-v1` Bytecode & Lower Mempool Cost than Both Opus Chialisp 26 and Rue `0.13.1`:**
  - Total 13-core `chia-dao-v1` compiled CLVM bytecode: **`24,161 B`** (`13/13` wins) vs. **`25,554 B`** (`Rue 0.13.1`, **`-5.45%`**) and **`31,764 B`** (`Opus Chialisp 26`, **`-23.94%`**).
  - Powered by **Unified 76-Byte `Q_CURRY`**, **Small-Preimage `sha256` Digest Compression**, **Zero-Allocation `(CODE . POOL)` Pair-Slot Threading**, **Kraft Depth-6 Huffman Environment Trees**, and **Two-Sorted E-Graph Saturation**.

## Directory Layout

- `puzzles/` — 15 `.blue` puzzle modules + 3 shared libraries (`dao_lib.blue`, `lockup_lib.blue`, `shrincs_lib.blue`).
- `dist/` — Reproducible compiled `*.clsp.hex`, Rust `chia-wallet-sdk` `*.driver.rs`, TypeScript `*.driver.ts`, and `*.abi.json` artifacts.
- `mod_hashes.json` — Canonical `sha256tree` module hashes for all 15 compiled puzzles.
- `build.py` — Deterministic compiler harness (`blue build`).
- `testnet11_live_runner.py` — Live Chia `testnet11` 4-bundle (`54-CoinSpend`, `13/13`-puzzle including post-quantum `dao_shrincs_member`) execution & verification harness.
- `BENCHMARK_3WAY.md` / `benchmark_3way.json` — Full 3-way head-to-head benchmark against Opus Chialisp 26 and Rue `0.13.1`.

## Reproducing & Testing

```bash
# 1. Recompile all 15 puzzles and verify deterministic mod_hashes.json
../../.venv/bin/python build.py

# 2. Verify 45/45 compiled artifacts across Opus, Rue, and Blue
../../.venv/bin/python ../opus/tools/self_check.py

# 3. Run all 140 chia_rs MEMPOOL_MODE consensus, attack, fuzz & SHRINCS tests
(cd ../opus/tests && DAO_SUITE=blue ../../../../.venv/bin/python test_opus_dao.py)
(cd ../opus/tests && DAO_SUITE=blue ../../../../.venv/bin/python test_aether_slots.py)

# 4. Precheck or execute live on Chia testnet11
../../.venv/bin/python testnet11_live_runner.py --step precheck
```
