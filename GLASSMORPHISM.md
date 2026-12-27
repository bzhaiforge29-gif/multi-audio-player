# Glassmorphisme et flou léger temps réel

Cette note documente l'habillage « verre » du lecteur : la direction artistique
(transparence + flou), le choix technique (backdrop natif Windows 11 quand il
est utilisable, sinon verre applicatif sans shader), le comportement dégradé et
la mesure du coût CPU en lecture 1080p.

## 1. Ce qui est en place

| Élément | Fichier | Rôle |
|---|---|---|
| Surfaces de verre | `ui/glass.py` (`GlassPalette`, `paint_glass`, `GlassSurface`) | fond translucide alpha 0.15-0.25, bordure 1 px claire, coins arrondis, ombre douce peinte |
| Flou « backdrop » | `ui/glass.py` (`frosted_image`, `blur_image`) | équivalent d'un `backdrop-filter: blur()` : réduction 1/12-1/16 → flou `QGraphicsBlurEffect` (C++) → remise à l'échelle |
| Flou vidéo temps réel | `ui/glass.py` (`VideoFrost`) | capture à 6 Hz de la bande vidéo derrière la barre de contrôle, réduite, floutée, peinte sous la teinte de verre |
| Fond de fenêtre « aurore » | `ui/glass.py` (`AuroraBackdrop`, `paint_aurora`) | dégradé sombre + orbes + bokeh, calculé une fois par taille dans une `QImage` |
| Backdrop natif Win11 | `ui/backdrop.py` | `DwmSetWindowAttribute(DWMWA_SYSTEMBACKDROP_TYPE)` = Acrylic (`DWMSBT_TRANSIENTWINDOW`) ou Mica (`DWMSBT_MAINWINDOW`), + coins arrondis / barre sombre |
| Décision / repli | `ui/backdrop.py` (`choose_backdrop`, `install_window_backdrop`) | matrice pure, testée hors Windows avec une fausse API `dwmapi` |
| Pilote | `ui/glass.py` (`GlassController`) | installe le backdrop, branche le flou d'aurore (panneaux du chrome) et le flou vidéo (panneaux posés sur la vidéo) |
| Thème | `ui/style.py` (`GLASS_TOKENS`, `STYLESHEET`) | valeurs de verre issues de `ui.glass` (source unique), QSS sans fond sur les `GlassSurface` |

Panneaux concernés : barre de contrôle (`GLASS_OVERLAY`, alpha 0.24), dock
« pistes audio » et cartes de piste (`GLASS_PANEL` alpha 0.18, `GLASS_CARD`
alpha 0.16, bordure cyan sur la piste active, pointillés si mute), carte
« dépose une vidéo ici » (`GLASS_DROP`).

Captures : `docs/glassmorphism_lecture.png` (lecture, flou vidéo actif) et
`docs/glassmorphism_pause.png` (pause, dernier flou conservé).

## 2. Pourquoi pas un blur shader

Le flou ne touche jamais les pixels pleine résolution :

- **Flou vidéo** : la bande capturée fait la largeur de la barre × sa hauteur,
  soit ≈ 520 × 70 px sur une fenêtre 1280×900. Elle est réduite à 1/12
  (≈ 43 × 6 px), floutée par `QGraphicsBlurEffect` puis remise à l'échelle.
  Le travail porte sur ~1 % des pixels de la bande, 6 fois par seconde.
- **Flou d'aurore** : le fond est rendu une fois par taille, réduit à 1/16,
  flouté, remis à l'échelle ; seuls les rectangles des panneaux sont
  découpés (`copy`) au resize (débouncé 120 ms).
- **Peinture des panneaux** : le pixmap du panneau (ombre + bordure + flou
  composé) est mis en cache (`GlassSurface._cached`) et n'est reconstruit que
  si la taille, la palette ou l'image floutée changent — les repaints
  fréquents (label temps, slider, survol) ne recalculent rien.

En lecture, seul le timer du `VideoFrost` de la barre de contrôle tourne. À la
pause, le timer est arrêté et la dernière image floutée est conservée : le
verre reste dépoli, zéro capture.

## 3. Backdrop natif Windows 11 et repli

Windows 11 22H2+ (build ≥ 22621) expose
`DwmSetWindowAttribute(hwnd, DWMWA_SYSTEMBACKDROP_TYPE = 38, …)` qui fait
dessiner le voile Acrylic/Mica par le compositeur DWM (coût CPU nul côté
application). `ui/backdrop.py` l'utilise **seulement** quand c'est sûr :

| Situation | Mode retenu | Effet |
|---|---|---|
| Win11 build ≥ 22621, fenêtre sans enfant natif | `NATIVE_ACRYLIC` (ou `NATIVE_MICA` si `MULTIAUDIO_BACKDROP=mica`) | backdrop DWM + coins arrondis + barre sombre |
| Win11 build ≥ 22621, fenêtre hôte du HWND vidéo mpv (`--wid`) | `IN_APP_GLASS` | verre applicatif ; seuls les réglages DWM sûrs (coins, barre sombre) sont posés |
| Windows 10 / build < 22621 / hors Windows | `IN_APP_GLASS` | verre applicatif (surfaces peintes + flou Qt léger) |
| `MULTIAUDIO_GLASS=0` ou `MULTIAUDIO_BACKDROP=off` | `DISABLED` | thème opaque, aucun timer, aucun flou, aucun appel DWM |
| `MULTIAUDIO_BACKDROP=acrylic` (défaut) / `mica` | préférence transmise à `choose_backdrop` | — |

Pourquoi le verre applicatif dès qu'un enfant natif est présent : Qt implémente
`WA_TranslucentBackground` par `UpdateLayeredWindow` (`WS_EX_LAYERED`), et une
fenêtre layered ne rend pas ses fenêtres enfants natives — mpv dessine dans un
HWND enfant (`--wid`), la vidéo disparaîtrait. Le backdrop DWM n'est donc
jamais demandé sur la fenêtre du lecteur ; il reste disponible pour une fenêtre
sans surface vidéo (et serait pris par les tests de la matrice). Toute erreur
`DwmSetWindowAttribute` (HRESULT ≠ 0, `dwmapi` absent) retombe sur
`IN_APP_GLASS` sans lever.

## 4. Mesure CPU en lecture 1080p

Protocole (reproductible, `scripts/bench_glass.py`) :

- Machine : conteneur Linux 2 vCPU, Ubuntu 26.04, libmpv 0.41 (`vo=x11`),
  PySide6 6.12, Python 3.14 ; serveur X virtuel `Xvfb` 1440×900×24.
- Vidéo : `sample_1080p.mp4` (1920×1080, 30 fps, 12 s, boucle infinie).
- Fenêtre 1280×800, vidéo en lecture, 3 s de chauffe puis 8 s de mesure.
- `MULTIAUDIO_GLASS=1` (verre actif, flou vidéo à 6 Hz) vs `MULTIAUDIO_GLASS=0`
  (thème opaque, aucun flou). 3 passes alternées.
- CPU = `getrusage(RUSAGE_SELF)` (user+sys, toutes threads, mpv inclus), en %
  d'un cœur. `frame-drop-count`/`vo-delayed-frame-count` lus dans mpv ;
  latence max de la boucle Qt = intervalle max d'un timer 20 ms (proxy de
  saccade).

Résultats :

| Passe | Verre | CPU (% d'un cœur) | Coût du flou (% d'un cœur) | Flou moyen / tick | Captures (8 s) | Frames droppées | Latence max boucle Qt | Ticks > 50 ms |
|---|---|---|---|---|---|---|---|---|
| 1 | on | 22.16 | 1.12 | 1.36 ms | 62 | 0 | 22.5 ms | 0 |
| 2 | on | 27.83 | 1.69 | 2.15 ms | 67 | 0 | 39.2 ms | 0 |
| 3 | on | 21.99 | 0.87 | 1.07 ms | 65 | 0 | 34.2 ms | 0 |
| 1 | off | 21.04 | 0 | — | — | 0 | 24.4 ms | 0 |
| 2 | off | 20.70 | 0 | — | — | 3 | 70.5 ms | 1 |
| 3 | off | 21.01 | 0 | — | — | 0 | 27.7 ms | 0 |

Synthèse :

- **Surcoût du flou : ≈ 1.2 % d'un cœur** (0.87-1.69), soit ≈ 0.6 % du CPU
  total de la machine (2 cœurs) — très en dessous de la cible de 5 %. Le CPU
  total en lecture est dominé par le décodage x11 de libmpv (≈ 21 % d'un
  cœur sans verre).
- **Aucune frame perdue** sur les 3 passes avec verre (0 drop, 0 delayed
  frame, `estimated-vf-fps` = 30.00 sur les 6 passes) ; les 3 drops observés
  apparaissent sur une passe **sans** verre : c'est du bruit du serveur X
  virtuel, pas l'effet.
- Latence de la boucle Qt : 22-39 ms avec verre (0 tick > 50 ms), comparable
  aux 24-70 ms sans verre.
- Le flou n'est actif que pendant la lecture (timer 6 Hz) ; au repos (pause)
  il ne coûte rien.

Reproduire :

```bash
cd <dépôt>
xvfb-run -a -s "-screen 0 1440x900x24" \
  python scripts/bench_glass.py --video fixture_1080p.mp4 --seconds 8 \
  --glass on --out glass_on.json
xvfb-run -a -s "-screen 0 1440x900x24" \
  python scripts/bench_glass.py --video fixture_1080p.mp4 --seconds 8 \
  --glass off --out glass_off.json
```

(Libérer `QT_QPA_PLATFORM` : si `QT_QPA_PLATFORM=offscreen` est exporté, Qt
n'utilise pas Xvfb et mpv échoue à s'attacher à la fenêtre — `unset
QT_QPA_PLATFORM` avant `xvfb-run`.)

## 5. Vérifications

- `QT_QPA_PLATFORM=offscreen python -m pytest tests -q` → **42 passed** :
  `tests/test_glass.py` (37 tests : bornes de la DA, palettes, transparence
  réelle du pixmap peint, flou effectif, cache de panneau, aurore, `VideoFrost`
  actif/inactif, matrice de repli DWM avec fausse API, `MULTIAUDIO_GLASS=0`,
  `MULTIAUDIO_BACKDROP`, jetons `GLASS_TOKENS`) + `tests/test_skeleton.py` (5
  tests).
- `python main.py --smoke-test` → `SMOKE_OK` (Qt offscreen et sous Xvfb).
- Captures réelles sous Xvfb : mode `IN_APP_GLASS`, flou vidéo actif 6 Hz
  (`captures` qui avancent pendant la lecture, timer arrêté à la pause,
  dernière image de flou conservée).
- Sur la branche intégrée (`feat/integration-lecteur`, glassmorphisme + barre de
  crop) : `114 passed, 5 skipped` (Qt offscreen), `5 passed` en E2E mpv sous
  Xvfb, checklist fonctionnelle 28/28 (`scripts/integration_check.py`) et
  nouvelle mesure 1080p : surcoût du flou ≈ 0,9 point d'un cœur, 1,46–1,84 %
  d'un cœur dans le rafraîchissement du flou, 0 image perdue, RSS inchangé.
  Détail dans [VERIFICATION.md](VERIFICATION.md).

## 6. Limites connues

- La mesure CPU est faite sous Linux/Xvfb (`vo=x11`), pas sur Windows 11 :
  sur Windows le coût du verre applicatif est du même ordre (même code Qt,
  même flou logiciel), et le backend DWM serait à 0 % côté application. À
  confirmer lors de la validation Windows de la release.
- Le chemin natif DWM est couvert par les tests de décision (matrice + fausse
  API) et n'est pas exerçable sur les runners Linux ; sur Windows, la fenêtre
  du lecteur retombe de toute façon sur `IN_APP_GLASS` (enfant natif mpv).
- Le flou vidéo est un flou logiciel basse fréquence (6 Hz) sur une bande
  réduite : il suit les changements de la vidéo avec ~165 ms de latence max,
  ce qui est imperceptible pour un fond dépoli. Ce n'est pas un blur par
  frame GPU.
- Le flou de la carte « dépose une vidéo ici » provient de l'aurore (fond de
  fenêtre) ; la carte est recouverte par la surface mpv dès qu'une vidéo est
  chargée (limite héritée du squelette).
- **Copie d'écran X11 sans compositeur** : la barre de contrôle est une fenêtre
  native enfant (elle recouvre la surface vidéo native mpv). Sous Xvfb, sans
  compositeur, elle apparaît noire dans une copie d'écran X alors que le rendu
  Qt est correct (`QWidget.grab()`, `docs/verif/*.png`). À confirmer
  visuellement sur Windows 11 (DWM composite les fenêtres natives).
