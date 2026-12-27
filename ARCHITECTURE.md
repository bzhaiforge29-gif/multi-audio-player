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
  libmpv officielle + `python main.py --smoke-test`), job `tests-linux`
  (`ubuntu-latest`, `QT_QPA_PLATFORM=offscreen`, `pytest tests -q`, ffmpeg
  installé pour les tests de découpe) et job `tests-e2e-linux` (`ubuntu-latest`,
  `CROP_E2E=1`, `xvfb-run -a pytest tests/test_crop_playback_e2e.py -q`),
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

## 7. Barre de crop et Cut (implémentés)

### Modules

| Fichier | Rôle |
|---|---|
| `player/crop.py` | `CropSelection` : modèle `[in, out]` **pur Python** (sans Qt/mpv). Invariants `0 <= in < out <= duration`, positions alignées sur la grille `k / fps` (précision à l'image près), `PlaybackAction` (`CONTINUE` / `SEEK_IN` / `LOOP` / `STOP`), `step_position`, `clamp_position`. |
| `ui/crop_bar.py` | `CropTrack` (ruban peint : pellicule de vignettes, zone hors sélection assombrie, poignées cyan = début / violette = fin, tête de lecture, souris + molette + ← →) et `CropBar` (chips `In` / `Out` / durée en images, statut, progression, boucle, boutons Cut / Annuler / ↺). N'écoupe rien : émet `cut_requested`. |
| `player/cutter.py` | Découpe réelle `cut_clip(src, start, end)` : **ffmpeg CLI** (`-ss` avant `-i` + réencodage libx264/AAC → début exact, pas de seek sur image-clé), repli **PyAV** si aucun binaire. Écriture atomique `*.part.mp4` puis `os.replace`, validation de la durée produite avant publication, annulation coopérative (`CancelToken` → `terminate()`/`kill()` du sous-processus), erreurs explicites (`CutError` / `CutCancelled` / `CutterUnavailable`). |
| `player/cut_jobs.py` | `CutManager` : pool de threads (1 découpe à la fois), signaux Qt, identifiants de travail. Une nouvelle demande **annule** les travaux en vol ; un travail déjà annulé sort immédiatement ; toute exception devient `job_failed` — jamais de traceback dans Qt. |
| `player/thumbs.py` | Extraction des vignettes du ruban par ffmpeg dans un thread de fond (annulable, génération datée pour ignorer un résultat périmé). |

### Lecture limitée à la sélection (deux étages)

1. **Bornes imposées à mpv** — `MpvBackend.set_playback_range(in, out, loop)`,
   appliquées par `MainWindow._apply_playback_range()` (changement de sélection,
   de boucle, chargement de fichier) :
   - `end = out` : mpv s'arrête **de lui-même sur la dernière image** avant
     `out` (précision à l'image ; sans cette borne, l'arrêt dépend de la
     fréquence des observations `time-pos` — ~0,15 s de dépassement mesuré) ;
   - `ab-loop-a = in`, `ab-loop-b = out` : boucle native in→out, sans
     dépassement ; remis à `no` quand la boucle est désactivée.
2. **Garde-fou applicatif** — `MainWindow._enforce_selection(pos)` à chaque
   `position_changed` (voir `CropSelection.playback_action()`) :
   - `pos < in` → seek sur `in`, **immédiat** (garde-fou 50 ms
     `_IN_SEEK_GUARD_S` contre les rafales d'observations) ;
   - `pos >= out` → pause puis seek sur la dernière image (`out - 1 image`), ou
     retour à `in` en boucle ; anti-rafale 0,25 s (`_LIMIT_DEBOUNCE_S`).
   - En pause, toute position tardive de mpv est bornée à `[in, out - 1 image]`
     avant affichage.

`toggle_play()` repart de `in` si la tête est hors sélection ou sur la dernière
image ; `seek_to()` borne toute demande à `[in, out - 1 image]`.

### Raccourcis

| Touche | Action |
|---|---|
| `I` / `O` | définir le début / la fin sur la position courante |
| `⌫` | effacer la sélection (vidéo entière) |
| `L` | boucler la lecture sur la sélection |
| `,` / `.` | ±1 image (idem sur le ruban, `Maj` = ×10 ; molette = ±1 image) |
| `Ctrl+Entrée` | Cut — exporte `[in, out]` |
| `Ctrl+O` | ouvrir un fichier (`O` seul = définir la fin) |

### Cut : déroulement

1. `CropBar.cut_btn` → `cut_requested` → `MainWindow.cut_selection()` ;
2. destination `default_output_path()` : `<dossier source>/<nom>_cut_<in>-<out>.mp4`
   (nom rendu unique si le fichier existe déjà) ;
3. `CutManager.submit()` → thread de travail → `cut_clip()` ; la progression
   remonte par `job_progress`, l'UI reste réactive ;
4. succès → `job_finished` (statut « Clip exporté … »), échec → `job_failed`
   (statut « Échec du Cut : … »), annulation → `job_cancelled` (aucun fichier
   résiduel, le `*.part.mp4` est supprimé).

Un clic répété sur « Cut » remplace le travail en cours : la rafale ne peut ni
geler l'UI ni laisser de fichier temporaire.

## 8. Glassmorphisme et flou léger (intégré)

Modules : `ui/glass.py` (surfaces de verre peintes `GlassSurface` / `paint_glass`,
fond « aurore » `AuroraBackdrop`, flou temps réel `VideoFrost`, contrôleur
`GlassController`), `ui/backdrop.py` (backdrop DWM Acrylic/Mica Windows 11 +
matrice de repli). DA, repli et protocole de mesure détaillés dans
[GLASSMORPHISM.md](GLASSMORPHISM.md).

- `GlassController` est instancié par `MainWindow` avec `over_video=[controls]`
  (flou vidéo derrière la barre de contrôle) et `over_chrome=[audio_panel]`
  (flou d'aurore) ; `glass.install()` est appelé par `start_player()`.
- Le `VideoFrost` est piloté par `pause_changed` : il capture 6 images/s la
  bande vidéo entre la vidéo et la barre de contrôle, la réduit à 1/12, la
  floute (`QGraphicsBlurEffect`) puis la remet à l'échelle. Timer coupé à la
  pause (la dernière image floutée reste en place), relancé à la lecture.
- `MULTIAUDIO_GLASS=0` → mode `DISABLED` : aucun timer, aucun flou, aplat
  opaque peint par `MainWindow.paintEvent`. `MULTIAUDIO_BACKDROP=acrylic|mica|off`.
- Coût mesuré en 1080p (Linux/Xvfb, 2 vCPU) : surcoût du flou ≈ 1.2 % d'un
  cœur, 0 image perdue, 0 tick de boucle Qt > 50 ms (`scripts/bench_glass.py`).
- `MainWindow.closeEvent()` : `glass.shutdown()` → `crop.shutdown()` →
  `cut_manager.shutdown()` → `backend.shutdown()`.

## 9. Limites connues

- **Backdrop DWM natif** : seul chemin non exerçable sur Linux (couvert par la
  matrice de décision et une fausse API). Sur Windows, la fenêtre hébergeant un
  enfant natif mpv reste en verre applicatif (`IN_APP_GLASS`), pas en Mica.
- Le flou vidéo est logiciel, à 6 Hz, sur une bande réduite : latence max
  ~165 ms (imperceptible pour un fond dépoli) — ce n'est pas un blur GPU par
  image.
- Le fond du `QMainWindow` est peint par `MainWindow.paintEvent` (aurore
  `ui.glass.AuroraBackdrop`, ou aplat opaque en mode `DISABLED`) ; le QSS le
  laisse transparent. Si on revient à un fond QSS, la règle
  `QWidget { background: transparent }` doit rester **avant** la règle
  `QMainWindow` (l'ordre des règles Qt départage les spécificités égales).
- La barre de crop reste un panneau QSS translucide (`#cropBar`), pas une
  `GlassSurface` : elle n'a pas de flou d'aurore derrière elle.
- La carte « Dépose une vidéo ici » est un enfant du `VideoWidget` : sous X11
  elle peut être recouverte par la surface mpv dès `attach_video()`.
  Comportement hérité du dépôt de base, sans impact sur la lecture.
- Avec le graphe `lavfi-complex` (mixage) actif, un `seek()` effectué **en
  pause** se pose ~0,15 s avant la position demandée (mesuré en headless,
  libmpv 0.41) ; sans le graphe, la position est exacte. À vérifier côté Win11
  lors de la validation de la release.
- **Un seul cœur libmpv par processus de test** : avec `force_window=True`,
  libmpv ne supporte pas d'enchaîner les créations/destructions de cœurs sous
  X11 — `mpv.terminate()` se bloque au bout de quelques cœurs (reproduit sur
  Xvfb, indépendant du code de l'application). Les fixtures `window` sont donc
  de portée module (fenêtre partagée, état réinitialisé entre tests) et les
  tests E2E mpv (`CROP_E2E=1`) se lancent dans leur propre invocation :
  `CROP_E2E=1 xvfb-run -a python -m pytest tests/test_crop_playback_e2e.py -q`.
- `tests/conftest.py` ne force `QT_QPA_PLATFORM=offscreen` que si `DISPLAY` est
  absent : sous `xvfb-run` il faut la plateforme `xcb`, sinon `winId()` n'est
  pas une vraie fenêtre X et libmpv tue le processus (`X Error: BadWindow`).
- À l'arrêt sur `end`, mpv coupe la lecture entre deux observations `time-pos` :
  le temps affiché peut rester 1 à 2 images avant `out - 1 image` (le fichier
  exporté, lui, est calé à l'image).
- **Copie d'écran X11 sans compositeur** : la barre de contrôle est une fenêtre
  native enfant (promue par Qt parce qu'elle recouvre la surface vidéo native
  mpv). Sous Xvfb (aucun compositeur), elle apparaît **noire** dans une copie
  d'écran X alors que le rendu Qt est correct (`QWidget.grab()`, voir
  `docs/verif/`). La composition à l'écran dépend du compositeur (DWM sous
  Windows 11). À confirmer visuellement sur Windows 11.
- **Latence de boucle Qt sous Xvfb 2 vCPU** : jusqu'à ~230 ms mesurés en
  lecture 1080p, identique avec `MULTIAUDIO_GLASS=0` et barre de crop masquée
  (`scripts/bench_glass.py`, `VERIFICATION.md` §3) → décodage 1080p + rendu X11
  logiciel, pas le flou.
- Le Cut réencode toujours en H.264/AAC et le clip exporté fait la durée
  demandée + 1 image (0,02–0,03 s mesurés).
- Checklist fonctionnelle et mesures : [VERIFICATION.md](VERIFICATION.md).
