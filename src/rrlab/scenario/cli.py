import argparse
import sys

from rrlab.scenario import demos, http


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rrlab")
    subparsers = parser.add_subparsers(dest="command", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--downstream-url", default=demos.DEFAULT_DOWNSTREAM_URL)
    common.add_argument("--dispatcher-url", default=demos.DEFAULT_DISPATCHER_URL)
    common.add_argument("--proxy-url", default=demos.DEFAULT_PROXY_URL)
    common.add_argument("--grafana-url", default=demos.DEFAULT_GRAFANA_URL)
    common.add_argument("--poll-interval", type=float, default=demos.DEFAULT_POLL_INTERVAL_S)
    common.add_argument("--timeout", type=float, default=demos.DEFAULT_POLL_TIMEOUT_S)
    common.add_argument(
        "--mode",
        choices=("redress", "naive", "compare"),
        default="redress",
    )

    demo = subparsers.add_parser("demo")
    demo_sub = demo.add_subparsers(dest="demo", required=True)

    retry_after = demo_sub.add_parser("retry-after", parents=[common])
    retry_after.add_argument("--count", type=int, default=demos.DEFAULT_RETRY_AFTER_COUNT)
    demo_sub.add_parser("defer", parents=[common])
    demo_sub.add_parser("defer-crashproof", parents=[common])
    breaker = demo_sub.add_parser("breaker", parents=[common])
    breaker.add_argument("--count", type=int, default=demos.DEFAULT_BREAKER_COUNT)
    demo_sub.add_parser("abort", parents=[common])
    demo_sub.add_parser("timeline", parents=[common])

    load = demo_sub.add_parser("load", parents=[common])
    load.add_argument("--seconds", type=int, default=30)
    load.add_argument("--rps", type=int, default=10)

    return parser


def print_result(result: demos.DemoResult) -> None:
    print(f"Demo: {result.name}")
    if result.mode:
        print(f"Mode: {result.mode}")
    if result.summary:
        print("Summary:")
        for line in result.summary:
            print(f"- {line}")
    if result.report:
        print("Report:")
        for line in result.report:
            print(f"- {line}")
    if result.links:
        print("Links:")
        for link in result.links:
            print(f"- {link}")
    if result.grafana:
        print("Watch:")
        for line in result.grafana:
            print(f"- {line}")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command != "demo":
        parser.error("unsupported command")

    ctx = demos.build_context(args)
    try:
        result = demos.run_demo(args.demo, ctx, args)
    except (demos.DemoError, http.HttpError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print_result(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
