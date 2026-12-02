"""Populate the Cadence database with fake but consistent demo data.

The seeder creates ``GenerationBatch`` rows with their ``ArticleTask`` rows and,
for successful tasks, an ``ArticleResponse``. Statuses, counters and timestamps
are kept coherent so the dashboard has something realistic to display.

Usage:
    uv run python seed.py
    uv run python seed.py --batches 2 --tasks 40 --reset
    uv run python seed.py --seed 7 --database-url sqlite:///./demo.db

The database URL defaults to ``CADENCE_DATABASE_URL`` (or ``cadence.db``).
"""

from __future__ import annotations

import argparse
import os
import random
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete
from sqlmodel import Session

from models import (
    ArticleResponse,
    ArticleTask,
    BatchStatus,
    GenerationBatch,
    TaskStatus,
)

PROMPT_TEMPLATE = """Rédige un article de blog en français sur le thème suivant : « {theme} ».

Contraintes :
- Longueur : 700 à 900 mots.
- Ton : professionnel, clair et pédagogique.
- Structure : une introduction, 3 à 4 sections avec des sous-titres, une conclusion.
- Ajoute une méta-description de 150 caractères maximum à la fin.
- Ne mentionne pas que l'article a été généré par une IA.
"""

_TOPICS = [
    "le référencement naturel en 2026",
    "l'automatisation du service client",
    "la stratégie de contenu B2B",
    "le e-commerce éco-responsable",
    "la cybersécurité pour les PME",
    "le télétravail hybride",
    "la fidélisation client par email",
    "l'intelligence artificielle générative",
    "la transition énergétique des entreprises",
    "le marketing d'influence",
    "la gestion de projet agile",
    "l'expérience utilisateur mobile",
    "le recrutement assisté par IA",
    "la logistique du dernier kilomètre",
    "la souveraineté des données",
    "le commerce local et le digital",
    "la formation continue en entreprise",
    "le financement participatif",
    "la santé mentale au travail",
    "les objets connectés dans l'industrie",
    "la stratégie omnicanale",
    "l'accessibilité numérique",
    "la blockchain au-delà des cryptomonnaies",
    "le personal branding des dirigeants",
    "la réduction de l'empreinte carbone numérique",
    "les tunnels de conversion",
    "la gestion de la réputation en ligne",
    "le low-code et le no-code",
    "l'analyse de données prédictive",
    "la communication de crise",
    "le tourisme durable",
    "la restauration locale face aux plateformes",
    "le podcast comme canal marketing",
    "la propriété intellectuelle à l'ère du numérique",
    "les achats responsables",
    "la mobilité douce en ville",
    "la culture de l'échec en entreprise",
    "le mentorat professionnel",
    "la traçabilité des produits",
    "les nouvelles attentes de la génération Z",
]

_ANGLES = [
    "Guide pratique",
    "Analyse",
    "Tendances 2026",
    "Étude de cas",
    "Checklist",
    "Comparatif",
    "Erreurs à éviter",
    "Stratégie",
    "Les fondamentaux",
    "Point de vue d'expert",
    "Outils recommandés",
    "Budget et ROI",
]

_FILE_PREFIXES = [
    "taches_articles",
    "themes_blog",
    "planning_editorial",
    "mots_cles",
    "contenus_semaine",
]

_ERROR_MESSAGES = [
    "Timeout en attendant la fin de génération (120 s).",
    "Sélecteur introuvable : bouton d'envoi du message.",
    "Session DeepSeek expirée, reconnexion nécessaire.",
    "Réponse vide reçue de l'interface.",
    "Navigation interrompue : net::ERR_NETWORK_CHANGED.",
    "Limitation temporaire de l'interface, nouvelle tentative échouée.",
    "Échec du parsing HTML : contenu de réponse introuvable.",
]

_INTROS = [
    "Ce sujet occupe aujourd'hui une place centrale dans les priorités des équipes.",
    "Les pratiques évoluent vite, et il devient difficile de distinguer les tendances durables des effets de mode.",
    "De nombreuses organisations cherchent encore le bon équilibre entre ambition et simplicité de mise en œuvre.",
    "Avant d'investir du temps et des ressources, il est utile de clarifier les objectifs et les contraintes.",
    "La littérature spécialisée abonde de promesses, mais les retours terrain racontent souvent une histoire plus nuancée.",
]

_SECTION_TITLES = [
    "Comprendre les enjeux",
    "Les bonnes pratiques à adopter",
    "Les pièges les plus fréquents",
    "Mettre en place une démarche progressive",
    "Mesurer les résultats",
    "Ce qu'il faut retenir",
    "Un exemple concret",
    "Les outils et ressources utiles",
]

_SENTENCES = [
    "La première étape consiste à poser un diagnostic honnête de la situation actuelle.",
    "Il est préférable de commencer petit, avec un périmètre clairement délimité.",
    "Les équipes qui réussissent sont celles qui acceptent de mesurer avant d'optimiser.",
    "Un accompagnement interne ou externe peut accélérer sensiblement la montée en compétence.",
    "La documentation des décisions permet d'éviter de répéter les mêmes erreurs.",
    "Les retours utilisateurs constituent une source d'information souvent sous-exploitée.",
    "Il ne faut pas sous-estimer le temps nécessaire à l'adoption des nouveaux outils.",
    "Les indicateurs choisis doivent rester peu nombreux et faciles à interpréter.",
    "Une approche itérative réduit le risque et permet d'ajuster le cap rapidement.",
    "La transparence vis-à-vis des parties prenantes renforce la confiance sur la durée.",
    "Les contraintes réglementaires doivent être intégrées dès la conception du projet.",
    "La formation des équipes est un investissement dont le retour se mesure sur plusieurs mois.",
    "Les gains les plus visibles apparaissent souvent dans les processus les plus répétitifs.",
    "Il est utile de prévoir des points de revue réguliers pour corriger les dérives.",
    "La qualité des données conditionne largement la pertinence des décisions prises.",
    "Un pilote limité à un seul service permet de valider les hypothèses à moindre coût.",
]

_CONCLUSIONS = [
    "En résumé, la réussite repose davantage sur la régularité que sur les grands projets ponctuels.",
    "L'essentiel est de garder une démarche pragmatique, mesurable et adaptée à son contexte.",
    "Les organisations qui avancent par petites étapes solides obtiennent souvent les meilleurs résultats.",
    "Il reste encore beaucoup à expérimenter, et c'est précisément ce qui rend le sujet passionnant.",
]


def _now() -> datetime:
    return datetime.now(UTC)


def _shuffled(items: list[TaskStatus], rng: random.Random) -> list[TaskStatus]:
    rng.shuffle(items)
    return items


def _make_themes(rng: random.Random, count: int) -> list[str]:
    combos = [f"{angle} : {topic}" for topic in _TOPICS for angle in _ANGLES]
    rng.shuffle(combos)
    if count <= len(combos):
        return combos[:count]

    themes = list(combos)
    while len(themes) < count:
        base = rng.choice(combos)
        themes.append(f"{base} (partie {len(themes) - len(combos) + 2})")
    return themes[:count]


def _task_statuses(
    rng: random.Random, batch_status: BatchStatus, count: int
) -> list[TaskStatus]:
    """Return one status per row, processed rows first (row order)."""
    if count <= 0:
        return []
    if batch_status is BatchStatus.PENDING:
        return [TaskStatus.QUEUED] * count
    if batch_status is BatchStatus.COMPLETED:
        errors = int(count * rng.uniform(0, 0.03))
        return _shuffled(
            [TaskStatus.SUCCESS] * (count - errors)
            + [TaskStatus.ERROR] * errors,
            rng,
        )
    if batch_status is BatchStatus.FAILED:
        processed = max(1, int(count * rng.uniform(0.05, 0.35)))
        errors = max(1, int(processed * rng.uniform(0.5, 0.9)))
        processed_statuses = _shuffled(
            [TaskStatus.SUCCESS] * (processed - errors)
            + [TaskStatus.ERROR] * errors,
            rng,
        )
        return processed_statuses + [TaskStatus.QUEUED] * (count - processed)

    # PROCESSING
    processed = int(count * rng.uniform(0.2, 0.8))
    errors = int(processed * rng.uniform(0, 0.08))
    processed_statuses = _shuffled(
        [TaskStatus.SUCCESS] * (processed - errors)
        + [TaskStatus.ERROR] * errors,
        rng,
    )
    running = 1 if processed < count and rng.random() < 0.75 else 0
    queued = count - processed - running
    return (
        processed_statuses
        + [TaskStatus.RUNNING] * running
        + [TaskStatus.QUEUED] * queued
    )


def _batch_window(
    rng: random.Random, status: BatchStatus, now: datetime
) -> tuple[datetime, datetime | None]:
    if status in (BatchStatus.COMPLETED, BatchStatus.FAILED):
        created_at = now - timedelta(hours=rng.uniform(48, 24 * 30))
        finished_at = created_at + timedelta(hours=rng.uniform(24, 48))
        return created_at, min(finished_at, now - timedelta(minutes=5))
    if status is BatchStatus.PROCESSING:
        return now - timedelta(hours=rng.uniform(1, 20)), None
    return now - timedelta(hours=rng.uniform(0.5, 72)), None


def _build_article(rng: random.Random, theme: str) -> str:
    title = theme.split(" : ", 1)[-1].strip()
    title = title[:1].upper() + title[1:]

    parts = [f"# {title}", "", rng.choice(_INTROS)]
    for heading in rng.sample(_SECTION_TITLES, k=rng.randint(3, 4)):
        paragraphs = " ".join(rng.sample(_SENTENCES, k=rng.randint(4, 7)))
        parts += ["", f"## {heading}", "", paragraphs]
    parts += ["", "## Conclusion", "", rng.choice(_CONCLUSIONS), ""]
    return "\n".join(parts)


def _build_batch(
    rng: random.Random,
    *,
    index: int,
    task_count: int,
    status: BatchStatus,
    now: datetime,
) -> tuple[GenerationBatch, list[ArticleTask], list[ArticleResponse]]:
    created_at, finished_at = _batch_window(rng, status, now)
    themes = _make_themes(rng, task_count)
    statuses = _task_statuses(rng, status, task_count)

    batch = GenerationBatch(
        file_name=f"{rng.choice(_FILE_PREFIXES)}_lot_{index:02d}.xlsx",
        prompt_template=PROMPT_TEMPLATE,
        total_rows=task_count,
        status=status,
        created_at=created_at,
        updated_at=created_at,
        finished_at=finished_at,
    )

    window_end = finished_at or now
    window_seconds = max((window_end - created_at).total_seconds(), 60.0)

    tasks: list[ArticleTask] = []
    responses: list[ArticleResponse] = []
    completed = 0
    failed = 0
    last_update = created_at

    for row_index, (theme, task_status) in enumerate(
        zip(themes, statuses, strict=True)
    ):
        task_created = created_at + timedelta(seconds=rng.uniform(0, 120))

        if task_status is TaskStatus.QUEUED:
            task_updated = task_created
        elif task_status is TaskStatus.RUNNING:
            task_updated = max(
                task_created, now - timedelta(seconds=rng.uniform(10, 900))
            )
        else:
            progress = (row_index + rng.uniform(0.2, 0.8)) / max(task_count, 1)
            task_updated = created_at + timedelta(
                seconds=window_seconds * progress
            )

        error_message = None
        if task_status is TaskStatus.SUCCESS:
            completed += 1
            responses.append(
                ArticleResponse(
                    article_task_id=0,  # filled after the task is flushed
                    content=_build_article(rng, theme),
                    created_at=task_updated,
                )
            )
        elif task_status is TaskStatus.ERROR:
            failed += 1
            error_message = rng.choice(_ERROR_MESSAGES)

        task = ArticleTask(
            generation_batch_id=0,  # filled after the batch is flushed
            row_index=row_index,
            theme=theme,
            status=task_status,
            error_message=error_message,
            created_at=task_created,
            updated_at=task_updated,
        )
        tasks.append(task)
        last_update = max(last_update, task_updated)

    batch.completed_count = completed
    batch.failed_count = failed
    batch.updated_at = last_update
    return batch, tasks, responses


def seed_database(
    session: Session,
    *,
    batch_count: int = 3,
    tasks_per_batch: int = 250,
    seed: int = 42,
    reset: bool = False,
) -> list[GenerationBatch]:
    """Insert demo batches, tasks and responses, then commit."""
    if reset:
        session.exec(delete(ArticleResponse))
        session.exec(delete(ArticleTask))
        session.exec(delete(GenerationBatch))
        session.commit()

    rng = random.Random(seed)
    now = _now()
    statuses = [
        BatchStatus.COMPLETED,
        BatchStatus.PROCESSING,
        BatchStatus.PENDING,
        BatchStatus.FAILED,
    ]

    batches: list[GenerationBatch] = []
    for index in range(1, batch_count + 1):
        status = statuses[(index - 1) % len(statuses)]
        batch, tasks, responses = _build_batch(
            rng,
            index=index,
            task_count=tasks_per_batch,
            status=status,
            now=now,
        )

        session.add(batch)
        session.flush()  # assign batch.id
        assert batch.id is not None

        for task in tasks:
            task.generation_batch_id = batch.id
        session.add_all(tasks)
        session.flush()  # assign task ids

        success_tasks = [t for t in tasks if t.status is TaskStatus.SUCCESS]
        for task, response in zip(success_tasks, responses, strict=True):
            assert task.id is not None
            response.article_task_id = task.id
        session.add_all(responses)

        batches.append(batch)

    session.commit()
    return batches


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Seed the Cadence database.")
    parser.add_argument(
        "--batches", type=int, default=3, help="number of batches (default: 3)"
    )
    parser.add_argument(
        "--tasks",
        type=int,
        default=250,
        help="tasks per batch (default: 250)",
    )
    parser.add_argument(
        "--seed", type=int, default=42, help="random seed (default: 42)"
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="delete existing batches, tasks and responses before seeding",
    )
    parser.add_argument(
        "--database-url",
        default=None,
        help="override CADENCE_DATABASE_URL for this run",
    )
    args = parser.parse_args(argv)
    if args.batches < 1:
        parser.error("--batches must be >= 1")
    if args.tasks < 1:
        parser.error("--tasks must be >= 1")
    return args


def _print_summary(batches: list[GenerationBatch]) -> None:
    print(f"\nSeeded {len(batches)} batch(es):\n")
    for batch in batches:
        print(
            f"  #{batch.id:<3} {batch.file_name:<32} "
            f"{batch.status.value:<10} "
            f"{batch.completed_count}/{batch.total_rows} ok, "
            f"{batch.failed_count} erreur(s)"
        )
    total_tasks = sum(b.total_rows for b in batches)
    total_ok = sum(b.completed_count for b in batches)
    total_errors = sum(b.failed_count for b in batches)
    print(
        f"\nTotal: {total_tasks} tâche(s), {total_ok} succès, "
        f"{total_errors} erreur(s).\n"
    )


def main(argv: list[str] | None = None) -> None:
    args = _parse_args(argv)
    if args.database_url:
        os.environ["CADENCE_DATABASE_URL"] = args.database_url

    from database import SessionLocal, init_db

    init_db()
    with SessionLocal() as session:
        batches = seed_database(
            session,
            batch_count=args.batches,
            tasks_per_batch=args.tasks,
            seed=args.seed,
            reset=args.reset,
        )
    _print_summary(batches)


if __name__ == "__main__":
    main()
