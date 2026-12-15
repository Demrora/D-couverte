"""Tâches de fond : boucle des calculs et du suivi."""
import os, threading, time

import films, notes_albums, series      # modules voisins (même dossier)
import config as C
from config import DATA, FILMS_FICHIER, NOTES_FICHIER, SERIES_FICHIER
from base import log, purger_cache
from reglages import films_actifs, manquants, series_actives
from musique import calculer
from demandes import suivre
from video import notifier_films_arrives, notifier_series_arrivees


# ------------------------------------------------------------------ tâches de fond
def en_fond(f, *a):
    threading.Thread(target=f, args=a, daemon=True).start()


def maj_notes():
    try:
        notes_albums.mettre_a_jour(DATA, C.UA)
    except Exception as e:
        log("notes des albums", e)


def boucle():
    """Toutes les minutes : suivi des albums demandés. Chaque nuit : suggestions. Toutes les 15 min : file d'attente des
    films. Chaque lundi : propositions de films. Chaque mardi : séries. Chaque dimanche : notes des albums, ménage du cache.
    Chaque partie ne dépend que de ses propres réglages : films et séries marchent sans la musique, et inversement."""
    dernier_jour, dernier_films, dernier_notes, derniere_file, dernier_series, derniere_serie_notif = None, None, None, 0, None, 0
    dernier_menage = None
    while True:
        musique = not manquants()             # musique pas encore réglée : seuls films et séries tournent
        t = time.gmtime()
        if musique:
            try:
                suivre()
            except Exception as e:
                log("suivi", e)
            if t.tm_hour == C.HEURE_RECALCUL_UTC and dernier_jour != t.tm_yday:
                dernier_jour = t.tm_yday
                calculer()
        if films_actifs():
            if time.time() - derniere_file > 15 * 60:
                derniere_file = time.time()
                try:
                    films.distribuer()
                    notifier_films_arrives()
                except Exception as e:
                    log("films : file d'attente", e)
            premier = not os.path.exists(FILMS_FICHIER) and dernier_films is None
            if premier or (t.tm_wday == 0 and t.tm_hour == (C.HEURE_RECALCUL_UTC + 1) % 24 and dernier_films != t.tm_yday):
                dernier_films = t.tm_yday
                en_fond(films.recalculer)
        if series_actives():
            if time.time() - derniere_serie_notif > 15 * 60:
                derniere_serie_notif = time.time()
                try:
                    notifier_series_arrivees()
                except Exception as e:
                    log("séries : suivi", e)
            premier = not os.path.exists(SERIES_FICHIER) and dernier_series is None
            if premier or (t.tm_wday == 1 and t.tm_hour == (C.HEURE_RECALCUL_UTC + 1) % 24 and dernier_series != t.tm_yday):
                dernier_series = t.tm_yday
                en_fond(series.recalculer)
        if musique and ((not os.path.exists(NOTES_FICHIER) and dernier_notes is None)
                        or (t.tm_wday == 6 and t.tm_hour == (C.HEURE_RECALCUL_UTC + 2) % 24 and dernier_notes != t.tm_yday)):
            dernier_notes = t.tm_yday
            en_fond(maj_notes)
        if t.tm_wday == 6 and t.tm_hour == (C.HEURE_RECALCUL_UTC + 3) % 24 and dernier_menage != t.tm_yday:
            dernier_menage = t.tm_yday           # chaque dimanche : la base ne grossit pas sans fin
            try:
                purger_cache()
            except Exception as e:
                log("cache : ménage", e)
        time.sleep(60)
