"""Cours en ligne, sur le modèle de Moodle (déc. 2026).

Un cours = une classe + une matière, tenu par ses enseignants, découpé en
sections (semaines ou chapitres). Chaque section contient des éléments :

Ressources (comme les « ressources » de Moodle)
- fichier   : un document à ouvrir ou télécharger ;
- dossier   : plusieurs fichiers rangés ensemble ;
- page      : un texte de cours écrit dans l'application ;
- url       : un lien vers un site extérieur ;
- etiquette : un texte (et une image) affiché directement dans le cours ;
- livre     : un cours en plusieurs chapitres, avec sommaire.

Activités
- devoir : consigne, date limite, remise en ligne, note et commentaire ;
- quiz   : questions à choix multiples ou vrai/faux, corrigées seules ;
- forum  : discussions entre l'enseignant et la classe.

Les fichiers sont rangés en base, comme le reste des fichiers de l'école :
ils font partie des sauvegardes et comptent dans l'espace de stockage."""

from app.extensions import db
from app.models.tenant import AppartientEcole
from app.services.temps import maintenant

RESSOURCES = ["fichier", "dossier", "page", "url", "etiquette", "livre"]
ACTIVITES = ["devoir", "quiz", "forum"]
TYPES = RESSOURCES + ACTIVITES
LIBELLES_TYPES = {
    "fichier": "Fichier", "dossier": "Dossier", "page": "Page", "url": "Lien (URL)",
    "etiquette": "Étiquette", "livre": "Livre", "devoir": "Devoir", "quiz": "Quiz", "forum": "Forum",
}
DESCRIPTIONS_TYPES = {
    "fichier": "Un document à ouvrir ou télécharger (PDF, Word, image...).",
    "dossier": "Plusieurs fichiers rangés ensemble.",
    "page": "Un texte de cours écrit directement ici.",
    "url": "Un lien vers une vidéo ou un site extérieur.",
    "etiquette": "Un texte ou une image affiché directement dans le cours.",
    "livre": "Un cours en plusieurs chapitres, avec sommaire.",
    "devoir": "Une consigne, une date limite : les élèves rendent leur travail en ligne.",
    "quiz": "Questions à choix multiples ou vrai/faux, corrigées automatiquement.",
    "forum": "Discussions entre l'enseignant et les élèves de la classe.",
}
ICONES_TYPES = {
    "fichier": "document", "dossier": "dossier", "page": "liste", "url": "globe", "etiquette": "annonce",
    "livre": "livre", "devoir": "crayon", "quiz": "question", "forum": "message",
}


class CoursEnLigne(AppartientEcole, db.Model):
    __tablename__ = "cours_en_ligne"

    id = db.Column(db.Integer, primary_key=True)
    classe_id = db.Column(db.Integer, db.ForeignKey("classes.id"), nullable=False, index=True)
    matiere = db.Column(db.String(80), nullable=False)
    titre = db.Column(db.String(150), nullable=False)
    description = db.Column(db.Text)
    format = db.Column(db.String(20), nullable=False, default="chapitres")  # chapitres | semaines
    cree_par_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    date_creation = db.Column(db.DateTime, default=maintenant)

    classe = db.relationship("Classe")
    sections = db.relationship("SectionCours", back_populates="cours", cascade="all, delete-orphan",
                               order_by="SectionCours.position")


class SectionCours(AppartientEcole, db.Model):
    __tablename__ = "sections_cours"

    id = db.Column(db.Integer, primary_key=True)
    cours_id = db.Column(db.Integer, db.ForeignKey("cours_en_ligne.id"), nullable=False, index=True)
    titre = db.Column(db.String(150), nullable=False)
    resume = db.Column(db.Text)
    position = db.Column(db.Integer, nullable=False, default=0)
    visible = db.Column(db.Boolean, nullable=False, default=True)

    cours = db.relationship("CoursEnLigne", back_populates="sections")
    activites = db.relationship("ActiviteCours", back_populates="section", cascade="all, delete-orphan",
                                order_by="ActiviteCours.position")


class ActiviteCours(AppartientEcole, db.Model):
    """Une ressource ou une activité d'une section."""
    __tablename__ = "activites_cours"

    id = db.Column(db.Integer, primary_key=True)
    section_id = db.Column(db.Integer, db.ForeignKey("sections_cours.id"), nullable=False, index=True)
    cours_id = db.Column(db.Integer, db.ForeignKey("cours_en_ligne.id"), nullable=False, index=True)
    type = db.Column(db.String(20), nullable=False)
    titre = db.Column(db.String(150), nullable=False)
    contenu = db.Column(db.Text)            # consigne, texte de la page, de l'étiquette, présentation
    url = db.Column(db.String(500))
    position = db.Column(db.Integer, nullable=False, default=0)
    visible = db.Column(db.Boolean, nullable=False, default=True)
    # Devoir et quiz
    date_ouverture = db.Column(db.DateTime)
    date_limite = db.Column(db.DateTime, index=True)
    retard_accepte = db.Column(db.Boolean, nullable=False, default=True)
    note_sur = db.Column(db.Float, nullable=False, default=20)
    compte_bulletin = db.Column(db.Boolean, nullable=False, default=False)
    periode = db.Column(db.String(10))
    coefficient = db.Column(db.Float, nullable=False, default=1)
    evaluation_id = db.Column(db.Integer, db.ForeignKey("evaluations.id"))
    # Devoir
    remise_texte = db.Column(db.Boolean, nullable=False, default=True)
    remise_fichier = db.Column(db.Boolean, nullable=False, default=True)
    # Quiz
    duree_minutes = db.Column(db.Integer)
    essais_max = db.Column(db.Integer, nullable=False, default=1)
    melanger = db.Column(db.Boolean, nullable=False, default=False)
    montrer_corrige = db.Column(db.Boolean, nullable=False, default=True)
    # Achèvement : « manuel » (l'élève coche) ou « auto » (consulté, rendu, tenté)
    achevement = db.Column(db.String(10), nullable=False, default="auto")
    date_creation = db.Column(db.DateTime, default=maintenant)

    section = db.relationship("SectionCours", back_populates="activites")
    cours = db.relationship("CoursEnLigne")
    fichiers = db.relationship("FichierActivite", back_populates="activite", cascade="all, delete-orphan",
                               order_by="FichierActivite.id")
    chapitres = db.relationship("ChapitreLivre", back_populates="activite", cascade="all, delete-orphan",
                                order_by="ChapitreLivre.position")
    questions = db.relationship("QuestionQuiz", back_populates="activite", cascade="all, delete-orphan",
                                order_by="QuestionQuiz.position")

    @property
    def est_ressource(self):
        return self.type in RESSOURCES

    @property
    def libelle_type(self):
        return LIBELLES_TYPES.get(self.type, self.type)

    @property
    def icone(self):
        return ICONES_TYPES.get(self.type, "document")

    @property
    def est_note(self):
        return self.type in ("devoir", "quiz")


class FichierActivite(AppartientEcole, db.Model):
    """Fichier d'une ressource « fichier » ou « dossier », image d'une
    étiquette ou d'une page."""
    __tablename__ = "fichiers_activite"

    id = db.Column(db.Integer, primary_key=True)
    activite_id = db.Column(db.Integer, db.ForeignKey("activites_cours.id"), nullable=False, index=True)
    nom_fichier = db.Column(db.String(255), nullable=False)
    contenu = db.deferred(db.Column(db.LargeBinary, nullable=False))
    taille = db.Column(db.Integer, nullable=False, default=0)
    date_ajout = db.Column(db.DateTime, default=maintenant)

    activite = db.relationship("ActiviteCours", back_populates="fichiers")


class ChapitreLivre(AppartientEcole, db.Model):
    __tablename__ = "chapitres_livre"

    id = db.Column(db.Integer, primary_key=True)
    activite_id = db.Column(db.Integer, db.ForeignKey("activites_cours.id"), nullable=False, index=True)
    titre = db.Column(db.String(150), nullable=False)
    contenu = db.Column(db.Text, nullable=False, default="")
    sous_chapitre = db.Column(db.Boolean, nullable=False, default=False)
    position = db.Column(db.Integer, nullable=False, default=0)

    activite = db.relationship("ActiviteCours", back_populates="chapitres")


class QuestionQuiz(AppartientEcole, db.Model):
    __tablename__ = "questions_quiz"

    id = db.Column(db.Integer, primary_key=True)
    activite_id = db.Column(db.Integer, db.ForeignKey("activites_cours.id"), nullable=False, index=True)
    enonce = db.Column(db.Text, nullable=False)
    type = db.Column(db.String(20), nullable=False, default="qcm")  # qcm | vrai_faux
    plusieurs_reponses = db.Column(db.Boolean, nullable=False, default=False)
    points = db.Column(db.Float, nullable=False, default=1)
    explication = db.Column(db.Text)
    position = db.Column(db.Integer, nullable=False, default=0)

    activite = db.relationship("ActiviteCours", back_populates="questions")
    choix = db.relationship("ChoixQuestion", back_populates="question", cascade="all, delete-orphan",
                            order_by="ChoixQuestion.position")


class ChoixQuestion(AppartientEcole, db.Model):
    __tablename__ = "choix_questions"

    id = db.Column(db.Integer, primary_key=True)
    question_id = db.Column(db.Integer, db.ForeignKey("questions_quiz.id"), nullable=False, index=True)
    texte = db.Column(db.String(500), nullable=False)
    correct = db.Column(db.Boolean, nullable=False, default=False)
    position = db.Column(db.Integer, nullable=False, default=0)

    question = db.relationship("QuestionQuiz", back_populates="choix")


class RemiseDevoir(AppartientEcole, db.Model):
    __tablename__ = "remises_devoir"
    __table_args__ = (db.UniqueConstraint("activite_id", "eleve_id", name="uq_remise_activite_eleve"),)

    id = db.Column(db.Integer, primary_key=True)
    activite_id = db.Column(db.Integer, db.ForeignKey("activites_cours.id"), nullable=False, index=True)
    eleve_id = db.Column(db.Integer, db.ForeignKey("eleves.id"), nullable=False, index=True)
    texte = db.Column(db.Text)
    nom_fichier = db.Column(db.String(255))
    fichier = db.deferred(db.Column(db.LargeBinary))
    date_remise = db.Column(db.DateTime)
    note = db.Column(db.Float)
    commentaire = db.Column(db.Text)
    date_correction = db.Column(db.DateTime)

    activite = db.relationship("ActiviteCours")
    eleve = db.relationship("Eleve")


class TentativeQuiz(AppartientEcole, db.Model):
    __tablename__ = "tentatives_quiz"

    id = db.Column(db.Integer, primary_key=True)
    activite_id = db.Column(db.Integer, db.ForeignKey("activites_cours.id"), nullable=False, index=True)
    eleve_id = db.Column(db.Integer, db.ForeignKey("eleves.id"), nullable=False, index=True)
    debut = db.Column(db.DateTime, nullable=False, default=maintenant)
    fin = db.Column(db.DateTime)
    score = db.Column(db.Float)
    score_max = db.Column(db.Float)
    reponses = db.Column(db.Text)  # JSON {question_id: [choix_id, ...]}

    activite = db.relationship("ActiviteCours")
    eleve = db.relationship("Eleve")

    @property
    def note(self):
        """Score ramené au barème de l'activité."""
        if self.score is None or not self.score_max:
            return None
        return round(self.score / self.score_max * self.activite.note_sur, 2)


class MessageForum(AppartientEcole, db.Model):
    """Un sujet (parent_id vide) ou une réponse d'un forum de cours."""
    __tablename__ = "messages_forum"

    id = db.Column(db.Integer, primary_key=True)
    activite_id = db.Column(db.Integer, db.ForeignKey("activites_cours.id"), nullable=False, index=True)
    parent_id = db.Column(db.Integer, db.ForeignKey("messages_forum.id"), index=True)
    auteur_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    titre = db.Column(db.String(150))
    texte = db.Column(db.Text, nullable=False)
    masque = db.Column(db.Boolean, nullable=False, default=False)
    date = db.Column(db.DateTime, default=maintenant)

    auteur = db.relationship("User")
    reponses = db.relationship("MessageForum", order_by="MessageForum.date")


class AchevementActivite(AppartientEcole, db.Model):
    __tablename__ = "achevements_activite"
    __table_args__ = (db.UniqueConstraint("activite_id", "eleve_id", name="uq_achevement_activite_eleve"),)

    id = db.Column(db.Integer, primary_key=True)
    activite_id = db.Column(db.Integer, db.ForeignKey("activites_cours.id"), nullable=False, index=True)
    eleve_id = db.Column(db.Integer, db.ForeignKey("eleves.id"), nullable=False, index=True)
    date = db.Column(db.DateTime, default=maintenant)


class RappelEcheance(AppartientEcole, db.Model):
    """Rappel déjà envoyé pour un devoir ou un quiz (un seul par échéance)."""
    __tablename__ = "rappels_echeance"

    id = db.Column(db.Integer, primary_key=True)
    activite_id = db.Column(db.Integer, db.ForeignKey("activites_cours.id"), nullable=False, unique=True)
    date_limite = db.Column(db.DateTime)
    date_envoi = db.Column(db.DateTime, default=maintenant)
