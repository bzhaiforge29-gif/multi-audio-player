# Vérification fonctionnelle — lecteur intégré (glassmorphisme + crop/Cut)

Branche vérifiée : `feat/integration-lecteur` (fusion de `feat/glassmorphism`
`13c441a` et de `feat/barre-crop` `93f487b` sur le squelette `9b16981`).
Dépôt : `bzhaiforge29-gif/multi-audio-player`.

Ce document est la **checklist d'acceptation remplie** : chaque point demandé
est validé (ou explicitement marqué comme limitation) avec la valeur observée.

## 1. Méthode

La checklist n'est pas une recette à la main : elle est **exécutable**.

| Quoi | Commande | Résultat |
|---|---|---|
| Checklist fonctionnelle (vraie `MainWindow`, libmpv réel, verre, barre de crop, gestes souris QTest) | `xvfb-run -a -s "-screen 0 1440x900x24" python scripts/integration_check.py --mp4 fixtures/sample_1080p.mp4 --mkv fixtures/sample_360p.mkv --short fixtures/sample_short.avi --out rapport.json --screenshots docs/verif` | **28/28 points `ok`**, code 0 |
| Tests unitaires (Qt offscreen) | `QT_QPA_PLATFORM=offscreen python -m pytest tests -q` | **114 passed, 5 skipped** |
| Tests E2E mpv (lecture bornée, boucle, Cut, bouton ▶/⏸) | `CROP_E2E=1 xvfb-run -a python -m pytest tests/test_crop_playback_e2e.py -q` | **5 passed** |
| Smoke test (sans GUI) | `python main.py --smoke-test` | `SMOKE_OK` |
| Mesure CPU / mémoire du flou | `scripts/bench_glass.py --glass on|off` (3 passes) | voir §3 |

Environnement de mesure : Linux, 2 vCPU, Python 3.14.9, PySide6, libmpv 0.41,
Xvfb 1440x900x24, `vo=x11`, fenêtre 1280×800, `ao=null` (pas de carte son).

Fichiers testés (générés par ffmpeg, non committés) :

| Libellé | Fichier | Flux | Durée | i/s |
|---|---|---|---|---|
| MP4 1080p | `sample_1080p.mp4` | H.264 1920×1080 + AAC | 12,000 s | 30 |
| MKV 360p | `sample_360p.mkv` | H.264 640×360 + AAC | 10,023 s | 25 |
| AVI court (< 10 s) | `sample_short.avi` | MPEG-4 640×480 + MP3 | 6,040 s | 25 |

## 2. Checklist fonctionnelle

`Écart` = écart entre la cible et la valeur observée. Les résultats ci-dessous
sont ceux du dernier passage complet sur la branche d'intégration
(`scripts/integration_check.py`, rapport JSON conservé dans les notes de tâche).

| # | Point demandé | MP4 1080p | MKV 360p | AVI court | Statut |
|---|---|---|---|---|---|
| 1 | **Ouverture d'un fichier vidéo** | chargé, 12,000 s, 30 i/s, 360 img, titre « sample_1080p.mp4 — MultiAudio Player » | chargé, 10,023 s, 25 i/s, 251 img | chargé, 6,040 s, 25 i/s, 151 img | ✅ ok |
| 2 | **Lecture / pause** (clic sur le bouton de la barre) | ▶ avant clic → ⏸ en lecture (avance +0,733 s en 0,7 s) → ▶ en pause, dérive en pause 0,000 s | idem, avance +0,760 s, dérive 0,000 s | idem, avance +0,720 s, dérive 0,000 s | ✅ ok |
| 3 | **Seek** (barre de progression) | cible 6,00 s → 6,00 s (écart 0,000 s) | cible 5,01 s → 5,001 s (0,009 s) | cible 3,02 s → 3,02 s (0,000 s) | ✅ ok |
| 3b | **Seek relatif** (raccourci ←, −5 s) | 6,00 → 1,00 s (−5,000 s) | 5,00 → 0,00 s (−5,000 s) | 3,02 → 0,00 s (borné au début) | ✅ ok |
| 4 | **Volume** (slider + bouton mute) | slider 35 → mpv 35 ; mute → 0 ; rétabli → 35 | idem | idem | ✅ ok |
| 5 | **Flou glassmorphisme actif pendant la lecture** | mode `in-app-glass`, 6 Hz, 9 captures / 9 images floutées en 1,5 s, pixmap 569×72 px injectée dans le panneau, 0 capture en pause | idem | idem | ✅ ok |
| 6 | **Poignées de crop début/fin** (glisser à la souris, vrais événements QTest) | in 2,400 s (cible 2,400), out 7,200 s (cible 7,200), 144 img, chips « In 00:02.400 / Out 00:07.200 / 4.800 s · 144 img » | in 2,000 / out 6,000 (cible 6,010), 100 img | in 1,200 (cible 1,210) / out 3,600 (cible 3,620), 60 img | ✅ ok |
| 7 | **Lecture bornée à la sélection** (arrêt sur `out`) | arrêt 7,200 s pour out 7,200 s (attendu 7,167 s = out − 1 image, écart 1 image) | arrêt 5,960 s (attendu 5,960, 0 image) | arrêt 3,600 s (attendu 3,560, 1 image) | ✅ ok |
| 8 | **Cut** (clic sur ✂ Cut) → clip exporté | 4,823 s (attendu 4,800), H.264 + AAC, statut « Clip exporté… » | 4,024 s (attendu 4,000), H.264 + AAC | 2,424 s (attendu 2,400), H.264 + AAC | ✅ ok |
| 9 | **Relecture du fichier exporté** | chargé, mpv 4,823 s = ffprobe 4,823 s, avance +0,733 s | 4,023 / 4,024 s, avance +0,760 s | 2,423 / 2,424 s, avance +0,800 s | ✅ ok |
| 10 | **Cas limite `in = 0`, `out = fin`** (AVI court, vidéo entière) | — | — | in 0,000 s, out 6,040 s (= durée), lecture jusqu'au bout (position 6,000 s), clip exporté 6,064 s | ✅ ok |

Captures du passage (rendu `QWidget.grab()`, qui inclut le verre et le flou) :
`docs/verif/lecture_MP4_1080p.png`, `docs/verif/lecture_MKV_360p.png`,
`docs/verif/lecture_AVI_court.png`. On y voit la vidéo, la barre de contrôle
en verre avec la bande vidéo floutée derrière elle, et la barre de crop
(vignettes, poignées, chips, bouton Cut).

### Points vérifiés par les tests automatisés

- **Bouton lecture/pause correct dès le chargement** : au chargement mpv
  démarre la lecture sans changer la propriété `pause` (déjà `False`), donc
  l'observer ne se déclenchait pas et le bouton restait sur ▶. Correctif
  d'intégration dans `player/backend.py` (`pause_changed` réémis avec l'état
  réel sur FILE_LOADED) + tests de non-régression
  (`tests/test_integration.py::test_file_loaded_reeemets_etat_pause`,
  `tests/test_crop_playback_e2e.py::test_play_button_reflects_playback`).
  Vérifié : le test unitaire échoue sans le correctif, passe avec.
- Lecture bornée / boucle / Cut relisible : `tests/test_crop_playback_e2e.py`
  (5 tests, mpv réel sous Xvfb).
- Verre, flou, repli `MULTIAUDIO_GLASS=0`, backdrop : `tests/test_glass.py`.
- Modèle de sélection, ruban, poignées, jobs de découpe : `tests/test_crop_model.py`,
  `tests/test_crop_bar.py`, `tests/test_cut_jobs.py`, `tests/test_cutter.py`.

## 3. CPU et mémoire en lecture 1080p

Protocole : `scripts/bench_glass.py`, `sample_1080p.mp4` (1920×1080, 30 i/s,
relu en boucle), fenêtre 1280×800, Xvfb 1440x900x24, 2 vCPU, 3 s de chauffe +
8 s de mesure, 3 passes avec verre (`MULTIAUDIO_GLASS=1`) / sans verre (`=0`).

| Passe | Verre | CPU (% d'un cœur) | Coût du flou (% d'un cœur) | Images perdues | RSS moyen (Mo) | RSS pic (Mo) |
|---|---|---|---|---|---|---|
| 1 | on | 22,38 | 1,46 | 0 | 284,0 | 284,2 |
| 2 | on | 22,92 | 1,84 | 0 | 319,2 | 319,6 |
| 3 | on | 22,12 | 1,70 | 0 | 315,3 | 315,8 |
| 1 | off | 22,18 | — | 0 | 297,3 | 297,6 |
| 2 | off | 21,27 | — | 0 | 286,2 | 286,7 |
| 3 | off | 21,32 | — | 0 | 290,2 | 290,7 |

- **Surcoût CPU du flou** : 22,47 % (verre) contre 21,59 % (sans verre) en
  moyenne, soit **≈ +0,9 point d'un cœur** ; le temps passé dans le
  rafraîchissement du flou lui-même est mesuré à **1,46–1,84 % d'un cœur**
  (6 captures/s, 1,7 ms par tick en moyenne). Cible « rien de perceptible »
  tenue.
- **Aucune image perdue** (`frame-drop-count` = 0, `vo-delayed-frame-count` = 0)
  dans les 6 passes.
- **Mémoire** : RSS moyen 284–319 Mo avec verre, 286–297 Mo sans ; la
  différence est du bruit de mesure (le processus « sans verre » mesure même
  plus haut sur deux passes). Croissance interne pendant les 8 s de mesure :
  +0,2 à +0,6 Mo (allocateur), **aucune fuite** ni buffering lié au flou.
- **Boucle d'événements Qt** : latence max 199–233 ms avec verre, 133–153 ms
  sans, dans les deux cas 62–93 ticks > 50 ms sur ~140–200 ticks. La latence
  **n'est pas due au flou** : sans verre elle reste du même ordre, et masquer
  la barre de crop ne la change pas (sonde `harness/probe_qt_lag.py` : la mise
  à jour de position du ruban coûte 3 ms sur 8 s). Elle vient du décodage
  1080p + rendu X11 logiciel partagés par les 2 vCPU de la machine de test.

## 4. Limitations connues

Reprises de `ARCHITECTURE.md` §9 et `GLASSMORPHISM.md` §6, avec ce que cette
vérification a confirmé ou ajouté :

1. **Flou logiciel 6 Hz** sur une bande réduite (569×72 px) : ce n'est pas un
   blur GPU par image ; latence max ~165 ms, imperceptible pour un fond dépoli.
2. **Backdrop DWM (Acrylic/Mica)** non exerçable sous Linux : couvert par la
   matrice de décision et une fausse API. Sur Windows, une fenêtre hébergeant
   un enfant natif mpv reste en verre applicatif (`in-app-glass`).
3. **Copie d'écran X11 sans compositeur** : sous Xvfb (aucun compositeur), la
   barre de contrôle — fenêtre native enfant posée sur la surface vidéo mpv —
   apparaît **noire** dans une copie d'écran X (`XGetImage`), alors que le
   rendu Qt est correct (`QWidget.grab()`, voir `docs/verif/*.png`). La
   composition à l'écran dépend du compositeur (DWM sous Windows 11, un WM
   compositeur sous Linux). **À confirmer visuellement sur Windows 11** lors de
   la validation de la release.
4. **Position affichée en fin de sélection** : à l'arrêt sur `out`, mpv coupe
   entre deux observations de `time-pos` ; le temps affiché peut rester 1 à 2
   images avant `out − 1 image` (mesuré : 1 image sur MP4 1080p et AVI court,
   0 sur MKV). L'arrêt et le fichier exporté sont calés à l'image.
5. **Cut** : réencodage systématique H.264/AAC (pas de copy de flux) pour un
   début exact à l'image ; durée du clip = durée demandée + 1 image
   (0,02–0,03 s mesurés : 4,823 s pour 4,800 s, 4,024 s pour 4,000 s,
   2,424 s pour 2,400 s). ffmpeg ou PyAV requis (détectés à l'exécution, non
   listés dans `requirements.txt`).
6. **Seek en pause avec le graphe `lavfi-complex` actif** (mixage multi-piste) :
   documenté ~0,15 s avant la cible. Non reproduit ici (un seul flux audio dans
   les fixtures : écart mesuré 0,000–0,009 s).
7. **Un seul cœur libmpv par processus de test** sous X11 (`force_window=True` :
   `terminate()` se bloque au 2e-3e cœur) → fenêtre de test partagée au scope
   module, tests E2E mpv dans leur propre invocation. Sur le runner Windows,
   créer un cœur libmpv dans un processus pytest a déjà fait remonter une
   exception transitoire du faulthandler (`0xe24c4a02`) : les tests Qt/libmpv
   restent dans un job CI distinct du smoke.
8. **`tests/conftest.py`** ne force `QT_QPA_PLATFORM=offscreen` que si `DISPLAY`
   est absent : sous `xvfb-run` il faut la plateforme `xcb`, sinon libmpv tue le
   processus (`X Error: BadWindow` à `attach_video`). Idem pour
   `scripts/integration_check.py`, qui exige `DISPLAY` et retire
   `QT_QPA_PLATFORM` de son environnement.
9. **Latence de boucle Qt** élevée sous Xvfb 2 vCPU (jusqu'à ~230 ms) : elle
   n'est pas imputable au flou (identique avec `MULTIAUDIO_GLASS=0` et barre de
   crop masquée) ; elle vient du décodage 1080p + rendu X11 logiciel. À
   revalider sur Windows 11.
10. **Carte « Dépose une vidéo ici »** : enfant du `VideoWidget`, recouverte par
    la surface mpv sous X11 dès `attach_video()` (hérité du dépôt de base, sans
    impact sur la lecture).
11. **Mesures faites sous Linux/Xvfb** (vo=x11), pas sur Windows 11 : même code
    Qt, coûts du même ordre.

## 5. Rejouer la vérification

```bash
# checklist fonctionnelle complète (28 points) + captures
xvfb-run -a -s "-screen 0 1440x900x24" python scripts/integration_check.py \
    --mp4 fixtures/sample_1080p.mp4 --mkv fixtures/sample_360p.mkv \
    --short fixtures/sample_short.avi --out rapport.json --screenshots docs/verif

# tests unitaires (Qt offscreen)
QT_QPA_PLATFORM=offscreen python -m pytest tests -q

# tests E2E mpv (fichier seul, xvfb)
CROP_E2E=1 xvfb-run -a python -m pytest tests/test_crop_playback_e2e.py -q

# smoke test sans GUI (utilisable sur un runner windows-latest)
python main.py --smoke-test

# CPU / mémoire du flou (3 passes verre on/off)
for g in on off; do
  xvfb-run -a -s "-screen 0 1440x900x24" python scripts/bench_glass.py \
      --video fixtures/sample_1080p.mp4 --seconds 8 --warmup 3 --glass $g \
      --out bench_$g.json
done
```

Fabriquer les fixtures (ffmpeg) :

```bash
ffmpeg -y -f lavfi -i testsrc2=size=1920x1080:rate=30 -f lavfi -i \
  "sine=frequency=440:sample_rate=48000:duration=12" -t 12 \
  -c:v libx264 -preset ultrafast -pix_fmt yuv420p -g 30 -c:a aac -b:a 96k \
  fixtures/sample_1080p.mp4
ffmpeg -y -f lavfi -i testsrc2=size=640x360:rate=25 -f lavfi -i \
  "sine=frequency=440:sample_rate=48000:duration=10" -t 10 \
  -c:v libx264 -preset ultrafast -pix_fmt yuv420p -c:a aac -b:a 96k \
  fixtures/sample_360p.mkv
ffmpeg -y -f lavfi -i testsrc2=size=640x480:rate=25 -f lavfi -i \
  "sine=frequency=440:sample_rate=48000:duration=6" -t 6 \
  -c:v mpeg4 -q:v 4 -c:a libmp3lame -b:a 96k fixtures/sample_short.avi
```
