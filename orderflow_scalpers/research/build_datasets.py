"""
research/build_datasets.py - deduplicated 1-minute datasets (.npz) from a public intraday archive of NSE / MCX
1-minute bars (https://github.com/aeron7/nifty-banknifty-intraday-data, a few GB; not part of this repository).

Usage: python3 -I research/build_datasets.py <archive_root> <out_dir>

Rows look like  SYM,YYYYMMDD,HH:MM,open,high,low,close,volume,oi  with HH:MM the END of the minute
(the NSE session's first bar is labelled 09:16). We store bars by their START minute (Dhan's convention),
keep regular-session minutes only, and deduplicate days that appear in several folders (daily folders and
monthly / yearly bundles) by keeping, per (day, minute), the row with the larger volume.
"""
import csv
import os
import sys
from collections import defaultdict
from multiprocessing import Pool

import numpy as np

ROOT, OUT = sys.argv[1], sys.argv[2]
os.makedirs(OUT, exist_ok=True)

INDEX_SYMS = {"NIFTY_F1", "BANKNIFTY_F1", "NIFTY", "BANKNIFTY", "INDIAVIX"}
CRUDE_SYMS = {"CRUDEOIL_F1", "CRUDEOILM_F1"}
NSE_START, NSE_END = 9 * 60 + 15, 15 * 60 + 30          # start minutes 09:15 .. 15:29
MCX_START, MCX_END = 9 * 60, 23 * 60 + 55                # start minutes 09:00 .. 23:54


def minute_of(hhmm):
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def parse_file(path):
    """-> list of (day, start_minute, o, h, l, c, v, oi) for regular-session minutes."""
    sym = os.path.basename(path)[:-4]
    mcx = sym in CRUDE_SYMS
    lo, hi = (MCX_START, MCX_END) if mcx else (NSE_START, NSE_END)
    rows = []
    try:
        with open(path, newline="") as f:
            for r in csv.reader(f):
                if len(r) < 8:
                    continue
                try:
                    start = minute_of(r[2]) - 1
                    if start < lo or start >= hi:
                        continue
                    day = int(r[1])
                    o, h, l, c = float(r[3]), float(r[4]), float(r[5]), float(r[6])
                    v = float(r[7])
                    oi = float(r[8]) if len(r) > 8 and r[8] else 0.0
                except ValueError:
                    continue
                if not (o > 0 and h > 0 and l > 0 and c > 0) or h < l:
                    continue
                rows.append((day, start, o, h, l, c, v, oi))
    except OSError:
        return sym, []
    return sym, rows


def main():
    years_index = {"2019", "2020", "2021", "2022", "2023"}
    years_crude = {"2018", "2019", "2020", "2021", "2022", "2023"}
    years_stock = {"2021", "2022", "2023"}
    # pass 1: find F&O stock names (cash file with a matching _F1 file in the same folder), 2021+
    stock_names = set()
    jobs = []
    for dp, dns, fns in os.walk(ROOT):
        if "/.git" in dp:
            continue
        rel = os.path.relpath(dp, ROOT)
        year = rel.split(os.sep)[0]
        names = {f[:-4] for f in fns if f.endswith(".txt")}
        if year in years_stock:
            for n in names:
                if n + "_F1" in names and not n.startswith(("NIFTY", "BANKNIFTY", "CNX", "INDIAVIX")):
                    stock_names.add(n)
        for n in names:
            if (n in INDEX_SYMS and year in years_index) or (n in CRUDE_SYMS and year in years_crude):
                jobs.append(os.path.join(dp, n + ".txt"))
    for dp, dns, fns in os.walk(ROOT):
        if "/.git" in dp:
            continue
        year = os.path.relpath(dp, ROOT).split(os.sep)[0]
        if year not in years_stock:
            continue
        for f in fns:
            if f.endswith(".txt") and f[:-4] in stock_names:
                jobs.append(os.path.join(dp, f))
    print(f"stocks found: {len(stock_names)}; files to parse: {len(jobs)}", flush=True)

    merged = defaultdict(dict)       # sym -> {(day, minute): row}
    with Pool(4) as pool:
        for i, (sym, rows) in enumerate(pool.imap_unordered(parse_file, jobs, chunksize=64)):
            d = merged[sym]
            for row in rows:
                k = (row[0], row[1])
                old = d.get(k)
                if old is None or row[6] > old[6]:
                    d[k] = row
            if i % 20000 == 0:
                print(f"  parsed {i}/{len(jobs)}", flush=True)

    os.makedirs(os.path.join(OUT, "stocks"), exist_ok=True)
    for sym, d in merged.items():
        if not d:
            continue
        arr = np.array(sorted(d.values()), dtype=np.float64)
        dest = os.path.join(OUT, "stocks" if sym in stock_names else "", sym.replace("&", "_") + ".npz")
        np.savez_compressed(dest, day=arr[:, 0].astype(np.int64), minute=arr[:, 1].astype(np.int64),
                            o=arr[:, 2], h=arr[:, 3], l=arr[:, 4], c=arr[:, 5], v=arr[:, 6], oi=arr[:, 7])
        ndays = len(np.unique(arr[:, 0]))
        if sym not in stock_names:
            print(f"{sym}: {len(arr)} bars, {ndays} days, {int(arr[0,0])} .. {int(arr[-1,0])}")
    print(f"stocks written: {sum(1 for s in merged if s in stock_names)}")


if __name__ == "__main__":
    main()
