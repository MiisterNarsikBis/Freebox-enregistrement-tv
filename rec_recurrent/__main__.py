"""Point d'entrée : `python -m rec_recurrent` (interface) ou `... sync` (synchronisation)."""
import argparse
import sys
from datetime import datetime

from . import __version__
from . import rules as R
from .api import TZ, Api, ApiError
from .server import serve


def main() -> int:
    p = argparse.ArgumentParser(prog="rec_recurrent", description=__doc__)
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd")
    s = sub.add_parser("serve", help="ouvre l'interface (par défaut)")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--no-open", action="store_true")
    s.add_argument("--demo", action="store_true", help="données fictives, sans connexion à Free")
    y = sub.add_parser("sync", help="synchronise les règles (utilisable dans une tâche planifiée)")
    y.add_argument("--dry-run", action="store_true", help="n'enregistre rien, affiche seulement")
    args = p.parse_args()

    try:
        if args.cmd == "sync":
            report = R.sync_all(Api(), R.RuleStore(), dry_run=args.dry_run)
            for r in report:
                ok = sum(1 for x in r["results"] if x["ok"])
                print(f"{r['rule']['name'] or r['rule']['title'] or r['rule']['id']}: "
                      f"{r['planned']} à programmer, {ok} réussi(s)"
                      + ("" if r["fits"] else " — quota insuffisant, rien fait"))
            return 0
        app = None
        if getattr(args, "demo", False):  # règles dans un dossier temporaire : rien n'est écrit chez toi
            import tempfile
            from pathlib import Path
            from .demo import DemoApi
            from .server import App
            app = App(R.RuleStore(Path(tempfile.mkdtemp()) / "rules.json"), DemoApi)
        serve(getattr(args, "port", 8765), not getattr(args, "no_open", False), app)
        return 0
    except ApiError as e:
        print(e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
