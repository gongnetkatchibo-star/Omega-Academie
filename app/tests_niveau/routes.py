from datetime import datetime

from flask import render_template, redirect, url_for, flash, request, abort
from flask_login import login_required, current_user

from app.extensions import db
from app.models.classe import Classe
from app.models.eleve import Eleve
from app.models.test_niveau import TestNiveau, DECISIONS, LIBELLES_DECISION
from app.tests_niveau import tests_niveau_bp
from app.utils import roles_required
from app.services.cycles import cycle_du_role, classe_dans_le_cycle, filtrer_par_cycle
from app.services.admission import bareme, decision_pour_note, inscrire_candidat_admis
from app.services.temps import maintenant

# Même périmètre que la gestion des élèves - le module remplace le suivi
# papier/Excel des tests d'admission (document complémentaire, sept. 2026).
ROLES_GESTION = ["secretaire", "directeur_primaire", "directeur_college", "fondateur", "administrateur_general"]


@tests_niveau_bp.route("/")
@login_required
@roles_required(*ROLES_GESTION, module="tests_niveau")
def liste():
    from sqlalchemy.orm import selectinload
    from app.models.classe import Classe
    from app.services.cycles import filtrer_par_cycle
    from app.services.pagination import paginer

    requete = TestNiveau.query.options(selectinload(TestNiveau.eleve), selectinload(TestNiveau.classe_demandee))
    cycle = cycle_du_role(current_user.role)
    if cycle:
        ids = [c.id for c in filtrer_par_cycle(Classe.query.all(), cycle)]
        requete = requete.filter(TestNiveau.classe_demandee_id.in_(ids or [0]))
    if request.args.get("a_traiter"):
        requete = requete.filter(TestNiveau.decision == "en_attente")
    page = paginer(requete.order_by(TestNiveau.date_test.desc(), TestNiveau.id.desc()))
    return render_template("tests_niveau/liste.html", tests=page, page=page, bareme=bareme, libelles=LIBELLES_DECISION)


@tests_niveau_bp.route("/nouveau", methods=["GET", "POST"])
@login_required
@roles_required(*ROLES_GESTION, module="tests_niveau")
def nouveau():
    cycle = cycle_du_role(current_user.role)
    classes = filtrer_par_cycle(
        Classe.query.filter_by(annee_scolaire=Eleve.annee_scolaire_courante()).order_by(Classe.niveau).all(), cycle
    )

    if request.method == "POST":
        nom_candidat = request.form.get("nom_candidat", "").strip()
        date_naissance_str = request.form.get("date_naissance_candidat", "")
        classe_demandee_id = request.form.get("classe_demandee_id", type=int)
        date_test_str = request.form.get("date_test", "")

        classe_demandee = next((c for c in classes if c.id == classe_demandee_id), None)

        if not nom_candidat or not classe_demandee:
            flash("Merci de renseigner au moins le nom du candidat et la classe demandée.", "error")
            return render_template("tests_niveau/nouveau.html", classes=classes, bareme=bareme)

        if cycle and not classe_dans_le_cycle(classe_demandee, cycle):
            flash("Cette classe ne fait pas partie de votre cycle de supervision.", "error")
            return render_template("tests_niveau/nouveau.html", classes=classes, bareme=bareme)

        try:
            date_naissance = datetime.strptime(date_naissance_str, "%Y-%m-%d").date() if date_naissance_str else None
        except ValueError:
            date_naissance = None
        try:
            date_test = datetime.strptime(date_test_str, "%Y-%m-%d").date() if date_test_str else maintenant().date()
        except ValueError:
            date_test = maintenant().date()

        test = TestNiveau(
            nom_candidat=nom_candidat, date_naissance_candidat=date_naissance,
            sexe_candidat=request.form.get("sexe_candidat") if request.form.get("sexe_candidat") in ("M", "F") else None,
            telephone_parent=request.form.get("telephone_parent", "").strip() or None,
            classe_demandee_id=classe_demandee.id, date_test=date_test,
            evaluateur_id=current_user.id,
        )
        db.session.add(test)
        db.session.commit()
        flash(f"Test de niveau créé pour {nom_candidat}.", "info")
        return redirect(url_for("tests_niveau.liste"))

    return render_template("tests_niveau/nouveau.html", classes=classes, bareme=bareme)


def _resultat_a_la_famille(test, eleve, note, note_max):
    """La pré-inscription liée passe à « admis » ou « non admis », et la
    famille reçoit le résultat (si elle a laissé un email)."""
    from app.models.preinscription import PreInscription
    from app.preinscriptions.routes import _ecrire_a_la_famille

    demande = PreInscription.query.filter_by(test_niveau_id=test.id).first()
    if demande is None:
        return
    demande.statut = "admise" if test.decision != "refuse" else "non_admise"
    if test.decision != "refuse":
        texte = (f"{test.nom_candidat} a réussi le test de niveau ({note:g}/{note_max:g}) "
                 + (f"et est inscrit(e) en {test.classe_demandee.nom} avec le matricule {eleve.matricule}. "
                    "Ce matricule permet de créer le compte de l'élève." if eleve else
                    f"pour la classe {test.classe_demandee.nom}. Le secrétariat vous contactera pour finaliser l'inscription."))
    else:
        texte = (f"{test.nom_candidat} a obtenu {note:g}/{note_max:g} au test de niveau, ce qui ne permet pas "
                 f"l'admission en {test.classe_demandee.nom}. Le secrétariat reste à votre disposition.")
    try:
        _ecrire_a_la_famille(demande, f"Pré-inscription {demande.reference} - résultat du test", texte)
    except Exception:  # un email en échec ne bloque pas la décision
        pass


@tests_niveau_bp.route("/<int:test_id>/decision", methods=["POST"])
@login_required
@roles_required(*ROLES_GESTION, module="tests_niveau")
def decision(test_id):
    """La note seule décide : admis au-dessus du seuil du cycle, refusé
    en dessous. Un candidat admis est inscrit tout de suite dans la
    classe demandée."""
    test = db.get_or_404(TestNiveau, test_id)
    if not classe_dans_le_cycle(test.classe_demandee, cycle_du_role(current_user.role)):
        abort(403)

    if test.eleve_id:
        flash(f"{test.nom_candidat} est déjà inscrit (matricule {test.eleve.matricule}) : la note ne peut plus être modifiée.", "error")
        return redirect(url_for("tests_niveau.liste"))

    note_max, seuil = bareme(test.classe_demandee)
    note = request.form.get("note_obtenue", type=float)
    if note is None or not 0 <= note <= note_max:
        flash(f"Note invalide : elle doit être comprise entre 0 et {note_max:g}.", "error")
        return redirect(url_for("tests_niveau.liste"))

    test.note_obtenue = note
    test.decision = decision_pour_note(note, test.classe_demandee)
    test.observation = request.form.get("observation", "").strip()[:500] or test.observation

    if test.decision == "refuse":
        _resultat_a_la_famille(test, None, note, note_max)
        db.session.commit()
        flash(f"{test.nom_candidat} : {note:g}/{note_max:g} - non admis (seuil {seuil:g}).", "info")
        return redirect(url_for("tests_niveau.liste"))

    eleve = inscrire_candidat_admis(test)
    _resultat_a_la_famille(test, eleve, note, note_max)
    db.session.commit()
    if eleve:
        flash(
            f"{test.nom_candidat} : {note:g}/{note_max:g} - admis et inscrit en {test.classe_demandee.nom}. "
            f"Matricule : {eleve.matricule}.",
            "info",
        )
    else:
        flash(
            f"{test.nom_candidat} : {note:g}/{note_max:g} - admis. La classe demandée n'est pas de l'année "
            f"en cours : inscription à faire dans le module Élèves.",
            "warning",
        )
    return redirect(url_for("tests_niveau.liste"))
