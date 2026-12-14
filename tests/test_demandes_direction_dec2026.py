"""Demandes de la direction CSOA (conversation du 10/12/2026)."""
import io
import re
from datetime import date, timedelta

from tests.conftest import connecter


def test_prefixe_change_numero_garde_et_retardataires_renumerotes(client, db, creer_utilisateur, creer_classe, creer_eleve):
    from app.models.ecole import Ecole
    cp = creer_classe("CP1")
    anciens = []
    for i in range(1, 6):
        e = creer_eleve(f"Eleve {chr(90 - i)}", cp, matricule=f"OA26-CP1-{i:03d}")
        e.date_inscription = date(2026, 9, 1) + timedelta(days=i)
        anciens.append(e)
    tardifs = []
    for i in range(1, 4):
        e = creer_eleve(f"Tardif {chr(64 + i)}", cp, matricule=f"CSOA26-CP1-{i:03d}")
        e.date_inscription = date(2026, 11, 20) + timedelta(days=i)
        tardifs.append(e)
    db.session.get(Ecole, 1).prefixe_matricule = "CSOA26"
    db.session.commit()
    creer_utilisateur("Fondateur", "f@test.com", "fondateur")
    connecter(client, "f@test.com")
    page = client.get(f"/developpeur/matricules/{cp.id}").data.decode()
    noms = {e.id: e.nom_complet for e in anciens + tardifs}
    prop = {noms[int(i)]: m for i, m in re.findall(r'name="matricule_(\d+)"[^>]*value="([^"]*)"', page)}
    # Ordre d'inscription, jamais alphabétique ; seul le préfixe change.
    assert [prop[f"Eleve {chr(90 - i)}"] for i in range(1, 6)] == [f"CSOA26-CP1-{i:03d}" for i in range(1, 6)]
    assert [prop[f"Tardif {c}"] for c in "ABC"] == ["CSOA26-CP1-006", "CSOA26-CP1-007", "CSOA26-CP1-008"]


def test_l_ecole_regle_elle_meme_signataires_et_matricules(client, creer_utilisateur):
    creer_utilisateur("Fondateur", "f@test.com", "fondateur")
    connecter(client, "f@test.com")
    page = client.get("/developpeur/parametres")
    assert page.status_code == 200 and "signataire_bulletin_nom" in page.data.decode()
    assert client.get("/developpeur/matricules").status_code == 200
    assert "/developpeur/parametres" in client.get("/").data.decode()


def test_parcours_dossier_eleve_fil_et_statistiques(client, creer_utilisateur, creer_classe, creer_eleve):
    cp1 = creer_classe("CP1")
    a, b = creer_eleve("Alice A", cp1), creer_eleve("Brahim B", cp1)
    creer_utilisateur("Fondateur", "f@test.com", "fondateur")
    connecter(client, "f@test.com")
    fiche = client.get(f"/eleves/{a.id}?classe_id={cp1.id}").data.decode()
    assert f"/eleves/{b.id}?classe_id={cp1.id}" in fiche
    assert f"/eleves/?classe_id={cp1.id}" in fiche
    fil = re.sub(r"<[^>]+>", " ", re.search(r'<nav class="fil-ariane".*?</nav>', fiche, re.S).group(0)).split()
    assert fil[:5] == ["Accueil", "›", "Scolarité", "›", "Élèves"]
    assert "/statistiques" in client.get("/").data.decode()


def test_un_seul_numero_par_champ_dans_le_dossier(client, db, creer_utilisateur, creer_classe, creer_eleve):
    e = creer_eleve("Alice A", creer_classe("CP1"))
    creer_utilisateur("Fondateur", "f@test.com", "fondateur")
    connecter(client, "f@test.com")
    page = client.get(f"/eleves/{e.id}/modifier").data.decode()
    champs = dict(re.findall(r'name="([a-z_]+)"[^>]*value="([^"]*)"', page))
    champs["telephone_parent"] = "66123456 / 99123456"
    r = client.post(f"/eleves/{e.id}/modifier", data=champs, follow_redirects=True).data.decode()
    db.session.expire_all()
    assert "Un seul numéro" in r and not e.telephone_parent


def test_inscription_seulement_par_le_lien_de_l_ecole(client, db):
    from app.models.ecole import Ecole
    db.session.add(Ecole(nom="Excellence Plus", sigle="EP", prefixe_matricule="EP26", actif=True))
    db.session.commit()
    page = client.get("/auth/inscription").data.decode()
    assert "Excellence Plus" not in page and 'name="ecole_id"' not in page
    ecole = db.session.get(Ecole, 1)
    if not ecole.identifiant:
        ecole.identifiant = "ecole-test"
        db.session.commit()
    client.get(f"/e/{ecole.identifiant}")
    page = client.get("/auth/inscription").data.decode()
    assert "Excellence Plus" not in page and f'name="ecole_id" value="{ecole.id}"' in page


def _image_png():
    from PIL import Image
    tampon = io.BytesIO()
    Image.new("RGB", (40, 30), (200, 10, 10)).save(tampon, "PNG")
    return tampon.getvalue()


def test_bibliotheque_verrouillee_ne_remet_jamais_le_fichier(client, db, creer_utilisateur):
    from app.models.ressource import Ressource
    creer_utilisateur("Fondateur", "f@test.com", "fondateur")
    connecter(client, "f@test.com")
    # Image verrouillée : lue en image marquée, le fichier n'est pas remis.
    png = _image_png()
    image = Ressource(titre="Carte", type="cours", nom_fichier="carte.png", contenu=png, consultation_sur_place=True, public="tous")
    db.session.add(image)
    db.session.commit()
    r = client.get(f"/bibliotheque/{image.id}/telecharger")
    assert r.status_code == 302 and r.headers["Location"].endswith(f"/bibliotheque/{image.id}/lire")
    page = client.get(f"/bibliotheque/{image.id}/page/1")
    assert page.mimetype == "image/jpeg" and page.data != png
    # Word verrouillé (ancienne donnée) : jamais envoyé.
    word = Ressource(titre="Cours", type="cours", nom_fichier="cours.docx", contenu=b"PK\x03\x04", consultation_sur_place=True, public="tous")
    db.session.add(word)
    db.session.commit()
    r = client.get(f"/bibliotheque/{word.id}/telecharger")
    assert r.status_code == 302 and b"PK" not in r.data
    # Et on ne peut plus verrouiller un Word.
    word.consultation_sur_place = False
    db.session.commit()
    client.post(f"/bibliotheque/{word.id}/verrouiller")
    db.session.expire_all()
    assert word.consultation_sur_place is False
    r = client.post("/bibliotheque/nouvelle", data={"titre": "W", "type": "cours", "consultation_sur_place": "on",
                                                   "fichier": (io.BytesIO(b"PK\x03\x04"), "w.docx")},
                    content_type="multipart/form-data", follow_redirects=True)
    assert "seulement" in r.data.decode() or "n'est possible que" in r.data.decode()


def test_preinscription_publique_sans_liste_d_ecoles(client, db):
    from app.models.ecole import Ecole
    db.session.get(Ecole, 1).preinscriptions_ouvertes = True
    db.session.add(Ecole(nom="Excellence Plus", sigle="EP", prefixe_matricule="EP26", actif=True, preinscriptions_ouvertes=True))
    db.session.commit()
    page = client.get("/pre-inscriptions/demande").data.decode()
    assert "Excellence Plus" not in page and "lien de pré-inscription" in page
