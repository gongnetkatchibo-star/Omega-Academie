"""Accueil d'une école : réseaux, site web et globe (déc. 2026)."""
from tests.conftest import connecter


def _ecole(db, **champs):
    from app.models.ecole import Ecole
    e = db.session.get(Ecole, 1)
    e.identifiant = e.identifiant or "ecole-test"
    for k, v in champs.items():
        setattr(e, k, v)
    db.session.commit()
    return e


def test_seuls_les_liens_renseignes_apparaissent_au_centre(client, db):
    e = _ecole(db, ville="Pala", lien_facebook="https://facebook.com/csoa", whatsapp="+23566123456")
    page = client.get(f"/e/{e.identifiant}").data.decode()
    assert 'class="reseaux-ecole"' in page
    assert 'href="https://facebook.com/csoa"' in page and 'href="https://wa.me/23566123456"' in page
    assert "reseau-linkedin" not in page and "reseau-site" not in page
    assert 'data-lat="9.36"' in page and 'data-etiquette="Pala · ET"' in page
    assert 'rel="noopener noreferrer"' in page


def test_aucun_lien_aucune_barre(client, db):
    e = _ecole(db, ville="Ville inconnue")
    page = client.get(f"/e/{e.identifiant}").data.decode()
    assert "reseaux-ecole" not in page and 'data-lat="15.4"' in page


def test_la_direction_renseigne_et_les_liens_pieges_sont_refuses(client, db, creer_utilisateur):
    from app.models.ecole import Ecole
    e = _ecole(db)
    creer_utilisateur("Fondateur", "f@t.td", "fondateur")
    connecter(client, "f@t.td")
    base = {"nom": e.nom, "sigle": e.sigle, "prefixe_matricule": e.prefixe_matricule}
    r = client.post("/developpeur/parametres", data={**base, "lien_facebook": "https://facebook.evil.com/x",
                                                     "site_web": "javascript:alert(1)", "whatsapp": "66123456 / 99123456"},
                    follow_redirects=True).data.decode()
    assert "facebook.com" in r and "https://" in r and "Un seul numéro" in r
    db.session.expire_all()
    assert db.session.get(Ecole, 1).lien_facebook is None
    client.post("/developpeur/parametres", data={**base, "lien_facebook": "facebook.com/csoa", "lien_linkedin": "https://www.linkedin.com/company/csoa",
                                                 "site_web": "https://csoa.td", "whatsapp": "66 12 34 56"})
    db.session.expire_all()
    e = db.session.get(Ecole, 1)
    assert (e.lien_facebook, e.lien_linkedin, e.site_web, e.whatsapp) == (
        "https://facebook.com/csoa", "https://www.linkedin.com/company/csoa", "https://csoa.td", "+23566123456")
