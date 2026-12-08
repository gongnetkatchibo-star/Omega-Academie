"""Double vérification par application du téléphone (TOTP), déc. 2026."""

import re

from app.services import totp
from tests.conftest import connecter

MDP = "p12345678"


def _secret_affiche(client):
    page = client.get("/profil/double-verification").get_data(as_text=True)
    return re.search(r'<strong dir="ltr">([A-Z2-7 ]+)</strong>', page).group(1).replace(" ", "")


def _activer(client, email):
    connecter(client, email)
    client.post("/profil/double-verification", data={"action": "preparer", "mot_de_passe": MDP})
    secret = _secret_affiche(client)
    r = client.post("/profil/double-verification", data={"action": "confirmer", "code": totp.code_du_pas(secret, totp.pas_courant())},
                    follow_redirects=True)
    assert "Double vérification activée" in r.get_data(as_text=True)
    client.post("/auth/deconnexion")
    return secret


def test_code_conforme_a_la_norme():
    # Vecteur de la RFC 6238 (SHA-1, secret « 12345678901234567890 », t = 59 s).
    assert totp.code_du_pas("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", 59 // 30) == "287082"
    # Un code ne sert qu'une fois ; l'horloge peut être décalée d'un pas.
    secret, pas = totp.nouveau_secret(), totp.pas_courant()
    assert totp.pas_reconnu(secret, totp.code_du_pas(secret, pas - 1)) == pas - 1
    assert totp.pas_reconnu(secret, totp.code_du_pas(secret, pas), dernier_pas=pas) is None
    assert totp.pas_reconnu(secret, totp.code_du_pas(secret, pas - 3)) is None
    assert totp.pas_reconnu(secret, "abc") is None


def test_activation_puis_connexion_avec_le_code_de_l_application(client, db, creer_utilisateur, monkeypatch):
    from app.models.user import User

    envois = []
    monkeypatch.setattr("app.auth.routes.envoyer_email", lambda *a, **k: envois.append(a) or True)
    creer_utilisateur("Fondateur", "f@t.td", "fondateur")
    connecter(client, "f@t.td")

    # Sans le mot de passe, rien n'est préparé ; un code faux n'active rien.
    client.post("/profil/double-verification", data={"action": "preparer", "mot_de_passe": "faux"})
    assert db.session.query(User).filter_by(email="f@t.td").one().totp_secret is None
    client.post("/profil/double-verification", data={"action": "preparer", "mot_de_passe": MDP})
    secret = _secret_affiche(client)
    client.post("/profil/double-verification", data={"action": "confirmer", "code": "000000"})
    db.session.expire_all()
    compte = db.session.query(User).filter_by(email="f@t.td").one()
    assert compte.totp_actif is False
    # Le secret n'est pas lisible dans la base.
    assert secret not in compte.totp_secret

    bon_code = totp.code_du_pas(secret, totp.pas_courant())
    client.post("/profil/double-verification", data={"action": "confirmer", "code": bon_code})
    db.session.expire_all()
    assert db.session.query(User).filter_by(email="f@t.td").one().totp_actif is True
    client.post("/auth/deconnexion")

    # Connexion : le code de l'application est demandé, aucun email ne part.
    r = client.post("/auth/connexion", data={"email": "f@t.td", "mot_de_passe": MDP})
    assert r.headers["Location"].endswith("/auth/code-connexion")
    assert envois == []
    assert "Code de l&#39;application" in client.get("/auth/code-connexion").get_data(as_text=True) \
        or "Code de l'application" in client.get("/auth/code-connexion").get_data(as_text=True)
    assert client.get("/eleves/").status_code in (302, 401, 403)
    # Le code qui a servi à l'activation ne ressert pas.
    r = client.post("/auth/code-connexion", data={"code": bon_code}, follow_redirects=True)
    assert "Code invalide" in r.get_data(as_text=True)
    r = client.post("/auth/code-connexion", data={"code": totp.code_du_pas(secret, totp.pas_courant() + 1)})
    assert r.status_code == 302
    assert client.get("/eleves/").status_code == 200


def test_codes_faux_repetes_bloquent_le_compte(client, db, creer_utilisateur):
    from app.models.user import User

    creer_utilisateur("Comptable", "c@t.td", "comptable")
    _activer(client, "c@t.td")
    client.post("/auth/connexion", data={"email": "c@t.td", "mot_de_passe": MDP})
    for _ in range(5):
        r = client.post("/auth/code-connexion", data={"code": "000000"})
    assert r.headers["Location"].endswith("/auth/connexion")
    db.session.expire_all()
    assert db.session.query(User).filter_by(email="c@t.td").one().bloque_jusqua is not None
    r = connecter(client, "c@t.td")
    assert "bloqué" in r.get_data(as_text=True)


def test_sans_telephone_le_code_part_par_email(client, creer_utilisateur, monkeypatch):
    envois = []

    def faux_envoi(destinataires, sujet, corps, **_):
        envois.append(corps)
        return True
    monkeypatch.setattr("app.auth.routes.envoyer_email", faux_envoi)
    creer_utilisateur("Directeur", "d@t.td", "directeur_college")
    _activer(client, "d@t.td")
    client.post("/auth/connexion", data={"email": "d@t.td", "mot_de_passe": MDP})
    client.post("/auth/code-connexion/par-email")
    code = re.search(r"\b(\d{6})\b", envois[-1]).group(1)
    assert client.post("/auth/code-connexion", data={"code": code}).status_code == 302
    assert client.get("/eleves/").status_code == 200


def test_retrait_avec_le_mot_de_passe_et_roles_concernes(client, db, creer_utilisateur):
    from app.models.user import User

    creer_utilisateur("Fondateur", "f@t.td", "fondateur")
    creer_utilisateur("Enseignant", "e@t.td", "enseignant")
    secret = _activer(client, "f@t.td")
    client.post("/auth/connexion", data={"email": "f@t.td", "mot_de_passe": MDP})
    client.post("/auth/code-connexion", data={"code": totp.code_du_pas(secret, totp.pas_courant() + 1)})
    client.post("/profil/double-verification", data={"action": "retirer", "mot_de_passe": "faux"})
    db.session.expire_all()
    assert db.session.query(User).filter_by(email="f@t.td").one().totp_actif is True
    client.post("/profil/double-verification", data={"action": "retirer", "mot_de_passe": MDP})
    db.session.expire_all()
    compte = db.session.query(User).filter_by(email="f@t.td").one()
    assert (compte.totp_actif, compte.totp_secret) == (False, None)
    client.post("/auth/deconnexion")

    # Plus de code demandé ; et la page n'est pas proposée aux autres rôles.
    r = client.post("/auth/connexion", data={"email": "e@t.td", "mot_de_passe": MDP})
    assert not r.headers["Location"].endswith("/auth/code-connexion")
    assert client.get("/profil/double-verification").status_code == 403
    assert "Double vérification" not in client.get("/profil").get_data(as_text=True)


def test_cle_secrete_changee_retour_au_fonctionnement_sans_application(app, client, creer_utilisateur):
    creer_utilisateur("Fondateur", "f@t.td", "fondateur")
    _activer(client, "f@t.td")
    app.config["SECRET_KEY"] = "une-autre-cle-pour-ce-test"
    r = client.post("/auth/connexion", data={"email": "f@t.td", "mot_de_passe": MDP})
    assert not r.headers["Location"].endswith("/auth/code-connexion")
