"""Run due scheduled robots through the shared composition root."""

import argparse
import json
import time

from bi_agent_api.runtime import build_runtime
from bi_agent_api.settings import Settings


def run_once(settings: Settings | None = None) -> list[dict[str, object]]:
    runtime = build_runtime(settings or Settings.from_env())
    try:
        runs = runtime.robot_service.run_due(runtime.robot_runtime.execute)
        return [run.model_dump(mode="json") for run in runs]
    finally:
        runtime.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run bi-agent background jobs")
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run one cycle and exit",
    )
    parser.add_argument(
        "--poll-seconds",
        type=float,
        default=60.0,
        help="Polling interval when running continuously",
    )
    args = parser.parse_args()
    while True:
        runs = run_once()
        print(json.dumps({"runs": runs}, ensure_ascii=False), flush=True)
        if args.once:
            return
        time.sleep(args.poll_seconds)


if __name__ == "__main__":
    main()
