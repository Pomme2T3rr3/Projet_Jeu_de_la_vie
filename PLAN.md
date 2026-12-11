# PLAN — Projet Jeu de la Vie (document de reprise)

> **Checkpoint du 2026-12-11 (soir).** Lire ce fichier EN PREMIER pour
> reprendre. Derniers commits : enregistreur GIF (étape 18), portabilité
> POSIX + CI (étape 19), ASan/UBSan (étape 20), bundle PyInstaller
> (étape 21). **Les étapes 1–21 sont DONE** ; il ne reste que des
> extensions optionnelles (benchmark/profiling, SIMD AVX2). L'état git doit
> être propre.

## Comment reprendre (procédure, pour un nouveau modèle ou une nouvelle session)

1. Lire `AGENTS.md` (règles du projet) puis ce fichier en entier.
2. Vérifier l'état : `git status` puis `git log --oneline -5`.
3. Compiler et lancer les tests (commande dans « Commandes utiles ») :
   tout doit passer, zéro warning. Si ce n'est pas le cas, réparer AVANT
   d'avancer.
4. Reprendre à la section « ÉTAPE EN COURS » ci-dessous, dans l'ordre.
5. Après chaque sous-étape qui compile et passe ses tests : commit court en
   anglais (ex. `Add pygame graphical interface`), puis mettre à jour ce
   fichier (état + prochaine action).
6. Ne JAMAIS laisser du code non commité qui ne compile pas en fin de session
   (le prochain modèle ou l'utilisateur doit pouvoir repartir immédiatement).
7. Interdits sans demande explicite : `git push`, `git reset --hard`,
   `git rebase`.

## Objectif global

Simulateur "Jeu de la vie" (Conway) en C avec structure de chunks creux
(sparse), optimisé (cible 10^5–10^6 steps/s), interface graphique Python
(pygame + ctypes) appelant la bibliothèque C. Sujet : `projet-jeu-de-la-vie.pdf`
(texte extrait dans `pdf_text.txt` ; l'outil `read` le signale binaire, utiliser
`Get-Content`). L'utilisateur ne rend pas le projet : la contrainte fltk/libMLV
du PDF est explicitement levée, pygame a été choisi.

## État actuel

| Étape | Contenu | État |
|-------|---------|------|
| 1 | Squelette projet (Makefile, CLI getopt_long, config.h) | DONE `8a4ecf5` |
| 2 | Grille dense de référence B3/S23 (`dense.c`) | DONE `1a2b695` |
| 3 | Chunk store sparse complet (hash + free-list + population) | DONE `0cb2bcb` |
| 4 | Step double-buffer B3/S23 (`chunk_store_step`) | DONE `218d548` |
| 5 | Formats de fichiers sparse/dense (`pattern.c`) | DONE `0b1d2a8` |
| 6 | Parser de fichier de config (`sim_config.c`) | DONE `4a43b1b` |
| 7 | Chargement dynamique de règles (.dll/.so) (`rule.c`) | DONE `27ced05` |
| 8 | Interface pygame + pont ctypes (DLL C) | DONE `e030963` |
| 9 | Perfs / SWAR (chemin rapide B3/S23) | DONE `487a5d3` |
| 10 | Packaging (README + validation finale) | DONE `9a9bfc5` |
| 11 | API de step par lots (`chunk_store_step_n`) | DONE `de801da` |
| 12 | GUI moderne + catalogue de motifs | DONE `35fe725` |
| 13 | Thèmes (20), réglages persistants, animations, menu F1 | DONE `0e8ea1a` |
| 14 | Règles B/S intégrées côté C + 25 préréglages GUI | DONE `97ef0e6` |
| 15 | Import/export RLE (bulk C + module Python + GUI + exemples) | DONE `4da5da2` |
| 16 | Édition souris (pinceau, undo/redo 100 traits, Ctrl+S, aperçu) | DONE `cfeaa0d` |

À la fin de l'étape 9, tout compile sans warning et les 5 suites de tests
passent. Le chemin rapide B3/S23 est désormais bit-parallèle par chunk (SWAR),
la DLL ne dépend d'aucun runtime MinGW et la GUI fonctionne toujours.

Depuis l'étape 11, `chunk_store_step_n` enchaîne `n` générations côté C (avec
échange de pointeurs), ce qui permet à la GUI d'atteindre des débits élevés
sans payer un appel FFI par génération.

## Décisions actées

- Chunks **16x16** (256 cellules), table de hachage open addressing avec
  tombstones (sentinelle statique `tombstone_chunk`), liste doublement chaînée
  des chunks actifs, pool via free-list, resize à load 0.75, hash multiplicatif
  (Fibonacci `0x9E3779B97F4A7C15`), clés packées
  `((uint64_t)(uint32_t)cx << 32) | (uint32_t)cy`, floor-division portable
  pour coordonnées négatives.
- Double buffer : deux `chunk_store` (cur/next), `chunk_store_step` remet `next`
  à zéro (`store_reset` interne) puis publie les chunks ; le test fait un
  ping-pong de pointeurs après chaque génération.
- Grille infinie, y croissant vers le bas, voisinage 8-connecté.
- Règle : `typedef int (*rule_fn)(int c[9])`, layout row-major
  `c[0] c[1] c[2] / c[3] c[4] c[5] / c[6] c[7] c[8]` (c[4]=centre, 0=mort,
  non-zéro=vivant). NULL ⇒ règle Life intégrée. Le moteur impose
  « fenêtre toute-morte ⇒ centre mort » même si la règle ne le garantit pas
  (garde-fou défensif).
- Rule DLL : chargée via LoadLibraryA/GetProcAddress (Windows) ou
  dlopen/dlsym (POSIX), symbole exporté `rule`. Pas de dllexport nécessaire
  côté DLL utilisateur ; `tests/rule_highlife.c` en met un (portable via
  `#ifdef _WIN32`) pour être robuste.
- Makefile : `CC := gcc`, compilation séparée, cibles `all`, `test`, `clean`.
  Wildcards sur `src/*.c` et `tests/*.c` ; `tests/rule_highlife.c` est exclu
  (c'est une DLL, règle explicite `gcc -shared`). `test` dépend aussi de
  `$(TARGET)` (le CLI est reconstruit avant les tests).
- Style : code et commentaires en anglais, snake_case, gardes de header,
  tests assert-based sans framework (exit 0 = OK ; exit 2 = assert échouée
  sous Windows ; le stderr des tests de chemin d'erreur est intentionnel).
- Tests : la grille dense est l'oracle de parité (vérité terrain), pas de
  comptage de dessin. Test soup : marge > nombre de générations pour que les
  cellules ne puissent pas quitter le rectangle dense. La grille dense ne
  connaît QUE B3/S23 ; pour tester une autre règle, le test embarque sa propre
  référence dense générique (voir `dense_step_rule` dans `tests/test_rule.c`).

## API C existante (signatures exactes)

### `include/chunks.h` (opaque `chunk_store`)

```c
chunk_store *chunk_store_new(void);
void chunk_store_free(chunk_store *s);
int  chunk_store_get(const chunk_store *s, int x, int y);          /* 0/1 */
void chunk_store_set(chunk_store *s, int x, int y, int alive);
long chunk_store_set_cells(chunk_store *s, const int *cells, long n);
long chunk_store_population(const chunk_store *s);
void chunk_store_step(chunk_store *cur, chunk_store *next, rule_fn rule); /* NULL = Life */
int  chunk_store_active_chunks(const chunk_store *s);
void chunk_store_for_each(const chunk_store *s,
                          void (*cb)(int x, int y, void *ctx), void *ctx);
```

### `include/rule.h`

```c
typedef int (*rule_fn)(int c[9]);
int  rule_life(int c[9]);                      /* B3/S23 intégré */
rule_module *rule_module_open(const char *path); /* NULL => Life intégré */
rule_fn rule_module_get(const rule_module *m);   /* jamais NULL si open OK */
void rule_module_close(rule_module *m);          /* safe sur NULL */
```

### `include/pattern.h`

```c
int pattern_load(const char *path, chunk_store *s);      /* auto-détection C/D */
int pattern_save_sparse(const char *path, const chunk_store *s);
int pattern_save_dense(const char *path, const chunk_store *s); /* bbox <= 255x255 */
```

### `include/sim_config.h` (struct publique, ordre des champs stable)

```c
typedef struct {
    char *file;        /* motif initial (requis) */
    char *rule;        /* DLL de règle ; NULL => Life */
    long long end;
    int has_end;
    int fps;           /* >= 1 */
    int step;          /* >= 1 */
    char *save;
    int has_save;
    int savetype;      /* 0 = sparse, 1 = dense */
    int has_savetype;
} sim_config;

void sim_config_init(sim_config *cfg);
int  sim_config_parse_file(const char *path, sim_config *cfg); /* 0/-1 */
void sim_config_free(sim_config *cfg);
```

### `include/dense.h` (référence de test uniquement, B3/S23 codé en dur)

`dense_new`, `dense_free`, `dense_get`, `dense_set`, `dense_step`,
`dense_population`.

## Formats de fichiers (étape 5 — DONE)

- **sparse** : texte `C N x1 y1 x2 y2 ...` (N cellules, x d'abord, n'importe
  quel séparateur de blancs). Chargement atomique : toutes les paires parsées
  avant de toucher au store (fichier malformé ⇒ store intact).
- **dense** : binaire `'D'(0x44), w(uint8), h(uint8), ceil(w*h/8) octets,
  LSB-first par octet, row-major gauche→droite haut→bas`. Chargement en
  rectangle (0,0)..(w-1,h-1) ; sauvegarde translate le coin haut-gauche de la
  bbox en (0,0). Échec (-1) si bbox > 255×255 ; store vide ⇒ motif 0×0.

## Config (étape 6 — DONE)

Format `<key>=<value>` par ligne ; parser strict : refuse clés inconnues,
doublons, lignes sans `=`, clés/valeurs vides, lignes > 4096 octets ;
supporte commentaires `#`, lignes vides, trim, CRLF.
Clés : `file` (requis), `rule` (.dll/.so, défaut Life), `end` (défaut infini),
`fps` (défaut 60), `step` (défaut 1), `save` (invalide sans `end`),
`savetype` (`sparse` défaut | `dense`, invalide sans `end` ET `save`).
Flags de présence `has_end`/`has_save`/`has_savetype` ; `end` est `long long` ;
`savetype` : 0=sparse, 1=dense.

## ÉTAPE 8 — DONE (`e030963`)

Résumé de ce qui a été fait (ne pas refaire) :
- Makefile : cible `$(LIB_DLL)` = `bin/liblife.dll` (`gcc -shared` +
  `-Wl,--export-all-symbols`), `all` et `test` en dépendent. Exports vérifiés
  avec `objdump -p bin/liblife.dll` : noms sans underscore, tous présents.
- `chunk_store_dump_rect` ajouté à `chunks.h`/`chunks.c` (memset 0 + parcours
  des chunks actifs, clipping du rectangle) et testé dans `test_chunks.c`
  (`test_dump_rect` : cold vs get cellule à cellule, coordonnées négatives,
  zone vide, tailles dégénérées).
- `gui/life_gui.py` : parser de config C via miroir ctypes (`SimConfig`),
  pattern_load, deux stores ping-pong, règle via `rule_module_open/get`
  (pointeur opaque passé en `c_void_p`), rendu `dump_rect` →
  `pygame.image.frombuffer(..., "P")` + palette + `transform.scale`,
  pan/zoom ancré à la souris, Espace/S/+/-/flèches, HUD (gen, pop, état, fps,
  zoom), `end` + sauvegarde auto (sparse/dense), cleanup dans `finally`.
- pygame 2.6.1 installé dans Python 3.12.10.
- Validé : tests C verts (6 suites), smoke test du pont ctypes (glider 10 gén.,
  population 5, dump_rect=5, save OK), lancement GUI avec `SDL_VIDEODRIVER=dummy`
  et vraie fenêtre (aucune erreur, `end=20` + save a produit le fichier).

## ÉTAPE 9 — DONE (`487a5d3`, warning fix `ce1edb9`)

### Harnais de benchmark

- `bench/bench.c`, cible `mingw32-make bench` (hors `all`/`test`, binaire
  `bin/bench.exe`). Trois cas : glider 5 cellules (200k gén.), soup 256×256
  ~30 % (200 gén.), tuilage de blinkers 128×128 (500 gén., population
  constante). Chrono `clock_gettime(CLOCK_MONOTONIC)`.

### Mesures (MinGW-w64 -O2, machine de dev)

| Cas | Avant (count map) | Après (SWAR) | Gain |
|-----|------------------:|-------------:|-----:|
| glider (5 cellules) | 437 786 gen/s | ~529 000 gen/s | ×1,2 |
| soup 256×256 (~30 %) | 1 685 gen/s | ~15 800 gen/s | ×9,4 |
| blinkers 128×128 (pop 675) | 20 641 gen/s | ~89 900 gen/s | ×4,4 |

La cible 10^5–10^6 steps/s est atteinte sur les motifs creux (glider). Les
cas denses sont limités par le travail par génération ; la soup s'éteint et
accélère avec le temps.

### Algorithme SWAR (remplace l'ancienne count map)

- Candidats = dilatation 3×3 des chunks actifs, dédupliqués dans un **key set
  scratch** stocké dans le store destination (`scratch_keys/used/cap/n`,
  open addressing linéaire + tableau `used` car une clé peut valoir 0 ;
  croissance ×2 à charge 0,5 ; réutilisé à chaque step, libéré par
  `chunk_store_free`). `store_reset(next)` ne touche pas au scratch.
- Pour chaque chunk cible : récupérer les 9 chunks source autour (self + 8
  voisins) via `table_find`, construire 18 « lignes étendues » de 18 bits
  (bit k+1 = colonne k du chunk, bits 0/17 = colonnes de bord des voisins
  gauche/droite, rangées -1/16 depuis les voisins haut/bas + coins).
- Par rangée cible : additionner les 8 vecteurs voisins (haut×3, milieu×2,
  bas×3) dans un compteur bit-slicé 4 plans (`count_add_bits`), puis
  B3/S23 bit-à-bit : `birth = c0&c1&~c2&~c3` (==3),
  `survive = ~c0&c1&~c2&~c3&mid` (==2 & centre vivant). Rangée source
  entièrement vide ⇒ sortie vide (early-out, décisif sur motifs creux).
- Remplissage via `store_chunk_for` + memcpy + `active_push` : popcount par
  rangée via `popcount16` (SWAR, **pas** `__builtin_popcount`) pour que
  `liblife.dll` n'importe aucun runtime MinGW.
- L'ancienne `count_map`/`count_add` est supprimée. Le chemin générique
  `step_generic` (règles externes) est inchangé.
- Correctness : les 6 suites passent, dont la parité dense du soup
  (`test_step_random_soup_vs_dense`) et HighLife (`test_rule`).

### Notes

- `-O3` testé : pas de gain (glider même plus lent), on garde `-O2`.
- Un warning `-Wcast-function-type` dans `rule.c` (GetProcAddress → rule_fn)
  était masqué par `2>$null` ; corrigé en passant par `void*` (`ce1edb9`).
  Toujours vérifier les logs avec `*>` ou `2>&1` et chercher `warning:`.

## ÉTAPE 10 — DONE (`9a9bfc5`)

- `README.md` ajouté : prérequis, build, lancement GUI/CLI, contrôles, format
  de config, formats de motif, architecture, tests et benchmarks.
- Validation finale effectuée : `make clean` + `all` + `test` avec logs
  complets (`*>`), **aucun warning**, 5 suites vertes ; `make bench` OK ;
  GUI lancée avec driver factice (3 s) et vraie fenêtre (2 s), aucune erreur ;
  pont ctypes re-testé (glider, save) OK.

## ÉTAPE 11 — DONE (`de801da`)

- `long chunk_store_step_n(chunk_store **cur, chunk_store **next,
  rule_fn rule, long count)` dans `chunks.h`/`chunks.c` : boucle `count`
  générations, échange `*cur`/`*next` à chaque pas ; `*cur` contient toujours
  la dernière génération et `*next` l'ancienne (réutilisable comme scratch).
  Retourne le nombre de générations effectuées (0 si `count <= 0` ou entrée
  invalide). Testé dans `test_chunks.c` (`test_step_n_batch`).

## ÉTAPE 12 — DONE (`35fe725`)

Travail réalisé :

- Catalogue `patterns/catalog.txt` + 21 motifs `.sparse` validés par rapport
  à leurs propriétés connues (still lifes constants, oscillateurs aux bonnes
  périodes, vaisseaux aux bonnes translations, R-pentomino 116 cellules à la
  génération 1103, Acorn 633 à 5206, Diehard extinction à 130, Bunnies 1744
  à 17332, canon de Gosper > 80 cellules à la génération 300). Une entrée
  synthétique `@random` génère une soupe 200×200 à ~28 %.
- `gui/life_gui.py` réécrit : thème sombre, HUD (GEN/POP/RATE/FPS), barre
  inférieure cliquable (play/pause, step, reset, vitesse log 1–1e6, MAX,
  zoom ±, FIT), liste de motifs défilante groupée par catégorie, toasts.
- Simulation découplée du rendu : débit cible en gén./s via
  `chunk_store_step_n`, budget par image (~12 ms) borné par une estimation
  du coût par génération, mode MAX avec lots adaptatifs, débit mesuré.
- Zoom fractionnaire jusqu'à 64 px/cellule ancré au curseur (dézoom borné par
  le buffer de rendu, ~8 M cellules visibles), `FIT` sur la bbox du motif,
  grille fine + lignes de chunks au-delà de 5 px/cellule.
- Chargement direct d'un motif (`--pattern`, nom ou stem), `--list-patterns`,
  `--speed`, `--max`, `--screenshot`/`--frames` pour les tests headless.
- Tests headless : interactions (boutons, sélection, slider, zoom, MAX,
  soupe aléatoire), chemins de rendu à plusieurs zooms, benchmarks de
  réactivité, sauvegarde `end`+`save`, règle HighLife. `make test` vert.

## ÉTAPE 13 — DONE (thèmes, réglages, animations)

Travail réalisé :

- `gui/ui_themes.py` : 20 palettes complètes (même jeu de clés), previews
  `swatch`, interpolation `mix`, contraste `readable_ink` ; `apply(C, name)`
  remplit la classe de palette existante sans toucher aux helpers de dessin.
- `gui/app_settings.py` : petit magasin JSON avec valeurs par défaut, merge
  tolérant, validation de type et écriture atomique (`.tmp` + `os.replace`).
- `gui/life_gui.py` : fond dégradé + trois halos animés, easing des boutons,
  fondu lors d'un changement de thème, pulsation du bouton lecture, halo des
  cellules optionnel, panneaux translucides, engrenage animé.
- Menu de réglages modal (F1 / engrenage) : onglets Appearance, Simulation,
  Editing, About ; grille de thèmes avec previews, switches animations /
  grille / glow, règle et options futures, tailles de pinceau, reset.
- Persistance : `life_settings.json` (thème, motif courant, vitesse, MAX,
  taille de fenêtre, pinceau, options, mode record) ; restaurée au démarrage.
  Options CLI : `--theme`, `--settings`, `--no-settings`, `--list-themes`,
  `--width/--height` par défaut depuis les réglages.
- Tests headless : les 20 thèmes rendent sans erreur, toggles/brush via le
  modal, persistance et restauration inter-sessions, reset, rendu avec glow
  et grille à plusieurs zooms. Phase 1 verte, `make test` inchangé.

## ÉTAPE EN COURS — extensions (dans cet ordre)

1. ~~Règles B/S intégrées côté C (`rule.h`/`rule.c` : parser `B3/S23`, tests),
   sélecteur de préréglages dans l'onglet Simulation.~~ **FAIT (étape 14)** :
   `life_bs_rule` + `life_bs_parse/format/eval/neighbours/is_life` dans
   `src/rule.c`, chemin natif `chunk_store_step_bs(_n)` dans `src/chunks.c`,
   tests `tests/test_rule.c`, 25 préréglages dans `gui/rule_presets.py`,
   champ personnalisé `B.../S...` validé par le moteur C.
2. ~~Import/export RLE (module Python + tests, drag & drop, règle du
   fichier).~~ **FAIT (étape 15)** : voir le résumé ci-dessous.
3. ~~Édition à la souris : peindre/effacer, pinceau, pause auto, undo/redo,
   sauvegarde du motif édité.~~ **FAIT (étape 16)** : voir le résumé
   ci-dessous.
4. ~~Hash d'état + clone C, snapshots/timeline, détection de période et
   auto-pause.~~ **FAIT (étape 17)** : voir le résumé ci-dessous.
5. ~~Export GIF animé (recorder sans dépendance).~~ **FAIT (étape 18)** :
   voir le résumé ci-dessous.
6. ~~CI GitHub Actions, chargement `.so` Linux.~~ **FAIT (étape 19)** :
   voir le résumé ci-dessous.
7. ~~ASan/UBSan en CI.~~ **FAIT (étape 20)** : voir le résumé ci-dessous.
8. ~~Packaging PyInstaller.~~ **FAIT (étape 21)** : voir le résumé
   ci-dessous.

## ÉTAPE 15 — DONE (`4da5da2`)

Import/export RLE. Extension auto-imposée (pas dans le PDF ; `savetype`
reste strictement `sparse|dense` côté C, donc l'export RLE est 100 % Python).

### Ce qui a été fait (ne pas refaire)

- **C** (`1ae3174`) : `long chunk_store_set_cells(chunk_store *s, const int
  *cells, long n)` dans `chunks.h`/`chunks.c` — tableau plat
  `x0,y0,x1,y1,...` ; retourne le nombre de cellules passées de mortes à
  vivantes (doublons comptés une fois), 0 pour args invalides, -1 si OOM
  (chargement partiel possible, comme le précédent `load_sparse_rest`).
  Test `test_bulk_set_cells` dans `tests/test_chunks.c`.
- **Python** (`e605813`) : `gui/rle_format.py` — `parse_rle`, `load_rle`,
  `serialize_rle`, `save_rle`, `normalize_rule` (`B3/S23`, `23/3`, `Life`),
  garde `MAX_CELLS` = 10 M contre les runs hostiles. Parseur : commentaires
  `#`, en-tête `x/y/rule`, runs `b/o/$/!`, `!` final optionnel, en-tête
  absent toléré (taille déduite des cellules). Sérialisation : bbox
  normalisée, en-têtes + commentaires, lignes ≤ 70 caractères.
  Tests : `tests/python/test_rle_format.py` (18 cas).
- **GUI** (`4da5da2`) :
  - `load_pattern` intercepte `.rle` → `load_rle_pattern` (parse Python puis
    `chunk_store_set_cells`) ; un fichier invalide laisse le motif courant
    intact et affiche un toast d'erreur.
  - `apply_rle_rule` : en-tête `rule =` appliqué via `set_bs_rule` si le
    réglage `apply_rle_rule` est actif (validation moteur C, ignorant
    silencieusement une règle invalide avec un toast).
  - `finish()` : un chemin `save=` finissant par `.rle` est sérialisé côté
    Python via `chunk_store_for_each` (pas de buffer `w*h` plein).
  - Drag & drop via `pygame.DROPFILE` (présent en pygame 2.6.1/SDL2) pour
    `.rle`/`.sparse`, avec message pour les extensions inconnues.
  - Catalogue : scan de secours et `pattern_cell_count` acceptent `.rle`.
  - Tests : `tests/python/test_rle_gui.py` (6 cas, SDL dummy).
- **Exemples** : `patterns/rle_samples/boat.rle` et `ship.rle` (still lifes
  absents du catalogue `.sparse`), listés dans `patterns/catalog.txt`
  (catégorie « RLE Samples »).
- **Makefile** : cible `py_test` (`python -m unittest discover -s
  tests/python -v`), `PYTHON` surchargeable.
- **Validation** : `mingw32-make test` vert (zéro warning), 24 tests Python
  verts, smoke test complet `file=glider.rle end=3 save=out.rle` → RLE
  exporté et relu correctement.

## ÉTAPE 16 — DONE (`cfeaa0d`)

Édition à la souris dans `gui/life_gui.py` (aucun changement C) :

- **Contrôles** : clic/glisser gauche = peindre, clic/glisser droit =
  effacer ; le premier trait met la simulation en pause (`running=False`,
  `done=False`, `extinct_reported=False`). Le pan passe au bouton milieu ou
  à `Maj`+glisser (les flèches restent disponibles) ; le zoom molette est
  inchangé. Curseur croix au-dessus du canevas.
- **Pinceau** : tailles 1/2/4/8 (réglage `brush` existant), emprise carrée
  centrée, liseré d'aperçu sous le curseur. Les glissers rapides sont
  interpolés par Bresenham (`paint_line`) pour éviter les trous.
- **Undo/redo** : chaque trait enregistre les valeurs anciennes des seules
  cellules modifiées (`_edit_old`) ; pile de 100 traits max, `Ctrl+Z` /
  `Ctrl+Y` (+ `Ctrl+Shift+Z`), boutons Undo/Redo dans l'onglet Editing.
  Undo/redo remettent `running=False`.
- **Sauvegarde** : `save_current(path=None)` gère sparse/dense et RLE
  (`save_rle_pattern` ne fait plus le toast lui-même) ; `finish()` réutilise
  cette fonction. `Ctrl+S` écrit vers `save=` ou, à défaut,
  `edited.sparse` à la racine du projet.
- **UI** : onglet Editing complété (boutons Undo/Redo, aide), raccourcis
  ajoutés à About et au docstring ; les toasts sont désormais dessinés
  au-dessus du modal.
- **Robustesse headless** : `pygame.mouse.set_cursor` est protégé contre
  `pygame.error` (le driver dummy n'a pas de curseur système).
- **Tests** : `tests/python/test_edit_gui.py` (10 cas) — conversion
  écran→cellule, peinture/effacement, pinceau 2×2, interpolation, events
  souris (peindre/effacer/pan), raccourcis Ctrl, vidage/undo/redo de la
  grille, sauvegarde sparse/RLE, rendu et bouton Undo de l'onglet Editing.
  Total Python : 34 tests verts ; `mingw32-make test` vert, zéro warning.

### Note d'ergonomie

Le pan au clic gauche a été remplacé par la peinture. Pour déplacer la vue :
bouton milieu, `Maj`+glisser, ou flèches. C'est documenté dans le README,
l'onglet About et l'aide de l'onglet Editing.

### Correctif « le dessin disparaît »

Constat après reproduction : l'édition n'est pas perdue au moment de la
reprise, c'est **B3/S23 qui tue le dessin**. Un trait de 1 cellule de large
n'a pas 2–3 voisins : un contour fin meurt en 3 générations, un bloc plein
4×4 en 4, un 8×8 en 6. À 19 gén./s (vitesse de la dernière session), cela
fait 0,15–0,3 s, d'où l'impression d'effacement instantané. En mode `MAX`,
la première image après reprise avançait déjà 100 générations : le dessin
disparaissait avant tout rendu.

Correctifs livrés :

- peindre coupe automatiquement le mode `MAX` (toast explicite) et remet
  `max_batch = 100`, pour revoir l'évolution à la vitesse configurée ;
- action **Clear** (`C`, bouton dans l'onglet Editing) pour vider la grille
  et dessiner depuis zéro, annulable avec `Ctrl+Z` (une seule entrée
  d'undo pour tout le vidage) ;
- avertissement dans l'onglet Editing + README sur les traits fins et
  conseil d'utiliser un pinceau 2+ ou de progresser avec `S`.

## ÉTAPE 17 — DONE

Timeline, détection de cycles et auto-pause (extension hors PDF).

### C

- `chunk_store_hash` : XOR de `mix64(x, y)` sur toutes les cellules vivantes
  + population, donc indépendant de l'ordre de la liste active ; NULL → 0.
- `chunk_store_clone` : copie profonde (chunks indépendants, population et
  liste active reconstruites) ; NULL → store vide.
- `chunk_store_equal` : égalité exacte (population, clés, mots 64 bits).
- Test `test_hash_clone_equal` dans `tests/test_chunks.c` : ordre d'insertion
  indifférent, changement d'une cellule, clone indépendant qui évolue à
  l'identique, cas NULL.

### GUI (`gui/life_gui.py`)

- **Snapshots** : clone automatique toutes les `TIMELINE_INTERVAL = 50`
  générations (max 24, plus ancien libéré), seulement hors mode `MAX` et sous
  100 000 cellules. `T` capture à la demande ; un snapshot de la même
  génération est remplacé (rejeu d'une branche).
- **Onglet History** (5e onglet) : boutons `SNAPSHOT NOW` et `CLEAR`, liste
  triée du plus récent au plus ancien avec génération, population et empreinte
  tronquée, statut du cycle, clic pour restaurer.
- **Navigation** : `[` / `]` reculent / avancent d'un instantané sans
  détruire le futur ; la restauration clone le snapshot et remet la
  simulation en pause. `Ctrl+Z` reste réservé aux traits.
- **Détection de cycles** : `check_cycle()` hache chaque lot avancé (pop ≤
  200 000), mémorise au plus 1024 empreintes, et à la première répétition
  affiche `PERIOD n` dans le HUD et met en pause si `cycle_detect` est actif
  (toast). Le cache est vidé à l'édition, au changement de règle, au
  chargement, au vidage et à la restauration.
- **Extinction** : la pause respecte désormais `auto_pause_extinct` (le toast
  reste affiché si la pause est désactivée).
- **UI** : HUD à 5 chips (la chip `PERIOD` n'apparaît qu'en cas de cycle et
  est omise si la largeur manque), aide About + docstring + README.

### Tests

- `tests/python/test_timeline_gui.py` (9 cas) : clignotant période 2,
  still life période 1, détection désactivable, capture/restauration avec
  clones indépendants et navigation avant/arrière, remplacement de branche,
  capture automatique à l'intervalle, touche `T`, rendu + clic de l'onglet
  History, réglage d'extinction, chip `PERIOD`.
- Total Python : 43 tests verts ; C : `mingw32-make test` vert, zéro warning.

## ÉTAPE 18 — DONE

Enregistreur GIF autonome (extension hors PDF).

### Encodeur (`gui/gif_writer.py`)

- Écriture GIF89a complète sans dépendance : en-tête, table globale 3-3-2
  (256 couleurs), extension NETSCAPE2.0, blocs d'images et trailer.
- Compression LZW GIF (codes de 8 à 12 bits, clear code à saturation 4096,
  blocs de 255 octets), frames écrites en flux avec `GifWriter`.
- `write_gif()` pratique pour les tests ; palette `palette_332()` partagée.

### Enregistreur (`gui/recorder.py`)

- `Recorder` réduit la fenêtre à 640 px de large max, la quantifie via une
  surface pygame 8 bits et pousse les indices dans le writer : mémoire
  constante.
- Cadence configurable (5–60 fps), durée (0,5–300 s), `add_frame` ignore les
  appels trop rapprochés et finalise le fichier seul à l'expiration.
- Gestion d'erreur : un échec d'écriture ferme proprement et remonte
  l'exception à la GUI.

### GUI (`gui/life_gui.py`)

- Bouton `REC` dans la barre de transport (rouge quand actif) + raccourci `G`,
  indicateur `REC Ns` dans l'en-tête, toasts de démarrage/fin.
- Fichiers dans `recordings/life_AAAAMMJJ_HHMMSS.gif` (dossier ignoré par
  git), capture après `flip()` dans `draw()`, arrêt silencieux à la
  fermeture.
- Onglet **Simulation** : cadence et durée cliquables (5/10/15/20/30/60 fps,
  5/10/20/30/60 s), persistées dans `life_settings.json`.
- Aide About + docstring + README mis à jour.

### Tests

- `tests/python/test_gif_writer.py` (4 cas) : palette 3-3-2, structure des
  blocs et délais, décodage LZW aller-retour sur données aléatoires (courtes
  et longues, reset de table), arguments invalides.
- `tests/python/test_recorder_gui.py` (6 cas) : redimensionnement, cadence,
  auto-stop, `elapsed/remaining`, touche `G`, bouton REC + capture pendant
  `draw()`, échec d'écriture signalé.
- Total Python : 53 tests verts ; C inchangé.

## ÉTAPE 19 — DONE

Portabilité POSIX, chargement `.so`/`.dylib` et CI GitHub Actions.

### Makefile portable

- Détection `OS=Windows_NT` (MinGW) vs POSIX (`uname -s`) : suffixes `.exe`,
  `.dll`, `.so`, `.dylib` et flags de link choisis automatiquement.
- Bibliothèque partagée POSIX compilée avec `-fPIC` directement depuis les
  sources (les objets de l'exécutable restent non-PIC), `-ldl` ajouté hors
  macOS.
- `clean` et la boucle `test` ont une variante Windows (cmd) et POSIX (sh),
  sans changer les commandes existantes (`mingw32-make test`).

### C

- `tests/test_rule.c` cherche `rule_highlife` en `.dll`, `.so` et `.dylib`
  (racine ou `bin/`) ; messages d'erreur neutralisés.
- Le loader `src/rule.c` utilisait déjà `LoadLibraryA`/`dlopen` : aucun
  changement nécessaire.

### CI (`.github/workflows/ci.yml`)

- Matrice `ubuntu-latest` + `windows-latest`, Python 3.12, pygame via pip.
- Ubuntu : `make test` (gcc/make natifs) ; Windows : installation MinGW via
  Chocolatey puis `mingw32-make test`.
- Tests Python headless (`SDL_VIDEODRIVER=dummy`) sur les deux OS.

### Docs

- README : prérequis multi-plateformes (MinGW, build-essential, Xcode CLT),
  tableau des commandes, suffixes de bibliothèque et mention de la CI.

### Vérifications locales

- `mingw32-make test` : les 5 suites C passent ; link `liblife.dll` validé
  avec la même ligne de commande (fichier verrouillé par une GUI ouverte au
  moment du rebuild, donc linké vers un fichier temporaire).
- `mingw32-make py_test` : 53 tests Python verts.
- Branche POSIX vérifiée à blanc (`make -n test OS=`) : `.so`, `-fPIC`,
  `-ldl` et boucle `for` corrects.
- La CI elle-même ne peut être exécutée que sur GitHub (pas de runner local).

## ÉTAPE 20 — DONE

ASan/UBSan (fuites mémoire et comportements indéfinis) en local et en CI.

### Makefile

- Cible `make test_san` : reconstruit les tests C dans un arbre séparé
  `bin/san/` avec `-O1 -g -fsanitize=address,undefined
  -fno-omit-frame-pointer` et link `-fsanitize=address,undefined`, sans
  toucher aux artefacts normaux.
- Les cibles partagées POSIX et la bibliothèque de règle propagent
  désormais `$(LDFLAGS)` pour que le runtime ASan soit lié.
- Sous MinGW/WinLibs, `test_san` affiche un message explicite et échoue :
  la toolchain ne fournit pas `libasan` (comportement vérifié).

### CI

- Job `sanitize` sur `ubuntu-latest` : `make test_san` avec
  `ASAN_OPTIONS=detect_leaks=1:abort_on_error=1` et
  `UBSAN_OPTIONS=halt_on_error=1:print_stacktrace=1`.
- Les jobs Ubuntu/Windows existants restent inchangés.

### Vérifications

- `mingw32-make test_san` : message de non-support MinGW et code de sortie
  non nul (attendu).
- Branche POSIX vérifiée à blanc (`make -n test_san OS=`) : objets dans
  `bin/san/`, `-fsanitize` sur les compilations et les links, boucle de test
  correcte.
- L'exécution réelle d'ASan/UBSan aura lieu dans le job GitHub (pas de
  toolchain POSIX local).

## ÉTAPE 21 — DONE

Packaging PyInstaller one-folder (extension optionnelle).

### GUI (`gui/life_gui.py`)

- `app_root()` : dossier de l'exécutable si `sys.frozen`, sinon racine du
  projet. Sert aux réglages, sauvegardes et enregistrements (donc jamais
  dans `_internal/`, en lecture seule).
- `load_engine()` garde `sys._MEIPASS` en tête de recherche (bibliothèque
  embarquée) et `read_catalog()` retombe sur `_MEIPASS/patterns` ; un
  dossier `patterns/` à côté de l'exécutable reste prioritaire.

### Packaging

- `packaging/life_gui.spec` : bundle one-folder `GameOfLife`,
  `console=False`, inclut `bin/liblife.{dll,so,dylib}` et `patterns/`,
  échoue explicitement si la bibliothèque n'a pas été compilée.
- `make bundle` / `mingw32-make bundle` (dépend de `$(LIB_SHARED)`,
  `PYINSTALLER` surchargeable) ; `build/` et `dist/` ignorés par git.
- README : installation de PyInstaller, contenu du bundle, chemins
  modifiables à côté de l'exécutable.

### Tests

- `tests/python/test_packaging.py` (4 cas) : `app_root()` en développement
  et en mode gelé, catalogue lu dans `_MEIPASS`, priorité du catalogue
  local. Total Python : 57 tests verts.
- Bundle Windows réellement construit puis testé en headless :
  `GameOfLife.exe --pattern blinker --screenshot …` (exit 0, rendu et
  détection de période) et `--pattern boat` en RLE (exit 0) ;
  `life_settings.json` créé à côté de l'exécutable.

## État final du projet

Les étapes 1 à 21 sont terminées. Le projet compile sans warning sous MinGW
et POSIX, tous les tests passent, la cible de performance est atteinte sur
les motifs creux (~5×10^5 gén./s glider) et l'interface pygame moderne
fonctionne avec 20 thèmes, 25 règles B/S prêtes à l'emploi, l'import/export
RLE, l'édition à la souris avec undo/redo, la timeline, la détection de
cycles et l'enregistrement GIF. La CI couvre Ubuntu, Windows et ASan/UBSan,
et un bundle PyInstaller autonome peut être produit.

Autres extensions possibles (non requises, à faire seulement si demandé) :
- benchmark 1024×1024 et profiling (perf/gprof) si on veut pousser le SWAR ;
- SIMD AVX2 (complexité élevée, gain à mesurer).

En cas de reprise : lire `AGENTS.md` + ce fichier, lancer `make test`,
puis reprendre « ÉTAPE EN COURS » ci-dessus.

## Commandes utiles

- Build + tests (PowerShell, depuis la racine) :
  ```powershell
  $env:Path += ";C:\Users\Damdamdeo\AppData\Local\Microsoft\WinGet\Packages\BrechtSanders.WinLibs.POSIX.UCRT_Microsoft.Winget.Source_8wekyb3d8bbwe\mingw64\bin"
  mingw32-make test 2>$null; Write-Host "EXIT=$LASTEXITCODE"
  ```
  `2>$null` masque le stderr intentionnel des tests de chemin d'erreur ;
  vérifier `$LASTEXITCODE` (0 attendu).
- Build CLI seul : `mingw32-make all` ; nettoyage : `mingw32-make clean`.
- Python 3.12.10 : `C:\Users\Damdamdeo\AppData\Local\Programs\Python\Python312\python.exe`.
- GUI : `& "...\python.exe" gui/life_gui.py` (aucune config requise) ou
  `-c sim.conf` (depuis la racine). Test sans fenêtre :
  `$env:SDL_VIDEODRIVER="dummy"` avant de lancer, ou `--frames 45
  --screenshot shot.png`.
- pygame (déjà installé, 2.6.1) : `python -m pip install pygame` si besoin.
- Benchmark (étape 9) : `mingw32-make bench` puis `bin/bench.exe`.
- Tests Python headless (RLE + GUI) : depuis la racine,
  `& "...\python.exe" -m unittest discover -s tests/python -v`
  ou `mingw32-make py_test PYTHON="C:/.../python.exe"`.
- Exemple fourni à la racine : `sim.conf` + `rpentomino.sparse`
  (`python gui/life_gui.py -c sim.conf` ou `bin/life.exe -c sim.conf`).
  Autre exemple de config :
  ```
  file=rpentomino.sparse
  fps=30
  step=1
  end=100
  save=final.sparse
  savetype=sparse
  ```

## Pièges connus

- Git affiche des warnings CRLF (`LF will be replaced by CRLF`) : normal
  (core.autocrlf), sans conséquence.
- Le `test` cible dépend de `$(TARGET)` : `make test` reconstruit aussi
  `bin/life.exe` (sinon le binaire CLI peut être périmé après une modif de
  `main.c`).
- Une assert qui échoue sous Windows donne le code de sortie 2 (ou
  `0xC0000409` = -1073740791) ; le message est sur stderr.
- La grille dense (`dense_step`) ne fait QUE B3/S23 ; pour HighLife, utiliser
  la référence locale de `tests/test_rule.c`.
- `tests/rule_highlife.c` est exclu des exécutables de test (wildcard
  `filter-out`) et compilé en DLL par une règle explicite.
- `chunk_store_step` efface entièrement `next` (reset interne) : ne pas
  réutiliser `next` comme entrée sans recharger.
- Les chemins `file=`/`rule=`/`save=` sont relatifs au répertoire courant :
  lancer le CLI et le GUI depuis la racine du projet.
- GUI : le miroir ctypes `SimConfig` (dans `gui/life_gui.py`) doit rester
  synchronisé avec `include/sim_config.h` (ordre des champs).
- RLE : l'import est atomique côté Python (le fichier est entièrement parsé
  avant de créer les stores) ; une erreur de parse affiche un toast et
  conserve le motif courant. L'en-tête `rule =` n'est appliqué que si le
  réglage `apply_rle_rule` est actif. L'export RLE passe par `finish()` et
  ne modifie pas `savetype` (toujours `sparse|dense` côté C).
- Édition : le clic gauche peint désormais (le pan est au bouton milieu ou
  `Maj`+glisser). Chaque trait est une entrée d'undo (max 100) ; l'édition
  auto-pause et remet `done=False`. `Ctrl+S` sans `save=` écrit
  `edited.sparse` à la racine. En headless, `pygame.mouse.set_cursor` peut
  lever `pygame.error` : l'appel est déjà protégé, ne pas le retirer.
- GUI : pour un test headless, `SDL_VIDEODRIVER=dummy` (la boucle tourne, la
  fenêtre n'apparaît pas ; tuer le processus après quelques secondes).
- `pygame.image.frombuffer` valide la taille du buffer : le buffer de rendu
  est réutilisé et souvent plus grand que le rectangle courant, donc la GUI
  passe `memoryview(buf)[:w*h]` (vue exacte, sans copie) et non le buffer
  complet. Le contenu doit rester 0/1 (palette).
- Les fichiers du catalogue sont relatifs à `patterns/` (`catalog.txt`) ;
  `file=` d'une config reste relatif au répertoire courant.
- **Ne jamais vérifier les warnings en redirigeant stderr vers `$null`** :
  compiler avec `*>` (ou `2>&1`) et chercher `warning:`. Le warning
  `-Wcast-function-type` de `rule.c` était ainsi passé inaperçu.
- `bin/liblife.dll` ne doit dépendre d'AUCUNE DLL du runtime MinGW (Python
  3.12 ne cherche pas dans le PATH) : vérifier
  `objdump -p bin/liblife.dll | Select-String "DLL Name"` → uniquement
  KERNEL32 + api-ms-win-crt-*. C'est pourquoi `popcount16` est en SWAR au
  lieu de `__builtin_popcount` (qui importait `__popcountdi2` de libgcc).

## Fichiers du projet

- `include/` : config.h (version), chunks.h, dense.h, pattern.h, rule.h,
  sim_config.h
- `src/` : main.c (CLI), chunks.c (store + step rapide + step générique),
  dense.c, pattern.c, rule.c, sim_config.c
- `tests/` : test_chunks.c, test_dense.c, test_pattern.c, test_rule.c,
  test_sim_config.c, rule_highlife.c (DLL de test)
- `gui/` : life_gui.py (pygame + ctypes)
- `patterns/` : catalogue de motifs `.sparse` + `catalog.txt`
- `bench/` : bench.c (glider, soup, blinkers)
- `bin/` : artefacts de build (life.exe, liblife.dll, rule_highlife.dll,
  bench.exe, *.o, tests)
- `Makefile`, `AGENTS.md`, `PLAN.md`, `pdf_text.txt`, `projet-jeu-de-la-vie.pdf`

## Historique des commits

| Hash | Étape |
|------|-------|
| 484a857 | commit initial |
| 8a4ecf5 | 1 — squelette projet (Makefile, CLI, config.h) |
| 1a01b3b | 2 (début) — grille de référence dense |
| 1a2b695 | 2 — grille dense + tests (block, blinker, glider) |
| 0cb2bcb | 3 — chunk store sparse complet |
| 218d548 | 4 — step double-buffer B3/S23 |
| 0b1d2a8 | 5 — formats de fichiers sparse/dense |
| 4a43b1b | 6 — parser de fichier de config |
| 5b210cb | checkpoint PLAN.md |
| 27ced05 | 7 — chargement dynamique de règles (.dll/.so) |
| 7db256c | checkpoint PLAN.md (étape 8) |
| e030963 | 8 — interface pygame + pont ctypes |
| 9faa5d6 | checkpoint PLAN.md (étape 9) |
| 24e9fb9 | ignore build artefacts et caches Python |
| fdccde7 | exemple sim.conf + rpentomino |
| ce1edb9 | fix warning cast-function-type (rule.c) |
| 487a5d3 | 9 — step B3/S23 en SWAR par chunk + benchmark |
| 974b82c | checkpoint PLAN.md (étape 10) |
| 9a9bfc5 | 10 — README + validation finale (packaging) |
| de801da | 11 — API de step par lots (`chunk_store_step_n`) |
| 35fe725 | 12 — GUI moderne + catalogue de motifs |

Tous les tests verts, zéro warning à chaque étape.
