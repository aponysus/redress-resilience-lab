from rrlab.scenario import cli


def test_cli_parses_retry_after() -> None:
    parser = cli.build_parser()
    args = parser.parse_args(["demo", "retry-after"])
    assert args.command == "demo"
    assert args.demo == "retry-after"


def test_cli_parses_load_options() -> None:
    parser = cli.build_parser()
    args = parser.parse_args(["demo", "load", "--seconds", "10", "--rps", "5"])
    assert args.command == "demo"
    assert args.demo == "load"
    assert args.seconds == 10
    assert args.rps == 5
