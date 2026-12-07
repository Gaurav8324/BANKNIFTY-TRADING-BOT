"""
tools/build_single_file.py - merge the nine strategy modules into ONE main.py.

For Dhan Cloud setups where only a single script is kept (uploads of extra
files go missing). Output: single_file/main.py - upload or paste just that.

    python tools/build_single_file.py

The CONFIG block (with the {{...}} variable placeholders) stays at the top of
the merged file, so it is edited exactly as in the multi-file version.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ORDER = ["risk", "signals", "broker", "data", "feed", "kronos_numpy", "kronos_gate", "orders"]
INTRA = re.compile(r"^(import (data|signals) as [DS]|from (risk|signals|broker|data|feed|kronos_numpy|"
                   r"kronos_gate|orders) import .*)$")
CONFIG_END = "_CONFIG_KEYS = [k for k in list(globals()) if k.isupper()]"

HERE_SHIM = '''
class _ThisModule:
    """Stands in for the former `data` (D) and `signals` (S) modules: looks names up in this file."""

    def __getattr__(self, name):
        try:
            return globals()[name]
        except KeyError:
            raise AttributeError(name) from None


D = S = _ThisModule()
'''


def strip_intra(src):
    out = []
    for line in src.splitlines():
        if INTRA.match(line):            # top-level imports between our own modules only
            continue
        out.append(line)
    return "\n".join(out).rstrip() + "\n"


def build():
    main_src = (ROOT / "main.py").read_text(encoding="utf-8")
    head, sep, rest = main_src.partition(CONFIG_END)
    if not sep:
        raise SystemExit("CONFIG end marker not found in main.py")
    parts = [head.replace("# =============================================================================\n"
                          "# NB Confluence Buyer v1  -  Dhan Cloud strategy",
                          "# =============================================================================\n"
                          "# NB Confluence Buyer v1 (single-file build)  -  Dhan Cloud strategy", 1),
             CONFIG_END + "\n"]
    for name in ORDER:
        src = (ROOT / (name + ".py")).read_text(encoding="utf-8")
        parts.append("\n\n# " + "=" * 77 + "\n# module: %s.py\n# " % name + "=" * 77 + "\n")
        parts.append(strip_intra(src))
    parts.append("\n\n# " + "=" * 77 + "\n# module: main.py (strategy)\n# " + "=" * 77 + "\n")
    parts.append(HERE_SHIM)
    body = strip_intra(rest)
    guard = 'if __name__ == "__main__":\n    run()'
    if guard not in body:
        raise SystemExit("run() guard not found in main.py")
    # Start whenever the file is executed (however the runner names it); only the test loader opts out.
    body = body.replace(guard, 'if __name__ != "nbcb_single_file_under_test":\n    run()')
    parts.append(body)
    out = ROOT / "single_file" / "main.py"
    out.parent.mkdir(exist_ok=True)
    text = "".join(parts)
    compile(text, str(out), "exec")
    out.write_text(text, encoding="utf-8")
    print("wrote %s (%d lines)" % (out, text.count("\n")))


if __name__ == "__main__":
    build()
