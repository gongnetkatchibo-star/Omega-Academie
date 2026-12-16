"""Règles des cours en ligne : qui voit et qui modifie un cours, suivi de
l'achèvement, report des notes au bulletin, échéances et rappels."""

import json
from datetime import timedelta

from flask_login import current_user

from app.extensions import db
from app.models.cours_en_ligne import (
    ActiviteCours, AchevementActivite, CoursEnLigne, RappelEcheance, RemiseDevoir, TentativeQuiz,
)
from app.models.eleve import Eleve
from app.services.suivi_eleve import DIRECTION, supervise
from app.services.temps import maintenant

MODULE = "cours_en_ligne"
ROLES_SUPERVISION = DIRECTION + ["responsable_pedagogique"]


# --- Qui fait quoi -----------------------------------------------------------

def matieres_enseignees(classe_id):
    if not current_user.is_authenticated or current_user.role != "enseignant" or not current_user.profil_enseignant:
        return set()
    return {a.matiere for a in current_user.profil_enseignant.affectations if a.classe_id == classe_id}


def enseigne(cours):
    """L'enseignant de la classe dans cette matière (ou le développeur)."""
    if current_user.role == "developpeur":
        return True
    return cours.matiere in matieres_enseignees(cours.classe_id)


def supervise_cours(cours):
    return supervise(cours.classe, MODULE, ROLES_SUPERVISION)


def mon_dossier():
    if current_user.role != "eleve":
        return None
    return Eleve.query.filter_by(user_id=current_user.id, actif=True).first()


def enfants_dans(classe_id):
    return [e for e in current_user.enfants if e.actif and e.classe_id == classe_id]


def peut_voir(cours):
    dossier = mon_dossier()
    return (
        enseigne(cours) or supervise_cours(cours)
        or (dossier is not None and dossier.classe_id == cours.classe_id)
        or bool(enfants_dans(cours.classe_id))
    )


def voit_tout(cours):
    """Enseignant ou direction : voit aussi les éléments masqués et le
    travail de tous les élèves."""
    return enseigne(cours) or supervise_cours(cours)


def cours_visibles():
    """Cours que le compte connecté peut ouvrir, pour la liste."""
    annee = Eleve.annee_scolaire_courante()
    from app.models.classe import Classe
    requete = CoursEnLigne.query.join(Classe, CoursEnLigne.classe_id == Classe.id).filter(Classe.annee_scolaire == annee)
    return [c for c in requete.order_by(Classe.niveau, Classe.nom, CoursEnLigne.matiere).all() if peut_voir(c)]


# --- Achèvement --------------------------------------------------------------

def activites_suivies(cours, visibles_seulement=True):
    """Éléments qui comptent dans la progression (pas les étiquettes)."""
    return [
        a for s in cours.sections if (s.visible or not visibles_seulement)
        for a in s.activites if a.type != "etiquette" and (a.visible or not visibles_seulement)
    ]


def marquer_acheve(activite, eleve):
    if eleve is None:
        return
    if not AchevementActivite.query.filter_by(activite_id=activite.id, eleve_id=eleve.id).first():
        db.session.add(AchevementActivite(activite_id=activite.id, eleve_id=eleve.id))


def ids_acheves(eleve, cours):
    if eleve is None:
        return set()
    ids = [a.id for a in activites_suivies(cours, False)]
    if not ids:
        return set()
    return {
        a.activite_id for a in AchevementActivite.query.filter(
            AchevementActivite.eleve_id == eleve.id, AchevementActivite.activite_id.in_(ids)).all()
    }


def progression(eleve, cours):
    """(éléments terminés, éléments à faire, pourcentage)."""
    suivies = activites_suivies(cours)
    if not suivies:
        return 0, 0, 0
    faits = len(ids_acheves(eleve, cours) & {a.id for a in suivies})
    return faits, len(suivies), round(faits * 100 / len(suivies))


# --- Notes et bulletin -------------------------------------------------------

def meilleure_tentative(activite, eleve):
    tentatives = TentativeQuiz.query.filter(
        TentativeQuiz.activite_id == activite.id, TentativeQuiz.eleve_id == eleve.id,
        TentativeQuiz.score.isnot(None)).all()
    return max(tentatives, key=lambda t: t.score, default=None)


def note_de(activite, eleve):
    """Note de l'élève, sur le barème de l'activité (ou None)."""
    if activite.type == "devoir":
        remise = RemiseDevoir.query.filter_by(activite_id=activite.id, eleve_id=eleve.id).first()
        return remise.note if remise else None
    if activite.type == "quiz":
        meilleure = meilleure_tentative(activite, eleve)
        return meilleure.note if meilleure else None
    return None


def periode_fermee(annee, periode):
    from app.models.bulletin import PeriodeCloturee
    return PeriodeCloturee.query.filter_by(annee_scolaire=annee, periode=periode).first() is not None


def reporter_au_bulletin(activite):
    """Si l'enseignant l'a choisi, les notes de l'activité entrent dans le
    carnet de notes comme une évaluation (devoir) de la période choisie.
    Renvoie un message d'erreur, ou None."""
    from app.models.evaluation import Evaluation
    from app.models.note import Note
    from app.services.moyennes import bareme_pour_classe

    if not activite.compte_bulletin or not activite.est_note:
        return None
    cours = activite.cours
    classe = cours.classe
    annee = classe.annee_scolaire
    if not activite.periode:
        return "Choisissez la période du bulletin où compte cette note."
    if periode_fermee(annee, activite.periode):
        return "La période choisie est clôturée : la note n'a pas été reportée au bulletin."
    profil = current_user.profil_enseignant if current_user.role == "enseignant" else None
    evaluation = db.session.get(Evaluation, activite.evaluation_id) if activite.evaluation_id else None
    date_eval = (activite.date_limite or maintenant()).date()
    if evaluation is None:
        evaluation = Evaluation(
            classe_id=classe.id, matiere=cours.matiere, trimestre=activite.periode, annee_scolaire=annee,
            titre=activite.titre[:120], type="devoir", date=date_eval, coefficient=activite.coefficient or 1,
            enseignant_id=profil.id if profil else None,
        )
        db.session.add(evaluation)
        db.session.flush()
        activite.evaluation_id = evaluation.id
    else:
        evaluation.titre, evaluation.trimestre = activite.titre[:120], activite.periode
        evaluation.coefficient, evaluation.date = activite.coefficient or 1, date_eval
    bareme = bareme_pour_classe(classe)
    existantes = {n.eleve_id: n for n in Note.query.filter_by(evaluation_id=evaluation.id).all()}
    for eleve in Eleve.query.filter_by(classe_id=classe.id, actif=True).all():
        valeur = note_de(activite, eleve)
        if valeur is None:
            continue
        valeur = round(min(max(valeur, 0), activite.note_sur) / activite.note_sur * bareme, 2)
        note = existantes.get(eleve.id)
        if note is None:
            db.session.add(Note(
                eleve_id=eleve.id, classe_id=classe.id, matiere=cours.matiere, valeur=valeur, bareme=bareme,
                trimestre=activite.periode, annee_scolaire=annee, evaluation_id=evaluation.id,
                enseignant_id=profil.id if profil else None,
            ))
        else:
            note.valeur, note.bareme, note.trimestre = valeur, bareme, activite.periode
    return None


# --- Quiz --------------------------------------------------------------------

def corriger_tentative(tentative, reponses):
    """reponses : {question_id: [choix_id, ...]}. Une question à une seule
    réponse vaut ses points si le bon choix est coché ; à plusieurs
    réponses, il faut cocher exactement les bons choix."""
    score, total = 0.0, 0.0
    for question in tentative.activite.questions:
        total += question.points
        bons = {c.id for c in question.choix if c.correct}
        coches = set(reponses.get(str(question.id), []))
        if bons and coches == bons:
            score += question.points
    tentative.score, tentative.score_max = score, total
    tentative.reponses = json.dumps(reponses)
    tentative.fin = maintenant()


def reponses_de(tentative):
    try:
        return {int(k): set(v) for k, v in json.loads(tentative.reponses or "{}").items()}
    except (ValueError, TypeError, AttributeError):
        return {}


def temps_depasse(tentative):
    duree = tentative.activite.duree_minutes
    return bool(duree) and maintenant() > tentative.debut + timedelta(minutes=duree, seconds=90)


# --- Échéances et rappels ----------------------------------------------------

def echeances_a_venir(jours=60):
    """Devoirs et quiz encore ouverts, pour le calendrier et le tableau de
    bord : [(activité, cours)] des cours que le compte peut voir."""
    maintenant_ = maintenant()
    resultats = []
    eleve = mon_dossier()  # un élève ne voit plus ce qu'il a déjà rendu
    for cours in cours_visibles():
        for section in cours.sections:
            if not section.visible and not voit_tout(cours):
                continue
            for a in section.activites:
                if a.est_note and a.date_limite and (a.visible or voit_tout(cours)) \
                        and maintenant_ - timedelta(days=1) <= a.date_limite <= maintenant_ + timedelta(days=jours):
                    if eleve is not None and _deja_fait(a, eleve):
                        continue
                    resultats.append((a, cours))
    return sorted(resultats, key=lambda x: x[0].date_limite)


def _deja_fait(activite, eleve):
    if activite.type == "devoir":
        return RemiseDevoir.query.filter(RemiseDevoir.activite_id == activite.id, RemiseDevoir.eleve_id == eleve.id,
                                         RemiseDevoir.date_remise.isnot(None)).first() is not None
    return TentativeQuiz.query.filter(TentativeQuiz.activite_id == activite.id, TentativeQuiz.eleve_id == eleve.id,
                                      TentativeQuiz.fin.isnot(None)).first() is not None


def envoyer_rappels(ecole_id=None):
    """Rappel par email, la veille de la date limite, aux élèves qui n'ont
    pas encore rendu le devoir ou tenté le quiz, et à leurs parents. Un
    seul rappel par échéance (refait si l'enseignant change la date)."""
    from app.services.notifications import notifier, signature

    debut, fin = maintenant(), maintenant() + timedelta(hours=26)
    activites = ActiviteCours.query.filter(
        ActiviteCours.type.in_(("devoir", "quiz")), ActiviteCours.visible.is_(True),
        ActiviteCours.date_limite > debut, ActiviteCours.date_limite <= fin,
    ).all()
    envoyes = 0
    for a in activites:
        deja = RappelEcheance.query.filter_by(activite_id=a.id).first()
        if deja and deja.date_limite == a.date_limite:
            continue
        cours = a.cours
        destinataires = []
        for eleve in Eleve.query.filter_by(classe_id=cours.classe_id, actif=True).all():
            if a.type == "devoir" and RemiseDevoir.query.filter(
                    RemiseDevoir.activite_id == a.id, RemiseDevoir.eleve_id == eleve.id,
                    RemiseDevoir.date_remise.isnot(None)).first():
                continue
            if a.type == "quiz" and TentativeQuiz.query.filter_by(activite_id=a.id, eleve_id=eleve.id).first():
                continue
            if eleve.compte:
                destinataires.append(eleve.compte.email)
            destinataires += [p.email for p in eleve.parents]
        if destinataires:
            notifier(
                destinataires, f"Rappel : {a.titre} ({cours.matiere}) - à rendre le {a.date_limite.strftime('%d/%m à %Hh%M')}",
                f"Bonjour,\n\n{a.libelle_type} « {a.titre} » du cours {cours.titre} ({cours.classe.nom}) "
                f"est à rendre le {a.date_limite.strftime('%d/%m/%Y à %Hh%M')}.\n"
                f"Il se fait en ligne, dans « Cours en ligne ».\n\n{signature()}",
            )
            envoyes += 1
        if deja:
            deja.date_limite, deja.date_envoi = a.date_limite, maintenant()
        else:
            db.session.add(RappelEcheance(activite_id=a.id, date_limite=a.date_limite))
    db.session.commit()
    return envoyes


_DERNIER_PASSAGE = {}


def rappels_si_necessaire(app):
    """Appelé à chaque requête : au plus une fois toutes les 30 minutes
    par école, sans jamais faire échouer la page."""
    from app.services.tenant import ecole_courante_id

    ecole_id = ecole_courante_id()
    if not ecole_id:
        return
    instant = maintenant()
    dernier = _DERNIER_PASSAGE.get(ecole_id)
    if dernier and instant - dernier < timedelta(minutes=30):
        return
    _DERNIER_PASSAGE[ecole_id] = instant
    try:
        envoyer_rappels(ecole_id)
    except Exception:  # un rappel raté ne doit jamais casser une page
        db.session.rollback()
        app.logger.exception("Rappels des cours en ligne")
