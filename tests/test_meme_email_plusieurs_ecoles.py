"""Une même adresse email peut avoir un compte dans plusieurs écoles."""
import pytest
from sqlalchemy.exc import IntegrityError

from app.models.ecole import Ecole
from app.models.user import User


@pytest.fixture
def deux_ecoles(db):
    a = Ecole(nom="Ecole A", identifiant="ecole-a")
    b = Ecole(nom="Ecole B", identifiant="ecole-b")
    db.session.add_all([a, b])
    db.session.commit()
    return a, b


def _poster(client, email, mdp):
    return client.post("/auth/connexion", data={"email": email, "mot_de_passe": mdp}, follow_redirects=False)


def test_meme_email_dans_deux_ecoles_est_accepte(db, deux_ecoles, creer_utilisateur):
    a, b = deux_ecoles
    creer_utilisateur("Awa", "awa@x.td", "enseignant", ecole_id=a.id)
    creer_utilisateur("Awa", "awa@x.td", "enseignant", ecole_id=b.id)
    assert User.query.execution_options(tous_etablissements=True).filter_by(email="awa@x.td").count() == 2


def test_meme_email_deux_fois_dans_la_meme_ecole_reste_interdit(db, deux_ecoles, creer_utilisateur):
    a, _ = deux_ecoles
    creer_utilisateur("Awa", "awa@x.td", "enseignant", ecole_id=a.id)
    with pytest.raises(IntegrityError):
        creer_utilisateur("Awa bis", "awa@x.td", "enseignant", ecole_id=a.id)
    db.session.rollback()


def test_connexion_mots_de_passe_differents_ouvre_la_bonne_ecole(client, db, deux_ecoles, creer_utilisateur, app):
    app.config["WTF_CSRF_ENABLED"] = False
    a, b = deux_ecoles
    ua = creer_utilisateur("Awa", "awa@x.td", "enseignant", ecole_id=a.id, mot_de_passe="Alpha-12345")
    ub = creer_utilisateur("Awa", "awa@x.td", "enseignant", ecole_id=b.id, mot_de_passe="Bravo-67890")
    r = _poster(client, "awa@x.td", "Bravo-67890")
    assert r.status_code == 302
    with client.session_transaction() as s:
        assert s["_user_id"].startswith(f"{ub.id}.")
    client.post("/auth/deconnexion")
    client.get("/e/ecole-a")  # on change d'école avec le lien de l'autre école
    r = _poster(client, "awa@x.td", "Alpha-12345")
    with client.session_transaction() as s:
        assert s["_user_id"].startswith(f"{ua.id}.")


def test_connexion_mauvais_mot_de_passe_refuse(client, db, deux_ecoles, creer_utilisateur, app):
    app.config["WTF_CSRF_ENABLED"] = False
    a, b = deux_ecoles
    creer_utilisateur("Awa", "awa@x.td", "enseignant", ecole_id=a.id)
    creer_utilisateur("Awa", "awa@x.td", "enseignant", ecole_id=b.id)
    r = _poster(client, "awa@x.td", "faux-faux-faux")
    assert r.status_code == 200 and b"incorrect" in r.data


def test_meme_mot_de_passe_sans_lien_d_ecole_demande_le_lien(client, db, deux_ecoles, creer_utilisateur, app):
    app.config["WTF_CSRF_ENABLED"] = False
    a, b = deux_ecoles
    creer_utilisateur("Awa", "awa@x.td", "enseignant", ecole_id=a.id)
    creer_utilisateur("Awa", "awa@x.td", "enseignant", ecole_id=b.id)
    r = _poster(client, "awa@x.td", "p12345678")
    assert r.status_code == 200 and "lien de votre établissement" in r.data.decode()
    with client.session_transaction() as s:
        assert "_user_id" not in s


def test_lien_de_l_ecole_oriente_directement_dans_cette_ecole(client, db, deux_ecoles, creer_utilisateur, app):
    app.config["WTF_CSRF_ENABLED"] = False
    a, b = deux_ecoles
    ua = creer_utilisateur("Awa", "awa@x.td", "enseignant", ecole_id=a.id)
    ub = creer_utilisateur("Awa", "awa@x.td", "enseignant", ecole_id=b.id)
    for lien, attendu in (("ecole-b", ub), ("ecole-a", ua)):
        client.post("/auth/deconnexion")
        client.get(f"/e/{lien}")
        r = _poster(client, "awa@x.td", "p12345678")
        assert r.status_code == 302
        with client.session_transaction() as s:
            assert s["_user_id"].startswith(f"{attendu.id}.")


def test_lien_d_une_ecole_ou_le_mot_de_passe_differe(client, db, deux_ecoles, creer_utilisateur, app):
    """Le mot de passe de l'autre école ne donne pas accès à celle du lien."""
    app.config["WTF_CSRF_ENABLED"] = False
    a, b = deux_ecoles
    creer_utilisateur("Awa", "awa@x.td", "enseignant", ecole_id=a.id, mot_de_passe="Alpha-12345")
    creer_utilisateur("Awa", "awa@x.td", "enseignant", ecole_id=b.id, mot_de_passe="Bravo-67890")
    client.get("/e/ecole-b")
    r = _poster(client, "awa@x.td", "Alpha-12345")
    assert r.status_code == 200 and b"incorrect" in r.data
    with client.session_transaction() as s:
        assert "_user_id" not in s


def test_jeton_de_reinitialisation_vise_le_bon_compte(db, deux_ecoles, creer_utilisateur):
    from app.auth.routes import generer_token_reset, compte_depuis_token
    a, b = deux_ecoles
    creer_utilisateur("Awa", "awa@x.td", "enseignant", ecole_id=a.id)
    ub = creer_utilisateur("Awa", "awa@x.td", "enseignant", ecole_id=b.id)
    assert compte_depuis_token(generer_token_reset(ub)).id == ub.id


def test_page_de_connexion_sans_suggestion_de_mot_de_passe(client):
    page = client.get("/auth/connexion").data.decode()
    assert 'autocomplete="new-password"' not in page
    assert 'autocomplete="current-password"' not in page
    assert page.count('autocomplete="off"') >= 3  # formulaire, identifiant, mot de passe
