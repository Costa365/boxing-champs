import datetime
import unittest

from bs4 import BeautifulSoup

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from app import fights
from app.fights import fight_groups
from app.main import templates


class FightTests(unittest.TestCase):
    today = datetime.date(2026, 12, 18)

    def bout(self, offset, result=None):
        day = self.today + datetime.timedelta(days=offset)
        return dict(date=day.isoformat(), matchup="A vs. B", title="WBC · Lightweight",
                    source="https://example.org/fight", result=result)

    def test_windows_and_order(self):
        bouts = [self.bout(d, "Draw") for d in (-90, -60, -31, -30, 1, 0, -2)]
        bouts += [self.bout(d) for d in (90, 60, 31, 30, 0, 2)]
        groups = fight_groups(bouts, self.today)
        offsets = {name: [(b["day"] - self.today).days for b in rows]
                   for name, rows in groups.items()}
        self.assertEqual(offsets, {"Recent results": [0, -2, -30, -31, -60], "Upcoming": [0, 2, 30, 31, 60]})

    def test_pending_result_never_shown_as_completed(self):
        groups = fight_groups([self.bout(-1)], self.today)
        html = templates.get_template("index.html").render(fights=groups)
        self.assertIn("Awaiting result", html)
        self.assertNotIn("Recent results", html)
        self.assertNotIn("Upcoming", html)
        self.assertFalse(fight_groups([self.bout(-3)], self.today))

    def test_keeps_all_fights_in_window(self):
        groups = fight_groups([self.bout(i) for i in range(7)], self.today)
        self.assertEqual(len(groups["Upcoming"]), 7)

    def test_schedule_only(self):
        groups = fight_groups([self.bout(2), self.bout(1)], self.today)
        html = templates.get_template("index.html").render(fights=groups)
        ticker = BeautifulSoup(html, "html.parser").details
        self.assertFalse(ticker.has_attr("open"))
        self.assertEqual(ticker.summary.time["datetime"], "2026-12-19")
        self.assertEqual(len(ticker.select("a[href]")), 2)
        self.assertNotIn("Recent results", ticker.text)


class ResultTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(fights, "SCHEDULE", root / "schedule.json"))
        self.enterContext(patch.object(fights, "RESULTS", root / "results.json"))
        self.enterContext(patch.object(fights, "utc_today", return_value=datetime.date(2026, 12, 19)))
        self.get = self.enterContext(patch.object(fights.requests, "get"))
        self.fight = {"date": "2026-12-19", "matchup": "A vs. Bé"}
        fights.SCHEDULE.write_text(json.dumps([self.fight]))
        self.bout = {"status": "completed", "outcome": "win", "date": "2026-12-19",
                     "a": {"name": "Be"}, "b": {"name": "A"}, "winner": {"name": "Be"},
                     "method": "TKO", "round": 7}

    def response(self, rows, next_page=None):
        response = Mock()
        response.json.return_value = {"data": rows, "meta": {"next_page": next_page}}
        return response

    def test_checks_today_and_caches_match_across_pages(self):
        self.get.side_effect = [self.response([], 2), self.response([self.bout])]
        fights.refresh_results("test")
        self.assertTrue(self.get.call_args.args[0].endswith("/results/today"))
        self.assertEqual(self.get.call_args.kwargs["params"]["page"], 2)
        row, = fights.load_fights()["Recent results"]
        self.assertEqual(row["matchup"], "Bé def. A")
        self.assertEqual(row["result"], "TKO 7")
        fights.refresh_results("test")
        self.assertEqual(self.get.call_count, 2)

    def test_no_false_matches(self):
        for change in ({"disputed": True}, {"status": "scheduled"}, {"winner": None},
                       {"date": "2026-12-15"}, {"a": {"name": "C"}}):
            self.assertIsNone(fights._match(self.fight, self.bout | change))

    def test_yesterday_draw_and_manual_override(self):
        self.fight["date"] = "2026-12-18"
        fights.SCHEDULE.write_text(json.dumps([self.fight]))
        draw = self.bout | {"date": "2026-12-18", "outcome": "draw", "winner": None}
        self.get.side_effect = [self.response([]), self.response([draw])]
        fights.refresh_results("test")
        self.assertTrue(self.get.call_args.args[0].endswith("/results/yesterday"))
        self.assertEqual(fights.load_fights()["Recent results"][0]["result"], "Draw")
        self.fight["result"] = "No contest"
        fights.SCHEDULE.write_text(json.dumps([self.fight]))
        self.assertEqual(fights.load_fights()["Recent results"][0]["result"], "No contest")

    def test_pagination_bound(self):
        self.get.return_value = self.response([], 2)
        fights.refresh_results("test")
        self.assertEqual(self.get.call_count, 6)

    def test_timeout_keeps_schedule(self):
        self.get.side_effect = fights.requests.Timeout()
        with self.assertRaises(fights.requests.Timeout):
            fights.refresh_results("test")
        self.assertEqual(fights.load_fights()["Upcoming"][0]["matchup"], "A vs. Bé")
