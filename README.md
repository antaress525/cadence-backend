# Cadence

Application locale FastAPI + Vue.js pour automatiser la génération d'articles
via l'interface web de DeepSeek. Voir `project-brief.md` pour le périmètre et
`database.md` pour le schéma de données.

## Démarrage

```bash
uv sync
uv run main.py          # http://127.0.0.1:8000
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
