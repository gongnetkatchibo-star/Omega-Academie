from datetime import datetime

from flask import render_template, redirect, url_for, flash, request, abort
from flask_login import login_required, current_user

from app.extensions import db
from app.models.classe import Classe
from app.models.eleve import Eleve
from app.models.absence import Absence, AppelFait
from app.absences import absences_bp
from app.utils import roles_required
from app.services.cycles import cycle_du_role, classe_dans_le_cycle
from app.services.temps import maintenant

ROLES_SUPERVISION = ["directeur_primaire", "directeur_college", "fondateur", "administrateur_general", "responsable_pedagogique", "secretaire"]


@absences_bp.route("/")
@login_required
@roles_required("enseignant")
def index():
    """Entrée du menu de l'enseignant : ses classes, pour faire l'appel."""
    profil = current_user.profil_enseignant
    ids = {a.classe_id for a in profil.affectations} if profil else set()
    classes = [c for c in Classe.query.order_by(Classe.niveau, Classe.nom).all() if c.id in ids] if ids else (
        Classe.query.order_by(Classe.niveau, Classe.nom).all() if current_user.role == "developpeur" else []
    )
    return render_template(
        "classes/choisir.html", classes=classes, titre="Absences", icone_cle="alertes",
        endpoint="absences.saisie", libelle="Faire l'appel",
    )


@absences_bp.route("/classe/<int:classe_id>", methods=["GET", "POST"])
@login_required
@roles_required("enseignant")
def saisie(classe_id):
    classe_obj = db.get_or_404(Classe, classe_id)
    profil = current_user.profil_enseignant
    enseigne_ici = profil and any(a.classe_id == classe_id for a in profil.affectations)
    if not enseigne_ici:
        flash("Vous n'enseignez pas dans cette classe.", "error")
        return redirect(url_for("classes.liste"))

    eleves = Eleve.query.filter_by(classe_id=classe_id, actif=True).order_by(Eleve.nom_complet).all()
    date_str = request.args.get("date") or request.form.get("date") or maintenant().date().isoformat()
    try:
        date_selectionnee = datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        date_selectionnee = maintenant().date()
    if date_selectionnee > maintenant().date():
        flash("On ne fait pas l'appel d'un jour à venir : date ramenée à aujourd'hui.", "error")
        date_selectionnee = maintenant().date()
    from datetime import date as _date
    debut_annee = _date(int(Eleve.annee_scolaire_courante()[:4]), 9, 1)
    if date_selectionnee < debut_annee:
        # Les appels des années passées sont arrêtés, comme leurs notes.
        flash("L'appel d'une année scolaire passée ne se modifie plus : date ramenée à aujourd'hui.", "error")
        date_selectionnee = maintenant().date()

    absences_existantes = {
        a.eleve_id: a for a in Absence.query.filter_by(classe_id=classe_id, date=date_selectionnee).all()
    }

    if request.method == "POST":
        eleves_nouvellement_absents = []
        for eleve in eleves:
            est_absent = request.form.get(f"absent_{eleve.id}") == "on"
            justifiee = request.form.get(f"justifiee_{eleve.id}") == "on"
            motif = request.form.get(f"motif_{eleve.id}", "").strip()[:200]
            existante = absences_existantes.get(eleve.id)

            if est_absent:
                if existante:
                    existante.justifiee = justifiee
                    existante.motif = motif or None
                else:
                    db.session.add(Absence(
                        eleve_id=eleve.id, classe_id=classe_id, date=date_selectionnee,
                        justifiee=justifiee, motif=motif or None, enseignant_id=profil.id,
                    ))
                    if not justifiee:
                        eleves_nouvellement_absents.append(eleve)
            elif existante:
                # Décoché après avoir été marqué absent : on corrige, on ne
                # laisse pas une absence fantôme.
                db.session.delete(existante)

        if eleves and not AppelFait.query.filter_by(classe_id=classe_id, date=date_selectionnee).first():
            db.session.add(AppelFait(classe_id=classe_id, date=date_selectionnee, enseignant_id=profil.id))

        from sqlalchemy.exc import IntegrityError
        try:
            db.session.commit()
        except IntegrityError:
            # Un collègue a enregistré le même appel au même instant.
            db.session.rollback()
            flash("L'appel vient d'être enregistré par quelqu'un d'autre : vérifiez et recommencez si besoin.", "error")
            return redirect(url_for("absences.saisie", classe_id=classe_id, date=date_selectionnee.isoformat()))

        # Alerte automatique au parent dès que le seuil est franchi
        # (pile à ce moment, pas à chaque absence suivante - sept. 2026).
        from app.services.alertes import SEUIL_ABSENCES_INJUSTIFIEES
        from app.services.notifications import notifier, signature
        for eleve in eleves_nouvellement_absents:
            from app.services.alertes import requete_absences_de_l_annee
            nb = requete_absences_de_l_annee().filter(Absence.eleve_id == eleve.id).count()
            if not eleve.parents:
                continue
            if nb != SEUIL_ABSENCES_INJUSTIFIEES:
                # Chaque absence non justifiée est signalée le jour même.
                notifier(
                    [p.email for p in eleve.parents],
                    f"Absence - {eleve.nom_complet}",
                    (
                        f"Bonjour,\n\n"
                        f"{eleve.nom_complet} a été noté(e) absent(e) le "
                        f"{date_selectionnee.strftime('%d/%m/%Y')} ({classe_obj.nom}), sans justification.\n"
                        f"Merci de contacter l'école pour justifier cette absence.\n\n"
                        f"{signature()}"
                    ),
                )
            else:
                notifier(
                    [p.email for p in eleve.parents],
                    f"Absences répétées - {eleve.nom_complet}",
                    (
                        f"Bonjour,\n\n"
                        f"{eleve.nom_complet} a atteint {nb} absences non justifiées "
                        f"cette année. Nous vous invitons à contacter l'école.\n\n"
                        f"{signature()}"
                    ),
                )
        flash(f"Absences enregistrées pour le {date_selectionnee.strftime('%d/%m/%Y')}.", "info")
        return redirect(url_for("absences.saisie", classe_id=classe_id, date=date_selectionnee.isoformat()))

    return render_template(
        "absences/saisie.html", classe=classe_obj, eleves=eleves,
        date_selectionnee=date_selectionnee, absences_existantes=absences_existantes,
    )


@absences_bp.route("/eleve/<int:eleve_id>")
@login_required
def historique(eleve_id):
    eleve = db.get_or_404(Eleve, eleve_id)

    est_lie_comme_parent = current_user in eleve.parents
    est_soi_meme = current_user.role == "eleve" and eleve.user_id == current_user.id
    est_enseignant_de_la_classe = (
        current_user.role == "enseignant" and current_user.profil_enseignant
        and any(a.classe_id == eleve.classe_id for a in current_user.profil_enseignant.affectations)
    )
    cycle = cycle_du_role(current_user.role)
    from app.services.permissions import role_a_acces
    est_supervision = role_a_acces(current_user.role, "absences", ROLES_SUPERVISION) and (not cycle or classe_dans_le_cycle(eleve.classe, cycle))

    if not (est_lie_comme_parent or est_soi_meme or est_enseignant_de_la_classe or est_supervision or current_user.role == "developpeur"):
        abort(403)

    absences = Absence.query.filter_by(eleve_id=eleve_id).order_by(Absence.date.desc()).all()
    nb_injustifiees = sum(1 for a in absences if not a.justifiee)
    from app.models.discipline import Incident
    from app.discipline.routes import ROLES_SUPERVISION as ROLES_DISCIPLINE
    from app.services.suivi_eleve import supervise
    incidents = Incident.query.filter_by(eleve_id=eleve_id).order_by(Incident.date.desc(), Incident.id.desc()).all()
    peut_signaler = eleve.actif and (est_enseignant_de_la_classe or supervise(eleve.classe, "discipline", ROLES_DISCIPLINE))
    return render_template(
        "absences/historique.html", eleve=eleve, absences=absences, nb_injustifiees=nb_injustifiees,
        peut_justifier=est_supervision or current_user.role == "developpeur",
        incidents=incidents, nb_retards=sum(1 for i in incidents if i.type == "retard"),
        peut_signaler=peut_signaler,
    )


@absences_bp.route("/<int:absence_id>/justifier", methods=["POST"])
@login_required
@roles_required(*ROLES_SUPERVISION, module="absences")
def justifier(absence_id):
    """Le secrétariat ou la direction justifie une absence quand la
    famille apporte un mot (l'enseignant n'est pas toujours là)."""
    from app.services.journal import journaliser

    absence = db.get_or_404(Absence, absence_id)
    cycle = cycle_du_role(current_user.role)
    if cycle and not classe_dans_le_cycle(absence.classe, cycle):
        abort(403)
    absence.justifiee = request.form.get("justifiee", "1") == "1"
    absence.motif = request.form.get("motif", "").strip()[:200] or absence.motif
    journaliser("justification_absence", details=f"{absence.eleve.nom_complet} - {absence.date:%d/%m/%Y} - {absence.motif or ''}",
                cible_type="Absence", cible_id=absence.id)
    db.session.commit()
    flash("Absence justifiée." if absence.justifiee else "Justification retirée.", "info")
    return redirect(url_for("absences.historique", eleve_id=absence.eleve_id))
