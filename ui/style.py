"""Thème « verre fumé » : fond profond violet/ardoise, accent dégradé
violet -> cyan, composants généreusement arrondis, états de survol lumineux.
Objectif : magnifique mais simple, tout reste lisible d'un coup d'oeil.
"""

STYLESHEET = """
* { font-family: "Segoe UI", "Inter", "Helvetica Neue", sans-serif; }

/* L'ordre compte : à spécificité égale, la règle la plus basse gagne. Le fond
   du QMainWindow doit donc venir APRÈS `QWidget { background: transparent }`,
   sinon la fenêtre n'a aucun fond peint (rendu noir/transparent). */
QWidget { background: transparent; color: #eceaf4; font-size: 13px; }
QMainWindow, QDialog {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 #0c0a14, stop:0.55 #100d1d, stop:1 #0a1220);
    color: #eceaf4;
}
QLabel { color: #eceaf4; }

/* ---------- Menu ---------- */
QMenuBar {
    background: rgba(12,10,20,0.92);
    border-bottom: 1px solid rgba(255,255,255,0.06);
    padding: 2px 6px;
}
QMenuBar::item { padding: 5px 12px; border-radius: 6px; }
QMenuBar::item:selected { background: rgba(167,139,250,0.25); }
QMenu {
    background-color: #17142a;
    border: 1px solid rgba(167,139,250,0.35);
    border-radius: 10px; padding: 4px;
}
QMenu::item { padding: 6px 20px; border-radius: 6px; }
QMenu::item:selected { background: rgba(167,139,250,0.30); }

/* ---------- Boutons ---------- */
QPushButton {
    background-color: rgba(255,255,255,0.06);
    border: 1px solid rgba(255,255,255,0.10);
    border-radius: 12px;
    padding: 6px 12px;
    color: #eceaf4;
}
QPushButton:hover {
    background-color: rgba(167,139,250,0.20);
    border-color: rgba(167,139,250,0.55);
}
QPushButton:pressed { background-color: rgba(34,211,238,0.25); }
QPushButton:checked {
    background-color: rgba(34,211,238,0.22);
    border-color: #22d3ee; color: #ffffff;
}
QPushButton:disabled {
    color: rgba(236,234,244,0.30);
    border-color: rgba(255,255,255,0.05);
    background: transparent;
}

/* Boutons icône circulaires de la barre de contrôle */
#iconBtn { border-radius: 20px; padding: 0px; font-size: 15px; }

/* Gros bouton lecture en pilule dégradée */
#playBtn {
    border-radius: 26px; border: none;
    font-size: 17px; font-weight: 700; color: #ffffff;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 #8b5cf6, stop:1 #06b6d4);
}
#playBtn:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 #a78bfa, stop:1 #22d3ee);
}
#playBtn:pressed {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 #7c3aed, stop:1 #0891b2);
}

/* Petits boutons M / S des pistes */
#miniBtn {
    border-radius: 8px; padding: 0px;
    font-size: 11px; font-weight: 700;
    min-width: 30px; max-width: 30px; min-height: 26px; max-height: 26px;
}
#miniBtn:checked {
    background-color: rgba(34,211,238,0.25);
    border-color: #22d3ee; color: #fff;
}

/* Boutons fantômes (Tout / Aucun) */
#ghostBtn { padding: 4px 10px; font-size: 12px; border-radius: 10px; }

/* ---------- Barre de contrôle flottante ---------- */
#controlsBar {
    background: rgba(14,12,24,0.80);
    border: 1px solid rgba(255,255,255,0.10);
    border-radius: 20px;
}

/* ---------- Zone vidéo ---------- */
#videoArea {
    background: #000000;
    border: 1px solid rgba(255,255,255,0.07);
    border-radius: 16px;
}
#videoArea[drag="true"] { border: 2px solid #22d3ee; }

/* Carte centrale de l'état vide (drag & drop) */
#dropCard {
    background: rgba(20,17,34,0.85);
    border: 1px dashed rgba(167,139,250,0.55);
    border-radius: 18px;
}
#dropIcon { font-size: 42px; }
#dropTitle { font-size: 17px; font-weight: 600; color: #ffffff; }
#dropSub { font-size: 12px; color: #9d97b5; }

/* ---------- Sliders ---------- */
QSlider::groove:horizontal {
    height: 6px; border-radius: 3px;
    background: rgba(255,255,255,0.10);
}
QSlider::sub-page:horizontal {
    border-radius: 3px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #a78bfa, stop:1 #22d3ee);
}
QSlider::handle:horizontal {
    width: 15px; height: 15px; margin: -5px 0;
    border-radius: 8px;
    background: #ffffff; border: 2px solid #a78bfa;
}
QSlider::handle:horizontal:hover { border-color: #22d3ee; }

#progressSlider::groove:horizontal { height: 8px; border-radius: 4px; }
#progressSlider::handle:horizontal {
    width: 17px; height: 17px; margin: -5px 0; border-radius: 9px;
}

/* ---------- Case à cocher ---------- */
QCheckBox { spacing: 8px; }
QCheckBox::indicator {
    width: 17px; height: 17px; border-radius: 6px;
    border: 1px solid rgba(255,255,255,0.28);
    background: rgba(255,255,255,0.06);
}
QCheckBox::indicator:hover { border-color: #a78bfa; }
QCheckBox::indicator:checked {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 #a78bfa, stop:1 #22d3ee);
    border-color: #a78bfa;
}
#trackCheck { font-weight: 600; }

/* ---------- Dock pistes audio ---------- */
QDockWidget { titlebar-close-icon: none; }
QDockWidget::title {
    background: rgba(255,255,255,0.05);
    border-bottom: 1px solid rgba(255,255,255,0.07);
    padding: 10px 12px;
    font-weight: 700; font-size: 13px; color: #ffffff;
}
#audioPanel { background: rgba(255,255,255,0.03); }
#panelTitle { font-size: 14px; font-weight: 700; color: #ffffff; }
#panelCount { color: #9d97b5; font-size: 12px; }
#emptyLabel { color: #9d97b5; padding: 18px; }

/* Carte d'une piste */
#trackCard {
    background: rgba(255,255,255,0.045);
    border: 1px solid rgba(255,255,255,0.08);
    border-radius: 14px;
}
#trackCard:hover { border-color: rgba(167,139,250,0.45); }
#trackCard[active="true"] {
    background: rgba(34,211,238,0.06);
    border: 1px solid rgba(34,211,238,0.40);
}
#trackCard[muted="true"] { border-style: dashed; }
#volPct { color: #9d97b5; font-size: 11px; min-width: 36px; }
#volIcon { font-size: 13px; }

/* ---------- Barre de crop ---------- */
#cropBar {
    background: rgba(14,12,24,0.80);
    border: 1px solid rgba(255,255,255,0.10);
    border-radius: 18px;
}
#cropTitle { font-size: 12px; font-weight: 700; color: #ffffff; }
#chipIn, #chipOut, #chipSpan {
    background: rgba(255,255,255,0.05);
    border: 1px solid rgba(255,255,255,0.09);
    border-radius: 9px;
    padding: 3px 8px;
    font-size: 12px;
    color: #d9d5ea;
}
#chipIn { color: #67e8f9; border-color: rgba(34,211,238,0.45); }
#chipOut { color: #c4b5fd; border-color: rgba(167,139,250,0.45); }
#chipSpan { color: #b9b4cf; }
#cutBtn {
    font-weight: 700; color: #ffffff; border: none; border-radius: 12px;
    padding: 6px 14px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 #8b5cf6, stop:1 #06b6d4);
}
#cutBtn:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 #a78bfa, stop:1 #22d3ee);
}
#cutBtn:pressed {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 #7c3aed, stop:1 #0891b2);
}
#cutBtn:disabled {
    background: rgba(255,255,255,0.06);
    color: rgba(236,234,244,0.30);
    border: 1px solid rgba(255,255,255,0.05);
}
#cancelBtn { padding: 5px 12px; }
#cropStatus { color: #9d97b5; font-size: 11px; }
#cropStatus[kind="ok"] { color: #86efac; }
#cropStatus[kind="error"] { color: #fca5a5; }
#cutProgress {
    background: rgba(255,255,255,0.08);
    border: none; border-radius: 3px;
}
#cutProgress::chunk {
    border-radius: 3px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #8b5cf6, stop:1 #22d3ee);
}

/* ---------- Divers ---------- */
QScrollArea { border: none; background: transparent; }
/* font-variant-numeric n'est pas supporté par les feuilles de style Qt
   (warning « Unknown property » au démarrage) : on garde la taille/couleur. */
QLabel#timeLabel { color: #b9b4cf; font-size: 12px; }
QStatusBar {
    background: rgba(12,10,20,0.9);
    border-top: 1px solid rgba(255,255,255,0.06);
    color: #9d97b5; font-size: 12px;
}
QToolTip {
    background-color: #17142a;
    border: 1px solid rgba(167,139,250,0.5);
    border-radius: 8px;
    color: #eceaf4; padding: 5px 8px;
}
"""
