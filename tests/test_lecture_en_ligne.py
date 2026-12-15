"""Documents lus dans le navigateur, sans téléchargement forcé (déc. 2026) :
PDF produits par l'application, ressources de la bibliothèque, pièces
jointes des annonces (images comprises)."""

import io

from tests.conftest import connecter

PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
       b"\x00\x00\x00\rIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\xc9\xfe\x92\xef\x00\x00\x00\x00IEND\xaeB`\x82")


def _publier(client, fichier=None):
    donnees = {"titre": "Sortie scolaire", "contenu": "Voir l'affiche.", "destinataire": "tous"}
    if fichier:
        donnees["fichier"] = fichier
    return client.post("/communication/nouvelle", data=donnees, content_type="multipart/form-data", follow_redirects=True)


def test_en_tetes_inline_et_attachment():
    from app.utils import en_ligne, piece_jointe, lisible_en_ligne, est_image

    assert en_ligne("bulletin 6e A.pdf").startswith('inline; filename="bulletin_6e_A.pdf"')
    assert piece_jointe("liste.csv").startswith("attachment; ")
    assert lisible_en_ligne("Cours.PDF") and lisible_en_ligne("photo.jpeg") and est_image("a.webp")
    # Jamais de page ni de dessin vectoriel affichés dans le site.
    for nom in ("page.html", "dessin.svg", "notes.docx", "sans_extension", None):
        assert not lisible_en_ligne(nom) and not est_image(nom)


def test_liste_pdf_ouverte_dans_le_navigateur_et_tableur_telecharge(client, db, creer_utilisateur, creer_classe, creer_eleve):
    classe = creer_classe("6e A", 1)
    creer_eleve("Awa", classe)
    creer_utilisateur("Sec", "s@t.td", "secretaire")
    connecter(client, "s@t.td")
    pdf = client.get(f"/eleves/export/pdf?classe_id={classe.id}")
    assert pdf.status_code == 200 and pdf.mimetype == "application/pdf" and pdf.data.startswith(b"%PDF")
    assert pdf.headers["Content-Disposition"].startswith("inline; filename=")
    # Le lecteur PDF du navigateur reste blanc sous « sandbox » ou « object-src 'none' ».
    politique = pdf.headers["Content-Security-Policy"]
    assert "sandbox" not in politique and "object-src" not in politique and "default-src 'none'" in politique
    # Les pages, elles, gardent la politique du site.
    assert "object-src 'none'" in client.get("/eleves/").headers["Content-Security-Policy"]
    for fmt in ("csv", "xlsx"):
        assert client.get(f"/eleves/export/{fmt}?classe_id={classe.id}").headers["Content-Disposition"].startswith("attachment")


def test_image_jointe_a_une_annonce_affichee_et_ouverte_en_ligne(client, db, creer_utilisateur):
    from app.models.annonce import Annonce

    creer_utilisateur("Fondateur", "fond@t.td", "fondateur")
    creer_utilisateur("Parent", "parent@t.td", "parent")
    connecter(client, "fond@t.td")
    page = _publier(client, (io.BytesIO(PNG), "Affiche sortie.png")).get_data(as_text=True)
    assert "Annonce publiée." in page
    db.session.remove()
    annonce = Annonce.query.one()
    assert annonce.nom_fichier == "Affiche_sortie.png" and annonce.fichier_mime == "image/png"

    client.post("/auth/deconnexion")
    connecter(client, "parent@t.td")
    adresse = f"/communication/{annonce.id}/fichier"
    for page in (client.get("/communication/"), client.get(f"/communication/{annonce.id}")):
        texte = page.get_data(as_text=True)
        assert f'<img class="annonce-image" src="{adresse}"' in texte and "Ouvrir la pièce jointe" in texte
    r = client.get(adresse)
    assert r.status_code == 200 and r.data == PNG and r.mimetype == "image/png"
    assert r.headers["Content-Disposition"].startswith("inline")
    politique = r.headers["Content-Security-Policy"]
    assert "default-src 'none'" in politique and "sandbox" not in politique and "script-src" not in politique
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert client.get(adresse + "?telecharger=1").headers["Content-Disposition"].startswith("attachment")


def test_document_word_joint_reste_un_telechargement(client, db, creer_utilisateur):
    from app.models.annonce import Annonce

    creer_utilisateur("Fondateur", "fond@t.td", "fondateur")
    connecter(client, "fond@t.td")
    _publier(client, (io.BytesIO(b"PK\x03\x04 contenu"), "Reglement.docx"))
    db.session.remove()
    annonce = Annonce.query.one()
    r = client.get(f"/communication/{annonce.id}/fichier")
    assert r.headers["Content-Disposition"].startswith("attachment") and "Content-Security-Policy" in r.headers
    page = client.get("/communication/").get_data(as_text=True)
    assert "annonce-image" not in page and "Télécharger la pièce jointe" in page


def test_piece_jointe_ajoutee_remplacee_puis_retiree_en_modifiant(client, db, creer_utilisateur):
    from app.models.annonce import Annonce

    creer_utilisateur("Fondateur", "fond@t.td", "fondateur")
    connecter(client, "fond@t.td")
    _publier(client)
    db.session.expire_all()
    annonce_id = Annonce.query.one().id
    adresse = f"/communication/{annonce_id}/modifier"
    base = {"titre": "Sortie scolaire", "contenu": "Voir l'affiche."}

    def envoyer(**plus):
        reponse = client.post(adresse, data={**base, **plus}, content_type="multipart/form-data", follow_redirects=True)
        db.session.expire_all()
        return reponse.get_data(as_text=True), db.session.get(Annonce, annonce_id)

    page, annonce = envoyer(fichier=(io.BytesIO(PNG), "photo.png"))
    assert "Annonce corrigée." in page and annonce.nom_fichier == "photo.png" and annonce.fichier == PNG

    # Un type refusé ne touche ni au texte ni à la pièce déjà jointe.
    page, annonce = envoyer(titre="Autre titre", fichier=(io.BytesIO(b"MZ"), "virus.exe"))
    assert "non autorisé" in page and annonce.titre == "Sortie scolaire" and annonce.nom_fichier == "photo.png"

    page, annonce = envoyer(fichier=(io.BytesIO(b"%PDF-1.4 programme"), "programme.pdf"))
    assert annonce.nom_fichier == "programme.pdf" and annonce.fichier_mime == "application/pdf"

    page, annonce = envoyer(retirer_fichier="on")
    assert annonce.nom_fichier is None and annonce.fichier is None
    assert client.get(f"/communication/{annonce_id}/fichier").status_code == 404


def test_bibliotheque_lecture_en_ligne_et_telechargement(client, db, creer_utilisateur):
    from app.models.ressource import Ressource

    creer_utilisateur("Prof", "prof@t.td", "enseignant")
    connecter(client, "prof@t.td")
    for titre, nom, verrou in (("Libre", "cours.pdf", None), ("Sur place", "annales.pdf", "on"), ("Fiche", "fiche.docx", None)):
        donnees = {"titre": titre, "type": "cours", "fichier": (io.BytesIO(b"%PDF-1.4 " + titre.encode()), nom)}
        if verrou:
            donnees["consultation_sur_place"] = verrou
        client.post("/bibliotheque/nouvelle", data=donnees, content_type="multipart/form-data")
    db.session.expire_all()
    ressources = {r.titre: r.id for r in Ressource.query.all()}
    assert len(ressources) == 3

    libre = client.get(f"/bibliotheque/{ressources['Libre']}/telecharger")
    assert libre.mimetype == "application/pdf" and libre.headers["Content-Disposition"].startswith("inline")
    assert "sandbox" not in libre.headers["Content-Security-Policy"]
    assert client.get(f"/bibliotheque/{ressources['Libre']}/telecharger?telecharger=1").headers["Content-Disposition"].startswith("attachment")

    # Consultation sur place d'un PDF : jamais remis, lu page par page.
    for suffixe in ("", "?telecharger=1"):
        sur_place = client.get(f"/bibliotheque/{ressources['Sur place']}/telecharger{suffixe}")
        assert sur_place.status_code == 302 and sur_place.headers["Location"].endswith(f"/bibliotheque/{ressources['Sur place']}/lire")

    assert client.get(f"/bibliotheque/{ressources['Fiche']}/telecharger").headers["Content-Disposition"].startswith("attachment")

    page = client.get("/bibliotheque/").get_data(as_text=True)
    assert page.count("Lire en ligne") == 1 and page.count("Consulter en ligne") == 1


def test_pdf_verrouille_lu_en_images_sans_fichier(client, db, creer_utilisateur):
    from pypdf import PdfWriter

    from app.models.ressource import Ressource

    tampon = io.BytesIO()
    pdf = PdfWriter()
    pdf.add_blank_page(width=300, height=400)
    pdf.add_blank_page(width=300, height=400)
    pdf.write(tampon)

    creer_utilisateur("Prof", "prof@t.td", "enseignant")
    connecter(client, "prof@t.td")
    client.post("/bibliotheque/nouvelle", content_type="multipart/form-data", data={
        "titre": "Annales", "type": "cours", "consultation_sur_place": "on", "fichier": (io.BytesIO(tampon.getvalue()), "annales.pdf")})
    db.session.expire_all()
    rid = Ressource.query.filter_by(titre="Annales").first().id

    page = client.get(f"/bibliotheque/{rid}/lire")
    html = page.get_data(as_text=True)
    assert page.status_code == 200 and html.count("/page/") == 2 and "application/pdf" not in html
    assert page.headers["Cache-Control"] == "no-store"
    image = client.get(f"/bibliotheque/{rid}/page/1")
    assert image.mimetype == "image/jpeg" and image.data[:2] == b"\xff\xd8" and image.headers["Cache-Control"] == "no-store"
    assert client.get(f"/bibliotheque/{rid}/page/3").status_code == 404


def test_filigrane_sans_nom_de_personne(client, db, creer_utilisateur, monkeypatch):
    """Le filigrane porte le nom de l'école, jamais celui du lecteur ni de
    qui a mis le document en ligne (demande de la direction, déc. 2026)."""
    import io as _io
    from PIL import Image
    from app.models.ressource import Ressource
    from app.services import lecture_protegee

    vus = []
    original = lecture_protegee.page_en_jpeg
    monkeypatch.setattr(lecture_protegee, "page_en_jpeg", lambda c, n, etiquette: vus.append(etiquette) or original(c, n, etiquette))
    auteur = creer_utilisateur("Christia Katchibo", "c@t.td", "fondateur")
    tampon = _io.BytesIO()
    Image.new("RGB", (60, 40), (200, 10, 10)).save(tampon, "PNG")
    r = Ressource(titre="Carte", type="cours", nom_fichier="carte.png", contenu=tampon.getvalue(),
                  consultation_sur_place=True, public="tous", ajoute_par_id=auteur.id)
    db.session.add(r)
    db.session.commit()
    connecter(client, "c@t.td")
    assert client.get(f"/bibliotheque/{r.id}/page/1").mimetype == "image/jpeg"
    from app.models.ecole import Ecole
    ecole = db.session.get(Ecole, 1)
    assert vus == [ecole.sigle or ecole.nom]
