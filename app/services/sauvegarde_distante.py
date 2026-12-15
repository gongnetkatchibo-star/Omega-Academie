"""Copie des sauvegardes hors du serveur (déc. 2026).

Les sauvegardes de la nuit sont écrites sur le serveur lui-même : si la
machine est perdue (panne du disque, compte d'hébergement fermé), elles
partent avec la base. Ce service les recopie dans un espace de stockage
Azure (« conteneur » d'un compte de stockage), par https.

Réglage : SAUVEGARDE_DISTANTE_URL dans le fichier .env - l'adresse du
conteneur suivie de sa signature d'accès partagé (SAS), avec les droits
Lecture, Écriture, Suppression et Liste. Cette adresse est un secret :
elle n'est jamais affichée ni écrite dans un journal."""

import os
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote, urlsplit
from xml.etree import ElementTree

import requests

MOTIF_BASE = re.compile(r"^base_\d{8}_\d{6}\.(dump|sqlite)$")
MOTIF_ECOLE = re.compile(r"^(ecole\d+_)sauvegarde_.*\.zip$")
DELAI = (10, 600)  # secondes : prise de contact, puis envoi d'un fichier


class EchecCopie(Exception):
    """Message lisible, sans l'adresse du stockage (elle contient la clé)."""


def controler_adresse(adresse):
    """Retourne (adresse du conteneur, signature) ou lève EchecCopie."""
    parties = urlsplit((adresse or "").strip())
    if parties.scheme != "https" or not parties.netloc or not parties.path.strip("/"):
        raise EchecCopie("SAUVEGARDE_DISTANTE_URL doit être l'adresse https d'un conteneur de stockage.")
    if "sig=" not in parties.query:
        raise EchecCopie("SAUVEGARDE_DISTANTE_URL doit se terminer par la signature d'accès (« ?sv=...&sig=... »).")
    return f"https://{parties.netloc}{parties.path.rstrip('/')}", parties.query


def serie(nom):
    """Série à laquelle appartient un fichier de sauvegarde : « base » ou
    le préfixe de l'école (« ecole3_ »). None pour tout autre fichier."""
    if MOTIF_BASE.match(nom):
        return "base"
    trouve = MOTIF_ECOLE.match(nom)
    return trouve.group(1) if trouve else None


def _appel(methode, adresse, action, attendus, **options):
    try:
        reponse = requests.request(methode, adresse, timeout=DELAI, **options)
    except requests.RequestException as erreur:
        # Le texte de l'erreur peut reprendre l'adresse : on ne garde que son type.
        raise EchecCopie(f"{action} : stockage injoignable ({type(erreur).__name__}).") from None
    if reponse.status_code not in attendus:
        raise EchecCopie(f"{action} : le stockage a répondu {reponse.status_code}.")
    return reponse


def lister(conteneur, signature):
    """{nom: date de dépôt} des fichiers déjà dans le stockage."""
    fichiers, suite = {}, ""
    while True:
        adresse = f"{conteneur}?restype=container&comp=list&{signature}"
        if suite:
            adresse += f"&marker={quote(suite)}"
        racine = ElementTree.fromstring(_appel("GET", adresse, "Liste des copies", (200,)).content)
        for blob in racine.iter("Blob"):
            depot = blob.findtext("Properties/Last-Modified")
            try:
                quand = parsedate_to_datetime(depot) if depot else datetime.min
            except (TypeError, ValueError):
                quand = datetime.min
            fichiers[blob.findtext("Name")] = quand.replace(tzinfo=None)
        suite = (racine.findtext("NextMarker") or "").strip()
        if not suite:
            return fichiers


def envoyer(conteneur, signature, chemin):
    nom = os.path.basename(chemin)
    with open(chemin, "rb") as fichier:
        _appel(
            "PUT", f"{conteneur}/{quote(nom)}?{signature}", f"Envoi de {nom}", (201,),
            data=fichier,
            headers={"x-ms-blob-type": "BlockBlob", "Content-Length": str(os.path.getsize(chemin))},
        )


def supprimer(conteneur, signature, nom):
    _appel("DELETE", f"{conteneur}/{quote(nom)}?{signature}", f"Suppression de {nom}", (202, 404))


def a_supprimer(fichiers, garder):
    """Noms des copies en trop : on garde les `garder` plus récentes de
    chaque série (la base, puis chaque école)."""
    if garder <= 0:
        return []
    series = {}
    for nom, quand in fichiers.items():
        if serie(nom):
            series.setdefault(serie(nom), []).append((quand, nom))
    en_trop = []
    for copies in series.values():
        en_trop += [nom for _, nom in sorted(copies)[:-garder]]
    return sorted(en_trop)


def copier(dossier, adresse, garder=30, journal=print):
    """Envoie dans le stockage les sauvegardes du dossier qui n'y sont pas
    encore, puis retire les plus anciennes copies. Retourne
    (envoyées, supprimées). Lève EchecCopie au premier problème."""
    conteneur, signature = controler_adresse(adresse)
    presents = lister(conteneur, signature)
    locaux = sorted(n for n in os.listdir(dossier) if serie(n) and n not in presents)
    for nom in locaux:
        envoyer(conteneur, signature, os.path.join(dossier, nom))
        presents[nom] = datetime.now(timezone.utc).replace(tzinfo=None)
        journal(f"✓ {nom} copié hors du serveur")
    en_trop = a_supprimer(presents, garder)
    for nom in en_trop:
        supprimer(conteneur, signature, nom)
    return len(locaux), len(en_trop)
