from flask import render_template, redirect, url_for, flash, request
from flask_login import login_required, current_user

from app.extensions import db
from app.models.user import User, ROLES, STATUTS
from app.models.permission import Permission, MODULES
from app.services.permissions import toutes_les_permissions, vider_cache
from app.services.delegation import ROLES_DELEGANTS, portee_matrice
from app.services.journal import journaliser
from app.dev import dev_bp
from app.utils import roles_required

# Plus le nombre est petit, plus le rôle est élevé. Tous les autres
# rôles de l'école sont au même rang, sous la direction générale.
RANGS = {"developpeur": 0, "super_administrateur": 1, "fondateur": 1, "administrateur_general": 2}


def rang_du_role(role):
    return RANGS.get(role, 3)


@dev_bp.route("/")
@login_required
@roles_required("developpeur", module="gestion_roles")
def utilisateurs():
    """Attribution des rôles et statuts - accessible au développeur et au
    fondateur (décision du fondateur, sept. 2026). Le secrétariat ne peut
    qu'approuver/refuser (statut) les comptes en attente ; il ne peut pas
    changer un rôle une fois le compte créé."""
    q = request.args.get("q", "").strip()
    requete = User.query
    if q:
        requete = requete.filter(
            db.or_(User.nom_complet.ilike(f"%{q}%"), User.email.ilike(f"%{q}%"))
        )
    from app.services.pagination import paginer
    page = paginer(requete.order_by(User.date_creation.desc()))
    roles = ROLES if current_user.role == "developpeur" else [
        r for r in ROLES if rang_du_role(r) > rang_du_role(current_user.role)
    ]
    return render_template(
        "dev/utilisateurs.html", utilisateurs=page, page=page, roles=roles, statuts=STATUTS, q=q,
        rang_du_role=rang_du_role,
    )


@dev_bp.route("/utilisateur/<int:user_id>/verrouiller", methods=["POST"])
@login_required
@roles_required("developpeur", "fondateur", "administrateur_general", module="gestion_roles")
def basculer_verrouillage_utilisateur(user_id):
    """Bloque ou débloque l'accès d'un compte instantanément, sans le
    supprimer ni perdre son historique - distinct de la suppression, qui
    reste réservée au développeur seul (sept. 2026)."""
    utilisateur = db.get_or_404(User, user_id)

    if utilisateur.id == current_user.id:
        flash("Vous ne pouvez pas verrouiller votre propre compte.", "error")
        return redirect(url_for("dev.utilisateurs"))
    # On ne verrouille que quelqu'un placé sous soi : l'administrateur
    # général ne verrouille pas le fondateur.
    if rang_du_role(utilisateur.role) <= rang_du_role(current_user.role):
        flash("Vous ne pouvez pas verrouiller ce compte : son rôle est égal ou supérieur au vôtre.", "error")
        return redirect(url_for("dev.utilisateurs"))
    if utilisateur.statut in ("en_attente", "refuse"):
        flash("Ce compte n'a pas encore été validé : traite-le dans « Demandes de comptes ».", "error")
        return redirect(url_for("dev.utilisateurs"))

    if utilisateur.statut == "verrouille":
        utilisateur.statut = "actif"
        message = f"{utilisateur.nom_complet} : compte déverrouillé."
    else:
        utilisateur.statut = "verrouille"
        message = f"{utilisateur.nom_complet} : compte verrouillé."

    journaliser(
        "verrouillage_utilisateur", details=f"{utilisateur.nom_complet} › {utilisateur.statut}",
        cible_type="User", cible_id=utilisateur.id,
    )
    db.session.commit()
    flash(message, "info")
    return redirect(url_for("dev.utilisateurs"))


@dev_bp.route("/utilisateur/<int:user_id>", methods=["POST"])
@login_required
@roles_required("developpeur", module="gestion_roles")
def modifier_utilisateur(user_id):
    utilisateur = db.get_or_404(User, user_id)

    nouveau_role = request.form.get("role")
    nouveau_statut = request.form.get("statut")

    if nouveau_role not in ROLES:
        flash("Rôle invalide.", "error")
        return redirect(url_for("dev.utilisateurs"))

    if nouveau_statut not in STATUTS:
        flash("Statut invalide.", "error")
        return redirect(url_for("dev.utilisateurs"))

    if nouveau_role == "developpeur" and current_user.role != "developpeur":
        flash("Seul un administrateur de la plateforme peut attribuer ce rôle.", "error")
        return redirect(url_for("dev.utilisateurs"))

    if utilisateur.id == current_user.id and nouveau_role != current_user.role:
        flash("Vous ne pouvez pas changer votre propre rôle depuis cet écran - demandez à un autre développeur ou fondateur de le faire.", "error")
        return redirect(url_for("dev.utilisateurs"))

    # Hors administrateur de la plateforme, on ne touche qu'aux comptes
    # placés sous soi, et on ne donne qu'un rôle placé sous soi : un
    # administrateur général ne rétrograde pas le fondateur, et personne
    # ne se fabrique un second fondateur (audit oct. 2026).
    if current_user.role != "developpeur":
        if utilisateur.id == current_user.id or rang_du_role(utilisateur.role) <= rang_du_role(current_user.role):
            flash("Vous ne pouvez pas modifier ce compte : son rôle est égal ou supérieur au vôtre.", "error")
            return redirect(url_for("dev.utilisateurs"))
        if rang_du_role(nouveau_role) <= rang_du_role(current_user.role):
            flash("Vous ne pouvez attribuer qu'un rôle placé sous le vôtre.", "error")
            return redirect(url_for("dev.utilisateurs"))

    ancien_role, ancien_statut = utilisateur.role, utilisateur.statut
    utilisateur.role = nouveau_role
    utilisateur.statut = nouveau_statut
    genre = request.form.get("genre")
    if genre in ("M", "F"):
        utilisateur.genre = genre
    journaliser(
        "modification_role_statut",
        details=f"{utilisateur.nom_complet} : {ancien_role}/{ancien_statut} › {nouveau_role}/{nouveau_statut}",
        cible_type="User", cible_id=utilisateur.id,
    )
    db.session.commit()

    flash(f"{utilisateur.nom_complet} : rôle « {nouveau_role} », statut « {nouveau_statut} ».", "info")
    return redirect(url_for("dev.utilisateurs"))


@dev_bp.route("/utilisateur/<int:user_id>/supprimer", methods=["POST"])
@login_required
@roles_required("developpeur")
def supprimer_utilisateur(user_id):
    """Suppression réelle d'un compte - jamais un simple changement de
    statut. On nettoie d'abord tout ce qui pointe vers lui pour ne
    jamais laisser une donnée orpheline ni casser l'intégrité de la
    base (sept. 2026)."""
    from app.models.eleve import Eleve
    from app.models.enseignant import Enseignant
    from app.models.paiement import Paiement
    from app.models.mouvement_caisse import MouvementCaisse
    from app.models.salaire import Salaire
    from app.models.annonce import Annonce
    from app.models.test_niveau import TestNiveau
    from app.models.telephone import NumeroTelephone
    from app.models.message import Message
    from app.models.ressource import Ressource
    from app.models.journal import JournalAction
    from sqlalchemy import or_

    utilisateur = db.get_or_404(User, user_id)

    if utilisateur.id == current_user.id:
        flash("Vous ne pouvez pas supprimer votre propre compte depuis cet écran.", "error")
        return redirect(url_for("dev.utilisateurs"))

    # On bloque si des salaires existent pour cette personne - les
    # supprimer silencieusement effacerait un historique de paiement
    # réel. Il faut d'abord les traiter (ex. les réaffecter) à la main.
    if Salaire.query.filter_by(personnel_id=utilisateur.id).count() > 0:
        flash(
            f"Impossible de supprimer {utilisateur.nom_complet} : des salaires lui sont "
            f"rattachés dans l'historique. Traite-les d'abord dans le module Salaires.",
            "error",
        )
        return redirect(url_for("dev.utilisateurs"))

    from app.models.livre import Pret
    from app.services.suppression import detacher, libelle_tables

    def refuser(raison):
        db.session.rollback()
        flash(
            f"Impossible de supprimer {utilisateur.nom_complet} : {raison}. "
            f"Pour lui retirer l'accès sans rien perdre, verrouille son compte.",
            "error",
        )
        return redirect(url_for("dev.utilisateurs"))

    if Pret.query.filter_by(user_id=utilisateur.id, date_retour=None).count() > 0:
        return refuser("il lui reste des livres empruntés à la bibliothèque")

    # L'association élève-parents (table de liaison) est nettoyée
    # automatiquement par SQLAlchemy à la suppression.

    profil_enseignant = Enseignant.query.filter_by(user_id=utilisateur.id).first()
    if profil_enseignant:
        # Notes, absences, cahier de textes, emploi du temps : tout reste,
        # simplement sans enseignant. Ce qui ne peut pas exister sans lui
        # (ex. son suivi des cours) bloque la suppression.
        bloquantes = detacher("enseignants", profil_enseignant.id, deja_traitees=("affectations",))
        if bloquantes:
            return refuser(f"{libelle_tables(bloquantes)} lui sont rattachés")
        db.session.delete(profil_enseignant)  # supprime aussi ses affectations (cascade)
        db.session.flush()

    # Ses numéros et sa conversation avec l'école n'ont plus de sens sans
    # lui ; le journal, les fichiers, les paiements enregistrés, les
    # incidents signalés... restent, simplement sans auteur. Le contrôle
    # part de la structure réelle de la base : une table ajoutée plus tard
    # est prise en compte sans toucher à ce code.
    NumeroTelephone.query.filter_by(user_id=utilisateur.id).delete(synchronize_session=False)
    Message.query.filter(
        or_(Message.parent_id == utilisateur.id, Message.auteur_id == utilisateur.id)
    ).delete(synchronize_session=False)
    bloquantes = detacher("users", utilisateur.id, deja_traitees=("eleve_parents", "enseignants"))
    if bloquantes:
        return refuser(f"{libelle_tables(bloquantes)} lui sont rattachés")
    db.session.expire_all()  # les lignes modifiées directement en base sont relues

    nom = utilisateur.nom_complet
    role_supprime = utilisateur.role
    journaliser(
        "suppression_utilisateur",
        details=f"{nom} ({role_supprime}, {utilisateur.email})",
        cible_type="User", cible_id=utilisateur.id,
    )
    db.session.delete(utilisateur)
    db.session.commit()

    flash(f"Compte de {nom} supprimé définitivement.", "info")
    return redirect(url_for("dev.utilisateurs"))


@dev_bp.route("/journal")
@login_required
@roles_required("developpeur", module="journal_actions")
def journal():
    from app.models.journal import JournalAction

    utilisateur_id = request.args.get("utilisateur_id", type=int)
    action = request.args.get("action", "").strip()

    requete = JournalAction.query
    if utilisateur_id:
        requete = requete.filter_by(utilisateur_id=utilisateur_id)
    if action:
        requete = requete.filter(JournalAction.action == action)

    from app.services.pagination import paginer
    entrees = paginer(requete.order_by(JournalAction.date_action.desc()))
    actions_disponibles = sorted({a for (a,) in db.session.query(JournalAction.action).distinct()})
    utilisateurs_disponibles = User.query.order_by(User.nom_complet).all()

    return render_template(
        "dev/journal.html", entrees=entrees, actions_disponibles=actions_disponibles,
        utilisateurs_disponibles=utilisateurs_disponibles,
        filtre_utilisateur_id=utilisateur_id, filtre_action=action,
    )


def _portee_permissions():
    """École dont on règle les permissions, ou None pour le réglage commun
    à toutes les écoles (développeur seulement)."""
    from app.services.tenant import ecole_courante_id

    if current_user.role == "developpeur" and request.values.get("portee") == "commune":
        return None
    return ecole_courante_id()


@dev_bp.route("/permissions")
@login_required
@roles_required("developpeur", *ROLES_DELEGANTS)
def permissions():
    from app.services.tenant import ecole_courante

    roles, modules_cles = portee_matrice(current_user.role)
    ecole_id = _portee_permissions()
    etat = toutes_les_permissions(roles, modules_cles, ecole_id)
    return render_template(
        "dev/permissions.html", roles=roles, modules=[(c, l) for c, l in MODULES if c in modules_cles], etat=etat,
        portee="commune" if ecole_id is None else "ecole",
        ecole_reglee=ecole_courante() if ecole_id else None,
        personnalise=ecole_id is not None and _lignes_de_la_portee(ecole_id, roles, modules_cles).first() is not None,
    )


def _lignes_de_la_portee(ecole_id, roles, modules_cles):
    """Les réglages de l'école que la personne connectée a le droit de toucher."""
    return Permission.query.filter(
        Permission.ecole_id == ecole_id, Permission.role.in_(roles), Permission.module.in_(modules_cles)
    )


@dev_bp.route("/permissions/enregistrer", methods=["POST"])
@login_required
@roles_required("developpeur", *ROLES_DELEGANTS)
def enregistrer_permissions():
    """Une case cochée = accès autorisé pour ce rôle sur ce module.

    Réglage commun : une ligne par couple (rôle, module) affiché.
    Réglage d'une école : on ne garde que ce qui diffère du réglage
    commun, pour que l'école suive les changements communs ultérieurs
    sur tout ce qu'elle n'a pas modifié elle-même.

    Seuls les couples de la portée de la personne connectée sont lus :
    une case envoyée pour un autre rôle ou un autre module est ignorée,
    et les réglages hors portée restent tels quels."""
    roles, modules_cles = portee_matrice(current_user.role)
    ecole_id = _portee_permissions()
    commun = toutes_les_permissions(roles, modules_cles, None)
    lignes = {(p.role, p.module): p for p in Permission.query.filter_by(ecole_id=ecole_id).all()}

    for role in roles:
        for module in modules_cles:
            autorise = request.form.get(f"{role}__{module}") == "on"
            ligne = lignes.get((role, module))
            if ecole_id is not None and autorise == commun[(role, module)]:
                if ligne:
                    db.session.delete(ligne)
            elif ligne:
                ligne.autorise = autorise
            else:
                db.session.add(Permission(ecole_id=ecole_id, role=role, module=module, autorise=autorise))

    journaliser("modification_permissions", details=(
        "Réglage commun des permissions" if ecole_id is None else "Permissions de l'école mises à jour"
    ))
    db.session.commit()
    vider_cache()
    flash("Permissions mises à jour.", "info")
    return redirect(url_for("dev.permissions", portee="commune" if ecole_id is None else None))


@dev_bp.route("/permissions/reinitialiser", methods=["POST"])
@login_required
@roles_required("developpeur", *ROLES_DELEGANTS)
def reinitialiser_permissions():
    """L'école reprend le réglage commun - pour la partie de la matrice
    que la personne connectée a le droit de régler."""
    from app.services.tenant import ecole_courante_id

    ecole_id = ecole_courante_id()
    if ecole_id is not None:
        roles, modules_cles = portee_matrice(current_user.role)
        _lignes_de_la_portee(ecole_id, roles, modules_cles).delete(synchronize_session=False)
        journaliser("modification_permissions", details="Permissions de l'école ramenées au réglage commun")
        db.session.commit()
        vider_cache()
        flash("L'école suit de nouveau le réglage commun.", "info")
    return redirect(url_for("dev.permissions"))


@dev_bp.route("/journal-emails")
@login_required
@roles_required("developpeur", module="journal_emails")
def journal_emails():
    from app.models.journal_email import JournalEmail

    statut = request.args.get("statut")
    requete = JournalEmail.query
    if statut == "reussi":
        requete = requete.filter_by(reussi=True)
    elif statut == "echec":
        requete = requete.filter_by(reussi=False)

    from app.services.pagination import paginer
    entrees = paginer(requete.order_by(JournalEmail.date_envoi.desc()))
    return render_template("dev/journal_emails.html", entrees=entrees, filtre_statut=statut)


@dev_bp.route("/parametres", methods=["GET", "POST"])
@login_required
@roles_required("fondateur", "administrateur_general", module="parametres_ecole")
def parametres():
    from app.models.parametre import ParametreEtablissement
    from app.models.ecole import Ecole
    from app.services.tenant import ecole_courante
    from app.services.images_ecole import lire_image_televersee

    parametre = ParametreEtablissement.get()
    ecole = ecole_courante()

    if request.method == "POST":
        erreurs = []
        nom = request.form.get("nom", "").strip()
        sigle = request.form.get("sigle", "").strip()
        prefixe = request.form.get("prefixe_matricule", "").strip().upper()
        if not nom or not sigle or not prefixe:
            erreurs.append("Le nom, le sigle et le préfixe des matricules sont obligatoires.")
        elif Ecole.query.filter(Ecole.prefixe_matricule == prefixe, Ecole.id != ecole.id).first():
            erreurs.append(f"Le préfixe {prefixe} est déjà utilisé par un autre établissement.")
        images = {}
        for champ in ("logo", "filigrane"):
            contenu, info = lire_image_televersee(request.files.get(champ))
            if contenu:
                images[champ] = (contenu, info)
            elif info:
                erreurs.append(f"{champ.capitalize()} : {info}")
        from app.services.signature_ecole import nettoyer_image
        signatures = {}
        for champ in ("signature", "cachet"):
            contenu, erreur = nettoyer_image(request.files.get(champ))
            if contenu:
                signatures[champ] = contenu
            elif erreur:
                erreurs.append(f"{champ.capitalize()} : {erreur}")
        from app.services.accueil_ecole import verifier_lien
        from app.services.numeros import verifier_numero
        reseaux = {}
        for champ, libelle in (("lien_facebook", "Facebook"), ("lien_linkedin", "LinkedIn"), ("site_web", "Site web")):
            reseaux[champ], erreur = verifier_lien(champ, request.form.get(champ))
            if erreur:
                erreurs.append(f"{libelle} : {erreur}.")
        reseaux["whatsapp"], erreur = verifier_numero(request.form.get("whatsapp"))
        if erreur:
            erreurs.append(f"WhatsApp de l'école : {erreur}")
        from app.services.theme import lire_couleurs_formulaire
        couleurs, erreurs_couleurs = lire_couleurs_formulaire(request.form)
        erreurs += erreurs_couleurs
        if erreurs:
            for e in erreurs:
                flash(e, "error")
            return render_template("dev/parametres.html", parametre=parametre, etab=ecole, images_signature=_images_signature(ecole), modeles_bulletin=_modeles_bulletin(), **_signataires_gabarit(parametre))

        prefixe_change = bool(ecole.prefixe_matricule) and ecole.prefixe_matricule != prefixe
        ecole.nom, ecole.sigle, ecole.prefixe_matricule = nom, sigle, prefixe
        ecole.ville = request.form.get("ville", "").strip() or None
        ecole.pays = request.form.get("pays", "").strip() or None
        ecole.slogan = request.form.get("slogan", "").strip() or None
        for champ, valeur in reseaux.items():
            setattr(ecole, champ, valeur or None)
        ecole.nom_arabe = request.form.get("nom_arabe", "").strip() or None
        ecole.ville_arabe = request.form.get("ville_arabe", "").strip() or None
        parametre.documents_bilingues = request.form.get("documents_bilingues") == "on"
        ecole.couleur_theme, ecole.couleur_accent = couleurs["couleur_theme"], couleurs["couleur_accent"]
        ecole.double_authentification = request.form.get("double_authentification") == "on"
        for champ, (contenu, mime) in images.items():
            setattr(ecole, champ, contenu)
            setattr(ecole, f"{champ}_mime", mime)
        for champ in ("signature", "cachet"):
            if champ in signatures:
                setattr(ecole, champ, signatures[champ])
            elif request.form.get(f"retirer_{champ}") == "on":
                setattr(ecole, champ, None)
        parametre.signature_imprimee = request.form.get("signature_imprimee") == "on"
        from app.services.modele_bulletin import MODELES
        modele = request.form.get("modele_bulletin")
        parametre.modele_bulletin = modele if modele in MODELES else None
        for champ in ("delegation_provinciale", "inspection_departementale", "delegation_arabe",
                      "inspection_arabe", "email_documents", "directeur_primaire"):
            setattr(parametre, champ, request.form.get(champ, "").strip() or None)
        parametre.nom_directeur = request.form.get("nom_directeur", "").strip() or None
        parametre.titre_directeur = request.form.get("titre_directeur", "").strip() or "Directeur"
        genre = request.form.get("genre_directeur", "M")
        parametre.genre_directeur = genre if genre in ("M", "F") else "M"
        import json
        from app.services.documents_officiels import TYPES_SIGNATAIRE
        propres = {}
        for type_doc in TYPES_SIGNATAIRE:
            nom = request.form.get(f"signataire_{type_doc}_nom", "").strip()
            qualite = request.form.get(f"signataire_{type_doc}_qualite", "").strip()
            if nom or qualite:
                genre_doc = request.form.get(f"signataire_{type_doc}_genre", "")
                propres[type_doc] = {"nom": nom[:120], "qualite": qualite[:120], "genre": genre_doc if genre_doc in ("M", "F") else ""}
        parametre.signataires_json = json.dumps(propres, ensure_ascii=False) if propres else None
        from datetime import datetime as _dt
        for echeance in ("inscription", "tranche_1", "tranche_2"):
            saisie = request.form.get(f"date_limite_{echeance}", "")
            try:
                setattr(parametre, f"date_limite_{echeance}", _dt.strptime(saisie, "%Y-%m-%d").date() if saisie else None)
            except ValueError:
                pass
        journaliser("modification_parametres_etablissement", details=ecole.nom, cible_type="Ecole", cible_id=ecole.id)
        flash("Paramètres enregistrés.", "info")
        # Les matricules déjà attribués suivent le préfixe : à chaque
        # changement, et aussi s'il en reste d'un ancien préfixe.
        from app.services import matricules as service_matricules
        db.session.commit()
        if prefixe_change or service_matricules.hors_prefixe():
            # Jamais de renumérotation silencieuse : la direction voit
            # d'abord les changements proposés, classe par classe, puis
            # confirme (incident du 10/12/2026).
            flash("Des matricules portent encore un ancien préfixe. Vérifiez les changements proposés puis confirmez-les.", "info")
            return redirect(url_for("dev.matricules"))
        return redirect(url_for("dev.parametres"))

    return render_template("dev/parametres.html", parametre=parametre, etab=ecole, images_signature=_images_signature(ecole), modeles_bulletin=_modeles_bulletin(), **_signataires_gabarit(parametre))


def _signataires_gabarit(parametre):
    from app.services.documents_officiels import TYPES_SIGNATAIRE, signataires_par_type
    return {"types_signataire": TYPES_SIGNATAIRE, "signataires_propres": signataires_par_type(parametre)}


def _mettre_les_matricules_a_jour(ecole):
    """Toutes les classes d'un coup (sans commit). Affiche le résultat."""
    from app.services import matricules as service

    nombre, erreurs = service.appliquer_partout()
    if erreurs:
        for erreur in erreurs[:8]:
            flash(erreur, "error")
        flash("Les matricules n'ont pas été changés.", "error")
    elif nombre:
        journaliser("correction_matricules", details=f"Toutes les classes : {nombre} matricule(s) changé(s)",
                    cible_type="Ecole", cible_id=ecole.id)
        flash(f"{nombre} matricule(s) mis à jour dans toutes les classes. Les élèves se connectent désormais avec leur nouveau matricule.", "info")
    else:
        flash("Aucun matricule à changer.", "info")


@dev_bp.route("/matricules/tout", methods=["POST"])
@login_required
@roles_required("fondateur", "administrateur_general", module="parametres_ecole")
def matricules_tout():
    from app.services.tenant import ecole_courante

    _mettre_les_matricules_a_jour(ecole_courante())
    db.session.commit()
    return redirect(url_for("dev.matricules"))


def _modeles_bulletin():
    from app.services.modele_bulletin import MODELES
    return MODELES


def _images_signature(ecole):
    return {"signature": bool(ecole and ecole.signature), "cachet": bool(ecole and ecole.cachet)}


@dev_bp.route("/parametres/<any(signature, cachet):image>")
@login_required
@roles_required("fondateur", "administrateur_general", module="parametres_ecole")
def image_signature(image):
    """Aperçu de la signature ou du cachet - réservé à ceux qui règlent
    l'établissement : ces images ne sont servies nulle part ailleurs."""
    from flask import Response, abort
    from app.services.tenant import ecole_courante

    ecole = ecole_courante()
    contenu = getattr(ecole, image, None) if ecole else None
    if not contenu:
        abort(404)
    reponse = Response(contenu, mimetype="image/png")
    reponse.headers["Cache-Control"] = "private, no-store"
    return reponse


@dev_bp.route("/matricules")
@login_required
@roles_required("fondateur", "administrateur_general", module="parametres_ecole")
def matricules():
    """Classes de l'école, avec le nombre de matricules à remettre en ordre."""
    from app.models.classe import Classe
    from app.models.eleve import Eleve
    from app.services import matricules as service

    classes = Classe.query.order_by(Classe.annee_scolaire.desc(), Classe.niveau, Classe.nom).all()
    lignes = []
    for classe in classes:
        effectif = Eleve.query.filter_by(classe_id=classe.id).count()
        if effectif:
            lignes.append((classe, effectif, service.a_corriger(classe)))
    return render_template("dev/matricules.html", lignes=lignes, prefixe=service.prefixe_de_l_ecole())


@dev_bp.route("/matricules/<int:classe_id>", methods=["GET", "POST"])
@login_required
@roles_required("fondateur", "administrateur_general", module="parametres_ecole")
def matricules_classe(classe_id):
    """Remise en ordre des matricules d'une classe : préfixe de l'école,
    numéro conservé (ordre d'inscription), chaque matricule modifiable avant d'enregistrer."""
    from app.models.classe import Classe
    from app.services import matricules as service

    classe = db.get_or_404(Classe, classe_id)
    lignes = service.proposition(classe)
    saisie = {}
    if request.method == "POST":
        saisie = {eleve.id: service.normaliser(request.form.get(f"matricule_{eleve.id}")) for eleve, _ in lignes}
        nombre, erreurs = service.appliquer(classe, saisie)
        if erreurs:
            db.session.rollback()
            for erreur in erreurs[:8]:
                flash(erreur, "error")
            lignes = service.proposition(classe)
        else:
            if nombre:
                journaliser("correction_matricules", details=f"{classe.nom} {classe.annee_scolaire} : {nombre} matricule(s) changé(s)",
                            cible_type="Classe", cible_id=classe.id)
            db.session.commit()
            flash(f"{nombre} matricule(s) changé(s) en {classe.nom}." if nombre else "Aucun matricule à changer.", "info")
            return redirect(url_for("dev.matricules"))
    return render_template(
        "dev/matricules_classe.html", classe=classe, lignes=lignes, saisie=saisie,
        longueur=service.LONGUEUR_MAX, debut=service.debut_de_la_classe(classe),
    )
