"""Comptes enseignants créés par l'administration : mot de passe
provisoire, changement obligatoire à la première connexion."""

import re

from tests.conftest import connecter


def test_creation_puis_changement_obligatoire(client, db, creer_utilisateur):
    from app.models.enseignant import Enseignant
    from app.models.user import User

    creer_utilisateur("Directeur", "directeur@test.com", "fondateur")
    connecter(client, "directeur@test.com")
    page = client.post("/enseignants/compte/nouveau", data={
        "nom_complet": "Hassan Oumar", "email": "hassan@test.com", "genre": "M", "specialite": "Maths",
    }).data.decode()
    mdp = re.search(r"Mot de passe provisoire.*?<strong[^>]*>([^<]+)</strong>", page, re.S).group(1)
    assert len(mdp) == 10
    user = User.query.filter_by(email="hassan@test.com").first()
    assert user.role == "enseignant" and user.mot_de_passe_provisoire and Enseignant.query.filter_by(user_id=user.id).count() == 1

    # Nouvelle session : l'enseignant se connecte avec le mot de passe provisoire.
    client.post("/auth/deconnexion")
    connecter(client, "hassan@test.com", mdp)
    r = client.get("/eleves/")
    assert r.status_code == 302 and "/mot-de-passe-provisoire" in r.headers["Location"]

    r = client.post("/mot-de-passe-provisoire", data={"nouveau_mot_de_passe": mdp, "confirmation": mdp})
    assert "différent" in r.data.decode()
    r = client.post("/mot-de-passe-provisoire", data={"nouveau_mot_de_passe": "12345678", "confirmation": "12345678"})
    assert "trop courant" in r.data.decode()
    r = client.post("/mot-de-passe-provisoire", data={"nouveau_mot_de_passe": "Soleil!Pala7", "confirmation": "Soleil!Pala7"})
    assert r.status_code == 302
    db.session.expire_all()
    assert not db.session.get(User, user.id).mot_de_passe_provisoire
    assert client.get("/eleves/").status_code != 302


def test_email_deja_utilise_refuse(client, creer_utilisateur):
    creer_utilisateur("Directeur", "directeur@test.com", "fondateur")
    connecter(client, "directeur@test.com")
    r = client.post("/enseignants/compte/nouveau", data={"nom_complet": "X", "email": "directeur@test.com", "genre": "F"})
    assert "existe déjà" in r.data.decode()
