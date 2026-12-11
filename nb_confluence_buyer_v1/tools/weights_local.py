"""
tools/weights_local.py - reads Kronos weights from a local folder (local runs only).

tools/run_local.py installs read_bytes() as kronos_gate.LOCAL_WEIGHTS_READER, so
the strategy loads ./weights/<repo-name>/{config.json, model.safetensors}
(written by tools/download_weights.py) before trying Hugging Face. The SHA-256
of every local file is still checked against the pinned value in main.py.

Never upload this file to Dhan Cloud: the container has no filesystem access
and its code scanner blocks file reads.
"""


def read_bytes(base_dir, subdir, filename):
    try:
        with open("%s/%s/%s" % (base_dir, subdir, filename), "rb") as fh:
            return fh.read()
    except OSError:
        return None
