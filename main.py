import sys
from PySide6.QtWidgets import QApplication
from ui.main_window import MainWindow
from ui.style import STYLESHEET


def main() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName("MultiAudio Player")
    app.setStyleSheet(STYLESHEET)
    win = MainWindow()
    win.show()
    # Initialise mpv une fois la fenêtre affichée : le winId natif est alors valide.
    win.start_player()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
