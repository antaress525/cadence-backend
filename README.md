# Cadence

Application locale FastAPI + Vue.js pour automatiser la génération d'articles
via l'interface web de DeepSeek. Voir `project-brief.md` pour le périmètre et
`database.md` pour le schéma de données.

## Démarrage

```bash
uv sync
uv run main.py          # http://127.0.0.1:8000
```

## API

Statistiques agrégées du dashboard :

```bash
curl http://127.0.0.1:8000/dashboard/stats
```

La réponse expose, pour la semaine en cours, le nombre total de tâches, de
succès et d'échecs (`value`) ainsi que leur évolution en pourcentage par
rapport à la semaine précédente (`evolution`, `null` si la semaine précédente
est à zéro). `average_tasks_per_batch` donne le nombre moyen de tâches par lot.
`monthly_tasks` fournit les totaux, succès et échecs pour chacun des 12 mois de
l'année en cours (les mois sans activité sont inclus avec des zéros), ce qui
permet de tracer le graphique d'évolution mensuelle.
Les compteurs hebdomadaires et mensuels se basent sur `updated_at`, c'est-à-dire
le moment où la tâche a atteint son statut courant, et sur des semaines ISO
(du lundi 00:00 UTC au lundi suivant).

### Lots

```bash
# Création d'un lot à partir d'un fichier Excel et d'un squelette de prompt
curl -X POST http://127.0.0.1:8000/batches \
  -F "file=@taches.xlsx" \
  -F "prompt_template=Rédige un article sur le thème : XXXXXXXXXXXXXXXXXXXXXXX"

# Liste paginée, triée du lot le plus récent au plus ancien
curl "http://127.0.0.1:8000/batches?page=1"

# Recherche (insensible à la casse) sur le nom du fichier
curl "http://127.0.0.1:8000/batches?search=janvier"

# Détail d'un lot (inclut le modèle de prompt)
curl http://127.0.0.1:8000/batches/1

# Suppression d'un lot et, en cascade, de ses tâches et réponses
curl -X DELETE http://127.0.0.1:8000/batches/1
```

`POST /batches` attend un formulaire `multipart/form-data` avec le fichier
Excel (`file`, `.xlsx` ou `.xlsm`) et le squelette de prompt
(`prompt_template`). Les tâches sont lues dans la **première colonne de la
première feuille**, sans ligne d'en-tête : chaque cellule non vide devient une
tâche `QUEUED`, les lignes vides et les autres colonnes sont ignorées. Le
squelette est stocké sur le lot ; son marqueur `XXXXXXXXXXXXXXXXXXXXXXX` est
remplacé par le thème de chaque tâche au moment de construire le prompt. Le lot
est créé avec le statut `PENDING`, et l'endpoint renvoie `201` avec son détail.
La requête est limitée à 10 Mio, avec un seul fichier et un seul champ texte
(1 Mio maximum).

`GET /batches` accepte `page` (défaut 1) et `search` (nom de fichier,
insensible à la casse). Chaque page contient 20 lots. La réponse contient
`items`, `total`, `page` et `pages`. Les caractères `%` et `_` de `search` sont
traités littéralement.

### Tâches d'un lot

```bash
# Première page des tâches d'un lot (20 par page), dans l'ordre des lignes
curl "http://127.0.0.1:8000/batches/1/tasks?page=1"

# Recherche sur le thème (insensible à la casse) et filtre par statut
curl "http://127.0.0.1:8000/batches/1/tasks?search=cyber&status=ERROR"
```

`GET /batches/{id}/tasks` retourne les tâches du lot, triées par `row_index`.
La réponse contient `items`, `total`, `page` et `pages` ; chaque page contient
20 tâches. Chaque tâche expose `response` : la réponse générée
(`id`, `content`, `created_at`) ou `null` tant qu'aucun article n'existe.
`search` porte sur `theme` et `status` accepte `QUEUED`, `RUNNING`,
`SUCCESS` ou `ERROR`. Les caractères `%` et `_` de `search` sont traités
littéralement. Renvoie `404` si le lot n'existe pas.

### Dates

Les champs de date (`created_at`, `updated_at`, `finished_at`) sont renvoyés
dans un format humain par le helper `format_datetime` de `formatting.py` :

- dates récentes : `il y a 5 minutes`, `il y a 3 heures`, `hier à 14:30`,
  `il y a 3 jours` ;
- dates plus anciennes : `2 déc. 2025 à 14:30` (mois abrégés en français).

Les dates naïves sont considérées comme UTC puis converties dans le fuseau
local du serveur.

## Tests

```bash
uv run pytest
```

Les tests utilisent une base SQLite en mémoire et ne touchent pas `cadence.db`.

## Qualité

```bash
uv run ruff check .
uv run ruff format --check .
uv run ty check
```

## Base de données

La configuration se fait dans un fichier `.env` (voir `.env.example`) :

```bash
cp .env.example .env
```

`CADENCE_DATABASE_URL` pointe par défaut vers SQLite dans `./cadence.db`
(relatif au répertoire de lancement). Les variables déjà présentes dans
l'environnement ont priorité sur le `.env`.

### Seeder

`seed.py` génère des lots, tâches et réponses cohérents (statuts, compteurs,
horodatages) pour le développement et les démos :

```bash
uv run python seed.py                       # 3 lots de 250 tâches
uv run python seed.py --batches 4 --tasks 20 --reset
uv run python seed.py --seed 7 --database-url sqlite:///./demo.db
```

Options : `--batches`, `--tasks` (par lot), `--seed`, `--reset`
(supprime les données existantes avant insertion), `--database-url`.

Les lots alternent les statuts `COMPLETED`, `PROCESSING`, `PENDING` et
`FAILED` ; les tâches réussies ont un `ArticleResponse`, les tâches en erreur
ont un `error_message`.
