"""Mode démo : données fictives (noms de chaînes réels, programmes inventés), sans connexion à Free.

Sert aux captures d'écran et à essayer l'interface sans toucher à un vrai compte.
Lancement : python -m rec_recurrent serve --demo
"""
from __future__ import annotations

import time
import uuid
from datetime import datetime, time as dtime, timedelta

from .api import MAX_RECORD_S, TZ, Program, norm

CHANNELS = {101: "M6", 102: "TF1", 103: "France 2", 104: "M6 4K"}
NO_GUIDE = {104}  # comme certaines chaînes réelles : pas de guide, enregistrement à l'heure
EPISODES = ["La mousse", "Gâteau de voyage", "La Belgique", "Les fruits rouges", "Le chocolat", "La finale"]
FILMS = ["Le grand voyage", "Nuit blanche", "La dernière course", "Rendez-vous à Lisbonne", "Les héritiers"]


def _at(day, h, m=0):
    return int(datetime.combine(day, dtime(h, m), TZ).timestamp())


class DemoApi:
    def __init__(self) -> None:
        self._ids = iter(range(900_000, 10**9))
        self._guide: dict[int, list[Program]] = {c: [] for c in CHANNELS}
        today = datetime.now(TZ).date()
        for n in range(-1, 16):
            d = today + timedelta(n)
            for cid in (101, 102):
                self._day(cid, d, n)
            self._guide[103] += [self._p(103, "Soirée cinéma", FILMS[(n + 3) % len(FILMS)], _at(d, 21, 0), _at(d, 23, 0))]
        self._recs: list[dict] = []
        t = next(d for d in (today + timedelta(i) for i in range(1, 8)) if d.weekday() == 1)
        for k in range(2):
            day = t + timedelta(7 * k)
            for p in self._guide[101]:
                if p.title.startswith("Le grand concours") and p.start >= _at(day, 21) and p.start < _at(day, 23):
                    self._add(p.channel_id, p.start, p.end - p.start, 300, 900, p)
            for h, m, h2, m2 in ((21, 5, 22, 25), (22, 5, 23, 25)):
                self._add(104, _at(day, h, m), _at(day, h2, m2) - _at(day, h, m), 0, 0, None)
        self._limit = 320 * 3600

    # -- fabrication du faux guide -------------------------------------------------
    def _p(self, cid, title, sub, s, e):
        return Program(next(self._ids), cid, title, sub, s, e)

    def _day(self, cid, d, n):
        g = self._guide[cid]
        g.append(self._p(cid, "Journal du soir", "", _at(d, 20, 0), _at(d, 20, 50)))
        if d.weekday() in (1, 3) and cid == 101:
            g.append(self._p(cid, "Le grand concours de pâtisserie", EPISODES[(n + 2) % 6], _at(d, 21, 10), _at(d, 22, 10)))
            g.append(self._p(cid, "Le grand concours de pâtisserie", EPISODES[(n + 3) % 6], _at(d, 22, 10), _at(d, 23, 10)))
            g.append(self._p(cid, "Le grand concours : les coulisses", "", _at(d, 23, 10), _at(d, 23, 55)))
        else:
            g.append(self._p(cid, "Cuisine en direct" if cid == 102 else "Série du soir", "", _at(d, 21, 10), _at(d, 22, 0)))
            g.append(self._p(cid, "Magazine de société", "", _at(d, 22, 0), _at(d, 23, 0)))

    def _add(self, cid, start, dur, mb, ma, p):
        self._recs.append({"id": uuid.uuid4().hex[:16], "section": "incoming", "channel_id": cid, "start": start,
                           "duration": dur, "margin_before": mb, "margin_after": ma,
                           "title": p.title if p else "", "subtitle": p.subtitle if p else ""})

    # -- même interface que Api ----------------------------------------------------------
    def channels(self):
        return dict(CHANNELS)

    def quota(self):
        return {"limit": self._limit, "current_use": 12 * 3600, "free": 320 * 3600, "max_quota": 500 * 3600,
                "next_quota": min(self._limit * 2, 320 * 3600), "price_per_hour_ct": 2}

    def records(self):
        return sorted(self._recs, key=lambda r: r["start"])

    def record_program(self, diffusion_id, margin_before, margin_after):
        for g in self._guide.values():
            for p in g:
                if p.id == diffusion_id:
                    self._add(p.channel_id, p.start, p.end - p.start, margin_before, margin_after, p)
                    return {"success": True}
        return {"success": False, "error": {"code": "not_found", "msg": "programme inconnu"}}

    def record_time(self, channel_id, start, end):
        if not 60 <= end - start <= MAX_RECORD_S:
            return {"success": False, "error": {"code": "invalid", "msg": "durée invalide"}}
        self._add(channel_id, start, end - start, 0, 0, None)
        return {"success": True}

    def delete(self, ids):
        self._recs = [r for r in self._recs if r["id"] not in ids]
        return {"success": True}

    def set_quota(self, limit_s):
        self._limit = limit_s
        return {"success": True}

    def channel_guide(self, channel_id, t_from, t_to):
        return [p for p in self._guide.get(channel_id, []) if p.end > t_from and p.start < t_to]

    def search_guide(self, query, t_from, t_to, channel_ids=None):
        q = norm(query.strip())
        out = [p for c, g in self._guide.items() if not channel_ids or c in channel_ids for p in g
               if p.end > t_from and p.start < t_to and (not q or q in norm(p.title) or q in norm(p.subtitle))]
        return sorted(out, key=lambda p: (p.start, p.channel_id))
