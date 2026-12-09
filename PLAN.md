# PLAN — Projet Jeu de la Vie (reprise du travail)

> Checkpoint du 2026-12-09. Lire ce fichier en premier pour reprendre.
> État git au moment de l'écriture : dernier commit `4a43b1b` ("Add simulation config file parser").
> Seul fichier non suivi : `include/rule.h` (étape 7, commencé mais PAS commité).

## Objectif global

Simulateur "Jeu de la vie" (Conway) en C avec structure de chunks creux (sparse),
optimisé (cible 10^5–10^6 steps/s), interface Python (pygame + ctypes) appelant la
bibliothèque C. Sujet : `projet-jeu-de-la-vie.pdf` (texte extrait dans `pdf_text.txt`,
lire via `Get-Content` — le outil read le signale binaire).

## Décisions actées

- **Chunks 16x16** (256 cellules/chunk), table de hachage en open addressing avec
  tombstones (sentinelle statique `tombstone_chunk`), liste doublement chaînée des
  chunks actifs, pool via free-list, resize à load 0.75, hash multiplicatif
  (Fibonacci 0x9E3779B97F4A7C15), clés packées `((uint64_t)(uint32_t)cx << 32) |
  (uint32_t)cy`, floor-division portable pour coordonnées négatives.
- **GUI : pygame** (l'utilisateur a explicitement délié la contrainte fltk/libMLV
  du PDF — projet non rendu).
- Grille infinie, y croissant vers le bas, voisinage 8-connecté.
- Makefile : `CC := gcc`, compilation séparée, cibles `all`, `test`, `clean`,
  wildcards sur `src/*.c` et `tests/*.c` (les nouveaux fichiers de test sont
  capturés automatiquement).
- Style : anglais, snake_case, gardes de header, tests assert-based sans framework.
- Tests : grille de référence dense (bitmap) comme vérité terrain, pas de comptage
  de dessin ; la grille dense est l'oracle de parité.
- Test soup : la marge doit être > nombre de générations (40 pour 30 générations)
  pour que les cellules ne quittent pas le rectangle dense.

## Formats de fichiers (étape 5 — DONE)

- **sparse** : texte `C N x1 y1 x2 y2 ...` (x d'abord, n'importe quel séparateur
  de blancs). Chargement atomique : toutes les paires parsées avant de toucher au
  store (fichier malformé ⇒ store intact).
- **dense** : binaire `'D'(0x44), w(uint8), h(uint8), ceil(w*h/8) octets, LSB-first
  par octet, row-major gauche→droite haut→bas`. Le chargement place le rectangle en
  (0,0) ; la sauvegarde dense translate le coin haut-gauche de la bbox en (0,0).
  Échec (-1) si bbox > 255×255 ; store vide ⇒ motif dense 0×0.

## Config (étape 6 — DONE, commit 4a43b1b)

Format `<key>=<value>` ; parser strict : refuse clés inconnues, doublons, lignes sans
`=`, clés/valeurs vides ; supporte commentaires `#`, lignes vides, trim, CRLF ;
refuse lignes > 4096 octets.
Clés : `file` (requis), `rule` (.so/.dll, défaut Life), `end` (défaut infini),
`fps` (60), `step` (1), `save` (invalide sans `end`), `savetype` (`sparse` défaut |
`dense`, invalide sans `end` ET `save`).
`sim_config` utilise des flags de présence `has_end`/`has_save`/`has_savetype` ;
`end` est `long long` ; `savetype` : 0=sparse, 1=dense.

## ÉTAPE EN COURS — Étape 7 : chargement dynamique de règles

Ce qu'il reste à faire, dans l'ordre :

1. **`src/rule.c`** :
   - `rule_life` (B3/S23) : compter les non-nuls de c[0..8] en excluant c[4] ;
     centre mort naît à exactement 3 ; centre vivant survit à 2 ou 3.
   - `rule_module_open(path)` : NULL path ⇒ module wrapant rule_life ;
     Windows : `#ifdef _WIN32` LoadLibraryA/GetProcAddress("rule") ;
     POSIX : dlopen/dlsym.
   - `rule_module_get`, `rule_module_close`. Handle opaque `rule_module`.
2. **Changement de signature** : `chunk_store_step(chunk_store *cur, chunk_store
   *next, rule_fn rule)` (NULL = Life intégré) dans `include/chunks.h` + `src/chunks.c` :
   - Phase 1 (count map) inchangée.
   - Phase 2 : `rule == NULL || rule == rule_life` ⇒ chemin rapide B3/S23 existant ;
     sinon chemin générique avec strips de bits 48 par ligne source
     (bit i du strip ↔ x = 16*cx-1+i ; `(strip >> bx) & 7` donne gauche/centre/droite)
     puis appel de la règle par cellule.
   - Strip par ligne : `strip = col15(left) | (row16(mid) << 1) | (col0(right) << 17)` ;
     extraction row16 : `(c->words[r >> 2] >> ((r & 3) * 16)) & 0xFFFF`.
   - 9 lookups de chunks source par chunk compté :
     `table_find(cur, pack_key(cx+dx-1, cy+dy-1))`.
   - Imposer fenêtre toute-morte ⇒ centre mort, indépendamment du retour de la règle
     (défensif, garde la population finie).
   - Publication via `store_chunk_for` + memcpy + active_push comme le chemin rapide.
3. **`tests/test_chunks.c`** : mettre à jour les appels `chunk_store_step` (passer NULL).
4. **`tests/rule_highlife.c`** : HighLife B36/S23, `int rule(int c[9])` simple.
   Vérifier empiriquement si MinGW exporte auto `rule` depuis un DLL `-shared` ;
   sinon ajouter `__declspec(dllexport)`.
5. **`tests/test_rule.c`** : chargement DLL, sortie du moteur HighLife vs référence
   dense dans le test, chemin d'erreur (mauvais path), NULL ⇒ Life intégré.
6. **Makefile** : règle explicite pour builder le DLL de test (`gcc -shared`),
   dépendance du test + entrée clean. (Les wildcards capturent src/tests *.c mais
   PAS le DLL — règle manuelle nécessaire.)
7. **`src/main.c`** : `rule_module_open(cfg.rule)` (exit sur erreur), close à la sortie.
8. Build + test + commit `"Add dynamic rule loading (.dll/.so)"`.

API règle confirmée depuis pdf_text.txt : `typedef int (*rule_fn)(int c[9])`,
layout row-major c[0..8], c[4]=centre, 0=mort, non-zero=vivant,
entrée toute-morte ⇒ sortie centre mort (garanti par la règle, ré-imposé par le moteur).

## Étapes suivantes (après 7)

- **Étape 8** : GUI pygame + pont ctypes (Python appelle la DLL C).
- **Étape 9** : perfs / SWAR si nécessaire (cible 10^5–10^6 steps/s).
- **Étape 10** : packaging.

## Commandes utiles

- Build + test :
  `$env:Path += ";C:\Users\Damdamdeo\AppData\Local\Microsoft\WinGet\Packages\BrechtSanders.WinLibs.POSIX.UCRT_Microsoft.Winget.Source_8wekyb3d8bbwe\mingw64\bin"; mingw32-make test`
  (utiliser `2>$null` pour masquer le stderr intentionnel des tests de chemin d'erreur ;
  vérifier `$LASTEXITCODE`).
- Python 3.12.10 : `C:\Users\Damdamdeo\AppData\Local\Programs\Python\Python312\python.exe`.
- Git : commits faits à chaque étape compile + tests verts. Jamais push/reset --hard/rebase
  sans demande explicite.

## Fichiers du projet

- `include/` : config.h, chunks.h, dense.h, sim_config.h, pattern.h, rule.h (non commité)
- `src/` : main.c, chunks.c, dense.c, sim_config.c, pattern.c
- `tests/` : test_chunks.c, test_dense.c, test_pattern.c, test_sim_config.c (+ rule_highlife.c, test_rule.c à venir)
- `pdf_text.txt` : texte du sujet extrait

## Historique des commits

| Hash | Étape |
|------|-------|
| 8a4ecf5 | 1 — squelette projet (Makefile, main.c CLI, config.h) |
| 1a01b3b | (intermédiaire) |
| 1a2b695 | 2 — grille dense de référence B3/S23 |
| 0cb2bcb | 3 — chunk store sparse complet |
| 218d548 | 4 — step double-buffer B3/S23 |
| 0b1d2a8 | 5 — formats de fichiers sparse/dense |
| 4a43b1b | 6 — parser config fichier |

Tous les tests verts, zéro warning à chaque étape.
