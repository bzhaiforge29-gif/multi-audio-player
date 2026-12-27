# MultiAudio Player — base du lecteur vidéo Win11 (branche `feat/video-player-crop`)

Lecteur vidéo **Python 3.11+ / PySide6 / python-mpv** avec **mixage audio
multi-pistes en temps réel** via un graphe `lavfi-complex` + `amix` reconstruit
à la volée (débouncé à 150 ms, lecture jamais interrompue).

> **Branche de travail.** Le développement du lecteur avec barre de crop se fait
> sur la branche **`feat/video-player-crop`** de ce dépôt (pas de fork) :
> `main` reste la version livrée v1.1, l'historique, les tags et le workflow de
> release Windows restent au même endroit. Stack et arborescence détaillées dans
> [ARCHITECTURE.md](ARCHITECTURE.md).

## Lancement

```bash
python -m pip install -r requirements.txt   # PySide6, python-mpv (+ libmpv système)
python main.py                              # lance le lecteur
python main.py video.mkv                    # ouvre directement un fichier
python main.py --smoke-test                 # vérifie le démarrage (affiche SMOKE_OK, code 0)
```

Sous Linux sans écran : `xvfb-run -a python main.py --smoke-test` ou
`QT_QPA_PLATFORM=offscreen`. Tests : `QT_QPA_PLATFORM=offscreen python -m pytest tests -q`.

Vérification automatique : le workflow `.github/workflows/ci.yml` exécute
`python main.py --smoke-test` sur un runner `windows-latest` (x64) et les tests
unitaires sur `ubuntu-latest` (Qt offscreen) à chaque push sur `feat/**`.

## Téléchargement (Windows)

Rendez-vous dans l'onglet **Releases** de ce dépôt et téléchargez
`MultiAudioPlayer.exe` (build automatique) ou `MultiAudioPlayer-windows.zip`
(exe + `mpv-2.dll` à placer à côté).

## Fonctionnalités
- **Glassmorphisme** : panneaux de verre translucides (alpha 0.15-0.25, bordure 1 px claire, coins arrondis, ombre douce) et flou léger temps réel derrière la barre de contrôle pendant la lecture — détail, repli et mesure CPU dans [GLASSMORPHISM.md](GLASSMORPHISM.md)
- Détection automatique de toutes les pistes audio (`track-list`)
- Case à cocher + slider de volume individuel + **Mute (M)** + **Solo (S)** par piste
- Mix temps réel de toutes les pistes cochées (`amix`)
- Contrôles classiques : play/pause, stop, barre de progression, volume global, plein écran
- Drag & drop de fichiers vidéo sur la fenêtre
- Raccourcis : Espace (play/pause), F (plein écran), ←/→ (seek ±5 s), O (ouvrir)

## Depuis les sources

### Prérequis
1. **Python 3.11+**
2. **libmpv** au niveau système :
   - Debian/Ubuntu : `sudo apt install libmpv2 mpv`
   - Fedora : `sudo dnf install mpv-libs`
   - Arch : `sudo pacman -S mpv`
   - macOS : `brew install mpv`
   - Windows : `choco install mpv` puis copier `mpv-2.dll` à côté de `python.exe` (ou dans le PATH)
3. `pip install -r requirements.txt`

Puis **Fichier > Ouvrir…** (Ctrl+O) ou glissez-déposez une vidéo (mkv, mp4, avi…).

## Réglages du glassmorphisme

| Variable | Valeurs | Effet |
|---|---|---|
| `MULTIAUDIO_GLASS` | `1` (défaut), `0` | `0` : thème opaque, aucun flou, aucun timer |
| `MULTIAUDIO_BACKDROP` | `auto`/`acrylic` (défaut), `mica`, `off` | préférence de backdrop natif Windows 11 ; `off` = verre applicatif seulement |

Le backend natif (DWM Acrylic/Mica) n'est demandé que sur une fenêtre Windows 11
22H2+ sans surface vidéo native ; la fenêtre du lecteur (vidéo mpv `--wid`)
utilise le verre applicatif. Coût mesuré du flou en lecture 1080p : ≈ 1.2 % d'un
cœur, aucune frame perdue — voir [GLASSMORPHISM.md](GLASSMORPHISM.md).

## Principe du mixage
À chaque changement (checkbox/slider/bouton), `player/mixer.py` reconstruit :
```
[vid1]null[vo];
[aid1]volume=0.800[a0];[aid3]volume=1.000[a1];
[a0][a1]amix=inputs=2:duration=longest:normalize=0[ao]
```
et l'injecte dans mpv via la propriété `lavfi-complex`.
- `normalize=0` : pas de division automatique du volume (sliders fidèles).
- 1 piste cochée -> pas d'amix ; 0 piste -> `aid=no` (silence).

## Build local en .exe (PyInstaller)
```bash
pip install pyinstaller
pyinstaller --clean --name MultiAudioPlayer --windowed --onefile --add-binary "C:\chemin\mpv-2.dll;." main.py
```

## Build automatique (CI)
Le workflow `.github/workflows/release.yml` construit le `.exe` sur un runner
`windows-latest` et publie une **release** avec l'exécutable à chaque tag `v*`
ou déclenchement manuel.

## Arborescence
```
multi-audio-player/
├── main.py                      # point d'entrée (+ --smoke-test, [fichier])
├── ARCHITECTURE.md              # stack, zones, flux de données, extension
├── GLASSMORPHISM.md             # DA verre, backdrop natif/repli, mesure CPU
├── requirements.txt
├── README.md
├── .github/workflows/release.yml
├── docs/                        # captures de référence (lecture / pause)
├── scripts/
│   └── bench_glass.py           # mesure CPU du verre pendant une lecture 1080p
├── player/
│   ├── __init__.py
│   ├── backend.py               # module de lecture : wrapper python-mpv (signaux Qt)
│   ├── tracks.py                # modèle AudioTrack (enabled/volume/mute/solo)
│   └── mixer.py                 # graphe lavfi-complex + amix dynamique (debouncé)
├── tests/
│   ├── test_mixer_filter.py     # construction du graphe amix
│   ├── test_glass.py            # glassmorphisme + matrice backdrop + flou
│   └── test_skeleton.py         # contrat du squelette (zones + API de lecture)
└── ui/
    ├── __init__.py
    ├── backdrop.py              # backdrop DWM Win11 (Acrylic/Mica) + repli
    ├── glass.py                 # panneaux de verre, aurore, flou temps réel
    ├── main_window.py           # fenêtre principale : assemblage, menus, raccourcis, drag & drop
    ├── video_widget.py          # zone d'affichage vidéo
    ├── controls.py              # barre de contrôle : play/pause/stop/seek/volume/plein écran
    ├── audio_panel.py           # lignes checkbox + slider + M + S
    └── style.py                 # jetons de verre + feuille de style Qt
```
