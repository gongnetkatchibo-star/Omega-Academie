"""Pages de couverture de la bibliothèque (numérique et livres papier)."""

import io

from PIL import Image

from tests.conftest import connecter


def _image(taille=(900, 1200), forme="PNG"):
    tampon = io.BytesIO()
    Image.new("RGB", taille, (30, 90, 160)).save(tampon, forme)
    tampon.seek(0)
    return tampon


def _texte(reponse):
    return reponse.get_data(as_text=True)


def test_couverture_tiree_du_document_ou_dessinee(client, db, creer_utilisateur):
    from app.models.ressource import Ressource

    creer_utilisateur("Biblio", "b@t.td", "bibliothecaire")
    connecter(client, "b@t.td")
    client.post("/bibliotheque/nouvelle", data={"titre": "Carte du Tchad", "type": "cours", "fichier": (_image(), "carte.png")},
                content_type="multipart/form-data")
    client.post("/bibliotheque/nouvelle", data={"titre": "Notes de cours", "type": "cours",
                                                "fichier": (io.BytesIO(b"du texte"), "notes.txt")},
                content_type="multipart/form-data")
    # Un PDF illisible n'empêche pas l'ajout : sa couverture est dessinée.
    client.post("/bibliotheque/nouvelle", data={"titre": "Faux PDF", "type": "livre",
                                                "fichier": (io.BytesIO(b"pas un pdf"), "faux.pdf")},
                content_type="multipart/form-data")
    carte = Ressource.query.filter_by(titre="Carte du Tchad").one()
    notes = Ressource.query.filter_by(titre="Notes de cours").one()
    faux = Ressource.query.filter_by(titre="Faux PDF").one()

    r = client.get(f"/bibliotheque/{carte.id}/couverture")
    assert r.status_code == 200 and r.headers["Content-Type"] == "image/jpeg"
    largeur, hauteur = Image.open(io.BytesIO(r.get_data())).size
    assert largeur <= 360 and hauteur <= 480  # réduite, jamais l'image d'origine
    assert client.get(f"/bibliotheque/{notes.id}/couverture").status_code == 404
    assert client.get(f"/bibliotheque/{faux.id}/couverture").status_code == 404

    page = _texte(client.get("/bibliotheque/"))
    assert f"/bibliotheque/{carte.id}/couverture" in page
    assert f"/bibliotheque/{notes.id}/couverture" not in page and f"/bibliotheque/{faux.id}/couverture" not in page
    assert page.count("couverture-defaut-titre") == 3  # le titre reste écrit sous chaque image


def test_couverture_choisie_a_l_ajout_et_modifiable(client, db, creer_utilisateur):
    from app.models.ressource import Ressource

    creer_utilisateur("Biblio", "b@t.td", "bibliothecaire")
    connecter(client, "b@t.td")
    client.post("/bibliotheque/nouvelle", data={
        "titre": "Grammaire", "type": "livre", "fichier": (io.BytesIO(b"contenu"), "grammaire.docx"),
        "couverture": (_image(), "couv.png"),
    }, content_type="multipart/form-data")
    ressource = Ressource.query.one()
    assert client.get(f"/bibliotheque/{ressource.id}/couverture").status_code == 200

    r = client.post(f"/bibliotheque/{ressource.id}/modifier", data={
        "titre": "Grammaire CM2", "type": "livre", "matiere": "Français", "public": "personnel", "retirer_couverture": "on",
    }, content_type="multipart/form-data", follow_redirects=True)
    assert "Ressource mise à jour" in _texte(r)
    db.session.expire_all()
    ressource = Ressource.query.one()
    assert (ressource.titre, ressource.matiere, ressource.public) == ("Grammaire CM2", "Français", "personnel")
    assert client.get(f"/bibliotheque/{ressource.id}/couverture").status_code == 404

    r = client.post(f"/bibliotheque/{ressource.id}/modifier", data={
        "titre": "Grammaire CM2", "type": "livre", "couverture": (io.BytesIO(b"pas une image"), "x.png", "image/png"),
    }, content_type="multipart/form-data", follow_redirects=True)
    assert "pas une image valide" in _texte(r)


def test_ancienne_ressource_recoit_sa_couverture_a_la_premiere_demande(client, db, creer_utilisateur):
    from app.models.ressource import Ressource

    biblio = creer_utilisateur("Biblio", "b@t.td", "bibliothecaire")
    ancienne = Ressource(titre="Ancienne", type="cours", nom_fichier="schema.png", contenu=_image().getvalue(),
                         type_mime="image/png", ajoute_par_id=biblio.id)
    db.session.add(ancienne)
    db.session.commit()
    connecter(client, "b@t.td")
    assert f"/bibliotheque/{ancienne.id}/couverture" in _texte(client.get("/bibliotheque/"))
    assert client.get(f"/bibliotheque/{ancienne.id}/couverture").status_code == 200
    db.session.expire_all()
    assert db.session.get(Ressource, ancienne.id).couverture_mime == "image/jpeg"


def test_couverture_et_modification_protegees(client, db, creer_utilisateur):
    from app.models.ressource import Ressource

    biblio = creer_utilisateur("Biblio", "b@t.td", "bibliothecaire")
    creer_utilisateur("Parent", "p@t.td", "parent")
    creer_utilisateur("Prof", "prof@t.td", "enseignant")
    corrige = Ressource(titre="Corrigé", type="exercice", nom_fichier="c.png", contenu=_image().getvalue(),
                        public="personnel", ajoute_par_id=biblio.id)
    db.session.add(corrige)
    db.session.commit()
    connecter(client, "p@t.td")
    assert client.get(f"/bibliotheque/{corrige.id}/couverture").status_code == 404
    assert client.get(f"/bibliotheque/{corrige.id}/modifier").status_code == 403
    client.post("/auth/deconnexion")
    # Un enseignant ne modifie que les ressources qu'il a ajoutées.
    connecter(client, "prof@t.td")
    assert client.get(f"/bibliotheque/{corrige.id}/modifier").status_code == 403


def test_photo_de_couverture_d_un_livre_papier(client, db, creer_utilisateur):
    from app.models.livre import Livre

    creer_utilisateur("Biblio", "b@t.td", "bibliothecaire")
    connecter(client, "b@t.td")
    client.post("/bibliotheque/livres/nouveau", data={
        "titre": "Le Petit Prince", "auteur": "Saint-Exupéry", "exemplaires": "2", "couverture": (_image(forme="JPEG"), "pp.jpg"),
    }, content_type="multipart/form-data")
    livre = Livre.query.one()
    assert client.get(f"/bibliotheque/livres/{livre.id}/couverture").status_code == 200
    page = _texte(client.get("/bibliotheque/livres/"))
    assert f"/bibliotheque/livres/{livre.id}/couverture" in page and "Le Petit Prince" in page

    client.post(f"/bibliotheque/livres/{livre.id}", data={"titre": "Le Petit Prince", "exemplaires": "2", "retirer_couverture": "on"},
                content_type="multipart/form-data")
    assert client.get(f"/bibliotheque/livres/{livre.id}/couverture").status_code == 404
    assert f"/bibliotheque/livres/{livre.id}/couverture" not in _texte(client.get("/bibliotheque/livres/"))
