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
