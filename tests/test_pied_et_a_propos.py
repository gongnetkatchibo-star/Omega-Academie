"""Pied de page (droits d'auteur) et page publique « À propos » (déc. 2026)."""

from tests.conftest import connecter


def test_a_propos_est_publique_et_liee_depuis_l_accueil(client):
    from app.services.temps import maintenant

    accueil = client.get("/").get_data(as_text=True)
    assert f"© {maintenant().year} Toumaï Edu School" in accueil and 'href="/a-propos"' in accueil
    page = client.get("/a-propos")
    texte = page.get_data(as_text=True)
    assert page.status_code == 200 and "Notre mission" in texte
    assert "Tous droits réservés." in texte and "Nos engagements" in texte


def test_logo_de_la_plateforme_sur_les_pages_publiques(client):
    for adresse in ("/", "/a-propos", "/auth/connexion"):
        assert "images/logo-toumai.svg" in client.get(adresse).get_data(as_text=True), adresse
    logo = client.get("/static/images/logo-toumai.svg")
    assert logo.status_code == 200 and logo.mimetype == "image/svg+xml" and b"<script" not in logo.data
    for icone in ("icone-192.png", "icone-512.png", "icone-masquable-512.png", "icone-apple-180.png"):
        assert client.get(f"/static/images/application/{icone}").data.startswith(b"\x89PNG"), icone


def test_contact_affiche_seulement_s_il_est_configure(client, app):
    assert "Nous contacter" not in client.get("/a-propos").get_data(as_text=True)
    app.config["PLATEFORME_EMAIL_SUPPORT"] = "contact@exemple.td"
    try:
        assert "mailto:contact@exemple.td" in client.get("/a-propos").get_data(as_text=True)
    finally:
        app.config.pop("PLATEFORME_EMAIL_SUPPORT", None)


def test_pied_de_page_dans_l_espace_connecte(client, db, creer_utilisateur):
    creer_utilisateur("Parent", "p@t.td", "parent")
    connecter(client, "p@t.td")
    # /classes/ a sa propre variable « annee_courante » : elle ne doit pas casser le pied.
    for adresse in ("/", "/a-propos", "/communication/", "/aide"):
        page = client.get(adresse).get_data(as_text=True)
        assert 'class="pied-site"' in page and "Tous droits réservés." in page
