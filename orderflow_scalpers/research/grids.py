"""research/grids.py - named parameter grids for research/grid.py (each: base params, base rules, grid, split)."""

MOM = {"responsive": False, "initiative": False, "momentum": True}


def get(name):
    g = GRIDS[name]
    return g["p"], g.get("rules", {}), g["grid"], g.get("split", 20220101)


GRIDS = {
    "momentum1": {
        "p": dict(MOM),
        "grid": {
            "m_z_min": [0.5, 1.0],
            "m_cvd_min": [0.0, 0.05],
            "m_rr": [0.7, 1.0, 1.5],
            "rule.time_stop": [30, 60],
        },
    },
    "momentum2": {
        "p": dict(MOM),
        "grid": {
            "m_pullback": ["none", "ret3", "vwapzone"],
            "m_stop": ["candle", "vwap"],
            "m_rr": [0.7, 1.0],
            "rule.time_stop": [45],
        },
    },
}

GRIDS["momentum3"] = {
    "p": dict(MOM, m_stop="vwap", stop_min_atr=0.8, stop_max_atr=2.5, stop_buf_atr=0.1, m_z_min=1.0,
              m_cvd_min=0.05),
    "rules": {"max_trades": 2},
    "grid": {
        "m_rr": [0.75, 1.0, 1.5],
        "rule.time_stop": [45, 75],
        "rule.entry_end": [13 * 60 + 30, 14 * 60 + 30],
        "rule.itm": [0, 2],
    },
}

STRONG = dict(MOM, m_stop="vwap", stop_min_atr=0.8, stop_max_atr=2.5, stop_buf_atr=0.1, m_z_min=1.0,
              m_cvd_min=0.05, m_slope_min=0.3)

GRIDS["sell1"] = {
    "p": dict(STRONG),
    "rules": {"max_trades": 2, "mode": "sell"},
    "grid": {
        "rule.on_min": [0, 125],
        "m_rr": [0.75, 1.5],
        "rule.time_stop": [45, 75],
        "rule.wing": [0, 6],
    },
}

GRIDS["buy_vs_sell"] = {
    "p": dict(STRONG),
    "rules": {"max_trades": 2, "on_min": 125, "time_stop": 60},
    "grid": {
        "rule.mode": ["buy", "sell"],
        "m_rr": [1.0, 3.0],
        "m_z_min": [0.5, 1.0],
    },
}
