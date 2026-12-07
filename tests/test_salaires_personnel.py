"""Salaires : seuls les membres du personnel sont proposés."""

from tests.conftest import connecter


def test_ni_parent_ni_eleve_dans_la_liste_des_salaries(client, db, creer_utilisateur):
    creer_utilisateur("Compta", "c@t.td", "comptable")
    creer_utilisateur("Prof Salarié", "prof@t.td", "enseignant")
    creer_utilisateur("Parent Visiteur", "p@t.td", "parent")
    creer_utilisateur("Élève Inscrit", "e@t.td", "eleve")
    connecter(client, "c@t.td")
    page = client.get("/salaires/nouveau").get_data(as_text=True)
    assert "Prof Salarié" in page and "Compta" in page
    assert "Parent Visiteur" not in page and "Élève Inscrit" not in page


def test_totaux_des_salaires_ecrits_avec_separateur(client, db, creer_utilisateur):
    from app.models.salaire import Salaire

    prof = creer_utilisateur("Prof", "prof@t.td", "enseignant")
    creer_utilisateur("Compta", "c@t.td", "comptable")
    db.session.add(Salaire(personnel_id=prof.id, mois=1, annee=2026, montant=125000, statut="impaye"))
    db.session.commit()
    connecter(client, "c@t.td")
    page = client.get("/salaires/").get_data(as_text=True)
    assert "125000 FCFA" not in page and "table-large" in page
