"""
tools/build_single_file.py - merge each strategy with the shared modules into ONE file for Dhan Cloud
(a strategy there is a single uploaded script).

    python tools/build_single_file.py

writes
    dist/of_index_options.py    NIFTY / BANKNIFTY ATM options (index_options.py)
    dist/of_crude_options.py    CRUDEOILM ATM options (crude_options.py)
    dist/of_stock_selector.py   NIFTY 500 stock selector (stock_selector.py)
    dist/ob_overnight_breakout.py  NIFTY weekly option 50 % breakout held overnight (overnight_breakout.py)

Layout of a merged file: the strategy's header and CONFIG block first (edited exactly as in the module), then the
shared modules in dependency order, then the strategy code. Imports between our own modules are removed (all
names live in one namespace), so the build refuses to merge modules that define the same top-level name. It also
refuses anything Dhan Cloud's code scanner blocks (globals(), getattr(), setattr(), eval(), exec(), __import__,
subprocess, os.environ, getenv, the word "code", lines with import or from and "code").
"""

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SHARED = ["ofcore", "rules", "broker", "data", "feed", "risk", "orders", "runtime"]
STRATEGIES = {"index_options": "of_index_options.py", "crude_options": "of_crude_options.py",
              "stock_selector": "of_stock_selector.py", "overnight_breakout": "ob_overnight_breakout.py"}
OWN = sorted(set(SHARED) | set(STRATEGIES))
INTRA = re.compile(r"^from (%s) import .*$" % "|".join(OWN))
OWN_ANYWHERE = re.compile(r"^\s*(from (%s) import|import (%s)\b)" % ("|".join(OWN), "|".join(OWN)))
BLOCKED = [re.compile(p) for p in (r"\bglobals\s*\(", r"\bgetattr\s*\(", r"\bsetattr\s*\(", r"\beval\s*\(",
                                    r"\bexec\s*\(", r"__import__", r"\bsubprocess\b", r"os\.environ",
                                    r"\bgetenv\b", r"\bcode\b", r"(?i)\b(import|from)\b.*code")]
CONFIG_END = "\n_CONFIG = {"
GUARD = 'if __name__ == "__main__":\n    run()'
TEST_MODULE_NAME = "ofs_single_file_under_test"


def strip_intra(src):
    """Remove top-level imports between our own modules (also parenthesised multi-line ones)."""
    out = []
    in_block = False
    for line in src.splitlines():
        if in_block:
            in_block = ")" not in line
            continue
        if INTRA.match(line):
            in_block = "(" in line and ")" not in line
            continue
        out.append(line)
    return "\n".join(out).rstrip() + "\n"


def top_level_names(src, name):
    """Names a module defines at its top level (functions, classes, assignments; not imports)."""
    names = set()
    for node in ast.parse(src, filename=name).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                for n in ast.walk(t):
                    if isinstance(n, ast.Name):
                        names.add(n.id)
    return names


def build_one(strategy, out_name, outdir):
    src = (ROOT / (strategy + ".py")).read_text(encoding="utf-8")
    start = src.find(CONFIG_END)
    end = src.find("\n}\n", start) + 3
    if start < 0 or end < 3:
        raise SystemExit("%s.py: the _CONFIG dict that ends the CONFIG block was not found" % strategy)
    head, rest = src[:end], src[end:]
    if GUARD not in rest:
        raise SystemExit("%s.py: run() guard not found" % strategy)
    owners = {}
    for mod in SHARED + [strategy]:
        msrc = (ROOT / (mod + ".py")).read_text(encoding="utf-8")
        for n in top_level_names(msrc, mod):
            owners.setdefault(n, []).append(mod)
    clashes = {n: m for n, m in owners.items() if len(m) > 1}
    if clashes:
        raise SystemExit("%s: top-level names defined in more than one module (they would overwrite each other in "
                         "the merged file):\n  %s" % (out_name, "\n  ".join("%s: %s" % (n, ", ".join(m))
                                                                           for n, m in sorted(clashes.items()))))
    first = head.split("\n", 2)
    if len(first) < 3 or not first[1].startswith("# "):
        raise SystemExit("%s.py: unexpected header" % strategy)
    parts = [first[0] + "\n" + first[1] + "   [single-file build: shared modules merged in]\n" + first[2]]
    for mod in SHARED:
        msrc = (ROOT / (mod + ".py")).read_text(encoding="utf-8")
        parts.append("\n\n# " + "=" * 77 + "\n# module: %s.py\n# " % mod + "=" * 77 + "\n")
        parts.append(strip_intra(msrc))
    parts.append("\n\n# " + "=" * 77 + "\n# module: %s.py (strategy)\n# " % strategy + "=" * 77 + "\n")
    body = strip_intra(rest).replace(GUARD, 'if __name__ != "%s":\n    run()' % TEST_MODULE_NAME)
    parts.append(body)
    text = "".join(parts)
    compile(text, out_name, "exec")
    lines = text.splitlines()
    hits = ["%d: %s" % (i, l.strip()) for i, l in enumerate(lines, 1) if any(p.search(l) for p in BLOCKED)]
    if hits:
        raise SystemExit("%s: patterns Dhan Cloud blocks:\n  %s" % (out_name, "\n  ".join(hits)))
    left = ["%d: %s" % (i, l.strip()) for i, l in enumerate(lines, 1) if OWN_ANYWHERE.match(l)]
    if left:
        raise SystemExit("%s: imports of our own modules left (only top-level 'from x import ...' lines are "
                         "merged):\n  %s" % (out_name, "\n  ".join(left)))
    if "{{CLIENT_ID}}" not in text or "{{ACCESS_TOKEN}}" not in text:
        raise SystemExit("%s: the {{CLIENT_ID}} / {{ACCESS_TOKEN}} placeholders are missing" % out_name)
    out = outdir / out_name
    out.write_text(text, encoding="utf-8")
    return out, text.count("\n")


def build(only=None):
    outdir = ROOT / "dist"
    outdir.mkdir(exist_ok=True)
    done = []
    for strategy, out_name in STRATEGIES.items():
        if only and strategy not in only:
            continue
        out, n = build_one(strategy, out_name, outdir)
        print("wrote %s (%d lines)" % (out.relative_to(ROOT), n))
        done.append(out)
    return done


if __name__ == "__main__":
    build(sys.argv[1:] or None)
