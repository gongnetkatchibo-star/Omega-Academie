"""Dossier élève complet : champs, photo, modification."""

import io

from PIL import Image

from tests.conftest import connecter


def _photo(taille=(1200, 1600), forme="JPEG"):
    tampon = io.BytesIO()
    Image.new("RGB", taille, (30, 90, 160)).save(tampon, forme)
    tampon.seek(0)
    return tampon


def test_inscription_avec_dossier_complet_et_photo(client, db, creer_utilisateur, creer_classe):
    from app.models.eleve import Eleve

    creer_utilisateur("Sec", "s@t.com", "secretaire")
    classe = creer_classe(nom="CE1", niveau=3)
    connecter(client, "s@t.com")
    r = client.post("/eleves/nouveau", data={
        "nom_complet": "Awa Mahamat", "classe_id": classe.id, "sexe": "F", "date_naissance": "2017-03-04",
        "lieu_naissance": "Pala", "nationalite": "Tchadienne", "adresse": "Quartier Zalbi",
        "nom_pere": "Mahamat Ali", "nom_mere": "Achta Brahim", "telephone_parent": "+23566112233",
        "personne_urgence": "Oncle Hassan", "telephone_urgence": "+23599001122", "ecole_origine": "École du Centre",
        "photo": (_photo(), "awa.jpg"),
    }, content_type="multipart/form-data", follow_redirects=True)
    page = r.get_data(as_text=True)
    db.session.expire_all()
    eleve = Eleve.query.one()
    assert (eleve.lieu_naissance, eleve.nationalite, eleve.nom_mere) == ("Pala", "Tchadienne", "Achta Brahim")
    assert eleve.telephone_parent == "+23566112233" and eleve.ecole_origine == "École du Centre"
    assert "à Pala" in page and "Oncle Hassan" in page and f"/eleves/{eleve.id}/photo" in page

    # La photo est réduite et convertie, jamais stockée telle quelle.
    image = Image.open(io.BytesIO(eleve.photo))
    assert max(image.size) == 400 and eleve.photo_mime == "image/jpeg" and len(eleve.photo) < 60_000
    r = client.get(f"/eleves/{eleve.id}/photo")
    assert r.status_code == 200 and r.headers["Content-Type"] == "image/jpeg"


def test_modifier_le_dossier(client, db, creer_utilisateur, creer_classe, creer_eleve):
    from app.models.eleve import Eleve

    creer_utilisateur("Sec", "s@t.com", "secretaire")
    eleve = creer_eleve("Ancien Nom", creer_classe())
    eid = eleve.id
    connecter(client, "s@t.com")
    assert "Modifier le dossier" in client.get(f"/eleves/{eid}").get_data(as_text=True)
    r = client.post(f"/eleves/{eid}/modifier", data={
        "nom_complet": "Nouveau Nom", "sexe": "M", "date_naissance": "2016-01-02", "nationalite": "Tchadienne",
        "photo": (_photo(forme="PNG"), "p.png"),
    }, content_type="multipart/form-data", follow_redirects=True)
    assert "Dossier mis à jour" in r.get_data(as_text=True)
    db.session.expire_all()
    eleve = db.session.get(Eleve, eid)
    assert eleve.nom_complet == "Nouveau Nom" and str(eleve.date_naissance) == "2016-01-02" and eleve.photo

    client.post(f"/eleves/{eid}/modifier", data={"nom_complet": "Nouveau Nom", "retirer_photo": "on"},
                content_type="multipart/form-data")
    db.session.expire_all()
    assert db.session.get(Eleve, eid).photo is None
    assert client.get(f"/eleves/{eid}/photo").status_code == 404


def test_fichier_qui_n_est_pas_une_image_refuse(client, db, creer_utilisateur, creer_classe, creer_eleve):
    from app.models.eleve import Eleve

    creer_utilisateur("Sec", "s@t.com", "secretaire")
    eid = creer_eleve("Élève", creer_classe()).id
    connecter(client, "s@t.com")
    r = client.post(f"/eleves/{eid}/modifier", data={
        "nom_complet": "Nom Changé", "photo": (io.BytesIO(b"pas une image"), "faux.jpg", "image/jpeg"),
    }, content_type="multipart/form-data", follow_redirects=True)
    assert "pas une image valide" in r.get_data(as_text=True)
    db.session.expire_all()
    assert db.session.get(Eleve, eid).nom_complet == "Élève"  # rien n'est enregistré


def test_modification_et_photo_protegees(client, db, creer_utilisateur, creer_classe, creer_eleve):
    creer_utilisateur("Parent", "p@t.com", "parent")
    eleve = creer_eleve("Élève", creer_classe())
    eleve.photo, eleve.photo_mime = b"x", "image/jpeg"
    db.session.commit()
    connecter(client, "p@t.com")
    assert client.get(f"/eleves/{eleve.id}/modifier").status_code == 403
    assert client.get(f"/eleves/{eleve.id}/photo").status_code == 404  # pas son enfant


def test_changer_un_eleve_de_classe(client, db, creer_utilisateur, creer_classe, creer_eleve):
    """Le dossier se modifie depuis la liste et la fiche, classe comprise ;
    l'historique de l'année suit l'élève."""
    from app.models.eleve import Eleve
    from app.models.historique import HistoriqueScolaire

    creer_utilisateur("Sec", "s@t.com", "secretaire")
    creer_utilisateur("Dir", "d@t.com", "directeur_primaire")
    cm1, cm2, sixieme = creer_classe(nom="CM1", niveau=5), creer_classe(nom="CM2", niveau=6), creer_classe(nom="6EME", niveau=7)
    eleve = creer_eleve("Awa Classe", cm1)
    eid, matricule = eleve.id, eleve.matricule
    db.session.add(HistoriqueScolaire(eleve_id=eid, classe_id=cm1.id, annee_scolaire=cm1.annee_scolaire, resultat="en_cours"))
    db.session.commit()

    connecter(client, "s@t.com")
    assert f"/eleves/{eid}/modifier" in client.get("/eleves/").get_data(as_text=True)
    formulaire = client.get(f"/eleves/{eid}/modifier").get_data(as_text=True)
    assert 'name="classe_id"' in formulaire and "CM2" in formulaire
    r = client.post(f"/eleves/{eid}/modifier", data={"nom_complet": "Awa Classe", "sexe": "F", "classe_id": str(cm2.id)},
                    content_type="multipart/form-data", follow_redirects=True)
    assert "Dossier mis à jour" in r.get_data(as_text=True)
    db.session.expire_all()
    eleve = db.session.get(Eleve, eid)
    assert eleve.classe_id == cm2.id and eleve.matricule == matricule and eleve.sexe == "F"
    lignes = HistoriqueScolaire.query.filter_by(eleve_id=eid).all()
    assert [l.classe_id for l in lignes] == [cm2.id]  # pas de doublon dans l'historique

    # Date de naissance dans le futur : refusée, rien ne change.
    r = client.post(f"/eleves/{eid}/modifier", data={"nom_complet": "Autre Nom", "date_naissance": "2999-01-01"},
                    content_type="multipart/form-data", follow_redirects=True)
    assert "Date de naissance invalide" in r.get_data(as_text=True)
    db.session.expire_all()
    assert db.session.get(Eleve, eid).nom_complet == "Awa Classe"

    # Un directeur du primaire ne l'envoie pas dans une classe du collège.
    client.post("/auth/deconnexion")
    connecter(client, "d@t.com")
    r = client.post(f"/eleves/{eid}/modifier", data={"nom_complet": "Awa Classe", "classe_id": str(sixieme.id)},
                    content_type="multipart/form-data", follow_redirects=True)
    assert "Classe introuvable" in r.get_data(as_text=True)
    db.session.expire_all()
    assert db.session.get(Eleve, eid).classe_id == cm2.id
