# Jeu de la Vie — moteur C à chunks creux + interface pygame

Simulateur du Jeu de la Vie de Conway sur grille **infinie**, avec une
représentation **creuse par chunks 16×16** en C, une interface graphique
Python (pygame) et un pont `ctypes`. Les règles sont chargées dynamiquement
depuis une DLL/SO (`int rule(int c[9])`), avec Life (B3/S23) intégré.

## Prérequis

- **MinGW-w64** (WinLibs, POSIX/UCRT, x64) avec `gcc` et `mingw32-make`
  dans le `PATH`.
- **Python 3.12** + **pygame 2.x** :

  ```powershell
  python -m pip install pygame
  ```

## Compilation

Depuis la racine du projet :

```powershell
mingw32-make all     # bin/life.exe (CLI) + bin/liblife.dll (GUI)
mingw32-make test    # compile et lance toutes les suites de tests
mingw32-make bench   # harnais de performance (facultatif)
mingw32-make clean   # supprime les artefacts de bin/
```

Toute la compilation se fait avec `-Wall -Wextra` et doit rester sans
warning.

## Lancement

### Interface graphique (pygame)

```powershell
python gui/life_gui.py -c sim.conf
```

À lancer depuis la racine du projet (les chemins `file=`, `rule=`, `save=`
sont relatifs au répertoire courant).

Contrôles :

| Touche / souris | Action |
|---|---|
| Espace | pause / reprise |
| `S` | avance d'une génération (en pause) |
| `+` / `-` | augmente / diminue la vitesse (fps cible) |
| molette | zoom autour du curseur |
| clic-glisser / flèches | déplacement de la vue |
| Échap | quitter |

Le HUD affiche la génération, la population, l'état, les fps et le zoom.
Si la config contient `end` et `save`, la simulation s'arrête à la
génération `end` et sauvegarde automatiquement le résultat.

Un exemple prêt à l'emploi est fourni : `sim.conf` charge le R-pentomino
(`rpentomino.sparse`), un motif chaotique qui vit plus de 1000 générations.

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
  stores.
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
- `mingw32-make bench && bin/bench.exe` : débit sur glider, soup 256×256 et
  tuilage de blinkers.

## Arborescence

```
include/   en-têtes publics (chunks, dense, pattern, rule, sim_config)
src/       moteur C + CLI
tests/     suites de tests + DLL de règle HighLife
gui/       interface pygame (ctypes)
bench/     harnais de performance
bin/       artefacts de compilation (ignoré par git)
```
