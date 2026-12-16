from flask import render_template, redirect, url_for, flash, request, current_app, session
from flask_login import login_user, logout_user, login_required, current_user
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired

from app.extensions import db, envoyer_email
from app import limiter
from app.utils import mot_de_passe_courant
from app.models.user import User
from app.auth import auth_bp
from app.services.temps import maintenant

# Profils autorisés à s'inscrire eux-mêmes (en attente de validation).
# Les rôles à responsabilité (secrétaire, directeur, comptable,
# administrateur général...) ne sont JAMAIS choisis par la personne
# elle-même : elle s'inscrit en "personnel" générique, en attente, et
# seul l'espace développeur peut ensuite lui attribuer le rôle précis.
def _comptes():
    """Recherche de comptes sur toute la plateforme : l'email est unique
    tous établissements confondus, et l'école n'est connue qu'après
    identification."""
    return User.query.execution_options(tous_etablissements=True)


def _ecoles_ouvertes():
    """Écoles où l'on peut s'inscrire. Quand le visiteur est arrivé par le
    lien de son établissement (/e/...), c'est la seule : pas de choix à faire."""
    from app.models.ecole import Ecole
    from app.services.liens_ecole import ecole_d_accueil

    propre = ecole_d_accueil()
    if propre is not None and propre.actif:
        return [propre]
    # Sans le lien de l'école, aucune liste d'établissements n'est montrée
    # (demande de la direction, déc. 2026) : on ne s'inscrit que par le
    # lien propre à son école. Seule exception : une installation qui ne
    # compte qu'un établissement.
    ecoles = Ecole.query.filter_by(actif=True).limit(2).all()
    return ecoles if len(ecoles) == 1 else []


ROLES_INSCRIPTION = ["parent", "enseignant", "personnel"]

DUREE_VALIDITE_TOKEN = 900  # 15 minutes

# Empreinte d'un mot de passe que personne ne connaît : vérifiée quand
# l'identifiant saisi n'existe pas, pour que la réponse prenne le même
# temps qu'avec un vrai compte (on ne devine pas quels comptes existent).
_EMPREINTE_FACTICE = None


def _verification_factice(mot_de_passe):
    global _EMPREINTE_FACTICE
    import secrets
    from werkzeug.security import check_password_hash, generate_password_hash

    if _EMPREINTE_FACTICE is None:
        _EMPREINTE_FACTICE = generate_password_hash(secrets.token_urlsafe(24))
    check_password_hash(_EMPREINTE_FACTICE, mot_de_passe)


def _serializer():
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"])


def _empreinte(user):
    """Change dès que le mot de passe change : un lien déjà utilisé (ou
    émis avant un changement de mot de passe) ne fonctionne plus."""
    import hashlib
    return hashlib.sha256((user.mot_de_passe_hash or "").encode("utf-8")).hexdigest()[:16]


def generer_token_reset(user):
    return _serializer().dumps({"e": user.email, "i": user.id, "v": _empreinte(user)}, salt="reset-mot-de-passe")


def compte_depuis_token(token, max_age=DUREE_VALIDITE_TOKEN):
    """Compte visé par un lien de réinitialisation encore valable, ou None."""
    try:
        donnees = _serializer().loads(token, salt="reset-mot-de-passe", max_age=max_age)
    except (BadSignature, SignatureExpired):
        return None
    if not isinstance(donnees, dict):
        return None
    if donnees.get("i"):
        user = _comptes().filter_by(id=donnees.get("i"), email=donnees.get("e")).first()
    else:  # lien émis avant le multi-écoles
        user = _comptes().filter_by(email=donnees.get("e")).first()
    if user is None or _empreinte(user) != donnees.get("v"):
        return None
    return user


def _secrets_a_l_ecran():
    return current_app.config.get("AFFICHER_SECRETS_SANS_EMAIL", False)


def _nom_ecole(user):
    from flask import current_app
    return user.ecole.nom if user.ecole else current_app.config.get("PLATEFORME_NOM")


def _envoyer_email_reset(user, lien_reset):
    """Envoie l'email via Brevo si une clé API est configurée. Retourne
    True si l'envoi a réussi, False sinon (pas configuré, ou erreur)."""
    corps = (
        f"Bonjour {user.nom_complet},\n\n"
        f"Voici le lien pour choisir un nouveau mot de passe "
        f"(valable 15 minutes) :\n{lien_reset}\n\n"
        f"Si vous n'êtes pas à l'origine de cette demande, ignorez simplement ce message."
    )
    return envoyer_email([user.email], f"Réinitialisation de votre mot de passe - {_nom_ecole(user)}", corps, nom_expediteur=_nom_ecole(user))


def _envoyer_email_reset_multi(destinataires, user, lien_reset):
    """Comme _envoyer_email_reset, mais pour un ou plusieurs destinataires
    (cas du compte élève : le lien part chez le ou les parents liés, pas
    sur l'email généré automatiquement à l'inscription)."""
    corps = (
        f"Bonjour,\n\n"
        f"Une demande de réinitialisation de mot de passe a été faite pour "
        f"le compte de {user.nom_complet}.\n\n"
        f"Voici le lien pour choisir un nouveau mot de passe "
        f"(valable 15 minutes) :\n{lien_reset}\n\n"
        f"Si vous n'êtes pas à l'origine de cette demande, ignorez simplement ce message."
    )
    return envoyer_email(destinataires, f"Réinitialisation de mot de passe - {_nom_ecole(user)}", corps, nom_expediteur=_nom_ecole(user))


def _envoyer_code_verification(user, code):
    """Code envoyé une seule fois, à l'inscription, pour vérifier que
    l'email fourni est valide et accessible - plus de code demandé
    ensuite à chaque connexion (décision de la direction, sept. 2026)."""
    corps = (
        f"Bonjour {user.nom_complet},\n\n"
        f"Voici votre code de vérification d'inscription "
        f"(valable 10 minutes) : {code}\n\n"
        f"Une fois votre email vérifié, votre demande de compte sera transmise "
        f"au secrétariat pour validation."
    )
    return envoyer_email([user.email], f"Vérifiez votre email - {_nom_ecole(user)}", corps, nom_expediteur=_nom_ecole(user))


DOMAINE_EMAIL_TECHNIQUE_ELEVE = ("@eleves.local", "@eleves.omega-academie.local")


def _email_technique(email):
    return email.endswith(DOMAINE_EMAIL_TECHNIQUE_ELEVE)


def _eleve_par_matricule(matricule, ecole_id=None):
    from sqlalchemy import select
    from app.models.eleve import Eleve

    requete = select(Eleve).where(Eleve.matricule == matricule.strip().upper())
    if ecole_id is not None:
        requete = requete.where(Eleve.ecole_id == ecole_id)
    return db.session.execute(requete.execution_options(tous_etablissements=True)).scalar_one_or_none()


def _inscription_eleve():
    """L'élève crée lui-même son compte : son matricule et sa date de
    naissance doivent correspondre à son dossier. Si le dossier n'a pas
    de date de naissance, le compte attend la validation du secrétariat."""
    from datetime import datetime

    ecoles = _ecoles_ouvertes()
    ecole_id = request.form.get("ecole_id", type=int)
    matricule = request.form.get("matricule", "").strip().upper()
    date_saisie = request.form.get("date_naissance_eleve", "")
    email = request.form.get("email", "").strip().lower()
    telephone = request.form.get("telephone", "").strip()
    mot_de_passe = request.form.get("mot_de_passe", "")
    confirmation = request.form.get("confirmation", "")

    def refuser(message):
        flash(message, "error")
        return render_template("auth/inscription.html", roles=ROLES_INSCRIPTION, ecoles=ecoles)

    if ecole_id not in {e.id for e in ecoles}:
        return refuser("Utilisez le lien d'inscription de votre établissement.")
    if not matricule or not date_saisie or not mot_de_passe:
        return refuser("Le matricule, la date de naissance et le mot de passe sont obligatoires.")
    if len(mot_de_passe) < 8:
        return refuser("Le mot de passe doit faire au moins 8 caractères.")
    if mot_de_passe_courant(mot_de_passe):
        return refuser("Ce mot de passe est trop courant : choisissez-en un plus difficile à deviner.")
    if mot_de_passe != confirmation:
        return refuser("Les mots de passe ne correspondent pas.")
    try:
        date_naissance = datetime.strptime(date_saisie, "%Y-%m-%d").date()
    except ValueError:
        return refuser("Date de naissance invalide.")

    eleve = _eleve_par_matricule(matricule, ecole_id)
    if eleve is None or not eleve.actif or (eleve.date_naissance and eleve.date_naissance != date_naissance):
        return refuser("Matricule ou date de naissance incorrect.")
    if eleve.user_id:
        return refuser("Un compte existe déjà pour ce matricule. Utilisez « Mot de passe oublié » si besoin.")
    if email and _comptes().filter_by(email=email, ecole_id=eleve.ecole_id).first():
        return refuser("Un compte existe déjà avec cet email dans cet établissement.")
    if telephone and _comptes().filter_by(telephone=telephone, ecole_id=eleve.ecole_id).first():
        return refuser("Un compte existe déjà avec ce numéro de téléphone.")

    # Toujours validé par le secrétariat : un camarade qui connaît le
    # matricule et la date de naissance ne peut pas prendre le compte.
    statut = "en_attente"
    if not email:
        # Adresse technique libre (une demande refusée garde la sienne).
        email, rang = f"{matricule.lower()}@eleves.local", 1
        while _comptes().filter_by(email=email).first():
            rang += 1
            email = f"{matricule.lower()}.{rang}@eleves.local"
        email_technique = True
    else:
        email_technique = False
    compte = User(
        ecole_id=eleve.ecole_id, nom_complet=eleve.nom_complet, genre=eleve.sexe,
        email=email, telephone=telephone or None,
        role="eleve", statut=statut, email_verifie=email_technique,
    )
    compte.set_mot_de_passe(mot_de_passe)
    db.session.add(compte)
    db.session.flush()
    eleve.user_id = compte.id
    db.session.commit()

    if statut == "actif":
        flash(f"Compte créé. Connectez-vous avec votre matricule {matricule}.", "info")
    else:
        flash("Compte créé. Il sera activé après vérification de votre dossier par le secrétariat.", "info")
    return redirect(url_for("auth.connexion"))


@auth_bp.route("/inscription", methods=["GET", "POST"])
@limiter.limit("10 per minute", methods=["POST"])
def inscription():
    if current_user.is_authenticated:
        return redirect(url_for("main.index"))
    if request.method == "POST":
        role = request.form.get("role")
        if role == "eleve":
            return _inscription_eleve()
        email = request.form.get("email", "").strip().lower()
        telephone = request.form.get("telephone", "").strip()
        genre = request.form.get("genre")
        ecole_id = request.form.get("ecole_id", type=int)
        mot_de_passe = request.form.get("mot_de_passe", "")
        confirmation = request.form.get("confirmation", "")

        erreurs = []

        if role == "parent":
            # Champs obligatoires spécifiques aux comptes parents (exigence
            # de la direction, sept. 2026) : prénom/nom séparés, téléphone,
            # profession - en plus de l'email et du mot de passe.
            prenom = request.form.get("prenom", "").strip()
            nom = request.form.get("nom", "").strip()
            profession = request.form.get("profession", "").strip()
            nom_complet = f"{prenom} {nom}".strip()

            if not all([prenom, nom, telephone, profession]):
                erreurs.append("Pour un compte parent, le prénom, le nom, le téléphone et la profession sont obligatoires.")
        else:
            prenom = nom = profession = None
            nom_complet = request.form.get("nom_complet", "").strip()

        if not all([nom_complet, email, role, mot_de_passe]):
            erreurs.append("Merci de remplir tous les champs obligatoires.")
        if mot_de_passe and mot_de_passe != confirmation:
            erreurs.append("Les mots de passe ne correspondent pas.")
        if mot_de_passe and len(mot_de_passe) < 8:
            erreurs.append("Le mot de passe doit faire au moins 8 caractères.")
        elif mot_de_passe and mot_de_passe_courant(mot_de_passe):
            erreurs.append("Ce mot de passe est trop courant : choisissez-en un plus difficile à deviner.")
        if role not in ROLES_INSCRIPTION:
            erreurs.append("Profil invalide.")
        if email and _comptes().filter_by(email=email, ecole_id=ecole_id).first():
            erreurs.append("Un compte existe déjà avec cet email dans cet établissement.")
        if telephone and _comptes().filter_by(telephone=telephone, ecole_id=ecole_id).first():
            erreurs.append("Un compte existe déjà avec ce numéro de téléphone.")

        if genre not in ("M", "F"):
            erreurs.append("Merci d'indiquer le genre.")
        if ecole_id not in {e.id for e in _ecoles_ouvertes()}:
            erreurs.append("Merci de choisir votre établissement.")

        if erreurs:
            for e in erreurs:
                flash(e, "error")
            return render_template("auth/inscription.html", roles=ROLES_INSCRIPTION, ecoles=_ecoles_ouvertes())

        user = User(
            ecole_id=ecole_id,
            genre=genre,
            nom_complet=nom_complet,
            prenom=prenom,
            nom=nom,
            profession=profession,
            email=email,
            telephone=telephone or None,
            role=role,
            statut="en_attente",
        )
        user.set_mot_de_passe(mot_de_passe)
        db.session.add(user)
        db.session.commit()

        # Vérification de l'email une seule fois, ici, à l'inscription -
        # plus jamais redemandée ensuite à la connexion.
        code = user.generer_code_2fa()
        db.session.commit()
        envoye = _envoyer_code_verification(user, code)
        session["id_en_attente_verification"] = user.id
        if not envoye:
            if _secrets_a_l_ecran():
                flash(f"Aucun service d'email configuré - code de vérification : {code}", "info")
            else:
                current_app.logger.warning("Code de vérification non envoyé à %s", user.email)
                flash("L'email de vérification n'a pas pu partir. Utilisez « Renvoyer le code » dans quelques minutes.", "error")
        return redirect(url_for("auth.verification_email"))

    return render_template("auth/inscription.html", roles=ROLES_INSCRIPTION, ecoles=_ecoles_ouvertes())


@auth_bp.route("/connexion", methods=["GET", "POST"])
@limiter.limit("10 per minute", methods=["POST"])
def connexion():
    if current_user.is_authenticated:
        return redirect(url_for("main.index"))

    if request.method == "POST":
        identifiant = request.form.get("email", "").strip()
        mot_de_passe = request.form.get("mot_de_passe", "")
        if "@" in identifiant:
            # Une même adresse peut avoir un compte dans plusieurs écoles.
            candidats = _comptes_par_email(identifiant.lower())
        else:
            eleve = _eleve_par_matricule(identifiant) if identifiant else None
            candidats = [eleve.compte] if eleve and eleve.compte else []

        # Arrivé par le lien d'une école (/e/...) : on entre directement dans
        # cette école si l'adresse y a un compte (même adresse possible dans
        # plusieurs écoles, un compte et un mot de passe par école).
        from app.services.liens_ecole import ecole_d_accueil
        accueil = ecole_d_accueil()
        if accueil is not None and len(candidats) > 1:
            dans_accueil = [c for c in candidats if c.ecole_id == accueil.id]
            if dans_accueil:
                candidats = dans_accueil

        from datetime import timedelta
        instant = maintenant()
        libres = [c for c in candidats if not (c.bloque_jusqua and c.bloque_jusqua > instant)]
        if candidats and not libres:
            bloque = max(c.bloque_jusqua for c in candidats)
            minutes = int((bloque - instant).total_seconds() // 60) + 1
            flash(f"Trop de tentatives : ce compte est bloqué encore {minutes} minute(s).", "error")
            return render_template("auth/connexion.html")

        from app.services.journal import adresse_ip, journaliser_securite, surveiller_echecs_de_connexion

        if not libres:
            _verification_factice(mot_de_passe)
        valides = [c for c in libres if c.verifier_mot_de_passe(mot_de_passe)]
        if not valides:
            for user in libres:
                user.echecs_connexion = (user.echecs_connexion or 0) + 1
                if user.echecs_connexion >= current_app.config["ECHECS_CONNEXION_MAX"]:
                    user.bloque_jusqua = instant + timedelta(minutes=current_app.config["BLOCAGE_MINUTES"])
                    user.echecs_connexion = 0
                    from app.models.journal import JournalAction
                    db.session.add(JournalAction(
                        ecole_id=user.ecole_id, action="compte_bloque", cible_type="User", cible_id=user.id,
                        details=f"{user.email} - mots de passe faux répétés", adresse_ip=adresse_ip(),
                    ))
            db.session.commit()
            premier = libres[0] if libres else None
            # L'identifiant saisi est gardé (jamais le mot de passe) : on
            # retrouve ainsi quel compte était visé, et d'où.
            journaliser_securite(
                "connexion_echouee", f"identifiant : {identifiant[:120]}", utilisateur=premier,
                cible_type="User" if premier is not None else None, cible_id=premier.id if premier is not None else None,
            )
            surveiller_echecs_de_connexion()
            flash("Identifiant ou mot de passe incorrect.", "error")
            return render_template("auth/connexion.html")

        for user in valides:
            if user.echecs_connexion or user.bloque_jusqua:
                user.echecs_connexion, user.bloque_jusqua = 0, None
        db.session.commit()

        destination = request.args.get("next") or request.form.get("next")
        if not (
            destination and destination.startswith("/") and not destination.startswith("//")
            and "\\" not in destination and not any(ord(c) < 32 for c in destination)
        ):
            destination = None

        # Même adresse et même mot de passe dans plusieurs écoles, sans être
        # passé par le lien d'une école : on ne devine pas où entrer.
        if len(valides) > 1:
            flash("Votre adresse est inscrite dans plusieurs établissements : connectez-vous depuis le lien de votre établissement.", "warning")
            return render_template("auth/connexion.html")
        return _suite_connexion(valides[0], destination)

    return render_template("auth/connexion.html")


def _comptes_par_email(email):
    """Tous les comptes ayant cette adresse (une par école au plus)."""
    return _comptes().filter_by(email=email).order_by(User.id).all()


def _suite_connexion(user, destination):
    """Après un mot de passe correct : statut du compte, double
    authentification, ouverture de session."""
    if user.statut == "en_attente":
        flash("Votre compte est en attente de validation par le secrétariat.", "warning")
        return render_template("auth/connexion.html")

    if user.statut == "refuse":
        flash("Votre demande de compte a été refusée. Contactez l'école.", "error")
        return render_template("auth/connexion.html")

    if user.statut == "verrouille":
        flash("Ce compte a été verrouillé. Contactez le développeur ou la direction pour le débloquer.", "error")
        return render_template("auth/connexion.html")

    if exige_double_authentification(user) and not appareil_de_confiance(user):
        from app.services import totp

        if totp.active(user):
            # Code de l'application du téléphone : rien à envoyer.
            user.essais_code = 0
            db.session.commit()
            session["double_auth"] = {"id": user.id, "next": destination, "mode": "application"}
            return redirect(url_for("auth.code_connexion"))
        return _demander_code_connexion(user, destination)
    return _ouvrir_session(user, destination)


# ---------------------------------------------------- double authentification
ROLES_DOUBLE_AUTH = ["fondateur", "administrateur_general", "directeur_primaire", "directeur_college", "comptable"]
COOKIE_APPAREIL = "appareil_confiance"
DUREE_APPAREIL_JOURS = 30
ESSAIS_CODE_MAX = 5


def exige_double_authentification(user):
    """Direction et comptabilité d'une école qui a activé l'option (et le
    développeur si la plateforme l'exige, DOUBLE_AUTH_DEVELOPPEUR)."""
    from app.services import totp

    if totp.active(user):
        return True  # la personne l'a activée elle-même : toujours demandée
    if user.role == "developpeur":
        return bool(current_app.config.get("DOUBLE_AUTH_DEVELOPPEUR"))
    return user.role in ROLES_DOUBLE_AUTH and bool(user.ecole and user.ecole.double_authentification)


def appareil_de_confiance(user):
    jeton = request.cookies.get(COOKIE_APPAREIL)
    if not jeton:
        return False
    try:
        donnees = _serializer().loads(jeton, salt="appareil-confiance", max_age=DUREE_APPAREIL_JOURS * 86400)
    except (BadSignature, SignatureExpired):
        return False
    # Changer de mot de passe retire la confiance à tous les appareils.
    return isinstance(donnees, dict) and donnees.get("u") == user.id and donnees.get("v") == _empreinte(user)


def _ouvrir_session(user, destination=None, se_souvenir_appareil=False):
    from app.services.journal import adresse_ip
    from app.models.journal import JournalAction

    # Rien de ce que contenait le cookie avant la connexion ne passe dans
    # la session ouverte, sauf la langue et l'école de la page d'accueil.
    gardes = {cle: session[cle] for cle in ("langue", "lang", "ecole_accueil") if cle in session}
    session.clear()
    session.update(gardes)
    login_user(user)
    user.derniere_connexion = maintenant()
    db.session.add(JournalAction(
        ecole_id=user.ecole_id, utilisateur_id=user.id, action="connexion_reussie",
        cible_type="User", cible_id=user.id, adresse_ip=adresse_ip(),
    ))
    db.session.commit()
    session.permanent = True  # déconnexion automatique après inactivité
    # Plus de « Bienvenue » : le tableau de bord salue déjà la personne, et
    # le message ressortait sur la page suivante (audit, déc. 2026).
    reponse = redirect(destination or url_for("main.index"))
    if se_souvenir_appareil:
        reponse.set_cookie(
            COOKIE_APPAREIL, _serializer().dumps({"u": user.id, "v": _empreinte(user)}, salt="appareil-confiance"),
            max_age=DUREE_APPAREIL_JOURS * 86400, httponly=True, samesite="Lax",
            secure=current_app.config.get("SESSION_COOKIE_SECURE", False),
        )
    return reponse


def _envoyer_code_connexion(user):
    code = user.generer_code_2fa()
    db.session.commit()
    corps = (
        f"Bonjour {user.nom_complet},\n\n"
        f"Voici votre code de connexion (valable 10 minutes) : {code}\n\n"
        f"Si vous n'êtes pas en train de vous connecter, changez votre mot de passe "
        f"et prévenez la direction : quelqu'un connaît votre mot de passe."
    )
    envoye = envoyer_email([user.email], f"Code de connexion - {_nom_ecole(user)}", corps, nom_expediteur=_nom_ecole(user))
    if not envoye and _secrets_a_l_ecran():
        flash(f"Aucun service d'email configuré - code de connexion : {code}", "info")
        return True
    return envoye


def _demander_code_connexion(user, destination):
    if not _envoyer_code_connexion(user):
        current_app.logger.warning("Code de connexion non envoyé à %s", user.email)
        flash("Le code de connexion n'a pas pu partir par email. Réessayez dans quelques minutes.", "error")
        return render_template("auth/connexion.html")
    session["double_auth"] = {"id": user.id, "next": destination, "essais": 0}
    return redirect(url_for("auth.code_connexion"))


def _compte_en_double_auth():
    etat = session.get("double_auth")
    if not isinstance(etat, dict):
        return None, None
    user = _comptes().filter_by(id=etat.get("id")).first() if etat.get("id") else None
    if user is None or not user.is_active:
        session.pop("double_auth", None)
        return None, None
    return user, etat


@auth_bp.route("/code-connexion", methods=["GET", "POST"])
@limiter.limit("10 per minute", methods=["POST"])
def code_connexion():
    user, etat = _compte_en_double_auth()
    if user is None:
        return redirect(url_for("auth.connexion"))
    par_application = etat.get("mode") == "application"
    if request.method == "POST" and par_application:
        from datetime import timedelta
        from app.services import totp
        from app.services.journal import adresse_ip

        if totp.verifier(user, request.form.get("code", "")):
            user.essais_code = 0
            db.session.commit()
            session.pop("double_auth", None)
            return _ouvrir_session(user, etat.get("next"), request.form.get("se_souvenir") == "on")
        user.essais_code = (user.essais_code or 0) + 1
        if user.essais_code >= ESSAIS_CODE_MAX:
            # Le mot de passe est connu de celui qui essaie des codes : le
            # compte est mis à l'abri le temps du blocage habituel.
            from app.models.journal import JournalAction

            user.essais_code = 0
            user.bloque_jusqua = maintenant() + timedelta(minutes=current_app.config["BLOCAGE_MINUTES"])
            db.session.add(JournalAction(
                ecole_id=user.ecole_id, action="compte_bloque", cible_type="User", cible_id=user.id,
                details=f"{user.email} - codes de l'application faux répétés", adresse_ip=adresse_ip(),
            ))
            db.session.commit()
            session.pop("double_auth", None)
            flash("Trop de codes faux : ce compte est bloqué quelques minutes.", "error")
            return redirect(url_for("auth.connexion"))
        db.session.commit()
        flash("Code invalide ou expiré.", "error")
    elif request.method == "POST":
        if user.verifier_code_2fa(request.form.get("code", "")):
            user.invalider_code_2fa()
            db.session.commit()
            session.pop("double_auth", None)
            return _ouvrir_session(user, etat.get("next"), request.form.get("se_souvenir") == "on")
        annule = user.noter_code_faux(ESSAIS_CODE_MAX)
        db.session.commit()
        if annule:
            session.pop("double_auth", None)
            flash("Trop de codes faux. Reconnectez-vous pour recevoir un nouveau code.", "error")
            return redirect(url_for("auth.connexion"))
        flash("Code invalide ou expiré.", "error")
    return render_template("auth/code_connexion.html", email=user.email, par_application=par_application)


@auth_bp.route("/code-connexion/par-email", methods=["POST"])
@limiter.limit("3 per minute")
def code_connexion_par_email():
    """Téléphone perdu ou déchargé : le code part par email à la place."""
    user, etat = _compte_en_double_auth()
    if user is None:
        return redirect(url_for("auth.connexion"))
    if _envoyer_code_connexion(user):
        session["double_auth"] = {"id": user.id, "next": etat.get("next"), "essais": 0}
        from app.services.journal import journaliser_securite
        journaliser_securite("code_par_email_au_lieu_de_l_application", user.email, utilisateur=user, cible_type="User", cible_id=user.id)
    else:
        flash("Le code de connexion n'a pas pu partir par email. Réessayez dans quelques minutes.", "error")
    return redirect(url_for("auth.code_connexion"))


@auth_bp.route("/code-connexion/renvoyer", methods=["POST"])
@limiter.limit("3 per minute")
def renvoyer_code_connexion():
    user, _etat = _compte_en_double_auth()
    if user is None:
        return redirect(url_for("auth.connexion"))
    if _etat.get("mode") == "application":
        return redirect(url_for("auth.code_connexion"))
    if _envoyer_code_connexion(user):
        flash("Nouveau code envoyé.", "info")
    else:
        flash("Le code de connexion n'a pas pu partir par email. Réessayez dans quelques minutes.", "error")
    return redirect(url_for("auth.code_connexion"))


@auth_bp.route("/verification-inscription", methods=["GET", "POST"])
@limiter.limit("10 per minute", methods=["POST"])
def verification_email(): 
    user_id = session.get("id_en_attente_verification")
    if not user_id:
        return redirect(url_for("auth.inscription"))

    user = _comptes().get(user_id)
    if not user:
        session.pop("id_en_attente_verification", None)
        return redirect(url_for("auth.inscription"))

    if request.method == "POST":
        code = request.form.get("code", "").strip()

        if not user.verifier_code_2fa(code):
            if user.noter_code_faux(ESSAIS_CODE_MAX):
                flash("Trop de codes faux : ce code est annulé. Demandez un nouveau code.", "error")
            else:
                flash("Code invalide ou expiré. Demandez-en un nouveau si besoin.", "error")
            db.session.commit()
            return render_template("auth/verification_email.html", email=user.email)

        user.invalider_code_2fa()
        user.email_verifie = True
        db.session.commit()
        session.pop("id_en_attente_verification", None)
        flash("Email vérifié. Votre demande de compte est transmise au secrétariat pour validation.", "info")
        return redirect(url_for("auth.connexion"))

    return render_template("auth/verification_email.html", email=user.email)


@auth_bp.route("/verification-inscription/renvoyer", methods=["POST"])
@limiter.limit("3 per minute")
def renvoyer_code_verification():
    user_id = session.get("id_en_attente_verification")
    user = _comptes().get(user_id) if user_id else None
    if not user:
        return redirect(url_for("auth.inscription"))

    code = user.generer_code_2fa()
    db.session.commit()
    envoye = _envoyer_code_verification(user, code)
    if envoye:
        flash(f"Nouveau code envoyé à {user.email}.", "info")
    elif _secrets_a_l_ecran():
        flash(f"Aucun service d'email configuré - code de vérification : {code}", "info")
    else:
        current_app.logger.warning("Code de vérification non renvoyé à %s", user.email)
        flash("L'email n'a pas pu partir. Réessayez dans quelques minutes ou contactez l'école.", "error")
    return redirect(url_for("auth.verification_email"))


@auth_bp.route("/deconnexion", methods=["GET", "POST"])
@login_required
def deconnexion():
    """En POST seulement (formulaire du menu) : un lien posé sur un autre
    site ne peut plus déconnecter quelqu'un à son insu. En GET, une page
    demande de confirmer."""
    from app.services.liens_ecole import retenir_ecole_d_accueil

    if request.method == "GET":
        return render_template("auth/deconnexion.html")

    from app.models.ecole import Ecole

    ecole_id = current_user.ecole_id
    etab = db.session.get(Ecole, ecole_id) if ecole_id else None
    logout_user()
    # La page de connexion garde le nom et le logo de son école.
    retenir_ecole_d_accueil(etab)
    return redirect(url_for("auth.connexion"))


def _destinataires_reset(user):
    """Pour un compte élève, l'email est généré automatiquement à
    l'inscription et n'est jamais consulté par personne - le lien de
    réinitialisation doit donc partir chez le(s) parent(s) lié(s), pas
    sur cette adresse injoignable."""
    if user.role == "eleve":
        from app.models.eleve import Eleve
        eleve = Eleve.query.filter_by(user_id=user.id).first()
        destinataires = [p.email for p in eleve.parents] if eleve else []
        if not _email_technique(user.email):
            destinataires.append(user.email)
        return destinataires
    return [user.email]


@auth_bp.route("/mot-de-passe-oublie", methods=["GET", "POST"])
@limiter.limit("5 per minute", methods=["POST"])
def mot_de_passe_oublie():
    if current_user.is_authenticated:
        return redirect(url_for("main.index"))

    lien_reset = None
    email_envoye = False

    if request.method == "POST":
        identifiant = request.form.get("email", "").strip()
        comptes = _comptes_par_email(identifiant.lower())
        if not comptes:
            # Un élève ne connaît généralement pas son email généré
            # automatiquement - il peut saisir son matricule à la place.
            eleve = _eleve_par_matricule(identifiant) if identifiant else None
            if eleve and eleve.compte:
                comptes = [eleve.compte]

        # Une même adresse peut avoir un compte dans plusieurs écoles :
        # un lien par compte, chacun portant le nom de son école.
        for user in comptes:
            destinataires = _destinataires_reset(user)
            token = generer_token_reset(user)
            lien = url_for("auth.reinitialiser", token=token, _external=True)

            envoye = False
            if destinataires:
                envoye = _envoyer_email_reset_multi(destinataires, user, lien)
            email_envoye = email_envoye or envoye
            if not envoye:
                current_app.logger.warning("Lien de réinitialisation non envoyé pour %s", user.email)
                if _secrets_a_l_ecran():
                    lien_reset = lien

        # Message volontairement identique que le compte existe ou non,
        # et quelle qu'en soit la raison - ne jamais laisser deviner si un
        # email/matricule est enregistré dans la base.
        if email_envoye:
            flash("Un email de réinitialisation vient de vous être envoyé.", "info")
        elif not lien_reset:
            # Même message que le compte existe ou non : on ne révèle pas
            # quelles adresses sont inscrites.
            flash(
                "Si un compte existe avec cet identifiant, un lien de réinitialisation a été envoyé "
                "(au parent pour un compte élève). Sans email, adressez-vous au secrétariat.", "info",
            )

    return render_template("auth/mot_de_passe_oublie.html", lien_reset=lien_reset)


@auth_bp.route("/reinitialiser/<token>", methods=["GET", "POST"])
@limiter.limit("10 per minute")
def reinitialiser(token):
    if current_user.is_authenticated:
        return redirect(url_for("main.index"))

    user = compte_depuis_token(token)
    if user is None:
        flash("Ce lien de réinitialisation est invalide ou a expiré.", "error")
        return redirect(url_for("auth.mot_de_passe_oublie"))

    if request.method == "POST":
        mot_de_passe = request.form.get("mot_de_passe", "")
        confirmation = request.form.get("confirmation", "")

        if not mot_de_passe or mot_de_passe != confirmation:
            flash("Les mots de passe ne correspondent pas.", "error")
            return render_template("auth/reinitialiser.html", token=token)
        if len(mot_de_passe) < 8:
            flash("Le mot de passe doit faire au moins 8 caractères.", "error")
            return render_template("auth/reinitialiser.html", token=token)
        elif mot_de_passe_courant(mot_de_passe):
            flash("Ce mot de passe est trop courant : choisissez-en un plus difficile à deviner.", "error")
            return render_template("auth/reinitialiser.html", token=token)

        user.set_mot_de_passe(mot_de_passe)
        user.echecs_connexion, user.bloque_jusqua = 0, None
        from app.services.journal import adresse_ip
        from app.models.journal import JournalAction
        db.session.add(JournalAction(
            ecole_id=user.ecole_id, utilisateur_id=user.id, action="mot_de_passe_reinitialise",
            cible_type="User", cible_id=user.id, adresse_ip=adresse_ip(),
        ))
        db.session.commit()
        flash("Mot de passe réinitialisé. Vous pouvez vous connecter.", "info")
        return redirect(url_for("auth.connexion"))

    return render_template("auth/reinitialiser.html", token=token)


@auth_bp.route("/premiere-configuration", methods=["GET", "POST"])
@limiter.limit("5 per minute", methods=["POST"])
def premiere_configuration():
    """Créer le tout premier compte (développeur) directement depuis le
    web - sans terminal ni Shell, indisponible sur le plan gratuit Render
    (sept. 2026). Se désactive automatiquement dès qu'un compte existe
    déjà dans la base, pour ne jamais pouvoir être réutilisée après coup."""
    if _comptes().count() > 0:
        flash("La configuration initiale a déjà été faite - connectez-vous normalement.", "error")
        return redirect(url_for("auth.connexion"))

    # Sur un serveur en ligne, le premier venu ne doit pas pouvoir se
    # créer le compte super-administrateur : il faut la clé d'installation
    # écrite dans le fichier .env du serveur (ou passer par la commande
    # « flask creer-compte-initial »).
    cle_requise = current_app.config.get("EXIGER_CLE_INSTALLATION", False)
    cle_attendue = current_app.config.get("CLE_INSTALLATION", "")
    if cle_requise and len(cle_attendue) < 8:
        return render_template("auth/premiere_configuration.html", cle_requise=True, indisponible=True)

    if request.method == "POST":
        import hmac
        if cle_requise and not hmac.compare_digest(
            request.form.get("cle_installation", "").strip().encode(), cle_attendue.encode()
        ):
            flash("Clé d'installation incorrecte.", "error")
            return render_template("auth/premiere_configuration.html", cle_requise=True)
        nom_complet = request.form.get("nom_complet", "").strip()
        email = request.form.get("email", "").strip().lower()
        mot_de_passe = request.form.get("mot_de_passe", "")
        confirmation = request.form.get("confirmation", "")

        if not all([nom_complet, email, mot_de_passe]):
            flash("Merci de remplir tous les champs.", "error")
            return render_template("auth/premiere_configuration.html", cle_requise=cle_requise)
        if mot_de_passe != confirmation:
            flash("Les mots de passe ne correspondent pas.", "error")
            return render_template("auth/premiere_configuration.html", cle_requise=cle_requise)
        if len(mot_de_passe) < 8:
            flash("Le mot de passe doit faire au moins 8 caractères.", "error")
            return render_template("auth/premiere_configuration.html", cle_requise=cle_requise)
        elif mot_de_passe_courant(mot_de_passe):
            flash("Ce mot de passe est trop courant : choisissez-en un plus difficile à deviner.", "error")
            return render_template("auth/premiere_configuration.html", cle_requise=cle_requise)

        # Re-vérifié juste avant l'écriture, au cas où deux personnes
        # tenteraient la configuration en même temps.
        if _comptes().count() > 0:
            flash("La configuration initiale a déjà été faite - connectez-vous normalement.", "error")
            return redirect(url_for("auth.connexion"))

        user = User(nom_complet=nom_complet, email=email, role="developpeur", statut="actif", email_verifie=True)
        user.set_mot_de_passe(mot_de_passe)
        db.session.add(user)
        db.session.commit()

        flash("Compte développeur créé. Vous pouvez vous connecter.", "info")
        return redirect(url_for("auth.connexion"))

    return render_template("auth/premiere_configuration.html", cle_requise=cle_requise)
