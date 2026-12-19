"""Thème Web3 / Apple TV : glassmorphisme, dégradés vifs, accents néon.

QSS ne fait pas de vrai flou, on simule le verre par des fonds translucides
rgba + bordures lumineuses + reflets internes.
"""

STYLESHEET = """
* { font-family: 'Segoe UI', 'Inter', 'Helvetica Neue', sans-serif; }

QMainWindow {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 #0b0620, stop:0.45 #1b1040, stop:0.75 #2a0a4a, stop:1 #062a3a);
    color: #f1f5f9;
}
QWidget { background: transparent; color: #f1f5f9; font-size: 13px; }

/* ---------- Boutons : pilule de verre + halo au survol ---------- */
QPushButton {
    background-color: rgba(255,255,255,0.07);
    border: 1px solid rgba(255,255,255,0.14);
    border-radius: 10px;
    padding: 6px 14px;
    color: #f1f5f9;
}
QPushButton:hover {
    background-color: rgba(192,132,252,0.22);
    border: 1px solid rgba(192,132,252,0.65);
}
QPushButton:pressed { background-color: rgba(34,211,238,0.30); }
QPushButton:checked {
    background-color: rgba(34,211,238,0.25);
    border: 1px solid #22d3ee;
}
QPushButton:disabled { color: rgba(241,245,249,0.35); border-color: rgba(255,255,255,0.06); }

#playBtn {
    border-radius: 22px;
    font-size: 16px;
    background-color: rgba(192,132,252,0.25);
    border: 1px solid rgba(192,132,252,0.8);
}
#playBtn:hover {
    background-color: rgba(192,132,252,0.45);
    border: 1px solid #e879f9;
}

/* ---------- Barre de contrôles flottante (verre) ---------- */
#controlsBar {
    background-color: rgba(15,10,35,0.72);
    border: 1px solid rgba(255,255,255,0.12);
    border-radius: 16px;
}

/* ---------- Sliders : piste néon + poignée lumineuse ---------- */
QSlider::groove:horizontal {
    height: 6px; border-radius: 3px;
    background: rgba(255,255,255,0.12);
}
QSlider::sub-page:horizontal {
    border-radius: 3px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #818cf8, stop:0.5 #c084fc, stop:1 #22d3ee);
}
QSlider::handle:horizontal {
    background: #ffffff;
    border: 2px solid #c084fc;
    width: 15px; height: 15px; margin: -6px 0; border-radius: 8px;
}
QSlider::handle:horizontal:hover { border-color: #22d3ee; }

/* ---------- Cases à cocher ---------- */
QCheckBox { spacing: 6px; }
QCheckBox::indicator {
    width: 16px; height: 16px; border-radius: 5px;
    border: 1px solid rgba(255,255,255,0.25);
    background: rgba(255,255,255,0.06);
}
QCheckBox::indicator:checked {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #c084fc, stop:1 #22d3ee);
    border-color: #c084fc;
}

/* ---------- Dock audio : panneau de verre ---------- */
QDockWidget { titlebar-close-icon: none; }
QDockWidget::title {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 rgba(129,140,248,0.35), stop:1 rgba(34,211,238,0.25));
    border-radius: 8px;
    padding: 8px; font-weight: 700; color: #ffffff;
}
#audioPanel { background-color: rgba(255,255,255,0.045); border-radius: 12px; }
#trackRow {
    background-color: rgba(255,255,255,0.05);
    border: 1px solid rgba(255,255,255,0.09);
    border-radius: 10px;
}
#trackRow:hover { border-color: rgba(192,132,252,0.5); }

/* ---------- Divers ---------- */
QScrollArea { border: none; background: transparent; }
QMenuBar { background: rgba(15,10,35,0.85); }
QMenuBar::item:selected { background: rgba(192,132,252,0.3); border-radius: 4px; }
QMenu { background-color: rgba(26,16,50,0.97); border: 1px solid rgba(192,132,252,0.4); border-radius: 8px; }
QMenu::item:selected { background: rgba(192,132,252,0.35); }
QLabel#timeLabel { color: #cbd5e1; font-variant-numeric: tabular-nums; }
QLabel#dropHint { color: rgba(241,245,249,0.55); font-size: 18px; }
QStatusBar { background: rgba(15,10,35,0.8); color: #94a3b8; }
QToolTip { background-color: rgba(26,16,50,0.95); border: 1px solid #c084fc; color: #f1f5f9; }
"""
