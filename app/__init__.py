import os
import click
from flask import Flask, render_template, redirect, url_for, flash, request
from markupsafe import Markup, escape
from flask_login import current_user
from flask_wtf import CSRFProtect
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

from config import config
from app.extensions import db, migrate, login_manager, mail

csrf = CSRFProtect()
limiter = Limiter(key_func=get_remote_address, default_limits=[])


CLES_SECRETES_CONNUES = {"change-this-in-production", "changeme", "secret", "dev"}


def _cle_secrete_faible(cle):
    return not cle or cle.strip().lower() in CLES_SECRETES_CONNUES or len(cle.strip()) < 16


def _cle_secrete_durable(app):
    """Clé tirée au hasard une fois, puis relue dans instance/cle_secrete
    (fichier lisible seulement par le compte du serveur)."""
    import secrets

    chemin = os.path.join(app.instance_path, "cle_secrete")
    for _ in range(2):
        try:
            with open(chemin, encoding="ascii") as fichier:
                cle = fichier.read().strip()
            if len(cle) >= 32:
                return cle
            os.remove(chemin)  # fichier vide ou abîmé : on le refait
        except FileNotFoundError:
            pass
        try:
            descripteur = os.open(chemin, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            continue  # créé au même instant par un autre processus : on le relit
        with os.fdopen(descripteur, "w", encoding="ascii") as fichier:
            fichier.write(secrets.token_hex(32))
    with open(chemin, encoding="ascii") as fichier:
        return fichier.read().strip()


SECTIONS_DU_MENU = {
    **dict.fromkeys(("classes", "eleves", "tests_niveau", "documents_officiels", "preinscriptions"), "Scolarité"),
    **dict.fromkeys(("notes", "absences", "emploi_du_temps", "enseignants", "suivi_cours", "alertes", "cahier_textes", "discipline"), "Pédagogie"),
    **dict.fromkeys(("finances", "caisse", "salaires"), "Finances"),
    # Nouveaux groupes du menu (audit, déc. 2026).
    **dict.fromkeys(("messagerie", "communication", "relances"), "Communication"),
    **dict.fromkeys(("calendrier", "bibliotheque", "prets"), "Vie scolaire"),
    "cours": "Pédagogie",
    **dict.fromkeys(("dev", "secretariat", "sauvegarde", "gouvernance"), "Administration"),
}


def create_app(config_name=None):
    config_name = config_name or os.environ.get("FLASK_ENV") or "default"
    if config_name not in config:
        raise RuntimeError(
            f"FLASK_ENV={config_name!r} inconnu : utiliser development, production ou testing."
        )

    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(config[config_name])

    os.makedirs(app.instance_path, exist_ok=True)

    # Suivi d'erreurs Sentry - actif uniquement si un DSN est configuré
    # (variable d'environnement SENTRY_DSN). Sans lui, l'application
    # fonctionne exactement comme avant, silencieusement (sept. 2026).
    if app.config.get("SENTRY_DSN"):
        import sentry_sdk
        from sentry_sdk.integrations.flask import FlaskIntegration

        sentry_sdk.init(
            dsn=app.config["SENTRY_DSN"],
            integrations=[FlaskIntegration()],
            traces_sample_rate=0.2,
            environment=config_name,
            send_default_pii=False,  # jamais de données personnelles des utilisateurs envoyées à Sentry
        )

    if config_name == "production" and _cle_secrete_faible(os.environ.get("SECRET_KEY")):
        # Sans clé secrète (ou avec la valeur d'exemple, connue de tous),
        # n'importe qui pourrait fabriquer une session et entrer dans
        # n'importe quel compte. On utilise alors une clé tirée au hasard
        # et gardée dans instance/ : elle reste la même aux redémarrages.
        app.config["SECRET_KEY"] = _cle_secrete_durable(app)
        app.logger.warning(
            "SECRET_KEY absente ou trop faible : clé générée et gardée dans instance/cle_secrete. "
            "Définissez SECRET_KEY dans le fichier .env du serveur."
        )

    if app.config.get("PROXY_COUCHES"):
        # Derrière nginx : retrouver la vraie adresse du visiteur et le
        # fait que la connexion est en https (limite de tentatives par
        # personne, liens https dans les emails, cookie sécurisé).
        from werkzeug.middleware.proxy_fix import ProxyFix
        couches = app.config["PROXY_COUCHES"]
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=couches, x_proto=couches, x_host=couches)

    db.init_app(app)
    from app.services.tenant import installer_isolement
    installer_isolement(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    mail.init_app(app)
    csrf.init_app(app)
    limiter.init_app(app)

    def page_400(message=None):
        db.session.rollback()
        return render_template("errors/400.html", message=message), 400

    @app.errorhandler(400)
    def erreur_400(e):
        return page_400()

    from flask_wtf.csrf import CSRFError

    @app.errorhandler(CSRFError)
    def erreur_csrf(e):
        # Page restée ouverte trop longtemps (session expirée) : on explique
        # au lieu d'afficher l'erreur brute.
        return page_400("La page a expiré. Rechargez-la, puis recommencez.")

    from app.services.controles import installer_controle_longueurs, TexteTropLong
    installer_controle_longueurs()

    @app.errorhandler(TexteTropLong)
    def erreur_texte_trop_long(e):
        from app.services.langues import traduire
        return page_400(traduire(
            "Le texte saisi dans « {champ} » est trop long : {maximum} caractères au maximum. "
            "Revenez à la page précédente pour le raccourcir.",
            champ=e.champ, maximum=e.maximum,
        ))

    @app.before_request
    def refuser_les_hotes_inconnus():
        """Si HOTES_AUTORISES est renseigné, une requête adressée à un
        autre nom de domaine est refusée (la surveillance locale du
        serveur reste possible)."""
        autorises = app.config.get("HOTES_AUTORISES")
        if not autorises or request.endpoint == "sante":
            return None
        hote = (request.host or "").lower()
        if not hote.startswith("["):  # hors adresse IPv6 : on retire le port
            hote = hote.rsplit(":", 1)[0]
        if hote in autorises or hote in ("localhost", "127.0.0.1"):
            return None
        return page_400("Adresse du site non reconnue.")

    from sqlalchemy.exc import DataError

    @app.errorhandler(OverflowError)
    @app.errorhandler(DataError)
    def erreur_valeur(e):
        # Nombre démesuré envoyé dans un formulaire (identifiant, montant...) :
        # la base le refuse ; on répond « requête invalide » plutôt que 500.
        return page_400("Une valeur envoyée est invalide.")

    @app.route("/sante")
    @limiter.exempt
    def sante():
        """Pour la surveillance du serveur : 200 si l'application et la base
        répondent, 503 sinon. Aucune donnée n'y est exposée."""
        from sqlalchemy import text
        try:
            db.session.execute(text("SELECT 1"))
            return {"etat": "ok"}, 200
        except Exception:
            db.session.rollback()
            return {"etat": "base indisponible"}, 503

    @app.errorhandler(403)
    def erreur_403(e):
        db.session.rollback()
        # Un accès refusé à un compte connecté est gardé au journal : des
        # refus répétés signalent quelqu'un qui cherche une page ou une
        # donnée qui n'est pas à lui.
        from app.services.journal import journaliser_securite
        if current_user.is_authenticated:
            journaliser_securite("acces_refuse", f"{request.method} {request.path}")
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def erreur_404(e):
        db.session.rollback()
        return render_template("errors/404.html"), 404

    @app.errorhandler(413)
    def erreur_413(e):
        db.session.rollback()
        return render_template("errors/413.html"), 413

    @app.errorhandler(429)
    def erreur_429(e):
        db.session.rollback()
        return render_template("errors/429.html"), 429

    # Pages qui ne doivent jamais rester sur l'appareil (copie hors ligne
    # de l'application, cache du navigateur) : argent, messages, bulletins,
    # documents officiels, console de la plateforme (audit oct. 2026).
    PREFIXES_SENSIBLES = (
        "/finances", "/caisse", "/salaires", "/messagerie", "/notes/bulletin", "/notes/classe/",
        "/documents", "/plateforme", "/etablissement", "/developpeur", "/sauvegarde", "/statistiques",
    )

    @app.after_request
    def interdire_la_copie_des_pages_sensibles(reponse):
        from flask import request as req
        if req.path.startswith(PREFIXES_SENSIBLES) and "Cache-Control" not in reponse.headers:
            reponse.headers["Cache-Control"] = "no-store"
        return reponse

    @app.after_request
    def ajouter_en_tetes_securite(reponse):
        """En-têtes de sécurité HTTP de base (sept. 2026). Le CSP autorise
        le JS/CSS en ligne ('unsafe-inline') car l'application en utilise
        largement (boutons afficher/masquer, calculs de billets...) -
        un CSP strict casserait ces fonctionnalités. Il bloque quand même
        l'exécution de scripts venant d'ailleurs que le site lui-même,
        et interdit tout affichage du site dans une frame externe
        (protection anti-clickjacking, plus stricte qu'un simple
        en-tête X-Frame-Options)."""
        reponse.headers["X-Content-Type-Options"] = "nosniff"
        reponse.headers["X-Frame-Options"] = "DENY"
        reponse.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        # Une page peut fixer une politique plus stricte (fichier de la
        # bibliothèque ouvert dans le navigateur) : on ne l'écrase pas.
        if reponse.mimetype == "application/pdf":
            # Un PDF (bulletin, reçu, liste...) est lu par le lecteur du
            # navigateur : la politique des pages (« object-src 'none' »)
            # le laissait blanc. Politique des fichiers : aucun script.
            from app.utils import CSP_FICHIER_EN_LIGNE
            reponse.headers.setdefault("Content-Security-Policy", CSP_FICHIER_EN_LIGNE)
        reponse.headers.setdefault("Content-Security-Policy", (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline'; "
            "style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; "
            "object-src 'none'; "
            "base-uri 'self'; "
            # Un formulaire ne peut être envoyé qu'au site lui-même, ou
            # suivre sa redirection vers WhatsApp (relances).
            "form-action 'self' https://wa.me https://api.whatsapp.com https://web.whatsapp.com whatsapp:; "
            "frame-ancestors 'none';"
        ))
        # Aucune page n'a besoin du micro, de la position ou du paiement
        # du navigateur ; l'appareil photo sert aux photos (même site).
        reponse.headers.setdefault(
            "Permissions-Policy", "geolocation=(), microphone=(), payment=(), usb=(), camera=(self)"
        )
        reponse.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        if request.is_secure:
            reponse.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return reponse

    @app.errorhandler(500)
    def erreur_500(e):
        # Sans ce rollback, si l'erreur d'origine vient d'une requête SQL
        # ratée, la session reste "sale" - rendre errors/500.html
        # (qui interroge la base via base.html) échoue à son tour, et
        # Flask abandonne en affichant son message générique brut au lieu
        # de notre page (constaté sept. 2026).
        db.session.rollback()
        return render_template("errors/500.html"), 500

    @app.template_global()
    def version_fichier_statique(chemin_relatif):
        """Ajoute un paramètre basé sur la date de modification du
        fichier (ex. ?v=1758...) pour forcer le navigateur à retélécharger
        le CSS/JS après un déploiement, au lieu de garder une version en
        cache qui ne change jamais visuellement (constaté sept. 2026)."""
        import os
        chemin_complet = os.path.join(app.static_folder, chemin_relatif)
        try:
            return int(os.path.getmtime(chemin_complet))
        except OSError:
            return 0

    # Clé de module › dessin du fichier templates/_icones.html. Des icônes
    # dessinées plutôt que des emojis, qui changeaient d'aspect d'un
    # téléphone à l'autre (oct. 2026).
    ICONES_MODULES = {
        "classes": "ecole", "eleves": "eleves", "tests_niveau": "crayon", "enseignants": "personne",
        "suivi_cours": "livre", "finances": "portefeuille", "caisse": "recu", "salaires": "billets",
        "statistiques": "graphique", "alertes": "alerte", "messagerie": "message", "bibliotheque": "bibliotheque",
        "annonces": "annonce", "communication": "annonce", "assistant": "question", "demandes": "boite",
        "secretariat": "boite", "tableau_de_bord": "accueil", "profil": "personne", "deconnexion": "sortie",
        "dev": "outil", "emploi_du_temps": "calendrier", "notes": "liste", "etablissement": "ecole",
        "documents": "document", "sauvegarde": "disque", "scolarite": "chapeau", "pedagogie": "tableau-noir", "aide": "bouee", "vie_scolaire": "cloche",
        "administration": "reglages", "plateforme": "globe", "mes_enfants": "eleves", "mon_espace": "chapeau",
        "mon_edt": "calendrier", "roles": "outil", "absences": "calendrier", "relances": "whatsapp",
        "cahier_textes": "crayon", "discipline": "bouclier", "calendrier": "calendrier", "anciens": "dossier",
        "preinscriptions": "document", "prets": "livre", "cours": "ecran",
    }

    @app.template_global()
    def theme_ecole():
        """Feuille de style des couleurs choisies par l'école, ou "" pour
        garder celles de la plateforme."""
        from app.services.liens_ecole import ecole_d_accueil
        from app.services.tenant import ecole_courante
        from app.services.theme import variables_css

        # Visiteur arrivé par le lien d'une école : ses couleurs aussi.
        variables = variables_css(ecole_courante() or ecole_d_accueil())
        if not variables:
            return ""
        regles = "".join(f"{nom}:{valeur};" for nom, valeur in variables.items())
        return Markup(f"<style>:root{{{regles}}}</style>")

    @app.template_global()
    def icone(cle):
        """Icône d'un module, dessinée en SVG (fichier _icones.html inclus
        une fois par base.html). `cle` peut aussi être directement le nom
        d'un dessin (ex. "plus", "chevron")."""
        dessin = ICONES_MODULES.get(cle, cle)
        if not dessin:
            return ""
        return Markup(f'<svg class="icone" aria-hidden="true"><use href="#i-{escape(dessin)}"/></svg>')

    @app.template_filter("fcfa")
    def fcfa(montant, unite=True):
        """145000 › « 145 000 FCFA ». Espaces insécables : le montant ne
        se coupe jamais en fin de ligne."""
        try:
            entier = int(round(float(montant or 0)))
        except (TypeError, ValueError):
            return montant
        texte = f"{entier:,}".replace(",", "\u00a0")
        texte = f"{texte}\u00a0FCFA" if unite else texte
        from app.services.langues import langue_courante
        if langue_courante() == "ar":
            # Isolé de gauche à droite : sinon, dans une phrase arabe,
            # « 145 000 » s'afficherait « 000 145 ».
            texte = f"\u2066{texte}\u2069"
        return texte

    @app.template_filter("numero_lisible")
    def numero_lisible(numero):
        from app.services.whatsapp import numero_lisible as formater
        texte = formater(numero) if numero and numero.startswith("+235") and len(numero) == 12 else numero
        from app.services.langues import langue_courante
        return f"\u2066{texte}\u2069" if texte and langue_courante() == "ar" else texte

    JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
    MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
            "septembre", "octobre", "novembre", "décembre"]

    @app.template_filter("date_longue")
    def date_longue(jour, avec_jour=True, langue=None):
        """date(2026, 10, 8) › « jeudi 8 octobre 2026 » (ou en arabe si
        c'est la langue de la personne connectée)."""
        if not jour:
            return ""
        from app.services.langues import langue_courante
        if (langue or langue_courante()) == "ar":
            from app.services import traductions_ar as ar
            texte = f"{jour.day} {ar.MOIS[jour.month - 1]} {jour.year}"
            return f"{ar.JOURS[jour.weekday()]} {texte}" if avec_jour else texte
        if (langue or langue_courante()) == "en":
            texte = f"{jour.day} {MOIS_EN[jour.month - 1]} {jour.year}"
            return f"{JOURS_EN[jour.weekday()]} {texte}" if avec_jour else texte
        texte = f"{'1er' if jour.day == 1 else jour.day} {MOIS[jour.month - 1]} {jour.year}"
        return f"{JOURS[jour.weekday()]} {texte}" if avec_jour else texte

    MOIS_EN = ["January", "February", "March", "April", "May", "June", "July",
               "August", "September", "October", "November", "December"]
    JOURS_EN = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

    from app.services.langues import traduire, langue_courante, arabe_pdf, traduction_document
    app.add_template_global(traduire, "_")
    app.add_template_global(langue_courante, "langue_courante")
    app.add_template_filter(arabe_pdf, "arabe_pdf")
    app.add_template_filter(traduction_document, "trad_doc")

    @app.template_filter("ltr")
    def isoler_ltr(valeur):
        """Valeur à garder de gauche à droite dans une phrase arabe
        (année scolaire « 2026-2027 », numéro...). Sans effet en français."""
        if valeur is None:
            return ""
        return f"\u2066{valeur}\u2069" if langue_courante() == "ar" else str(valeur)

    from app.services.pagination import liens_pagination
    app.add_template_global(liens_pagination, "pagination")

    # Fichier que le navigateur sait afficher (bouton « Lire en ligne »,
    # image montrée dans l'annonce).
    from app.utils import lisible_en_ligne, est_image
    app.add_template_global(lisible_en_ligne, "lisible_en_ligne")
    app.add_template_global(est_image, "est_image")

    @app.template_global()
    def mon_dossier_eleve():
        from app.models.eleve import Eleve
        if not current_user.is_authenticated or current_user.role != "eleve":
            return None
        return Eleve.query.filter_by(user_id=current_user.id, actif=True).first()

    @app.template_filter("genre_libelle")
    def genre_libelle(valeur):
        return {"M": "Masculin", "F": "Féminin"}.get(valeur, "-")

    @app.template_global()
    def etat_vide(texte, cle_icone="dossier"):
        """Écran vide (liste sans résultat) - un composant cohérent
        partout, plutôt qu'un simple texte gris différent d'une page à
        l'autre (sept. 2026). `texte` est échappé (pas de HTML actif) :
        pour un texte contenant un lien, garder le <p> manuel dans le
        template plutôt que ce raccourci."""
        return Markup(
            f'<div class="etat-vide"><span class="etat-vide-icone">{icone(cle_icone)}</span>'
            f'<p>{escape(traduire(texte))}</p></div>'
        )

    @app.template_global()
    def fil_ariane(*items):
        """Fil de navigation ("Accueil › Élèves › Fatima Abakar").
        Usage : {{ fil_ariane(("Élèves", url_for('eleves.liste')), (eleve.nom_complet, None)) }}
        Le dernier élément (page actuelle) n'a généralement pas de lien
        (sept. 2026)."""
        from app.services.langues import traduire as t
        morceaux = [f'<a href="{escape(url_for("main.index"))}">{escape(t("Accueil"))}</a>']
        # Rubrique du menu latéral où se trouve la page (Accueil › Scolarité
        # › Élèves) ; elle n'a pas de page propre, donc pas de lien.
        rubrique = SECTIONS_DU_MENU.get(request.blueprint or "")
        if rubrique and items and items[0][0] != rubrique:
            morceaux.append('<span class="fil-ariane-sep">›</span>')
            morceaux.append(f'<span class="fil-ariane-section">{escape(t(rubrique))}</span>')
        # Parents et élèves n'ont pas accès aux listes générales (Élèves,
        # Finances) : pas de lien qui mènerait à « Accès refusé ».
        famille = current_user.is_authenticated and current_user.role in ("parent", "eleve")
        for label, url in items:
            morceaux.append('<span class="fil-ariane-sep">›</span>')
            if url and famille and url.rstrip("/").split("?")[0] in (url_for("eleves.liste").rstrip("/"), url_for("finances.liste").rstrip("/")):
                url = None
            if url:
                morceaux.append(f'<a href="{escape(url)}">{escape(t(label))}</a>')
            else:
                morceaux.append(f'<span class="fil-ariane-actuel">{escape(t(label))}</span>')
        return Markup(f'<nav class="fil-ariane" aria-label="Fil d\'Ariane">{"".join(morceaux)}</nav>')

    @app.template_global()
    def banniere(cle_icone, titre, description=None):
        """Bandeau dégradé en haut d'une page de module - remplace un
        simple <h1> par quelque chose de plus soigné, sur le modèle des
        tableaux de bord de référence montrés par l'utilisateur
        (sept. 2026)."""
        from app.services.langues import traduire as t
        bloc_description = f'<p>{escape(t(description))}</p>' if description else ""
        return Markup(
            f'<div class="banniere-page">'
            f'<span class="banniere-page-icone">{icone(cle_icone)}</span>'
            f'<div><h1>{escape(t(titre))}</h1>{bloc_description}</div>'
            f'</div>'
        )

    @app.template_global()
    def acces(*roles, module=None):
        """À utiliser dans les templates à la place de
        `current_user.role in [...]`. Inclut toujours le rôle
        développeur (accès complet, décision du fondateur - sept. 2026),
        pour que les templates ne se désynchronisent plus des permissions
        réelles définies côté serveur (roles_required).

        Avec `module=...` : respecte aussi une permission explicite de la
        matrice de l'espace développeur, comme roles_required."""
        if not current_user.is_authenticated:
            return False
        if module:
            from app.services.permissions import role_a_acces
            return role_a_acces(current_user.role, module, roles)
        return current_user.role == "developpeur" or current_user.role in roles

    from app.models.matiere import matieres_officielles
    app.add_template_global(matieres_officielles, "matieres_officielles")
    from app.services.periodes import libelle as libelle_periode
    app.add_template_global(libelle_periode, "libelle_periode")

    @app.template_filter("role_libelle")
    def role_libelle(role):
        from app.models.user import LIBELLES_ROLES
        return LIBELLES_ROLES.get(role, role)

    @app.template_filter("initiales")
    def initiales(nom_complet):
        """Deux lettres pour l'avatar rond du menu (comme Moodle) -
        premières lettres du premier et du dernier mot du nom."""
        if not nom_complet:
            return "?"
        mots = nom_complet.split()
        if len(mots) == 1:
            return mots[0][0].upper()
        return (mots[0][0] + mots[-1][0]).upper()

    from app.models.user import User

    @login_manager.user_loader
    def load_user(user_id):
        # Chargé sans filtre d'école : c'est justement ce compte qui
        # détermine l'école de la requête.
        from sqlalchemy import select
        identifiant, _, version = str(user_id).partition(".")
        try:
            identifiant, version = int(identifiant), int(version or 0)
        except ValueError:
            return None
        user = db.session.execute(
            select(User).where(User.id == identifiant).execution_options(tous_etablissements=True)
        ).scalar_one_or_none()
        # Session ouverte avant un changement de mot de passe : refusée.
        if user is None or (user.version_session or 0) != version:
            return None
        return user

    @app.before_request
    def imposer_le_changement_du_mot_de_passe_provisoire():
        """Un compte créé par l'administration ne peut rien faire avant
        d'avoir remplacé son mot de passe provisoire."""
        if not current_user.is_authenticated or not getattr(current_user, "mot_de_passe_provisoire", False):
            return None
        if request.endpoint in ("static", "main.mot_de_passe_provisoire", "auth.deconnexion", "sante", None):
            return None
        return redirect(url_for("main.mot_de_passe_provisoire"))

    @app.before_request
    def fixer_ecole_courante():
        """Fixe l'école de la requête avant toute autre lecture en base.
        Un compte sans école (hors super-administrateur) ou rattaché à
        une école suspendue est déconnecté."""
        from flask import g, request as req
        from flask_login import logout_user
        from app.services.tenant import determiner_ecole, est_super_admin
        from app.models.ecole import Ecole

        g.ecole_id = None
        g.ecole_obj = None
        if req.endpoint == "static" or not current_user.is_authenticated:
            return
        if not current_user.is_active:
            # Compte verrouillé ou refusé pendant qu'il était connecté.
            logout_user()
            flash("Ce compte n'est plus actif. Contactez l'administration de l'école.", "error")
            return redirect(url_for("auth.connexion"))
        ecole_id = determiner_ecole(current_user)
        if not est_super_admin(current_user):
            ecole = db.session.get(Ecole, ecole_id) if ecole_id else None
            if ecole is None or not ecole.actif:
                # La session est fermée dans tous les cas : un compte resté
                # connecté sans école de travail lirait la base sans filtre
                # (audit déc. 2026). Sur la page de connexion on ne redirige
                # pas, pour ne pas tourner en rond.
                logout_user()
                if req.endpoint not in ("auth.connexion", "auth.deconnexion"):
                    flash("L'accès de cet établissement est suspendu. Contactez l'administrateur de la plateforme.", "error")
                    return redirect(url_for("auth.connexion"))
                return
        g.ecole_id = ecole_id

    @app.template_global()
    def demandes_non_lues_plateforme():
        from app.services.assistance import non_lues_plateforme
        return non_lues_plateforme() if current_user.is_authenticated and current_user.role == "developpeur" else 0

    @app.template_global()
    def demandes_non_lues_ecole():
        from app.services.assistance import non_lues_ecole
        from app.services.tenant import ecole_courante_id
        if not current_user.is_authenticated or current_user.role not in ("fondateur", "administrateur_general"):
            return 0
        return non_lues_ecole(ecole_courante_id())

    @app.template_global()
    def messages_non_lus():
        from app.messagerie.routes import non_lus_pour
        return non_lus_pour(current_user) if current_user.is_authenticated else 0

    @app.template_global()
    def aujourdhui_iso():
        from app.services.temps import aujourd_hui
        return aujourd_hui().isoformat()

    @app.template_global()
    def bandeaux_plateforme():
        """Annonces de la plateforme et retard d'abonnement à afficher."""
        from app.models.gouvernance import AnnoncePlateforme
        from app.services.tenant import ecole_courante
        from app.services.temps import aujourd_hui

        if not current_user.is_authenticated:
            return []
        etab = ecole_courante()
        if etab is None:
            return []
        direction = current_user.role in ("fondateur", "administrateur_general", "developpeur")
        bandeaux = []
        annonces = AnnoncePlateforme.query.filter(
            AnnoncePlateforme.active.is_(True),
            db.or_(AnnoncePlateforme.ecole_id.is_(None), AnnoncePlateforme.ecole_id == etab.id),
            db.or_(AnnoncePlateforme.date_fin.is_(None), AnnoncePlateforme.date_fin >= aujourd_hui()),
        ).order_by(AnnoncePlateforme.date_publication.desc()).limit(3).all()
        for a in annonces:
            if a.public == "tous" or direction:
                bandeaux.append({"niveau": "info", "titre": a.titre, "texte": a.contenu, "lien": None})
        if direction and current_user.role != "developpeur":
            from app.services.abonnements import etat
            situation = etat(etab)
            if situation["retard"]:
                bandeaux.append({
                    "niveau": "critique" if situation["retard"] > 15 else "attention",
                    "titre": "Abonnement", "texte": f"Facture en retard de {situation['retard']} jour(s).",
                    "lien": url_for("gouvernance.abonnement"), "lien_libelle": "Voir les factures",
                })
            from app.services.stockage import etat as etat_stockage
            place = etat_stockage(etab)
            if place["pourcent"] >= 90:
                bandeaux.append({
                    "niveau": "attention", "titre": "Espace de stockage",
                    "texte": f"{place['pourcent']} % de l'espace est utilisé ({place['utilise_lisible']} sur {place['quota_lisible']}).",
                    "lien": url_for("gouvernance.abonnement"), "lien_libelle": "Voir le détail",
                })
        return bandeaux

    @app.template_global()
    def ecole():
        from app.services.tenant import ecole_courante
        return ecole_courante()

    @app.template_global()
    def ecole_accueil():
        """École dont le visiteur non connecté a suivi le lien (/e/...)."""
        from app.services.liens_ecole import ecole_d_accueil
        return ecole_d_accueil()

    @app.template_global()
    def ecole_de_l_application():
        """École dont l'application installée prend le nom et le logo :
        celle du compte connecté, sinon celle du lien suivi."""
        from app.services.liens_ecole import ecole_d_accueil
        from app.services.tenant import ecole_courante

        etab = ecole_courante() or ecole_d_accueil()
        return etab if etab is not None and etab.identifiant else None

    @app.template_global()
    def icone_de_l_ecole(etablissement, taille):
        from app.services.icones_ecole import empreinte_logo
        return url_for("main.icone_ecole_public", identifiant=etablissement.identifiant, taille=taille,
                       v=empreinte_logo(etablissement))

    @app.template_global()
    def nom_court_ecole(etablissement):
        from app.services.icones_ecole import nom_court
        return nom_court(etablissement)

    @app.template_global()
    def lien_de_l_ecole(etablissement):
        from app.services.liens_ecole import lien_ecole
        return lien_ecole(etablissement)

    @app.template_global()
    def nom_plateforme():
        return app.config.get("PLATEFORME_NOM", "Toumaï Edu School")

    @app.template_global()
    def annee_droits_d_auteur():
        """Année du pied de page (droits d'auteur), à l'heure de l'école. Nom
        propre au pied : plusieurs pages ont déjà une variable
        « annee_courante » (année scolaire), qui masquerait cette fonction."""
        from app.services.temps import maintenant
        return maintenant().year

    @app.before_request
    def verifier_compte_toujours_actif():
        """Un compte verrouillé (ou refusé après coup) perd l'accès
        immédiatement, même en pleine session déjà ouverte - pas
        seulement à la prochaine connexion (sept. 2026)."""
        from flask import request as req
        if current_user.is_authenticated and current_user.statut not in ("actif",):
            if req.endpoint not in ("auth.connexion", "auth.deconnexion", "static"):
                from flask_login import logout_user
                logout_user()
                flash("Ce compte n'est plus actif. Contactez l'école si besoin.", "error")
                return redirect(url_for("auth.connexion"))

    from app.main import main_bp
    app.register_blueprint(main_bp)

    from app.auth import auth_bp
    app.register_blueprint(auth_bp)

    from app.secretariat import secretariat_bp
    app.register_blueprint(secretariat_bp)

    from app.classes import classes_bp
    app.register_blueprint(classes_bp)

    from app.eleves import eleves_bp
    app.register_blueprint(eleves_bp)

    from app.tests_niveau import tests_niveau_bp
    app.register_blueprint(tests_niveau_bp)

    from app.enseignants import enseignants_bp
    app.register_blueprint(enseignants_bp)

    from app.emploi_du_temps import emploi_du_temps_bp
    app.register_blueprint(emploi_du_temps_bp)

    from app.suivi_cours import suivi_cours_bp
    app.register_blueprint(suivi_cours_bp)

    from app.absences import absences_bp
    app.register_blueprint(absences_bp)

    from app.sauvegarde import sauvegarde_bp
    app.register_blueprint(sauvegarde_bp)

    from app.alertes import alertes_bp
    app.register_blueprint(alertes_bp)

    from app.relances import relances_bp
    app.register_blueprint(relances_bp)

    from app.documents_officiels import documents_officiels_bp
    app.register_blueprint(documents_officiels_bp)

    from app.messagerie import messagerie_bp
    app.register_blueprint(messagerie_bp)

    from app.plateforme import plateforme_bp
    app.register_blueprint(plateforme_bp)
    from app.gouvernance import gouvernance_bp
    app.register_blueprint(gouvernance_bp)

    from app.notes import notes_bp
    app.register_blueprint(notes_bp)

    from app.finances import finances_bp
    app.register_blueprint(finances_bp)

    from app.caisse import caisse_bp
    app.register_blueprint(caisse_bp)

    from app.salaires import salaires_bp
    app.register_blueprint(salaires_bp)

    from app.statistiques import statistiques_bp
    app.register_blueprint(statistiques_bp)

    from app.bibliotheque import bibliotheque_bp
    app.register_blueprint(bibliotheque_bp)

    from app.communication import communication_bp
    app.register_blueprint(communication_bp)

    from app.assistant import assistant_bp
    app.register_blueprint(assistant_bp)

    from app.dev import dev_bp
    app.register_blueprint(dev_bp)

    from app.cahier_textes import cahier_textes_bp
    app.register_blueprint(cahier_textes_bp)

    from app.discipline import discipline_bp
    app.register_blueprint(discipline_bp)

    from app.calendrier import calendrier_bp
    app.register_blueprint(calendrier_bp)

    from app.preinscriptions import preinscriptions_bp
    app.register_blueprint(preinscriptions_bp)

    from app.prets import prets_bp
    app.register_blueprint(prets_bp)

    from app.cours import cours_bp
    app.register_blueprint(cours_bp)

    @app.cli.command("creer-compte-initial")
    @click.option("--nom", prompt="Nom complet")
    @click.option("--email", prompt="Email")
    @click.option("--mot-de-passe", prompt="Mot de passe", hide_input=True, confirmation_prompt=True)
    def creer_compte_initial(nom, email, mot_de_passe):
        """Crée le compte super-administrateur de la plateforme, sur le
        serveur. C'est lui qui crée ensuite les écoles et leurs fondateurs
        depuis la console « Plateforme »."""
        from sqlalchemy import select

        email = email.strip().lower()
        if "@" not in email or len(email) > 120:
            raise click.ClickException("Adresse email invalide.")
        if len(mot_de_passe) < 8:
            raise click.ClickException("Le mot de passe doit faire au moins 8 caractères.")
        existe = db.session.execute(
            select(User.id).where(User.email == email).execution_options(tous_etablissements=True)
        ).first()
        if existe:
            raise click.ClickException("Un compte existe déjà avec cet email.")
        user = User(nom_complet=nom.strip(), email=email, role="developpeur", statut="actif", email_verifie=True)
        user.set_mot_de_passe(mot_de_passe)
        db.session.add(user)
        db.session.commit()
        click.echo(f"Compte super-administrateur créé : {email}")

    from app.sauvegarde.commandes import enregistrer_commandes
    enregistrer_commandes(app)

    # Création automatique des tables manquantes à chaque démarrage -
    # ne touche jamais aux tables/données déjà existantes. Nécessaire sur
    # le plan gratuit Render, qui n'a pas de Shell pour lancer la
    # commande manuellement (sept. 2026).
    with app.app_context():
        # Import explicite de tout modèle qui ne serait autrement chargé
        # qu'à l'intérieur d'une fonction (import paresseux) - sans ça,
        # SQLAlchemy ne connaît pas encore sa table au moment de
        # db.create_all() et ne la crée jamais (constaté sept. 2026 avec
        # JournalEmail, jamais importé au niveau module).
        from app.models.journal_email import JournalEmail  # noqa: F401
        from app.models.document_verifiable import DocumentVerifiable  # noqa: F401
        from app.models.parametre import ParametreEtablissement  # noqa: F401
        from app.models.bulletin import CoefficientMatiere, AppreciationBulletin  # noqa: F401
        from app.models.evaluation import Evaluation  # noqa: F401
        from app.models.frais_annexe import FraisAnnexe  # noqa: F401
        from app.models.cahier_textes import SeanceCahier  # noqa: F401
        from app.models.discipline import Incident  # noqa: F401
        from app.models.calendrier import EvenementCalendrier  # noqa: F401
        from app.models.preinscription import PreInscription  # noqa: F401
        from app.models.livre import Livre, Pret  # noqa: F401
        from app.models.matiere import MatiereEcole  # noqa: F401
        from app.models.absence import AppelFait  # noqa: F401
        from app.models import cours_en_ligne  # noqa: F401

        db.create_all()
        from app.services.auto_migration import ajouter_colonnes_manquantes
        ajouter_colonnes_manquantes(app, db)
        from app.services.auto_migration import creer_index_manquants
        creer_index_manquants(app, db)
        from app.services.auto_migration import autoriser_meme_email_plusieurs_ecoles
        autoriser_meme_email_plusieurs_ecoles(app, db)
        from app.services.migration_saas import migrer_vers_multi_etablissements, migrer_permissions_par_ecole
        migrer_vers_multi_etablissements(app, db)
        migrer_permissions_par_ecole(app, db)
        from app.services.evaluations import rattacher_notes_sans_evaluation
        rattacher_notes_sans_evaluation(app)
        from app.services.liens_ecole import attribuer_identifiants_manquants
        attribuer_identifiants_manquants(app)
        from app.communication.routes import migrer_pieces_jointes_disque
        migrer_pieces_jointes_disque(app)
        from app.services.numeros import corriger_numeros_existants
        corriger_numeros_existants(app)
        from app.services.empreinte import controler_empreinte
        controler_empreinte(app, db)

    return app
