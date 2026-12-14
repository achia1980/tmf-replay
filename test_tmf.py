from decimal import Decimal
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import tmf_paper as p

class Replay(unittest.TestCase):
    def test_demo_day_night_and_reconcile(self):
        bars, cal = p.demo()
        r = p.replay(bars, cal, fee="15")
        self.assertGreater(r["trade_count"], 0)
        self.assertEqual(set(t["session"] for t in r["trades"]), {"day", "night"})
        self.assertEqual(r["by_trade_date_ntd"].keys(), {"2026-12-08"})
        self.assertEqual(sum(map(Decimal, r["by_session_ntd"].values())), Decimal(r["net_ntd"]))
        for trade in r["trades"]:
            self.assertLess(p.stamp(trade["entry_time"]), p.stamp(trade["exit_time"]))

    def test_gap_can_exceed_limit_and_disables_next_session(self):
        bars, cal = p.demo()
        start = cal[0][0]
        bars = {t: (40000, 40000) if t < start + 20*p.MIN else (41000, 41000) for t in bars}
        # First signal is short after the eighth close, then a large adverse gap.
        for i in range(20):
            bars[start + i*p.MIN] = (40000-i, 40000-i)
        # Strong trend in the day would normally trigger a new signal.
        for i in range(20):
            t = cal[1][0] + i*p.MIN
            bars[t] = (41000+i, 41000+i)
        r = p.replay(bars, cal, fee=15)
        self.assertLess(Decimal(r["net_ntd"]), -2000)
        self.assertEqual(r["locked_trade_dates"], ["2026-12-08"])
        self.assertEqual(r["trades"][0]["entry_time"], (start + 8*p.MIN).isoformat())
        self.assertEqual(r["trades"][0]["reason"], "daily_limit")
        self.assertTrue(all(x["session"] == "night" for x in r["trades"]))

    def test_missing_bar(self):
        bars, cal = p.demo()
        del bars[cal[0][0]]
        with self.assertRaisesRegex(ValueError, "missing 1-minute"):
            p.replay(bars, cal, fee=15)

    def test_day_expiry_close(self):
        data = [{"start":"2026-12-16T08:45+08:00","end":"2026-12-16T13:30+08:00",
                 "trade_date":"2026-12-16","session":"day"}]
        with tempfile.TemporaryDirectory() as folder:
            f = Path(folder) / "calendar.json"
            f.write_text(json.dumps(data))
            self.assertEqual(p.sessions(f)[0][1].hour, 13)
            self.assertEqual(p.sessions(f)[0][1].minute, 30)

    def test_cli_demo(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "report.json"
            subprocess.run([sys.executable, "tmf_paper.py", "--demo", "--output", str(file)], check=True)
            report = json.loads(file.read_text(encoding="utf-8"))
            self.assertEqual(report["input"], "synthetic_demo")
            self.assertGreater(report["trade_count"], 0)

if __name__ == "__main__":
    unittest.main()
