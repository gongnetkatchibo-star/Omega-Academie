"""Logo et polices de la plateforme (déc. 2026)."""

import os
import re

STATIQUE = os.path.join(os.path.dirname(__file__), "..", "app", "static")


def _lire(*chemin):
    with open(os.path.join(STATIQUE, *chemin), encoding="utf-8") as fichier:
        return fichier.read()


def test_toutes_les_polices_de_la_feuille_de_style_existent(client):
    fichiers = re.findall(r'url\("\.\./(fonts/[^"]+)"\)', _lire("css", "style.css"))
    assert "fonts/nunito-sans.woff2" in fichiers and "fonts/poppins-800.woff2" in fichiers
    for fichier in fichiers:
        assert client.get(f"/static/{fichier}").status_code == 200, fichier


def test_logo_dessine_sans_dependre_d_une_police():
    """Le nom en arc est tracé en courbes : même rendu sur tous les appareils."""
    logo = _lire("images", "logo-toumai.svg")
    assert "<text" not in logo and "#0A3A9A" in logo and "#D7263D" in logo


def test_un_logo_d_ecole_ne_s_ouvre_pas_seul(client, db, creer_utilisateur):
    from app.models.ecole import Ecole
    from tests.conftest import connecter

    ecole = db.session.get(Ecole, 1)
    ecole.logo, ecole.logo_mime = b"\x89PNG-essai", "image/png"
    db.session.commit()
    creer_utilisateur("Fondateur", "f@t.td", "fondateur")
    connecter(client, "f@t.td")
    page = client.get("/etablissement/logo", headers={"Sec-Fetch-Dest": "image", "Sec-Fetch-Site": "same-origin"})
    assert page.status_code == 200 and page.headers["Cross-Origin-Resource-Policy"] == "same-origin"
    assert client.get("/etablissement/logo", headers={"Sec-Fetch-Dest": "document"}).status_code == 403
    assert client.get("/etablissement/logo", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403


def test_interface_en_anglais_avec_repli_en_francais(client, creer_utilisateur, creer_classe):
    from tests.conftest import connecter

    creer_utilisateur("Fondateur", "fondateur@test.com", "fondateur")
    connecter(client, "fondateur@test.com")
    client.get("/langue/en")
    page = client.get("/eleves/").data.decode()
    assert '<html lang="en" dir="ltr">' in page and "Skip to content" in page and "Students" in page
    assert 'href="/langue/fr"' in page and 'href="/langue/ar"' in page
