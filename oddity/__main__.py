"""Command line: python -m oddity <command> [--sport nba|nhl]

  setup      download history (+ NBA player box scores), snapshot odds, train models
  serve      start the dashboard at http://localhost:8000
  refresh    snapshot odds, journal predictions, settle finished games
  slate      print upcoming games with model vs market
  train      walk-forward backtest + train a new model version
  tune-elo   grid-search Elo settings on the early seasons only
  research   "Lakers vs Celtics"   run the research agents
  journal    paper-trading performance

NBA is the default sport.
"""
import argparse
from pathlib import Path
import asyncio
import json
import sys

from . import db, ingest, journal, lab, predict, sports


def cmd_setup(args):
    keys = [args.sport] if args.sport else list(sports.SPORTS)
    for key in keys:
        print(f"Downloading {key.upper()} history (free public data)...")
        ingest.ingest_history(key)
        if key == "nba":
            print("Downloading NBA player box scores (for the lineup feature, ~10 min the first time)...")
            ingest.ingest_players("nba")
    print("Snapshotting current odds...", ingest.snapshot_odds())
    for key in keys:
        lab.train(key)
    print("\nDone. Start the dashboard with: python -m oddity serve   (or: node start.js)")


def cmd_refresh(args):
    keys = [args.sport] if args.sport else list(sports.SPORTS)
    for key in keys:
        ingest.ingest_season(key, ingest.current_season(), verbose=False)
        ingest.ingest_players(key, verbose=False)
    print(ingest.snapshot_odds(args.sport))
    print(f"{len(predict.predict_upcoming(args.sport, days=2))} predictions journaled; settled {journal.settle()}")


def cmd_slate(args):
    for it in predict.predict_upcoming(args.sport or sports.DEFAULT, days=args.days, save=False):
        g, m = it["game"], it["market"]
        line = f"{g['start_time'][:16].replace('T', ' ')}  {g['away']:>3} @ {g['home']:<3}  model {it['p_home']:.1%}"
        if m["fair_home"] is not None:
            s = m["sides"]
            line += (f"  market {m['fair_home']:.1%}  EV home {s['home']['ev']:+.1%} away {s['away']['ev']:+.1%}"
                     f"  pick: {m['pick'] or '-'}")
            if m.get("warning"):
                line += "  [!] big gap, research first"
        else:
            line += "  (no odds yet)"
        for side in ("away", "home"):
            for n in it["lineup_notes"].get(side, []):
                line += f"\n      {g[side]}: {n['name']} {'out' if n['impact'] < 0 else 'back'} ({n['impact']:+.1f})"
        print(line)


def cmd_train(args):
    lab.train(args.sport or sports.DEFAULT)


def cmd_tune(args):
    sport = sports.get(args.sport)
    with db.session() as conn:
        games = lab.load_games(conn, sport.key)
    seasons = list(sport.seasons[:2])
    grid = {"elo_k": [sport.elo_k * f for f in (0.5, 0.75, 1, 1.25, 1.5)],
            "elo_home_adv": [sport.elo_home_adv * f for f in (0.5, 0.75, 1, 1.25)]}
    print(f"Tuning {sport.name} Elo on {seasons} only (later seasons stay an honest test):")
    for r in lab.tune_elo(games, sport, seasons, grid)[:8]:
        print(f"  K={r['elo_k']:<6g} home_adv={r['elo_home_adv']:<6g} log loss {r['log_loss']:.4f}  accuracy {r['accuracy']:.1%}")


def cmd_research(args):
    from .research import orchestrator
    query = f"{args.sport} {args.query}" if args.sport else args.query
    run_id = asyncio.run(orchestrator.run(query))
    run = orchestrator.get_run(run_id)
    print(run["report_md"])
    if run["error"]:
        print(f"\n[{run['status']}] {run['error']}", file=sys.stderr)


def cmd_journal(args):
    perf = journal.performance(args.sport)
    perf.pop("rows")
    print(json.dumps(perf, indent=2))


def cmd_serve(args):
    import uvicorn
    print(f"Oddity running at http://localhost:{args.port}")
    uvicorn.run("oddity.api:app", host=args.host, port=args.port, log_level="warning")


def cmd_export_site(args):
    from . import site
    site.export(Path(args.out))


def main():
    p = argparse.ArgumentParser(prog="oddity", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name, fn, **extra):
        s = sub.add_parser(name)
        s.add_argument("--sport", choices=list(sports.SPORTS), default=None)
        for flag, kw in extra.items():
            s.add_argument(flag, **kw)
        s.set_defaults(fn=fn)
        return s

    add("setup", cmd_setup)
    add("serve", cmd_serve, **{"--port": {"type": int, "default": 8000}, "--host": {"default": "127.0.0.1"}})
    add("refresh", cmd_refresh)
    add("slate", cmd_slate, **{"--days": {"type": int, "default": 2}})
    add("train", cmd_train)
    add("tune-elo", cmd_tune)
    add("research", cmd_research, query={})
    add("journal", cmd_journal)
    add("export-site", cmd_export_site, **{"--out": {"default": "site"}})
    args = p.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
