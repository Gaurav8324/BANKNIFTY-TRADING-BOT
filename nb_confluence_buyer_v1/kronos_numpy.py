"""
kronos_numpy.py - NumPy-only inference port of Kronos (github.com/shiyu-coder/Kronos, MIT).

It reproduces, for inference only, the maths of the vendored reference code in
model/kronos.py and model/module.py:

  KronosTokenizer.encode(half=True) / decode(half=True)
  Kronos.decode_s1 / decode_s2 (8 causal RoPE blocks + dependency-aware layer)
  top-k / top-p sampling (sample_from_logits)
  auto_regressive_inference + KronosPredictor.predict_batch

Why it exists: Dhan Cloud installs packages only from public PyPI, where the
Linux torch wheel pulls several GB of CUDA libraries onto a 1 vCPU / 3 GB box.
This port needs only numpy. tests/test_kronos_equivalence.py checks it against
the official torch code (token ids identical, logits within ~1e-4).

Speed: predict_batch with the SAME input repeated N times (the strategy's 10
paths) shares one context. The context is encoded once and every path only
runs its own new tokens through a key/value cache. With causal attention this
gives the same numbers as recomputing everything, at a fraction of the cost.
If the window would slide past max_context, an exact no-cache path is used.
"""

import json
import math
import struct

import numpy as np

F32 = np.float32

_ST_DTYPES = {
    "F64": "<f8", "F32": "<f4", "F16": "<f2",
    "I64": "<i8", "I32": "<i4", "I16": "<i2", "I8": "i1",
    "U8": "u1", "BOOL": "?",
}


# --------------------------------------------------------------------------- #
# safetensors (tiny reader: 8-byte header length, JSON header, raw tensors)
# --------------------------------------------------------------------------- #
def load_safetensors_bytes(buf):
    """Parse a .safetensors blob held in memory into {name: np.ndarray}."""
    if len(buf) < 8:
        raise ValueError("safetensors blob too small")
    (n,) = struct.unpack_from("<Q", buf, 0)
    if n <= 0 or 8 + n > len(buf):
        raise ValueError("bad safetensors header length")
    header = json.loads(bytes(buf[8:8 + n]).decode("utf-8"))
    base = 8 + n
    out = {}
    for name, info in header.items():
        if name == "__metadata__":
            continue
        dt = info["dtype"]
        start, end = info["data_offsets"]
        shape = tuple(info["shape"])
        if dt == "BF16":
            raw = np.frombuffer(buf, dtype="<u2", count=(end - start) // 2, offset=base + start)
            arr = (raw.astype(np.uint32) << 16).view(np.float32)
        else:
            if dt not in _ST_DTYPES:
                raise ValueError("unsupported safetensors dtype %s" % dt)
            npdt = np.dtype(_ST_DTYPES[dt])
            arr = np.frombuffer(buf, dtype=npdt, count=(end - start) // npdt.itemsize,
                                offset=base + start)
        out[name] = arr.reshape(shape)
    return out


# --------------------------------------------------------------------------- #
# primitives (all float32, matching torch eval-mode semantics)
# --------------------------------------------------------------------------- #
def _f32(a):
    return np.ascontiguousarray(np.asarray(a, dtype=F32))


def _rmsnorm(x, w, eps=1e-5):
    ms = np.mean(x * x, axis=-1, keepdims=True)
    return (x / np.sqrt(ms + F32(eps))) * w


def _silu(x):
    # x * sigmoid(x), written with tanh so large negatives cannot overflow exp()
    return x * (F32(0.5) * (F32(1.0) + np.tanh(F32(0.5) * x)))


def _softmax(x, axis=-1):
    m = np.max(x, axis=axis, keepdims=True)
    m = np.where(np.isfinite(m), m, 0)
    e = np.exp(x - m)
    return e / np.sum(e, axis=axis, keepdims=True)


def _rot_half(x):
    h = x.shape[-1] // 2
    return np.concatenate([-x[..., h:], x[..., :h]], axis=-1)


class _RopeTable:
    def __init__(self, inv_freq, n=1024):
        self.inv_freq = _f32(inv_freq)
        self._build(n)

    def _build(self, n):
        t = np.arange(n, dtype=F32)
        freqs = np.outer(t, self.inv_freq).astype(F32)
        emb = np.concatenate([freqs, freqs], axis=-1)
        self.cos = np.cos(emb).astype(F32)
        self.sin = np.sin(emb).astype(F32)
        self.n = n

    def get(self, pos0, length):
        if pos0 + length > self.n:
            self._build(max(pos0 + length, 2 * self.n))
        return self.cos[pos0:pos0 + length], self.sin[pos0:pos0 + length]


class _Linear:
    __slots__ = ("wt", "b")

    def __init__(self, w, b=None):
        self.wt = _f32(np.asarray(w).T)          # torch Linear: y = x @ W.T + b
        self.b = None if b is None else _f32(b)

    def __call__(self, x):
        y = x @ self.wt
        if self.b is not None:
            y = y + self.b
        return y


class _Block:
    """TransformerBlock: x + Attn(RMSNorm(x)); x + SwiGLU(RMSNorm(x)); causal RoPE attention."""

    def __init__(self, sd, p, n_heads, max_len=1024):
        g = lambda k: sd[p + k]
        self.n1 = _f32(g("norm1.weight"))
        self.n2 = _f32(g("norm2.weight"))
        wq, wk, wv = g("self_attn.q_proj.weight"), g("self_attn.k_proj.weight"), g("self_attn.v_proj.weight")
        bq, bk, bv = g("self_attn.q_proj.bias"), g("self_attn.k_proj.bias"), g("self_attn.v_proj.bias")
        self.d = wq.shape[0]
        self.h = n_heads
        self.hd = self.d // n_heads
        self.qkv = _Linear(np.concatenate([wq, wk, wv], axis=0), np.concatenate([bq, bk, bv], axis=0))
        self.out = _Linear(g("self_attn.out_proj.weight"), g("self_attn.out_proj.bias"))
        w1, w3 = g("ffn.w1.weight"), g("ffn.w3.weight")
        self.ff = w1.shape[0]
        self.w13 = _Linear(np.concatenate([w1, w3], axis=0))
        self.w2 = _Linear(g("ffn.w2.weight"))
        self.rope = _RopeTable(g("self_attn.rotary.inv_freq"), max_len)
        self.scale = F32(1.0 / math.sqrt(self.hd))

    def forward(self, x, pos0, kp=None, vp=None, kc=None, vc=None):
        """x: [B, T, d] new tokens at positions pos0..pos0+T-1.

        kp, vp: shared prefix cache [H, P, hd] (visible to every new token).
        kc, vc: per-path cache [B, H, n, hd] (visible to every new token).
        New tokens attend causally among themselves.
        Returns (y, k_new, v_new) with k_new/v_new [B, H, T, hd] (post-RoPE).
        """
        B, T, _ = x.shape
        h, hd = self.h, self.hd
        a = _rmsnorm(x, self.n1)
        qkv = self.qkv(a).reshape(B, T, 3, h, hd).transpose(2, 0, 3, 1, 4)  # [3, B, H, T, hd]
        q, k, v = qkv[0], qkv[1], qkv[2]
        cos, sin = self.rope.get(pos0, T)
        q = q * cos + _rot_half(q) * sin
        k = k * cos + _rot_half(k) * sin
        q = q * self.scale

        parts_s, parts_v = [], []
        if kp is not None and kp.shape[1] > 0:
            parts_s.append(np.matmul(q, np.swapaxes(kp, -1, -2)[None]))      # [B,H,T,P]
            parts_v.append(("p", vp))
        if kc is not None and kc.shape[2] > 0:
            parts_s.append(np.matmul(q, np.swapaxes(kc, -1, -2)))            # [B,H,T,n]
            parts_v.append(("c", vc))
        s_new = np.matmul(q, np.swapaxes(k, -1, -2))                          # [B,H,T,T]
        if T > 1:
            mask = np.triu(np.ones((T, T), dtype=bool), 1)
            s_new = np.where(mask, F32(-np.inf), s_new)
        parts_s.append(s_new)
        parts_v.append(("n", v))
        s = np.concatenate(parts_s, axis=-1) if len(parts_s) > 1 else parts_s[0]
        p = _softmax(s).astype(F32)

        o = None
        off = 0
        for kind, vv in parts_v:
            n = vv.shape[-2]
            pp = p[..., off:off + n]
            term = np.matmul(pp, vv[None] if kind == "p" else vv)
            o = term if o is None else o + term
            off += n
        o = o.transpose(0, 2, 1, 3).reshape(B, T, self.d)
        x = x + self.out(o)
        hmid = self.w13(_rmsnorm(x, self.n2))
        x = x + self.w2(_silu(hmid[..., :self.ff]) * hmid[..., self.ff:])
        return x, k, v


class _CrossAttn:
    """MultiHeadCrossAttentionWithRoPE in eval mode with a 1-token query.

    RoPE there is built for q_len == 1, i.e. position 0, so it is the identity
    for q and k; attention is non-causal.
    """

    def __init__(self, sd, p, n_heads):
        g = lambda k: sd[p + k]
        self.q = _Linear(g("q_proj.weight"), g("q_proj.bias"))
        self.k = _Linear(g("k_proj.weight"), g("k_proj.bias"))
        self.v = _Linear(g("v_proj.weight"), g("v_proj.bias"))
        self.out = _Linear(g("out_proj.weight"), g("out_proj.bias"))
        self.d = g("q_proj.weight").shape[0]
        self.h = n_heads
        self.hd = self.d // n_heads
        self.scale = F32(1.0 / math.sqrt(self.hd))

    def kv(self, ctx):
        """ctx [..., L, d] -> (K, V) each [..., H, L, hd]."""
        lead = ctx.shape[:-2]
        L = ctx.shape[-2]
        k = self.k(ctx).reshape(lead + (L, self.h, self.hd))
        v = self.v(ctx).reshape(lead + (L, self.h, self.hd))
        return np.swapaxes(k, -2, -3), np.swapaxes(v, -2, -3)

    def attend(self, query, kp, vp, kc=None, vc=None):
        """query [B, d]; kp/vp shared [H, P, hd]; kc/vc per path [B, H, n, hd]."""
        B = query.shape[0]
        q = (self.q(query) * self.scale).reshape(B, self.h, 1, self.hd)
        ss = []
        if kp is not None and kp.shape[-2] > 0:
            ss.append(np.matmul(q, np.swapaxes(kp, -1, -2)[None]))
        if kc is not None and kc.shape[-2] > 0:
            ss.append(np.matmul(q, np.swapaxes(kc, -1, -2)))
        s = np.concatenate(ss, axis=-1) if len(ss) > 1 else ss[0]
        p = _softmax(s).astype(F32)
        o = None
        off = 0
        if kp is not None and kp.shape[-2] > 0:
            n = kp.shape[-2]
            o = np.matmul(p[..., off:off + n], vp[None])
            off += n
        if kc is not None and kc.shape[-2] > 0:
            n = kc.shape[-2]
            t = np.matmul(p[..., off:off + n], vc)
            o = t if o is None else o + t
        return self.out(o.reshape(B, self.d))


# --------------------------------------------------------------------------- #
# Tokenizer
# --------------------------------------------------------------------------- #
class NumpyKronosTokenizer:
    def __init__(self, sd, cfg, max_len=1024):
        self.cfg = dict(cfg)
        self.s1_bits = int(cfg["s1_bits"])
        self.s2_bits = int(cfg["s2_bits"])
        self.codebook_dim = self.s1_bits + self.s2_bits
        nh = int(cfg["n_heads"])
        self.embed = _Linear(sd["embed.weight"], sd["embed.bias"])
        self.head = _Linear(sd["head.weight"], sd["head.bias"])
        self.quant_embed = _Linear(sd["quant_embed.weight"], sd["quant_embed.bias"])
        self.post_quant_embed = _Linear(sd["post_quant_embed.weight"], sd["post_quant_embed.bias"])
        self.encoder = [_Block(sd, "encoder.%d." % i, nh, max_len) for i in range(int(cfg["n_enc_layers"]) - 1)]
        self.decoder = [_Block(sd, "decoder.%d." % i, nh, max_len) for i in range(int(cfg["n_dec_layers"]) - 1)]
        self.q_scale = F32(1.0 / math.sqrt(self.codebook_dim))

    def encode_half(self, x):
        """x [L, d_in] normalised+clipped -> (s1_ids [L], s2_ids [L]) int64."""
        z = self.embed(_f32(x))[None]
        for blk in self.encoder:
            z, _, _ = blk.forward(z, 0)
        z = self.quant_embed(z)[0]                       # [L, codebook]
        bits = (z > 0).astype(np.int64)                  # sign of the BSQ code
        w1 = (1 << np.arange(self.s1_bits, dtype=np.int64))
        w2 = (1 << np.arange(self.s2_bits, dtype=np.int64))
        s1 = (bits[:, :self.s1_bits] * w1).sum(-1)
        s2 = (bits[:, self.s1_bits:] * w2).sum(-1)
        return s1, s2

    def _bits(self, s1, s2):
        m1 = (1 << np.arange(self.s1_bits, dtype=np.int64))
        m2 = (1 << np.arange(self.s2_bits, dtype=np.int64))
        b1 = (np.asarray(s1)[..., None] & m1) != 0
        b2 = (np.asarray(s2)[..., None] & m2) != 0
        b = np.concatenate([b1, b2], axis=-1).astype(F32) * F32(2) - F32(1)
        return b * self.q_scale

    def decode_prefix(self, s1, s2):
        """Run the decoder on shared tokens [P]; returns per-block (K, V) caches."""
        z = self.post_quant_embed(self._bits(s1, s2))[None]
        caches = []
        for blk in self.decoder:
            z, k, v = blk.forward(z, 0)
            caches.append((k[0], v[0]))
        return caches, self.head(z[0])

    def decode_new(self, s1, s2, pos0, caches):
        """New tokens [B, T] at positions pos0.. on top of a shared prefix cache."""
        z = self.post_quant_embed(self._bits(s1, s2))
        for blk, (kp, vp) in zip(self.decoder, caches):
            z, _, _ = blk.forward(z, pos0, kp, vp)
        return self.head(z)                              # [B, T, d_in]

    def decode_full(self, s1, s2):
        z = self.post_quant_embed(self._bits(s1, s2))[None]
        for blk in self.decoder:
            z, _, _ = blk.forward(z, 0)
        return self.head(z[0])


# --------------------------------------------------------------------------- #
# Kronos model
# --------------------------------------------------------------------------- #
class NumpyKronos:
    def __init__(self, sd, cfg, max_len=1024):
        self.cfg = dict(cfg)
        self.d = int(cfg["d_model"])
        self.s1_bits = int(cfg["s1_bits"])
        self.s2_bits = int(cfg["s2_bits"])
        nh = int(cfg["n_heads"])
        self.emb_s1 = _f32(sd["embedding.emb_s1.weight"])
        self.emb_s2 = _f32(sd["embedding.emb_s2.weight"])
        self.fusion = _Linear(sd["embedding.fusion_proj.weight"], sd["embedding.fusion_proj.bias"])
        self.sqrt_d = F32(math.sqrt(self.d))

        def te(name):
            for key in ("time_emb.%s.weight" % name, "time_emb.%s.emb.weight" % name):
                if key in sd:
                    return _f32(sd[key])
            raise KeyError("time embedding %s missing" % name)

        self.t_min, self.t_hour, self.t_wd = te("minute_embed"), te("hour_embed"), te("weekday_embed")
        self.t_day, self.t_mon = te("day_embed"), te("month_embed")
        self.blocks = [_Block(sd, "transformer.%d." % i, nh, max_len) for i in range(int(cfg["n_layers"]))]
        self.norm = _f32(sd["norm.weight"])
        self.dep_norm = _f32(sd["dep_layer.norm.weight"])
        dep_heads = self.d // (sd["dep_layer.cross_attn.rotary.inv_freq"].shape[0] * 2)
        self.cross = _CrossAttn(sd, "dep_layer.cross_attn.", dep_heads)
        self.proj_s1 = _Linear(sd["head.proj_s1.weight"], sd["head.proj_s1.bias"])
        self.proj_s2 = _Linear(sd["head.proj_s2.weight"], sd["head.proj_s2.bias"])

    def embed(self, s1, s2, stamp):
        """s1/s2 int [..., L]; stamp [..., L, 5] (minute, hour, weekday, day, month)."""
        e = np.concatenate([self.emb_s1[s1] * self.sqrt_d, self.emb_s2[s2] * self.sqrt_d], axis=-1)
        x = self.fusion(e)
        st = np.asarray(stamp).astype(np.int64)          # torch .long() truncates
        x = x + (self.t_hour[st[..., 1]] + self.t_wd[st[..., 2]] + self.t_day[st[..., 3]]
                 + self.t_mon[st[..., 4]] + self.t_min[st[..., 0]])
        return x.astype(F32)

    def run(self, x, pos0, caches=None):
        """x [B, T, d]; caches: per block dict(kp, vp, kc, vc) or None. Returns (ctx, new_kv)."""
        new_kv = []
        for i, blk in enumerate(self.blocks):
            c = caches[i] if caches is not None else {}
            x, k, v = blk.forward(x, pos0, c.get("kp"), c.get("vp"), c.get("kc"), c.get("vc"))
            new_kv.append((k, v))
        return _rmsnorm(x, self.norm), new_kv

    def s2_logits(self, ctx_last, s1_ids, kxp, vxp, kxc=None, vxc=None):
        sib = self.emb_s1[s1_ids]                        # decode_s2: emb_s1 (unscaled)
        att = self.cross.attend(sib, kxp, vxp, kxc, vxc)
        x2 = _rmsnorm(ctx_last + att, self.dep_norm)
        return self.proj_s2(x2)


# --------------------------------------------------------------------------- #
# sampling (same rules as sample_from_logits / top_k_top_p_filtering)
# --------------------------------------------------------------------------- #
def sample_tokens(logits, rng, temperature=1.0, top_k=0, top_p=0.9):
    x = np.asarray(logits, dtype=np.float64) / float(temperature)
    if x.ndim == 1:
        x = x[None]
    if top_k and top_k > 0:
        k = min(max(int(top_k), 1), x.shape[-1])
        kth = np.sort(x, axis=-1)[:, -k][:, None]
        x = np.where(x < kth, -np.inf, x)
    elif top_p is not None and top_p < 1.0:
        order = np.argsort(-x, axis=-1, kind="stable")
        xs = np.take_along_axis(x, order, axis=-1)
        cum = np.cumsum(_softmax(xs), axis=-1)
        remove = cum > top_p
        remove[:, 1:] = remove[:, :-1].copy()
        remove[:, 0] = False
        xs = np.where(remove, -np.inf, xs)
        x = np.empty_like(xs)
        np.put_along_axis(x, order, xs, axis=-1)
    p = _softmax(x)
    c = np.cumsum(p, axis=-1)
    u = rng.random(x.shape[0])[:, None] * c[:, -1:]
    idx = (c < u).sum(axis=-1)
    return np.minimum(idx, x.shape[-1] - 1).astype(np.int64)


# --------------------------------------------------------------------------- #
# predictor
# --------------------------------------------------------------------------- #
def calc_time_stamps(ts):
    """ts: pandas Series/DatetimeIndex -> float32 [L, 5] (minute, hour, weekday, day, month)."""
    import pandas as pd
    t = pd.Series(pd.to_datetime(ts)).reset_index(drop=True)
    return np.stack([t.dt.minute, t.dt.hour, t.dt.weekday, t.dt.day, t.dt.month], axis=1).astype(F32)


class NumpyKronosPredictor:
    """Drop-in for KronosPredictor.predict_batch on CPU without torch."""

    price_cols = ["open", "high", "low", "close"]
    vol_col = "volume"
    amt_col = "amount"

    def __init__(self, model, tokenizer, max_context=512, clip=5, seed=None):
        self.model = model
        self.tokenizer = tokenizer
        self.max_context = int(max_context)
        self.clip = float(clip)
        self.rng = np.random.default_rng(seed)

    # -- core: N sampled paths from ONE normalised series ------------------- #
    def generate_paths(self, x_norm, x_stamp, y_stamp, pred_len, n_paths,
                       T=1.0, top_k=0, top_p=0.9):
        x = np.clip(_f32(x_norm), -self.clip, self.clip)
        s1, s2 = self.tokenizer.encode_half(x)
        P = len(s1)
        full_stamp = np.concatenate([_f32(x_stamp), _f32(y_stamp)], axis=0)
        if P + pred_len <= self.max_context:
            gen1, gen2 = self._paths_cached(s1, s2, full_stamp, P, pred_len, n_paths, T, top_k, top_p)
            caches, _ = self.tokenizer.decode_prefix(s1, s2)
            out = self.tokenizer.decode_new(gen1, gen2, P, caches)       # [N, pred_len, 6]
            return out
        return self._paths_exact(s1, s2, full_stamp, P, pred_len, n_paths, T, top_k, top_p)

    def _paths_cached(self, s1, s2, full_stamp, P, pred_len, N, T, top_k, top_p):
        m = self.model
        x = m.embed(s1[None], s2[None], full_stamp[None, :P])
        ctx, kv = m.run(x, 0)                                             # ctx [1, P, d]
        caches = [{"kp": k[0], "vp": v[0], "kc": None, "vc": None} for k, v in kv]
        kxp, vxp = m.cross.kv(ctx[0])                                     # [H, P, hd]
        kxc = vxc = None
        ctx_last = np.repeat(ctx[:, -1], N, axis=0)                       # [N, d]
        gen1 = np.zeros((N, pred_len), dtype=np.int64)
        gen2 = np.zeros((N, pred_len), dtype=np.int64)
        for i in range(pred_len):
            if i > 0:
                stamp = np.repeat(full_stamp[None, P + i - 1:P + i], N, axis=0)
                xi = m.embed(gen1[:, i - 1:i], gen2[:, i - 1:i], stamp)   # [N, 1, d]
                ci, kvi = m.run(xi, P + i - 1, caches)
                for c, (k, v) in zip(caches, kvi):
                    c["kc"] = k if c["kc"] is None else np.concatenate([c["kc"], k], axis=2)
                    c["vc"] = v if c["vc"] is None else np.concatenate([c["vc"], v], axis=2)
                ctx_last = ci[:, -1]
                kn, vn = m.cross.kv(ci)                                   # [N, H, 1, hd]
                kxc = kn if kxc is None else np.concatenate([kxc, kn], axis=2)
                vxc = vn if vxc is None else np.concatenate([vxc, vn], axis=2)
            l1 = m.proj_s1(ctx_last)
            t1 = sample_tokens(l1, self.rng, T, top_k, top_p)
            l2 = m.s2_logits(ctx_last, t1, kxp, vxp, kxc, vxc)
            t2 = sample_tokens(l2, self.rng, T, top_k, top_p)
            gen1[:, i], gen2[:, i] = t1, t2
        return gen1, gen2

    def _paths_exact(self, s1, s2, full_stamp, P, pred_len, N, T, top_k, top_p):
        """Reference-style recompute (used only when the context window slides)."""
        m = self.model
        mc = self.max_context
        outs = []
        for _ in range(N):
            t1s, t2s = list(s1), list(s2)
            for i in range(pred_len):
                cur = P + i
                st = max(0, cur - mc)
                a1 = np.asarray(t1s[st:cur])[None]
                a2 = np.asarray(t2s[st:cur])[None]
                ctx, _ = m.run(m.embed(a1, a2, full_stamp[None, st:cur]), 0)
                kxp, vxp = m.cross.kv(ctx[0])
                last = ctx[:, -1]
                n1 = sample_tokens(m.proj_s1(last), self.rng, T, top_k, top_p)
                n2 = sample_tokens(m.s2_logits(last, n1, kxp, vxp), self.rng, T, top_k, top_p)
                t1s.append(int(n1[0]))
                t2s.append(int(n2[0]))
            tot = P + pred_len
            st = max(0, tot - mc)
            z = self.tokenizer.decode_full(np.asarray(t1s[st:tot]), np.asarray(t2s[st:tot]))
            outs.append(z[-pred_len:])
        return np.stack(outs, axis=0)

    # -- KronosPredictor.predict_batch-compatible wrapper --------------------- #
    def _prep(self, df):
        df = df.copy()
        if self.vol_col not in df.columns:
            df[self.vol_col] = 0.0
            df[self.amt_col] = 0.0
        if self.amt_col not in df.columns and self.vol_col in df.columns:
            df[self.amt_col] = df[self.vol_col] * df[self.price_cols].mean(axis=1)
        cols = self.price_cols + [self.vol_col, self.amt_col]
        if df[cols].isnull().values.any():
            raise ValueError("Input DataFrame contains NaN values in price or volume columns.")
        return df[cols].values.astype(np.float32)

    def predict_batch(self, df_list, x_timestamp_list, y_timestamp_list, pred_len,
                      T=1.0, top_k=0, top_p=0.9, sample_count=1, verbose=False):
        import pandas as pd
        if not (len(df_list) == len(x_timestamp_list) == len(y_timestamp_list)):
            raise ValueError("df_list, x_timestamp_list, y_timestamp_list must have consistent lengths.")
        n = len(df_list)
        sample_count = max(1, int(sample_count))
        prepared = []
        for i in range(n):
            x = self._prep(df_list[i])
            xs = calc_time_stamps(x_timestamp_list[i])
            ys = calc_time_stamps(y_timestamp_list[i])
            if x.shape[0] != xs.shape[0]:
                raise ValueError("x and x_timestamp lengths differ at index %d" % i)
            if ys.shape[0] != pred_len:
                raise ValueError("y_timestamp length must equal pred_len at index %d" % i)
            prepared.append((x, xs, ys))
        # group identical series so they share one context (the strategy's 10 paths)
        groups = []
        for i, (x, xs, ys) in enumerate(prepared):
            for g in groups:
                gx, gxs, gys = prepared[g[0]]
                if gx.shape == x.shape and np.array_equal(gx, x) and np.array_equal(gxs, xs) \
                        and np.array_equal(gys, ys):
                    g.append(i)
                    break
            else:
                groups.append([i])
        results = [None] * n
        for g in groups:
            x, xs, ys = prepared[g[0]]
            mean, std = np.mean(x, axis=0), np.std(x, axis=0)
            xn = np.clip((x - mean) / (std + 1e-5), -self.clip, self.clip)
            raw = self.generate_paths(xn, xs, ys, pred_len, len(g) * sample_count, T, top_k, top_p)
            raw = raw.reshape(len(g), sample_count, pred_len, raw.shape[-1]).mean(axis=1)
            for j, idx in enumerate(g):
                pred = raw[j] * (std + 1e-5) + mean
                results[idx] = pd.DataFrame(pred, columns=self.price_cols + [self.vol_col, self.amt_col],
                                            index=y_timestamp_list[idx])
        return results


def build_numpy_predictor(model_sd, model_cfg, tok_sd, tok_cfg, max_context=512, clip=5, seed=None):
    tok = NumpyKronosTokenizer(tok_sd, tok_cfg)
    mdl = NumpyKronos(model_sd, model_cfg)
    return NumpyKronosPredictor(mdl, tok, max_context=max_context, clip=clip, seed=seed)
