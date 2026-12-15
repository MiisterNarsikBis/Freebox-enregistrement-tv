"""Client minimal de l'API Free TV (OQEE).

Projet non officiel et non affilié à Free : ces appels peuvent changer sans préavis.
La connexion se fait par l'adresse IP : il faut être sur le réseau de sa Freebox.
"""
from __future__ import annotations

import json
import unicodedata
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

BASE = "https://api.oqee.net"
TZ = ZoneInfo("Europe/Paris")
MAX_RECORD_S = 4 * 3600   # limites imposées par Free pour un enregistrement
MIN_RECORD_S = 60
MAX_MARGIN_S = 3600
EPG_HORIZON_DAYS = 16     # le guide ne va pas plus loin (~15 jours)


class ApiError(Exception):
    pass


def norm(text: str) -> str:
    """Minuscules sans accents, pour comparer des titres."""
    text = unicodedata.normalize("NFD", text.casefold())
    return "".join(c for c in text if unicodedata.category(c) != "Mn")


@dataclass(frozen=True)
class Program:
    id: int
    channel_id: int
    title: str
    subtitle: str
    start: int
    end: int

    def as_dict(self) -> dict:
        return {"id": self.id, "channel_id": self.channel_id, "title": self.title,
                "subtitle": self.subtitle, "start": self.start, "end": self.end}


def _program(live: dict) -> Program:
    return Program(live["id"], live["channel_id"], live.get("title", ""),
                   live.get("sub_title", "") or "", live["start"], live["end"])


def _request(method: str, path: str, body=None, headers=None):
    h = {"X-Oqee-Platform": "web", "Content-Type": "application/json", **(headers or {})}
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read())
        except ValueError:
            return {"success": False, "error": {"code": f"http_{e.code}", "msg": str(e.reason)}}
    except urllib.error.URLError as e:
        raise ApiError(f"Réseau indisponible : {e.reason}") from e


class Api:
    def __init__(self) -> None:
        login = _request("POST", "/api/v5/user/login", {"type": "ip"})
        if not login.get("success"):
            raise ApiError("Connexion refusée : es-tu bien sur le réseau de ta Freebox ? "
                           f"({(login.get('error') or {}).get('msg', 'erreur inconnue')})")
        res = login["result"]
        self._h = {"Authorization": "Bearer " + res["token"],
                   "X-Oqee-Profile": res["profiles"][0]["id"]}
        rights = _request("GET", "/api/v3/user/rights_proxad", headers=self._h)
        self._h["X-Fbx-Rights-Token"] = rights["result"]["token"]
        self._channels: dict[int, str] | None = None

    def _call(self, method, path, body=None):
        return _request(method, path, body, self._h)

    # -- chaînes, quota, enregistrements ------------------------------------
    def channels(self) -> dict[int, str]:
        if self._channels is None:
            plan = self._call("GET", "/api/v7/service_plan")["result"]["channels"]
            self._channels = {int(k): v["name"] for k, v in plan.items()}
        return self._channels

    def quota(self) -> dict:
        return self._call("GET", "/api/v1/user/npvr/quota")["result"]

    def records(self) -> list[dict]:
        """Enregistrements à venir ou existants, à plat."""
        out = []
        for section in self._call("GET", "/api/v4/user/npvr/records")["result"]["records"]:
            for e in section.get("entries") or []:
                r, live = e["record"], e.get("live", {})
                out.append({
                    "id": r["id"], "section": section["key"], "channel_id": r["channel_id"],
                    "start": r["start_time"], "duration": r["duration"],
                    "margin_before": r["margin_before"], "margin_after": r["margin_after"],
                    "title": live.get("title", ""), "subtitle": live.get("sub_title", ""),
                })
        return sorted(out, key=lambda r: r["start"])

    def record_program(self, diffusion_id: int, margin_before: int, margin_after: int) -> dict:
        return self._call("POST", "/api/v4/user/npvr/records", {
            "diffusion_id": diffusion_id,
            "margin_before": margin_before, "margin_after": margin_after})

    def record_time(self, channel_id: int, start: int, end: int) -> dict:
        return self._call("POST", "/api/v4/user/npvr/records", {
            "channel_id": channel_id, "start": start, "end": end,
            "margin_before": 0, "margin_after": 0})

    def delete(self, ids: list[str]) -> dict:
        return self._call("POST", "/api/v1/user/npvr/records/delete", {"record_ids": ids})

    def set_quota(self, limit_s: int) -> dict:
        return self._call("PUT", "/api/v1/user/npvr/quota", {"limit": limit_s})

    # -- guide des programmes -------------------------------------------------
    def channel_guide(self, channel_id: int, t_from: int, t_to: int) -> list[Program]:
        """Programmes d'une chaîne entre deux dates (guide par tranches de 6 h)."""
        step = 6 * 3600
        slots = range(t_from // step * step, t_to, step)

        def one(t):
            res = _request("GET", f"/api/v1/epg/by_channel/{channel_id}/{t}")
            if not res.get("success"):
                return []
            return [_program(e["live"]) for e in res["result"].get("entries", []) if "live" in e]

        with ThreadPoolExecutor(8) as ex:
            found = {p.id: p for chunk in ex.map(one, slots) for p in chunk}
        return sorted((p for p in found.values() if p.end > t_from and p.start < t_to),
                      key=lambda p: p.start)

    def search_guide(self, query: str, t_from: int, t_to: int,
                     channel_ids: list[int] | None = None) -> list[Program]:
        """Cherche un titre dans le guide. Sans chaînes précisées : toutes (plus lent)."""
        q = norm(query.strip())
        if channel_ids:
            found: dict[int, Program] = {}
            for cid in channel_ids:
                for p in self.channel_guide(cid, t_from, t_to):
                    if not q or q in norm(p.title) or q in norm(p.subtitle):
                        found[p.id] = p
            return sorted(found.values(), key=lambda p: (p.start, p.channel_id))
        step = 3600
        slots = range(t_from // step * step, t_to, step)

        def hour(t):
            res = _request("GET", f"/api/v1/epg/all/{t}")
            if not res.get("success"):
                return []
            return [_program(e["live"]) for lst in res["result"]["entries"].values()
                    for e in lst if "live" in e
                    and (q in norm(e["live"].get("title", "")) or q in norm(e["live"].get("sub_title", "") or ""))]

        with ThreadPoolExecutor(12) as ex:
            found = {p.id: p for chunk in ex.map(hour, slots) for p in chunk}
        return sorted((p for p in found.values() if p.end > t_from and p.start < t_to),
                      key=lambda p: (p.start, p.channel_id))


def guide_horizon() -> int:
    return int((datetime.now(TZ) + timedelta(days=EPG_HORIZON_DAYS)).timestamp())
