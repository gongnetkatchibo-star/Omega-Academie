"""Page d'accueil d'une école (déc. 2026) : liens vers ses réseaux et
position de sa ville sur le globe."""

import unicodedata
from urllib.parse import urlparse

# Villes du Tchad : (latitude, longitude). Une ville absente place le
# repère au centre du Tchad.
VILLES = {
    "ndjamena": (12.11, 15.04), "moundou": (8.57, 16.08), "sarh": (9.14, 18.39), "abeche": (13.83, 20.83),
    "pala": (9.36, 14.90), "doba": (8.65, 16.85), "kelo": (9.31, 15.81), "bongor": (10.28, 15.37),
    "koumra": (8.91, 17.55), "mongo": (12.18, 18.69), "ati": (13.22, 18.34), "am timan": (10.99, 20.28),
    "fianga": (9.91, 15.14), "lai": (9.40, 16.30), "lere": (9.66, 14.23), "massakory": (13.00, 15.73),
    "mao": (14.12, 15.31), "biltine": (14.53, 20.92), "goz beida": (12.22, 21.41), "faya": (17.93, 19.11),
    "faya largeau": (17.93, 19.11), "bol": (13.46, 14.71), "moussoro": (13.64, 16.49), "massaguet": (12.48, 15.43),
    "gounou gaya": (9.63, 15.51), "bousso": (10.48, 16.71), "kyabe": (9.45, 18.94), "bebedjia": (8.68, 16.57),
    "benoye": (8.99, 16.31), "mandelia": (11.69, 15.08), "dourbali": (11.81, 15.86), "oum hadjer": (13.30, 19.69),
    "yaounde": (3.87, 11.52), "douala": (4.05, 9.70), "garoua": (9.30, 13.40), "maroua": (10.59, 14.32),
}
CENTRE_TCHAD = (15.4, 18.7)


def _cle(texte):
    sans = unicodedata.normalize("NFKD", texte or "")
    sans = "".join(c for c in sans if not unicodedata.combining(c)).lower()
    for signe in "'’-_.,":
        sans = sans.replace(signe, " " if signe in "-_" else "")
    return " ".join(sans.split())


def position(ecole):
    """(latitude, longitude, étiquette) du repère de l'école sur le globe."""
    lat, lon = VILLES.get(_cle(ecole.ville), CENTRE_TCHAD)
    morceaux = [m for m in (ecole.ville, ecole.sigle) if m]
    return lat, lon, " · ".join(morceaux) or ecole.nom


DOMAINES = {"lien_facebook": ("facebook.com", "fb.com", "fb.me"), "lien_linkedin": ("linkedin.com",)}


def verifier_lien(champ, saisie):
    """(adresse à enregistrer, erreur). Vide : accepté. Seules les adresses
    https:// sont gardées ; Facebook et LinkedIn doivent mener à leur site."""
    saisie = (saisie or "").strip()
    if not saisie:
        return "", None
    if "://" not in saisie:
        saisie = "https://" + saisie
    adresse = urlparse(saisie)
    hote = (adresse.hostname or "").lower()
    if adresse.scheme != "https" or not hote or "." not in hote or len(saisie) > 255 or any(c in saisie for c in " <>\"'"):
        return "", "adresse non valide (elle doit commencer par https://)"
    attendus = DOMAINES.get(champ)
    if attendus and not any(hote == d or hote.endswith("." + d) for d in attendus):
        return "", f"l'adresse doit être sur {attendus[0]}"
    return saisie, None


def liens(ecole):
    """[(clé, libellé, adresse)] des réseaux renseignés, dans l'ordre d'affichage."""
    sortie = []
    if ecole.lien_facebook:
        sortie.append(("facebook", "Facebook", ecole.lien_facebook))
    if ecole.whatsapp:
        sortie.append(("whatsapp", "WhatsApp", "https://wa.me/" + ecole.whatsapp.lstrip("+")))
    if ecole.lien_linkedin:
        sortie.append(("linkedin", "LinkedIn", ecole.lien_linkedin))
    if ecole.site_web:
        sortie.append(("site", "Site web", ecole.site_web))
    return sortie
