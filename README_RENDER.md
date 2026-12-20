# Chakrounview v18 — fichiers de déploiement Render

## Fichiers inclus
- `main.py` : code Chakrounview v18 adapté à Render (port fourni par Render, écoute sur `0.0.0.0`, démarrage des tâches de fond sous Gunicorn, route de santé et protection par identifiant/mot de passe).
- `requirements.txt` : bibliothèques Python nécessaires.
- `render.yaml` : configuration Render Blueprint.
- `Procfile` : commande Gunicorn équivalente, pour les plateformes qui lisent un Procfile.
- `.gitignore` : évite d'envoyer les fichiers temporaires et données locales dans le dépôt.

## Déploiement
1. Place tous les fichiers de ce dossier à la racine d'un même dépôt Git.
2. Envoie ce dépôt vers ton fournisseur Git.
3. Dans Render, crée un **Blueprint** relié à ce dépôt et applique `render.yaml`.
4. Lors de la configuration, définis `APP_USERNAME` et `APP_PASSWORD` avec un identifiant et un mot de passe forts et uniques. Ne les écris pas dans le code et ne les ajoute jamais au dépôt.
5. Ouvre l'adresse Render du service. Le navigateur demandera les identifiants HTTP Basic Auth.

### Création manuelle d'un Web Service
- Runtime : Python
- Build command : `pip install -r requirements.txt`
- Start command : `gunicorn --workers 1 --threads 8 --timeout 120 main:app`
- Health check path : `/healthz`
- Variables d'environnement : `CHAKROUNVIEW_PUBLIC=1`, `CHAKROUNVIEW_DATA_DIR=/var/data`, `APP_USERNAME`, `APP_PASSWORD`.

## Limites importantes
- Sur Render, le service écoute sur le port `PORT` et sur `0.0.0.0`. La page et toutes les routes API sont protégées par HTTP Basic Auth. Seule `/healthz` reste accessible sans connexion pour le contrôle de santé Render.
- Le Blueprint fourni utilise le plan Free pour éviter de choisir un service payant à ta place. Le système de fichiers du plan Free est temporaire : les fichiers JSON du compte démo et du journal peuvent disparaître lors d'un redémarrage, d'un redéploiement ou d'une mise en veille. Pour conserver ces données, passe à un service payant et ajoute un disque persistant monté sur `/var/data`.
- L'intégration MetaTrader 5 ne peut pas se connecter depuis le service Render Linux : MT5 nécessite un environnement Windows compatible et un terminal MT5 ouvert. Cette version Render sert à afficher l'interface et les données de marché ; les fonctions de compte et de trading MT5 ne seront pas connectées depuis Render.
- Le terminal interroge des fournisseurs externes de données. Le plan Free peut se mettre en veille et les fournisseurs peuvent appliquer des limites de requêtes. Il ne s'agit pas d'un flux à latence garantie.
- Ne place aucune clé d'API ou aucun mot de passe dans Git. Garde les identifiants dans les variables d'environnement Render et privilégie les clés en lecture seule lorsqu'elles sont nécessaires.
