# Architecture — lecteur vidéo Win11 (branche `feat/video-player-crop`)

## 1. Point de départ : branche sur le dépôt existant (pas de fork)

Le dépôt de base est `bzhaiforge29-gif/multi-audio-player` (lecteur multi-piste
Python/PySide6). Choix retenu : **une nouvelle branche `feat/video-player-crop`
sur ce même dépôt**, pas de fork.

Raisons :
- le dépôt, son historique et son workflow de release Windows (`release.yml`,
  runners `windows-latest`) restent au même endroit ;
- pas de divergence de configuration GitHub (secrets, tags, releases) entre
  fork et amont ;
- `main` reste la version livrée (v1.1) ; tout le développement du lecteur
  avec crop se fait sur la branche.

## 2. Stack retenue : Python 3.11+ / PySide6 / python-mpv

| Option | Verdict | Pourquoi |
|---|---|---|
| **PySide6 + python-mpv (libmpv)** | **retenue** | c'est la stack du dépôt de base : le moteur de lecture, la détection des pistes audio et le mixage `amix` sont réutilisés tels quels. mpv lit quasiment tous les conteneurs/codecs (mkv, avi, ts, hevc…), ce qu'une balise `<video>` HTML ne fait pas. Le workflow Windows existant produit déjà un `.exe` PyInstaller avec `mpv-2.dll`. |
| Electron + React | écartée | réécriture complète : perte du mixage multi-piste existant, support codecs limité, nouveau pipeline de build Windows à créer. |
| WPF / .NET | écartée | le dépôt existant n'est pas en .NET ; réécriture complète également. |

Conséquence pour les chantiers suivants :
- **glassmorphisme / flou** : côté Qt, l'équivalent de Mica/Acrylic est
  `DwmSetWindowAttribute(DWMWA_SYSTEMBACKDROP_TYPE)` (via `ctypes`) sur une
  fenêtre sans cadre avec `Qt.WA_TranslucentBackground`, repli sur un flou
  interne peu coûteux ;
- **barre de crop** : overlay Qt au-dessus/au-dessous de la zone vidéo, et
  découpe via `ffmpeg` en sous-processus (mpv ne coupe pas de fichier).

## 3. Arborescence du squelette

```
main.py                     point d'entrée : QApplication, fenêtre, --smoke-test, [fichier]
ARCHITECTURE.md             ce document
README.md                   lancement + choix de branche/stack
requirements.txt            PySide6, python-mpv
player/
  backend.py                MODULE DE LECTURE : wrapper python-mpv (open file, play/pause,
                            stop, seek, volume, signaux Qt position/durée/pause/fin)
  tracks.py                 modèle AudioTrack (enabled / volume / mute / solo)
  mixer.py                  graphe lavfi-complex + amix (hérité du lecteur multi-piste)
ui/
  backdrop.py               backdrop natif Windows 11 (DWM Acrylic/Mica) + décision de repli
  glass.py                  GLASSMORPHISME : surfaces de verre, fond aurore, flou léger temps réel
  main_window.py            FENÊTRE PRINCIPALE : assemblage, menus, raccourcis, drag & drop
  video_widget.py           ZONE D'AFFICHAGE VIDÉO (surface noire + carte « dépose une vidéo »)
  controls.py               BARRE DE CONTRÔLE : ouvrir, lecture/pause, stop, temps,
                            progression (seek), volume, plein écran
  audio_panel.py            panneau latéral des pistes audio (hérité du multi-piste)
  style.py                  jetons de verre (depuis ui.glass) + feuille de style Qt
tests/
  test_mixer_filter.py      construction du graphe amix (sans Qt ni mpv)
  test_glass.py             glassmorphisme, flou, matrice de repli DWM
  test_skeleton.py          contrat du squelette (zones + API de lecture + événement mpv)
scripts/bench_glass.py      mesure CPU du verre pendant une lecture 1080p
GLASSMORPHISM.md            DA verre, backdrop natif/repli, protocole et résultats CPU
docs/                       captures de référence (lecture / pause)
.github/workflows/release.yml   build Windows x64 → release GitHub
```

### Les 4 zones demandées

| Zone | Fichier | Points d'entrée |
|---|---|---|
| Fenêtre principale | `ui/main_window.py` | `MainWindow` |
| Affichage vidéo | `ui/video_widget.py` | `VideoWidget` (`objectName == "videoArea"`) |
| Barre de contrôle | `ui/controls.py` | `ControlsBar` (`objectName == "controlsBar"`) |
| Module de lecture | `player/backend.py` | `MpvBackend.load / play / pause / toggle_pause / stop / seek / seek_relative / set_volume` |

## 4. Flux de données

```
UI (clics, sliders, raccourcis) ──► MpvBackend (commandes mpv)
                                       │
libmpv (thread interne) ── observers ──┤ time-pos / duration / pause / track-list
                        ── événements ─┤ FILE_LOADED / END_FILE
                                       ▼
                            signaux Qt (queued) : position_changed, duration_changed,
                            pause_changed, file_loaded, eof_reached, audio_tracks_changed
                                       ▼
                        ControlsBar (temps, progression, bouton play) / VideoWidget / AudioPanel
```

- La vidéo est louée à la fenêtre native du `VideoWidget` :
  `MpvBackend.attach_video(winId)` après `show()` (le `winId` n'existe qu'à ce
  moment-là).
- `player/mixer.py` réagit aux changements du `AudioPanel` (débounce 150 ms) et
  reconstruit `lavfi-complex` sans interrompre la lecture ; `normalize=0` garde
  les sliders fidèles.
- `MpvBackend._event_id()` décode `event.event_id` de python-mpv 1.0.x
  (ctypes `MpvEventID` → `.value`), sans quoi `_on_event` lève une
  `ValueError` à chaque événement mpv.
- Fermeture : `MainWindow.closeEvent()` → `MpvBackend.shutdown()` →
  `mpv.terminate()`. Le thread d'événements mpv est arrêté avant la destruction
  des widgets, d'où plus de `RuntimeError: Signal source has been deleted`.
- Glassmorphisme (`ui/glass.py`, `ui/backdrop.py`) : `MainWindow` crée un
  `GlassController` (panneaux du chrome = dock + cartes ; panneaux sur la
  vidéo = barre de contrôle ; `video_anchor = VideoWidget`). `start_player()`
  appelle `glass.install()` (décision backdrop natif/repli), `load_file()` et
  `pause_changed` pilotent le `VideoFrost` (flou vidéo à 6 Hz pendant la
  lecture, timer coupé à la pause). Détail complet dans
  [GLASSMORPHISM.md](GLASSMORPHISM.md).

  Pour ajouter un panneau de verre (ex. barre de crop) : sous-classer
  `GlassSurface` avec une `GlassPalette` (alpha 0.15-0.25, bordure 1 px),
  appeler `fit_layout()` sur son layout, puis le déclarer dans `over_video`
  (posé sur la vidéo → `VideoFrost`) ou `over_chrome` (posé sur l'aurore →
  flou d'aurore mis en cache par `AuroraBackdrop`).

## 5. Lancement et vérifications

```bash
python -m pip install -r requirements.txt   # PySide6, python-mpv (+ libmpv système)
python main.py                              # lance le lecteur
python main.py video.mkv                    # ouvre directement un fichier
python main.py --smoke-test                 # démarre, vérifie les 4 zones, quitte (code 0)
```

- `--smoke-test` est la vérification « démarre sans erreur » : elle affiche
  `SMOKE_OK` et renvoie 0 si la fenêtre, la zone vidéo, la barre de contrôle et
  le module de lecture sont en place (2 sinon). Utilisable sous Windows 11
  comme sous Linux (`xvfb-run` ou `QT_QPA_PLATFORM=offscreen`).
- Tests : `QT_QPA_PLATFORM=offscreen python -m pytest tests -q`.
- CI : `.github/workflows/ci.yml` — job `smoke-windows` (`windows-latest` x64 :
  libmpv officielle + `python main.py --smoke-test`) et job `tests-linux`
  (`ubuntu-latest`, `QT_QPA_PLATFORM=offscreen`, `pytest tests/test_skeleton.py`),
  déclenchés sur chaque push `feat/**`. Les tests ne tournent pas dans le même
  job que le smoke test : dans un processus pytest sur le runner Windows, la
  création d'un cœur libmpv fait remonter au faulthandler une exception
  transitoire (`code 0xe24c4a02`) qui a déjà tué le processus une fois ; le
  smoke test, lui, est stable (processus séparé, un seul cœur, aucun bruit).
  Le fixture `window` de `tests/test_skeleton.py` reste au scope module.

## 6. Build et release Windows

Le workflow `.github/workflows/release.yml` (runner `windows-latest`) :
1. installe Python 3.11, `requirements.txt`, PyInstaller et la libmpv officielle
   (LGPL, x64) → `mpv-2.dll` ;
2. construit `MultiAudioPlayer.exe` (`--onefile --windowed --collect-all PySide6`) ;
3. publie un `.zip` (exe + DLL) et crée la release GitHub.

Aucune dépendance à installer côté utilisateur : le `.exe` embarque PySide6 et
la DLL mpv.

## 7. Limites connues

- **Glassmorphisme** : implémenté (branche `feat/glassmorphism`, voir
  [GLASSMORPHISM.md](GLASSMORPHISM.md)) — hors du seul chemin non exercé sur
  Linux, le backdrop natif DWM (couvert par la matrice de décision et une
  fausse API ; sur Windows la fenêtre à enfant natif mpv reste en verre
  applicatif). Coût mesuré du flou : ≈ 1.2 % d'un cœur, 0 frame perdue en
  1080p (Linux/Xvfb).
- **Pas de barre de crop ni de cut** : à implémenter dans le chantier dédié.
- Le fond du `QMainWindow` est peint par `MainWindow.paintEvent` (aurore
  `ui.glass.AuroraBackdrop`, ou aplat opaque en mode `DISABLED`) ; le QSS le
  laisse transparent. Si on revient à un fond QSS, la règle
  `QWidget { background: transparent }` doit rester **avant** la règle
  `QMainWindow` (l'ordre des règles Qt départage les spécificités égales).
- La carte « Dépose une vidéo ici » est un enfant du `VideoWidget` : sous X11
  elle peut être recouverte par la surface mpv dès `attach_video()`.
  Comportement hérité du dépôt de base, sans impact sur la lecture.
- Avec le graphe `lavfi-complex` (mixage) actif, un `seek()` effectué **en
  pause** se pose ~0,15 s avant la position demandée (mesuré en headless,
  libmpv 0.41) ; sans le graphe, la position est exacte. À vérifier côté Win11
  lors de la validation de la release.
