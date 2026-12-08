"""Correction des matricules d'une classe (déc. 2026).

Après un changement de préfixe en cours d'année, une classe se retrouve
avec deux séries de matricules (ancien préfixe, puis nouveau préfixe
reparti de 001). Ce service propose une remise en ordre — préfixe de
l'école, élèves par ordre alphabétique, numéros 001, 002, 003… — et
l'applique en une seule fois. Chaque matricule proposé reste modifiable
avant l'enregistrement, pour coller aux registres papier de l'école.

L'attribution d'un matricule à l'inscription reste dans
`Eleve.generer_matricule` (numéro suivant le plus grand de la classe)."""

import re
import unicodedata

from sqlalchemy import select

from app.extensions import db
from app.models.classe import Classe
from app.models.eleve import Eleve

LONGUEUR_MAX = Eleve.matricule.type.length
FORME = re.compile(r"^[A-Z0-9]+(-[A-Z0-9]+)*$")


def cle_alphabetique(nom):
    """Clé de tri sans majuscules ni accents (« Éric » avec les « E »)."""
    sans_accents = unicodedata.normalize("NFKD", nom or "")
    return "".join(c for c in sans_accents if not unicodedata.combining(c)).casefold().strip()


def prefixe_de_l_ecole():
    from flask import current_app
    from app.services.tenant import ecole_courante

    ecole = ecole_courante()
    return (ecole.prefixe_matricule if ecole else None) or current_app.config.get("MATRICULE_PREFIXE", "OA26")


def debut_de_la_classe(classe):
    return f"{prefixe_de_l_ecole()}-{classe.nom.upper()}-"


def eleves_par_ordre_alphabetique(classe):
    """Élèves inscrits dans la classe par ordre alphabétique ; ceux qui
    ont quitté l'école viennent ensuite, pour garder les premiers numéros
    aux élèves présents."""
    eleves = Eleve.query.filter_by(classe_id=classe.id).all()
    return sorted(eleves, key=lambda e: (not e.actif, cle_alphabetique(e.nom_complet), e.id))


def proposition(classe):
    """[(élève, matricule proposé)] : préfixe de l'école et numéros dans
    l'ordre alphabétique."""
    debut = debut_de_la_classe(classe)
    return [(eleve, f"{debut}{rang:03d}") for rang, eleve in enumerate(eleves_par_ordre_alphabetique(classe), start=1)]


def a_corriger(classe):
    """Nombre d'élèves dont le matricule diffère de la proposition."""
    return sum(1 for eleve, propose in proposition(classe) if eleve.matricule != propose)


def normaliser(saisie):
    return (saisie or "").strip().upper()


def controler(classe, nouveaux):
    """Erreurs ([texte, …]) d'un lot {eleve_id: matricule} pour la classe."""
    eleves = {e.id: e for e in Eleve.query.filter_by(classe_id=classe.id).all()}
    erreurs, vus = [], {}
    for eleve_id, matricule in nouveaux.items():
        eleve = eleves.get(eleve_id)
        if eleve is None:
            erreurs.append("Un élève de la liste n'appartient pas à cette classe.")
            continue
        if not matricule:
            erreurs.append(f"{eleve.nom_complet} : le matricule est vide.")
        elif len(matricule) > LONGUEUR_MAX:
            erreurs.append(f"{eleve.nom_complet} : matricule trop long ({LONGUEUR_MAX} caractères au plus).")
        elif not FORME.match(matricule):
            erreurs.append(f"{eleve.nom_complet} : le matricule {matricule} ne doit contenir que des lettres, des chiffres et des tirets.")
        elif matricule in vus:
            erreurs.append(f"Le matricule {matricule} est donné à la fois à {vus[matricule]} et à {eleve.nom_complet}.")
        else:
            vus[matricule] = eleve.nom_complet
    if erreurs:
        return erreurs

    # Le matricule est unique sur toute la plateforme : on regarde aussi
    # les autres classes et les autres écoles.
    pris = db.session.execute(
        select(Eleve.matricule, Eleve.nom_complet, Eleve.ecole_id)
        .where(Eleve.matricule.in_(list(vus)), Eleve.id.notin_(list(nouveaux)))
        .execution_options(tous_etablissements=True)
    ).all()
    for matricule, nom, ecole_id in pris:
        titulaire = nom if ecole_id == classe.ecole_id else "un élève d'un autre établissement"
        erreurs.append(f"Le matricule {matricule} est déjà porté par {titulaire}.")
    return erreurs


def _suivre_le_compte(eleve, ancien, nouveau):
    """Le compte de l'élève a un email technique tiré de son matricule
    (auth/routes.py) : il suit le nouveau matricule quand c'est possible.
    L'élève se connecte de toute façon avec son matricule."""
    from app.models.user import User

    compte = eleve.compte
    if compte is None or compte.email != f"{ancien.lower()}@eleves.local":
        return
    email = f"{nouveau.lower()}@eleves.local"
    libre = db.session.execute(
        select(User.id).where(User.email == email).execution_options(tous_etablissements=True)
    ).first() is None
    if libre:
        compte.email = email


def appliquer(classe, nouveaux):
    """Enregistre {eleve_id: matricule} pour la classe. Retourne
    (nombre de matricules changés, erreurs). Rien n'est modifié s'il y a
    une erreur."""
    nouveaux = {eleve_id: normaliser(m) for eleve_id, m in nouveaux.items()}
    # Même verrou qu'à l'inscription : aucun matricule de la classe n'est
    # attribué pendant la correction.
    db.session.execute(select(Classe.id).where(Classe.id == classe.id).with_for_update())
    erreurs = controler(classe, nouveaux)
    if erreurs:
        return 0, erreurs

    eleves = {e.id: e for e in Eleve.query.filter_by(classe_id=classe.id).all()}
    changes = [(eleves[i], eleves[i].matricule, m) for i, m in nouveaux.items() if eleves[i].matricule != m]
    # Deux temps : deux élèves peuvent échanger leurs matricules, et la
    # base refuse qu'un matricule soit porté deux fois, même un instant.
    for eleve, _, _ in changes:
        eleve.matricule = f"~{eleve.id}"
    db.session.flush()
    for eleve, ancien, nouveau in changes:
        eleve.matricule = nouveau
        _suivre_le_compte(eleve, ancien, nouveau)
    db.session.flush()
    return len(changes), []


def changer(eleve, saisie):
    """Donne un autre matricule à un élève (dossier de l'élève). Retourne
    l'erreur à afficher, ou None. Sans effet si le matricule est le même."""
    nouveau = normaliser(saisie)
    if nouveau == eleve.matricule:
        return None
    _, erreurs = appliquer(eleve.classe, {eleve.id: nouveau})
    return erreurs[0] if erreurs else None
