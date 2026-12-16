from flask import render_template, redirect, url_for, flash, request, abort, current_app
from flask_login import login_required, current_user
from datetime import datetime

from app import limiter
from app.extensions import db
from app.main import main_bp
from app.models.user import ROLES_DIRECTION, ROLES_PERSONNEL
from app.models.eleve import Eleve
from app.models.telephone import NumeroTelephone, OPERATEURS_TCHAD
from app.utils import mot_de_passe_courant, normaliser_numero_tchad
from app.services.guides import guides_pour, guide_pour, DESCRIPTION_PLATEFORME
from app.services.temps import maintenant
from app.services.tableau_de_bord import donnees_tableau_de_bord
from app.calendrier.routes import prochains_evenements


def _modules_pour(role):
    """Construit la liste des cartes du tableau de bord selon le rôle."""
    modules = []

    if role in ROLES_DIRECTION or role in ["secretaire"]:
        modules.append({"label": "Classes", "endpoint": "classes.liste",
                         "description": "Créer et consulter les classes."})
        modules.append({"label": "Élèves", "endpoint": "eleves.liste",
                         "description": "Inscriptions, dossiers, passages de classe."})
        modules.append({"label": "Tests de niveau", "endpoint": "tests_niveau.liste",
                         "description": "Admissions à évaluer."})

    if role in ROLES_DIRECTION or role in ["responsable_pedagogique"]:
        modules.append({"label": "Enseignants", "endpoint": "enseignants.liste",
                         "description": "Profils et affectations."})
        modules.append({"label": "Suivi des cours", "endpoint": "suivi_cours.tableau",
                         "description": "Avancement des programmes par classe."})
        modules.append({"label": "Alertes", "endpoint": "alertes.tableau",
                         "description": "Absences répétées et moyennes faibles."})

    if role == "enseignant":
        modules.append({"label": "Mon emploi du temps", "endpoint": "emploi_du_temps.moi",
                         "description": "Mes créneaux de cours."})
        modules.append({"label": "Classes", "endpoint": "classes.liste",
                         "description": "Voir les classes et accéder à la saisie de notes."})

    if role in ROLES_DIRECTION or role in ["comptable"]:
        modules.append({"label": "Scolarité", "endpoint": "finances.liste", "groupe": "Finances",
                         "description": "Frais dus, paiements, soldes par élève."})
        modules.append({"label": "Caisse", "endpoint": "caisse.liste", "groupe": "Finances",
                         "description": "Recettes et dépenses générales de l'école."})
        modules.append({"label": "Salaires", "endpoint": "salaires.liste", "groupe": "Finances",
                         "description": "Journal de paie du personnel."})

    if role in ["fondateur", "administrateur_general", "directeur_primaire", "directeur_college", "comptable"]:
        modules.append({"label": "Statistiques", "endpoint": "statistiques.tableau",
                         "description": "Effectifs, recouvrement, indicateurs de l'école."})

    if role in ROLES_DIRECTION or role in ["secretaire"]:
        modules.append({"label": "Demandes de comptes", "endpoint": "secretariat.demandes",
                         "description": "Approuver ou refuser les inscriptions en attente."})

    from app.services.permissions import role_a_acces
    if role != "developpeur" and role_a_acces(role, "gestion_roles", []):
        modules.append({"label": "Rôles des comptes", "endpoint": "dev.utilisateurs",
                         "description": "Attribuer un rôle à un compte."})

    modules.append({"label": "Bibliothèque", "endpoint": "bibliotheque.liste",
                     "description": "Livres, cours et exercices numériques."})
    modules.append({"label": "Annonces", "endpoint": "communication.liste",
                     "description": "Communications internes."})
    modules.append({"label": "Assistant", "endpoint": "assistant.index",
                     "description": "Réponses rapides sur les données de l'école."})

    if role == "developpeur":
        # Accès complet : toutes les cartes, direction comme personnel.
        modules.append({"label": "Classes", "endpoint": "classes.liste", "description": "Créer et consulter les classes."})
        modules.append({"label": "Élèves", "endpoint": "eleves.liste", "description": "Inscriptions, dossiers, passages de classe."})
        modules.append({"label": "Tests de niveau", "endpoint": "tests_niveau.liste", "description": "Admissions à évaluer."})
        modules.append({"label": "Enseignants", "endpoint": "enseignants.liste", "description": "Profils et affectations."})
        modules.append({"label": "Suivi des cours", "endpoint": "suivi_cours.tableau", "description": "Avancement des programmes par classe."})
        modules.append({"label": "Alertes", "endpoint": "alertes.tableau", "description": "Absences répétées et moyennes faibles."})
        modules.append({"label": "Scolarité", "endpoint": "finances.liste", "groupe": "Finances", "description": "Frais dus, paiements, soldes par élève."})
        modules.append({"label": "Caisse", "endpoint": "caisse.liste", "groupe": "Finances", "description": "Recettes et dépenses générales de l'école."})
        modules.append({"label": "Salaires", "endpoint": "salaires.liste", "groupe": "Finances", "description": "Journal de paie du personnel."})
        modules.append({"label": "Statistiques", "endpoint": "statistiques.tableau", "description": "Effectifs, recouvrement, indicateurs de l'école."})
        modules.append({"label": "Demandes de comptes", "endpoint": "secretariat.demandes", "description": "Approuver ou refuser les inscriptions en attente."})
        modules.insert(0, {"label": "Espace développeur", "endpoint": "dev.utilisateurs",
                            "description": "Attribuer les rôles et gérer les comptes."})

    return modules


def _cartes_enfants(enfants):
    """Pour chaque enfant : solde de la scolarité, absences non
    justifiées de l'année et prochains devoirs - de quoi voir d'un coup
    d'œil ce qui demande attention."""
    from app.models.absence import Absence
    from app.models.cahier_textes import SeanceCahier
    from app.services.alertes import requete_absences_de_l_annee
    from app.services.paiements import resume_paiements
    from app.services.temps import aujourd_hui

    cartes = []
    for e in enfants:
        resume = resume_paiements(e)
        devoirs = (
            SeanceCahier.query.filter(SeanceCahier.classe_id == e.classe_id, SeanceCahier.devoir.isnot(None),
                                      SeanceCahier.date_rendu >= aujourd_hui())
            .order_by(SeanceCahier.date_rendu).limit(3).all()
        )
        cartes.append({
            "eleve": e, "solde": resume["solde"], "retard": resume["retard"],
            "frais_fixes": resume["du"] > 0,
            "absences": requete_absences_de_l_annee().filter(Absence.eleve_id == e.id).count(), "devoirs": devoirs,
        })
    return cartes


def _dernieres_annonces():
    from app.models.annonce import Annonce
    from app.communication.routes import _peut_lire

    recentes = Annonce.query.order_by(Annonce.date_publication.desc()).limit(15).all()
    return [a for a in recentes if _peut_lire(a)][:3]


@main_bp.route("/")
def index():
    if not current_user.is_authenticated:
        # L'accueil général : on oublie l'école dont le lien a été suivi.
        from app.services.liens_ecole import retenir_ecole_d_accueil
        retenir_ecole_d_accueil(None)
        return render_template("main/accueil_public.html")

    user = current_user
    modules = _modules_pour(user.role)

    mon_dossier_eleve = None
    if user.role == "eleve":
        mon_dossier_eleve = Eleve.query.filter_by(user_id=user.id, actif=True).first()

    # Tout compte peut avoir des enfants liés (tout le personnel peut
    # être parent, décision de la direction, sept. 2026) - pas seulement
    # le rôle "parent". On affiche la section "Mes enfants" dès qu'il y
    # en a, en plus de l'espace propre au rôle.
    enfants = sorted((e for e in user.enfants if e.actif), key=lambda e: e.nom_complet)
    cartes_enfants = _cartes_enfants(enfants)

    # Rappel de sauvegarde - seulement visible pour ceux qui ont
    # réellement le droit d'en déclencher une (respecte la matrice de
    # permissions, pas une liste de rôles fixe - sept. 2026).
    alerte_sauvegarde = None
    from app.services.permissions import role_a_acces
    if role_a_acces(user.role, "sauvegarde", []):
        from app.models.journal import JournalAction
        derniere = (
            JournalAction.query.filter_by(action="sauvegarde_exportee")
            .order_by(JournalAction.date_action.desc()).first()
        )
        jours_limite = 14
        if derniere is None:
            alerte_sauvegarde = "Aucune sauvegarde n'a encore été téléchargée."
        else:
            jours_ecoules = (maintenant() - derniere.date_action).days
            if jours_ecoules >= jours_limite:
                alerte_sauvegarde = f"Dernière sauvegarde téléchargée il y a {jours_ecoules} jours."

    return render_template(
        "main/index.html",
        user=user,
        modules=modules,
        enfants=enfants,
        cartes_enfants=cartes_enfants,
        dernieres_annonces=_dernieres_annonces() if (enfants or user.role in ("eleve", "parent")) else [],
        dossier_eleve=mon_dossier_eleve,
        est_personnel=user.role in ROLES_PERSONNEL,
        est_direction=user.role in ROLES_DIRECTION,
        alerte_sauvegarde=alerte_sauvegarde,
        description_plateforme=DESCRIPTION_PLATEFORME,
        tableau=donnees_tableau_de_bord(user),
        aujourd_hui=maintenant().date(),
        prochains_evenements=prochains_evenements(),
        mes_classes=_classes_de_l_enseignant(user),
        echeances_cours=_echeances_cours(user, enfants),
    )


def _echeances_cours(user, enfants):
    """Devoirs et quiz en ligne à rendre dans les deux semaines."""
    if user.role not in ("eleve", "enseignant") and not enfants:
        return []
    from app.services.cours_en_ligne import echeances_a_venir
    try:
        return echeances_a_venir(14)[:6]
    except Exception:
        return []


def _classes_de_l_enseignant(user):
    """Classes et matières d'un enseignant, pour son tableau de bord : il
    n'y voyait qu'un texte de présentation (audit, déc. 2026)."""
    if user.role != "enseignant" or not user.profil_enseignant:
        return None
    par_classe = {}
    for a in user.profil_enseignant.affectations:
        if a.classe is None:
            continue
        par_classe.setdefault(a.classe, []).append(getattr(a, "matiere", None))
    return sorted(
        ({"classe": c, "matieres": sorted({m for m in mats if m})} for c, mats in par_classe.items()),
        key=lambda l: (l["classe"].niveau or 0, l["classe"].nom),
    )


@main_bp.route("/recherche")
@login_required
def recherche():
    """Recherche par nom dans tout ce que le compte a le droit de voir :
    élèves, enseignants, comptes."""
    from app.models.classe import Classe
    from app.models.enseignant import Enseignant
    from app.models.user import User
    from app.services.cycles import cycle_du_role, filtrer_par_cycle
    from app.services.permissions import role_a_acces

    role = current_user.role
    direction = ["directeur_primaire", "directeur_college", "fondateur", "administrateur_general"]
    voit_eleves = role == "enseignant" or role_a_acces(role, "classes", ["secretaire"] + direction)
    voit_enseignants = role_a_acces(role, "enseignants", direction + ["responsable_pedagogique"])
    voit_comptes = role_a_acces(role, "gestion_roles", ["developpeur"])
    if not (voit_eleves or voit_enseignants or voit_comptes):
        abort(403)

    terme = request.args.get("q", "").strip()
    eleves = enseignants = comptes = []
    if len(terme) >= 2:
        motif = f"%{terme}%"
        if voit_eleves:
            du_cycle = [c.id for c in filtrer_par_cycle(Classe.query.all(), cycle_du_role(role))]
            if role == "enseignant":
                from app.services.suivi_eleve import classes_de_l_enseignant
                du_cycle = list(classes_de_l_enseignant())
            eleves = (
                Eleve.query.filter(Eleve.actif.is_(True), Eleve.classe_id.in_(du_cycle))
                .filter(db.or_(Eleve.nom_complet.ilike(motif), Eleve.matricule.ilike(motif)))
                .order_by(Eleve.nom_complet).limit(30).all()
            )
        if voit_enseignants:
            enseignants = (
                Enseignant.query.join(User, Enseignant.user_id == User.id)
                .filter(User.nom_complet.ilike(motif)).order_by(User.nom_complet).limit(15).all()
            )
        if voit_comptes:
            comptes = (
                User.query.filter(db.or_(User.nom_complet.ilike(motif), User.email.ilike(motif)))
                .order_by(User.nom_complet).limit(15).all()
            )
    return render_template(
        "main/recherche.html", terme=terme, eleves=eleves, enseignants=enseignants, comptes=comptes,
        voit_finances=role_a_acces(role, "finances", ["comptable", "fondateur", "administrateur_general"]),
    )


@main_bp.route("/a-propos")
def a_propos():
    """Page publique « À propos » : ce qu'est la plateforme, ses
    engagements, les droits d'auteur. Liée depuis le pied de chaque page."""
    return render_template(
        "main/a_propos.html", description=DESCRIPTION_PLATEFORME,
        email_contact=current_app.config.get("PLATEFORME_EMAIL_SUPPORT"),
    )


@main_bp.route("/aide")
@login_required
def aide():
    """Tous les guides du compte, regroupés (ils ne sont plus sur le
    tableau de bord, déc. 2026)."""
    return render_template("main/aide.html", guides=guides_pour(current_user))


@main_bp.route("/guide/<cle>")
@login_required
def guide(cle):
    """Guide d'utilisation d'un module - seulement ceux des modules
    auxquels le compte a accès."""
    fiche = guide_pour(current_user, cle)
    if fiche is None:
        abort(404)
    return render_template("main/guide.html", guide=fiche)


@main_bp.route("/profil")
@login_required
def profil():
    numeros = NumeroTelephone.query.filter_by(user_id=current_user.id).all()
    from app.services import totp
    return render_template(
        "main/profil.html", numeros=numeros, operateurs=OPERATEURS_TCHAD,
        application_proposee=totp.proposee_a(current_user), application_active=totp.active(current_user),
    )


@main_bp.route("/profil/double-verification", methods=["GET", "POST"])
@login_required
@limiter.limit("10 per minute", methods=["POST"])
def double_verification():
    """Activer, confirmer ou retirer la double vérification par
    application (services/totp.py)."""
    from app.services import totp
    from app.services.journal import journaliser
    from app.services.verification import qr_code_data_uri

    if not totp.proposee_a(current_user):
        abort(403)
    user = current_user._get_current_object()
    if request.method == "POST":
        action = request.form.get("action")
        if action in ("preparer", "retirer") and not user.verifier_mot_de_passe(request.form.get("mot_de_passe", "")):
            flash("Le mot de passe actuel est incorrect.", "error")
        elif action == "preparer":
            totp.preparer(user)
            db.session.commit()
        elif action == "retirer":
            totp.retirer(user)
            journaliser("double_verification_retiree", cible_type="User", cible_id=user.id)
            db.session.commit()
            flash("Double vérification par application retirée.", "info")
            return redirect(url_for("main.profil"))
        elif action == "confirmer" and user.totp_secret and not user.totp_actif:
            if totp.verifier(user, request.form.get("code", "")):
                user.totp_actif = True
                journaliser("double_verification_activee", cible_type="User", cible_id=user.id)
                db.session.commit()
                flash("Double vérification activée : le code de l'application sera demandé à chaque connexion.", "info")
                return redirect(url_for("main.profil"))
            flash("Code invalide ou expiré.", "error")
        return redirect(url_for("main.double_verification"))

    secret = None if user.totp_actif else totp.secret_de(user)
    return render_template(
        "main/double_verification.html", active=totp.active(user),
        secret=totp.secret_lisible(secret) if secret else None,
        qr=qr_code_data_uri(totp.adresse_otpauth(user, secret)) if secret else None,
    )


@main_bp.route("/mot-de-passe-provisoire", methods=["GET", "POST"])
@login_required
@limiter.limit("10 per minute", methods=["POST"])
def mot_de_passe_provisoire():
    """Première connexion avec le mot de passe provisoire donné par
    l'administration : le compte ne sert à rien d'autre tant que
    l'utilisateur n'a pas choisi le sien."""
    if not current_user.mot_de_passe_provisoire:
        return redirect(url_for("main.index"))
    if request.method == "POST":
        nouveau = request.form.get("nouveau_mot_de_passe", "")
        confirmation = request.form.get("confirmation", "")
        if len(nouveau) < 8:
            flash("Le nouveau mot de passe doit faire au moins 8 caractères.", "error")
        elif mot_de_passe_courant(nouveau):
            flash("Ce mot de passe est trop courant : choisissez-en un plus difficile à deviner.", "error")
        elif nouveau != confirmation:
            flash("Les deux saisies du nouveau mot de passe ne correspondent pas.", "error")
        elif current_user.verifier_mot_de_passe(nouveau):
            flash("Choisissez un mot de passe différent du mot de passe provisoire.", "error")
        else:
            from app.services.journal import journaliser
            from flask_login import login_user
            current_user.set_mot_de_passe(nouveau)
            current_user.mot_de_passe_provisoire = False
            journaliser("changement_mot_de_passe", cible_type="User", cible_id=current_user.id)
            db.session.commit()
            login_user(current_user._get_current_object())
            flash("Mot de passe enregistré. Bienvenue !", "info")
            return redirect(url_for("main.index"))
    return render_template("main/mot_de_passe_provisoire.html")


@main_bp.route("/profil/mot-de-passe", methods=["POST"])
@login_required
def changer_mot_de_passe():
    actuel = request.form.get("mot_de_passe_actuel", "")
    nouveau = request.form.get("nouveau_mot_de_passe", "")
    confirmation = request.form.get("confirmation", "")
    if not current_user.verifier_mot_de_passe(actuel):
        flash("Le mot de passe actuel est incorrect.", "error")
    elif len(nouveau) < 8:
        flash("Le nouveau mot de passe doit faire au moins 8 caractères.", "error")
    elif mot_de_passe_courant(nouveau):
        flash("Ce mot de passe est trop courant : choisissez-en un plus difficile à deviner.", "error")
    elif nouveau != confirmation:
        flash("Les deux saisies du nouveau mot de passe ne correspondent pas.", "error")
    elif nouveau == actuel:
        flash("Le nouveau mot de passe doit être différent de l'actuel.", "error")
    else:
        from app.services.journal import journaliser
        from flask_login import login_user
        current_user.set_mot_de_passe(nouveau)
        journaliser("changement_mot_de_passe", cible_type="User", cible_id=current_user.id)
        db.session.commit()
        # Les autres appareils sont déconnectés ; celui-ci reste connecté.
        login_user(current_user._get_current_object())
        flash("Mot de passe modifié. Vos autres appareils ont été déconnectés.", "info")
    return redirect(url_for("main.profil"))


@main_bp.route("/profil/genre", methods=["POST"])
@login_required
def modifier_genre():
    genre = request.form.get("genre")
    if genre in ("M", "F"):
        current_user.genre = genre
        db.session.commit()
        flash("Genre enregistré.", "info")
    return redirect(url_for("main.profil"))


@main_bp.route("/profil/numero/ajouter", methods=["POST"])
@login_required
def ajouter_numero():
    saisie = request.form.get("numero", "")
    operateur = request.form.get("operateur")
    libelle = request.form.get("libelle", "").strip()

    numero_normalise = normaliser_numero_tchad(saisie)
    if not numero_normalise:
        flash("Numéro invalide - un mobile tchadien a 8 chiffres et commence par 6 ou 9 (ex. 66 12 34 56).", "error")
        return redirect(url_for("main.profil"))

    if operateur not in dict(OPERATEURS_TCHAD):
        flash("Merci de choisir l'opérateur.", "error")
        return redirect(url_for("main.profil"))

    db.session.add(NumeroTelephone(
        user_id=current_user.id, numero=numero_normalise, operateur=operateur, libelle=libelle or None,
    ))
    db.session.commit()
    flash("Numéro ajouté.", "info")
    return redirect(url_for("main.profil"))


@main_bp.route("/profil/numero/<int:numero_id>/supprimer", methods=["POST"])
@login_required
def supprimer_numero(numero_id):
    numero = db.get_or_404(NumeroTelephone, numero_id)
    if numero.user_id != current_user.id:
        from flask import abort
        abort(403)
    db.session.delete(numero)
    db.session.commit()
    flash("Numéro supprimé.", "info")
    return redirect(url_for("main.profil"))


def _ecole_du_lien(identifiant):
    from flask import abort
    from app.services.liens_ecole import ecole_par_identifiant

    return ecole_par_identifiant(identifiant.lower()) or abort(404)


@main_bp.route("/e/<identifiant>")
def page_ecole(identifiant):
    """Page d'entrée propre à une école : son nom, son logo, ses couleurs.
    Les pages publiques suivantes (connexion, création de compte) gardent
    cet habillage."""
    from flask import redirect, url_for
    from app.services.liens_ecole import retenir_ecole_d_accueil

    etab = _ecole_du_lien(identifiant)
    if identifiant != etab.identifiant:  # majuscules dans l'adresse tapée
        return redirect(url_for("main.page_ecole", identifiant=etab.identifiant))
    if current_user.is_authenticated:
        return redirect(url_for("main.index"))
    retenir_ecole_d_accueil(etab)
    from app.services import accueil_ecole
    return render_template("main/page_ecole.html", etab=etab, position=accueil_ecole.position(etab),
                           reseaux=accueil_ecole.liens(etab))


@main_bp.route("/e/<identifiant>/logo")
def logo_ecole_public(identifiant):
    """Le logo se voit avant la connexion : il est public, comme sur un
    papier à en-tête. (Le filigrane, lui, reste réservé aux comptes.)"""
    from flask import Response, abort

    etab = _ecole_du_lien(identifiant)
    if not etab.logo:
        abort(404)
    from app.services.images_ecole import type_image_sur
    reponse = Response(etab.logo, mimetype=type_image_sur(etab.logo_mime))
    reponse.headers["Cache-Control"] = "public, max-age=3600"
    return _image_protegee(reponse)


@main_bp.route("/e/<identifiant>/pre-inscription")
def preinscription_ecole(identifiant):
    from flask import redirect, url_for

    etab = _ecole_du_lien(identifiant)
    return redirect(url_for("preinscriptions.demande", ecole_id=etab.id))


@main_bp.route("/etablissement/<any(logo, filigrane):image>")
@login_required
def image_ecole(image):
    """Logo ou filigrane de l'école courante (stockés en base)."""
    from flask import Response, abort
    from app.services.tenant import ecole_courante

    ecole = ecole_courante()
    contenu = getattr(ecole, image, None) if ecole else None
    if not contenu:
        abort(404)
    from app.services.images_ecole import type_image_sur
    reponse = Response(contenu, mimetype=type_image_sur(getattr(ecole, f"{image}_mime")))
    reponse.headers["Cache-Control"] = "private, max-age=3600"
    return _image_protegee(reponse)


def _image_protegee(reponse):
    """Un logo s'affiche dans les pages de l'application, mais ne s'ouvre
    pas seul à son adresse et ne s'affiche pas depuis un autre site."""
    if request.headers.get("Sec-Fetch-Dest") == "document" or request.headers.get("Sec-Fetch-Site") == "cross-site":
        abort(403)
    reponse.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    return reponse


@main_bp.route("/verifier", methods=["GET", "POST"])
@limiter.limit("30 per minute")
def verifier_formulaire():
    """Page publique : saisir à la main le code imprimé sous le QR code."""
    from app.services.verification import normaliser_code

    if request.method == "POST":
        code = normaliser_code(request.form.get("code"))
        if code:
            return redirect(url_for("main.verifier", code=code))
        flash("Ce code n'a pas le bon format. Il compte 12 caractères, par exemple K7QF-3M9X-PA2D.", "error")
    return render_template("main/verifier.html", document=None, recherche=False)


@main_bp.route("/verifier/<code>")
@limiter.limit("30 per minute")
def verifier(code):
    """Page publique ouverte par le QR code d'un document officiel. Elle
    n'affiche que ce qui figure déjà sur le papier."""
    from sqlalchemy import select
    from app.models.ecole import Ecole
    from app.services.verification import trouver

    document = trouver(code)
    ecole = None
    if document:
        ecole = db.session.execute(
            select(Ecole).where(Ecole.id == document.ecole_id).execution_options(tous_etablissements=True)
        ).scalar_one_or_none()
    reponse = render_template("main/verifier.html", document=document, ecole_emettrice=ecole, recherche=True, code=code)
    # Jamais indexée par les moteurs de recherche : elle contient des noms d'élèves.
    return reponse, (200 if document else 404), {"X-Robots-Tag": "noindex, nofollow"}


@main_bp.route("/langue/<code>")
def changer_langue(code):
    """Bouton FR / ع : retenu sur le compte (et dans la session pour une
    personne non connectée), puis retour à la page d'où l'on vient."""
    from urllib.parse import urlparse
    from flask import session
    from app.services.langues import LANGUES

    if code not in LANGUES:
        abort(404)
    session["langue"] = code
    request.environ.pop("toumai.langue", None)
    if current_user.is_authenticated and current_user.langue != code:
        current_user.langue = code
        db.session.commit()
    retour = request.referrer or ""
    cible = urlparse(retour)
    chemin = cible.path or "/"
    # « //autre-site » serait suivi comme une adresse externe.
    if not retour or (cible.netloc and cible.netloc != request.host) or not chemin.startswith("/") or chemin.startswith("//"):
        return redirect(url_for("main.index"))
    return redirect(chemin + (f"?{cible.query}" if cible.query else ""))


# --- Application installable (oct. 2026) --------------------------------------
# Le site s'installe sur le téléphone comme une application (icône sur
# l'écran d'accueil, plein écran) et garde une copie des pages consultées
# pour les relire sans connexion. Aucun magasin d'applications.

FICHIERS_A_PRECHARGER = (
    "css/style.css", "js/application.js", "js/recherche-nom.js",
    "fonts/nunito-sans.woff2", "fonts/poppins-600.woff2", "fonts/poppins-700.woff2", "fonts/noto-sans-arabic.woff2",
    "images/application/icone-192.png",
)


def _manifeste(etab=None):
    """Fiche de l'application installable. Avec une école : son nom, sa
    couleur et son logo comme icône ; sinon ceux de la plateforme."""
    from flask import current_app, jsonify
    from app.services.icones_ecole import empreinte_logo, nom_court
    from app.services.langues import langue_courante

    statique = lambda fichier: url_for("static", filename=f"images/application/{fichier}")  # noqa: E731
    icones = [
        {"src": statique("icone-192.png"), "sizes": "192x192", "type": "image/png"},
        {"src": statique("icone-512.png"), "sizes": "512x512", "type": "image/png"},
        {"src": statique("icone-masquable-512.png"), "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
    ]
    nom = current_app.config.get("PLATEFORME_NOM", "Toumaï Edu School")
    court, depart, couleur = "Toumaï", url_for("main.index") + "?source=application", "#0F5FA6"
    if etab is not None:
        nom, court = etab.nom, nom_court(etab)
        depart = url_for("main.page_ecole", identifiant=etab.identifiant) + "?source=application"
        couleur = etab.couleur_theme or couleur
        if etab.logo:
            v = empreinte_logo(etab)
            de_l_ecole = lambda **k: url_for("main.icone_ecole_public", identifiant=etab.identifiant, v=v, **k)  # noqa: E731
            icones = [
                {"src": de_l_ecole(taille=192), "sizes": "192x192", "type": "image/png"},
                {"src": de_l_ecole(taille=512), "sizes": "512x512", "type": "image/png"},
                {"src": de_l_ecole(taille=512, masquable=1), "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
            ]
    reponse = jsonify({
        "name": nom,
        "short_name": court,
        "description": "Gestion scolaire : élèves, notes, paiements, absences.",
        "lang": langue_courante(),
        "dir": "rtl" if langue_courante() == "ar" else "ltr",
        "id": depart.split("?")[0],
        "start_url": depart,
        "scope": "/",
        "display": "standalone",
        "background_color": "#F4F1EA",
        "theme_color": couleur,
        "icons": icones,
    })
    reponse.mimetype = "application/manifest+json"
    return reponse


@main_bp.route("/manifest.webmanifest")
def manifeste():
    return _manifeste()


@main_bp.route("/e/<identifiant>/manifest.webmanifest")
def manifeste_ecole(identifiant):
    """L'école est dans l'adresse, pas dans la session : le navigateur
    lit ce fichier sans envoyer le cookie de connexion."""
    return _manifeste(_ecole_du_lien(identifiant))


@main_bp.route("/e/<identifiant>/icone-<int:taille>.png")
def icone_ecole_public(identifiant, taille):
    """Icône carrée tirée du logo de l'école (écran d'accueil du téléphone)."""
    from flask import Response, abort
    from app.services.icones_ecole import icone_ecole

    contenu = icone_ecole(_ecole_du_lien(identifiant), taille, masquable=request.args.get("masquable") == "1")
    if contenu is None:
        abort(404)
    reponse = Response(contenu, mimetype="image/png")
    reponse.headers["Cache-Control"] = "public, max-age=86400"
    return reponse


@main_bp.route("/sw.js")
def service_worker():
    """Servi depuis la racine : un service worker ne gère que les pages
    situées sous son propre dossier."""
    from flask import current_app, make_response

    versions = {f: current_app.jinja_env.globals["version_fichier_statique"](f) for f in FICHIERS_A_PRECHARGER}
    a_precharger = [url_for("static", filename=f) + (f"?v={v}" if f.endswith((".css", ".js")) else "")
                    for f, v in versions.items()]
    contenu = render_template("application/sw.js", version=max(versions.values()), a_precharger=a_precharger)
    reponse = make_response(contenu)
    reponse.mimetype = "text/javascript"
    reponse.headers["Cache-Control"] = "no-cache"
    reponse.headers["Service-Worker-Allowed"] = "/"
    return reponse


@main_bp.route("/hors-ligne")
def hors_ligne():
    """Affichée quand une page n'a jamais été ouverte avec une connexion."""
    return render_template("application/hors_ligne.html")
