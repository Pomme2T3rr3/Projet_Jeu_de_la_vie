# PLAN — Projet Jeu de la Vie (document de reprise)

> **Checkpoint du 2026-12-10.** Lire ce fichier EN PREMIER pour reprendre.
> Dernier commit : `e030963` ("Add pygame graphical interface over the shared C library").
> L'état git doit être propre (aucune modification non commitée) si la session
> précédente s'est terminée correctement.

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
| 9 | Perfs / SWAR si nécessaire | **EN COURS** |
| 10 | Packaging | À FAIRE |

À la fin de l'étape 8, tout compile sans warning et les 5 suites de tests
passent (test_chunks, test_dense, test_pattern, test_rule, test_sim_config).
`bin/liblife.dll` est construit et exporte toute l'API (vérifié avec objdump).
La GUI pygame a été testée (driver factice SDL et vraie fenêtre) : chargement
config/motif, animation, pause/step/zoom/pan, `end` + sauvegarde automatique.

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

## ÉTAPE EN COURS — Étape 9 : performances (cible 10^5–10^6 steps/s)

### 9.1 — Harnais de benchmark (d'abord MESURER)

Créer `bench/bench.c` + cible Makefile (hors `all`/`test`, build manuel
`mingw32-make bench`) :
- Chrono : `clock_gettime(CLOCK_MONOTONIC)` (dispo avec MinGW-w64/UCRT).
- Cas (a) petit motif (glider ou R-pentomino, ~5–100 cellules) sur 200k
  générations ⇒ mesure des gens/s « sparse » (c'est là que la cible
  10^5–10^6 est réaliste).
- Cas (b) soup moyen 256×256 ou 512×512 (~30 % de densité) sur ~200
  générations => gens/s + population ; noter que les soups de Life
  s'éteignent/stabilisent (la vitesse augmente quand la population baisse).
- Cas (c) tuilage périodique de blinkers (population ~constante) pour une
  mesure stable.
- Afficher un tableau (cas, générations, temps, gens/s, population moyenne).
- Ne pas mettre `bench` dans `test` (durée) ; ne pas casser les tests.

### 9.2 — Optimiser le chemin rapide B3/S23

État actuel : Phase 1 = boucle sur chaque cellule vivante, 8 × `count_add`
(hash + lookup dans la count map par voisin) ; Phase 2 = apply B3/S23 par
chunk compté. Le coût dominant est le hash par cellule-voisin.

Piste principale (SWAR par chunk, remplacer le chemin rapide) :
- Pour chaque chunk actif et ses 8 voisins, extraire les bitboards 16×16 ;
  calculer les 8 décalages (N, S, E, O, NE, NW, SE, SW) en respectant les
  bords entre chunks voisins (bits de bord des chunks adjacents).
- Sommer les 8 bitboards avec additionneur carry-save (pas de compteur
  global), puis appliquer B3/S23 par cellule (`sum==3` birth ; `sum==2` &&
  self survival) sur les chunks du voisinage.
- Supprimer la count map globale et ses allocations : coût mémoire constant
  et localité cache bien meilleure.
- Conserver le chemin générique (`step_generic`) pour les règles externes.
- Valider avec les tests existants (parité dense soup 30 gén., glider,
  blinker, HighLife via test_rule) : aucune régression tolérée.

Pistes secondaires si besoin : éviter les `table_find` redondants en
réutilisant les pointeurs de chunks voisins pendant le step ; simd AVX2
seulement si le gain justifie la complexité (optionnel).

### 9.3 — Validation + commit

- `mingw32-make test` vert, zéro warning ; benchmark avant/après documenté.
- Commit : `Speed up the B3/S23 fast path with chunk SWAR` (ou similaire).
- Mettre à jour PLAN.md (mesures, étape 9 DONE, étape 10).

## Étapes suivantes (après 9)

- **Étape 10 — packaging** : rassembler `bin/liblife.dll`, `gui/life_gui.py`,
  un config d'exemple et un README de lancement. Facultatif (projet non rendu).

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
- GUI : `& "...\python.exe" gui/life_gui.py -c sim.conf` (depuis la racine).
  Test sans fenêtre : `$env:SDL_VIDEODRIVER="dummy"` avant de lancer.
- pygame (déjà installé, 2.6.1) : `python -m pip install pygame` si besoin.
- Benchmark (étape 9) : `mingw32-make bench` puis `bin/bench.exe`.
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
- GUI : pour un test headless, `SDL_VIDEODRIVER=dummy` (la boucle tourne, la
  fenêtre n'apparaît pas ; tuer le processus après quelques secondes).
- `pygame.image.frombuffer` partage le buffer : la GUI passe `bytes(buf)`
  (copie) avant `transform.scale`, et le buffer doit rester 0/1 (palette).

## Fichiers du projet

- `include/` : config.h (version), chunks.h, dense.h, pattern.h, rule.h,
  sim_config.h
- `src/` : main.c (CLI), chunks.c (store + step rapide + step générique),
  dense.c, pattern.c, rule.c, sim_config.c
- `tests/` : test_chunks.c, test_dense.c, test_pattern.c, test_rule.c,
  test_sim_config.c, rule_highlife.c (DLL de test)
- `gui/` : life_gui.py (pygame + ctypes)
- `bench/` : à créer (étape 9)
- `bin/` : artefacts de build (life.exe, liblife.dll, rule_highlife.dll,
  *.o, tests)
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

Tous les tests verts, zéro warning à chaque étape.
