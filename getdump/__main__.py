"""Entry point for running GetDump: python -m getdump."""

import multiprocessing
import sys


def main() -> int:
    """Run GetDump either in GUI mode (when invoked without arguments) or CLI mode."""
    multiprocessing.freeze_support()

    if len(sys.argv) > 1:
        from getdump.cli import run_cli

        return run_cli(sys.argv[1:])

    from getdump.app import App

    app = App()
    app.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
