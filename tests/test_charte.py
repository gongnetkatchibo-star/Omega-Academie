"""Charte « couleurs du Tchad » : logo, polices et couleurs (déc. 2026)."""

import os
import re

from app.services.theme import contraste_avec_blanc

STATIQUE = os.path.join(os.path.dirname(__file__), "..", "app", "static")


def _lire(*chemin):
    with open(os.path.join(STATIQUE, *chemin), encoding="utf-8") as fichier:
        return fichier.read()


def test_toutes_les_polices_de_la_feuille_de_style_existent(client):
    fichiers = re.findall(r'url\("\.\./(fonts/[^"]+)"\)', _lire("css", "style.css"))
    assert "fonts/nunito-sans.woff2" in fichiers and "fonts/poppins-800.woff2" in fichiers
    for fichier in fichiers:
        assert client.get(f"/static/{fichier}").status_code == 200, fichier


def test_couleurs_lisibles():
    css = _lire("css", "style.css")
    for variable in ("--navy", "--gold"):
        couleur = re.search(rf"{variable}: (#[0-9A-Fa-f]{{6}});", css).group(1)
        assert contraste_avec_blanc(couleur) >= 4.5, variable


def test_logo_dessine_sans_dependre_d_une_police():
    """Le nom en arc est tracé en courbes : même rendu sur tous les appareils."""
    logo = _lire("images", "logo-toumai.svg")
    assert "<text" not in logo and "#0A3A9A" in logo and "#D7263D" in logo
