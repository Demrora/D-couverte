"""Découverte — traduction anglaise de la page.

La page est écrite en français ; en anglais, chaque texte affiché passe par ce dictionnaire (dans le navigateur).
EXACT : texte entier -> traduction. MOTIFS : morceaux de phrase (expressions régulières JavaScript), appliqués dans
l'ordre aux textes qui ne sont pas dans EXACT. Pour ajouter une langue : copier EN, traduire, l'ajouter à LANGUES."""
import json

EN_EXACT = {
    # barre du bas, titres
    "Liste de souhaits": "Wishlist", "Films": "Movies", "Séries": "TV shows", "Réglages": "Settings",
    "Suggestions": "Suggestions", "Mes demandes": "My requests", "Propositions": "Suggestions", "Ma liste": "My list",
    "Rechercher": "Search", "Par artiste": "By artist", "Par album": "By album", "Par morceau": "By track", "Chercher": "Search",
    "Recherche": "Search",
    "Albums choisis d'après tes écoutes": "Albums picked from what you listen to",
    "Cherche un artiste ou directement un album": "Search for an artist or an album",
    "Propositions de films pour ta bibliothèque": "Movie suggestions for your library",
    "Des séries proches de celles que tu regardes": "Shows similar to the ones you watch",
    "Connexion à ton serveur multimédia et à tes outils de téléchargement": "Connection to your media server and download tools",
    "Nom d'un artiste…": "Artist name…", "Titre d'un album (et artiste si besoin)…": "Album title (and artist if needed)…",
    "Titre d'un morceau (et artiste si besoin)…": "Track title (and artist if needed)…",
    "Chargement…": "Loading…", "Chargement des propositions…": "Loading suggestions…",
    # musique
    "Envoi à Lidarr…": "Sending to Lidarr…", "Demandé · recherche en cours": "Requested · searching",
    "Demandé · en attente": "Requested · waiting", "Téléchargement": "Downloading", "✓ Disponible": "✓ Available",
    "Introuvable": "Not found", "Erreur": "Error", "Mauvais album (autre tome)": "Wrong album (other volume)",
    "Aucune suggestion pour l'instant.": "No suggestions yet.", "Touche ↻ pour lancer un calcul.": "Tap ↻ to start a calculation.",
    "Aucune demande pour l'instant.": "No requests yet.", "Nouveautés de tes artistes": "New from your artists",
    "D'autres idées pour toi": "More ideas for you", "D'autres idées": "More ideas", "Nouveauté de": "New from",
    "Parce que tu écoutes": "Because you listen to", "Pas assez de notes pour un indice": "Not enough ratings for a score",
    "Demander à Lidarr": "Request in Lidarr", "Pas intéressé": "Not interested", "Fermer": "Close",
    "Demande envoyée à Lidarr": "Request sent to Lidarr", "D'accord, on ne le proposera plus": "OK, it won't be suggested again",
    "D'accord, on ne la proposera plus": "OK, it won't be suggested again",
    "Calcul lancé (quelques minutes)": "Calculation started (a few minutes)", "Connexion impossible": "Connection failed",
    "Écouter sur YouTube": "Listen on YouTube", "Voir la discographie": "See discography", "‹ Résultats": "‹ Results",
    "Discographie (MusicBrainz)…": "Discography (MusicBrainz)…", "Déjà dans Lidarr": "Already in Lidarr",
    "✓ Déjà possédé": "✓ Already owned", "EP, live, compilations": "EPs, live, compilations",
    "Coche « EP, live, compilations ».": "Tick “EPs, live, compilations”.",
    "Cherche un artiste pour voir sa discographie.": "Search for an artist to see their discography.",
    "Cherche un artiste et demande un album.": "Search for an artist and request an album.",
    "Ta liste est vide.": "Your list is empty.", "Tape au moins 2 lettres": "Type at least 2 letters",
    "Retirer de la liste": "Remove from list", "Retiré": "Removed", "Annuler": "Cancel",
    "Aucun fichier n'est supprimé.": "No file is deleted.", "Demander": "Request", "Déjà demandé": "Already requested", "Demande impossible": "Request failed",
    "Demande refusée": "Request refused", "Fait": "Done", "Réessayer": "Try again",
    # films
    "Top 10 des propositions": "Top 10 suggestions", "les mieux notées": "highest rated", "Tout demander": "Request all",
    "Tout demander ›": "Request all ›", "🔄 Recharger": "🔄 Refresh", "Recharger": "Refresh", "Recalcul en cours…": "Recalculating…",
    "En file d'attente": "In queue", "Recherche lancée": "Search started", "En téléchargement": "Downloading",
    "Arrivés dans la bibliothèque": "Arrived in the library", "Dans la bibliothèque": "In the library",
    "Aucun film demandé pour l'instant.": "No movies requested yet.", "+ Demander": "+ Request", "Fiche IMDb": "IMDb page",
    "Film mis en file d'attente": "Movie queued", "Recalcul demandé": "Recalculation requested",
    "Plus aucune proposition : tout a été demandé. Utilise « Recharger » pour en obtenir de nouvelles.":
        "No suggestions left: everything has been requested. Use “Refresh” to get new ones.",
    "Les films demandés partent quelques-uns à la fois, quand le serveur a de la place.":
        "Requested movies are sent a few at a time, when the server has room.",
    "Tes grands acteurs": "Your favourite actors", "Réalisateurs que tu aimes": "Directors you like", "Grands classiques": "Great classics",
    "Sorties récentes bien notées": "Well-rated recent releases", "Sagas à compléter": "Sagas to complete",
    "Dans la lignée de tes films": "In the spirit of your movies",
    "Comédie": "Comedy", "Drame": "Drama", "Policier": "Crime", "Science-fiction": "Science Fiction", "Fantastique": "Fantasy",
    "Horreur": "Horror", "Histoire": "History", "Guerre": "War", "Famille": "Family", "Mystère": "Mystery", "Musique": "Music",
    "Documentaire": "Documentary", "Téléfilm": "TV Movie", "Aventure": "Adventure",
    # séries
    "Top 10 pour toi": "Top 10 for you", "+ Demander à Sonarr": "+ Request in Sonarr", "Fiche TMDB": "TMDB page",
    "Série ajoutée à Sonarr": "Show added to Sonarr", "Aucune série demandée pour l'instant.": "No shows requested yet.",
    "Plus aucune proposition. Utilise « Recharger » pour en obtenir de nouvelles.": "No suggestions left. Use “Refresh” to get new ones.",
    "Remplacer les propositions par de nouvelles séries ? Celles affichées seront écartées pendant 6 mois (les séries déjà demandées restent).":
        "Replace the suggestions with new shows? The ones shown will be set aside for 6 months (shows already requested stay).",
    "Remplacer toutes les propositions par de nouvelles ?\nLes films affichés seront écartés pendant 6 mois (les films déjà demandés restent).":
        "Replace all suggestions with new ones?\nThe movies shown will be set aside for 6 months (movies already requested stay).",
    # réglages
    "Serveur multimédia": "Media server", "Découverte lit ce que tu écoutes pour te proposer des albums.": "Découverte reads what you listen to in order to suggest albums.",
    "Jellyfin / Emby": "Jellyfin / Emby", "Adresse de Plex": "Plex address", "Jeton Plex": "Plex token",
    "Le « X-Plex-Token » du compte propriétaire du serveur. Clé déjà enregistrée : laisse le champ vide pour la garder.":
        "The “X-Plex-Token” of the server owner's account. Key already saved: leave the field empty to keep it.",
    "Adresse de Jellyfin": "Jellyfin address", "Clé API": "API key", "Tableau de bord → Clés API → « + »": "Dashboard → API Keys → “+”",
    "Écoutes prises en compte": "Listening counted",
    "Jellyfin ne garde que la dernière date d'écoute de chaque morceau : le classement est approximatif.":
        "Jellyfin only keeps the last play date of each track: the ranking is approximate.",
    "Tous les utilisateurs": "All users", "Télécharge les albums que tu demandes.": "Downloads the albums you request.",
    "Adresse de Lidarr": "Lidarr address", "Profil de qualité": "Quality profile",
    "Profil de métadonnées des albums": "Metadata profile for albums", "Choisis celui qui ne garde que les albums studio": "Pick the one that keeps only studio albums",
    "Profil de métadonnées « tout »": "“Everything” metadata profile",
    "Pour les EP, live et compilations demandés dans la liste de souhaits": "For EPs, live albums and compilations requested from the wishlist",
    "Comme le profil des albums": "Same as the album profile", "Dossier de la musique": "Music folder",
    "Qualité de la musique": "Music quality", "Sans perte uniquement (FLAC, ALAC)": "Lossless only (FLAC, ALAC)",
    "Ne propose que les albums trouvés en sans perte chez tes indexeurs (vérifié avec Prowlarr).":
        "Only suggests albums found in lossless quality on your indexers (checked with Prowlarr).",
    "Toutes qualités": "Any quality", "Aucune vérification : Lidarr choisit la version selon son profil de qualité.":
        "No check: Lidarr picks the release according to its quality profile.",
    "Vérifie qu'un album existe dans la qualité voulue, et lance une recherche de secours quand Lidarr ne trouve rien.":
        "Checks that an album exists in the wanted quality, and runs a fallback search when Lidarr finds nothing.",
    "Adresse de Prowlarr": "Prowlarr address", "Indexeurs": "Indexers", "Normal": "Normal", "Préféré": "Preferred", "Ignoré": "Ignored",
    "« Préféré » : essayé en premier · « Ignoré » : jamais utilisé par la recherche de secours":
        "“Preferred”: tried first · “Ignored”: never used by the fallback search",
    "Teste la connexion à Prowlarr pour voir la liste de tes indexeurs.": "Test the Prowlarr connection to see your indexers.",
    "La base de données musicale MusicBrainz demande un moyen de contact à chaque programme qui l'interroge.":
        "The MusicBrainz music database asks every program that queries it for a way to contact its user.",
    "Ton adresse e-mail (ou l'adresse d'une page web)": "Your e-mail address (or a web page address)",
    "Envoyée uniquement à MusicBrainz, dans chaque requête": "Only sent to MusicBrainz, with each request",
    "Fait apparaître l'onglet Films (avec la clé TMDB) : des propositions pour faire grandir ta bibliothèque, recalculées chaque lundi, envoyées à Radarr quelques-unes à la fois.":
        "Shows the Movies tab (with the TMDB key): suggestions to grow your library, recalculated every Monday, sent to Radarr a few at a time.",
    "pour les films et les séries": "for movies and TV shows",
    "La base de films et de séries TMDB fournit les fiches, les affiches et les recommandations des onglets Films et Séries.":
        "The TMDB movie and TV database provides the details, posters and recommendations of the Movies and TV shows tabs.",
    "Adresse de Radarr": "Radarr address", "Profil de qualité des films": "Movie quality profile", "Dossier des films": "Movie folder",
    "Dossier des films d'animation": "Animated movie folder", "Le même dossier": "Same folder",
    "Objectif (nombre de films)": "Goal (number of movies)", "Les propositions visent ce nombre de films dans la bibliothèque": "Suggestions aim for this many movies in the library",
    "Bibliothèques comptées pour l'objectif": "Libraries counted for the goal", "Aucune cochée = toutes les bibliothèques de films": "None ticked = all movie libraries",
    "Teste la connexion au serveur multimédia (tout en haut) pour voir tes bibliothèques de films.": "Test the media server connection (at the top) to see your movie libraries.",
    "File d'attente des téléchargements": "Download queue", "Téléchargements de films en même temps (maximum)": "Movies downloading at the same time (maximum)",
    "Recherches lancées par quart d'heure (maximum)": "Searches started per quarter hour (maximum)",
    "Dossier dont surveiller l'espace libre (facultatif)": "Folder whose free space is watched (optional)",
    "Chemin DANS le conteneur, par ex. /telechargements (à monter dans Docker)": "Path INSIDE the container, e.g. /downloads (mount it in Docker)",
    "Espace libre minimum (Go)": "Minimum free space (GB)", "Dossier qui doit répondre (facultatif)": "Folder that must respond (optional)",
    "Chemin DANS le conteneur, par ex. un dossier du NAS : en pause s'il ne répond pas": "Path INSIDE the container, e.g. a NAS folder: paused if it does not respond",
    "Tes listes personnelles (franchises suivies, rubriques à thème, films exclus…) : fichier films/listes.json dans le dossier de données, créé au premier calcul.":
        "Your personal lists (followed franchises, themed sections, excluded movies…): file films/listes.json in the data folder, created on the first calculation.",
    "Fait apparaître l'onglet Séries (avec la clé TMDB) : des séries proches de celles que tu regardes, ajoutées à Sonarr en un geste.":
        "Shows the TV shows tab (with the TMDB key): shows similar to the ones you watch, added to Sonarr in one tap.",
    "Clé TMDB": "TMDB key",
    "Gratuite : crée un compte sur themoviedb.org → Paramètres → API. La « clé d'API » ou le « jeton d'accès en lecture » conviennent.":
        "Free: create an account on themoviedb.org → Settings → API. The “API key” or the “read access token” both work.",
    "Tester la clé": "Test the key", "Adresse de Sonarr": "Sonarr address", "Profil de qualité des séries": "TV show quality profile",
    "Dossier des séries": "TV show folder", "À télécharger pour une nouvelle série": "What to download for a new show",
    "La première saison": "The first season", "Toutes les saisons": "All seasons", "Seulement le premier épisode": "Only the first episode",
    "Seulement les nouveaux épisodes": "Only new episodes", "« La première saison » permet d'essayer sans remplir le disque.": "“The first season” lets you try a show without filling the disk.",
    "Nombre de propositions": "Number of suggestions",
    "Reçois un message quand quelque chose arrive.": "Get a message when something arrives.",
    "ntfy : adresse du sujet": "ntfy: topic address", "Ex. https://ntfy.sh/mon-sujet-secret (ou ton propre serveur ntfy)": "E.g. https://ntfy.sh/my-secret-topic (or your own ntfy server)",
    "ntfy : jeton d'accès": "ntfy: access token", "Seulement si ton serveur ntfy est protégé": "Only if your ntfy server is protected",
    "Discord : adresse du webhook": "Discord: webhook address", "Salon → Modifier → Intégrations → Webhooks": "Channel → Edit → Integrations → Webhooks",
    "Telegram : jeton du bot": "Telegram: bot token", "Donné par @BotFather": "Given by @BotFather",
    "Telegram : identifiant de la conversation": "Telegram: chat ID", "Ex. 123456789": "E.g. 123456789", "Me prévenir quand": "Notify me when",
    "un album demandé est disponible": "a requested album is available", "un album est introuvable": "an album cannot be found",
    "un film proposé est arrivé": "a suggested movie has arrived", "une série demandée a ses premiers épisodes": "a requested show has its first episodes",
    "Envoyer un test": "Send a test", "Envoi…": "Sending…", "✕ Envoi impossible": "✕ Sending failed",
    "Le test utilise les réglages enregistrés : appuie d'abord sur « Enregistrer ».": "The test uses the saved settings: tap “Save” first.",
    "Aucun canal enregistré": "No channel saved",
    "Accès": "Access", "Protège Découverte si elle est visible ailleurs que chez toi.": "Protect Découverte if it can be reached from outside your home.",
    "Mot de passe": "Password", "Se déconnecter": "Log out", "Connexion par un proxy (facultatif)": "Login through a proxy (optional)",
    "Nom de l'en-tête envoyé par Authelia, Authentik… (ex. Remote-User). À n'utiliser que si Découverte n'est joignable QUE par ce proxy.":
        "Name of the header sent by Authelia, Authentik… (e.g. Remote-User). Only use this if Découverte can ONLY be reached through that proxy.",
    "Clé API pour tes scripts": "API key for your scripts", "Créer une clé": "Create a key", "Remplacer la clé": "Replace the key",
    "À envoyer dans l'en-tête X-Api-Key. Elle n'est affichée qu'une fois.": "Send it in the X-Api-Key header. It is shown only once.",
    "Remplacer la clé ? L'ancienne ne marchera plus.": "Replace the key? The old one will stop working.",
    "Supprimer le mot de passe": "Remove the password", "Avancé": "Advanced", "Langue": "Language",
    "Albums affichés chaque jour": "Albums shown each day", "Albums gardés en réserve": "Albums kept in reserve",
    "Heure du calcul de nuit (UTC)": "Time of the nightly calculation (UTC)", "De 0 à 23": "From 0 to 23",
    "30 derniers jours": "last 30 days", "3 derniers mois": "last 3 months", "6 derniers mois": "last 6 months", "12 derniers mois": "last 12 months",
    "Enregistrer": "Save", "Tester la connexion": "Test the connection", "Test en cours…": "Testing…",
    "Réglages enregistrés": "Settings saved", "✓ Réglages enregistrés": "✓ Settings saved",
    "✓ C'est prêt ! Le premier calcul des suggestions démarre (quelques minutes).": "✓ Ready! The first suggestion calculation is starting (a few minutes).",
    "✕ Connexion impossible": "✕ Connection failed", "✕ Enregistrement impossible": "✕ Saving failed",
    "— teste la connexion pour choisir —": "— test the connection to choose —", "•••••• enregistrée": "•••••• saved", "à saisir": "to fill in",
    "Bienvenue !": "Welcome!",
    "Pour commencer, remplis au moins ton serveur multimédia, Lidarr et le contact MusicBrainz, puis appuie sur « Enregistrer ». Le bouton « Tester la connexion » vérifie chaque service et remplit les menus.":
        "To start, fill in at least your media server, Lidarr and the MusicBrainz contact, then tap “Save”. The “Test the connection” button checks each service and fills the menus.",
    "Il manque :": "Missing:", "facultatif": "optional", "Pour la musique, il manque :": "For music, still missing:",
    "Musique pas encore réglée": "Music not set up yet",
    "Pour commencer, remplis ton serveur multimédia, puis au moins un service : Lidarr et le contact MusicBrainz (musique), Radarr (films) ou Sonarr (séries). Appuie ensuite sur « Enregistrer ». Le bouton « Tester la connexion » vérifie chaque service et remplit les menus.":
        "To start, fill in your media server, then at least one service: Lidarr and the MusicBrainz contact (music), Radarr (movies) or Sonarr (TV shows). Then tap “Save”. The “Test the connection” button checks each service and fills the menus.",
    "requête refusée : elle vient d'un autre site": "request refused: it comes from another site",
    # messages du serveur
    "Clé manquante.": "Key missing.", "Clé refusée": "Key refused", "Saisis la clé pour cette nouvelle adresse.": "Enter the key for this new address.",
    "Adresse invalide : elle doit commencer par http:// ou https://": "Invalid address: it must start with http:// or https://",
    "Plex répond": "Plex responds", "Onglet Films non configuré": "Movies tab not set up", "Onglet Séries non configuré": "TV shows tab not set up",
    "Recalcul demandé : nouvelles propositions dans quelques minutes": "Recalculation requested: new suggestions in a few minutes",
    "Radarr ne répond pas, réessaie dans une minute": "Radarr is not responding, try again in a minute",
    "Sonarr ne répond pas, réessaie dans une minute": "Sonarr is not responding, try again in a minute",
    "MusicBrainz ne répond pas, réessaie dans une minute": "MusicBrainz is not responding, try again in a minute",
    "MusicBrainz ne répond pas, réessayez": "MusicBrainz is not responding, try again",
    "Radarr n'a pas accepté la demande, réessaie dans une minute": "Radarr did not accept the request, try again in a minute",
    "Sonarr n'a pas accepté la demande, réessaie dans une minute": "Sonarr did not accept the request, try again in a minute",
    "Sonarr ne trouve pas cette série": "Sonarr cannot find this show", "déjà dans Sonarr": "already in Sonarr", "ajoutée à Sonarr": "added to Sonarr",
    "déjà demandé": "already requested", "en file d'attente": "queued", "vous avez déjà cet album": "you already have this album",
    "retiré de la liste": "removed from the list", "retiré, surveillance arrêtée": "removed, monitoring stopped",
    "album absent de la liste": "album not in the list", "film absent des propositions": "movie not in the suggestions",
    "série absente des propositions": "show not in the suggestions", "recherche trop courte": "search too short",
    "envoi à Lidarr en cours : réessayez dans une minute": "sending to Lidarr: try again in a minute",
    "album inconnu pour cet artiste": "unknown album for this artist", "album inconnu": "unknown album", "introuvable": "not found",
    "Premier calcul des propositions en cours (quelques minutes)…": "First suggestion calculation in progress (a few minutes)…",
    "Tape le titre d'un album.": "Type an album title.",
    "Tape le titre d'un morceau : je te montre les albums qui le contiennent.": "Type a track title: I'll show you the albums that contain it.",
    "Aucun album trouvé.": "No album found.", "Aucun album studio trouvé.": "No studio album found.",
    "Aucun album studio trouvé. Coche « EP, live, compilations ».": "No studio album found. Tick “EPs, live, compilations”.",
    "Essaie avec le nom de l'artiste en plus.": "Try adding the artist's name.",
    "Cet album est encore surveillé par Lidarr. Faut-il aussi arrêter sa surveillance ?": "Lidarr is still monitoring this album. Stop monitoring it too?",
    "L'album sera retiré de ta liste.": "The album will be removed from your list.", "Retirer et arrêter la surveillance": "Remove and stop monitoring",
    "Français": "Français",
    # messages du serveur (vérifiés par tests/test_traductions.py)
    "requête invalide": "invalid request", "surveillance arrêtée": "monitoring stopped",
    "mise à jour de la discographie dans Lidarr…": "updating the discography in Lidarr…",
    "artiste introuvable dans Lidarr": "artist not found in Lidarr",
    "album inconnu de Lidarr, même après mise à jour de l'artiste": "album unknown to Lidarr, even after refreshing the artist",
    "album inconnu de Lidarr et artiste occupé (autre demande en cours) : réessayez plus tard":
        "album unknown to Lidarr and artist busy (another request in progress): try again later",
    "l'album ne reste pas surveillé dans Lidarr": "the album does not stay monitored in Lidarr",
    "contrôle avant recherche échoué : d'autres albums se sont retrouvés surveillés (annulé)":
        "check before search failed: other albums ended up monitored (cancelled)",
    "téléchargement retiré (bloqué), aucune autre version": "download removed (blocked), no other release",
    "sagas à compléter": "collections to complete", "rubriques thématiques": "themed sections",
    "rubriques (acteurs, réalisateurs, classiques)": "sections (actors, directors, classics)", "titres et affiches": "titles and posters",
    "albums déjà possédés": "albums you already own", "notes MusicBrainz des albums": "MusicBrainz album ratings",
}

# morceaux de phrases (texte construit avec des nombres, des dates ou des noms) : [motif, remplacement]
EN_MOTIFS = [
    [r"^version prise = autre tome : (.+) \(laissée dans le client de téléchargement\)$", "release taken = another volume: $1 (left in the download client)"],
    [r"^d'autres albums de cet artiste sont surveillés \(par un autre outil \?\) : ", "other albums by this artist are monitored (by another tool?): "],
    [r"^(\d+) albums · écoutes des ", "$1 albums · listening from the "],
    [r"30 derniers jours", "last 30 days"], [r"(\d+) derniers mois", "last $1 months"], [r" · mis à jour le jamais", " · never updated"],
    [r"^(\d+) films sur (\d+)$", "$1 of $2 movies"], [r" · demandé le ", " · requested on "],
    [r"^Recherche du morceau « ", "Searching for the track “"], [r"^Recherche de l'album « ", "Searching for the album “"], [r" »…$", "”…"],
    [r"^Aucun album trouvé pour « (.+) »\.$", "No album found for “$1”."], [r"^♪ contient « (.+) »$", "♪ contains “$1”"],
    [r" · mis à jour le ", " · updated "],
    [r"^Propositions pour atteindre (\d+) films", "Suggestions to reach $1 movies"],
    [r"^/ (\d+) films dans ta bibliothèque", "/ $1 movies in your library"],
    [r"^(\d+) au départ$", "$1 at the start"], [r"^(\d+) arrivés$", "$1 arrived"], [r"^(\d+) demandés$", "$1 requested"],
    [r"^Encore (\d+) · (\d+) proposés · calcul du ", "$1 to go · $2 suggested · calculated on "],
    [r"Nouvelles propositions en préparation \(quelques minutes\)\. ", "New suggestions being prepared (a few minutes). "],
    [r"(\d+) en file d'attente : ils partent quelques-uns à la fois, quand le serveur a de la place\.", "$1 in the queue: they are sent a few at a time, when the server has room."],
    [r"^(\d+) films$", "$1 movies"], [r"^(\d+) film\(s\) mis en file d'attente", "$1 movie(s) queued"],
    [r"^D'après les (\d+) séries de ta bibliothèque · calcul du ", "Based on the $1 shows in your library · calculated on "],
    [r"^Parce que tu regardes ", "Because you watch "], [r"^Parce que tu écoutes ", "Because you listen to "],
    [r"^Une série demandée part dans Sonarr tout de suite \(première saison\)\.", "A requested show goes to Sonarr right away (first season)."],
    [r"^Une série demandée part dans Sonarr tout de suite \(toutes les saisons\)\.", "A requested show goes to Sonarr right away (all seasons)."],
    [r"^Une série demandée part dans Sonarr tout de suite \(premier épisode\)\.", "A requested show goes to Sonarr right away (first episode)."],
    [r"^Une série demandée part dans Sonarr tout de suite \(nouveaux épisodes\)\.", "A requested show goes to Sonarr right away (new episodes)."],
    [r"(\d+) saisons?\b", "$1 season(s)"], [r" · en cours$", " · ongoing"], [r"^en cours$", "ongoing"],
    [r"/10 · indice composite \((\d+) sources?\)", "/10 · composite score ($1 source(s))"],
    [r"^Enregistré\. Il manque encore : ", "Saved. Still missing: "], [r"^\(facultatif\)\. Il manque : ", "(optional). Missing: "],
    [r"contact MusicBrainz", "MusicBrainz contact"], [r"profils et dossier Lidarr", "Lidarr profiles and folder"],
    [r"^Les clés restent sur ton serveur : la page ne les réaffiche jamais\. Si Découverte est visible hors de chez toi, mets un mot de passe \(bloc « Accès »\) ou passe par un VPN\. Version ",
     "Keys stay on your server: the page never shows them again. If Découverte can be reached from outside your home, set a password (“Access” block) or use a VPN. Version "],
    [r"^Au moins 8 caractères\. Laisse vide pour ne rien changer", "At least 8 characters. Leave empty to change nothing"],
    [r"^Recherche de « ", "Searching for “"], [r"^Recherche impossible : ", "Search failed: "], [r"^Retirer « ", "Remove “"],
    [r" »$", "”"], [r" » \?", "”?"],
    [r"^n° (\S+) \(enregistré\)$", "no. $1 (saved)"],
    [r" répond · (\d+) indexeur\(s\) actif\(s\)", " responds · $1 active indexer(s)"], [r" répond$", " responds"],
    [r" répond · musique : ", " responds · music: "], [r" · aucune bibliothèque de musique trouvée", " · no music library found"],
    [r"^TMDB répond \((\d+) genres de séries\)", "TMDB responds ($1 TV genres)"],
    [r"^Pas de réponse à cette adresse \(", "No response at this address ("], [r"^TMDB ne répond pas \(", "TMDB is not responding ("],
    [r"^Le service répond avec l'erreur ", "The service answered with error "],
    [r"^Premier calcul des propositions en cours \(cela peut prendre une heure la première fois\) : ", "First suggestion calculation in progress (it can take an hour the first time): "],
    [r"^Aucune proposition pour l'instant", "No suggestions yet"], [r"\. Utilise « Recharger » ou attends le prochain calcul\.", ". Use “Refresh” or wait for the next calculation."],
    [r"\. Utilise « Recharger »\.", ". Use “Refresh”."], [r" \(erreur : ", " (error: "],
    [r"^Onglet Films non configuré \(Radarr, dans les réglages\)", "Movies tab not set up (Radarr, in the settings)"],
    # raisons des films (films.py)
    [r"^complète « (.+) » \(tu en as (\d+)\)$", "completes “$1” (you have $2)"],
    [r"^de (.+) \(tu as (\d+) de ses films, (\d+) vus\)$", "by $1 (you have $2 of their movies, $3 watched)"],
    [r"^avec (.+) \(tu as (\d+) de ses films\)$", "with $1 (you have $2 of their movies)"],
    [r"^classique : ", "classic: "], [r"^sorti en (\d+) : ", "released in $1: "],
    [r"proche de « ([^»]+) »", "similar to “$1”"], [r"lié à ", "related to "],
    [r"^Pas intéressée?$", "Not interested"],
    # messages du serveur construits avec des valeurs (vérifiés par tests/test_traductions.py)
    [r"^toujours (\d+)/(\d+) pistes : ", "still $1/$2 tracks: "], [r"aucune version lossless trouvée sur les indexeurs$", "no lossless release found on the indexers"],
    [r"^classement des candidats \((\d+)/(\d+)\)$", "ranking candidates ($1/$2)"],
    [r"^fiches des films possédés \((\d+)/(\d+)\)$", "details of owned movies ($1/$2)"],
    [r"^albums déjà possédés \((\d+)/(\d+) artistes\)$", "albums you already own ($1/$2 artists)"],
    [r"^nouveautés de (.+) \((\d+)/(\d+)\) — (\d+) trouvées$", "new releases by $1 ($2/$3) — $4 found"],
    [r"^albums de (.+) \((\d+)/(\d+)\) — (\d+) trouvés$", "albums by $1 ($2/$3) — $4 found"],
    [r"^réglages incomplets : ", "incomplete settings: "],
    [r"^aucune écoute trouvée dans (.+) sur la période$", "no listening found in $1 for this period"],
    [r"^TMDB répond avec l'erreur (\d+)$", "TMDB answered with error $1"],
    [r" répond · ", " responds · "],
    [r"^(\d+)er?$", "#$1"],                                                  # rang dans la file d'attente des films
]

LANGUES = {"en": {"exact": EN_EXACT, "motifs": EN_MOTIFS}}


def script(langue, condition="true"):
    """Code ajouté à la page : remplace chaque texte français par sa traduction (et suit les textes ajoutés ensuite).
    condition : expression JavaScript, vraie si la traduction doit s'appliquer (ex. selon la langue du navigateur)."""
    d = LANGUES[langue]
    return ("<script>window.tr=s=>s;window.LANGUE='fr';if(" + condition + "){window.LANGUE='" + langue + "';(()=>{const EX=" + json.dumps(d["exact"], ensure_ascii=False).replace("</", "<\\/")
            + ",MO=" + json.dumps(d["motifs"], ensure_ascii=False).replace("</", "<\\/") + r""".map(([m,r])=>[new RegExp(m,"g"),r]);
document.documentElement.lang='""" + langue + r"""';
function tr(s){if(!s)return s;const t=s.trim();if(!t)return s;let o=EX[t];
 if(o===undefined){o=t;for(const [m,r] of MO){m.lastIndex=0;if(m.test(o)){m.lastIndex=0;o=o.replace(m,r)}}}
 if(o===t)return s;const a=s.match(/^\s*/)[0],b=s.match(/\s*$/)[0];return a+o+b}
window.tr=tr;
const ATTR=["placeholder","title","aria-label"];
function noeud(n){if(n.nodeType===3){const v=tr(n.nodeValue);if(v!==n.nodeValue)n.nodeValue=v;return}
 if(n.nodeType!==1||n.tagName==="SCRIPT"||n.tagName==="STYLE")return;
 for(const a of ATTR)if(n.hasAttribute(a)){const v=tr(n.getAttribute(a));if(v!==n.getAttribute(a))n.setAttribute(a,v)}
 for(const c of n.childNodes)noeud(c)}
new MutationObserver(ms=>{for(const m of ms){if(m.type==="characterData")noeud(m.target);else if(m.type==="attributes"){const v=tr(m.target.getAttribute(m.attributeName));if(v!==m.target.getAttribute(m.attributeName))m.target.setAttribute(m.attributeName,v)}else for(const n of m.addedNodes)noeud(n)}})
 .observe(document.documentElement,{subtree:true,childList:true,characterData:true,attributes:true,attributeFilter:ATTR});
const c0=window.confirm;window.confirm=m=>c0(tr(m));const a0=window.alert;window.alert=m=>a0(tr(m));
document.addEventListener("DOMContentLoaded",()=>{noeud(document.body);document.title=tr(document.title)});})()}</script>""")
