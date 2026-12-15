from app.models.tenant import AppartientEcole
from datetime import datetime

from app.extensions import db
from app.services.temps import maintenant

TYPES_RESSOURCE = ["livre", "cours", "exercice", "video"]
LIBELLES_TYPE = {"livre": "Livre", "cours": "Cours", "exercice": "Exercice", "video": "Vidéo"}
# Public d'une ressource : toute l'école, ou le personnel seulement
# (corrigés, guides du maître... invisibles des parents et des élèves).
PUBLICS_RESSOURCE = {"tous": "Toute l'école", "personnel": "Personnel seulement"}


class Ressource(AppartientEcole, db.Model):
    __tablename__ = "ressources"

    id = db.Column(db.Integer, primary_key=True)
    titre = db.Column(db.String(150), nullable=False)
    type = db.Column(db.String(20), nullable=False, default="cours")
    matiere = db.Column(db.String(80))
    description = db.Column(db.Text)
    nom_fichier = db.Column(db.String(255), nullable=False)
    ajoute_par_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    date_ajout = db.Column(db.DateTime, default=maintenant)

    # Le bibliothécaire peut verrouiller une ressource sensible ou rare :
    # elle reste consultable en ligne (lecture inline) mais ne peut plus
    # être téléchargée ni sortir dans un export groupé (sept. 2026).
    consultation_sur_place = db.Column(db.Boolean, default=False, nullable=False)
    public = db.Column(db.String(20), nullable=False, default="tous")

    # Le fichier lui-même est stocké EN BASE (pas sur le disque du
    # serveur) : Render efface le disque à chaque redéploiement sur le
    # plan gratuit, ce qui rendait les fichiers introuvables après coup
    # (constaté sept. 2026). La base de données, elle, est persistante.
    # Chargé seulement au téléchargement, jamais pour afficher la liste.
    contenu = db.deferred(db.Column(db.LargeBinary))
    type_mime = db.Column(db.String(100))

    # Page de couverture (petite image JPEG) : choisie à l'ajout, ou tirée
    # de la première page du document. `couverture_mime` vaut « aucune »
    # quand on a essayé sans succès - voir services/couvertures.py.
    couverture = db.deferred(db.Column(db.LargeBinary))
    couverture_mime = db.Column(db.String(40))

    ajoute_par = db.relationship("User")

    @property
    def a_une_couverture(self):
        """Faut-il demander l'image de couverture au serveur ? Oui si elle
        existe, ou si elle peut encore être tirée du document."""
        from app.services.couvertures import AUCUNE, couverture_possible

        if self.couverture_mime == AUCUNE:
            return False
        return bool(self.couverture_mime) or couverture_possible(self.nom_fichier)

    def __repr__(self):
        return f"<Ressource {self.titre}>"
