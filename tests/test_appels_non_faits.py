"""Tableau de bord : les classes dont l'appel du jour manque."""

from datetime import date, timedelta

import pytest

from tests.conftest import connecter

MARDI = date(2026, 12, 8)


@pytest.fixture
def ecole(db, creer_utilisateur, creer_classe, creer_eleve):
    from app.models.absence import AppelFait

    creer_utilisateur("Dir", "d@t.com", "fondateur")
    a, b = creer_classe(nom="CM1", niveau=5), creer_classe(nom="CE2", niveau=4)
    creer_eleve("Awa", a, matricule="ET-1")
    creer_eleve("Ben", b, matricule="ET-2")
    db.session.add(AppelFait(classe_id=a.id, date=MARDI - timedelta(days=1)))
    db.session.commit()
    return a, b


def _manquants(jour, classes):
    from app.services.tableau_de_bord import _appels_manquants

    return [c.nom for c in _appels_manquants(jour, list(classes), set())]


def test_les_classes_sans_appel_sont_listees(db, ecole):
    from app.models.absence import AppelFait

    a, b = ecole
    assert _manquants(MARDI, ecole) == ["CM1", "CE2"]
    db.session.add(AppelFait(classe_id=a.id, date=MARDI))
    db.session.commit()
    assert _manquants(MARDI, ecole) == ["CE2"]


def test_pas_d_alerte_le_dimanche_en_vacances_ou_sans_usage(db, ecole):
    from app.models.calendrier import EvenementCalendrier

    assert _manquants(date(2026, 12, 13), ecole) == []
    assert _manquants(MARDI + timedelta(days=30), ecole) == []
    db.session.add(EvenementCalendrier(titre="Congé", type="ferie", date_debut=MARDI, date_fin=MARDI))
    db.session.commit()
    assert _manquants(MARDI, ecole) == []


def test_un_appel_sans_absent_est_enregistre_et_affiche(client, db, monkeypatch, ecole, creer_utilisateur):
    from app.models.absence import AppelFait
    from app.models.enseignant import Enseignant, Affectation
    from app.services import tableau_de_bord, temps

    a, _b = ecole
    prof = creer_utilisateur("Prof", "p@t.com", "enseignant")
    profil = Enseignant(user_id=prof.id)
    db.session.add(profil)
    db.session.commit()
    db.session.add(Affectation(enseignant_id=profil.id, classe_id=a.id, matiere="Maths"))
    db.session.commit()
    a_id = a.id
    connecter(client, "p@t.com")
    client.post(f"/absences/classe/{a_id}", data={})
    client.post(f"/absences/classe/{a_id}", data={})
    assert AppelFait.query.filter_by(classe_id=a_id, date=temps.aujourd_hui()).count() == 1
    client.post("/auth/deconnexion")

    monkeypatch.setattr(tableau_de_bord, "_appels_manquants", lambda jour, classes, ids: classes[:1])
    connecter(client, "d@t.com")
    page = client.get("/").get_data(as_text=True)
    assert "Appels non faits" in page and "Appel pas encore fait :" in page
    assert 'href="/#absences-du-jour"' in page
