# Project Brief — DeepSeek Auto-Pilot

## 1. Contexte
Un collaborateur de l'entreprise X doit produire un volume d'articles (environ **200 à 300 tâches par lot**) sur une fenêtre de **24 à 48 heures**.

Aujourd'hui, le processus est manuel :
1. Récupérer les tâches dans un fichier **Excel**.
2. Injecter les données de chaque tâche dans un squelette de prompt issu d'un fichier **Word**.
3. Copier le prompt généré et l'envoyer dans l'interface web de **DeepSeek**.
4. Récupérer le texte généré.

## 2. Contraintes et Exigences Clés
* **Auditabilité / Compte encadré :** L'entreprise X fournit un compte DeepSeek et vérifie l'historique des prompts. L'automatisation doit passer par l'interface web officielle via le navigateur afin que chaque requête apparaisse naturellement dans l'historique du compte.
* **Isolation des contextes :** Chaque prompt doit être exécuté dans un **nouveau chat** (`New chat`) pour éviter toute contamination de contexte entre deux articles et garder un historique clair.
* **Rythme non-intensif :** L'exécution sur 24 à 48 heures doit être lissée avec des pauses aléatoires (comportement humain) afin d'éviter la saturation de l'interface, les blocages ou les détections anti-bot.
* **Résilience et reprise :** Le traitement doit enregistrer l'état d'avancement en base de données pour reprendre sans perte en cas d'interruption (réseau, arrêt machine, erreur ponctuelle).
* **Application légère :** Une mini web application locale permettant d'importer les fichiers, de lancer le traitement, de suivre l'avancement et de consulter/exporter les résultats.

## 3. Stack Technique
L'application repose sur un **back-end Python (FastAPI)** pilotant un **worker Playwright** avec parsing HTML via **Selectolax** et persistance **SQLite**, associée à un **front-end Vue.js**.

## 4. Périmètre Fonctionnel V1
* Import d'un fichier Excel (liste des tâches / thèmes) et d'un fichier Word (modèle de prompt).
* Création d'un lot (`GenerationBatch`) et découpage en tâches unitaires (`ArticleTask`).
* Exécution automatisée via navigateur (1 tâche = 1 nouveau chat + attente de fin de génération + pause aléatoire).
* Persistance des statuts et des articles générés en base de données (`ArticleResponse`).
* Tableau de bord web (Vue.js) affichant les statistiques, l'état des tâches et le lancement du traitement.

## 5. Risques Principaux & Mitigation
* **Changement de sélecteurs / UI DeepSeek :** Prévoir des sélecteurs résilients et des timeouts configurables.
* **Déconnexion / Session expirée :** Utiliser un profil navigateur persistant après une première connexion manuelle.
* **Interruption longue durée (24–48h):** S'appuyer sur les statuts en base (`QUEUED`, `RUNNING`, `SUCCESS`, `ERROR`) pour relancer uniquement ce qui reste à faire.
