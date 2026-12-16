from app.models.tenant import AppartientEcole
from datetime import datetime, timedelta

from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash

from app.extensions import db
from app.services.temps import maintenant

ROLES = [
    "developpeur",
    "super_administrateur",
    "fondateur",
    "administrateur_general",
    "directeur_primaire",
    "directeur_college",
    "secretaire",
    "comptable",
    "responsable_pedagogique",
    "bibliothecaire",
    "personnel",
    "enseignant",
    "eleve",
    "parent",
]

LIBELLES_ROLES = {
    "developpeur": "Développeur", "super_administrateur": "Super-administrateur", "fondateur": "Fondateur",
    "administrateur_general": "Administrateur général", "directeur_primaire": "Directeur du primaire",
    "directeur_college": "Directeur du collège", "secretaire": "Secrétaire", "comptable": "Comptable",
    "responsable_pedagogique": "Responsable pédagogique", "bibliothecaire": "Bibliothécaire",
    "personnel": "Personnel", "enseignant": "Enseignant", "eleve": "Élève", "parent": "Parent",
}

# Rôles dont on considère qu'ils font partie de la direction / administration
# générale de l'école (accès large aux modules de gestion).
ROLES_DIRECTION = [
    "fondateur", "administrateur_general", "directeur_primaire", "directeur_college",
    "super_administrateur",
]

# Un directeur de cycle (contrairement à fondateur/administrateur_general) est
# restreint à ses propres classes - voir app/services/cycles.py.
ROLES_DIRECTEUR_CYCLE = ["directeur_primaire", "directeur_college"]

# Rôles de personnel administratif / support (accès plus ciblé, un module chacun).
ROLES_PERSONNEL = ["secretaire", "comptable", "responsable_pedagogique", "bibliothecaire", "personnel"]

STATUTS = ["en_attente", "actif", "refuse", "verrouille"]


class User(AppartientEcole, UserMixin, db.Model):
    __tablename__ = "users"
    __table_args__ = (
        db.UniqueConstraint("ecole_id", "email", name="uq_users_ecole_email"),
        db.UniqueConstraint("ecole_id", "telephone", name="uq_users_ecole_telephone"),
    )

    id = db.Column(db.Integer, primary_key=True)
    nom_complet = db.Column(db.String(120), nullable=False)
    prenom = db.Column(db.String(60))
    nom = db.Column(db.String(60))
    profession = db.Column(db.String(100))
    # Une même adresse (ou un même numéro) peut avoir un compte dans plusieurs
    # écoles : l'unicité se vérifie par école (index uq_users_ecole_*).
    email = db.Column(db.String(120), nullable=False, index=True)
    telephone = db.Column(db.String(30), index=True)
    genre = db.Column(db.String(1))
    mot_de_passe_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(40), nullable=False)
    statut = db.Column(db.String(20), nullable=False, default="en_attente")
    # Langue de l'interface choisie par la personne : "fr" ou "ar" (oct. 2026).
    langue = db.Column(db.String(2), nullable=False, default="fr")
    date_creation = db.Column(db.DateTime, default=maintenant)

    ecole_id = db.Column(db.Integer, db.ForeignKey("ecoles.id"), index=True)
    ecole = db.relationship("Ecole", back_populates="utilisateurs")

    # Vérification de l'email - code à usage unique envoyé une seule fois,
    # à l'inscription (pas à chaque connexion, décision de la direction,
    # sept. 2026). Les mêmes colonnes/méthodes servent pour ça.
    code_2fa = db.Column(db.String(6))
    code_2fa_expiration = db.Column(db.DateTime)
    email_verifie = db.Column(db.Boolean, default=False, nullable=False)

    # Blocage temporaire après plusieurs mots de passe faux d'affilée.
    echecs_connexion = db.Column(db.Integer, default=0, nullable=False)
    bloque_jusqua = db.Column(db.DateTime)
    # Codes faux saisis pour le code en cours (connexion ou vérification
    # d'email) : gardé en base, pas dans le cookie du navigateur, qu'on
    # pourrait rejouer pour essayer des codes sans limite.
    essais_code = db.Column(db.Integer, default=0, nullable=False)
    # Change à chaque nouveau mot de passe : les sessions ouvertes avant
    # (un téléphone perdu, un cookie volé) ne sont plus reconnues.
    version_session = db.Column(db.Integer, default=0, nullable=False)
    # Double vérification par application (services/totp.py) : secret
    # partagé avec le téléphone (chiffré), actif une fois un premier code
    # saisi, et dernier pas de temps accepté (un code ne sert qu'une fois).
    totp_secret = db.Column(db.String(255))
    totp_actif = db.Column(db.Boolean, default=False, nullable=False)
    totp_dernier_pas = db.Column(db.Integer)
    # Compte créé par l'administration : mot de passe provisoire à changer
    # à la première connexion.
    mot_de_passe_provisoire = db.Column(db.Boolean, default=False, nullable=False, server_default="0")
    # Dernière connexion réussie (console de la plateforme).
    derniere_connexion = db.Column(db.DateTime)

    def set_mot_de_passe(self, mot_de_passe):
        self.mot_de_passe_hash = generate_password_hash(mot_de_passe)
        self.version_session = (self.version_session or 0) + 1

    def get_id(self):
        version = self.version_session or 0
        return f"{self.id}.{version}" if version else str(self.id)

    def verifier_mot_de_passe(self, mot_de_passe):
        return check_password_hash(self.mot_de_passe_hash, mot_de_passe)

    def generer_code_2fa(self):
        import secrets  # tirage imprévisible, contrairement à random
        self.code_2fa = f"{secrets.randbelow(1_000_000):06d}"
        self.code_2fa_expiration = maintenant() + timedelta(minutes=10)
        self.essais_code = 0
        return self.code_2fa

    def noter_code_faux(self, maximum=5):
        """Compte un code faux ; au-delà de `maximum`, le code est annulé.
        Retourne True quand le code vient d'être annulé."""
        self.essais_code = (self.essais_code or 0) + 1
        if self.essais_code >= maximum:
            self.invalider_code_2fa()
            return True
        return False

    def verifier_code_2fa(self, code):
        if not self.code_2fa or not self.code_2fa_expiration:
            return False
        if maintenant() > self.code_2fa_expiration:
            return False
        # Comparaison en temps constant : le temps de réponse ne dit rien
        # sur le nombre de chiffres justes.
        import hmac
        return hmac.compare_digest(code.strip().encode("utf-8"), self.code_2fa.encode("utf-8"))

    def invalider_code_2fa(self):
        self.code_2fa = None
        self.code_2fa_expiration = None

    @property
    def is_active(self):
        # Redéfinit UserMixin.is_active : un compte "en_attente" ou "refuse"
        # ne peut pas se connecter tant que le secrétaire ne l'a pas approuvé.
        return self.statut == "actif"

    def __repr__(self):
        return f"<User {self.email} ({self.role}, {self.statut})>"
