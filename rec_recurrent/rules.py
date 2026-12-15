"""Règles de récurrence : stockage local et calcul de ce qu'il faut enregistrer."""
from __future__ import annotations

import json
import os
import time as _time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path

from .api import (MAX_MARGIN_S, MAX_RECORD_S, MIN_RECORD_S, TZ, Api, Program, guide_horizon, norm)


def data_dir() -> Path:
    p = Path(os.environ.get("RECREC_HOME") or Path.home() / ".rec-recurrent")
    p.mkdir(parents=True, exist_ok=True)
    return p


@dataclass
class Rule:
    channel_id: int
    weekdays: list[int]            # 0 = lundi … 6 = dimanche
    from_time: str                 # "HH:MM" : début de la fenêtre où chercher
    to_time: str                   # "HH:MM"
    until: str                     # "AAAA-MM-JJ" inclus
    title: str = ""                # filtre sur le titre (vide = tout ce qui passe dans la fenêtre)
    margin_before_min: int = 0
    margin_after_min: int = 0
    fallback_time: bool = True     # hors guide : enregistrer à l'heure
    name: str = ""
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])

    def validate(self) -> None:
        if not self.weekdays or any(d not in range(7) for d in self.weekdays):
            raise ValueError("Choisis au moins un jour de la semaine.")
        time.fromisoformat(self.from_time)
        time.fromisoformat(self.to_time)
        date.fromisoformat(self.until)
        for m in (self.margin_before_min, self.margin_after_min):
            if not 0 <= m <= MAX_MARGIN_S // 60:
                raise ValueError("Les marges doivent être comprises entre 0 et 60 minutes.")
        if not self.title.strip() and not self.fallback_time:
            raise ValueError("Sans titre, la règle doit pouvoir enregistrer à l'heure.")


class RuleStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or data_dir() / "rules.json"

    def load(self) -> list[Rule]:
        if not self.path.exists():
            return []
        return [Rule(**r) for r in json.loads(self.path.read_text(encoding="utf-8"))]

    def save(self, rules: list[Rule]) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps([asdict(r) for r in rules], ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def add(self, rule: Rule) -> Rule:
        rule.validate()
        self.save(self.load() + [rule])
        return rule

    def remove(self, rule_id: str) -> None:
        self.save([r for r in self.load() if r.id != rule_id])


# -- calcul du plan --------------------------------------------------------------

def _covers(existing: list[dict], channel_id: int, start: int, end: int) -> bool:
    """Un enregistrement existant sur la même chaîne couvre-t-il déjà [start, end] ?"""
    for r in existing:
        if r["channel_id"] != channel_id:
            continue
        r_start = r["start"] - r["margin_before"]
        r_end = r["start"] + r["duration"] + r["margin_after"]
        if r_start <= start + 60 and r_end >= end - 60:
            return True
    return False


def _day_range(rule: Rule, today: date) -> list[date]:
    last = date.fromisoformat(rule.until)
    out, d = [], today
    while d <= last:
        if d.weekday() in rule.weekdays:
            out.append(d)
        d += timedelta(1)
    return out


def plan_rule(rule: Rule, guide: list[Program], existing: list[dict],
              now: float | None = None) -> list[dict]:
    """Retourne les actions : kind = 'program' | 'time', status =
    'new' | 'exists' | 'past' | 'none' | 'invalid'."""
    now = now if now is not None else _time.time()
    mb, ma = rule.margin_before_min * 60, rule.margin_after_min * 60
    t0, t1 = time.fromisoformat(rule.from_time), time.fromisoformat(rule.to_time)
    needle = norm(rule.title.strip())
    guide_days = {datetime.fromtimestamp(p.start, TZ).date() for p in guide}
    actions: list[dict] = []

    for d in _day_range(rule, datetime.fromtimestamp(now, TZ).date()):
        w_start = datetime.combine(d, t0, TZ)
        w_end = datetime.combine(d, t1, TZ)
        if w_end <= w_start:
            w_end += timedelta(1)
        ws, we = int(w_start.timestamp()), int(w_end.timestamp())
        base = {"date": d.isoformat(), "channel_id": rule.channel_id}

        if d in guide_days:
            hits = [p for p in guide if ws <= p.start < we and (not needle or needle in norm(p.title)
                                                                 or needle in norm(p.subtitle))]
            if not hits:
                actions.append({**base, "kind": "program", "status": "none",
                                "note": "Aucun programme correspondant ce jour-là"})
            for p in hits:
                s, e = p.start - mb, p.end + ma
                status = ("past" if s <= now else
                          "invalid" if not MIN_RECORD_S <= e - s <= MAX_RECORD_S else
                          "exists" if _covers(existing, rule.channel_id, s, e) else "new")
                actions.append({**base, "kind": "program", "status": status, "diffusion_id": p.id,
                                "title": p.title, "subtitle": p.subtitle, "start": p.start, "end": p.end,
                                "seconds": e - s})
        elif rule.fallback_time:
            cur, s_all, e_all = ws - mb, ws - mb, we + ma
            while cur < e_all:  # morceaux de 4 h max, reliquat < 1 min absorbé
                stop = min(cur + MAX_RECORD_S, e_all)
                if 0 < e_all - stop < MIN_RECORD_S:
                    stop = e_all
                status = ("past" if cur <= now else "exists" if _covers(existing, rule.channel_id, cur, stop) else "new")
                actions.append({**base, "kind": "time", "status": status, "start": cur, "end": stop,
                                "title": rule.title, "subtitle": "", "seconds": stop - cur})
                cur = stop
        else:
            actions.append({**base, "kind": "program", "status": "none",
                            "note": "Pas encore dans le guide (enregistrement à l'heure désactivé)"})
    return actions


def load_guide(api: Api, rule: Rule, now: float | None = None) -> list[Program]:
    now = int(now if now is not None else _time.time())
    last = int(datetime.combine(date.fromisoformat(rule.until) + timedelta(1), time(0), TZ).timestamp())
    return api.channel_guide(rule.channel_id, now, min(last, guide_horizon()))


def quota_state(api: Api) -> dict:
    q = api.quota()
    incoming = sum(r["duration"] + r["margin_before"] + r["margin_after"]
                   for r in api.records() if r["section"] == "incoming")
    return {"limit": q["limit"], "used": q["current_use"], "incoming": incoming,
            "free_included": q["free"], "max": q["max_quota"], "price_ct": q["price_per_hour_ct"]}


def apply_actions(api: Api, rule: Rule, actions: list[dict]) -> list[dict]:
    """Envoie les actions 'new'. Revalide chaque action contre l'état courant."""
    existing = api.records()
    mb, ma = rule.margin_before_min * 60, rule.margin_after_min * 60
    now = _time.time()
    results = []
    for a in actions:
        if a["status"] != "new":
            continue
        s = a["start"] - (mb if a["kind"] == "program" else 0)
        e = a["end"] + (ma if a["kind"] == "program" else 0)
        if s <= now or _covers(existing, a["channel_id"], s, e):
            results.append({**a, "ok": False, "error": "déjà couvert ou passé"})
            continue
        res = (api.record_program(a["diffusion_id"], mb, ma) if a["kind"] == "program"
               else api.record_time(a["channel_id"], a["start"], a["end"]))
        results.append({**a, "ok": bool(res.get("success")), "error": res.get("error")})
        if res.get("success"):  # évite un doublon plus loin dans la même série
            is_prog = a["kind"] == "program"
            existing.append({"channel_id": a["channel_id"], "start": a["start"],
                             "duration": a["end"] - a["start"],
                             "margin_before": mb if is_prog else 0, "margin_after": ma if is_prog else 0})
    return results


def sync_all(api: Api, store: RuleStore, dry_run: bool = False) -> list[dict]:
    """Synchronise toutes les règles (aussi utilisable depuis un planificateur)."""
    report = []
    for rule in store.load():
        actions = plan_rule(rule, load_guide(api, rule), api.records())
        todo = [a for a in actions if a["status"] == "new"]
        needed = sum(a["seconds"] for a in todo)
        q = quota_state(api)
        fits = needed <= q["limit"] - q["used"] - q["incoming"]
        results = [] if dry_run or not fits else apply_actions(api, rule, actions)
        report.append({"rule": asdict(rule), "planned": len(todo), "needed_s": needed,
                       "fits": fits, "results": results})
    return report
