"""Petit serveur local (127.0.0.1) qui sert l'interface et relaie vers l'API Free TV."""
from __future__ import annotations

import json
import threading
import time
from dataclasses import asdict
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import rules as R
from .api import MAX_MARGIN_S, MAX_RECORD_S, MIN_RECORD_S, TZ, Api, ApiError, guide_horizon

WEB = Path(__file__).parent / "web"


class App:
    """État partagé : connexion à Free (paresseuse) et règles."""

    def __init__(self, store: R.RuleStore | None = None, api_factory=Api) -> None:
        self.store = store or R.RuleStore()
        self._factory = api_factory
        self._api = None
        self._lock = threading.Lock()

    @property
    def api(self) -> Api:
        with self._lock:
            if self._api is None:
                self._api = self._factory()
            return self._api

    # -- lectures --------------------------------------------------------------
    def state(self) -> dict:
        api = self.api
        names = api.channels()
        records = [{**r, "channel": names.get(r["channel_id"], str(r["channel_id"]))} for r in api.records()]
        return {
            "quota": R.quota_state(api),
            "channels": [{"id": i, "name": n} for i, n in sorted(names.items(), key=lambda x: x[1].lower())],
            "records": records,
            "rules": [asdict(r) for r in self.store.load()],
            "guide_horizon": guide_horizon(),
        }

    def search(self, b: dict) -> dict:
        api = self.api
        now = int(time.time())
        days = max(1, min(int(b.get("days", 15)), 16))
        found = api.search_guide(b.get("query", ""), now, min(now + days * 86400, guide_horizon()),
                                 [int(c) for c in b.get("channel_ids", [])] or None)
        names = api.channels()
        existing = api.records()
        out = []
        for p in found:
            if p.start <= now:
                continue
            out.append({**p.as_dict(), "channel": names.get(p.channel_id, str(p.channel_id)),
                        "recorded": R._covers(existing, p.channel_id, p.start, p.end)})
        return {"programs": out[:500], "truncated": len(out) > 500}

    # -- enregistrements ponctuels --------------------------------------------------
    def record_programs(self, b: dict) -> dict:
        api = self.api
        mb, ma = int(b.get("margin_before_min", 0)) * 60, int(b.get("margin_after_min", 0)) * 60
        if not (0 <= mb <= MAX_MARGIN_S and 0 <= ma <= MAX_MARGIN_S):
            raise ValueError("Marges entre 0 et 60 minutes.")
        now = time.time()
        progs = b["programs"]
        total = 0
        for p in progs:
            d = p["end"] - p["start"] + mb + ma
            if p["start"] - mb <= now or not MIN_RECORD_S <= d <= MAX_RECORD_S:
                raise ValueError(f"Programme non enregistrable : {p.get('title', '')}")
            total += d
        q = R.quota_state(api)
        if total > q["limit"] - q["used"] - q["incoming"]:
            raise ValueError("Quota insuffisant : rien n'a été programmé.")
        existing = api.records()
        results = []
        for p in progs:
            if R._covers(existing, p["channel_id"], p["start"] - mb, p["end"] + ma):
                results.append({"id": p["id"], "ok": False, "error": "déjà programmé"})
                continue
            res = api.record_program(p["id"], mb, ma)
            results.append({"id": p["id"], "ok": bool(res.get("success")), "error": res.get("error")})
        return {"results": results}

    # -- règles --------------------------------------------------------------------
    @staticmethod
    def _rule(b: dict) -> R.Rule:
        rule = R.Rule(
            channel_id=int(b["channel_id"]), weekdays=[int(d) for d in b["weekdays"]],
            from_time=b["from_time"], to_time=b["to_time"], until=b["until"],
            title=b.get("title", "").strip(), name=b.get("name", "").strip(),
            margin_before_min=int(b.get("margin_before_min", 0)),
            margin_after_min=int(b.get("margin_after_min", 0)),
            fallback_time=bool(b.get("fallback_time", True)))
        rule.validate()
        return rule

    def _preview(self, rule: R.Rule) -> dict:
        api = self.api
        actions = R.plan_rule(rule, R.load_guide(api, rule), api.records())
        todo = [a for a in actions if a["status"] == "new"]
        return {"actions": actions, "needed_s": sum(a["seconds"] for a in todo),
                "quota": R.quota_state(api), "guide_horizon": guide_horizon()}

    def rule_preview(self, b: dict) -> dict:
        return self._preview(self._rule(b))

    def rule_save(self, b: dict) -> dict:
        rule = self.store.add(self._rule(b))
        return {"rule": asdict(rule)}

    def rule_delete(self, b: dict) -> dict:
        self.store.remove(b["id"])
        return {"ok": True}

    def rule_sync(self, b: dict) -> dict:
        api = self.api
        rules = [r for r in self.store.load() if not b.get("id") or r.id == b["id"]]
        report = []
        for rule in rules:
            prev = self._preview(rule)
            fits = prev["needed_s"] <= prev["quota"]["limit"] - prev["quota"]["used"] - prev["quota"]["incoming"]
            results = R.apply_actions(api, rule, prev["actions"]) if fits else []
            report.append({"rule": rule.id, "name": rule.name or rule.title, "planned": prev["needed_s"],
                           "fits": fits, "results": results})
        return {"report": report}

    # -- divers -----------------------------------------------------------------------
    def remove(self, b: dict) -> dict:
        return self.api.delete([str(i) for i in b["ids"]])

    def raise_quota(self, _b: dict) -> dict:
        """Monte la limite par paliers, sans jamais dépasser le quota gratuit de l'abonnement."""
        api = self.api
        for _ in range(12):
            q = api.quota()
            if q["limit"] >= q["free"] or q["next_quota"] > q["free"]:
                break
            res = api.set_quota(q["next_quota"])
            if not res.get("success"):
                raise ValueError(str((res.get("error") or {}).get("msg", "refusé par Free")))
        return {"quota": R.quota_state(api)}


def make_handler(app: App, port: int):
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    origins = {f"http://{h}" for h in hosts}
    routes = {
        "/api/search": app.search, "/api/record": app.record_programs,
        "/api/rules/preview": app.rule_preview, "/api/rules/save": app.rule_save,
        "/api/rules/delete": app.rule_delete, "/api/rules/sync": app.rule_sync,
        "/api/remove": app.remove, "/api/quota/raise": app.raise_quota,
    }

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # silencieux
            pass

        def _send(self, code: int, body, ctype: str = "application/json") -> None:
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", f"{ctype}; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _guard(self, post: bool) -> bool:
            # protège contre CSRF et DNS rebinding : hôte et origine locaux obligatoires
            ok = self.headers.get("Host") in hosts and (not post or self.headers.get("Origin") in origins)
            if not ok:
                self._send(403, {"error": "Requête refusée."})
            return ok

        def _run(self, fn, *a):
            try:
                self._send(200, fn(*a))
            except (ValueError, KeyError) as e:
                self._send(400, {"error": f"Requête invalide : {e}"})
            except ApiError as e:
                self._send(502, {"error": str(e)})
            except Exception as e:  # noqa: BLE001 - on renvoie l'erreur à l'interface
                self._send(500, {"error": f"Erreur inattendue : {e}"})

        def do_GET(self):
            if not self._guard(False):
                return
            if self.path == "/":
                return self._send(200, (WEB / "index.html").read_bytes(), "text/html")
            if self.path == "/api/state":
                return self._run(app.state)
            self._send(404, {"error": "introuvable"})

        def do_POST(self):
            if not self._guard(True):
                return
            fn = routes.get(self.path)
            if not fn:
                return self._send(404, {"error": "introuvable"})
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            except ValueError:
                return self._send(400, {"error": "JSON invalide"})
            self._run(fn, body)

    return Handler


def serve(port: int = 8765, open_browser: bool = True, app: App | None = None) -> None:
    import webbrowser
    app = app or App()
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(app, port))
    url = f"http://127.0.0.1:{port}"
    print(f"Interface disponible sur {url}  (Ctrl+C pour arrêter)")
    if open_browser:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
