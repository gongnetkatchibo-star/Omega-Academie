"""Cours en ligne, sur le modèle de Moodle (déc. 2026) : voir
app/models/cours_en_ligne.py pour ce que contient un cours."""

import json
import random
import re
from datetime import datetime, timedelta

from flask import abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from markupsafe import Markup, escape

from app.cours import cours_bp
from app.extensions import db
from app.models.classe import Classe
from app.models.cours_en_ligne import (
    ACTIVITES, DESCRIPTIONS_TYPES, LIBELLES_TYPES, RESSOURCES, TYPES,
    AchevementActivite, ActiviteCours, ChapitreLivre, ChoixQuestion, CoursEnLigne, FichierActivite,
    MessageForum, QuestionQuiz, RappelEcheance, RemiseDevoir, SectionCours, TentativeQuiz,
)
from app.models.eleve import Eleve
from app.services import cours_en_ligne as regles
from app.services.journal import journaliser
from app.services.temps import maintenant
from app.utils import (
    EXTENSIONS_BIBLIOTHEQUE, EXTENSIONS_IMAGES, EXTENSIONS_PIECE_JOINTE, envoyer_fichier, extension_autorisee,
    nom_fichier_sur,
)

FORMATS = {"chapitres": "Chapitres", "semaines": "Semaines"}


# --- Mise en forme des textes de cours ----------------------------------------

_LIEN = re.compile(r"(https?://[^\s<]+)")


@cours_bp.app_template_filter("texte_cours")
def texte_cours(texte):
    """Texte saisi par l'enseignant : échappé (aucun HTML actif), avec les
    paragraphes, les retours à la ligne et les liens cliquables."""
    if not texte:
        return ""
    paragraphes = []
    for bloc in re.split(r"\n\s*\n", str(texte).strip()):
        html = str(escape(bloc))
        html = _LIEN.sub(r'<a href="\1" target="_blank" rel="noopener noreferrer">\1</a>', html)
        paragraphes.append("<p>" + html.replace("\n", "<br>") + "</p>")
    return Markup("".join(paragraphes))


@cours_bp.app_template_filter("chiffre")
def chiffre(valeur):
    """20.0 › « 20 », 12.5 › « 12,5 » (notes et points)."""
    if valeur is None:
        return "-"
    texte = f"{round(float(valeur), 2):g}"
    from app.services.langues import langue_courante
    return texte if langue_courante() == "en" else texte.replace(".", ",")


@cours_bp.before_app_request
def _rappels():
    """Rappels de la veille des échéances, sans tâche planifiée à installer
    sur le serveur : vérifiés au fil des visites (au plus toutes les 30 min)."""
    if current_user.is_authenticated and request.endpoint and not request.endpoint.startswith("static"):
        regles.rappels_si_necessaire(current_app)


# --- Accès --------------------------------------------------------------------

def _cours(cours_id):
    cours = db.get_or_404(CoursEnLigne, cours_id)
    if not regles.peut_voir(cours):
        abort(403)
    return cours


def _cours_modifiable(cours_id):
    cours = db.get_or_404(CoursEnLigne, cours_id)
    if not regles.enseigne(cours):
        abort(403)
    return cours


def _section_modifiable(section_id):
    section = db.get_or_404(SectionCours, section_id)
    if not regles.enseigne(section.cours):
        abort(403)
    return section


def _activite(activite_id):
    activite = db.get_or_404(ActiviteCours, activite_id)
    cours = activite.cours
    if not regles.peut_voir(cours):
        abort(403)
    if not regles.voit_tout(cours) and not (activite.visible and activite.section.visible):
        abort(404)
    return activite


def _activite_modifiable(activite_id):
    activite = db.get_or_404(ActiviteCours, activite_id)
    if not regles.enseigne(activite.cours):
        abort(403)
    return activite


def _eleve_suivi(cours):
    """L'élève dont on montre le travail : l'élève connecté, ou l'enfant du
    parent (?eleve=), dans la classe du cours."""
    dossier = regles.mon_dossier()
    if dossier is not None and dossier.classe_id == cours.classe_id:
        return dossier
    enfants = regles.enfants_dans(cours.classe_id)
    if enfants:
        voulu = request.args.get("eleve", type=int)
        return next((e for e in enfants if e.id == voulu), enfants[0])
    return None


# --- Lecture des formulaires --------------------------------------------------

def _date_heure(nom):
    valeur = (request.form.get(nom) or "").strip()
    if not valeur:
        return None
    for format_ in ("%Y-%m-%dT%H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(valeur, format_)
        except ValueError:
            continue
    return None


def _nombre(nom, defaut, mini, maxi):
    try:
        valeur = float((request.form.get(nom) or "").replace(",", "."))
    except ValueError:
        return defaut
    return min(max(valeur, mini), maxi)


def _lire_fichiers(nom, extensions=EXTENSIONS_BIBLIOTHEQUE):
    """[(nom, contenu)] des fichiers envoyés, ou un message d'erreur."""
    from app.services.stockage import place_disponible

    lus = []
    for fichier in request.files.getlist(nom):
        if not fichier or not fichier.filename:
            continue
        if not extension_autorisee(fichier.filename, extensions):
            return None, f"Type de fichier non autorisé : {fichier.filename}"
        contenu = fichier.read()
        if not contenu:
            return None, f"Fichier vide : {fichier.filename}"
        lus.append((nom_fichier_sur(fichier.filename)[:255] or "fichier", contenu))
    erreur = place_disponible(sum(len(c) for _, c in lus)) if lus else None
    return (None, erreur) if erreur else (lus, None)


def _ajouter_fichiers(activite, fichiers):
    for nom, contenu in fichiers:
        db.session.add(FichierActivite(activite=activite, nom_fichier=nom, contenu=contenu, taille=len(contenu)))


def _url_valide(url):
    url = (url or "").strip()
    return url if re.match(r"^https?://[^\s]+$", url) and len(url) <= 500 else None


# --- Liste et création des cours ---------------------------------------------

@cours_bp.route("/")
@login_required
def liste():
    cours = regles.cours_visibles()
    a_creer = []
    if current_user.role == "enseignant" and current_user.profil_enseignant:
        existants = {(c.classe_id, c.matiere) for c in CoursEnLigne.query.all()}
        annee = Eleve.annee_scolaire_courante()
        for a in current_user.profil_enseignant.affectations:
            if a.classe and a.classe.annee_scolaire == annee and (a.classe_id, a.matiere) not in existants:
                a_creer.append(a)
                existants.add((a.classe_id, a.matiere))
    progressions = {}
    for c in cours:
        eleve = _eleve_suivi(c)
        if eleve is not None:
            progressions[c.id] = regles.progression(eleve, c)
    return render_template("cours/liste.html", cours=cours, a_creer=a_creer, progressions=progressions,
                           formats=FORMATS, echeances=regles.echeances_a_venir(30))


@cours_bp.route("/nouveau", methods=["POST"])
@login_required
def nouveau():
    classe = db.get_or_404(Classe, request.form.get("classe_id", type=int) or 0)
    matiere = (request.form.get("matiere") or "").strip()
    if current_user.role != "developpeur" and matiere not in regles.matieres_enseignees(classe.id):
        abort(403)
    if CoursEnLigne.query.filter_by(classe_id=classe.id, matiere=matiere).first():
        flash("Ce cours existe déjà.", "info")
        return redirect(url_for("cours.liste"))
    format_ = request.form.get("format") if request.form.get("format") in FORMATS else "chapitres"
    cours = CoursEnLigne(classe_id=classe.id, matiere=matiere, titre=f"{matiere} - {classe.nom}",
                         format=format_, cree_par_id=current_user.id)
    db.session.add(cours)
    db.session.flush()
    nom = "Semaine" if format_ == "semaines" else "Chapitre"
    db.session.add(SectionCours(cours_id=cours.id, titre="Généralités", position=0))
    for i in range(1, 4):
        db.session.add(SectionCours(cours_id=cours.id, titre=f"{nom} {i}", position=i))
    journaliser("cours_cree", details=cours.titre, cible_type="CoursEnLigne", cible_id=cours.id)
    db.session.commit()
    return redirect(url_for("cours.voir", cours_id=cours.id))


@cours_bp.route("/<int:cours_id>")
@login_required
def voir(cours_id):
    cours = _cours(cours_id)
    modifiable = regles.enseigne(cours)
    voit_tout = regles.voit_tout(cours)
    eleve = _eleve_suivi(cours)
    acheves = regles.ids_acheves(eleve, cours)
    notes = {}
    if eleve is not None:
        for s in cours.sections:
            for a in s.activites:
                if a.est_note:
                    notes[a.id] = regles.note_de(a, eleve)
    return render_template(
        "cours/cours.html", cours=cours, modifiable=modifiable, voit_tout=voit_tout, eleve=eleve,
        est_eleve=regles.mon_dossier() is not None,
        enfants=regles.enfants_dans(cours.classe_id), acheves=acheves, notes=notes,
        progression=regles.progression(eleve, cours) if eleve else None,
        ressources=RESSOURCES, activites=ACTIVITES, libelles=LIBELLES_TYPES, descriptions=DESCRIPTIONS_TYPES,
        formats=FORMATS,
    )


@cours_bp.route("/<int:cours_id>/parametres", methods=["POST"])
@login_required
def parametres(cours_id):
    cours = _cours_modifiable(cours_id)
    titre = (request.form.get("titre") or "").strip()[:150]
    if titre:
        cours.titre = titre
    cours.description = (request.form.get("description") or "").strip() or None
    if request.form.get("format") in FORMATS:
        cours.format = request.form.get("format")
    db.session.commit()
    flash("Cours enregistré.", "info")
    return redirect(url_for("cours.voir", cours_id=cours.id))


# --- Sections -----------------------------------------------------------------

@cours_bp.route("/<int:cours_id>/section", methods=["POST"])
@login_required
def ajouter_section(cours_id):
    cours = _cours_modifiable(cours_id)
    nom = "Semaine" if cours.format == "semaines" else "Chapitre"
    position = max((s.position for s in cours.sections), default=0) + 1
    titre = (request.form.get("titre") or "").strip()[:150] or f"{nom} {position}"
    db.session.add(SectionCours(cours_id=cours.id, titre=titre, position=position))
    db.session.commit()
    return redirect(url_for("cours.voir", cours_id=cours.id) + f"#section-{position}")


@cours_bp.route("/section/<int:section_id>/modifier", methods=["POST"])
@login_required
def modifier_section(section_id):
    section = _section_modifiable(section_id)
    section.titre = (request.form.get("titre") or "").strip()[:150] or section.titre
    section.resume = (request.form.get("resume") or "").strip() or None
    db.session.commit()
    return redirect(url_for("cours.voir", cours_id=section.cours_id) + f"#section-{section.position}")


@cours_bp.route("/section/<int:section_id>/visibilite", methods=["POST"])
@login_required
def visibilite_section(section_id):
    section = _section_modifiable(section_id)
    section.visible = not section.visible
    db.session.commit()
    return redirect(url_for("cours.voir", cours_id=section.cours_id) + f"#section-{section.position}")


def _deplacer(element, freres):
    """Échange la position avec le voisin du dessus ou du dessous."""
    freres = sorted(freres, key=lambda x: (x.position, x.id))
    for rang, frere in enumerate(freres):
        frere.position = rang
    i = freres.index(element)
    j = i - 1 if request.form.get("sens") == "haut" else i + 1
    if 0 <= j < len(freres):
        freres[i].position, freres[j].position = freres[j].position, freres[i].position


@cours_bp.route("/section/<int:section_id>/deplacer", methods=["POST"])
@login_required
def deplacer_section(section_id):
    section = _section_modifiable(section_id)
    if section.position == 0:
        abort(400)  # « Généralités » reste en tête
    autres = [s for s in section.cours.sections if s.position > 0]
    _deplacer(section, autres)
    for s in autres:
        s.position += 1
    db.session.commit()
    return redirect(url_for("cours.voir", cours_id=section.cours_id) + f"#section-{section.position}")


def _supprimer_activite(activite):
    for modele in (RemiseDevoir, TentativeQuiz, AchevementActivite, RappelEcheance):
        modele.query.filter_by(activite_id=activite.id).delete()
    MessageForum.query.filter(MessageForum.activite_id == activite.id, MessageForum.parent_id.isnot(None)).delete()
    MessageForum.query.filter_by(activite_id=activite.id).delete()
    db.session.delete(activite)


@cours_bp.route("/section/<int:section_id>/supprimer", methods=["POST"])
@login_required
def supprimer_section(section_id):
    section = _section_modifiable(section_id)
    if section.position == 0:
        abort(400)
    cours_id = section.cours_id
    for activite in list(section.activites):
        _supprimer_activite(activite)
    db.session.delete(section)
    db.session.commit()
    flash("Section supprimée.", "info")
    return redirect(url_for("cours.voir", cours_id=cours_id))


# --- Ajouter et modifier un élément ------------------------------------------

def _lire_activite(activite):
    """Remplit l'activité depuis le formulaire. Renvoie un message d'erreur
    ou None."""
    from app.services.periodes import periodes

    titre = (request.form.get("titre") or "").strip()[:150]
    if not titre:
        return "Le titre est obligatoire."
    activite.titre = titre
    activite.contenu = (request.form.get("contenu") or "").strip() or None
    activite.visible = request.form.get("visible") == "1"
    activite.achevement = "manuel" if request.form.get("achevement") == "manuel" else "auto"
    if activite.type == "url":
        url = _url_valide(request.form.get("url"))
        if not url:
            return "Le lien doit commencer par http:// ou https://"
        activite.url = url
    if activite.type == "etiquette" and not activite.contenu and not request.files.get("fichiers"):
        if not activite.fichiers:
            return "Une étiquette doit contenir un texte ou une image."
    if activite.type == "page" and not activite.contenu:
        return "Le texte de la page est vide."
    if activite.est_note:
        activite.date_ouverture = _date_heure("date_ouverture")
        activite.date_limite = _date_heure("date_limite")
        if activite.date_ouverture and activite.date_limite and activite.date_ouverture >= activite.date_limite:
            return "La date limite doit venir après la date d'ouverture."
        activite.retard_accepte = request.form.get("retard_accepte") == "1"
        activite.note_sur = _nombre("note_sur", 20, 1, 100)
        activite.coefficient = _nombre("coefficient", 1, 0.5, 10)
        activite.compte_bulletin = request.form.get("compte_bulletin") == "1"
        periode = request.form.get("periode") or None
        activite.periode = periode if periode in periodes() else None
        if activite.compte_bulletin and not activite.periode:
            return "Choisissez la période du bulletin où compte cette note."
    if activite.type == "devoir":
        activite.remise_texte = request.form.get("remise_texte") == "1"
        activite.remise_fichier = request.form.get("remise_fichier") == "1"
        if not (activite.remise_texte or activite.remise_fichier):
            return "Choisissez au moins une façon de rendre le devoir (texte ou fichier)."
    if activite.type == "quiz":
        duree = int(_nombre("duree_minutes", 0, 0, 300))
        activite.duree_minutes = duree or None
        activite.essais_max = int(_nombre("essais_max", 1, 0, 20))
        activite.melanger = request.form.get("melanger") == "1"
        activite.montrer_corrige = request.form.get("montrer_corrige") == "1"
    return None


def _formulaire(activite, section, erreur=None):
    from app.services.periodes import periodes, libelle
    return render_template(
        "cours/activite_form.html", activite=activite, section=section, cours=section.cours, erreur=erreur,
        libelles=LIBELLES_TYPES, descriptions=DESCRIPTIONS_TYPES,
        periodes=[(p, libelle(p)) for p in periodes()],
    )


@cours_bp.route("/section/<int:section_id>/ajouter/<type_>", methods=["GET", "POST"])
@login_required
def ajouter_activite(section_id, type_):
    section = _section_modifiable(section_id)
    if type_ not in TYPES:
        abort(404)
    # Valeurs par défaut posées tout de suite : le formulaire d'un nouvel
    # élément les affiche cochées (sinon elles ne viennent qu'à l'insertion).
    activite = ActiviteCours(
        type=type_, section_id=section.id, cours_id=section.cours_id, visible=True,
        achevement="manuel" if type_ in ("page", "livre", "etiquette") else "auto",
        remise_texte=True, remise_fichier=True, retard_accepte=True, note_sur=20, coefficient=1,
        essais_max=1, melanger=False, montrer_corrige=True, compte_bulletin=False,
    )
    if request.method == "POST":
        erreur = _lire_activite(activite)
        fichiers, erreur_fichiers = _lire_fichiers(
            "fichiers", EXTENSIONS_IMAGES if type_ == "etiquette" else EXTENSIONS_BIBLIOTHEQUE)
        erreur = erreur or erreur_fichiers
        if not erreur and type_ in ("fichier", "dossier") and not fichiers:
            erreur = "Ajoutez au moins un fichier."
        if not erreur and type_ == "fichier" and len(fichiers) > 1:
            erreur = "Un seul fichier : pour plusieurs fichiers, choisissez « Dossier »."
        if erreur:
            return _formulaire(activite, section, erreur)
        activite.position = max((a.position for a in section.activites), default=-1) + 1
        db.session.add(activite)
        _ajouter_fichiers(activite, fichiers)
        db.session.commit()
        if type_ == "livre":
            return redirect(url_for("cours.activite", activite_id=activite.id))
        if type_ == "quiz":
            flash("Quiz créé : ajoutez maintenant ses questions.", "info")
            return redirect(url_for("cours.activite", activite_id=activite.id))
        return redirect(url_for("cours.voir", cours_id=section.cours_id) + f"#section-{section.position}")
    return _formulaire(activite, section)


@cours_bp.route("/activite/<int:activite_id>/modifier", methods=["GET", "POST"])
@login_required
def modifier_activite(activite_id):
    activite = _activite_modifiable(activite_id)
    if request.method == "POST":
        erreur = _lire_activite(activite)
        fichiers, erreur_fichiers = _lire_fichiers(
            "fichiers", EXTENSIONS_IMAGES if activite.type == "etiquette" else EXTENSIONS_BIBLIOTHEQUE)
        erreur = erreur or erreur_fichiers
        if not erreur and activite.type == "fichier" and fichiers:
            for f in list(activite.fichiers):  # un fichier remplace l'ancien
                db.session.delete(f)
        if erreur:
            db.session.rollback()
            return _formulaire(db.session.get(ActiviteCours, activite_id), activite.section, erreur)
        _ajouter_fichiers(activite, fichiers)
        if activite.compte_bulletin:
            message = regles.reporter_au_bulletin(activite)
            if message:
                flash(message, "error")
        db.session.commit()
        flash("Élément enregistré.", "info")
        return redirect(url_for("cours.activite", activite_id=activite.id))
    return _formulaire(activite, activite.section)


@cours_bp.route("/activite/<int:activite_id>/visibilite", methods=["POST"])
@login_required
def visibilite_activite(activite_id):
    activite = _activite_modifiable(activite_id)
    activite.visible = not activite.visible
    db.session.commit()
    return redirect(url_for("cours.voir", cours_id=activite.cours_id) + f"#section-{activite.section.position}")


@cours_bp.route("/activite/<int:activite_id>/deplacer", methods=["POST"])
@login_required
def deplacer_activite(activite_id):
    activite = _activite_modifiable(activite_id)
    _deplacer(activite, activite.section.activites)
    db.session.commit()
    return redirect(url_for("cours.voir", cours_id=activite.cours_id) + f"#section-{activite.section.position}")


@cours_bp.route("/activite/<int:activite_id>/supprimer", methods=["POST"])
@login_required
def supprimer_activite(activite_id):
    activite = _activite_modifiable(activite_id)
    cours_id = activite.cours_id
    journaliser("cours_element_supprime", details=f"{activite.libelle_type} : {activite.titre}",
                cible_type="CoursEnLigne", cible_id=cours_id)
    _supprimer_activite(activite)
    db.session.commit()
    flash("Élément supprimé.", "info")
    return redirect(url_for("cours.voir", cours_id=cours_id))


@cours_bp.route("/fichier/<int:fichier_id>")
@login_required
def fichier(fichier_id):
    f = db.get_or_404(FichierActivite, fichier_id)
    activite = _activite(f.activite_id)
    eleve = _eleve_suivi(activite.cours)
    if activite.achevement == "auto" and activite.type in ("fichier", "dossier") and regles.mon_dossier():
        regles.marquer_acheve(activite, eleve)
        db.session.commit()
    return envoyer_fichier(f.contenu, f.nom_fichier, telecharger=request.args.get("telecharger") == "1")


@cours_bp.route("/fichier/<int:fichier_id>/supprimer", methods=["POST"])
@login_required
def supprimer_fichier(fichier_id):
    f = db.get_or_404(FichierActivite, fichier_id)
    activite = _activite_modifiable(f.activite_id)
    db.session.delete(f)
    db.session.commit()
    return redirect(url_for("cours.modifier_activite", activite_id=activite.id))


# --- Voir un élément ----------------------------------------------------------

@cours_bp.route("/activite/<int:activite_id>")
@login_required
def activite(activite_id):
    activite = _activite(activite_id)
    cours = activite.cours
    eleve = _eleve_suivi(cours)
    est_eleve = regles.mon_dossier() is not None
    # Consultée = terminée, pour les ressources en achèvement automatique.
    if est_eleve and activite.achevement == "auto" and activite.type in ("page", "livre", "etiquette"):
        regles.marquer_acheve(activite, eleve)
        db.session.commit()
    contexte = dict(
        activite=activite, cours=cours, eleve=eleve, est_eleve=est_eleve, modifiable=regles.enseigne(cours),
        voit_tout=regles.voit_tout(cours), acheve=activite.id in regles.ids_acheves(eleve, cours),
        maintenant=maintenant(),
    )
    if activite.type == "livre":
        chapitres = activite.chapitres
        voulu = request.args.get("chapitre", type=int)
        contexte["chapitre"] = next((c for c in chapitres if c.id == voulu), chapitres[0] if chapitres else None)
    elif activite.type == "devoir":
        contexte.update(_contexte_devoir(activite, eleve))
    elif activite.type == "quiz":
        contexte.update(_contexte_quiz(activite, eleve))
    elif activite.type == "forum":
        contexte["sujets"] = (MessageForum.query.filter_by(activite_id=activite.id, parent_id=None)
                              .order_by(MessageForum.date.desc()).all())
    return render_template("cours/activite.html", **contexte)


@cours_bp.route("/activite/<int:activite_id>/ouvrir")
@login_required
def ouvrir_lien(activite_id):
    activite = _activite(activite_id)
    if activite.type != "url" or not activite.url:
        abort(404)
    if regles.mon_dossier() and activite.achevement == "auto":
        regles.marquer_acheve(activite, _eleve_suivi(activite.cours))
        db.session.commit()
    return redirect(activite.url)


@cours_bp.route("/activite/<int:activite_id>/achever", methods=["POST"])
@login_required
def achever(activite_id):
    activite = _activite(activite_id)
    eleve = regles.mon_dossier()
    if eleve is None or eleve.classe_id != activite.cours.classe_id:
        abort(403)
    existant = AchevementActivite.query.filter_by(activite_id=activite.id, eleve_id=eleve.id).first()
    if existant:
        db.session.delete(existant)
    else:
        db.session.add(AchevementActivite(activite_id=activite.id, eleve_id=eleve.id))
    db.session.commit()
    retour = request.form.get("retour")
    if retour == "activite":
        return redirect(url_for("cours.activite", activite_id=activite.id))
    return redirect(url_for("cours.voir", cours_id=activite.cours_id) + f"#section-{activite.section.position}")


# --- Livre --------------------------------------------------------------------

@cours_bp.route("/activite/<int:activite_id>/chapitre", methods=["POST"])
@login_required
def ajouter_chapitre(activite_id):
    activite = _activite_modifiable(activite_id)
    if activite.type != "livre":
        abort(404)
    titre = (request.form.get("titre") or "").strip()[:150]
    if not titre:
        flash("Le titre du chapitre est obligatoire.", "error")
        return redirect(url_for("cours.activite", activite_id=activite.id))
    chapitre = ChapitreLivre(
        activite_id=activite.id, titre=titre, contenu=(request.form.get("contenu") or "").strip(),
        sous_chapitre=request.form.get("sous_chapitre") == "1",
        position=max((c.position for c in activite.chapitres), default=-1) + 1,
    )
    db.session.add(chapitre)
    db.session.commit()
    return redirect(url_for("cours.activite", activite_id=activite.id, chapitre=chapitre.id))


@cours_bp.route("/chapitre/<int:chapitre_id>/modifier", methods=["POST"])
@login_required
def modifier_chapitre(chapitre_id):
    chapitre = db.get_or_404(ChapitreLivre, chapitre_id)
    _activite_modifiable(chapitre.activite_id)
    chapitre.titre = (request.form.get("titre") or "").strip()[:150] or chapitre.titre
    chapitre.contenu = (request.form.get("contenu") or "").strip()
    chapitre.sous_chapitre = request.form.get("sous_chapitre") == "1"
    db.session.commit()
    return redirect(url_for("cours.activite", activite_id=chapitre.activite_id, chapitre=chapitre.id))


@cours_bp.route("/chapitre/<int:chapitre_id>/supprimer", methods=["POST"])
@login_required
def supprimer_chapitre(chapitre_id):
    chapitre = db.get_or_404(ChapitreLivre, chapitre_id)
    _activite_modifiable(chapitre.activite_id)
    activite_id = chapitre.activite_id
    db.session.delete(chapitre)
    db.session.commit()
    return redirect(url_for("cours.activite", activite_id=activite_id))


@cours_bp.route("/chapitre/<int:chapitre_id>/deplacer", methods=["POST"])
@login_required
def deplacer_chapitre(chapitre_id):
    chapitre = db.get_or_404(ChapitreLivre, chapitre_id)
    activite = _activite_modifiable(chapitre.activite_id)
    _deplacer(chapitre, activite.chapitres)
    db.session.commit()
    return redirect(url_for("cours.activite", activite_id=activite.id, chapitre=chapitre.id))


# --- Devoir -------------------------------------------------------------------

def _etat_devoir(activite, remise):
    if remise and remise.date_remise:
        if activite.date_limite and remise.date_remise > activite.date_limite:
            return "en_retard", "Rendu en retard"
        return "rendu", "Rendu"
    if activite.date_limite and maintenant() > activite.date_limite:
        return "non_rendu_retard", "Non rendu (date dépassée)"
    return "a_faire", "À rendre"


def _contexte_devoir(activite, eleve):
    contexte = {}
    if eleve is not None:
        remise = RemiseDevoir.query.filter_by(activite_id=activite.id, eleve_id=eleve.id).first()
        etat = _etat_devoir(activite, remise)
        ouvert = (not activite.date_ouverture or maintenant() >= activite.date_ouverture) and (
            not activite.date_limite or maintenant() <= activite.date_limite or activite.retard_accepte)
        contexte.update(remise=remise, etat=etat, ouvert=ouvert)
    if regles.voit_tout(activite.cours):
        eleves = Eleve.query.filter_by(classe_id=activite.cours.classe_id, actif=True).order_by(Eleve.nom_complet).all()
        remises = {r.eleve_id: r for r in RemiseDevoir.query.filter_by(activite_id=activite.id).all()}
        lignes = [(e, remises.get(e.id), _etat_devoir(activite, remises.get(e.id))) for e in eleves]
        contexte.update(lignes=lignes, nb_rendus=sum(1 for _, r, _e in lignes if r and r.date_remise))
    return contexte


@cours_bp.route("/activite/<int:activite_id>/remettre", methods=["POST"])
@login_required
def remettre(activite_id):
    activite = _activite(activite_id)
    eleve = regles.mon_dossier()
    if activite.type != "devoir" or eleve is None or eleve.classe_id != activite.cours.classe_id:
        abort(403)
    retour = redirect(url_for("cours.activite", activite_id=activite.id))
    if activite.date_ouverture and maintenant() < activite.date_ouverture:
        flash("Ce devoir n'est pas encore ouvert.", "error")
        return retour
    if activite.date_limite and maintenant() > activite.date_limite and not activite.retard_accepte:
        flash("La date limite est passée : le devoir ne peut plus être rendu.", "error")
        return retour
    remise = RemiseDevoir.query.filter_by(activite_id=activite.id, eleve_id=eleve.id).first()
    if remise and remise.note is not None:
        flash("Ce devoir est déjà corrigé : il ne peut plus être modifié.", "error")
        return retour
    texte = (request.form.get("texte") or "").strip() if activite.remise_texte else ""
    fichiers, erreur = _lire_fichiers("fichier", EXTENSIONS_PIECE_JOINTE) if activite.remise_fichier else ([], None)
    if erreur:
        flash(erreur, "error")
        return retour
    if not texte and not fichiers and not (remise and remise.nom_fichier):
        flash("Écrivez une réponse ou joignez un fichier.", "error")
        return retour
    if remise is None:
        remise = RemiseDevoir(activite_id=activite.id, eleve_id=eleve.id)
        db.session.add(remise)
    remise.texte = texte or None
    if fichiers:
        remise.nom_fichier, remise.fichier = fichiers[0]
    remise.date_remise = maintenant()
    regles.marquer_acheve(activite, eleve)
    db.session.commit()
    flash("Devoir rendu. Vous pouvez le modifier jusqu'à la correction.", "info")
    return retour


@cours_bp.route("/remise/<int:remise_id>/fichier")
@login_required
def fichier_remise(remise_id):
    remise = db.get_or_404(RemiseDevoir, remise_id)
    activite = _activite(remise.activite_id)
    eleve = _eleve_suivi(activite.cours)
    if not regles.voit_tout(activite.cours) and (eleve is None or eleve.id != remise.eleve_id):
        abort(403)
    if not remise.nom_fichier:
        abort(404)
    return envoyer_fichier(remise.fichier, remise.nom_fichier, telecharger=request.args.get("telecharger") == "1")


@cours_bp.route("/activite/<int:activite_id>/corriger", methods=["POST"])
@login_required
def corriger(activite_id):
    activite = _activite_modifiable(activite_id)
    if activite.type != "devoir":
        abort(404)
    eleves = Eleve.query.filter_by(classe_id=activite.cours.classe_id, actif=True).all()
    remises = {r.eleve_id: r for r in RemiseDevoir.query.filter_by(activite_id=activite.id).all()}
    erreurs = 0
    for eleve in eleves:
        brut = (request.form.get(f"note_{eleve.id}") or "").strip().replace(",", ".")
        commentaire = (request.form.get(f"commentaire_{eleve.id}") or "").strip() or None
        remise = remises.get(eleve.id)
        if not brut and not commentaire:
            if remise and remise.note is not None and not brut:
                remise.note, remise.date_correction = None, None
            continue
        try:
            note = float(brut) if brut else None
        except ValueError:
            erreurs += 1
            continue
        if note is not None and not 0 <= note <= activite.note_sur:
            erreurs += 1
            continue
        if remise is None:
            remise = RemiseDevoir(activite_id=activite.id, eleve_id=eleve.id)
            db.session.add(remise)
        remise.note, remise.commentaire = note, commentaire
        remise.date_correction = maintenant() if note is not None else None
    db.session.flush()
    message = regles.reporter_au_bulletin(activite)
    db.session.commit()
    if erreurs:
        flash(f"{erreurs} note(s) ignorée(s) : chaque note doit être entre 0 et {activite.note_sur:g}.", "error")
    if message:
        flash(message, "error")
    flash("Corrections enregistrées." + (" Les notes sont reportées au bulletin." if activite.compte_bulletin and not message else ""), "info")
    return redirect(url_for("cours.activite", activite_id=activite.id) + "#corrections")


# --- Quiz ---------------------------------------------------------------------

def _contexte_quiz(activite, eleve):
    contexte = {}
    if eleve is not None:
        tentatives = (TentativeQuiz.query.filter_by(activite_id=activite.id, eleve_id=eleve.id)
                      .order_by(TentativeQuiz.debut).all())
        en_cours = next((t for t in tentatives if t.fin is None), None)
        terminees = [t for t in tentatives if t.fin is not None]
        ouvert = (not activite.date_ouverture or maintenant() >= activite.date_ouverture) and (
            not activite.date_limite or maintenant() <= activite.date_limite)
        reste = None if not activite.essais_max else max(0, activite.essais_max - len(terminees))
        contexte.update(tentatives=terminees, en_cours=en_cours, ouvert=ouvert, essais_restants=reste,
                        meilleure=regles.meilleure_tentative(activite, eleve))
    if regles.voit_tout(activite.cours):
        eleves = Eleve.query.filter_by(classe_id=activite.cours.classe_id, actif=True).order_by(Eleve.nom_complet).all()
        resultats = []
        for e in eleves:
            faites = TentativeQuiz.query.filter(TentativeQuiz.activite_id == activite.id, TentativeQuiz.eleve_id == e.id,
                                                TentativeQuiz.fin.isnot(None)).all()
            meilleure = max(faites, key=lambda t: t.score or 0, default=None)
            resultats.append((e, len(faites), meilleure))
        contexte["resultats"] = resultats
    return contexte


@cours_bp.route("/activite/<int:activite_id>/question", methods=["POST"])
@login_required
def ajouter_question(activite_id):
    activite = _activite_modifiable(activite_id)
    if activite.type != "quiz":
        abort(404)
    retour = redirect(url_for("cours.activite", activite_id=activite.id) + "#questions")
    enonce = (request.form.get("enonce") or "").strip()
    type_ = "vrai_faux" if request.form.get("type") == "vrai_faux" else "qcm"
    if not enonce:
        flash("L'énoncé de la question est obligatoire.", "error")
        return retour
    question = QuestionQuiz(
        activite_id=activite.id, enonce=enonce, type=type_, points=_nombre("points", 1, 0.5, 20),
        explication=(request.form.get("explication") or "").strip() or None,
        position=max((q.position for q in activite.questions), default=-1) + 1,
    )
    if type_ == "vrai_faux":
        bonne = request.form.get("vrai_faux") == "vrai"
        question.choix = [ChoixQuestion(texte="Vrai", correct=bonne, position=0),
                          ChoixQuestion(texte="Faux", correct=not bonne, position=1)]
    else:
        textes = [(request.form.get(f"choix_{i}") or "").strip()[:500] for i in range(6)]
        corrects = set(request.form.getlist("correct"))
        choix = [ChoixQuestion(texte=t, correct=str(i) in corrects, position=i) for i, t in enumerate(textes) if t]
        if len(choix) < 2:
            flash("Une question à choix multiples demande au moins deux réponses.", "error")
            return retour
        if not any(c.correct for c in choix):
            flash("Cochez au moins une bonne réponse.", "error")
            return retour
        question.choix = choix
        question.plusieurs_reponses = sum(1 for c in choix if c.correct) > 1
    db.session.add(question)
    db.session.commit()
    flash("Question ajoutée.", "info")
    return retour


@cours_bp.route("/question/<int:question_id>/supprimer", methods=["POST"])
@login_required
def supprimer_question(question_id):
    question = db.get_or_404(QuestionQuiz, question_id)
    activite = _activite_modifiable(question.activite_id)
    db.session.delete(question)
    db.session.commit()
    return redirect(url_for("cours.activite", activite_id=activite.id) + "#questions")


@cours_bp.route("/activite/<int:activite_id>/commencer", methods=["POST"])
@login_required
def commencer_quiz(activite_id):
    activite = _activite(activite_id)
    eleve = regles.mon_dossier()
    if activite.type != "quiz" or eleve is None or eleve.classe_id != activite.cours.classe_id:
        abort(403)
    contexte = _contexte_quiz(activite, eleve)
    if contexte["en_cours"]:
        return redirect(url_for("cours.tentative", tentative_id=contexte["en_cours"].id))
    if not contexte["ouvert"] or not activite.questions:
        flash("Ce quiz n'est pas ouvert.", "error")
        return redirect(url_for("cours.activite", activite_id=activite.id))
    if contexte["essais_restants"] == 0:
        flash("Vous avez utilisé tous vos essais.", "error")
        return redirect(url_for("cours.activite", activite_id=activite.id))
    tentative = TentativeQuiz(activite_id=activite.id, eleve_id=eleve.id, debut=maintenant())
    db.session.add(tentative)
    db.session.commit()
    return redirect(url_for("cours.tentative", tentative_id=tentative.id))


def _ma_tentative(tentative_id):
    tentative = db.get_or_404(TentativeQuiz, tentative_id)
    activite = _activite(tentative.activite_id)
    eleve = _eleve_suivi(activite.cours)
    if not regles.voit_tout(activite.cours) and (eleve is None or eleve.id != tentative.eleve_id):
        abort(403)
    return tentative, activite


def _terminer(tentative, activite):
    reponses = {}
    for question in activite.questions:
        valeurs = request.form.getlist(f"q{question.id}")
        ids = {c.id for c in question.choix}
        reponses[str(question.id)] = [int(v) for v in valeurs if v.isdigit() and int(v) in ids]
    regles.corriger_tentative(tentative, reponses)
    regles.marquer_acheve(activite, tentative.eleve)
    db.session.flush()
    message = regles.reporter_au_bulletin(activite) if activite.compte_bulletin else None
    if message:
        current_app.logger.info("Quiz %s non reporté : %s", activite.id, message)


@cours_bp.route("/tentative/<int:tentative_id>", methods=["GET", "POST"])
@login_required
def tentative(tentative_id):
    tentative, activite = _ma_tentative(tentative_id)
    if tentative.fin is not None:
        return redirect(url_for("cours.revue", tentative_id=tentative.id))
    est_mienne = regles.mon_dossier() is not None and regles.mon_dossier().id == tentative.eleve_id
    if not est_mienne:
        abort(403)
    if request.method == "POST" or regles.temps_depasse(tentative):
        _terminer(tentative, activite)
        db.session.commit()
        return redirect(url_for("cours.revue", tentative_id=tentative.id))
    questions = list(activite.questions)
    if activite.melanger:
        random.Random(tentative.id).shuffle(questions)
    fin = tentative.debut + timedelta(minutes=activite.duree_minutes) if activite.duree_minutes else None
    return render_template("cours/quiz_tentative.html", tentative=tentative, activite=activite, cours=activite.cours,
                           questions=questions, fin=fin, maintenant=maintenant())


@cours_bp.route("/tentative/<int:tentative_id>/revue")
@login_required
def revue(tentative_id):
    tentative, activite = _ma_tentative(tentative_id)
    if tentative.fin is None:
        return redirect(url_for("cours.tentative", tentative_id=tentative.id))
    corrige = activite.montrer_corrige or regles.voit_tout(activite.cours)
    reponses = regles.reponses_de(tentative)
    justes = {}
    for q in activite.questions:
        bons = {c.id for c in q.choix if c.correct}
        justes[q.id] = bool(bons) and reponses.get(q.id, set()) == bons
    return render_template("cours/quiz_revue.html", tentative=tentative, activite=activite, cours=activite.cours,
                           reponses=reponses, corrige=corrige, justes=justes)


# --- Forum --------------------------------------------------------------------

@cours_bp.route("/activite/<int:activite_id>/sujet", methods=["POST"])
@login_required
def nouveau_sujet(activite_id):
    activite = _activite(activite_id)
    if activite.type != "forum":
        abort(404)
    if current_user.role == "parent" and not regles.voit_tout(activite.cours) and regles.mon_dossier() is None:
        abort(403)  # les parents lisent, la classe et l'enseignant écrivent
    titre = (request.form.get("titre") or "").strip()[:150]
    texte = (request.form.get("texte") or "").strip()
    if not titre or not texte:
        flash("Le titre et le message sont obligatoires.", "error")
        return redirect(url_for("cours.activite", activite_id=activite.id))
    sujet = MessageForum(activite_id=activite.id, auteur_id=current_user.id, titre=titre, texte=texte[:5000])
    db.session.add(sujet)
    regles.marquer_acheve(activite, regles.mon_dossier())
    db.session.commit()
    return redirect(url_for("cours.sujet", message_id=sujet.id))


def _sujet(message_id):
    sujet = db.get_or_404(MessageForum, message_id)
    if sujet.parent_id is not None:
        sujet = db.get_or_404(MessageForum, sujet.parent_id)
    return sujet, _activite(sujet.activite_id)


@cours_bp.route("/sujet/<int:message_id>", methods=["GET", "POST"])
@login_required
def sujet(message_id):
    sujet, activite = _sujet(message_id)
    peut_ecrire = regles.voit_tout(activite.cours) or regles.mon_dossier() is not None
    if request.method == "POST":
        if not peut_ecrire:
            abort(403)
        texte = (request.form.get("texte") or "").strip()
        if texte:
            db.session.add(MessageForum(activite_id=activite.id, parent_id=sujet.id, auteur_id=current_user.id,
                                        texte=texte[:5000]))
            regles.marquer_acheve(activite, regles.mon_dossier())
            db.session.commit()
        return redirect(url_for("cours.sujet", message_id=sujet.id) + "#fin")
    reponses = MessageForum.query.filter_by(parent_id=sujet.id).order_by(MessageForum.date).all()
    return render_template("cours/forum_sujet.html", sujet=sujet, reponses=reponses, activite=activite,
                           cours=activite.cours, peut_ecrire=peut_ecrire, modere=regles.enseigne(activite.cours))


@cours_bp.route("/message/<int:message_id>/masquer", methods=["POST"])
@login_required
def masquer_message(message_id):
    message = db.get_or_404(MessageForum, message_id)
    if not regles.enseigne(db.get_or_404(ActiviteCours, message.activite_id).cours):
        abort(403)
    message.masque = not message.masque
    db.session.commit()
    return redirect(url_for("cours.sujet", message_id=message.parent_id or message.id))


# --- Suivi de l'enseignant ----------------------------------------------------

@cours_bp.route("/<int:cours_id>/progression")
@login_required
def progression(cours_id):
    cours = _cours(cours_id)
    if not regles.voit_tout(cours):
        abort(403)
    eleves = Eleve.query.filter_by(classe_id=cours.classe_id, actif=True).order_by(Eleve.nom_complet).all()
    activites = regles.activites_suivies(cours, visibles_seulement=False)
    faits = {}
    if activites and eleves:
        for a in AchevementActivite.query.filter(AchevementActivite.activite_id.in_([x.id for x in activites])).all():
            faits.setdefault(a.eleve_id, set()).add(a.activite_id)
    notees = [a for a in activites if a.est_note]
    notes = {(e.id, a.id): regles.note_de(a, e) for e in eleves for a in notees}
    return render_template("cours/progression.html", cours=cours, eleves=eleves, activites=activites,
                           faits=faits, notees=notees, notes=notes)
