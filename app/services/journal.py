"""Journalisation centralisée des actions sensibles (sept. 2026).

Utilisation : appeler journaliser(...) juste avant le commit qui
effectue l'action — la ligne de journal fait partie de la même
transaction, donc elle ne peut jamais exister sans que l'action ait
réellement eu lieu, ni l'inverse.

Les événements de sécurité (connexion réussie ou ratée, accès refusé)
passent par journaliser_securite(...), qui enregistre tout de suite :
ils doivent rester même quand la page se termine par une erreur."""

from datetime import timedelta

from flask import current_app, has_request_context, request
from flask_login import current_user
from sqlalchemy import func, select

from app.extensions import db
from app.models.journal import JournalAction
from app.services.temps import maintenant

TOUS = {"tous_etablissements": True}

# Au-delà de ce nombre de connexions ratées depuis une même adresse en
# dix minutes, une alerte part dans les journaux du serveur (et vers
# Sentry s'il est branché). Une seule alerte par adresse et par période.
SEUIL_ALERTE_ECHECS = 20
FENETRE_ALERTE_MINUTES = 10


def adresse_ip():
    if not has_request_context():
        return None
    return (request.remote_addr or "")[:45] or None


def journaliser(action, details=None, cible_type=None, cible_id=None):
    utilisateur_id = current_user.id if current_user.is_authenticated else None
    db.session.add(JournalAction(
        utilisateur_id=utilisateur_id, action=action, details=(details or None) and details[:300],
        cible_type=cible_type, cible_id=cible_id, adresse_ip=adresse_ip(),
    ))


def journaliser_securite(action, details=None, utilisateur=None, cible_type=None, cible_id=None):
    """Enregistre tout de suite un événement de sécurité. `utilisateur`
    est le compte visé quand personne n'est encore connecté (connexion
    ratée). Une panne du journal ne doit jamais empêcher la page de
    s'afficher : elle est seulement notée dans les journaux du serveur."""
    try:
        if utilisateur is None and current_user.is_authenticated:
            utilisateur = current_user
        db.session.add(JournalAction(
            ecole_id=getattr(utilisateur, "ecole_id", None),
            utilisateur_id=getattr(utilisateur, "id", None),
            action=action, details=(details or None) and details[:300],
            cible_type=cible_type, cible_id=cible_id, adresse_ip=adresse_ip(),
        ))
        db.session.commit()
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Journal de sécurité : ligne « %s » non enregistrée", action)


def surveiller_echecs_de_connexion():
    """À appeler après une connexion ratée : alerte quand une même adresse
    en accumule beaucoup en peu de temps (essai de mots de passe en série,
    y compris réparti sur plusieurs comptes)."""
    ip = adresse_ip()
    if not ip:
        return False
    try:
        depuis = maintenant() - timedelta(minutes=FENETRE_ALERTE_MINUTES)

        def compter(action):
            return db.session.execute(
                select(func.count()).select_from(JournalAction).where(
                    JournalAction.action == action, JournalAction.adresse_ip == ip,
                    JournalAction.date_action >= depuis,
                ).execution_options(**TOUS)
            ).scalar() or 0

        echecs = compter("connexion_echouee")
        if echecs < SEUIL_ALERTE_ECHECS or compter("alerte_echecs_connexion"):
            return False
    except Exception:
        db.session.rollback()
        return False
    current_app.logger.error(
        "ALERTE SÉCURITÉ : %d connexions ratées en %d minutes depuis %s", echecs, FENETRE_ALERTE_MINUTES, ip,
    )
    journaliser_securite(
        "alerte_echecs_connexion", f"{echecs} connexions ratées en {FENETRE_ALERTE_MINUTES} minutes depuis {ip}",
    )
    return True
