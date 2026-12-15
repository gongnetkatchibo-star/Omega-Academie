"""Double vérification par application (déc. 2026).

La personne installe sur son téléphone une application de codes (Google
Authenticator, Microsoft Authenticator, Aegis...), y enregistre son compte
en scannant un code QR, puis saisit à chaque connexion le code à 6
chiffres que l'application affiche. Le code change toutes les 30
secondes et se calcule sans réseau : il marche sans email et sans
connexion sur le téléphone (norme TOTP, RFC 6238).

Le secret partagé avec le téléphone est gardé chiffré dans la base (clé
tirée de SECRET_KEY) : une copie de la base ne suffit pas à fabriquer
des codes."""

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

from flask import current_app

PERIODE = 30  # secondes
CHIFFRES = 6
# Direction, comptabilité et comptes de la plateforme.
ROLES = [
    "developpeur", "super_administrateur", "fondateur", "administrateur_general",
    "directeur_primaire", "directeur_college", "comptable",
]


def proposee_a(user):
    return user.role in ROLES


def nouveau_secret():
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii")


def pas_courant():
    return int(time.time()) // PERIODE


def code_du_pas(secret, pas):
    cle = base64.b32decode(secret, casefold=True)
    empreinte = hmac.new(cle, struct.pack(">Q", pas), hashlib.sha1).digest()
    debut = empreinte[-1] & 0x0F
    nombre = struct.unpack(">I", empreinte[debut:debut + 4])[0] & 0x7FFFFFFF
    return f"{nombre % 10 ** CHIFFRES:0{CHIFFRES}d}"


def pas_reconnu(secret, saisie, dernier_pas=None):
    """Pas de temps auquel correspond le code saisi, ou None. Le code
    d'avant et celui d'après sont acceptés (horloge du téléphone un peu
    décalée) ; un code déjà utilisé ne l'est pas une seconde fois."""
    saisie = "".join(c for c in (saisie or "") if c.isdigit())
    if len(saisie) != CHIFFRES:
        return None
    maintenant = pas_courant()
    trouve = None
    for pas in (maintenant - 1, maintenant, maintenant + 1):
        # Toujours les trois comparaisons : le temps de réponse ne dit rien.
        if hmac.compare_digest(code_du_pas(secret, pas), saisie) and pas > (dernier_pas or 0):
            trouve = pas
    return trouve


def _coffre():
    from cryptography.fernet import Fernet

    cle = hashlib.sha256(b"toumai-totp:" + current_app.config["SECRET_KEY"].encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(cle))


def chiffrer(secret):
    return _coffre().encrypt(secret.encode("ascii")).decode("ascii")


def secret_de(user):
    """Secret en clair du compte, ou None (aucun, ou illisible parce que
    SECRET_KEY a changé : la personne repasse alors par le code par email)."""
    if not user.totp_secret:
        return None
    try:
        return _coffre().decrypt(user.totp_secret.encode("ascii")).decode("ascii")
    except Exception:
        return None


def active(user):
    return bool(user.totp_actif) and secret_de(user) is not None


def preparer(user):
    """Nouveau secret, pas encore actif : il le devient quand la personne
    a prouvé, par un premier code, que son téléphone est bien réglé."""
    secret = nouveau_secret()
    user.totp_secret, user.totp_actif, user.totp_dernier_pas = chiffrer(secret), False, None
    return secret


def verifier(user, saisie):
    """True si le code de l'application est juste (et jamais encore servi)."""
    secret = secret_de(user)
    if secret is None:
        return False
    pas = pas_reconnu(secret, saisie, user.totp_dernier_pas)
    if pas is None:
        return False
    user.totp_dernier_pas = pas
    return True


def retirer(user):
    user.totp_secret, user.totp_actif, user.totp_dernier_pas = None, False, None


def adresse_otpauth(user, secret, emetteur="Toumaï Edu School"):
    """Contenu du code QR, au format lu par les applications de codes."""
    etiquette = quote(f"{emetteur}:{user.email}")
    return f"otpauth://totp/{etiquette}?secret={secret}&issuer={quote(emetteur)}&digits={CHIFFRES}&period={PERIODE}"


def secret_lisible(secret):
    """Par groupes de 4, pour une saisie à la main."""
    return " ".join(secret[i:i + 4] for i in range(0, len(secret), 4))
