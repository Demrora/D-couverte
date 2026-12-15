# Sécurité

## Signaler une faille
Merci de **ne pas ouvrir de ticket public**. Utilisez l'onglet **Security → Report a vulnerability** du dépôt
GitHub (signalement privé). Réponse visée sous une semaine.

## Ce qu'il faut savoir
- **Découverte est faite pour un réseau local.** Pour l'ouvrir sur Internet, mettez-la derrière un proxy en HTTPS
  (Traefik, Caddy, nginx…) et activez un mot de passe ou une authentification de proxy (`AUTH_ENTETE`).
- **Les clés d'API sont enregistrées en clair** dans la base SQLite du dossier `/data`, comme le font Lidarr, Radarr,
  Sonarr ou Prowlarr dans leur propre configuration : l'application doit pouvoir les envoyer à ces services. Protégez
  donc ce dossier (droits d'accès, sauvegardes non publiques).
- Les clés ne sont **jamais renvoyées à la page** : un champ déjà enregistré reste vide et il suffit de le laisser vide pour garder la clé. Si l'adresse
  d'un service change, sa clé doit être saisie à nouveau (pour qu'une clé ne parte pas vers une autre adresse).
- Le mot de passe est stocké sous forme d'empreinte (PBKDF2-SHA256, sel aléatoire). Les essais sont limités
  (10 échecs par adresse et 30 au total par tranche de 10 minutes).
- Les formulaires refusent les requêtes envoyées depuis un autre site (vérification `Origin` / `Sec-Fetch-Site`).
- `docker compose exec decouverte python3 /app/app.py --reinitialiser-acces` retire le mot de passe en cas d'oubli.
