# Cadence

Application locale FastAPI + Vue.js pour automatiser la génération d'articles
via l'interface web de DeepSeek. Voir `project-brief.md` pour le périmètre et
`database.md` pour le schéma de données.

## Démarrage

```bash
uv sync
uv run main.py          # http://127.0.0.1:8000
```

## Structure du projet

Tout le code applicatif vit dans le package `app/`, organisé par couche avec
une version d'API explicite :

```text
main.py                     # point d'entrée mince (uv run main.py, uvicorn main:app)
app/
  main.py                   # création de l'application FastAPI, lifespan, handler d'erreurs
  api/
    deps.py                 # dépendances FastAPI partagées (worker)
    v1/                     # endpoints HTTP et WebSocket v1
      router.py             # routeur monté sous /api/v1
      batches.py
      dashboard.py
      runs.py
      tasks.py
      ws.py
  schemas/v1/               # modèles Pydantic de réponse v1
    batches.py
    dashboard.py
    runs.py
    tasks.py
  services/v1/              # logique métier v1 (requêtes, règles, statistiques)
    batches.py
    dashboard.py
    errors.py
    excel.py
    runs.py
    tasks.py
  core/                     # configuration, base de données, événements, formatage
    config.py
    constants.py
    database.py
    events.py
    formatting.py
    search.py
  models/                   # modèles SQLModel (GenerationBatch, ArticleTask, ArticleResponse)
  worker/                   # worker Playwright et automatisation du navigateur
    browser.py
    deepseek.py
    login.py
    runner.py
  seed.py                   # données de démonstration
```

Une future version d'API pourra cohabiter en ajoutant un dossier `v2` dans
`app/api`, `app/schemas` et `app/services`.

## API

Toutes les routes REST et le WebSocket sont préfixés par `/api/v1`.

Statistiques agrégées du dashboard :

```bash
curl http://127.0.0.1:8000/api/v1/dashboard/stats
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

Deux endpoints détaillent la semaine en cours et incluent toujours les sept
jours de la semaine, y compris ceux sans activité :

```bash
# Nombre d'articles générés avec succès, jour par jour
curl http://127.0.0.1:8000/api/v1/dashboard/weekly-tasks

# Part des tâches réussies et échouées
curl http://127.0.0.1:8000/api/v1/dashboard/weekly-shares
```

`/api/v1/dashboard/weekly-tasks` renvoie `week_start` (lundi), `week_end` (dimanche) et
`days`, une liste de sept entrées `{date, success}` dans l'ordre du lundi au
dimanche. `date` est le nom du jour abrégé en trois lettres anglaises (`Mon`,
`Tue`, `Wed`, `Thu`, `Fri`, `Sat`, `Sun`), fourni par le helper
`format_weekday` de `app/core/formatting.py`, et `success` le nombre d'articles générés
avec succès ce jour-là (les tâches `ERROR`, `QUEUED` et `RUNNING` ne sont pas
comptées).

`/api/v1/dashboard/weekly-shares` renvoie `week_start`, `week_end`, les totaux `total`,
`success`, `error`, puis `success_share` et `error_share` en pourcentage arrondi
à une décimale (tous deux à `0.0` quand aucune tâche n'est terminée). Il ne
compte que les tâches terminées (`SUCCESS` ou `ERROR`).

### Heatmap calendaire

```bash
# Activité jour par jour de l'année en cours
curl http://127.0.0.1:8000/api/v1/dashboard/heatmap

# Année précise (entre 2000 et 2100)
curl "http://127.0.0.1:8000/api/v1/dashboard/heatmap?year=2025"
```

`/api/v1/dashboard/heatmap` renvoie `year`, `start_date` (1er janvier), `end_date`
(31 décembre), `max_success` (record journalier de l'année), `total_success`,
`total_error` et `days`. `days` contient **tous** les jours de l'année, y
compris ceux sans activité, dans l'ordre chronologique : chaque entrée expose
`date` (`YYYY-MM-DD`), `success`, `error`, `total` (`success + error`) et
`level`, une intensité de `0` (aucun succès) à `4` calculée relativement au
`max_success` de l'année (≤ 25 %, ≤ 50 %, ≤ 75 %, puis au-delà). Le front peut
donc colorer chaque case avec `level` et afficher les détails au survol avec les
compteurs. Les jours sont découpés en UTC, comme le reste du dashboard.

### Lots

```bash
# Création d'un lot à partir d'un fichier Excel et d'un squelette de prompt
curl -X POST http://127.0.0.1:8000/api/v1/batches \
  -F "file=@taches.xlsx" \
  -F "prompt_template=Rédige un article sur le thème : XXXXXXXXXXXXXXXXXXXXXXX"

# Liste paginée, triée du lot le plus récent au plus ancien
curl "http://127.0.0.1:8000/api/v1/batches?page=1"

# Recherche (insensible à la casse) sur le nom du fichier
curl "http://127.0.0.1:8000/api/v1/batches?search=janvier"

# Détail d'un lot (inclut le modèle de prompt)
curl http://127.0.0.1:8000/api/v1/batches/1

# Suppression d'un lot et, en cascade, de ses tâches et réponses
curl -X DELETE http://127.0.0.1:8000/api/v1/batches/1

# Téléchargement des articles générés du lot en Markdown
curl -OJ http://127.0.0.1:8000/api/v1/batches/1/download
```

`GET /api/v1/batches/{id}/download` renvoie un fichier Markdown
(`text/markdown; charset=utf-8`) nommé d'après le lot (`<Nom>.md`). Il contient
uniquement le contenu des réponses générées, dans l'ordre des lignes du lot.
Entre deux articles s'intercalent trois lignes vides, puis trois lignes de 50
underscores (`_`) ; aucun séparateur n'est ajouté après le dernier article. Si
aucune tâche n'a encore de réponse, le fichier est vide. Renvoie `404` si le
lot n'existe pas.

`POST /api/v1/batches` attend un formulaire `multipart/form-data` avec le fichier
Excel (`file`, `.xlsx` ou `.xlsm`) et le squelette de prompt
(`prompt_template`). Les tâches sont lues dans la **première colonne de la
première feuille**, sans ligne d'en-tête : chaque cellule non vide devient une
tâche `QUEUED`, les lignes vides et les autres colonnes sont ignorées. Le
squelette est stocké sur le lot ; il doit contenir le marqueur
`XXXXXXXXXXXXXXXXXXXXXXX`, remplacé par le thème de chaque tâche au moment de
construire le prompt. Sans ce marqueur, la création est refusée avec `422`. Le
lot est créé avec le statut `PENDING`, et l'endpoint renvoie `201` avec son
détail.
La requête est limitée à 10 Mio, avec un seul fichier et un seul champ texte
(1 Mio maximum).

`GET /api/v1/batches` accepte `page` (défaut 1) et `search` (nom de fichier,
insensible à la casse). Chaque page contient 20 lots. La réponse contient
`items`, `total`, `page` et `pages`. Chaque lot expose aussi `name`, dérivé de
`file_name` sans son extension, avec la première lettre en majuscule et toutes
les suivantes en minuscules (`Taches_Janvier.xlsx` → `Taches_janvier`). Les
caractères `%` et `_` de `search` sont traités littéralement.

### Tâches d'un lot

```bash
# Première page des tâches d'un lot (20 par page), dans l'ordre des lignes
curl "http://127.0.0.1:8000/api/v1/batches/1/tasks?page=1"

# Recherche sur le thème (insensible à la casse) et filtre par statut
curl "http://127.0.0.1:8000/api/v1/batches/1/tasks?search=cyber&status=ERROR"
```

`GET /api/v1/batches/{id}/tasks` retourne les tâches du lot, triées par `row_index`.
La réponse contient `items`, `total`, `page` et `pages` ; chaque page contient
20 tâches. Chaque tâche expose `response` : la réponse générée
(`id`, `content`, `created_at` pour la date de génération, `word_count` pour le
nombre de mots) ou `null` tant qu'aucun article n'existe. `search` porte sur
`theme` et `status` accepte `QUEUED`, `RUNNING`, `SUCCESS` ou `ERROR`. Les
caractères `%` et `_` de `search` sont traités littéralement. Renvoie `404` si
le lot n'existe pas.

Pour relancer une tâche en erreur, une fois qu'aucun lot ne tourne :

```bash
curl -X POST http://127.0.0.1:8000/api/v1/batches/1/tasks/42/retry
```

L'endpoint remet la tâche en `QUEUED`, efface son message d'erreur et démarre
le worker pour **cette tâche uniquement**, sans toucher aux autres tâches en
attente du lot. Il renvoie `202` avec `batch_id`, `task_id`, `task_status` et
`batch_status`. Renvoie `404` si le lot ou la tâche n'existe pas, `409` si un
lot est déjà en cours d'exécution ou si la tâche n'est pas en `ERROR`.

### Exécution Playwright

Installez d'abord Chromium (une seule fois) :

```bash
uv run playwright install chromium
```

Sur Linux, si Chromium signale des bibliothèques système manquantes, utilisez
`uv run playwright install --with-deps chromium` (les droits administrateur
peuvent être demandés).

Lancez ensuite un lot. Le worker ouvre un navigateur, se connecte au profil
persistant et traite les tâches `QUEUED` une par une, dans l'ordre des lignes :

```bash
# Démarre le lot (réponse 202 immédiate, traitement en arrière-plan)
curl -X POST http://127.0.0.1:8000/api/v1/batches/1/run

# Remet aussi les tâches ERROR dans la file avant de démarrer
curl -X POST "http://127.0.0.1:8000/api/v1/batches/1/run?retry_errors=true"

# Demande un arrêt : la tâche en cours est remise en QUEUED et le lot
# repasse en PENDING pour pouvoir être repris plus tard
curl -X POST http://127.0.0.1:8000/api/v1/batches/1/stop

# État du worker (lot, tâche et nombre de tâches traitées)
curl http://127.0.0.1:8000/api/v1/runner
```

Un seul lot tourne à la fois, car un seul profil de navigateur est utilisé.
`POST /api/v1/batches/{id}/run` renvoie :

- `202` avec `batch_id`, `status`, `queued_tasks` et `retried_errors` quand le
  lot est accepté ;
- `409` si un autre lot tourne déjà ou s'il ne reste aucune tâche en attente
  (le message indique `retry_errors=true` lorsque seules des erreurs restent) ;
- `422` si le squelette du prompt ne contient pas le marqueur
  `XXXXXXXXXXXXXXXXXXXXXXX`.

Pendant le développement, la fenêtre Playwright s'ouvre par défaut
(`CADENCE_HEADLESS=false`). Lorsqu'aucune session DeepSeek n'est présente dans
le profil, le worker ouvre un **navigateur standard non automatisé** (sans
Playwright/CDP) sur ce même profil : connectez-vous et résolvez le captcha dans
cette fenêtre, puis **fermez-la** pour enregistrer la session. Le worker relance
ensuite Playwright et démarre le lot. Sans cette étape, le captcha peut ignorer
les interactions dans un navigateur contrôlé par Playwright. Vous pouvez aussi
faire cette connexion à l'avance, sans lancer le lot :

```bash
uv run python -m app.worker.login
```

Le profil persistant conserve ensuite la session, ce qui permet de passer en
mode sans fenêtre une fois la connexion effectuée :

```bash
CADENCE_HEADLESS=true uv run main.py
```

Le navigateur de connexion et Playwright utilisent le même binaire : Chromium
fourni par Playwright par défaut, ou le navigateur indiqué par
`CADENCE_BROWSER_CHANNEL` (`chrome`, `chromium`, `brave`, `msedge` ou chemin
d'un exécutable). En mode `headless`, aucune fenêtre n'est ouverte : une session
absente lève immédiatement une erreur.

Pour chaque tâche, le worker ouvre un **nouveau chat** (navigation vers la
racine de DeepSeek), remplace le marqueur par le thème, envoie le prompt,
attend que le texte de la réponse soit stable, puis extrait les blocs HTML
avec Selectolax. La tâche passe en `SUCCESS` et sa réponse est enregistrée
dans `article_responses`. Une erreur isole la tâche en `ERROR` et le worker
continue avec la suivante. Après trois échecs consécutifs, il s'arrête et le
lot passe `FAILED` pour éviter une boucle d'erreurs ; les tâches restantes
demeurent `QUEUED`. Les compteurs du lot (`completed_count`, `failed_count`)
sont recalculés depuis la base. En fin de traitement, le lot passe
`COMPLETED` s'il reste au moins un article réussi, `FAILED` si toutes les
tâches ont échoué ou en cas d'erreur fatale (session expirée, navigateur
injoignable) ; un arrêt manuel le laisse en `PENDING` avec les tâches
restantes en `QUEUED`.

Entre deux tâches, une pause aléatoire est tirée entre
`CADENCE_MIN_DELAY_SECONDS` et `CADENCE_MAX_DELAY_SECONDS`. Avec les valeurs
par défaut (60–90 s) et une génération de 60 à 120 s, comptez environ 2 à
3 minutes et demie par tâche, soit typiquement 7 à 18 heures pour 200 à
300 tâches. Pour tester rapidement le flux, mettez les deux bornes à `0` ;
ajustez-les ensuite selon la durée réelle des générations et le rythme
souhaité. Augmentez ces bornes si vous visez l'étalement de 24–48 h décrit
dans le brief.

Si l'application redémarre, les tâches restées `RUNNING` sont remises en
`QUEUED` et les lots `PROCESSING` inachevés repassent en `PENDING` : il
suffit de relancer l'endpoint `run` pour reprendre le travail restant.

### Suivi en temps réel (WebSocket)

`GET /api/v1/runner` reste disponible pour un rafraîchissement ponctuel, mais le
suivi continu passe par un WebSocket :

```
ws://127.0.0.1:8000/api/v1/ws/runner
```

À la connexion, le serveur envoie immédiatement un instantané de l'état
courant, puis un nouvel instantané **complet** à chaque changement :

```json
{
  "type": "runner_state",
  "busy": true,
  "batch_id": 3,
  "batch_status": "PROCESSING",
  "phase": "generating",
  "started_at": "2026-12-06T10:00:00+00:00",
  "elapsed_seconds": 1830,
  "processed_tasks": 12,
  "total_tasks": 250,
  "completed_tasks": 11,
  "failed_tasks": 1,
  "current_task": { "id": 42, "row_index": 12, "theme": "…" },
  "pause_until": null
}
```

- `phase` vaut `starting`, `generating`, `between`, `waiting` (pause
  aléatoire en cours, avec `pause_until`), `stopping` (arrêt demandé) ou
  `finished` (dernier message, `busy` passe à `false`) ;
- `current_task` est `null` hors génération ; `pause_until` permet d'afficher
  un compte à rebours avant la tâche suivante ;
- `total_tasks` et les compteurs viennent de la base, recalculés après chaque
  tâche ;
- pendant les longues pauses, un message `{"type": "keepalive"}` est envoyé
  toutes les 25 s pour détecter une connexion morte.

Comme chaque message contient l'état complet, un client qui se reconnecte
reçoit tout de suite l'état courant, sans rejouer d'événements. Exemple
minimal en JavaScript :

```js
function watchRunner(onState) {
  const socket = new WebSocket("ws://127.0.0.1:8000/api/v1/ws/runner");
  socket.onmessage = (event) => {
    const message = JSON.parse(event.data);
    if (message.type === "runner_state") onState(message);
  };
  socket.onclose = () => setTimeout(() => watchRunner(onState), 2000);
}
```

Le front peut ainsi afficher un spinner sur la ligne du lot dont
`batch_id === state.batch_id` quand `busy` est vrai, une barre de progression
`(completed_tasks + failed_tasks) / total_tasks`, le thème en cours et le
temps restant avant la prochaine tâche.

### Variables d'environnement

| Variable | Défaut | Rôle |
| --- | --- | --- |
| `CADENCE_HEADLESS` | `false` | Ouvre la fenêtre Playwright en développement. |
| `CADENCE_BROWSER_PROFILE` | `.playwright/deepseek-profile` | Profil persistant (session DeepSeek). |
| `CADENCE_BROWSER_CHANNEL` | vide | Navigateur installé à utiliser (`chrome`, `brave`, etc. ou chemin). Vide = Chromium fourni par Playwright. |
| `CADENCE_SLOW_MO_MS` | `0` | Ralentissement des actions Playwright. |
| `CADENCE_DEEPSEEK_URL` | `https://chat.deepseek.com/` | Racine de l'interface web. |
| `CADENCE_LOGIN_TIMEOUT_SECONDS` | `300` | Attente maximale de la connexion manuelle dans le navigateur standard. |
| `CADENCE_RESPONSE_TIMEOUT_SECONDS` | `600` | Délai maximal d'une génération. |
| `CADENCE_RESPONSE_STABLE_SECONDS` | `6` | Durée de stabilité du texte avant de considérer la réponse finie. |
| `CADENCE_MIN_DELAY_SECONDS` | `60` | Pause minimale entre deux tâches. |
| `CADENCE_MAX_DELAY_SECONDS` | `90` | Pause maximale entre deux tâches. |

Le profil `.playwright/` est ignoré par Git : il contient les cookies de
connexion DeepSeek et ne doit pas être versionné. Les tests n'ouvrent aucun
navigateur : ils utilisent un client Playwright simulé.

### Dates

Les champs de date (`created_at`, `updated_at`, `finished_at`) sont renvoyés
dans un format humain par le helper `format_datetime` de `app/core/formatting.py` :

- dates récentes : `5 minutes ago`, `3 hours ago`, `yesterday at 14:30`,
  `3 days ago` ;
- dates plus anciennes : `2 Dec 2025 at 14:30` (mois abrégés en anglais).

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

`app/seed.py` génère des lots, tâches et réponses cohérents (statuts, compteurs,
horodatages) pour le développement et les démos :

```bash
uv run python -m app.seed                       # 3 lots de 250 tâches
uv run python -m app.seed --batches 4 --tasks 20 --reset
uv run python -m app.seed --seed 7 --database-url sqlite:///./demo.db
```

Options : `--batches`, `--tasks` (par lot), `--seed`, `--reset`
(supprime les données existantes avant insertion), `--database-url`.

Les lots alternent les statuts `COMPLETED`, `PROCESSING`, `PENDING` et
`FAILED` ; les tâches réussies ont un `ArticleResponse`, les tâches en erreur
ont un `error_message`.
