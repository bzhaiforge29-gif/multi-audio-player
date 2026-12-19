STYLESHEET = """
QMainWindow, QDialog { background-color: #1e1f24; color: #e6e6e6; }
QWidget { background-color: #1e1f24; color: #e6e6e6; font-size: 13px; }
QPushButton {
    background-color: #2d2f36; border: 1px solid #3a3d46; border-radius: 6px;
    padding: 6px 12px; color: #e6e6e6;
}
QPushButton:hover { background-color: #383b44; }
QPushButton:pressed { background-color: #2d2f36; }
QPushButton:checked { background-color: #3b5bdb; border-color: #4c6ef5; }
QPushButton:disabled { color: #666; background-color: #26272c; }
QSlider::groove:horizontal { height: 5px; background: #3a3d46; border-radius: 2px; }
QSlider::handle:horizontal {
    background: #4c6ef5; width: 13px; height: 13px; margin: -4px 0; border-radius: 6px;
}
QSlider::sub-page:horizontal { background: #4c6ef5; border-radius: 2px; }
QCheckBox { spacing: 6px; }
QCheckBox::indicator { width: 15px; height: 15px; border-radius: 3px; border: 1px solid #3a3d46; background: #2d2f36; }
QCheckBox::indicator:checked { background: #4c6ef5; border-color: #4c6ef5; }
QDockWidget { titlebar-close-icon: none; }
QDockWidget::title { background: #26272c; padding: 6px; font-weight: bold; }
QScrollArea { border: none; }
QMenuBar { background: #26272c; }
QMenuBar::item:selected { background: #3a3d46; }
QMenu { background: #2d2f36; border: 1px solid #3a3d46; }
QMenu::item:selected { background: #3b5bdb; }
QLabel#timeLabel { color: #adb5bd; font-variant-numeric: tabular-nums; }
QStatusBar { background: #26272c; color: #adb5bd; }
"""
