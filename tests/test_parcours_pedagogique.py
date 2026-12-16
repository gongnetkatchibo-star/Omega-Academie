"""Parcours d'ensemble de la vie pédagogique (audit déc. 2026) : profil
enseignant et affectation, emploi du temps, cahier de textes, suivi des
cours, calendrier, alertes - des modules jusque-là peu couverts."""

from datetime import timedelta

from tests.conftest import connecter


def _texte_pdf(pdf):
    from io import BytesIO
    from pypdf import PdfReader
    return " ".join(" ".join(p.extract_text() for p in PdfReader(BytesIO(pdf)).pages).split())


def _changer_de_compte(client, email):
    client.post("/auth/deconnexion")
    return connecter(client, email)


def test_de_l_affectation_au_cahier_de_textes(client, db, creer_utilisateur, creer_classe, creer_eleve):
    from app.models.cahier_textes import SeanceCahier
    from app.models.emploi_du_temps import Creneau
    from app.models.enseignant import Affectation, Enseignant
    from app.models.suivi_cours import SuiviCours
    from app.services.temps import aujourd_hui

    creer_utilisateur("Fondateur", "f@t.com", "fondateur")
    prof = creer_utilisateur("Mahamat Saleh", "prof@t.com", "enseignant")
    classe = creer_classe("6e", niveau=7)
    autre = creer_classe("5e", niveau=8)
    eleve = creer_eleve("Awa Deby", classe, matricule="ET26-6E-001")
    jour = aujourd_hui()

    # --- Direction : profil enseignant, affectation, emploi du temps
    connecter(client, "f@t.com")
    r = client.post("/enseignants/nouveau", data={"user_id": prof.id, "specialite": "Mathématiques"}, follow_redirects=True)
    assert "Profil enseignant créé" in r.data.decode()
    enseignant = Enseignant.query.one()
    client.post(f"/enseignants/{enseignant.id}/affecter", data={"classe_id": classe.id, "matiere": "Mathématiques"})
    r = client.post(f"/enseignants/{enseignant.id}/affecter", data={"classe_id": classe.id, "matiere": "Mathématiques"}, follow_redirects=True)
    assert "Cette affectation existe déjà" in r.data.decode() and Affectation.query.count() == 1
    assert "Mahamat Saleh" in client.get("/enseignants/").data.decode()
    assert "Mahamat Saleh" in client.get("/enseignants/export/csv").data.decode("utf-8-sig")

    creneau = {"matiere": "Mathématiques", "enseignant_id": enseignant.id, "jour": "Lundi", "heure_debut": "08:00", "heure_fin": "09:00"}
    r = client.post(f"/emploi-du-temps/classe/{classe.id}", data=creneau, follow_redirects=True)
    assert "Créneau ajouté" in r.data.decode()
    # La classe est prise, puis l'enseignant est pris dans une autre classe.
    r = client.post(f"/emploi-du-temps/classe/{classe.id}", data=dict(creneau, matiere="Anglais", enseignant_id="", heure_debut="08:30", heure_fin="09:30"), follow_redirects=True)
    assert "Conflit" in r.data.decode()
    r = client.post(f"/emploi-du-temps/classe/{autre.id}", data=creneau, follow_redirects=True)
    assert "Conflit" in r.data.decode() and Creneau.query.count() == 1
    r = client.post(f"/emploi-du-temps/classe/{classe.id}", data=dict(creneau, jour="Mardi", heure_fin="07:00"), follow_redirects=True)
    assert "après l'heure de début" in r.data.decode()
    pdf = client.get(f"/emploi-du-temps/classe/{classe.id}/pdf")
    assert pdf.headers["Content-Type"] == "application/pdf" and "Mathématiques" in _texte_pdf(pdf.data)
    assert "Mathématiques" in client.get(f"/emploi-du-temps/eleve/{eleve.id}").data.decode()
    assert client.get("/emploi-du-temps/").status_code == 200

    # --- Enseignant : son emploi du temps, cahier de textes, suivi des cours
    _changer_de_compte(client, "prof@t.com")
    assert "6e" in client.get("/emploi-du-temps/moi").data.decode()
    assert client.get(f"/emploi-du-temps/moi/classe/{classe.id}/pdf").headers["Content-Type"] == "application/pdf"

    seance = {"matiere": "Mathématiques", "contenu": "Fractions : addition", "devoir": "Exercices 3 à 5",
              "date": jour.isoformat(), "date_rendu": (jour + timedelta(days=2)).isoformat()}
    r = client.post(f"/cahier-de-textes/classe/{classe.id}", data=seance, follow_redirects=True)
    assert "Séance ajoutée" in r.data.decode()
    r = client.post(f"/cahier-de-textes/classe/{classe.id}", data=dict(seance, date_rendu=(jour - timedelta(days=1)).isoformat()), follow_redirects=True)
    assert "ne peut pas précéder la séance" in r.data.decode()
    r = client.post(f"/cahier-de-textes/classe/{classe.id}", data=dict(seance, matiere="Anglais"), follow_redirects=True)
    assert "Choisissez une de vos matières" in r.data.decode() and SeanceCahier.query.count() == 1
    # Une classe où il n'enseigne pas lui est fermée.
    assert client.get(f"/cahier-de-textes/classe/{autre.id}").status_code == 403
    identifiant = SeanceCahier.query.one().id
    r = client.post(f"/cahier-de-textes/seance/{identifiant}/modifier", data=dict(seance, contenu="Fractions : soustraction"), follow_redirects=True)
    assert "Séance corrigée" in r.data.decode()
    db.session.expire_all()
    assert SeanceCahier.query.one().contenu == "Fractions : soustraction"

    r = client.post(f"/suivi-cours/classe/{classe.id}", data={"matiere": "Mathématiques", "chapitre": "Fractions", "pourcentage": "140", "en_retard": "on", "difficultes": "Bases fragiles"}, follow_redirects=True)
    assert "Progression enregistrée" in r.data.decode()
    suivi = SuiviCours.query.one()
    assert (suivi.pourcentage, suivi.en_retard) == (100, True)  # borné à 100 %
    r = client.post(f"/suivi-cours/classe/{classe.id}", data={"matiere": "Anglais", "chapitre": "Unit 1"}, follow_redirects=True)
    assert "une matière que vous enseignez" in r.data.decode() and SuiviCours.query.count() == 1
    assert client.get("/suivi-cours/").status_code == 403

    # --- Direction : supervision, puis retrait
    _changer_de_compte(client, "f@t.com")
    assert "Fractions" in client.get("/suivi-cours/").data.decode()
    assert "Fractions : soustraction" in client.get(f"/cahier-de-textes/eleve/{eleve.id}").data.decode()
    assert client.get("/alertes/").status_code == 200
    client.post(f"/suivi-cours/{suivi.id}/supprimer")
    client.post(f"/cahier-de-textes/seance/{identifiant}/supprimer")
    client.post(f"/emploi-du-temps/creneau/{Creneau.query.one().id}/supprimer")
    db.session.expire_all()
    assert (SuiviCours.query.count(), SeanceCahier.query.count(), Creneau.query.count()) == (0, 0, 0)


def test_calendrier_ajout_correction_retrait(client, db, creer_utilisateur):
    from app.models.calendrier import TYPES_EVENEMENT, EvenementCalendrier
    from app.services.temps import aujourd_hui

    creer_utilisateur("Fondateur", "f@t.com", "fondateur")
    creer_utilisateur("Parent", "p@t.com", "parent")
    connecter(client, "f@t.com")
    jour = aujourd_hui() + timedelta(days=10)
    genre = TYPES_EVENEMENT[0][0]
    champs = {"titre": "Compositions du 1er trimestre", "type": genre, "date_debut": jour.isoformat(),
              "date_fin": (jour + timedelta(days=3)).isoformat()}

    r = client.post("/calendrier/nouveau", data=dict(champs, date_fin=(jour - timedelta(days=1)).isoformat()), follow_redirects=True)
    assert "ne peut pas précéder la date de début" in r.data.decode()
    r = client.post("/calendrier/nouveau", data=champs, follow_redirects=True)
    assert "Date ajoutée au calendrier" in r.data.decode()
    evenement = EvenementCalendrier.query.one()
    r = client.post(f"/calendrier/{evenement.id}/modifier", data=dict(champs, titre="Compositions", interne="on"), follow_redirects=True)
    assert "Calendrier mis à jour" in r.data.decode()
    db.session.expire_all()
    evenement = EvenementCalendrier.query.one()
    assert (evenement.titre, evenement.visible_familles) == ("Compositions", False)

    # Une date interne n'est pas montrée aux familles, qui ne peuvent rien modifier.
    _changer_de_compte(client, "p@t.com")
    assert "Compositions" not in client.get("/calendrier/").data.decode()
    assert client.post(f"/calendrier/{evenement.id}/supprimer").status_code == 403
    _changer_de_compte(client, "f@t.com")
    client.post(f"/calendrier/{evenement.id}/supprimer")
    assert EvenementCalendrier.query.count() == 0
