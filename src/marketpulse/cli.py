"""Command line interface for explicit live, price-only and replay runs."""

import argparse
import json
import sys
from pathlib import Path

import pandas as pd
import yaml

from marketpulse.config import load_config
from marketpulse.pipeline import credentials, run_pipeline


def main() -> int:
    parser = argparse.ArgumentParser(prog="marketpulse")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor", help="Check Python and credential presence without reading .env")
    verify = commands.add_parser(
        "verify-submission", help="Audit local evidence for a full live run"
    )
    verify.add_argument("--run", type=Path, required=True)
    verify.add_argument("--config", type=Path, default=Path("configs/pipeline.yaml"))
    run = commands.add_parser("run", help="Collect or replay a frozen market snapshot")
    run.add_argument("--config", type=Path, default=Path("configs/pipeline.yaml"))
    run.add_argument("--mode", choices=("replay", "prices", "live"), required=True)
    run.add_argument("--output", type=Path, help="New directory for run artifacts")
    run.add_argument("--cache", type=Path, default=Path("data/cache"))
    run.add_argument("--as-of", help="ISO-8601 timestamp with explicit UTC offset")
    run.add_argument(
        "--smoke", action="store_true", help="Collect one asset per market with small limits"
    )
    run.add_argument("--bundle", type=Path, help="Replay a previously scored private data bundle")
    run.add_argument("--price-bars", type=Path, help="Permitted local hourly OHLCV export")
    run.add_argument("--price-source", help="Name of the provider of the supplied price bars")
    options = parser.parse_args()
    if options.command == "doctor":
        print(json.dumps({"python": sys.version.split()[0], "exported_credentials": credentials()}))
        return 0
    if options.command == "verify-submission":
        from marketpulse.readiness import check_run

        try:
            evidence = check_run(options.run, load_config(options.config))
        except (ValueError, TypeError, OSError, yaml.YAMLError, KeyError) as exc:
            print(f"Configuration check failed ({type(exc).__name__}).", file=sys.stderr)
            return 2
        print(json.dumps(evidence, indent=2))
        return 3 if evidence["blockers"] else 0
    if options.bundle and (options.mode != "replay" or options.as_of):
        parser.error("--bundle requires replay mode and contains its own as-of")
    if options.mode == "replay" and (options.price_bars or options.price_source):
        parser.error("Price input options apply to prices or live mode")
    if options.smoke and options.mode == "replay":
        parser.error("--smoke applies to prices or live collection")
    output = options.output or Path("artifacts") / options.mode
    try:
        config = load_config(options.config)
        result = run_pipeline(
            config,
            mode=options.mode,
            output=output,
            cache=options.cache,
            command=["marketpulse", *sys.argv[1:]],
            as_of=pd.Timestamp(options.as_of) if options.as_of else None,
            bundle=options.bundle,
            smoke=options.smoke,
            price_bars=options.price_bars,
            price_source=options.price_source,
        )
    except (ValueError, TypeError, KeyError, OSError, yaml.YAMLError) as exc:
        print(f"Run failed ({type(exc).__name__}): {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 - CLI boundary.
        print(
            f"Run failed ({type(exc).__name__}). Check {output / 'manifest.json'}.", file=sys.stderr
        )
        return 2
    print(f"{result['status']} · {output / 'manifest.json'}")
    return 3 if result["status"] == "incomplete" else 0


if __name__ == "__main__":
    raise SystemExit(main())
