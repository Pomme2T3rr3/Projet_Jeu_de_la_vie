# Jeu de la Vie — moteur C à chunks creux + interface pygame

Simulateur du Jeu de la Vie de Conway sur grille **infinie**, avec une
représentation **creuse par chunks 16×16** en C, une interface graphique
Python (pygame) et un pont `ctypes`. Les règles sont chargées dynamiquement
depuis une DLL/SO (`int rule(int c[9])`), avec Life (B3/S23) intégré.

## Prérequis

- Un compilateur C11 (`gcc` ou `clang`), `make` et **Python 3.10+** avec
  **pygame 2.x**.
- **Windows** : MinGW-w64 (WinLibs, POSIX/UCRT, x64) fournit `gcc` et
  `mingw32-make`.
- **Linux** : `build-essential` (gcc + make) ; **macOS** : Xcode Command
  Line Tools.

  ```powershell
  python -m pip install pygame
  ```

## Compilation

Depuis la racine du projet :

```powershell
mingw32-make all     # Windows : bin/life.exe + bin/liblife.dll
make all             # Linux / macOS : bin/life + bin/liblife.{so,dylib}
```

| Commande | Effet |
|---|---|
| `make` / `mingw32-make` | CLI + bibliothèque partagée pour la GUI |
| `make test` | compile et lance toutes les suites de tests C |
| `make test_san` | tests C sous ASan/UBSan (Linux/macOS, arbre `bin/san`) |
| `make py_test PYTHON=python` | tests Python headless |
| `make bench` | harnais de performance (facultatif) |
| `make bundle` | bundle PyInstaller dans `dist/GameOfLife/` (optionnel) |
| `make clean` | supprime les artefacts de `bin/` |

Toute la compilation se fait avec `-Wall -Wextra` et doit rester sans
warning. La GUI cherche `bin/liblife.dll` sous Windows, `liblife.so` sous
Linux et `liblife.dylib` sous macOS. Le Makefile détecte la plateforme,
compile les sources en `-fPIC` pour la bibliothèque partagée POSIX et
utilise `-Wl,--export-all-symbols` sous MinGW.

La CI GitHub Actions (`.github/workflows/ci.yml`) compile et lance les
suites C et Python sur Ubuntu et Windows à chaque push et pull request,
plus une tâche Ubuntu dédiée à ASan/UBSan (fuites mémoire et
comportements indéfinis).

### Empaquetage (optionnel)

Pour distribuer la GUI sans Python ni MinGW installés :

```powershell
python -m pip install pyinstaller
mingw32-make bundle        # ou make bundle
```

Le dossier `dist/GameOfLife/` contient `GameOfLife.exe` (ou `GameOfLife`),
`_internal/bin/liblife.dll` et `_internal/patterns/`. L'exécutable se lance
depuis n'importe quel répertoire : les motifs viennent du bundle et les
fichiers modifiables (`life_settings.json`, `save=`, `recordings/`,
`exports/`) sont créés à côté de l'exécutable. Un dossier `patterns/`
placé à côté de l'exécutable est prioritaire sur celui du bundle.

## Lancement

### Interface graphique (pygame)

```powershell
python gui/life_gui.py                    # catalogue intégré, R-pentomino
python gui/life_gui.py -c sim.conf        # motif et règle d'un fichier de config
python gui/life_gui.py --pattern acorn    # motif du catalogue
python gui/life_gui.py --theme nord       # thème pour cette session
python gui/life_gui.py --list-patterns    # liste les motifs disponibles
python gui/life_gui.py --list-themes      # liste les thèmes disponibles
```

À lancer depuis la racine du projet (les chemins `file=`, `rule=`, `save=`
sont relatifs au répertoire courant). Sans `-c`, la GUI démarre sur le
catalogue de motifs et la règle Life, aucun fichier n'est requis.

L'interface est entièrement cliquable : barre de transport (lecture/pause,
pas-à-pas, réinitialisation), curseur de vitesse logarithmique de 1 à
1 000 000 gén./s, mode `MAX`, bouton `REC`, boutons de zoom et `FIT`, et une
barre latérale défilante regroupant les motifs par catégorie.

| Touche / souris | Action |
|---|---|
| Espace | pause / reprise |
| `S` | avance d'une génération (en pause) |
| `R` | recharge le motif courant |
| `M` | bascule le mode `MAX` (débit maximal) |
| `+` / `-` | double / divise par deux la vitesse cible |
| `F` / `Home` | cadre le motif courant |
| molette | zoom autour du curseur (jusqu'à 64 px/cellule) |
| clic gauche (glisser) | peint des cellules (met la simulation en pause) |
| clic droit (glisser) | efface des cellules |
| bouton milieu / `Maj`+glisser / flèches | déplacement de la vue |
| `Ctrl+Z` / `Ctrl+Y` | annuler / refaire un trait |
| `Ctrl+S` | sauvegarde le motif édité |
| `C` | vide la grille (`Ctrl+Z` la restaure) |
| `T` | capture un instantané dans la timeline |
| `[` / `]` | recule / avance d'un instantané |
| `G` | démarre / arrête un enregistrement GIF |
| glisser-déposer | charge un fichier `.rle` ou `.sparse` |
| `F1` / engrenage | ouvre les réglages |
| Échap | quitter (ou fermer les réglages) |

### Thèmes et réglages

`F1` (ou l'engrenage de la barre latérale) ouvre un menu de réglages
persistant, organisé en cinq onglets :

- **Appearance** : 20 thèmes (Midnight, Pure Black, Snow, Gruvbox, Catppuccin
  Mocha/Latte, Tokyo Night, Dracula, Nord, One Dark, Solarized Dark/Light,
  Monokai, Synthwave, Rose Pine, Everforest, Kanagawa, Cyberpunk, Paper, Deep
  Ocean), animations de fond/hover, grille et halo des cellules.
- **Simulation** : 25 règles B/S prêtes à l'emploi (Life, HighLife,
  Day & Night, Seeds, Maze, Coral, Diamoeba, Replicator, etc.), champ
  personnalisé `B.../S...` validé par le moteur C, détection de cycles,
  timeline, pause automatique à l'extinction, prise en compte de la règle
  des fichiers RLE, cadence et durée d'enregistrement GIF.
- **Editing** : pinceau (1, 2, 4 ou 8 cellules), boutons Undo/Redo/Clear et
  rappel des raccourcis de peinture, avec un avertissement sur les traits
  fins (B3/S23 tue les cellules isolées).
- **History** : instantanés de la grille (génération, population, empreinte),
  capture manuelle, effacement, et restauration d'un état par clic.
- **About** : raccourcis et version.

Les changements sont appliqués immédiatement et enregistrés dans
`life_settings.json` (thème, motif courant, vitesse, taille de fenêtre,
options). `--settings fichier.json` choisit un autre fichier et
`--no-settings` désactive la persistance.

Le HUD affiche la génération, la population, le débit mesuré, les fps et,
lorsqu'un cycle est reconnu, sa période.
La vitesse cible est découplée du rendu : la simulation exécute des lots de
générations via `chunk_store_step_n` pendant qu'une image est dessinée à
~60 fps ; une génération coûteuse ne bloque jamais l'interface plus d'une
douzaine de millisecondes. En mode `MAX`, la taille des lots s'adapte au
temps disponible par image.

Si la config contient `end` et `save`, la simulation s'arrête à la
génération `end` et sauvegarde automatiquement le résultat.

Un exemple prêt à l'emploi est fourni : `sim.conf` charge le R-pentomino
(`rpentomino.sparse`), un motif chaotique qui vit plus de 1000 générations.

### Catalogue de motifs

Les motifs sont des fichiers `patterns/<catégorie>/*.sparse` ou `*.rle`
décrits par `patterns/catalog.txt` (une ligne
`catégorie|nom affiché|fichier`). Le catalogue fourni couvre les still
lifes, oscillateurs, vaisseaux, methuselahs et canons classiques, plus une
soupe aléatoire synthétique et deux exemples au format RLE :

| Catégorie | Motifs |
|---|---|
| Still lifes | Block, Beehive, Loaf, Tub, Pond |
| Oscillators | Blinker, Toad, Beacon, Pulsar, Pentadecathlon, Queen Bee Shuttle |
| Spaceships | Glider, LWSS, MWSS, HWSS, Loafer |
| Methuselahs | R-pentomino, Acorn, Diehard, Bunnies |
| Guns | Gosper Glider Gun |
| RLE Samples | Boat, Ship |
| Generators | Random Soup (générée) |

Ajouter un motif revient à déposer un `.sparse` (ou `.rle`) et une ligne
dans `catalog.txt`. Sans `catalog.txt`, la GUI scanne récursivement le
dossier `patterns/` et dérive les noms des fichiers.

### Import / export RLE

Le format RLE (run-length encoded), standard de la communauté Life, est
géré côté Python par `gui/rle_format.py` :

- **Import** : un `.rle` peut venir du catalogue, de `--pattern
  chemin/motif.rle`, d'une config `file=...rle` ou d'un fichier déposé sur
  la fenêtre. Le motif est parsé puis chargé en masse dans le moteur C
  (`chunk_store_set_cells`) ; un fichier illisible est refusé sans toucher
  au motif courant.
- **Règle du fichier** : si l'en-tête contient `rule = ...` (notations
  `B3/S23` ou `23/3`), la règle est appliquée. L'option
  « Apply rule stored in RLE files » de l'onglet Simulation désactive ce
  comportement.
- **Export** : une sauvegarde dont le chemin se termine par `.rle` est
  sérialisée au format RLE. La config C (`savetype=sparse|dense`) n'est pas
  modifiée : la sérialisation reste entièrement côté Python.

### Édition à la souris

Le canevas est éditable à tout moment : un clic gauche (ou un glisser)
peint des cellules, un clic droit efface, et le premier trait met
automatiquement la simulation en pause. Le pinceau (1, 2, 4 ou 8 cellules)
est choisi dans l'onglet **Editing** ; un liseré rappelle son emprise sous
le curseur. Les traits rapides sont interpolés (Bresenham) pour ne jamais
laisser de trou.

Chaque trait est annulable : `Ctrl+Z` défait jusqu'à 100 traits et
`Ctrl+Y` les refait. `Ctrl+S` sauvegarde l'état courant vers le chemin
`save=` de la config, ou vers `edited.sparse` à la racine du projet à
défaut ; une extension `.rle` déclenche l'export RLE. `R` recharge le
motif d'origine du catalogue (les éditions non sauvegardées sont perdues).
`C` vide entièrement la grille pour dessiner depuis zéro ; le vidage est
lui-même annulable avec `Ctrl+Z`.

Attention : le dessin est la grille de départ, il évolue donc selon la règle
courante dès la reprise. En `B3/S23`, une cellule isolée meurt à la
génération suivante et un trait d'une cellule de large disparaît en 1 à 3
générations — à 19 gén./s c'est perçu comme instantané. Pour un dessin qui
survit, utilisez un pinceau plus épais (2, 4 ou 8) ou des formes pleines, et
avancez pas à pas avec `S` pour observer les premières générations. Le mode
`MAX` est automatiquement désactivé dès que vous peignez, sinon une seule
image avalerait des centaines de générations.

### Timeline et détection de cycles

Quand l'option **Timeline snapshots** est active (par défaut), la GUI clone
l'état complet toutes les 50 générations aux vitesses normales (pas en mode
`MAX` ni quand un lot dépasse 50 générations), jusqu'à 24 instantanés (les
plus anciens sont libérés). `T` capture immédiatement l'état courant. `[` remonte
à l'instantané précédent et `]` redescend au suivant ; un clic sur une ligne
de l'onglet **History** restaure directement cette génération. Un instantané
est une copie indépendante : peindre après une restauration ne modifie pas
l'instantané, et rejouer une portion déjà parcourue remplace l'ancienne
branche. Les motifs de plus de 100 000 cellules ne sont pas clonés
automatiquement (la capture manuelle affiche un message).

La détection de cycles hache la grille à chaque lot de générations
(`chunk_store_hash`, XOR indépendant de l'ordre) et mémorise les empreintes
récentes. Dès qu'un état réapparaît, la GUI affiche `PERIOD n` dans le HUD et,
si **Detect cycles and auto-pause** est actif, met la simulation en pause avec
un toast. C'est immédiat pour un still life (période 1) ou un clignotant
(période 2). Les empreintes sont oubliées dès que vous éditez, changez de
règle, rechargez un motif ou restaurez un instantané.

### Enregistrement GIF

Le bouton `REC` de la barre de transport (ou la touche `G`) capture la
fenêtre entière dans un GIF animé, sans dépendance externe : Pillow ou
ffmpeg ne sont pas nécessaires, l'encodeur GIF89a est inclus dans
`gui/gif_writer.py`. Les images sont réduites à 640 px de large au maximum,
quantifiées sur une palette 3-3-2 (256 couleurs) et écrites au fil de l'eau,
donc la mémoire reste constante quelle que soit la durée.

L'onglet **Simulation** règle la cadence (5 à 60 images/s) et la durée ;
à l'expiration, le fichier est finalisé automatiquement. Un second appui sur
`REC` (ou `G`) arrête et sauvegarde immédiatement. Les fichiers vont dans
`recordings/life_AAAAMMJJ_HHMMSS.gif` (dossier ignoré par git) et un
indicateur `REC 12s` apparaît sous le titre pendant la capture.

Options de développement : `--speed N` (débit initial), `--max` (démarrage en
mode `MAX`), `--frames N` (quitte après N images) et `--screenshot f.png`
(enregistre une image puis quitte), utiles pour les tests sans fenêtre
(`SDL_VIDEODRIVER=dummy`).

### Ligne de commande

```powershell
bin/life.exe -c sim.conf
```

Le CLI valide la config, charge la règle et affiche la configuration
(c'est un point d'entrée de développement ; la boucle de simulation est
dans la GUI).

## Format de configuration

Fichier texte `<clé>=<valeur>`, une par ligne. Lignes vides et commentaires
(`#`) autorisés. Le parser est strict : clé inconnue, doublon, ligne sans
`=` ou valeur invalide ⇒ erreur.

| Clé | Défaut | Description |
|---|---|---|
| `file` | (requis) | motif initial (`.sparse` ou `.dense`) |
| `rule` | Life | DLL/SO exportant `int rule(int c[9])` |
| `end` | infini | nombre total de générations |
| `fps` | 60 | rafraîchissements par seconde |
| `step` | 1 | générations par rafraîchissement |
| `save` | aucun | fichier de sortie ; invalide sans `end` |
| `savetype` | `sparse` | `sparse` ou `dense` ; invalide sans `end` + `save` |

Exemple :

```
file=rpentomino.sparse
fps=30
step=1
end=100
save=final.sparse
savetype=sparse
```

## Formats de motif

- **sparse** (texte) : `C N x1 y1 x2 y2 ...` — `N` cellules, coordonnées
  entières signées, séparées par n'importe quels blancs.
- **dense** (binaire) : `'D' (0x44)`, largeur et hauteur en octets, puis
  `ceil(w*h/8)` octets LSB-first, ligne par ligne (gauche→droite, haut→bas).
  La sauvegarde dense translate la boîte englobante en (0,0) et échoue si
  elle dépasse 255×255.

## Architecture

- **Chunks creux 16×16** (256 bits) : table de hachage open-addressing avec
  tombstones, liste doublement chaînée des chunks actifs, pool de chunks
  recyclés, population maintenue incrémentalement.
- **Double buffer** : `chunk_store_step(cur, next, rule)` calcule la
  génération suivante dans `next` (remis à zéro) ; la GUI échange les deux
  stores. `chunk_store_step_n` enchaîne `n` générations en C et échange les
  pointeurs lui-même, ce qui supprime le coût d'un appel Python par
  génération à haute vitesse.
- **Chemin rapide B3/S23 bit-parallèle (SWAR)** : comptage des voisins par
  plans de bits sur des lignes étendues de 18 bits, sans compteur par
  cellule ni lookup de hachage par voisin (~15 000 gén./s soup 256×256,
  ~530 000 gén./s sur un glider avec `-O2`).
- **Règles dynamiques** : `LoadLibraryA`/`GetProcAddress` (Windows) ou
  `dlopen`/`dlsym` (POSIX). Une fenêtre 3×3 entièrement morte donne
  toujours une cellule morte (garde-fou du moteur).
- **Référence de test** : une grille dense (`dense.c`, B3/S23 codé en dur)
  sert d'oracle de parité pour le moteur creux.

## Tests et benchmarks

- `mingw32-make test` : 5 suites assert-based (chunk store, grille dense,
  formats de fichiers, règles dynamiques dont HighLife B36/S23, parser de
  config). Codes de sortie : 0 = tout passe.
- `mingw32-make py_test` : tests Python headless (`tests/python/`) du
  lecteur/écrivain RLE et de son intégration GUI (SDL dummy).
- `mingw32-make bench && bin/bench.exe` : débit sur glider, soup 256×256 et
  tuilage de blinkers.

## Arborescence

```
include/   en-têtes publics (chunks, dense, pattern, rule, sim_config)
src/       moteur C + CLI
tests/     suites C + tests/python/ (RLE, édition) + DLL HighLife
gui/       interface pygame (ctypes), thèmes et réglages persistants
patterns/  catalogue de motifs .sparse/.rle (catalog.txt)
bench/     harnais de performance
bin/       artefacts de compilation (ignoré par git)
```

## Licence

MIT — voir `LICENSE`. Le moteur est réutilisable par le projet de jeu
`life-arena`, qui l'épingle en submodule.

