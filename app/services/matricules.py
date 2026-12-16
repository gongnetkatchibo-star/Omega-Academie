"""Correction des matricules d'une classe (déc. 2026).

Après un changement de préfixe en cours d'année, une classe se retrouve
avec deux séries de matricules (ancien préfixe, puis nouveau préfixe
reparti de 001). Ce service propose une remise en ordre : le préfixe de
l'école remplace l'ancien, chaque élève garde son numéro (le matricule
suit l'ordre d'inscription, jamais l'ordre alphabétique) ; seuls les
élèves sans numéro ou en doublon reçoivent le numéro suivant. Chaque matricule proposé reste modifiable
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
# Lettres (accents compris : « 6ÈME »), chiffres et tirets. L'ancienne
# règle n'acceptait que les lettres sans accent et refusait donc tous les
# matricules des classes 6ème et 5ème (incident du 15/12/2026).
FORME = re.compile(r"^[^\W_]+(?:-[^\W_]+)*$")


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


def eleves_par_ordre_d_inscription(classe):
    """Élèves de la classe dans l'ordre de leur inscription (date, puis
    identifiant) ; ceux qui ont quitté l'école viennent ensuite."""
    eleves = Eleve.query.filter_by(classe_id=classe.id).all()
    return sorted(eleves, key=lambda e: (not e.actif, e.date_inscription is None, e.date_inscription or 0, e.id))


# Ancien nom, gardé pour les appels existants : l'ordre alphabétique n'est
# plus utilisé, le matricule suit l'ordre d'inscription.
eleves_par_ordre_alphabetique = eleves_par_ordre_d_inscription

_NUMERO_FINAL = re.compile(r"-(\d{1,4})$")


def _numero_actuel(eleve):
    m = _NUMERO_FINAL.search(eleve.matricule or "")
    return int(m.group(1)) if m else None


def _attribuer(eleves, debut, pris):
    """[(élève, matricule)] : chaque élève garde son numéro (seul le
    préfixe change). Un élève sans numéro, ou dont le numéro est déjà
    pris dans la série, reçoit le numéro suivant le plus grand, dans
    l'ordre d'inscription. `pris` : numéros déjà utilisés par la série."""
    garde, a_numeroter = {}, []
    for eleve in eleves:
        numero = _numero_actuel(eleve)
        if numero and numero not in pris:
            pris.add(numero)
            garde[eleve.id] = numero
        else:
            a_numeroter.append(eleve)
    suivant = max(pris, default=0)
    for eleve in a_numeroter:
        suivant += 1
        pris.add(suivant)
        garde[eleve.id] = suivant
    return [(eleve, f"{debut}{garde[eleve.id]:03d}") for eleve in eleves]


def proposition(classe):
    """[(élève, matricule proposé)] : préfixe de l'école, numéro conservé
    (voir `_attribuer`)."""
    return _attribuer(eleves_par_ordre_d_inscription(classe), debut_de_la_classe(classe), set())


def a_corriger(classe):
    """Nombre d'élèves dont le matricule diffère de la proposition."""
    return sum(1 for eleve, propose in proposition(classe) if eleve.matricule != propose)


def normaliser(saisie):
    return (saisie or "").strip().upper()


def controler(classe, nouveaux):
    """Erreurs ([texte, ...]) d'un lot {eleve_id: matricule} pour la classe."""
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


def _ecrire(changes):
    """Écrit [(élève, ancien, nouveau)] en deux temps : deux élèves peuvent
    échanger leurs matricules, et la base refuse qu'un matricule (ou
    l'email technique du compte qui en est tiré) soit porté deux fois,
    même un instant. L'élève se connecte avec son matricule."""
    from app.models.user import User

    comptes = [
        (eleve.compte, eleve.id, nouveau) for eleve, ancien, nouveau in changes
        if eleve.compte is not None and eleve.compte.email == f"{ancien.lower()}@eleves.local"
    ]
    for eleve, _, _ in changes:
        eleve.matricule = f"~{eleve.id}"
    for compte, eleve_id, _ in comptes:
        compte.email = f"~{eleve_id}@eleves.local"
    db.session.flush()
    for eleve, _, nouveau in changes:
        eleve.matricule = nouveau
    for compte, eleve_id, nouveau in comptes:
        email = f"{nouveau.lower()}@eleves.local"
        libre = db.session.execute(
            select(User.id).where(User.email == email).execution_options(tous_etablissements=True)
        ).first() is None
        compte.email = email if libre else f"eleve{eleve_id}@eleves.local"
        db.session.flush()
    db.session.flush()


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
    _ecrire(changes)
    return len(changes), []


def proposition_partout():
    """[(élève, matricule proposé)] pour toutes les classes de l'école.
    Deux classes de même nom (années différentes) partagent la même
    série de numéros, l'année la plus récente d'abord."""
    classes = Classe.query.order_by(Classe.annee_scolaire.desc(), Classe.niveau, Classe.nom, Classe.id).all()
    series, lignes = {}, []
    for classe in classes:
        debut = debut_de_la_classe(classe)
        lignes.extend(_attribuer(eleves_par_ordre_d_inscription(classe), debut, series.setdefault(debut, set())))
    return lignes


def hors_prefixe():
    """True si un élève de l'école porte encore un autre préfixe."""
    debut = f"{prefixe_de_l_ecole()}-"
    return any(not eleve.matricule.startswith(debut) for eleve in Eleve.query.all())


def appliquer_partout():
    """Remet en ordre toutes les classes de l'école en une fois. Retourne
    (nombre de matricules changés, erreurs) ; rien n'est modifié s'il y a
    une erreur. Les matricules suivent la règle de l'inscription (le nom
    de la classe tel quel, accents et espaces compris)."""
    db.session.execute(select(Classe.id).with_for_update())
    lignes = proposition_partout()
    erreurs = [
        f"{eleve.nom_complet} : matricule trop long ({LONGUEUR_MAX} caractères au plus)."
        for eleve, nouveau in lignes if len(nouveau) > LONGUEUR_MAX
    ]
    if not erreurs and lignes:
        pris = db.session.execute(
            select(Eleve.matricule)
            .where(Eleve.matricule.in_([m for _, m in lignes]), Eleve.id.notin_([e.id for e, _ in lignes]))
            .execution_options(tous_etablissements=True)
        ).scalars().all()
        erreurs = [f"Le matricule {m} est déjà porté par un autre élève." for m in pris]
    if erreurs:
        return 0, erreurs
    changes = [(eleve, eleve.matricule, nouveau) for eleve, nouveau in lignes if eleve.matricule != nouveau]
    _ecrire(changes)
    return len(changes), []


def changer(eleve, saisie, echanger=False):
    """Donne un autre matricule à un élève (dossier de l'élève). Retourne
    l'erreur à afficher, ou None. Sans effet si le matricule est le même.
    Avec `echanger`, si un camarade de la même classe porte déjà ce
    matricule, il reçoit en retour celui de l'élève : les deux numéros
    sont échangés."""
    nouveau = normaliser(saisie)
    if nouveau == eleve.matricule:
        return None
    lot = {eleve.id: nouveau}
    titulaire = Eleve.query.filter_by(matricule=nouveau).first()
    if titulaire is not None and titulaire.id != eleve.id:
        if titulaire.classe_id != eleve.classe_id:
            return (f"Le matricule {nouveau} est déjà porté par {titulaire.nom_complet}, en {titulaire.classe.nom}. "
                    "Changez d'abord le sien, ou utilisez la page Établissement › Matricules.")
        if not echanger:
            return (f"Le matricule {nouveau} est déjà porté par {titulaire.nom_complet}. "
                    "Cochez « Échanger » pour que les deux élèves échangent leurs numéros.")
        lot[titulaire.id] = eleve.matricule
    _, erreurs = appliquer(eleve.classe, lot)
    return erreurs[0] if erreurs else None
