"""
kronos_gate.py - S4: Kronos AI final gate (runs only when S1-S3 agree).

* Kronos-small + Kronos-Tokenizer-base, CPU, loaded ONCE at startup.
* Weights: ./weights first (local runs: tools/run_local.py installs a reader
  for the folder tools/download_weights.py fills), Hugging Face second, at
  pinned revisions with SHA-256 checks, read straight into memory. On Dhan
  Cloud (no filesystem) the weights always come from Hugging Face.
* Engine: "torch" = the vendored official code (model/) and
  KronosPredictor.predict_batch; "numpy" = kronos_numpy.py (same maths, no
  torch, for Dhan Cloud's PyPI-only installs); "auto" = torch if importable.
* 10 paths = predict_batch with the same input repeated 10 times,
  sample_count=1, T=1.0, top_p=0.9, 3 future candles. Path direction = predicted
  close of candle 3 vs the last actual close. PASS if >= 7/10 paths agree with
  S1-S3 AND the median predicted move is >= 0.10% in that direction.
* Inference runs in a worker thread: > 60 s -> no trade this candle. A load
  failure or an inference error disables new trades (positions still managed).
"""

import concurrent.futures as cf
import hashlib
import json
import logging
import math
import time
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
import requests

from kronos_numpy import build_numpy_predictor, load_safetensors_bytes

log = logging.getLogger("nbcb.kronos")

HF_URL = "https://huggingface.co/%s/resolve/%s/%s"

# Optional hook (local runs only): callable(base_dir, subdir, filename) -> bytes | None.
# tools/run_local.py sets it; it stays None on Dhan Cloud.
LOCAL_WEIGHTS_READER = None


@dataclass
class GateResult:
    ran: bool = False
    passed: bool = False
    agree: int = 0
    total: int = 0
    up: int = 0
    down: int = 0
    median_move_pct: float = float("nan")
    elapsed: float = 0.0
    reason: str = ""
    closes: list = field(default_factory=list)

    def votes(self):
        return "%d/%d" % (self.agree, self.total) if self.ran else "-"


class KronosGate:
    def __init__(self, cfg, calendar):
        self.cfg = cfg
        self.calendar = calendar
        self.ready = False
        self.error = "not loaded"
        self.engine = ""
        self.predictor = None
        self.sources = {}
        self._pool = cf.ThreadPoolExecutor(max_workers=1, thread_name_prefix="kronos")
        self._running = None

    # ------------------------------------------------------------------ loading
    def _http_get(self, url, tries=3):
        last = None
        for i in range(tries):
            try:
                r = requests.get(url, timeout=(15, 180))
                if r.status_code == 200:
                    return r.content
                last = "HTTP %s" % r.status_code
            except requests.RequestException as e:
                last = type(e).__name__
            time.sleep(2 * (i + 1))
        raise IOError("download failed (%s): %s" % (last, url))

    def _fetch(self, repo, revision, sha256, subdir):
        blob = cfg_bytes = None
        reader = LOCAL_WEIGHTS_READER
        if reader is not None and self.cfg.KRONOS_WEIGHTS_DIR:
            blob = reader(self.cfg.KRONOS_WEIGHTS_DIR, subdir, "model.safetensors")
            cfg_bytes = reader(self.cfg.KRONOS_WEIGHTS_DIR, subdir, "config.json")
            if blob and cfg_bytes:
                if sha256 and hashlib.sha256(blob).hexdigest() != sha256:
                    log.warning("Local %s weights hash mismatch; ignoring the local copy", subdir)
                    blob = cfg_bytes = None
                else:
                    self.sources[subdir] = "local ./%s/%s" % (self.cfg.KRONOS_WEIGHTS_DIR, subdir)
            else:
                blob = cfg_bytes = None
        if blob is None:
            blob = self._http_get(HF_URL % (repo, revision, "model.safetensors"))
            got = hashlib.sha256(blob).hexdigest()
            if sha256 and got != sha256:
                raise IOError("%s weights SHA-256 mismatch (%s)" % (repo, got[:12]))
            cfg_bytes = self._http_get(HF_URL % (repo, revision, "config.json"))
            self.sources[subdir] = "huggingface %s@%s" % (repo, revision[:8])
        return json.loads(cfg_bytes.decode("utf-8")), blob

    def load(self):
        c = self.cfg
        t0 = time.time()
        try:
            tok_cfg, tok_blob = self._fetch(c.KRONOS_TOKENIZER_REPO, c.KRONOS_TOKENIZER_REVISION,
                                            c.KRONOS_TOKENIZER_SHA256, "Kronos-Tokenizer-base")
            mdl_cfg, mdl_blob = self._fetch(c.KRONOS_MODEL_REPO, c.KRONOS_MODEL_REVISION,
                                            c.KRONOS_MODEL_SHA256, "Kronos-small")
            engine = str(c.KRONOS_ENGINE).lower()
            if engine in ("auto", "torch"):
                try:
                    self._build_torch(tok_cfg, tok_blob, mdl_cfg, mdl_blob)
                except ImportError as e:
                    if engine == "torch":
                        raise
                    log.info("torch/vendored model not importable (%s); using the NumPy engine", e)
            if self.predictor is None:
                tsd = load_safetensors_bytes(tok_blob)
                msd = load_safetensors_bytes(mdl_blob)
                self.predictor = build_numpy_predictor(msd, mdl_cfg, tsd, tok_cfg, max_context=c.KRONOS_MAX_CONTEXT,
                                                       clip=c.KRONOS_CLIP, seed=c.KRONOS_SEED)
                self.engine = "numpy"
            self.ready = True
            self.error = ""
            log.info("Kronos ready: engine=%s tokenizer=[%s] model=[%s] in %.1fs", self.engine,
                     self.sources.get("Kronos-Tokenizer-base"), self.sources.get("Kronos-small"), time.time() - t0)
        except Exception as e:
            self.ready = False
            self.error = "%s: %s" % (type(e).__name__, e)
            log.critical("Kronos LOAD FAILED (%s). NO NEW TRADES; open positions are still managed.", self.error)
        return self.ready

    def _build_torch(self, tok_cfg, tok_blob, mdl_cfg, mdl_blob):
        import torch
        from model import Kronos, KronosPredictor, KronosTokenizer   # vendored official code
        torch.set_num_threads(max(1, int(self.cfg.KRONOS_TORCH_THREADS)))
        if self.cfg.KRONOS_SEED is not None:
            torch.manual_seed(int(self.cfg.KRONOS_SEED))

        def state(blob):
            return {k: torch.from_numpy(np.array(v)) for k, v in load_safetensors_bytes(blob).items()}

        tok = KronosTokenizer(**tok_cfg)
        tok.load_state_dict(state(tok_blob), strict=True)
        tok.train(False)         # inference mode
        mdl = Kronos(**mdl_cfg)
        mdl.load_state_dict(state(mdl_blob), strict=True)
        mdl.train(False)
        self.predictor = KronosPredictor(mdl, tok, device="cpu", max_context=self.cfg.KRONOS_MAX_CONTEXT,
                                         clip=self.cfg.KRONOS_CLIP)
        self.engine = "torch"

    # ---------------------------------------------------------------- inference
    def _predict(self, x_df, x_ts, y_ts):
        c = self.cfg
        n = int(c.KRONOS_PATHS)
        outs = self.predictor.predict_batch([x_df] * n, [x_ts] * n, [y_ts] * n, pred_len=int(c.KRONOS_PRED_LEN),
                                            T=float(c.KRONOS_T), top_k=int(c.KRONOS_TOP_K),
                                            top_p=float(c.KRONOS_TOP_P), sample_count=int(c.KRONOS_SAMPLE_COUNT),
                                            verbose=False)
        return [float(o["close"].iloc[int(c.KRONOS_PRED_LEN) - 1]) for o in outs]

    def busy(self):
        return self._running is not None and not self._running.done()

    def evaluate(self, store, direction):
        c = self.cfg
        if not self.ready:
            return GateResult(reason="Kronos unavailable (%s)" % self.error)
        if self.busy():
            return GateResult(reason="Kronos busy (previous inference still running)")
        lookback = int(c.KRONOS_LOOKBACK)
        if len(store) < lookback:
            return GateResult(reason="Kronos needs %d futures candles, have %d" % (lookback, len(store)))
        x_df, x_ts = store.ohlcv_for_kronos(lookback)
        if x_df.isnull().values.any() or not np.isfinite(x_df.to_numpy(dtype=float)).all():
            return GateResult(reason="Kronos input has NaN/inf candles")
        y_ts = pd.Series(self.calendar.next_candle_starts(x_ts.iloc[-1].to_pydatetime(), int(c.KRONOS_PRED_LEN)))
        last = float(x_df["close"].iloc[-1])
        t0 = time.time()
        fut = self._pool.submit(self._predict, x_df, x_ts, y_ts)
        self._running = fut
        try:
            closes = fut.result(timeout=float(c.KRONOS_TIMEOUT_SECONDS))
        except cf.TimeoutError:
            return GateResult(elapsed=time.time() - t0,
                              reason="Kronos inference > %ss: no trade this candle" % c.KRONOS_TIMEOUT_SECONDS)
        except Exception as e:
            self._on_error("%s: %s" % (type(e).__name__, e))
            return GateResult(elapsed=time.time() - t0, reason="Kronos error: %s" % self.error)
        elapsed = time.time() - t0
        arr = np.asarray(closes, dtype=float)
        if arr.size == 0 or not np.isfinite(arr).all() or last <= 0:
            self._on_error("non-finite prediction")
            return GateResult(elapsed=elapsed, reason="Kronos error: non-finite prediction")
        moves = (arr - last) / last * 100.0
        up = int((moves > 0).sum())
        down = int((moves < 0).sum())
        agree = up if direction > 0 else down
        med = float(np.median(moves))
        ok_votes = agree >= int(c.KRONOS_MIN_AGREE)
        ok_move = direction * med >= float(c.KRONOS_MIN_MEDIAN_MOVE_PCT)
        passed = ok_votes and ok_move
        if passed:
            reason = "PASS"
        elif not ok_votes:
            reason = "only %d/%d paths agree" % (agree, arr.size)
        else:
            reason = "median move %+.3f%% below %.2f%%" % (med, c.KRONOS_MIN_MEDIAN_MOVE_PCT)
        return GateResult(True, passed, agree, int(arr.size), up, down, med, elapsed, reason,
                          [round(x, 2) for x in arr.tolist()])

    def evaluate_either(self, store):
        """Kronos as the only entry signal: (direction, GateResult). Bullish if enough paths end up
        with a large enough median rise, bearish for the mirror case, else (0, result)."""
        c = self.cfg
        r = self.evaluate(store, +1)
        if not r.ran or r.passed:
            return (1 if r.passed else 0), r
        bear_votes = r.down >= int(c.KRONOS_MIN_AGREE)
        bear_move = -r.median_move_pct >= float(c.KRONOS_MIN_MEDIAN_MOVE_PCT)
        if bear_votes and bear_move:
            return -1, GateResult(True, True, r.down, r.total, r.up, r.down, r.median_move_pct, r.elapsed,
                                  "PASS", r.closes)
        r.reason = "no direction: up %d / down %d of %d, median %+.3f%%" % (r.up, r.down, r.total,
                                                                             r.median_move_pct)
        return 0, r

    def _on_error(self, msg):
        log.critical("Kronos inference ERROR (%s)", msg)
        if self.cfg.KRONOS_ERROR_DISABLES_DAY:
            self.ready = False
            self.error = "inference error: %s" % msg
            log.critical("Kronos disabled for the rest of the run: NO NEW TRADES; positions still managed.")

    def shutdown(self):
        try:
            self._pool.shutdown(wait=False, cancel_futures=True)
        except Exception:
            pass
