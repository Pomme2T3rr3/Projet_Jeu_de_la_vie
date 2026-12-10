# PLAN — Projet Jeu de la Vie (document de reprise)

> **Checkpoint du 2026-12-10.** Lire ce fichier EN PREMIER pour reprendre.
> Dernier commit : `27ced05` ("Add dynamic rule loading (.dll/.so)").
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
| 8 | Interface pygame + pont ctypes (DLL C) | **À FAIRE** |
| 9 | Perfs / SWAR si nécessaire | À FAIRE |
| 10 | Packaging | À FAIRE |

À la fin de l'étape 7, tout compile sans warning et les 5 suites de tests
passent (test_chunks, test_dense, test_pattern, test_rule, test_sim_config).
Smoke test CLI vérifié : `bin/life.exe -c cfg` charge la règle et affiche sa
configuration ; mauvaise règle ⇒ message stderr + exit 1.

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

## ÉTAPE EN COURS — Étape 8 : interface pygame + pont ctypes

### 8.1 — Build de la bibliothèque partagée (Makefile)

Ajouter une cible `liblife.dll` (64-bit Windows) : linker tous les
`LIB_OBJS` en `-shared`.

```make
LIB_DLL := $(BIN_DIR)/liblife.dll
$(LIB_DLL): $(LIB_OBJS) | $(BIN_DIR)
	$(CC) $(CFLAGS) -shared $^ -o $@ -Wl,--out-implib,$(BIN_DIR)/liblife.dll.a
```

- Vérifier empiriquement que MinGW exporte automatiquement les symboles
  (c'est le comportement par défaut de ld pour PE : `--export-all-symbols`
  si aucun .def n'est fourni). Sinon, ajouter `-Wl,--export-all-symbols`.
- Vérifier avec `objdump -p bin/liblife.dll | Select-String chunk_store`
  que `chunk_store_new`, `chunk_store_step`, `chunk_store_dump_rect`,
  `pattern_load`, `rule_module_open`, `rule_module_get`, `sim_config_parse_file`,
  etc. sont exportés (sans underscore sur x86_64).
- Ajouter `$(LIB_DLL)` aux dépendances de `test` (build systématique) et
  vérifier `clean` (déjà : `del bin\*.dll`).

### 8.2 — Helpers C pour l'interface (nouveaux, testés)

Le GUI a besoin de lire une région rectangulaire (affichage) sans callback
ctypes par cellule (trop lent). Ajouter à `chunks.h`/`chunks.c` :

```c
/* out[(y-y0)*w + (x-x0)] = 0/1 pour le rectangle [x0,x0+w) x [y0,y0+h).
 * out doit contenir w*h octets ; la zone hors grille est à 0. */
void chunk_store_dump_rect(const chunk_store *s, int x0, int y0, int w, int h,
                           unsigned char *out);
```

Implémentation recommandée : `memset(out, 0, w*h)` puis itérer les chunks
actifs (via la liste chaînée interne) et écrire uniquement les bits vivants
qui tombent dans le rectangle. Test : soup aléatoire, comparer strictement
`dump_rect` à `chunk_store_get` cellule par cellule, y compris avec
coordonnées négatives et rectangle partiellement hors zone peuplée
(ajouter dans `tests/test_chunks.c`).

Pour la config : **mirrorer la struct en ctypes** (l'ordre des champs est
stable, aucune modification C nécessaire) :

```python
class SimConfig(ctypes.Structure):
    _fields_ = [
        ("file", ctypes.c_char_p),
        ("rule", ctypes.c_char_p),
        ("end", ctypes.c_longlong),
        ("has_end", ctypes.c_int),
        ("fps", ctypes.c_int),
        ("step", ctypes.c_int),
        ("save", ctypes.c_char_p),
        ("has_save", ctypes.c_int),
        ("savetype", ctypes.c_int),
        ("has_savetype", ctypes.c_int),
    ]
```

`sim_config_init(byref(cfg))`, `sim_config_parse_file(path, byref(cfg))`,
`sim_config_free(byref(cfg))`. ctypes gère le padding exactement comme le
compilateur pour la plateforme courante. Garder ce miroir synchronisé si la
struct change.

### 8.3 — GUI pygame (`gui/life_gui.py`)

Créer un dossier `gui/`. Lancement : `python gui/life_gui.py -c config.conf`
(depuis la racine du projet, pour que les chemins relatifs `rule=`/`file=`
fonctionnent comme pour `life.exe`).

Fonctionnalités minimales :
- Charger la config via le parser C ; charger le motif (`pattern_load`).
- Deux stores cur/next, ping-pong après chaque `chunk_store_step` ; règle
  chargée via `rule_module_open(cfg.rule)` puis `rule_module_get` (garder le
  handle ouvert jusqu'à la fin, il possède le pointeur de fonction).
- Affichage : caméra (pan à la souris, zoom molette), `chunk_store_dump_rect`
  sur la zone visible, rendu rapide :
  `pygame.image.frombuffer(buf, (w, h), "P")` + `surf.set_palette([fond, cellule])`
  puis `pygame.transform.scale(surf, (w*zoom, h*zoom))` et blit.
  (Alternative : `pygame.surfarray` si numpy présent ; non requis.)
- Contrôles : Espace = pause/reprise, `S` = un pas, `+/-` = vitesse,
  `Echap` = quitter. Boucle à `cfg.fps` via `clock.tick(fps)` ; chaque frame
  avance de `cfg.step` générations si en cours.
- `end` : si `has_end`, s'arrêter après `end` générations totales ; si `save`,
  sauvegarder (`pattern_save_sparse` ou `_dense` selon `savetype`) et le
  signaler à l'écran. HUD : génération, population, état pause/run.
- Gestion d'erreurs : config invalide / motif introuvable / DLL de règle
  invalide ⇒ message clair sur stderr et exit 1 (mêmes règles que le CLI).

### 8.4 — Pièges ctypes (Windows)

- `chunk_store *` et `rule_module *` : opaque ⇒ `ctypes.c_void_p` partout.
- `long` C sur Windows = 32 bits (`c_long` convient) ; coordonnées = `c_int`.
- Pointeur de règle : `rule_module_get.restype = c_void_p`, puis déclarer
  `chunk_store_step.argtypes = [c_void_p, c_void_p, c_void_p]` et passer le
  pointeur reçu. Ne PAS essayer d'en faire un callable Python.
- Toujours déclarer `argtypes`/`restype` (évite les corruptions silencieuses).
- Ne pas passer un `bytes` Python à `chunk_store_dump_rect` : allouer
  `(c_ubyte * (w*h))()` et le passer.
- `pygame.image.frombuffer` accepte `bytes` ; le buffer 0/1 sert d'indices de
  palette. Palette index 0 = fond, 1 = cellule.
- Coordonnées : le coin haut-gauche de la vue est `(x0, y0)` ; le zoom entier
  évite le flou (nearest-neighbor de `transform.scale`).

### 8.5 — Validation + commit

- Tests C verts (dont le nouveau `dump_rect`), zéro warning.
- Smoke test GUI manuel : charger un config avec un glider, vérifier qu'il
  se déplace, pause/step/zoom/pan, `end=10` + `save` produit le fichier.
- Committer : `Add pygame graphical interface` (ou en 2 commits : helpers C,
  puis GUI).
- Mettre à jour `PLAN.md` (état étape 8 DONE, étape 9 en cours).

Note : pygame doit être installé dans le Python 3.12 :
`& "C:\Users\Damdamdeo\AppData\Local\Programs\Python\Python312\python.exe" -m pip install pygame`
(vérifier d'abord s'il est déjà présent : `python -c "import pygame; print(pygame.version.ver)"`).

## Étapes suivantes (après 8)

- **Étape 9 — perfs** : mesurer steps/s (soup moyen, N générations, chrono C).
  Le chemin rapide B3/S23 actuel (count map 16x16 + SWAR éventuel) doit viser
  10^5–10^6 steps/s. Pistes : comptage de voisins SWAR par chunk, éviter les
  lookups de hash redondants, spécialiser la boucle. Ne pas casser les tests.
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
- Exemple de config :
  ```
  file=glider.sparse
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

## Fichiers du projet

- `include/` : config.h (version), chunks.h, dense.h, pattern.h, rule.h,
  sim_config.h
- `src/` : main.c (CLI), chunks.c (store + step rapide + step générique),
  dense.c, pattern.c, rule.c, sim_config.c
- `tests/` : test_chunks.c, test_dense.c, test_pattern.c, test_rule.c,
  test_sim_config.c, rule_highlife.c (DLL de test)
- `gui/` : à créer (étape 8)
- `bin/` : artefacts de build (life.exe, liblife.dll à venir, *.o, tests)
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

Tous les tests verts, zéro warning à chaque étape.
