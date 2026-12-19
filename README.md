# MultiAudio Player

Lecteur vidéo **Python 3.11+ / PySide6 / python-mpv** avec **mixage audio
multi-pistes en temps réel** via un graphe `lavfi-complex` + `amix` reconstruit
à la volée (débouncé à 150 ms, lecture jamais interrompue).

## Téléchargement (Windows)

Rendez-vous dans l'onglet **Releases** de ce dépôt et téléchargez
`MultiAudioPlayer.exe` (build automatique) ou `MultiAudioPlayer-windows.zip`
(exe + `mpv-2.dll` à placer à côté).

## Fonctionnalités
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

### Lancement
```bash
python main.py
```
Puis **Fichier > Ouvrir…** (Ctrl+O) ou glissez-déposez une vidéo (mkv, mp4, avi…).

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
├── main.py
├── requirements.txt
├── README.md
├── .github/workflows/release.yml
├── player/
│   ├── __init__.py
│   ├── backend.py     # wrapper python-mpv (signaux Qt = thread-safe)
│   ├── tracks.py      # modèle AudioTrack (enabled/volume/mute/solo)
│   └── mixer.py       # graphe lavfi-complex + amix dynamique (debouncé)
└── ui/
    ├── __init__.py
    ├── main_window.py # assemblage, menus, raccourcis, drag & drop
    ├── video_widget.py
    ├── controls.py    # play/pause/stop/seek/volume/plein écran
    ├── audio_panel.py # lignes checkbox + slider + M + S
    └── style.py       # thème sombre
```
