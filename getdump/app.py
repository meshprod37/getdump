"""Application composition layer connecting GUI and core logic."""

from getdump.gui.main_window import MainWindow


class App:
    """Main application manager."""

    def __init__(self):
        self.window = MainWindow()

    def run(self) -> None:
        """Start the application main event loop."""
        self.window.mainloop()
