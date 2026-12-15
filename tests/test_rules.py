import unittest
from datetime import datetime

from rec_recurrent.api import TZ, Program, norm
from rec_recurrent.rules import Rule, plan_rule

NOW = datetime(2026, 12, 15, 13, 0, tzinfo=TZ).timestamp()


def ts(d, h, m=0):
    return int(datetime(2026, 12, d, h, m, tzinfo=TZ).timestamp())


def prog(i, d, h, m, minutes, title="Le meilleur pâtissier", ch=537):
    s = ts(d, h, m)
    return Program(i, ch, title, "", s, s + minutes * 60)


GUIDE = [
    prog(1, 15, 21, 10, 60), prog(2, 15, 22, 10, 60),
    prog(3, 15, 23, 10, 70, "Le meilleur pâtissier : qui réintégrera la tente ?"),
    prog(4, 22, 21, 10, 60), prog(5, 22, 22, 10, 60),
    prog(6, 22, 20, 50, 20, "Scènes de ménages"),
]


def rule(**kw):
    base = dict(channel_id=537, weekdays=[1], from_time="21:00", to_time="23:00",
                until="2026-12-22", title="pâtissier", margin_before_min=5, margin_after_min=15)
    base.update(kw)
    return Rule(**base)


class PlanTests(unittest.TestCase):
    def test_programs_by_id_with_title_filter_and_window(self):
        acts = plan_rule(rule(), GUIDE, [], NOW)
        progs = [a for a in acts if a["kind"] == "program"]
        self.assertEqual([a["diffusion_id"] for a in progs], [1, 2, 4, 5])  # pas 3 (23h10) ni 6 (autre titre)
        self.assertTrue(all(a["status"] == "new" for a in progs))
        self.assertEqual(progs[0]["seconds"], 60 * 60 + 20 * 60)  # durée + marges

    def test_accent_insensitive(self):
        self.assertEqual(norm("Pâtissier"), norm("patissier"))
        acts = plan_rule(rule(title="PATISSIER"), GUIDE, [], NOW)
        self.assertEqual(len([a for a in acts if a["status"] == "new"]), 4)

    def test_beyond_guide_falls_back_to_time_with_margins(self):
        acts = plan_rule(rule(until="2026-12-29"), GUIDE, [], NOW)
        last = [a for a in acts if a["date"] == "2026-12-29"]
        self.assertEqual([a["kind"] for a in last], ["time"])
        self.assertEqual(last[0]["start"], ts(29, 20, 55))   # 21h00 - 5 min
        self.assertEqual(last[0]["end"], ts(29, 23, 15))     # 23h00 + 15 min

    def test_fallback_disabled(self):
        acts = plan_rule(rule(until="2026-12-29", fallback_time=False), GUIDE, [], NOW)
        self.assertEqual([a["status"] for a in acts if a["date"] == "2026-12-29"], ["none"])

    def test_time_slots_are_split_at_4_hours(self):
        acts = plan_rule(rule(until="2026-12-29", from_time="18:00", to_time="23:00", margin_before_min=0, margin_after_min=0),
                         [], [], NOW)
        day = [a for a in acts if a["date"] == "2026-12-22"]
        self.assertEqual([a["seconds"] for a in day], [4 * 3600, 3600])

    def test_existing_record_is_not_duplicated(self):
        existing = [{"channel_id": 537, "start": ts(15, 21, 10), "duration": 3600, "margin_before": 300, "margin_after": 900}]
        acts = plan_rule(rule(until="2026-12-15"), GUIDE, existing, NOW)
        by_id = {a["diffusion_id"]: a["status"] for a in acts}
        self.assertEqual(by_id, {1: "exists", 2: "new"})

    def test_existing_time_record_on_other_channel_does_not_count(self):
        existing = [{"channel_id": 1094, "start": ts(15, 21, 10), "duration": 3600, "margin_before": 0, "margin_after": 0}]
        acts = plan_rule(rule(until="2026-12-15"), GUIDE, existing, NOW)
        self.assertEqual({a["status"] for a in acts}, {"new"})

    def test_started_programs_are_past(self):
        late = datetime(2026, 12, 15, 21, 30, tzinfo=TZ).timestamp()
        acts = plan_rule(rule(until="2026-12-15"), GUIDE, [], late)
        self.assertEqual({a["diffusion_id"]: a["status"] for a in acts}, {1: "past", 2: "new"})

    def test_window_past_midnight(self):
        acts = plan_rule(rule(until="2026-12-29", title="", from_time="23:00", to_time="01:00",
                              margin_before_min=0, margin_after_min=0), [], [], NOW)
        a = [x for x in acts if x["date"] == "2026-12-22"][0]
        self.assertEqual(a["end"] - a["start"], 2 * 3600)

    def test_no_match_on_a_covered_day(self):
        acts = plan_rule(rule(title="inconnu", until="2026-12-15"), GUIDE, [], NOW)
        self.assertEqual([a["status"] for a in acts], ["none"])


class ValidationTests(unittest.TestCase):
    def test_rejects_bad_input(self):
        for kw in ({"weekdays": []}, {"weekdays": [7]}, {"margin_after_min": 61},
                   {"from_time": "25:00"}, {"until": "pas-une-date"}, {"title": "", "fallback_time": False}):
            with self.assertRaises(ValueError, msg=str(kw)):
                rule(**kw).validate()


class DemoTests(unittest.TestCase):
    def test_demo_api_supports_planning_and_recording(self):
        from rec_recurrent.demo import DemoApi
        from rec_recurrent.rules import apply_actions, load_guide
        api = DemoApi()
        import time
        r = rule(channel_id=101, title="concours", weekdays=[1, 3], from_time="21:00", to_time="23:00",
                 until=datetime.fromtimestamp(time.time() + 20 * 86400, TZ).date().isoformat())
        actions = plan_rule(r, load_guide(api, r), api.records())
        self.assertTrue(any(a["status"] == "new" for a in actions))
        before = len(api.records())
        apply_actions(api, r, actions)
        self.assertGreater(len(api.records()), before)
        self.assertEqual({a["status"] for a in plan_rule(r, load_guide(api, r), api.records())} - {"exists", "past", "none"}, set())


if __name__ == "__main__":
    unittest.main()
