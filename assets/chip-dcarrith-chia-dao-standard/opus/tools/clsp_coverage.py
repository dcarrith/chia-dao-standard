#!/usr/bin/env python3
"""Branch coverage for the opus Chialisp puzzles.

Chialisp has no coverage tool, but CLVM is small enough to instrument directly:

  1. SOURCE MAP. Each puzzle is recompiled with clvm_tools_rs `run --extra-syms`, which emits
     a table {sha256tree(subexpression): "file(line):col"}. The tool checks that every
     located hash is a subtree of the COMMITTED .clsp.hex, so the map describes the bytes
     that are actually deployed (the mod hashes in mod_hashes.json), not a rebuild.
  2. BRANCHES. Every `if`/`assert`/`and`/`or` compiles to the CLVM `i` operator. Each `i`
     node in each committed puzzle is a branch point with two outcomes. Inlined helpers and
     library functions get one branch point per compiled copy, so coverage is counted per
     deployed puzzle, never per "the source line ran somewhere".
  3. RECORD. tests/opus_dao_sim.TRACE_HOOKS captures every (puzzle, solution) the suite
     runs: all spends offered to the simulator (including the ones consensus rejects) and
     direct puzzle runs.
  4. REPLAY. Each unique spend is re-run in the reference Python `clvm` interpreter with a
     pre-eval hook. Code is identified by object identity: the committed puzzle subtrees
     are located inside the puzzle reveal / solution by tree hash, and every node in them
     is mapped to (puzzle, node index). The `i` operator is wrapped to record which arm
     was selected. Opcodes missing from Python clvm 0.9 (coinid, secp256k1/r1_verify) are
     implemented here.
  5. CROSS-CHECK. Every replay is compared with chia_rs `run_rust` (same result tree hash,
     or the same raised value). Any divergence is reported and fails the run, so coverage
     can never be credited along a path consensus did not take.

Usage (from puzzles/opus):
    .venv/bin/python tools/clsp_coverage.py                    run all tests, report
    .venv/bin/python tools/clsp_coverage.py escrow registry    only tests matching these substrings
    .venv/bin/python tools/clsp_coverage.py --fail-under 100   CI gate (exit 1 below threshold)
    .venv/bin/python tools/clsp_coverage.py --json out.json    machine-readable report
    .venv/bin/python tools/clsp_coverage.py --show-covered     also list covered branch points
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import multiprocessing as mp
import os
import pathlib
import re
import sys
import tempfile
import time
from collections import defaultdict
from dataclasses import dataclass, field

HERE = pathlib.Path(__file__).resolve().parent.parent
TESTS = HERE / "tests"
INCLUDE = HERE / "include"

PUZZLES = [
    "dao_treasury", "dao_proposal", "dao_vote_lockup", "dao_council", "p2_dao_vault",
    "dao_vault_payout", "dao_gov_tail", "dao_mint_eve", "dao_member_lockup", "dao_allowance",
    "dao_registry", "dao_escrow", "dao_shrincs_member",
]

LOC_RE = re.compile(r"^(.*?)\((\d+)\):(\d+)")


# ============================================================================ source map


def _sha(*parts: bytes) -> bytes:
    return hashlib.sha256(b"".join(parts)).digest()


def dfs_pairs(root):
    """Pre-order walk over the PAIR nodes of a tree (iterative; programs nest deeply).
    The static index and the runtime index both use this order, so node i is the same node."""
    stack = [root]
    while stack:
        n = stack.pop()
        p = n.pair
        if p is not None:
            yield n
            stack.append(p[1])
            stack.append(p[0])


def tree_hashes(root) -> dict[int, bytes]:
    """{id(pair tuple): sha256tree} for every pair node under ROOT (iterative, memoized)."""
    memo: dict[int, bytes] = {}
    atoms: dict[bytes, bytes] = {}

    def h(n) -> bytes:
        p = n.pair
        if p is not None:
            return memo[id(p)]
        a = n.atom
        v = atoms.get(a)
        if v is None:
            v = atoms[a] = _sha(b"\1", a)
        return v

    stack = [(root, False)]
    while stack:
        n, done = stack.pop()
        p = n.pair
        if p is None or (not done and id(p) in memo):
            continue
        if done:
            memo[id(p)] = _sha(b"\2", h(p[0]), h(p[1]))
        else:
            stack.append((n, True))
            stack.append((p[1], False))
            stack.append((p[0], False))
    return memo


@dataclass
class Branch:
    puzzle: str
    idx: int               # pre-order pair index inside the committed puzzle
    file: str
    line: int
    col: int
    func: str              # enclosing defun / let-binding (from the symbol table)
    true_label: str        # what the arm does, e.g. 'raise "treasury: bad quorum"'
    false_label: str
    hits: set = field(default_factory=set)   # subset of {True, False}
    abs_file: str = ""
    form_start: int = -1
    via: str = ""          # call site line:col in the puzzle, for branches inlined from include/
    code: str = ""         # disassembly of (i cond then else), shown when the source line is unknown


_OPNAMES = {1: "q", 2: "a", 3: "i", 4: "c", 5: "f", 6: "r", 7: "l", 8: "x", 9: "=", 10: ">s", 11: "sha256",
            12: "substr", 13: "strlen", 14: "concat", 16: "+", 17: "-", 18: "*", 19: "/", 20: "divmod",
            21: ">", 22: "ash", 23: "lsh", 24: "logand", 25: "logior", 26: "logxor", 27: "lognot",
            32: "not", 33: "any", 34: "all", 48: "coinid"}


def disasm(node, budget: int = 60) -> str:
    """Compact disassembly (operators named, env paths as @N), truncated after BUDGET atoms."""
    out: list[str] = []
    left = [budget]

    def atom(a: bytes, op_pos: bool) -> str:
        v = int.from_bytes(a, "big") if a else 0
        if op_pos and v in _OPNAMES:
            return _OPNAMES[v]
        if not a:
            return "()"
        return f"@{v}" if len(a) <= 2 else _atom_text(a)[:18]

    def walk(n, op_pos=False):
        if left[0] <= 0:
            out.append("…")
            return
        if n.pair is None:
            left[0] -= 1
            out.append(atom(n.atom, op_pos))
            return
        head, rest = n.pair
        if head.pair is None and head.atom == b"\x01":       # (q . X): X verbatim
            out.append("(q . ")
            out.append(repr_data(rest))
            out.append(")")
            return
        out.append("(")
        walk(head, True)
        while rest.pair is not None:
            out.append(" ")
            walk(rest.pair[0])
            rest = rest.pair[1]
        out.append(")")

    def repr_data(n):
        if n.pair is None:
            return "()" if not n.atom else _atom_text(n.atom)[:18]
        return "<code>"

    walk(node)
    return "".join(out)


def _atom_text(a: bytes) -> str:
    try:
        s = a.decode("utf-8")
        if s and all(32 <= ord(c) < 127 for c in s):
            return s
    except UnicodeDecodeError:
        pass
    return "0x" + a.hex()


def _arm_label(arm) -> str:
    """Describe an `i` arm: quoted code (q . X); flag arms that raise."""
    node = arm
    p = node.pair
    if p is not None and p[0].pair is None and p[0].atom == b"\x01":   # (q . X)
        node = p[1]
    p = node.pair
    if p is not None and p[0].pair is None and p[0].atom == b"\x08":   # (x ...)
        msg = p[1]
        while msg.pair is not None:
            msg = msg.pair[0]
            if msg.pair is not None and msg.pair[0].pair is None and msg.pair[0].atom == b"\x01":
                msg = msg.pair[1]
        return f'raise "{_atom_text(msg.atom)}"' if msg.atom else "raise"
    return ""


def _parse_loc(s: str):
    m = LOC_RE.match(s)
    if not m:
        return None
    return m.group(1), int(m.group(2)), int(m.group(3))


_IF_CACHE: dict[str, dict] = {}


def if_forms(path: str) -> dict:
    """Scan a Chialisp file (comment- and string-aware) and return
    {"starts": line start offsets, "forms": [{start, line, col, spans: [cond, then, else]}]}
    for every `(if C A B)` form, spans being [start, end) character offsets."""
    if path in _IF_CACHE:
        return _IF_CACHE[path]
    try:
        t = pathlib.Path(path).read_text()
    except OSError:
        t = ""
    starts, acc = [], 0
    for l in t.split("\n"):
        starts.append(acc)
        acc += len(l) + 1
    forms = []
    stack: list[dict] = []          # open lists: {start, items: [(start, end, text)]}
    i, n = 0, len(t)
    while i < n:
        ch = t[i]
        if ch == ";":
            j = t.find("\n", i)
            i = n if j < 0 else j
            continue
        if ch.isspace():
            i += 1
            continue
        if ch == "(":
            stack.append({"start": i, "items": []})
            i += 1
            continue
        if ch == ")":
            if stack:
                lst = stack.pop()
                end = i + 1
                items = lst["items"]
                if len(items) == 4 and items[0][2] == "if":
                    s = lst["start"]
                    line = t.count("\n", 0, s) + 1
                    forms.append({"start": s, "line": line, "col": s - starts[line - 1] + 1,
                                  "spans": [(it[0], it[1]) for it in items[1:]]})
                if stack:
                    stack[-1]["items"].append((lst["start"], end, None))
            i += 1
            continue
        j = i
        if ch == '"':
            j = i + 1
            while j < n and t[j] != '"':
                j += 2 if t[j] == "\\" else 1
            j += 1
        else:
            while j < n and not t[j].isspace() and t[j] not in '();"':
                j += 1
        if stack:
            stack[-1]["items"].append((i, j, t[i:j]))
        i = max(j, i + 1)
    _IF_CACHE[path] = {"starts": starts, "forms": forms}
    return _IF_CACHE[path]


def build_source_map(puzzles=PUZZLES, suite: str = "opus"):
    """-> (static, branches)
    static[mod_hash] = (name, n_pairs, {idx: branch_key}); branches[(name, idx)] = Branch."""
    import chialisp as clvm_tools_rs
    from clvm import SExp
    from clvm.serialize import sexp_from_stream

    rue_dir = HERE.parent / "rue"
    committed_path = (rue_dir / "mod_hashes.json") if suite == "rue" else (HERE / "mod_hashes.json")
    committed = json.loads(committed_path.read_text())
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="clsp_cov_"))
    static, branches = {}, {}
    for name in puzzles:
        hex_path = (rue_dir / "dist" / f"{name}.clsp.hex") if suite == "rue" else (HERE / f"{name}.clsp.hex")
        prog = sexp_from_stream(io.BytesIO(bytes.fromhex(hex_path.read_text().strip())), SExp.to)
        hashes = tree_hashes(prog)
        mod_hash = hashes[id(prog.pair)]
        if mod_hash.hex() != committed.get(name):
            raise SystemExit(f"{name}.clsp.hex does not match mod_hashes.json; run build.py first")
        if suite == "rue":
            nodes = list(dfs_pairs(prog))
            bmap = {}
            for i in reversed(range(len(nodes))):
                n = nodes[i]
                op, rest = n.pair
                if op.pair is not None or op.atom != b"\x03":
                    continue
                args = []
                r = rest
                while r.pair is not None:
                    args.append(r.pair[0])
                    r = r.pair[1]
                if len(args) != 3 or r.atom != b"":
                    continue
                key = (name, i)
                b = Branch(name, i, f"puzzles/rue/puzzles/{name}.rue", 0, 0, "(rue-clvm)",
                           _arm_label(args[1]), _arm_label(args[2]))
                b.code = disasm(n)
                branches[key] = b
                bmap[i] = key
            static[mod_hash] = (name, len(nodes), bmap)
            continue
        present = {h.hex() for h in hashes.values()}
        for n in dfs_pairs(prog):
            for c in n.pair:
                if c.pair is None:
                    present.add(_sha(b"\1", c.atom).hex())
        # Guard against a compile that differs from the committed bytes (build.py documents
        # optimizer nondeterminism in some clvm_tools_rs versions): only a compile whose located
        # subtrees ALL occur in the committed program describes it.
        for attempt in range(5):
            sym_path = tmp / f"{name}.{attempt}.sym"
            clvm_tools_rs.launch_tool("run", ["run", "-i", str(INCLUDE), "--extra-syms",
                                              "--symbol-output-file", str(sym_path), str(HERE / f"{name}.clsp")], 0)
            syms = json.loads(sym_path.read_text())
            located = [k for k, v in syms.items() if len(k) == 64 and "(" in v]
            stale = [k for k in located if k not in present]
            if not stale:
                break
        else:
            raise SystemExit(f"{name}: {len(stale)} source-map entries are not in the committed .hex "
                             f"(sources changed since the last build? run build.py)")
        funcs = {k: v for k, v in syms.items() if len(k) == 64 and "(" not in v}

        nodes = list(dfs_pairs(prog))
        parent: dict[int, int] = {}
        index_of = {id(n.pair): i for i, n in enumerate(nodes)}
        for i, n in enumerate(nodes):
            for c in n.pair:
                if c.pair is not None:
                    parent[index_of[id(c.pair)]] = i

        def loc_of(i):
            s = syms.get(hashes[id(nodes[i].pair)].hex())
            return _parse_loc(s) if s else None

        def func_of(i):
            j = i
            while j is not None:
                f = funcs.get(hashes[id(nodes[j].pair)].hex())
                if f:
                    return f
                j = parent.get(j)
            return "(main)"

        def real(lc):
            """Resolve a symbol-table location to an absolute user file, or None for *macros*."""
            if not lc or lc[0].startswith("*"):
                return None
            p = pathlib.Path(lc[0])
            if not p.is_absolute():
                p = (INCLUDE / p) if (INCLUDE / p).exists() else (HERE / p)
            return (str(p), lc[1], lc[2])

        def offset_of(lc):
            info = if_forms(lc[0])
            starts = info["starts"]
            return starts[lc[1] - 1] + lc[2] - 1 if 0 < lc[1] <= len(starts) else -1

        def owner(lc, role, claimed):
            """Innermost unclaimed `(if C A B)` whose C / A / B span (ROLE 0/1/2) contains LC."""
            off = offset_of(lc)
            best = None
            for f in if_forms(lc[0])["forms"]:
                s, e = f["spans"][role]
                if s <= off < e and (lc[0], f["start"]) not in claimed:
                    if best is None or f["start"] > best["start"]:
                        best = f
            return best

        def located_in(node, unique=True):
            """User-file locations of pair nodes in NODE's subtree (only unambiguous ones if UNIQUE)."""
            out, stack = [], [node]
            while stack:
                n = stack.pop()
                if n.pair is None:
                    continue
                h = hashes[id(n.pair)]
                if hash_count[h] == 1 or not unique:
                    lc = real(loc_of(index_of[id(n.pair)]))
                    if lc:
                        out.append(lc)
                stack.append(n.pair[1])
                stack.append(n.pair[0])
            return out

        def locate_branch(i, args):
            claimed = {(branches[k].abs_file, branches[k].form_start) for k in claimed_by_desc(i)}
            for unique in (True, False):
                votes: dict = defaultdict(int)
                for role, arg in enumerate(args):
                    for lc in located_in(arg, unique):
                        f = owner(lc, role, claimed)
                        if f is not None:
                            votes[(lc[0], f["start"], f["line"], f["col"])] += 1
                if votes:
                    file, start, line, col = max(votes, key=lambda k: (votes[k], k[1]))
                    return file, line, col, start
            return None

        def claimed_by_desc(i):
            """Branch keys located so far that lie inside node I."""
            out, stack = [], [nodes[i].pair[1]]
            while stack:
                n = stack.pop()
                if n.pair is None:
                    continue
                k = (name, index_of[id(n.pair)])
                if k in branches:
                    out.append(k)
                stack.append(n.pair[1])
                stack.append(n.pair[0])
            return out

        def call_site(i):
            """For a branch inlined from an include file: nearest enclosing location in the puzzle."""
            j = parent.get(i)
            own_file = str(HERE / f"{name}.clsp")
            while j is not None:
                if hash_count[hashes[id(nodes[j].pair)]] == 1:
                    lc = real(loc_of(j))
                    if lc and lc[0] == own_file:
                        return f"{lc[1]}:{lc[2]}"
                j = parent.get(j)
            return ""

        hash_count: dict[bytes, int] = defaultdict(int)
        for n in nodes:
            hash_count[hashes[id(n.pair)]] += 1

        bmap = {}
        for i in reversed(range(len(nodes))):        # innermost first: nested branches claim their `(if` first
            n = nodes[i]
            op, rest = n.pair
            if op.pair is not None or op.atom != b"\x03":
                continue
            args = []
            r = rest
            while r.pair is not None:
                args.append(r.pair[0])
                r = r.pair[1]
            if len(args) != 3 or r.atom != b"":
                continue          # quoted data that merely starts with 3, not an `i` call
            loc = locate_branch(i, args)
            file, line, col, start = loc or (str(HERE / f"{name}.clsp"), 0, 0, -1)
            key = (name, i)
            b = Branch(name, i, os.path.relpath(file, HERE), line, col, func_of(i),
                       _arm_label(args[1]), _arm_label(args[2]))
            b.abs_file = file
            b.form_start = start
            b.code = disasm(n)
            if not file.endswith(f"{name}.clsp"):
                b.via = call_site(i)
            branches[key] = b
            bmap[i] = key
        static[mod_hash] = (name, len(nodes), bmap)
    return static, branches


# ============================================================================ replay worker

_W: dict = {}


def _worker_init(static_lite):
    """static_lite: {mod_hash: (name, n_pairs, [branch idx])}"""
    from clvm.core_ops import op_if
    from clvm.operators import OPERATOR_LOOKUP, OperatorDict
    from clvm.EvalError import EvalError

    state = {"last_if": None}

    def traced_if(args):
        state["last_if"] = not args.first().nullp()
        return op_if(args)

    def op_coinid(args):
        items = list(args.as_iter())
        if len(items) != 3 or any(x.pair for x in items):
            raise EvalError("coinid takes exactly 3 atom arguments", args)
        parent, ph, amt = (x.atom for x in items)
        if len(parent) != 32 or len(ph) != 32:
            raise EvalError("coinid: invalid parent coin id / puzzle hash", args)
        if (amt and amt[0] & 0x80) or (len(amt) > 1 and amt[0] == 0 and not amt[1] & 0x80) or len(amt) > 9:
            raise EvalError("coinid: invalid amount", args)
        return 800, args.to(_sha(parent, ph, amt))

    def _secp(curve_name):
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.asymmetric.utils import Prehashed, encode_dss_signature
        curve = ec.SECP256K1() if curve_name == "k1" else ec.SECP256R1()

        def op(args):
            items = list(args.as_iter())
            if len(items) != 3 or any(x.pair for x in items):
                raise EvalError(f"secp256{curve_name}_verify takes exactly 3 atoms", args)
            pk, msg, sig = (x.atom for x in items)
            try:
                key = ec.EllipticCurvePublicKey.from_encoded_point(curve, pk)
                if len(msg) != 32 or len(sig) != 64:
                    raise ValueError
                der = encode_dss_signature(int.from_bytes(sig[:32], "big"), int.from_bytes(sig[32:], "big"))
                key.verify(der, msg, ec.ECDSA(Prehashed(hashes.SHA256())))
            except (InvalidSignature, ValueError):
                raise EvalError(f"secp256{curve_name}_verify failed", args) from None
            return 1_300_000, args.null()
        return op

    ops = OperatorDict(dict(OPERATOR_LOOKUP), quote=b"\x01", apply=b"\x02",
                       unknown_op_handler=OPERATOR_LOOKUP.unknown_op_handler)
    ops[b"\x03"] = traced_if
    ops[bytes([48])] = op_coinid
    ops[bytes.fromhex("13d61f00")] = _secp("k1")
    ops[bytes.fromhex("1c3a8f00")] = _secp("r1")
    _W.update(static=static_lite, ops=ops, state=state)


def _rust_outcome(pz: bytes, sol: bytes):
    from chia_rs import Program
    try:
        _, node = Program.from_bytes(pz).run_rust(11_000_000_000 // 2, 0, Program.from_bytes(sol))
    except ValueError as e:
        if len(e.args) >= 2 and e.args[0] == "clvm raise":
            return ("raise", bytes.fromhex(e.args[1]))
        return ("error", str(e.args[0]) if e.args else str(e))
    return ("ok", _lazy_hash(node))


def _lazy_hash(node) -> bytes:
    """sha256tree of a chia_rs LazyNode or clvm SExp, without relying on node identity."""
    out: list[bytes] = []
    stack = [(node, False)]
    while stack:
        n, done = stack.pop()
        p = n.pair
        if p is None:
            out.append(_sha(b"\1", n.atom))
        elif done:
            b = out.pop()
            a = out.pop()
            out.append(_sha(b"\2", a, b))
        else:
            stack.append((n, True))
            stack.append((p[1], False))
            stack.append((p[0], False))
    return out[0]


def _replay(item):
    """-> (branch hits [(mod_name, idx, bool)], python outcome, rust outcome, mods seen)"""
    from clvm import SExp, run_program
    from clvm.EvalError import EvalError
    from clvm.serialize import sexp_from_stream

    pz, sol = item
    static, ops, state = _W["static"], _W["ops"], _W["state"]
    puzzle = sexp_from_stream(io.BytesIO(pz), SExp.to)
    solution = sexp_from_stream(io.BytesIO(sol), SExp.to)

    # map every node of every embedded committed puzzle to (name, idx); only branch nodes matter
    idmap: dict[int, tuple] = {}
    seen = set()
    for root in (puzzle, solution):
        if root.pair is None:
            continue
        hashes = tree_hashes(root)
        hit_roots = [n for n in dfs_pairs(root) if hashes[id(n.pair)] in static]
        for sub in hit_roots:
            name, n_pairs, bidx = static[hashes[id(sub.pair)]]
            seen.add(name)
            want = set(bidx)
            for i, n in enumerate(dfs_pairs(sub)):
                if i in want:
                    idmap[id(n.pair)] = (name, i)
    if not idmap:
        return [], None, None, []

    hits = set()

    def pre_eval(sexp, _env):
        p = sexp.pair
        if p is None:
            return None
        key = idmap.get(id(p))
        if key is None:
            return None

        def post(_result, key=key):
            hits.add((key[0], key[1], state["last_if"]))
        return post

    try:
        _, result = run_program(puzzle, solution, ops, None, pre_eval)
        py = ("ok", _lazy_hash(result))
    except EvalError as e:
        if e.args and e.args[0] == "clvm raise":
            py = ("raise", SExp.to(e._sexp).as_bin())
        else:
            py = ("error", str(e.args[0]) if e.args else str(e))
    except Exception as e:  # noqa: BLE001  (e.g. RecursionError, ValueError on bad atoms)
        py = ("error", f"{type(e).__name__}: {e}")
    rust = _rust_outcome(pz, sol)
    return sorted(hits, key=lambda h: (h[0], h[1], h[2])), py, rust, sorted(seen)


def _agree(py, rust) -> bool:
    if py is None:
        return True
    if py[0] != rust[0]:
        return False
    return py[0] == "error" or py[1] == rust[1]


# ============================================================================ driver


def record(test_filters: list[str]) -> tuple[dict, int]:
    sys.path.insert(0, str(TESTS))
    import opus_dao_sim
    import test_opus_dao

    captured: dict[bytes, tuple[bytes, bytes]] = {}

    def hook(pz: bytes, sol: bytes):
        captured.setdefault(_sha(pz, b"|", sol), (pz, sol))

    opus_dao_sim.TRACE_HOOKS.append(hook)
    argv = sys.argv
    sys.argv = [argv[0]] + test_filters
    try:
        rc = test_opus_dao.main()
    finally:
        sys.argv = argv
        opus_dao_sim.TRACE_HOOKS.remove(hook)
    return captured, rc


def report(branches: dict, show_covered: bool, out=sys.stdout) -> tuple[int, int]:
    per_puzzle = defaultdict(lambda: [0, 0])
    for b in branches.values():
        per_puzzle[b.puzzle][0] += len(b.hits)
        per_puzzle[b.puzzle][1] += 2
    tot_hit = sum(v[0] for v in per_puzzle.values())
    tot = sum(v[1] for v in per_puzzle.values())
    print("\nChialisp branch coverage (each `i` node in each committed puzzle, both arms)", file=out)
    print(f"{'puzzle':<22}{'branch arms':>14}{'covered':>10}", file=out)
    for name in PUZZLES:
        h, t = per_puzzle.get(name, (0, 0))
        pct = 100.0 * h / t if t else 100.0
        print(f"{name:<22}{f'{h}/{t}':>14}{pct:>9.1f}%", file=out)
    pct = 100.0 * tot_hit / tot if tot else 100.0
    print(f"{'TOTAL':<22}{f'{tot_hit}/{tot}':>14}{pct:>9.1f}%", file=out)

    src_cache: dict[str, list[str]] = {}

    def src_line(file, line):
        if file not in src_cache:
            try:
                src_cache[file] = (HERE / file).read_text().splitlines()
            except OSError:
                src_cache[file] = []
        lines = src_cache[file]
        return lines[line - 1].strip() if 0 < line <= len(lines) else ""

    missing = [b for b in branches.values() if len(b.hits) < 2]
    if missing:
        print(f"\nUncovered branch arms ({sum(2 - len(b.hits) for b in missing)}):", file=out)
        for b in sorted(missing, key=lambda b: (PUZZLES.index(b.puzzle), b.file, b.line, b.col, b.idx)):
            arms = []
            if True not in b.hits:
                arms.append("TRUE" + (f" [{b.true_label}]" if b.true_label else ""))
            if False not in b.hits:
                arms.append("FALSE" + (f" [{b.false_label}]" if b.false_label else ""))
            where = f"{b.file}:{b.line}:{b.col}" + (f" @{b.via}" if b.via else "")
            print(f"  {b.puzzle:<18} {where:<34} {b.func:<26} never {' & '.join(arms)}", file=out)
            print(f"  {'':<18} | {src_line(b.file, b.line)[:110] if b.line else 'compiled: ' + b.code[:110]}", file=out)
    if show_covered:
        print("\nCovered branch points:", file=out)
        for b in sorted(branches.values(), key=lambda b: (PUZZLES.index(b.puzzle), b.file, b.line, b.col)):
            if len(b.hits) == 2:
                print(f"  {b.puzzle:<18} {b.file}:{b.line}:{b.col}  {b.func}", file=out)
    return tot_hit, tot


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("filters", nargs="*", help="only run tests whose function name contains one of these")
    ap.add_argument("--suite", choices=["opus", "rue"], default=os.environ.get("DAO_SUITE", "opus"),
                    help="puzzle suite to instrument (opus Chialisp or rue)")
    ap.add_argument("--fail-under", type=float, default=None, help="exit 1 if total branch coverage %% is below this")
    ap.add_argument("--json", type=pathlib.Path, default=None, help="write a JSON report here")
    ap.add_argument("--show-covered", action="store_true")
    ap.add_argument("--map-only", action="store_true", help="only list branch points and their source locations")
    ap.add_argument("-j", "--jobs", type=int, default=os.cpu_count() or 2)
    args = ap.parse_args()
    os.environ["DAO_SUITE"] = args.suite

    t0 = time.time()
    static, branches = build_source_map(suite=args.suite)
    print(f"source map: {len(branches)} branch points in {len(static)} committed puzzles", flush=True)
    if args.map_only:
        for b in sorted(branches.values(), key=lambda b: (PUZZLES.index(b.puzzle), b.file, b.line, b.col, b.idx)):
            try:
                src = (HERE / b.file).read_text().splitlines()[b.line - 1].strip()
            except (OSError, IndexError):
                src = ""
            where = f"{b.file}:{b.line}:{b.col}" + (f" @{b.via}" if b.via else "")
            print(f"  {b.puzzle:<18} {where:<40} {b.func:<26} | {src[:90] if b.line else 'compiled: ' + b.code[:120]}")
        return 0

    captured, rc = record(args.filters)
    items = list(captured.values())
    print(f"\nreplaying {len(items)} unique puzzle runs on {args.jobs} workers ...", flush=True)
    static_lite = {h: (n, cnt, sorted(b)) for h, (n, cnt, b) in static.items()}
    divergences = []
    relevant = 0
    ctx = mp.get_context("spawn")
    with ctx.Pool(args.jobs, initializer=_worker_init, initargs=(static_lite,)) as pool:
        for hits, py, rust, seen in pool.imap_unordered(_replay, items, chunksize=4):
            if py is None:
                continue
            relevant += 1
            if not _agree(py, rust):
                divergences.append((seen, py, rust))
                continue          # never credit a path consensus may not have taken
            for name, idx, arm in hits:
                branches[(name, idx)].hits.add(arm)
    print(f"{relevant} runs executed opus puzzle code ({time.time() - t0:.0f}s total)")

    hit, tot = report(branches, args.show_covered)
    if divergences:
        print(f"\nREPLAY DIVERGENCES ({len(divergences)}): Python clvm disagreed with chia_rs; "
              f"those runs were NOT credited:")
        for seen, py, rust in divergences[:20]:
            print(f"  puzzles={seen} python={py[0]}:{str(py[1])[:60]} rust={rust[0]}:{str(rust[1])[:60]}")
    if args.json:
        args.json.write_text(json.dumps({
            "total": {"covered": hit, "arms": tot},
            "branches": [{"puzzle": b.puzzle, "idx": b.idx, "file": b.file, "line": b.line, "col": b.col,
                          "via": b.via, "func": b.func,
                          "true": True in b.hits, "false": False in b.hits,
                          "true_label": b.true_label, "false_label": b.false_label}
                         for b in branches.values()],
            "divergences": len(divergences),
            "tests_exit_code": rc,
        }, indent=1))
    if rc != 0:
        print("\nNOTE: the test suite itself reported failures (see above).")
    pct = 100.0 * hit / tot if tot else 100.0
    if divergences:
        return 2
    if args.fail_under is not None and pct + 1e-9 < args.fail_under:
        print(f"\nFAIL: branch coverage {pct:.2f}% < {args.fail_under}%")
        return 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
