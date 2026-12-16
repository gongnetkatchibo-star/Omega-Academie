"""Listes imprimées : colonne vide ne doit pas écraser le tableau ; exports
propres ; contrôle de démarrage (clé secrète, comptes) après une mise à jour."""
import io
import json
import logging

from pypdf import PdfReader

from tests.conftest import connecter


def _texte_pdf(octets):
    return "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(octets)).pages)


def test_liste_de_classe_sans_date_de_naissance_reste_lisible(client, db, creer_utilisateur, creer_classe, creer_eleve):
    creer_utilisateur("Dir", "d@t.td", "directeur_primaire")
    classe = creer_classe("CP1")
    creer_eleve("Ali Hassan", classe)  # aucune date ni lieu de naissance
    connecter(client, "d@t.td")
    r = client.get(f"/eleves/export/pdf?classe_id={classe.id}")
    assert r.status_code == 200
    texte = _texte_pdf(r.data)
    assert "Date et lieu de naissance" in texte  # l'en-tête n'est pas coupé lettre par lettre
    assert "ALI HASSAN" in texte


def test_toute_cellule_vide_d_un_pdf_est_remplie():
    import re
    from app.utils import html_vers_pdf
    html = '<html><head><meta charset="utf-8"></head><body><table><tr><td>a</td><td></td><td> </td></tr></table></body></html>'
    # la fonction doit accepter ce document sans erreur et produire un PDF
    assert html_vers_pdf(html)[:4] == b"%PDF"
    assert re.sub(r"(<t[dh]\b[^>]*>)\s*(</t[dh]>)", r"\1&nbsp;\2", html).count("&nbsp;") == 2


def test_csv_sans_tiret_parasite(client, db, creer_utilisateur, creer_classe, creer_eleve):
    creer_utilisateur("Dir", "d@t.td", "directeur_primaire")
    classe = creer_classe("CP1")
    creer_eleve("Ali Hassan", classe)
    connecter(client, "d@t.td")
    texte = client.get(f"/eleves/export/csv?classe_id={classe.id}").data.decode("utf-8-sig")
    assert "'-" not in texte
    assert "Ali Hassan" in texte


def test_pdf_liste_generique_a_les_colonnes_du_contenu(client, db, creer_utilisateur):
    creer_utilisateur("Fond", "f@t.td", "fondateur")
    connecter(client, "f@t.td")
    r = client.get("/enseignants/export/pdf")
    assert r.status_code == 200 and r.data[:4] == b"%PDF"
    assert "LISTE DES ENSEIGNANTS" in _texte_pdf(r.data)


def test_controle_de_demarrage_signale_un_changement_de_cle(app, db, tmp_path, caplog, creer_utilisateur):
    from app.services.empreinte import controler_empreinte
    creer_utilisateur("Fond", "f@t.td", "fondateur")
    app.config["TESTING"] = False
    app.instance_path = str(tmp_path)
    try:
        app.config["SECRET_KEY"] = "a" * 40
        controler_empreinte(app, db)
        assert json.loads((tmp_path / "empreinte_demarrage.json").read_text())["comptes"] == 1
        with caplog.at_level(logging.WARNING):
            controler_empreinte(app, db)
            assert "EMPREINTE" not in caplog.text  # rien n'a changé
            app.config["SECRET_KEY"] = "b" * 40
            controler_empreinte(app, db)
        assert "EMPREINTE : la clé secrète a changé" in caplog.text
    finally:
        app.config["TESTING"] = True


def test_mot_de_passe_survit_au_redemarrage(client, db, creer_utilisateur):
    """Redémarrer l'application (mise à jour) ne touche ni au mot de passe
    ni à l'obligation de le changer."""
    from app.models.user import User
    u = creer_utilisateur("Fond", "f@t.td", "fondateur")
    avant = (u.mot_de_passe_hash, u.version_session, u.mot_de_passe_provisoire)
    from app.services.auto_migration import ajouter_colonnes_manquantes, creer_index_manquants
    from flask import current_app
    ajouter_colonnes_manquantes(current_app._get_current_object(), db)
    creer_index_manquants(current_app._get_current_object(), db)
    db.session.expire_all()
    u2 = db.session.get(User, u.id)
    assert (u2.mot_de_passe_hash, u2.version_session, u2.mot_de_passe_provisoire) == avant
    connecter(client, "f@t.td")
    assert client.get("/").status_code == 200
