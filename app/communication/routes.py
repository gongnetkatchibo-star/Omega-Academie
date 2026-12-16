import os
from datetime import datetime

from flask import render_template, redirect, url_for, flash, request, abort
from flask_login import login_required, current_user

from app.extensions import db
from app.models.annonce import Annonce, DESTINATAIRES, DESTINATAIRES_ENSEIGNANT, LIBELLES_DESTINATAIRE
from app.communication import communication_bp
from app.utils import (
    roles_required, EXTENSIONS_PIECE_JOINTE, extension_autorisee, type_mime_sur, nom_fichier_sur, envoyer_fichier,
)
from app.services.temps import maintenant

ROLES_GESTION = ["directeur_primaire", "directeur_college", "fondateur", "administrateur_general", "secretaire", "enseignant"]

# Direction et secrétariat voient (et peuvent retirer) toutes les
# annonces de l'école, y compris celles adressées aux parents ou aux
# élèves : ce sont eux qui les publient et qui en répondent.
ROLES_TOUT_VOIR = ["directeur_primaire", "directeur_college", "fondateur", "administrateur_general", "secretaire"]


def _joindre(annonce, fichier):
    """Enregistre la pièce jointe (document ou image) avec l'annonce, en
    base : elle fait ainsi partie des sauvegardes de l'école. Renvoie un
    message d'erreur, ou None si tout va bien (ou s'il n'y a pas de fichier)."""
    if not fichier or not fichier.filename:
        return None
    if not extension_autorisee(fichier.filename, EXTENSIONS_PIECE_JOINTE):
        return "Type de pièce jointe non autorisé (document ou image uniquement)."
    contenu = fichier.read()
    if not contenu:
        return "La pièce jointe est vide."
    from app.services.stockage import place_disponible
    erreur = place_disponible(len(contenu))
    if erreur:
        return erreur
    annonce.nom_fichier = nom_fichier_sur(fichier.filename)[:255] or "piece_jointe"
    annonce.fichier = contenu
    annonce.fichier_mime = type_mime_sur(annonce.nom_fichier)[:100]
    return None


def _voit_tout():
    return current_user.role == "developpeur" or current_user.role in ROLES_TOUT_VOIR


def _publics():
    """Destinataires dont fait partie le compte connecté. Tout compte
    auquel un enfant est rattaché reçoit aussi les annonces aux parents
    (un enseignant ou un comptable peut être parent d'élève)."""
    publics = {"tous", current_user.role}
    if current_user.enfants:
        publics.add("parent")
    return publics


def classes_concernees(utilisateur=None):
    """Classes de l'année dont le compte fait partie : celles de ses
    enfants, la sienne (élève), celles où il enseigne."""
    from app.models.eleve import Eleve

    u = utilisateur or current_user
    ids = {e.classe_id for e in u.enfants if e.actif}
    if u.role == "eleve":
        ids |= {e.classe_id for e in Eleve.query.filter_by(user_id=u.id, actif=True).all()}
    if u.role == "enseignant" and u.profil_enseignant:
        ids |= {a.classe_id for a in u.profil_enseignant.affectations}
    return ids


def _peut_lire(annonce):
    if _voit_tout() or annonce.auteur_id == current_user.id:
        return True
    if annonce.destinataire not in _publics():
        return False
    return annonce.classe_id is None or annonce.classe_id in classes_concernees()


def _mois(indice):
    from app.services.langues import langue_courante
    from app.services.traductions_ar import MOIS
    francais = ["Janvier", "Février", "Mars", "Avril", "Mai", "Juin", "Juillet", "Août", "Septembre", "Octobre", "Novembre", "Décembre"]
    return MOIS[indice] if langue_courante() == "ar" else francais[indice]


def _classes_proposees():
    """Classes qu'on peut viser : un enseignant, seulement les siennes."""
    from app.models.classe import Classe
    from app.models.eleve import Eleve
    from app.services.cycles import cycle_du_role, filtrer_par_cycle

    classes = Classe.query.filter_by(annee_scolaire=Eleve.annee_scolaire_courante()).order_by(Classe.niveau, Classe.nom).all()
    if current_user.role == "enseignant":
        mes = classes_concernees()
        return [c for c in classes if c.id in mes]
    return filtrer_par_cycle(classes, cycle_du_role(current_user.role))


@communication_bp.route("/")
@login_required
def liste():
    requete = Annonce.query
    if not _voit_tout():
        # Ce qui m'est adressé, plus ce que j'ai moi-même publié.
        requete = requete.filter(db.or_(
            db.and_(
                Annonce.destinataire.in_(_publics()),
                db.or_(Annonce.classe_id.is_(None), Annonce.classe_id.in_(classes_concernees() or {0})),
            ),
            Annonce.auteur_id == current_user.id,
        ))

    filtre_date_str = request.args.get("date", "").strip()
    filtre_mois = request.args.get("mois", type=int)
    filtre_annee = request.args.get("annee", type=int)

    filtre_date = None
    if filtre_date_str:
        try:
            filtre_date = datetime.strptime(filtre_date_str, "%Y-%m-%d").date()
            requete = requete.filter(db.func.date(Annonce.date_publication) == filtre_date)
        except ValueError:
            pass
    if filtre_mois:
        requete = requete.filter(db.extract("month", Annonce.date_publication) == filtre_mois)
    if filtre_annee:
        requete = requete.filter(db.extract("year", Annonce.date_publication) == filtre_annee)

    from app.services.pagination import paginer
    annonces = paginer(requete.order_by(Annonce.date_publication.desc()))

    toutes_les_annees = {
        int(annee) for (annee,) in
        db.session.query(db.extract("year", Annonce.date_publication)).distinct() if annee
    }
    annee_courante = maintenant().year
    annees_disponibles = sorted(toutes_les_annees | {annee_courante}, reverse=True)

    return render_template(
        "communication/liste.html", annonces=annonces, page=annonces,
        filtre_date=filtre_date_str, filtre_mois=filtre_mois, filtre_annee=filtre_annee,
        annees_disponibles=annees_disponibles, libelles_destinataire=LIBELLES_DESTINATAIRE,
        mois_libelles=[_mois(i) for i in range(12)],
    )


@communication_bp.route("/nouvelle", methods=["GET", "POST"])
@login_required
@roles_required(*ROLES_GESTION, module="communication")
def nouvelle():
    destinataires_disponibles = (
        DESTINATAIRES_ENSEIGNANT if current_user.role == "enseignant" else DESTINATAIRES
    )

    classes = _classes_proposees()

    def formulaire():
        return render_template(
            "communication/nouvelle.html", destinataires=destinataires_disponibles,
            libelles_destinataire=LIBELLES_DESTINATAIRE, classes=classes, annonce=None,
        )

    if request.method == "POST":
        titre = request.form.get("titre", "").strip()
        contenu = request.form.get("contenu", "").strip()
        destinataire = request.form.get("destinataire")
        fichier = request.files.get("fichier")

        if not titre or not contenu or destinataire not in destinataires_disponibles:
            # Le deuxieme test bloque aussi un enseignant qui tenterait de
            # forcer "tous" en modifiant le formulaire (controle serveur,
            # pas seulement l'option masquee cote client).
            flash("Merci de remplir tous les champs (et de choisir un destinataire autorisé).", "error")
            return formulaire()

        classe_id = request.form.get("classe_id", type=int)
        if classe_id and classe_id not in {c.id for c in classes}:
            flash("Classe non autorisée.", "error")
            return formulaire()
        if current_user.role == "enseignant" and destinataire in ("parent", "eleve") and not classe_id:
            # Un enseignant s'adresse aux familles et aux élèves de ses classes.
            flash("Choisissez la classe concernée : un enseignant écrit aux parents et aux élèves de ses classes.", "error")
            return formulaire()
        annonce = Annonce(titre=titre, contenu=contenu, destinataire=destinataire, auteur_id=current_user.id,
                          classe_id=classe_id or None)
        erreur = _joindre(annonce, fichier)
        if erreur:
            flash(erreur, "error")
            return formulaire()
        db.session.add(annonce)
        db.session.commit()

        from app.services.notifications import notifier_annonce
        notifier_annonce(annonce)

        flash("Annonce publiée.", "info")
        return redirect(url_for("communication.liste"))

    return formulaire()


@communication_bp.route("/<int:annonce_id>")
@login_required
def detail(annonce_id):
    """Page d'une seule annonce - cible du lien « Voir plus » envoyé par
    email (sept. 2026). Si la personne n'est pas connectée, elle est
    d'abord renvoyée vers la connexion, puis ramenée ici."""
    annonce = db.get_or_404(Annonce, annonce_id)
    if not _peut_lire(annonce):
        abort(403)
    return render_template("communication/detail.html", annonce=annonce, libelles_destinataire=LIBELLES_DESTINATAIRE)


@communication_bp.route("/<int:annonce_id>/modifier", methods=["GET", "POST"])
@login_required
def modifier(annonce_id):
    """Corriger le titre ou le texte, ajouter, remplacer ou retirer la
    pièce jointe (sans renvoyer d'email)."""
    annonce = db.get_or_404(Annonce, annonce_id)
    if not (current_user.role in ROLES_TOUT_VOIR or current_user.role == "developpeur" or annonce.auteur_id == current_user.id):
        abort(403)
    if request.method == "POST":
        titre = request.form.get("titre", "").strip()
        contenu = request.form.get("contenu", "").strip()
        fichier = request.files.get("fichier")
        erreur = None
        if not titre or not contenu:
            erreur = "Le titre et le contenu sont obligatoires."
        elif fichier and fichier.filename:
            erreur = _joindre(annonce, fichier)
        elif request.form.get("retirer_fichier") == "on":
            annonce.nom_fichier = annonce.fichier = annonce.fichier_mime = None
        if erreur:
            db.session.rollback()
            flash(erreur, "error")
        else:
            annonce.titre, annonce.contenu = titre, contenu
            db.session.commit()
            flash("Annonce corrigée.", "info")
            return redirect(url_for("communication.detail", annonce_id=annonce.id))
    return render_template("communication/nouvelle.html", annonce=annonce, destinataires=[], libelles_destinataire=LIBELLES_DESTINATAIRE, classes=[])


@communication_bp.route("/<int:annonce_id>/supprimer", methods=["POST"])
@login_required
def supprimer(annonce_id):
    annonce = db.get_or_404(Annonce, annonce_id)

    # Volontairement PAS la même liste que pour publier (ROLES_GESTION
    # inclut "enseignant" en général) - ici, un enseignant ne peut
    # supprimer QUE sa propre annonce, jamais celle d'un collègue.
    est_auteur = annonce.auteur_id == current_user.id
    if current_user.role not in ROLES_TOUT_VOIR and not (current_user.role == "enseignant" and est_auteur):
        abort(403)

    db.session.delete(annonce)
    db.session.commit()
    flash("Annonce supprimée.", "info")
    return redirect(url_for("communication.liste"))


@communication_bp.route("/<int:annonce_id>/fichier")
@login_required
def telecharger(annonce_id):
    annonce = db.get_or_404(Annonce, annonce_id)
    if not _peut_lire(annonce):
        abort(403)
    if not annonce.nom_fichier:
        abort(404)
    if not annonce.fichier:
        # Les anciennes pièces jointes sur disque ont été reprises en base
        # au démarrage (migrer_pieces_jointes_disque) ; le dossier commun à
        # toutes les écoles n'est plus jamais lu.
        abort(404)
    # PDF et images s'ouvrent dans le navigateur (lecture sans
    # téléchargement, déc. 2026) ; les autres documents sont téléchargés.
    # Rien ne s'exécute dans le site : type déduit de l'extension, jamais
    # de HTML, politique sans script (voir envoyer_fichier).
    return envoyer_fichier(annonce.fichier, annonce.nom_fichier, telecharger=request.args.get("telecharger") == "1")


def migrer_pieces_jointes_disque(app):
    """Reprend en base les pièces jointes d'avant l'enregistrement en base
    (dossier instance/communication, commun à toutes les écoles). Une
    seule annonce reçoit chaque fichier ; le fichier disque n'est pas
    effacé, par prudence."""
    from sqlalchemy import select

    dossier = os.path.join(app.instance_path, "communication")
    if not os.path.isdir(dossier):
        return 0
    with app.app_context():
        reprises = 0
        deja = set()
        annonces = db.session.execute(
            select(Annonce).where(Annonce.nom_fichier.isnot(None)).execution_options(tous_etablissements=True)
        ).scalars().all()
        for annonce in annonces:
            if annonce.fichier or annonce.nom_fichier in deja:
                continue
            chemin = os.path.join(dossier, os.path.basename(annonce.nom_fichier))
            if os.path.isfile(chemin):
                with open(chemin, "rb") as f:
                    annonce.fichier = f.read()
                deja.add(annonce.nom_fichier)
                reprises += 1
        db.session.commit()
        return reprises
