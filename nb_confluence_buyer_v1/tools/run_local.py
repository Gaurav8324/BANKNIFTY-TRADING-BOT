"""
tools/run_local.py - run the strategy on your own machine (not used on Dhan Cloud).

    # credentials from environment variables (never put them in the code)
    export DHAN_CLIENT_ID=1000000001
    export DHAN_ACCESS_TOKEN=eyJ...
    python tools/download_weights.py          # once: Kronos weights into ./weights
    python tools/run_local.py --dry-run       # simulated fills, real market data
    python tools/run_local.py                 # LIVE orders, exactly like Dhan Cloud
    python tools/run_local.py --dry-run --set DAILY_LOSS_CAP=1500 --set KRONOS_ENGINE='"numpy"'

On Dhan Cloud the credentials come from the auto-synced CLIENT_ID / ACCESS_TOKEN
variables instead. Order APIs called from your own machine need the static IP
whitelisted in your Dhan account (Dhan Cloud does not).
"""

import argparse
import ast
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
os.chdir(ROOT)                     # ./weights resolves next to main.py

import kronos_gate  # noqa: E402
import main  # noqa: E402
import weights_local  # noqa: E402


def parse_value(text):
    try:
        return ast.literal_eval(text)
    except (ValueError, SyntaxError):
        return text


def cli():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="simulate fills (DRY_RUN=True)")
    ap.add_argument("--trading-enabled", choices=["true", "false"], help="value of the TRADING_ENABLED variable")
    ap.add_argument("--kill-switch-url", help="value of the optional KILL_SWITCH_URL variable")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE",
                    help="override a CONFIG value (Python literal), repeatable")
    ap.add_argument("--no-local-weights", action="store_true", help="always download weights from Hugging Face")
    a = ap.parse_args()

    client_id = os.environ.get("DHAN_CLIENT_ID", "").strip()
    token = os.environ.get("DHAN_ACCESS_TOKEN", "").strip()
    if not client_id or not token:
        raise SystemExit("Set DHAN_CLIENT_ID and DHAN_ACCESS_TOKEN in the environment first.")
    overrides = {"CLIENT_ID": client_id, "ACCESS_TOKEN": token}
    if a.dry_run:
        overrides["DRY_RUN"] = True
    if a.trading_enabled:
        overrides["TRADING_ENABLED_VAR"] = a.trading_enabled
    if a.kill_switch_url:
        overrides["KILL_SWITCH_URL_VAR"] = a.kill_switch_url
    for item in a.set:
        key, _, value = item.partition("=")
        overrides[key.strip()] = parse_value(value.strip())
    if not a.no_local_weights:
        kronos_gate.LOCAL_WEIGHTS_READER = weights_local.read_bytes
    main.run(overrides)


if __name__ == "__main__":
    cli()
