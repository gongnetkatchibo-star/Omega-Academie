from app.models.tenant import AppartientEcole
from app.extensions import db


class ParametreEtablissement(AppartientEcole, db.Model):
    """Réglages propres à chaque école : signataire proposé par défaut
    sur les documents générés (une ligne par école)."""
    __tablename__ = "parametres_etablissement"

    id = db.Column(db.Integer, primary_key=True)
    nom_directeur = db.Column(db.String(120))
    titre_directeur = db.Column(db.String(120), default="Directeur")
    genre_directeur = db.Column(db.String(1), default="M")
    # Bulletins, certificats, attestations et reçus en français et en
    # arabe côte à côte (oct. 2026).
    documents_bilingues = db.Column(db.Boolean, nullable=False, default=False)
    # Signature et cachet imprimés sur les documents (sinon : à la main).
    signature_imprimee = db.Column(db.Boolean, nullable=False, default=False)
    # Caisse arrêtée jusqu'à cette date incluse : plus aucun mouvement ne
    # peut y être ajouté, corrigé ou supprimé (audit oct. 2026).
    date_cloture_caisse = db.Column(db.Date)
    # Dates limites de paiement de l'année en cours ; au-delà, ce qui
    # reste dû sur l'échéance est compté en retard.
    date_limite_inscription = db.Column(db.Date)
    date_limite_tranche_1 = db.Column(db.Date)
    date_limite_tranche_2 = db.Column(db.Date)
    # Découpage de l'année (services/periodes.py) et cycles proposés à la
    # création des classes, en plus du primaire et du collège (oct. 2026).
    systeme_periodes = db.Column(db.String(20), nullable=False, default="trimestres")
    cycle_maternelle = db.Column(db.Boolean, nullable=False, default=False)
    cycle_lycee = db.Column(db.Boolean, nullable=False, default=False)
    # Modèle de bulletin imprimé (services/modele_bulletin.py) ; vide :
    # le bulletin standard de la plateforme. Les lignes qui suivent
    # complètent l'en-tête du modèle officiel (tutelle, email, direction).
    modele_bulletin = db.Column(db.String(20))
    delegation_provinciale = db.Column(db.String(120))
    inspection_departementale = db.Column(db.String(120))
    delegation_arabe = db.Column(db.String(160))
    inspection_arabe = db.Column(db.String(160))
    email_documents = db.Column(db.String(120))
    directeur_primaire = db.Column(db.String(120))
    # Signataires propres à un type de document (JSON : {type: {nom, qualite, genre}}) ;
    # sans entrée, le signataire par défaut ci-dessus s'applique.
    signataires_json = db.Column(db.Text)

    @staticmethod
    def get():
        parametre = ParametreEtablissement.query.first()
        if parametre is None:
            parametre = ParametreEtablissement(titre_directeur="Directeur", genre_directeur="M")
            db.session.add(parametre)
            db.session.commit()
        return parametre
