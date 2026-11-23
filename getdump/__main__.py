"""Entry point for running GetDump: python -m getdump."""

import sys

from getdump.app import App


def main() -> None:
    """Run the desktop application."""
    app = App()
    app.run()


if __name__ == "__main__":
    sys.exit(main())
