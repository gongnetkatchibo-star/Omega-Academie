"""Signataire propre à chaque type de document."""

from tests.conftest import connecter


def test_signataire_par_type_avec_repli(client, db, creer_utilisateur):
    from app.models.parametre import ParametreEtablissement
    from app.services.documents_officiels import signataire_par_defaut

    p = ParametreEtablissement.get()
    p.nom_directeur, p.titre_directeur = "M. Directeur", "Directeur"
    db.session.commit()
    assert signataire_par_defaut("bulletin")["nom"] == "M. Directeur"

    creer_utilisateur("Fondateur", "fondateur@test.com", "fondateur")
    creer_utilisateur("Dev", "dev@test.com", "developpeur")
    connecter(client, "dev@test.com")
    page = client.get("/developpeur/parametres").data.decode()
    assert "signataire_bulletin_nom" in page
    data = {"nom": "Ecole", "sigle": "ET", "prefixe_matricule": "ET26", "nom_directeur": "M. Directeur", "titre_directeur": "Directeur",
            "genre_directeur": "M", "signataire_bulletin_nom": "Mme Primaire", "signataire_bulletin_qualite": "Directrice du primaire",
            "signataire_bulletin_genre": "F"}
    client.post("/developpeur/parametres", data=data)
    db.session.expire_all()
    assert signataire_par_defaut("bulletin") == {"nom": "Mme Primaire", "qualite": "Directrice du primaire", "genre": "F"}
    assert signataire_par_defaut("certificat")["nom"] == "M. Directeur"
