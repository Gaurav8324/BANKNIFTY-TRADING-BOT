"""
Kronos gate tests.

* Voting / timeout / error handling with a stub predictor (always run).
* NumPy engine vs the official torch code on a small random-weight model
  (runs when torch is installed).
* Real weights (runs when they are found in ./weights or $KRONOS_WEIGHTS_PATH,
  e.g. after `python tools/download_weights.py`): parser vs safetensors, exact
  tokens, logits/decoder equivalence, and a full gate evaluation on 400 candles.
"""

import json
import os
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import data as D
import kronos_gate as KG
import kronos_numpy as kn
from conftest import ROOT, make_cfg


# ------------------------------------------------------------------ helpers
def synthetic_store(n=420, seed=7, day="2026-11-20"):
    rng = np.random.default_rng(seed)
    cal = D.Calendar([])
    starts = []
    t = datetime.fromisoformat(day + "T09:15:00")
    while len(starts) < n:
        starts.append(t)
        t = cal.next_candle_starts(t, 1)[0]
    close = 26000 * np.exp(rng.normal(0, 0.0012, n).cumsum())
    open_ = np.r_[close[0], close[:-1]]
    high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.0006, n)))
    low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.0006, n)))
    vol = rng.integers(20000, 300000, n).astype(float)
    store = D.CandleStore("fut")
    df = pd.DataFrame({"open": open_, "high": high, "low": low, "close": close, "volume": vol,
                       "oi": np.full(n, 1e7)}, index=pd.Index([int(D.epoch_from_ist(s)) for s in starts]))
    store.merge_api(df)
    return store


class StubPredictor:
    def __init__(self, closes, sleep=0.0, error=None):
        self.closes, self.sleep, self.error, self.calls = closes, sleep, error, []

    def predict_batch(self, df_list, x_ts, y_ts, pred_len, T, top_k, top_p, sample_count, verbose):
        self.calls.append(dict(n=len(df_list), y_ts=list(y_ts[0]), pred_len=pred_len, T=T, top_p=top_p,
                               sample_count=sample_count, rows=len(df_list[0])))
        if self.sleep:
            time.sleep(self.sleep)
        if self.error:
            raise self.error
        return [pd.DataFrame({"close": [0.0] * (pred_len - 1) + [c]}) for c in self.closes]


def stub_gate(closes, **kw):
    cfg = make_cfg(**kw.pop("cfg", {}))
    gate = KG.KronosGate(cfg, D.Calendar(cfg.NSE_HOLIDAYS))
    gate.predictor = StubPredictor(closes, **kw)
    gate.ready, gate.error, gate.engine = True, "", "stub"
    return gate


# ------------------------------------------------------------- voting logic
def test_gate_pass_needs_7_of_10_and_median_move():
    store = synthetic_store()
    last = float(store.tail(1)["close"].iloc[0])
    up = [last * (1 + m / 100) for m in (0.2, 0.15, 0.12, 0.3, 0.11, 0.18, 0.25, -0.1, -0.05, 0.4)]
    g = stub_gate(up)
    r = g.evaluate(store, +1)
    assert r.ran and r.passed and r.agree == 8 and r.total == 10 and r.median_move_pct >= 0.10
    call = g.predictor.calls[0]
    assert call["n"] == 10 and call["rows"] == 400 and call["pred_len"] == 3 and call["sample_count"] == 1
    assert call["T"] == 1.0 and call["top_p"] == 0.9
    # same paths seen from the bearish side fail
    r = stub_gate(up).evaluate(store, -1)
    assert r.ran and not r.passed and r.agree == 2 and "only 2/10" in r.reason


def test_gate_fails_on_small_median_move():
    store = synthetic_store()
    last = float(store.tail(1)["close"].iloc[0])
    small = [last * (1 + m / 100) for m in (0.05, 0.06, 0.04, 0.08, 0.07, 0.05, 0.09, 0.3, -0.1, -0.2)]
    r = stub_gate(small).evaluate(store, +1)
    assert r.ran and not r.passed and r.agree == 8 and "median move" in r.reason


def test_gate_y_timestamps_skip_to_next_session():
    store = synthetic_store(n=400)
    last_start = D.ist_from_epoch(store.last_start())
    g = stub_gate([1.0] * 10)
    g.evaluate(store, +1)
    y = g.predictor.calls[0]["y_ts"]
    expect = D.Calendar(g.cfg.NSE_HOLIDAYS).next_candle_starts(last_start, 3)
    assert [pd.Timestamp(t).to_pydatetime() for t in y] == expect
    assert all(D.parse_hhmm("09:15") <= t.time() <= D.parse_hhmm("15:25") for t in expect)


def test_gate_timeout_means_no_trade_but_stays_ready():
    store = synthetic_store()
    g = stub_gate([1.0] * 10, sleep=1.5, cfg={"KRONOS_TIMEOUT_SECONDS": 0.3})
    r = g.evaluate(store, +1)
    assert not r.ran and not r.passed and "no trade this candle" in r.reason and g.ready
    assert "busy" in g.evaluate(store, +1).reason            # previous inference still running
    time.sleep(1.5)
    g.shutdown()


def test_gate_error_disables_new_trades():
    store = synthetic_store()
    g = stub_gate([1.0] * 10, error=RuntimeError("boom"))
    r = g.evaluate(store, +1)
    assert not r.passed and "error" in r.reason and not g.ready
    assert "unavailable" in g.evaluate(store, +1).reason


def test_gate_needs_400_candles_and_finite_input():
    g = stub_gate([1.0] * 10)
    assert "needs 400" in g.evaluate(synthetic_store(n=300), +1).reason
    store = synthetic_store()
    store.df.iloc[-1, store.df.columns.get_loc("volume")] = np.nan
    assert "NaN" in g.evaluate(store, +1).reason


def test_gate_load_failure_blocks_trades(monkeypatch):
    cfg = make_cfg()
    gate = KG.KronosGate(cfg, D.Calendar([]))

    def fail(url, tries=3):
        raise IOError("download failed (HTTP 503)")

    monkeypatch.setattr(gate, "_http_get", fail)
    monkeypatch.setattr(KG, "LOCAL_WEIGHTS_READER", None)
    assert gate.load() is False and not gate.ready and "503" in gate.error
    assert "unavailable" in gate.evaluate(synthetic_store(), +1).reason


# ----------------------------------------------- numpy vs torch, random weights
try:
    import torch
    from model import Kronos, KronosTokenizer
except Exception:  # pragma: no cover - torch is optional (Dhan Cloud runs the NumPy engine)
    torch = None

TOK_CFG = dict(d_in=6, d_model=32, n_heads=4, ff_dim=64, n_enc_layers=3, n_dec_layers=3, ffn_dropout_p=0.0,
               attn_dropout_p=0.0, resid_dropout_p=0.0, s1_bits=4, s2_bits=4, beta=0.05, gamma0=1.0, gamma=1.1,
               zeta=0.05, group_size=4)
MDL_CFG = dict(s1_bits=4, s2_bits=4, n_layers=2, d_model=32, n_heads=4, ff_dim=64, ffn_dropout_p=0.0,
               attn_dropout_p=0.0, resid_dropout_p=0.0, token_dropout_p=0.0, learn_te=True)


def _series(n, seed=3):
    store = synthetic_store(n=n, seed=seed)
    x, ts = store.ohlcv_for_kronos(n)
    x = x.copy()
    x["amount"] = x["volume"] * x[["open", "high", "low", "close"]].mean(axis=1)
    arr = x.values.astype(np.float32)
    xn = np.clip((arr - arr.mean(0)) / (arr.std(0) + 1e-5), -5, 5).astype(np.float32)
    yts = pd.Series(D.Calendar([]).next_candle_starts(ts.iloc[-1].to_pydatetime(), 3))
    return xn, kn.calc_time_stamps(ts), kn.calc_time_stamps(yts)


def _compare(tok_t, mdl_t, tsd, tcfg, msd, mcfg, n=64, token_tol=0.0, logit_tol=1e-3):
    tok_n, mdl_n = kn.NumpyKronosTokenizer(tsd, tcfg), kn.NumpyKronos(msd, mcfg)
    xn, xst, yst = _series(n)
    with torch.no_grad():
        s1_t, s2_t = tok_t.encode(torch.from_numpy(xn)[None], half=True)
    s1_n, s2_n = tok_n.encode_half(xn)
    mism = float(np.mean(s1_t[0].numpy() != s1_n) + np.mean(s2_t[0].numpy() != s2_n)) / 2
    assert mism <= token_tol, "token mismatch rate %.4f" % mism
    s1, s2 = s1_t[0].numpy(), s2_t[0].numpy()             # same tokens into both models from here on
    stamp = torch.from_numpy(np.concatenate([xst, yst])[None])
    with torch.no_grad():
        l1_t, ctx_t = mdl_t.decode_s1(torch.from_numpy(s1)[None], torch.from_numpy(s2)[None], stamp[:, :n])
    ctx_n, _ = mdl_n.run(mdl_n.embed(s1[None], s2[None], np.concatenate([xst, yst])[None, :n]), 0)
    l1_n = mdl_n.proj_s1(ctx_n[:, -1])
    assert np.abs(l1_t[0, -1].numpy() - l1_n[0]).max() <= logit_tol * max(1.0, np.abs(l1_n).max())
    kxp, vxp = mdl_n.cross.kv(ctx_n[0])
    for c in np.argsort(-l1_n[0])[:3]:
        with torch.no_grad():
            l2_t = mdl_t.decode_s2(ctx_t, torch.tensor([[int(c)]]))[0, -1].numpy()
        l2_n = mdl_n.s2_logits(ctx_n[:, -1], np.array([c]), kxp, vxp)[0]
        assert np.abs(l2_t - l2_n).max() <= logit_tol * max(1.0, np.abs(l2_n).max())
    gen1 = np.random.default_rng(0).integers(0, 2 ** mcfg["s1_bits"], (2, 3))
    gen2 = np.random.default_rng(1).integers(0, 2 ** mcfg["s2_bits"], (2, 3))
    full1 = np.concatenate([np.repeat(s1[None], 2, 0), gen1], 1)
    full2 = np.concatenate([np.repeat(s2[None], 2, 0), gen2], 1)
    with torch.no_grad():
        zt = tok_t.decode([torch.from_numpy(full1), torch.from_numpy(full2)], half=True)[:, -3:].numpy()
    caches, _ = tok_n.decode_prefix(s1, s2)
    zn = tok_n.decode_new(gen1, gen2, n, caches)
    assert np.abs(zt - zn).max() <= logit_tol * max(1.0, np.abs(zn).max())


@pytest.mark.skipif(torch is None, reason="torch / vendored model not importable")
def test_numpy_engine_matches_torch_random_weights():
    torch.manual_seed(0)
    tok_t, mdl_t = KronosTokenizer(**TOK_CFG).eval(), Kronos(**MDL_CFG).eval()
    tsd = {k: v.detach().numpy().copy() for k, v in tok_t.state_dict().items()}
    msd = {k: v.detach().numpy().copy() for k, v in mdl_t.state_dict().items()}
    _compare(tok_t, mdl_t, tsd, TOK_CFG, msd, MDL_CFG, n=64, token_tol=0.02)


# -------------------------------------------------------------- real weights
def _weights_dir():
    for p in (os.environ.get("KRONOS_WEIGHTS_PATH"), str(ROOT / "weights")):
        if p and (Path(p) / "Kronos-small" / "model.safetensors").exists() and \
                (Path(p) / "Kronos-Tokenizer-base" / "model.safetensors").exists():
            return p
    return None


WEIGHTS = _weights_dir()
needs_weights = pytest.mark.skipif(WEIGHTS is None, reason="Kronos weights not downloaded (tools/download_weights.py)")


def _blob(name):
    d = Path(WEIGHTS) / name
    return (d / "model.safetensors").read_bytes(), json.loads((d / "config.json").read_text())


@needs_weights
def test_safetensors_parser_matches_reference():
    st = pytest.importorskip("safetensors.numpy")
    blob, _ = _blob("Kronos-Tokenizer-base")
    ours, ref = kn.load_safetensors_bytes(blob), st.load(blob)
    assert set(ours) == set(ref) and all(np.array_equal(ours[k], ref[k]) for k in ref)


@needs_weights
@pytest.mark.skipif(torch is None, reason="torch / vendored model not importable")
def test_numpy_engine_matches_torch_real_weights():
    tb, tcfg = _blob("Kronos-Tokenizer-base")
    mb, mcfg = _blob("Kronos-small")
    tsd, msd = kn.load_safetensors_bytes(tb), kn.load_safetensors_bytes(mb)
    tok_t = KronosTokenizer(**tcfg)
    tok_t.load_state_dict({k: torch.from_numpy(v.copy()) for k, v in tsd.items()}, strict=True)
    mdl_t = Kronos(**mcfg)
    mdl_t.load_state_dict({k: torch.from_numpy(v.copy()) for k, v in msd.items()}, strict=True)
    _compare(tok_t.eval(), mdl_t.eval(), tsd, tcfg, msd, mcfg, n=400, token_tol=0.0, logit_tol=1e-4)


@needs_weights
def test_gate_end_to_end_numpy_engine(monkeypatch):
    import weights_local
    monkeypatch.setattr(KG, "LOCAL_WEIGHTS_READER", weights_local.read_bytes)
    cfg = make_cfg(KRONOS_WEIGHTS_DIR=WEIGHTS, KRONOS_ENGINE="numpy", KRONOS_SEED=11)
    gate = KG.KronosGate(cfg, D.Calendar(cfg.NSE_HOLIDAYS))
    assert gate.load(), gate.error
    assert gate.engine == "numpy" and gate.sources["Kronos-small"].startswith("local")
    store = synthetic_store()
    r = gate.evaluate(store, +1)
    assert r.ran and r.total == 10 and r.up + r.down <= 10 and len(r.closes) == 10
    assert r.elapsed < cfg.KRONOS_TIMEOUT_SECONDS
    last = float(store.tail(1)["close"].iloc[0])
    assert all(abs(c / last - 1) < 0.05 for c in r.closes)        # sane magnitudes for 15 minutes
    gate.shutdown()
