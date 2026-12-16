from flask import render_template, redirect, url_for, flash, request, abort
from flask_login import login_required, current_user

from app.extensions import db
from app.models.classe import Classe
from app.classes import classes_bp
from app.utils import roles_required
from app.services.cycles import cycle_du_role, filtrer_par_cycle, classe_dans_le_cycle
from app.services.groupes_frais import appliquer_frais_au_groupe, groupe_du_niveau

ROLES_GESTION = ["secretaire", "directeur_primaire", "directeur_college", "fondateur", "administrateur_general"]
# Le comptable fixe les frais de chaque classe depuis cette liste (il
# ne pouvait pas l'ouvrir : audit, déc. 2026).
ROLES_LECTURE = ROLES_GESTION + ["enseignant", "comptable"]
# Les montants de la scolarité relèvent de la comptabilité et de la
# direction générale (le secrétariat et les directeurs de cycle ne voient
# pas les montants, audit oct. 2026).
ROLES_FRAIS = ["comptable", "fondateur", "administrateur_general"]


def _gere_les_frais():
    from app.services.permissions import role_a_acces
    return role_a_acces(current_user.role, "finances", ROLES_FRAIS)


def _montant_formulaire(nom_champ):
    """Lit un montant saisi via le champ liste déroulante + "Autre"
    (voir macro champ_montant) : priorité au menu, sinon la saisie libre."""
    from app.utils import montant_positif_ou_nul
    for champ in (nom_champ, f"{nom_champ}_autre"):
        saisie = (request.form.get(champ) or "").strip()
        if saisie:
            return montant_positif_ou_nul(saisie)
    return 0

# Niveaux du Module 1 du cahier des charges, dans l'ordre. Le champ
# Classe.niveau stocke la position dans cette liste (1 = CP1, etc.) -
# c'est ce qui permet de calculer la classe supérieure pour le passage.
NIVEAUX = ["CP1", "CP2", "CE1", "CE2", "CM1", "CM2", "6ème", "5ème", "4ème", "3ème"]


@classes_bp.route("/")
@login_required
@roles_required(*ROLES_LECTURE)
def liste():
    from app.models.eleve import Eleve

    annees_disponibles = sorted({c.annee_scolaire for c in Classe.query.all()}, reverse=True)
    annee_courante = Eleve.annee_scolaire_courante()
    annee_selectionnee = request.args.get("annee") or (annee_courante if annee_courante in annees_disponibles else (annees_disponibles[0] if annees_disponibles else annee_courante))

    toutes = Classe.query.filter_by(annee_scolaire=annee_selectionnee).order_by(Classe.niveau).all()
    # Un directeur de cycle ne voit que les classes de son cycle
    # (document complémentaire, §5) - fondateur/administrateur général
    # voient tout.
    toutes = filtrer_par_cycle(toutes, cycle_du_role(current_user.role))
    if current_user.role == "enseignant":
        # Un enseignant ne voit que ses classes : les autres menaient à
        # « Vous n'enseignez pas dans cette classe » (audit, déc. 2026).
        from app.services.suivi_eleve import classes_de_l_enseignant
        mes_classes = set(classes_de_l_enseignant())
        toutes = [c for c in toutes if c.id in mes_classes]
    from sqlalchemy import func
    effectifs = dict(
        db.session.query(Eleve.classe_id, func.count(Eleve.id))
        .filter(Eleve.actif.is_(True), Eleve.classe_id.in_([c.id for c in toutes])).group_by(Eleve.classe_id).all()
    ) if toutes else {}
    return render_template(
        "classes/liste.html", classes=toutes, annees_disponibles=annees_disponibles, effectifs=effectifs,
        annee_selectionnee=annee_selectionnee, annee_courante=annee_courante,
    )


@classes_bp.route("/nouvelle", methods=["GET", "POST"])
@login_required
@roles_required(*ROLES_GESTION, module="classes")
def nouvelle():
    from app.services.niveaux import niveaux_disponibles, options_ecole, SERIES_PROPOSEES
    niveaux_numerotes = niveaux_disponibles()
    niveaux_valables = {n for n, _ in niveaux_numerotes}
    lycee_propose = options_ecole()[1]
    cycle = cycle_du_role(current_user.role)

    if request.method == "POST":
        nom = request.form.get("nom", "").strip()[:20]
        niveau = request.form.get("niveau", type=int)
        annee_scolaire = request.form.get("annee_scolaire", "").strip()
        # Les montants ne sont lus que pour ceux qui gèrent les frais : sinon
        # la classe reprend l'échéancier de son groupe, sans le changer
        # (créer une classe ne doit pas servir à modifier les frais des
        # autres, audit oct. 2026).
        gere_les_frais = _gere_les_frais()
        if gere_les_frais:
            frais_inscription = _montant_formulaire("frais_inscription")
            frais_tranche1 = _montant_formulaire("frais_tranche1")
            frais_tranche2 = _montant_formulaire("frais_tranche2")
        else:
            frais_inscription = frais_tranche1 = frais_tranche2 = 0

        if None in (frais_inscription, frais_tranche1, frais_tranche2) or min(frais_inscription, frais_tranche1, frais_tranche2) < 0:
            flash("Les frais doivent être des montants positifs.", "error")
            return render_template("classes/nouvelle.html", niveaux=niveaux_numerotes, lycee=lycee_propose, series=SERIES_PROPOSEES, gere_les_frais=_gere_les_frais())
        if not nom or niveau not in niveaux_valables or not annee_valide(annee_scolaire):
            flash("Merci de remplir tous les champs (année scolaire au format 2027-2028).", "error")
            return render_template("classes/nouvelle.html", niveaux=niveaux_numerotes, lycee=lycee_propose, series=SERIES_PROPOSEES, gere_les_frais=_gere_les_frais())

        classe_candidate = Classe(niveau=niveau, nom=nom)
        if not classe_dans_le_cycle(classe_candidate, cycle):
            flash("Ce niveau ne fait pas partie de votre cycle de supervision.", "error")
            return render_template("classes/nouvelle.html", niveaux=niveaux_numerotes, lycee=lycee_propose, series=SERIES_PROPOSEES, gere_les_frais=_gere_les_frais())

        if Classe.query.filter_by(nom=nom, annee_scolaire=annee_scolaire).first():
            flash(f"La classe {nom} existe déjà pour l'année {annee_scolaire}.", "error")
            return render_template("classes/nouvelle.html", niveaux=niveaux_numerotes, lycee=lycee_propose, series=SERIES_PROPOSEES, gere_les_frais=_gere_les_frais())

        # Si d'autres classes du même groupe (même échéancier, même année)
        # existent déjà et qu'aucun montant n'a été saisi ici, on hérite
        # directement de leur échéancier plutôt que de repartir à 0.
        niveaux_groupe = groupe_du_niveau(niveau)
        membres_existants = Classe.query.filter(
            Classe.annee_scolaire == annee_scolaire, Classe.niveau.in_(niveaux_groupe)
        ).all()
        if membres_existants and frais_inscription == 0 and frais_tranche1 == 0 and frais_tranche2 == 0:
            ref = membres_existants[0]
            frais_inscription, frais_tranche1, frais_tranche2 = ref.frais_inscription, ref.frais_tranche1, ref.frais_tranche2

        from app.services.niveaux import est_lycee
        serie = request.form.get("serie", "").strip().upper()[:10] if est_lycee(niveau) else ""
        nouvelle_classe = Classe(
            nom=nom[:20], niveau=niveau, annee_scolaire=annee_scolaire, serie=serie or None,
            frais_inscription=frais_inscription, frais_tranche1=frais_tranche1,
            frais_tranche2=frais_tranche2,
        )
        db.session.add(nouvelle_classe)
        db.session.commit()
        # Propage au reste du groupe (utile si des montants ont été saisis
        # ici alors que les classes sœurs existaient déjà sans échéancier).
        if gere_les_frais:
            appliquer_frais_au_groupe(nouvelle_classe, frais_inscription, frais_tranche1, frais_tranche2)
        flash(f"Classe {nom} créée.", "info")
        return redirect(url_for("classes.liste"))

    return render_template("classes/nouvelle.html", niveaux=niveaux_numerotes, lycee=lycee_propose, series=SERIES_PROPOSEES, gere_les_frais=_gere_les_frais())


@classes_bp.route("/<int:classe_id>/modifier", methods=["GET", "POST"])
@login_required
@roles_required(*ROLES_GESTION, module="classes")
def modifier(classe_id):
    """Corriger le nom, le niveau ou la série d'une classe."""
    from app.services.niveaux import niveaux_disponibles, options_ecole, SERIES_PROPOSEES, est_lycee
    from app.services.journal import journaliser

    classe_obj = db.get_or_404(Classe, classe_id)
    cycle = cycle_du_role(current_user.role)
    if not classe_dans_le_cycle(classe_obj, cycle):
        abort(403)
    niveaux = niveaux_disponibles()
    if request.method == "POST":
        nom = request.form.get("nom", "").strip()[:20]
        niveau = request.form.get("niveau", type=int)
        if not nom or niveau not in {n for n, _ in niveaux}:
            flash("Merci de remplir le nom et le niveau.", "error")
        elif not classe_dans_le_cycle(Classe(niveau=niveau, nom=nom), cycle):
            flash("Ce niveau ne fait pas partie de votre cycle de supervision.", "error")
        elif Classe.query.filter(Classe.nom == nom, Classe.annee_scolaire == classe_obj.annee_scolaire, Classe.id != classe_obj.id).first():
            flash(f"La classe {nom} existe déjà pour l'année {classe_obj.annee_scolaire}.", "error")
        else:
            ancien = f"{classe_obj.nom} (niveau {classe_obj.niveau})"
            classe_obj.nom, classe_obj.niveau = nom, niveau
            classe_obj.serie = (request.form.get("serie", "").strip().upper()[:10] or None) if est_lycee(niveau) else None
            journaliser("modification_classe", details=f"{ancien} › {nom} (niveau {niveau})", cible_type="Classe", cible_id=classe_obj.id)
            db.session.commit()
            flash(f"Classe {nom} mise à jour. Les matricules déjà attribués ne changent pas.", "info")
            return redirect(url_for("classes.liste", annee=classe_obj.annee_scolaire))
    return render_template("classes/modifier.html", classe=classe_obj, niveaux=niveaux, lycee=options_ecole()[1], series=SERIES_PROPOSEES)


@classes_bp.route("/<int:classe_id>/supprimer", methods=["POST"])
@login_required
@roles_required(*ROLES_GESTION, module="classes")
def supprimer(classe_id):
    """Seulement une classe vide, créée par erreur : dès qu'un élève, une
    note ou un paiement s'y rattache, elle reste pour l'historique."""
    from app.services.suppression import references_vers
    from app.services.journal import journaliser

    classe_obj = db.get_or_404(Classe, classe_id)
    if not classe_dans_le_cycle(classe_obj, cycle_du_role(current_user.role)):
        abort(403)
    if references_vers("classes", classe_obj.id):
        flash(f"La classe {classe_obj.nom} n'est pas vide (élèves, historique, notes, emploi du temps...) : elle ne peut pas être supprimée.", "error")
    else:
        journaliser("suppression_classe", details=f"{classe_obj.nom} {classe_obj.annee_scolaire}")
        annee = classe_obj.annee_scolaire
        db.session.delete(classe_obj)
        db.session.commit()
        flash("Classe supprimée.", "info")
        return redirect(url_for("classes.liste", annee=annee))
    return redirect(url_for("classes.liste", annee=classe_obj.annee_scolaire))


@classes_bp.route("/<int:classe_id>/frais", methods=["POST"])
@login_required
@roles_required(*ROLES_FRAIS, module="finances")
def modifier_frais(classe_id):
    classe_obj = db.get_or_404(Classe, classe_id)
    if not classe_dans_le_cycle(classe_obj, cycle_du_role(current_user.role)):
        abort(403)
    inscription = _montant_formulaire("frais_inscription")
    tranche1 = _montant_formulaire("frais_tranche1")
    tranche2 = _montant_formulaire("frais_tranche2")

    if None in (inscription, tranche1, tranche2) or min(inscription, tranche1, tranche2) < 0:
        flash("Montants invalides.", "error")
    else:
        classes_maj = appliquer_frais_au_groupe(classe_obj, inscription, tranche1, tranche2)
        noms = ", ".join(c.nom for c in classes_maj)
        flash(f"Échéancier mis à jour pour {noms} (total {classe_obj.frais_annuel:.0f}).", "info")

    return redirect(url_for("classes.liste"))


def annee_valide(annee):
    """« 2027-2028 » : deux années qui se suivent."""
    import re
    m = re.fullmatch(r"(\d{4})-(\d{4})", annee or "")
    return bool(m) and int(m.group(2)) == int(m.group(1)) + 1 and 2000 <= int(m.group(1)) <= 2100


@classes_bp.route("/demarrer-annee", methods=["GET", "POST"])
@login_required
@roles_required(*ROLES_GESTION, module="classes")
def demarrer_annee():
    """Crée les classes CP1 à 3ème pour une année scolaire donnée. Si des
    classes existent déjà pour l'année précédente, leur échéancier de
    frais est repris automatiquement (à ajuster ensuite si besoin) -
    l'ancienne année reste intacte et consultable (document
    complémentaire, sept. 2026)."""
    from app.models.eleve import Eleve

    annees_existantes = sorted({c.annee_scolaire for c in Classe.query.all()}, reverse=True)
    annee_suggeree = Eleve.annee_scolaire_courante()

    if request.method == "POST":
        annee = request.form.get("annee_scolaire", "").strip()
        annee_source = request.form.get("annee_source", "").strip()

        if not annee_valide(annee):
            flash("Merci d'indiquer l'année scolaire à créer au format 2027-2028.", "error")
            return render_template("classes/demarrer_annee.html", annees=annees_existantes, annee_suggeree=annee_suggeree)

        classes_source = {c.nom: c for c in Classe.query.filter_by(annee_scolaire=annee_source).all()} if annee_source else {}

        from app.services.niveaux import niveaux_disponibles
        a_creer = list(niveaux_disponibles())
        # Toutes les classes de l'année source sont reprises telles quelles
        # (« 6e A », « 6e B », « 1ère D »...), en plus des niveaux standard.
        a_creer += [(c.niveau, c.nom) for c in classes_source.values()]
        # Un directeur de cycle ne crée que les classes de son cycle.
        from app.services.moyennes import NIVEAU_LIMITE_PRIMAIRE
        cycle = cycle_du_role(current_user.role)
        if cycle:
            a_creer = [(n, nom) for n, nom in a_creer if (n <= NIVEAU_LIMITE_PRIMAIRE) == (cycle == "primaire")]
        deja = set()
        creees = 0
        for position, nom in a_creer:
            if nom in deja:
                continue
            deja.add(nom)
            if Classe.query.filter_by(nom=nom, annee_scolaire=annee).first():
                continue
            reference = classes_source.get(nom)
            db.session.add(Classe(
                nom=nom, niveau=position, annee_scolaire=annee, serie=reference.serie if reference else None,
                frais_inscription=reference.frais_inscription if reference else 0,
                frais_tranche1=reference.frais_tranche1 if reference else 0,
                frais_tranche2=reference.frais_tranche2 if reference else 0,
            ))
            creees += 1
        db.session.commit()
        flash(f"{creees} classe(s) créée(s) pour l'année {annee}." if creees else "Toutes les classes existent déjà pour cette année.", "info")
        return redirect(url_for("classes.liste", annee=annee))

    return render_template("classes/demarrer_annee.html", annees=annees_existantes, annee_suggeree=annee_suggeree)


# ------------------------------------------------- structure de l'école
ROLES_STRUCTURE = ["fondateur", "administrateur_general"]


@classes_bp.route("/structure", methods=["GET", "POST"])
@login_required
@roles_required(*ROLES_STRUCTURE)
def structure():
    """Découpage de l'année, cycles proposés et liste des matières : des
    réglages facultatifs, sans effet tant qu'on ne les change pas."""
    from app.models.eleve import Eleve
    from app.models.matiere import MatiereEcole
    from app.models.note import Note
    from app.models.parametre import ParametreEtablissement
    from app.services.periodes import SYSTEMES, LIBELLES_SYSTEMES, periodes as codes_du_systeme
    from app.services.journal import journaliser

    parametre = ParametreEtablissement.get()
    if request.method == "POST":
        action = request.form.get("action")
        if action == "periodes":
            systeme = request.form.get("systeme_periodes")
            if systeme in SYSTEMES and systeme != parametre.systeme_periodes:
                autorises = set(codes_du_systeme(systeme))
                deja_notees = {
                    code for (code,) in Note.query.filter_by(annee_scolaire=Eleve.annee_scolaire_courante())
                    .with_entities(Note.trimestre).distinct()
                }
                if deja_notees - autorises:
                    flash("Des notes de cette année sont déjà saisies dans l'ancien découpage : "
                          "changez-le à la prochaine rentrée.", "error")
                else:
                    parametre.systeme_periodes = systeme
                    journaliser("modification_structure", details=f"Découpage de l'année : {systeme}")
                    db.session.commit()
                    flash("Découpage de l'année enregistré.", "info")
        elif action == "cycles":
            parametre.cycle_maternelle = request.form.get("cycle_maternelle") == "on"
            parametre.cycle_lycee = request.form.get("cycle_lycee") == "on"
            db.session.commit()
            flash("Cycles enregistrés.", "info")
        elif action == "ajouter_matiere":
            noms = [n.strip()[:80] for n in request.form.get("nom", "").replace(";", "\n").splitlines() if n.strip()]
            existantes = {m.nom.lower() for m in MatiereEcole.query.all()}
            rang = (db.session.query(db.func.max(MatiereEcole.ordre)).scalar() or 0)
            for nom in noms:
                if nom.lower() not in existantes:
                    rang += 1
                    db.session.add(MatiereEcole(nom=nom, ordre=rang))
                    existantes.add(nom.lower())
            db.session.commit()
            flash("Liste des matières mise à jour.", "info")
        elif action == "reprendre_matieres":
            from app.models.enseignant import Affectation
            utilisees = {a.matiere for a in Affectation.query.all()}
            utilisees |= {m for (m,) in Note.query.with_entities(Note.matiere).distinct()}
            existantes = {m.nom.lower() for m in MatiereEcole.query.all()}
            rang = (db.session.query(db.func.max(MatiereEcole.ordre)).scalar() or 0)
            for nom in sorted(utilisees):
                if nom and nom.lower() not in existantes:
                    rang += 1
                    db.session.add(MatiereEcole(nom=nom[:80], ordre=rang))
            db.session.commit()
            flash("Liste des matières mise à jour.", "info")
        elif action == "groupes_matieres":
            from app.services.modele_bulletin import LIBELLES_GROUPES
            for matiere in MatiereEcole.query.all():
                groupe = request.form.get(f"groupe_{matiere.id}")
                matiere.groupe = groupe if groupe in LIBELLES_GROUPES else None
            db.session.commit()
            flash("Groupes des matières enregistrés.", "info")
        elif action == "retirer_matiere":
            matiere = db.session.get(MatiereEcole, request.form.get("matiere_id", type=int) or 0)
            if matiere:
                db.session.delete(matiere)
                db.session.commit()
                flash("Matière retirée de la liste.", "info")
        return redirect(url_for("classes.structure"))

    from app.services.modele_bulletin import GROUPES, groupe_par_defaut
    return render_template(
        "classes/structure.html", parametre=parametre, systemes=LIBELLES_SYSTEMES,
        groupes=GROUPES, groupe_par_defaut=groupe_par_defaut,
        matieres=MatiereEcole.query.order_by(MatiereEcole.ordre, MatiereEcole.nom).all(),
    )
