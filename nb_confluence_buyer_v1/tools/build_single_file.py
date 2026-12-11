"""
tools/build_single_file.py - merge the ten strategy modules into ONE main.py.

For Dhan Cloud setups where only a single script is kept (uploads of extra
files go missing). Builds five variants of the same tested code into single_file/:

    nb_full_confluence.py   S1 OI + S2 EMA9 + S3 order flow + S4 Kronos (the original)
    nb_ema_oi.py            S1 OI + S2 EMA9 only (no order flow, no Kronos)
    nb_kronos_only.py       S4 Kronos only (Kronos picks CE or PE), EMA9 exit on a fresh cross
    nb_vpin.py              S5 VPIN only (toxic order flow picks CE or PE), exit when the flow flips
    nb_vpin_scalp.py        S5 VPIN with the trend (VWAP filter, lunch pause), futures target / stop /
                            time stop in ATR (SCALP_MODE)

Upload just ONE of them as the strategy's only file.

    python tools/build_single_file.py

The CONFIG block (with the {{...}} variable placeholders) stays at the top of
the merged file, so it is edited exactly as in the multi-file version.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ORDER = ["risk", "signals", "vpin", "broker", "data", "feed", "kronos_numpy", "kronos_gate", "orders"]
INTRA = re.compile(r"^(import (data|signals) as [DS]|from (risk|signals|vpin|broker|data|feed|kronos_numpy|"
                   r"kronos_gate|orders) import .*)$")
CONFIG_SNAPSHOT = "\n_CONFIG = {"   # main.py: the CONFIG block ends with this dict

# Dhan Cloud's code scanner blocks globals()/getattr(), so instead of a lookup shim the
# merged file calls the former data (D.) and signals (S.) functions by their plain names.
DS_PREFIX = re.compile(r"(?<![\w.])[DS]\.(?=[A-Za-z_])")
BLOCKED = [re.compile(p) for p in (r"\bglobals\s*\(", r"\bgetattr\s*\(", r"\bsetattr\s*\(", r"\beval\s*\(",
                                    r"\bexec\s*\(", r"__import__", r"\bsubprocess\b", r"os\.environ",
                                    r"\bgetenv\b", r"^\s*(import|from)\b.*\bcode\b")]


def strip_intra(src):
    out = []
    in_block = False
    for line in src.splitlines():
        if in_block:                     # continuation of a parenthesised "from x import (...)"
            in_block = ")" not in line
            continue
        if INTRA.match(line):            # top-level imports between our own modules only
            in_block = "(" in line and ")" not in line
            continue
        out.append(line)
    return "\n".join(out).rstrip() + "\n"


VARIANTS = {
    "nb_full_confluence.py": {},
    "nb_ema_oi.py": {"STRATEGY_NAME": '"NB EMA + OI Buyer v1"', "SIGNALS": '["S1", "S2"]',
                     "TAG_PREFIX": '"NBEO1"'},
    "nb_kronos_only.py": {"STRATEGY_NAME": '"NB Kronos Buyer v1"', "SIGNALS": '["S4"]',
                          "EMA_EXIT_MODE": '"cross"', "TAG_PREFIX": '"NBKR1"'},
    # VPIN: the 1-minute history refresh runs at +50 s, after the other variants' +40 s (DH-904)
    "nb_vpin.py": {"STRATEGY_NAME": '"NB VPIN Buyer v1"', "SIGNALS": '["S5"]', "EMA_EXIT_MODE": '"off"',
                   "TAG_PREFIX": '"NBVP1"', "RECONCILE_DELAY_SECONDS": "50"},
    # VPIN scalper: S5 only with the session's trend, no entries in the lunch lull, scalp exits (+55 s refresh)
    "nb_vpin_scalp.py": {"STRATEGY_NAME": '"NB VPIN Scalper v1"', "SIGNALS": '["S5"]', "EMA_EXIT_MODE": '"off"',
                         "TAG_PREFIX": '"NBVS1"', "RECONCILE_DELAY_SECONDS": "55", "SCALP_MODE": "True",
                         "VPIN_VWAP_FILTER": "True", "ENTRY_PAUSE": '"11:30-13:15"', "MAX_ENTRIES_PER_DAY": "3"},
}


def set_config(text, key, value):
    pat = re.compile(r"^%s = [^#\n]*?(\s*#.*)?$" % re.escape(key), re.M)
    if len(pat.findall(text)) != 1:
        raise SystemExit("config key %s not found exactly once" % key)

    def line(m):
        new = "%s = %s" % (key, value)
        if not m.group(1):
            return new
        col = len(m.group(0)) - len(m.group(1).lstrip())      # keep the comment in its column
        return new + " " * max(2, col - len(new)) + m.group(1).lstrip()
    return pat.sub(line, text, count=1)


def build():
    main_src = (ROOT / "main.py").read_text(encoding="utf-8")
    start = main_src.find(CONFIG_SNAPSHOT)
    end = main_src.find("\n}\n", start) + 3
    if start < 0 or end < 3:
        raise SystemExit("_CONFIG snapshot (end of CONFIG) not found in main.py")
    head, rest = main_src[:end], main_src[end:]
    parts = [head.replace("# =============================================================================\n"
                          "# NB Confluence Buyer v1  -  Dhan Cloud strategy",
                          "# =============================================================================\n"
                          "# NB Confluence Buyer v1 (single-file build)  -  Dhan Cloud strategy", 1)]
    for name in ORDER:
        src = (ROOT / (name + ".py")).read_text(encoding="utf-8")
        parts.append("\n\n# " + "=" * 77 + "\n# module: %s.py\n# " % name + "=" * 77 + "\n")
        parts.append(strip_intra(src))
    parts.append("\n\n# " + "=" * 77 + "\n# module: main.py (strategy)\n# " + "=" * 77 + "\n")
    body = DS_PREFIX.sub("", strip_intra(rest))
    guard = 'if __name__ == "__main__":\n    run()'
    if guard not in body:
        raise SystemExit("run() guard not found in main.py")
    # Start whenever the file is executed (however the runner names it); only the test loader opts out.
    body = body.replace(guard, 'if __name__ != "nbcb_single_file_under_test":\n    run()')
    parts.append(body)
    base = "".join(parts)
    outdir = ROOT / "single_file"
    outdir.mkdir(exist_ok=True)
    old = outdir / "main.py"
    if old.exists():
        old.unlink()
    for fname, over in VARIANTS.items():
        text = base
        for key, value in over.items():
            text = set_config(text, key, value)
        out = outdir / fname
        compile(text, str(out), "exec")
        hits = ["%d: %s" % (i, l.strip()) for i, l in enumerate(text.splitlines(), 1)
                if any(p.search(l) for p in BLOCKED)]
        if hits:
            raise SystemExit("patterns Dhan Cloud blocks, in %s:\n  %s" % (fname, "\n  ".join(hits)))
        # only main.py's D./S. prefixes are rewritten: another module must import those names, not the alias
        left = ["%d: %s" % (i, l.strip()) for i, l in enumerate(text.splitlines(), 1)
                if not l.lstrip().startswith("#") and DS_PREFIX.search(l)]
        if left:
            raise SystemExit("D./S. module aliases left in %s (import the names instead):\n  %s"
                             % (fname, "\n  ".join(left)))
        out.write_text(text, encoding="utf-8")
        print("wrote %s (%d lines)" % (out, text.count("\n")))


if __name__ == "__main__":
    build()
