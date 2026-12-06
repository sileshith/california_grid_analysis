"""Small installed CLI shared by local execution and Airflow subprocess tasks."""

import argparse
import json
import sys

from .settings import load_settings


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--config", help="YAML configuration path")
    p.add_argument("--env-file", help="Explicit dotenv file; not auto-discovered")
    p.add_argument("--workspace", help="Override data workspace (highest precedence)")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("config", help="Print validated, redacted settings")
    extract = sub.add_parser("stage", help="Acquire one complete [start, end) UTC interval")
    extract.add_argument("start")
    extract.add_argument("end")
    extract.add_argument("--csv", help="Archive CSV input instead of calling the live API")
    extract.add_argument("--result", help="Write a machine-readable result for task orchestration")
    for name in ("publish", "review"):
        action = sub.add_parser(
            name,
            help="Publish an interval"
            if name == "publish"
            else "Export retrospective review tables; not an alert forecast",
        )
        action.add_argument("folder", help="Staged interval directory")
    return p


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        settings = load_settings(args.config, args.env_file, args.workspace)
        if args.command == "config":
            result = settings.public()
        elif args.command == "stage":
            from .storage import stage

            result = {"folder": str(stage(settings, args.start, args.end, args.csv))}
            if args.result:
                from pathlib import Path

                path = Path(args.result)
                # A result is a small task pointer; actual data lives in the shared stage volume.
                with path.open("x") as out:
                    json.dump(result, out)
        elif args.command == "publish":
            from .storage import publish

            result = publish(args.folder, settings.database_url)
        else:
            from .exports import export_review

            result = {"exports": str(export_review(args.folder, settings))}
        print(json.dumps(result, indent=2))
    except Exception as exc:
        # Connection errors can contain URLs/passwords; do not echo arbitrary exception text.
        print(f"grid: {type(exc).__name__}; operation failed (details redacted)", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
