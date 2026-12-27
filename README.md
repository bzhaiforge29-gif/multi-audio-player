# MultiAudio Player — base du lecteur vidéo Win11 (branche `feat/video-player-crop`)

Lecteur vidéo **Python 3.11+ / PySide6 / python-mpv** avec **mixage audio
multi-pistes en temps réel** via un graphe `lavfi-complex` + `amix` reconstruit
à la volée (débouncé à 150 ms, lecture jamais interrompue).

> **Branche de travail.** Le squelette et la barre de crop ont été développés
> sur **`feat/video-player-crop`**, le glassmorphisme sur **`feat/glassmorphism`**
> et le crop/Cut sur **`feat/barre-crop`** ; l'état intégré et vérifié (les deux
> chantiers fusionnés) est la branche **`feat/integration-lecteur`** de ce dépôt
> (pas de fork) : `main` reste la version livrée v1.1, l'historique, les tags et
> le workflow de release Windows restent au même endroit. Stack et arborescence
> détaillées dans [ARCHITECTURE.md](ARCHITECTURE.md), vérification dans
> [VERIFICATION.md](VERIFICATION.md).

## Lancement

```bash
python -m pip install -r requirements.txt   # PySide6, python-mpv (+ libmpv système)
python main.py                              # lance le lecteur
python main.py video.mkv                    # ouvre directement un fichier
python main.py --smoke-test                 # vérifie le démarrage (affiche SMOKE_OK, code 0)
python main.py --version                    # affiche la version (player/version.py)
python main.py --selftest video.mp4 --report rapport.json   # auto-test complet : lecture + flou + in/out + Cut
```

Sous Linux sans écran : `xvfb-run -a python main.py --smoke-test` ou
`QT_QPA_PLATFORM=offscreen`. Tests :
`QT_QPA_PLATFORM=offscreen python -m pytest tests -q`.
Tests E2E mpv (lecture réellement bornée à la sélection) — **fichier seul, sous
xvfb** : `CROP_E2E=1 xvfb-run -a python -m pytest tests/test_crop_playback_e2e.py -q`.

Vérification automatique : le workflow `.github/workflows/ci.yml` exécute
`python main.py --smoke-test` sur un runner `windows-latest` (x64) et les tests
unitaires sur `ubuntu-latest` (Qt offscreen) à chaque push sur `feat/**`.

Checklist fonctionnelle d'acceptation (ouverture, lecture/pause, seek, volume,
flou glassmorphisme, poignées de crop, Cut, relecture du clip, cas limites
`in = 0` / `out = fin`), exécutable et rejouable :

```bash
xvfb-run -a -s "-screen 0 1440x900x24" python scripts/integration_check.py \
    --mp4 fixtures/sample_1080p.mp4 --mkv fixtures/sample_360p.mkv \
    --short fixtures/sample_short.avi --out rapport.json --screenshots docs/verif
```

Résultats du dernier passage (28/28 points, mesures CPU/mémoire du flou,
limitations) : [VERIFICATION.md](VERIFICATION.md).

## Téléchargement (Windows)

Version courante : **v0.1.0** — voir la
[release v0.1.0](https://github.com/bzhaiforge29-gif/multi-audio-player/releases/tag/v0.1.0)
(notes, limitations, SHA-256).

Télécharger **`MultiAudioPlayer-0.1.0-win64.zip`**, le décompresser où tu veux
(portable, sans installation) et lancer `MultiAudioPlayer.exe`. Le ZIP contient
l'application (`PyInstaller --onedir`), `mpv-2.dll`/`libmpv-2.dll` et
`bin/ffmpeg.exe` + `bin/ffprobe.exe` (Cut et vignettes) : rien d'autre à
installer. Windows 11 x64 requis.

La version est portée par un manifeste unique, `player/version.py`
(`__version__`), affiché dans le titre de la fenêtre et vérifié par le workflow
de release contre le tag `vX.Y.Z`.

## Fonctionnalités
- **Glassmorphisme** : panneaux de verre translucides (alpha 0.15-0.25, bordure 1 px claire, coins arrondis, ombre douce) et flou léger temps réel derrière la barre de contrôle pendant la lecture — détail, repli et mesure CPU dans [GLASSMORPHISM.md](GLASSMORPHISM.md)
- Détection automatique de toutes les pistes audio (`track-list`)
- Case à cocher + slider de volume individuel + **Mute (M)** + **Solo (S)** par piste
- Mix temps réel de toutes les pistes cochées (`amix`)
- Contrôles classiques : play/pause, stop, barre de progression, volume global, plein écran
- Drag & drop de fichiers vidéo sur la fenêtre
- **Barre de crop** sous la vidéo : ruban de vignettes, poignées **début (cyan)** et
  **fin (violette)** déplaçables à la souris (précision à l'image près), zone hors
  sélection assombrie, tête de lecture, temps in/out/durée affichés en direct
- **Lecture limitée à la sélection** : arrêt sur la dernière image de `[in, out]`,
  ou boucle sur la sélection (bouton 🔁 / touche `L`)
- **Cut** : export du clip `[in, out]` en MP4 H.264/AAC (ffmpeg, repli PyAV), écriture
  atomique, progression, annulation (bouton « Annuler ») et erreurs explicites
- Raccourcis : Espace (play/pause), F (plein écran), ←/→ (seek ±5 s),
  `I` (définir le début), `O` (définir la fin), `⌫` (effacer la sélection),
  `L` (boucle), `,`/`.` (±1 image), `Ctrl+Entrée` (Cut), `Ctrl+O` (ouvrir)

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
Le workflow `.github/workflows/release-windows.yml` (déclenché par un tag `v*`
ou manuellement) construit l'exécutable portable sur un runner `windows-latest`,
le teste réellement (`--smoke-test` puis `--selftest` : lecture, flou, in/out,
Cut, relecture), publie la release GitHub avec le ZIP et les notes
`docs/releases/vX.Y.Z.md`, puis **retélécharge l'asset publié** pour le
retester (`verification_release.json`). Le tag doit correspondre à
`__version__` dans `player/version.py`.

Le workflow historique `.github/workflows/release.yml` (push sur `main`) reste
en place pour la lignée v1.x.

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
│   ├── crop.py                  # modèle de sélection [in, out] (pur Python, sans Qt)
│   ├── cutter.py                # découpe ffmpeg / PyAV (atomique, annulable, validée)
│   ├── cut_jobs.py              # CutManager : file de découpes hors thread UI
│   ├── thumbs.py                # extraction des vignettes du ruban (ffmpeg)
│   ├── tracks.py                # modèle AudioTrack (enabled/volume/mute/solo)
│   └── mixer.py                 # graphe lavfi-complex + amix dynamique (debouncé)
├── tests/
│   ├── test_crop_model.py       # invariants in < out, grille d'images, actions de lecture
│   ├── test_crop_bar.py         # poignées à la souris, raccourcis, lecture bornée, Cut
│   ├── test_crop_playback_e2e.py# E2E mpv réel (CROP_E2E=1, xvfb)
│   ├── test_cutter.py           # découpes MP4/MKV/AVI, annulation, rafales, erreurs
│   ├── test_cut_jobs.py         # CutManager (file, annulation, rafale de demandes)
│   ├── test_mixer_filter.py     # construction du graphe amix
│   ├── test_glass.py            # glassmorphisme + matrice backdrop + flou
│   └── test_skeleton.py         # contrat du squelette (zones + API de lecture)
└── ui/
    ├── __init__.py
    ├── backdrop.py              # backdrop DWM Win11 (Acrylic/Mica) + repli
    ├── glass.py                 # panneaux de verre, aurore, flou temps réel
    ├── main_window.py           # fenêtre principale : assemblage, menus, raccourcis, drag & drop
    ├── crop_bar.py              # barre de crop : ruban, poignées, chips, Cut/Annuler
    ├── video_widget.py          # zone d'affichage vidéo
    ├── controls.py              # barre de contrôle : play/pause/stop/seek/volume/plein écran
    ├── audio_panel.py           # lignes checkbox + slider + M + S
    └── style.py                 # jetons de verre + feuille de style Qt
```
