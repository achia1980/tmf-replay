#!/usr/bin/env python3
"""Offline TMF 1-minute bar replay. No network or order endpoints."""
import argparse
import csv
from collections import defaultdict, deque
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
import json
from pathlib import Path

TW = timezone(timedelta(hours=8))
MIN = timedelta(minutes=1)
MULT = 10
TAX = Decimal("0.00002")

def stamp(value):
    t = datetime.fromisoformat(value)
    if t.utcoffset() != timedelta(hours=8) or t.second or t.microsecond:
        raise ValueError("timestamps must be minute-aligned ISO 8601 with +08:00")
    return t

def prices(path):
    result = {}
    with open(path, encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            t = stamp(row["timestamp"])
            o, c = int(row["open"]), int(row["close"])
            if t in result or min(o, c) < 1:
                raise ValueError(f"duplicate or invalid bar: {t}")
            result[t] = (o, c)
    return result

def sessions(path):
    result = []
    for spec in json.loads(Path(path).read_text(encoding="utf-8")):
        start, end = stamp(spec["start"]), stamp(spec["end"])
        td, side = date.fromisoformat(spec["trade_date"]), spec["session"]
        if side == "day":
            valid = (start.date() == end.date() == td
                     and start.strftime("%H:%M") == "08:45"
                     and end.strftime("%H:%M") in ("13:45", "13:30"))
        elif side == "night":
            valid = (start.date() < td and end.date() == start.date() + timedelta(days=1)
                     and start.strftime("%H:%M") == "15:00"
                     and end.strftime("%H:%M") == "05:00")
        else:
            valid = False
        if not valid:
            raise ValueError(f"invalid session: {spec}")
        result.append((start, end, td, side))
    result.sort()
    if not result:
        raise ValueError("empty session calendar")
    seen = set()
    for i, (start, end, td, side) in enumerate(result):
        if (td, side) in seen or (i and (start < result[i-1][1] or td < result[i-1][2])):
            raise ValueError("duplicate, overlapping, or out-of-order trading sessions")
        seen.add((td, side))
    return result

def nt(v):
    return Decimal(v).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)

def replay(bars, windows, fee, slip=1, max_loss=2000, stop=30, take=50,
           fast=3, slow=8, initial=100000):
    fee = Decimal(str(fee))
    if (not fee.is_finite() or fee < 0 or slip < 0 or min(max_loss, stop, take, initial, fast) <= 0
            or not fast < slow):
        raise ValueError("invalid model parameters")
    daily = defaultdict(lambda: Decimal(0))
    split = dict(day=Decimal(0), night=Decimal(0))
    locked, trades = set(), []
    balance = peak = Decimal(initial)
    max_drawdown = Decimal(0)

    def cost(fill):
        return fee + nt(fill * MULT * TAX)

    used = set()
    for start, end, td, session in windows:
        pos, pending_entry, pending_exit = None, 0, None
        hist, prev = deque(maxlen=slow), 0
        t = start

        def exit_trade(raw, when, reason):
            nonlocal pos, balance, peak, max_drawdown
            entry_time, direction, entry_fill = pos
            fill = raw - direction * slip
            pnl = nt((fill - entry_fill) * direction * MULT - cost(entry_fill) - cost(fill))
            daily[td] += pnl
            split[session] += pnl
            balance += pnl
            peak = max(peak, balance)
            max_drawdown = max(max_drawdown, peak - balance)
            if daily[td] <= -max_loss or reason == "daily_limit":
                locked.add(td)
            trades.append(dict(trade_date=str(td), session=session,
                               side="long" if direction > 0 else "short", qty=1,
                               entry_time=entry_time.isoformat(), entry_fill=entry_fill,
                               exit_time=when.isoformat(), exit_fill=fill,
                               net_ntd=str(pnl), reason=reason))
            pos = None

        while t < end:
            if t not in bars:
                raise ValueError(f"missing 1-minute bar: {t.isoformat()}; replay stopped")
            used.add(t)
            op, close = bars[t]
            if min(op, close) <= slip:
                raise ValueError(f"price not valid under slippage: {t.isoformat()}")
            last = t + MIN == end
            if pending_exit:
                exit_trade(op, t, pending_exit)
                pending_exit = None
            if pending_entry and not last and td not in locked:
                fill = op + pending_entry * slip
                # Pre-trade risk estimate at the stop; gaps can exceed this estimate.
                estimate = stop * MULT + 2 * slip * MULT + 2 * cost(fill + stop + slip)
                if daily[td] - estimate >= -max_loss and balance > estimate:
                    pos = (t, pending_entry, fill)
            pending_entry = 0
            hist.append(close)
            signal = 0
            if len(hist) == slow:
                spread = sum(list(hist)[-fast:]) * slow - sum(hist) * fast
                sign = (spread > 0) - (spread < 0)
                if sign and sign != prev:
                    signal = sign
                if sign:
                    prev = sign

            if pos:
                _, direction, entry = pos
                mark = close - direction * slip
                accrued = (mark - entry) * direction * MULT - cost(entry) - cost(mark)
                hit_limit = daily[td] + accrued <= -max_loss
                if hit_limit:
                    locked.add(td)
                change = (close - entry) * direction
                reason = ("daily_limit" if hit_limit else "stop" if change <= -stop else
                          "target" if change >= take else "reversal" if signal == -direction else None)
                if last:
                    exit_trade(close, end, "daily_limit" if hit_limit else "session_end")
                else:
                    pending_exit = reason
            elif not last and td not in locked and t + MIN < end - MIN:
                pending_entry = signal
            t += MIN

    if used != bars.keys():
        raise ValueError("input contains bars outside the supplied sessions")
    return dict(start_ntd=str(initial), end_ntd=str(nt(balance)),
                net_ntd=str(nt(balance - initial)), trade_count=len(trades),
                max_realized_drawdown_ntd=str(nt(max_drawdown)),
                by_session_ntd={k: str(nt(v)) for k, v in split.items()},
                by_trade_date_ntd={str(k): str(nt(v)) for k, v in daily.items()},
                locked_trade_dates=sorted(map(str, locked)), trades=trades)

def demo():
    windows = [
        (stamp("2026-12-07T15:00+08:00"), stamp("2026-12-08T05:00+08:00"), date(2026,12,8), "night"),
        (stamp("2026-12-08T08:45+08:00"), stamp("2026-12-08T13:45+08:00"), date(2026,12,8), "day"),
    ]
    bars = {}
    for start, end, _, side in windows:
        for i in range((end - start) // MIN):
            sequence = i % 72
            delta = sequence * 4 if sequence < 36 else (72 - sequence) * 4
            if i >= 350:
                delta = ((i % 4) - 2) * 12
            p = 40000 + (delta if side == "day" else -delta)
            bars[start + MIN * i] = (p, p + 1)
    return bars, windows

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--bars", help="CSV: timestamp,open,close")
    ap.add_argument("--calendar", help="JSON: start,end,trade_date,session")
    ap.add_argument("--fee", type=Decimal, help="broker fee in NTD per side; required for your data")
    ap.add_argument("--slippage", type=int, default=1)
    ap.add_argument("--output", help="save JSON report; otherwise print")
    args = ap.parse_args()
    try:
        if args.demo:
            if args.bars or args.calendar:
                ap.error("--demo cannot be combined with --bars or --calendar")
            bars, cal = demo()
        else:
            if not args.bars or not args.calendar or args.fee is None:
                ap.error("provide --bars, --calendar, and --fee; or use --demo")
            bars, cal = prices(args.bars), sessions(args.calendar)
        report = replay(bars, cal, fee=args.fee if args.fee is not None else 15, slip=args.slippage)
        report["input"] = "synthetic_demo" if args.demo else "user_supplied_bars"
        contents = json.dumps(report, ensure_ascii=False, indent=2)
        if args.output:
            Path(args.output).write_text(contents + "\n", encoding="utf-8")
        else:
            print(contents)
    except (KeyError, ValueError, OSError, ArithmeticError) as error:
        ap.exit(2, f"Replay aborted: {error}\n")

if __name__ == "__main__":
    main()
