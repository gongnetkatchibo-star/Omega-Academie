"""Dossier d'un élève : matricule modifiable, et suppression définitive
d'un élève inscrit par erreur (refusée s'il a des paiements ou des notes)."""

from tests.conftest import connecter


def _formulaire(eleve, **champs):
    return dict({"nom_complet": eleve.nom_complet, "sexe": eleve.sexe or "", "matricule": eleve.matricule}, **champs)


def test_matricule_modifiable_dans_le_dossier(client, db, creer_utilisateur, creer_classe, creer_eleve):
    from app.models.eleve import Eleve
    from app.models.journal import JournalAction

    classe = creer_classe("CP1")
    awa = creer_eleve("Awa Deby", classe, matricule="ET-CP1-001")
    creer_eleve("Ali Moussa", classe, matricule="ET26-CP1-002")
    creer_utilisateur("Secrétaire", "s@t.com", "secretaire")
    connecter(client, "s@t.com")

    assert 'name="matricule" value="ET-CP1-001"' in client.get(f"/eleves/{awa.id}/modifier").data.decode()
    r = client.post(f"/eleves/{awa.id}/modifier", data=_formulaire(awa, matricule=" et26-cp1-001 "), follow_redirects=True)
    assert "Dossier mis à jour" in r.data.decode()
    db.session.expire_all()
    assert db.session.get(Eleve, awa.id).matricule == "ET26-CP1-001"
    assert JournalAction.query.filter_by(action="changement_matricule").one().details == "Awa Deby : ET-CP1-001 › ET26-CP1-001"

    # Déjà porté par un camarade, ou mal écrit : refusé, rien ne change.
    for saisie, message in (("ET26-CP1-002", "déjà porté par Ali Moussa"), ("ET26 CP1", "ne doit contenir que"), ("", "est vide")):
        r = client.post(f"/eleves/{awa.id}/modifier", data=_formulaire(awa, matricule=saisie, nom_complet="Autre Nom"))
        assert message in r.data.decode()
        db.session.expire_all()
        eleve = db.session.get(Eleve, awa.id)
        assert (eleve.matricule, eleve.nom_complet) == ("ET26-CP1-001", "Awa Deby")


def test_suppression_d_un_eleve_inscrit_par_erreur(client, db, creer_utilisateur, creer_classe, creer_eleve):
    from app.models.absence import Absence
    from app.models.eleve import Eleve
    from app.models.historique import HistoriqueScolaire
    from app.models.journal import JournalAction
    from app.models.user import User

    classe = creer_classe("CP1")
    awa = creer_eleve("Awa Deby", classe, matricule="ET26-CP1-001")
    parent = creer_utilisateur("Parent", "p@t.com", "parent")
    compte = creer_utilisateur("Awa Deby", "et26-cp1-001@eleves.local", "eleve")
    awa.parents.append(parent)
    awa.user_id = compte.id
    db.session.add(Absence(eleve_id=awa.id, classe_id=classe.id))
    db.session.add(HistoriqueScolaire(eleve_id=awa.id, classe_id=classe.id, annee_scolaire=classe.annee_scolaire))
    db.session.commit()
    identifiant = awa.id
    creer_utilisateur("Fondateur", "f@t.com", "fondateur")
    connecter(client, "f@t.com")

    assert f"/eleves/{identifiant}/supprimer" in client.get("/eleves/").data.decode()
    r = client.post(f"/eleves/{identifiant}/supprimer", follow_redirects=True)
    assert "Awa Deby (ET26-CP1-001) a été supprimé" in r.data.decode()
    db.session.expire_all()
    assert db.session.get(Eleve, identifiant) is None
    assert Absence.query.count() == 0 and HistoriqueScolaire.query.count() == 0
    # Le parent garde son compte ; celui de l'élève est verrouillé.
    assert db.session.get(User, parent.id).statut == "actif"
    assert db.session.get(User, compte.id).statut == "verrouille"
    assert JournalAction.query.filter_by(action="suppression_eleve").count() == 1
    # Le matricule est de nouveau libre.
    assert creer_eleve("Autre", classe, matricule="ET26-CP1-001").id


def test_suppression_refusee_avec_des_paiements_ou_des_notes(client, db, creer_utilisateur, creer_classe, creer_eleve):
    from app.models.eleve import Eleve
    from app.models.note import Note

    classe = creer_classe("CP1", frais_inscription=15000)
    paye = creer_eleve("Awa Deby", classe, matricule="ET26-CP1-001")
    note = creer_eleve("Ali Moussa", classe, matricule="ET26-CP1-002")
    db.session.add(Note(eleve_id=note.id, classe_id=classe.id, matiere="Lecture", valeur=7, bareme=10,
                        trimestre="T1", annee_scolaire=classe.annee_scolaire))
    db.session.commit()
    creer_utilisateur("Fondateur", "f@t.com", "fondateur")
    connecter(client, "f@t.com")
    client.post(f"/finances/{paye.id}", data={"echeance": "inscription", "montant": "15000", "mode": "especes"})

    r = client.post(f"/eleves/{paye.id}/supprimer", follow_redirects=True)
    assert "a des paiements" in r.data.decode() and "Enregistrez plutôt son départ" in r.data.decode()
    r = client.post(f"/eleves/{note.id}/supprimer", follow_redirects=True)
    assert "a des notes" in r.data.decode()
    db.session.expire_all()
    assert Eleve.query.count() == 2


def test_suppression_reservee_a_la_direction(client, db, creer_utilisateur, creer_classe, creer_eleve):
    from app.models.eleve import Eleve

    awa = creer_eleve("Awa Deby", creer_classe("CP1"), matricule="ET26-CP1-001")
    creer_utilisateur("Secrétaire", "s@t.com", "secretaire")
    connecter(client, "s@t.com")
    assert "/supprimer" not in client.get("/eleves/").data.decode()
    assert client.post(f"/eleves/{awa.id}/supprimer").status_code == 403
    assert Eleve.query.count() == 1
