import argparse

from smoke.app import run_desktop, run_text
from smoke.config import APP_NAME, APP_VERSION
from smoke.core.focus_lock import run_watchdog


def main() -> None:
    parser = argparse.ArgumentParser(description=f"{APP_NAME} personal assistant")
    parser.add_argument("--text", action="store_true", help="Run in text mode instead of the desktop window")
    parser.add_argument("--version", action="store_true", help="Print the version and exit")
    parser.add_argument("--watchdog", type=int, default=0, metavar="PID", help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.watchdog:
        run_watchdog(args.watchdog)
        return
    if args.version:
        print(f"{APP_NAME} {APP_VERSION}")
        return
    if args.text:
        run_text()
    else:
        run_desktop()


if __name__ == "__main__":
    main()
