"""Modèle de bulletin choisi par l'école : le modèle officiel (Tchad)
remis par Oméga Académie, au primaire et au collège ; les autres écoles
gardent le bulletin standard."""

from datetime import date

from tests.conftest import connecter

REGLAGES = {"nom": "Complexe scolaire Test", "sigle": "ET", "prefixe_matricule": "ET26", "ville": "Pala", "pays": "Tchad"}


def _texte(pdf):
    """Texte du PDF, sans les retours à la ligne ni les espaces doubles."""
    from io import BytesIO
    from pypdf import PdfReader

    lecteur = PdfReader(BytesIO(pdf))
    return len(lecteur.pages), " ".join(" ".join(page.extract_text() for page in lecteur.pages).split())


def _choisir_modele_officiel(client, **autres):
    client.post("/developpeur/parametres", data=dict(
        REGLAGES, modele_bulletin="tchad", delegation_provinciale="du Mayo Kebbi Ouest",
        inspection_departementale="du Mayo-Dallah", delegation_arabe="بمايو كيبي الغربية", inspection_arabe="بمايو دالا",
        email_documents="ecole@test.com", **autres))


def _evaluer(db, classe, matiere, genre, notes, coefficient=1):
    from app.models.evaluation import Evaluation
    from app.models.note import Note

    evaluation = Evaluation(classe_id=classe.id, matiere=matiere, trimestre="T1", annee_scolaire=classe.annee_scolaire,
                            titre=f"{genre} {matiere}", type=genre, date=date(2026, 11, 10), coefficient=coefficient)
    db.session.add(evaluation)
    db.session.flush()
    for eleve, valeur in notes.items():
        db.session.add(Note(eleve_id=eleve.id, classe_id=classe.id, matiere=matiere, valeur=valeur, bareme=20,
                            trimestre="T1", annee_scolaire=classe.annee_scolaire, evaluation_id=evaluation.id))
    db.session.commit()


def test_maitrise_et_groupes_par_defaut(app):
    from app.services.modele_bulletin import groupe_par_defaut, maitrise

    assert [maitrise(n, 10) for n in (9, 7, 6.99, 5, 4.99, None)] == ["M", "M", "EC", "EC", "AR", ""]
    assert groupe_par_defaut("Mathématiques") == "scientifique"
    assert groupe_par_defaut("Géographie") == "scientifique"
    assert groupe_par_defaut("EPS") == "divers"
    assert groupe_par_defaut("Rédaction") == "litteraire"


def test_bulletin_du_primaire_au_modele_officiel(client, db, creer_utilisateur, creer_classe, creer_eleve):
    from app.models.matiere import MatiereEcole
    from app.models.note import Note

    creer_utilisateur("Fond", "f@t.com", "fondateur")
    creer_utilisateur("Mme Directrice", "dp@t.com", "directeur_primaire")
    classe = creer_classe(nom="CE1", niveau=3)
    awa = creer_eleve("Awa Deby", classe, sexe="F", matricule="ET26-CE1-001")
    ali = creer_eleve("Ali Moussa", classe, matricule="ET26-CE1-002")
    awa.adresse = "Quartier Résidentiel, Pala"
    # L'ordre des disciplines est celui de la liste de l'école, pas l'alphabet.
    for rang, nom in enumerate(["Lecture", "Dictée - Questions", "Calcul écrit", "Conduite"]):
        db.session.add(MatiereEcole(nom=nom, ordre=rang))
    for matiere, note_awa, note_ali in (("Lecture", 8, 4), ("Dictée - Questions", 6, 5), ("Calcul écrit", 4, 9), ("Conduite", 9, 7)):
        for eleve, valeur in ((awa, note_awa), (ali, note_ali)):
            db.session.add(Note(eleve_id=eleve.id, classe_id=classe.id, matiere=matiere, valeur=valeur, bareme=10,
                                trimestre="T1", annee_scolaire=classe.annee_scolaire))
    db.session.commit()
    connecter(client, "f@t.com")
    _choisir_modele_officiel(client)

    r = client.get(f"/notes/bulletin/{awa.id}/pdf?trimestre=T1")
    assert r.status_code == 200 and r.headers["Content-Type"] == "application/pdf"
    # L'en-tête est bilingue, comme sur le modèle : la police arabe est dans le PDF.
    assert b"NotoNaskhArabic" in r.data
    pages, texte = _texte(r.data)
    assert pages == 1
    for attendu in (
        "RÉPUBLIQUE DU TCHAD", "DU MAYO KEBBI OUEST", "DU MAYO-DALLAH", "Unité-Travail-Progrès",
        "COMPLEXE SCOLAIRE TEST", "Email: ecole@test.com", "BULLETIN DE NOTES DU PREMIER TRIMESTRE",
        "Cycle PRIMAIRE", "Directeur du primaire Mme Directrice", "ET26-CE1-001", "Féminin",
        "Quartier Résidentiel, Pala", "Statut Nouvelle", "Disciplines Note Maîtrise* Appréciation",
        "Lecture 8.00 M", "Dictée - Questions 6.00 EC", "Calcul écrit 4.00 AR",
        "TOTAL 27.00", "MOYENNE 6.75 / 10", "RANG 1er / 2", "M = maîtrisé",
        "L'Enseignant(e) Parent / Tuteur Le Directeur du primaire",
    ):
        assert attendu in texte, attendu
    assert texte.index("Lecture 8.00") < texte.index("Dictée - Questions") < texte.index("Calcul écrit") < texte.index("Conduite 9.00")

    # Toute la classe : une page par élève.
    pages, _ = _texte(client.get(f"/notes/classe/{classe.id}/bulletins/pdf?trimestre=T1").data)
    assert pages == 2

    # Moyenne et rang annuels : sur le bulletin de la dernière période seulement.
    assert "Moyenne annuelle Rang" in texte
    for eleve, valeur in ((awa, 7), (ali, 9)):
        db.session.add(Note(eleve_id=eleve.id, classe_id=classe.id, matiere="Lecture", valeur=valeur, bareme=10,
                            trimestre="T3", annee_scolaire=classe.annee_scolaire))
    db.session.commit()
    _, texte = _texte(client.get(f"/notes/bulletin/{awa.id}/pdf?trimestre=T3").data)
    assert "BULLETIN DE NOTES DU TROISIÈME TRIMESTRE" in texte
    assert "Moyenne annuelle 6.88 / 10 Rang 2e / 2" in texte and "Admis en classe supérieure" in texte


def test_bulletin_du_college_au_modele_officiel(client, db, creer_utilisateur, creer_classe, creer_eleve):
    from app.models.bulletin import CoefficientMatiere
    from app.models.matiere import MatiereEcole

    creer_utilisateur("Fond", "f@t.com", "fondateur")
    classe = creer_classe(nom="6e", niveau=7)
    awa = creer_eleve("Awa Deby", classe, sexe="F", matricule="ET26-6E-001")
    ali = creer_eleve("Ali Moussa", classe, matricule="ET26-6E-002")
    for rang, nom in enumerate(["Rédaction", "Anglais", "Mathématiques", "Géographie", "EPS"]):
        db.session.add(MatiereEcole(nom=nom, ordre=rang))
    db.session.add(CoefficientMatiere(classe_id=classe.id, matiere="Mathématiques", coefficient=3))
    db.session.add(CoefficientMatiere(classe_id=classe.id, matiere="Rédaction", coefficient=2))
    db.session.commit()
    _evaluer(db, classe, "Mathématiques", "devoir", {awa: 12, ali: 8})
    _evaluer(db, classe, "Mathématiques", "interrogation", {awa: 14, ali: 10})
    _evaluer(db, classe, "Mathématiques", "composition", {awa: 16, ali: 6}, coefficient=2)
    _evaluer(db, classe, "Rédaction", "devoir", {awa: 10, ali: 12})
    _evaluer(db, classe, "Anglais", "composition", {awa: 15, ali: 11})
    _evaluer(db, classe, "Géographie", "devoir", {awa: 9, ali: 13})
    _evaluer(db, classe, "EPS", "devoir", {awa: 17, ali: 15})
    from app.models.discipline import Incident
    for jour in (3, 4):
        db.session.add(Incident(eleve_id=awa.id, classe_id=classe.id, date=date(2026, 11, jour), type="retard", minutes=10))
    db.session.commit()
    connecter(client, "f@t.com")
    _choisir_modele_officiel(client)

    r = client.get(f"/notes/bulletin/{awa.id}/pdf?trimestre=T1")
    assert r.status_code == 200
    pages, texte = _texte(r.data)
    assert pages == 1
    for attendu in (
        "BULLETIN DE NOTES DU PREMIER TRIMESTRE", "Cycle COLLÈGE", "ET26-6E-001",
        "DISCIPLINES Coeff. Moy. Dev. Composition Moy. G Moy. Coeff. Appréciations",
        # Devoirs (12 et 14) : 13 ; composition : 16 ; moyenne des évaluations pondérées : 14,5 ; × 3 = 43,5.
        "Mathématiques 3 13.00 16.00 14.50 43.50",
        "Rédaction 2 10.00 10.00 20.00", "Anglais 1 15.00 15.00 15.00",
        # (20 + 15) / 3 ; (43,5 + 9) / 4 ; 17 / 1.
        "Moy. Matières littéraires 11.67", "Moy. Matières scientifiques 13.12", "Moy. Matières diverses 17.00",
        "TOTAL 8 104.50", "Moyenne du trimestre 13.06 / 20", "Rang 1er / 2",
        "Moyenne supérieure de la classe 13.06 / 20", "Retard 2", "Distinctions Félicitations", "Tableau d'honneur",
        "Avertissement de conduite", "Blâme de travail", "Exclusion", "Observation générale",
    ):
        assert attendu in texte, attendu
    # Les groupes dans l'ordre du modèle, la géographie avec les sciences.
    assert (texte.index("Rédaction 2") < texte.index("Moy. Matières littéraires") < texte.index("Mathématiques 3")
            < texte.index("Géographie 1") < texte.index("Moy. Matières scientifiques") < texte.index("EPS 1"))

    # La moyenne générale est bien celle du bulletin standard (un seul calcul).
    from app.services.bulletins import bulletins_de_la_classe
    assert bulletins_de_la_classe(classe, "T1", classe.annee_scolaire)["bulletins"][awa.id]["moyenne"] == 13.06


def test_groupe_d_une_matiere_choisi_par_l_ecole(client, db, creer_utilisateur, creer_classe, creer_eleve):
    from app.models.matiere import MatiereEcole

    creer_utilisateur("Fond", "f@t.com", "fondateur")
    classe = creer_classe(nom="6e", niveau=7)
    awa = creer_eleve("Awa Deby", classe, matricule="ET26-6E-001")
    db.session.add(MatiereEcole(nom="Géographie", ordre=1))
    db.session.commit()
    _evaluer(db, classe, "Géographie", "devoir", {awa: 9})
    connecter(client, "f@t.com")
    _choisir_modele_officiel(client)

    page = client.get("/classes/structure").data.decode()
    assert "Groupes sur le bulletin du collège" in page
    matiere = MatiereEcole.query.one()
    client.post("/classes/structure", data={"action": "groupes_matieres", f"groupe_{matiere.id}": "litteraire"})
    db.session.expire_all()
    assert MatiereEcole.query.one().groupe == "litteraire"
    _, texte = _texte(client.get(f"/notes/bulletin/{awa.id}/pdf?trimestre=T1").data)
    assert "Moy. Matières littéraires 9.00" in texte and "scientifiques" not in texte


def test_les_autres_ecoles_gardent_le_bulletin_standard(client, db, creer_utilisateur, creer_classe, creer_eleve):
    from app.models.note import Note
    from app.models.parametre import ParametreEtablissement

    creer_utilisateur("Fond", "f@t.com", "fondateur")
    classe = creer_classe(nom="6e", niveau=7)
    awa = creer_eleve("Awa Deby", classe, matricule="ET26-6E-001")
    db.session.add(Note(eleve_id=awa.id, classe_id=classe.id, matiere="Mathématiques", valeur=15, bareme=20,
                        trimestre="T1", annee_scolaire=classe.annee_scolaire))
    db.session.commit()
    connecter(client, "f@t.com")

    _, texte = _texte(client.get(f"/notes/bulletin/{awa.id}/pdf?trimestre=T1").data)
    assert "RÉPUBLIQUE DU TCHAD" not in texte and "Min – Max" in texte

    # Le choix se fait dans les paramètres ; le récapitulatif annuel reste standard.
    assert "Modèle de bulletin" in client.get("/developpeur/parametres").data.decode()
    _choisir_modele_officiel(client)
    db.session.expire_all()
    assert ParametreEtablissement.get().modele_bulletin == "tchad"
    _, texte = _texte(client.get(f"/notes/bulletin/{awa.id}/pdf?trimestre=AN").data)
    assert "RÉPUBLIQUE DU TCHAD" not in texte
    client.post("/developpeur/parametres", data=dict(REGLAGES, modele_bulletin="standard"))
    db.session.expire_all()
    assert ParametreEtablissement.get().modele_bulletin == "standard"


def test_bulletin_du_college_complet_tient_sur_une_page(client, db, creer_utilisateur, creer_classe, creer_eleve):
    """Les 14 disciplines du modèle, avec devoir et composition."""
    from app.models.matiere import MatiereEcole

    creer_utilisateur("Fond", "f@t.com", "fondateur")
    classe = creer_classe(nom="6e", niveau=7)
    awa = creer_eleve("Awa Deby Mahamat Idriss", classe, sexe="F", matricule="ET26-6E-001")
    matieres = ["Dictée-Questions", "Rédaction", "Anglais", "Arabe", "Histoire", "ECM", "Mathématiques",
                "Physique-Chimie", "SVT", "Géographie", "EPS", "Arts", "Informatique", "Conduite"]
    for rang, nom in enumerate(matieres):
        db.session.add(MatiereEcole(nom=nom, ordre=rang))
    db.session.commit()
    for rang, nom in enumerate(matieres):
        _evaluer(db, classe, nom, "devoir", {awa: 8 + rang % 9})
        _evaluer(db, classe, nom, "composition", {awa: 10 + rang % 7})
    connecter(client, "f@t.com")
    _choisir_modele_officiel(client)
    client.post(f"/notes/bulletin/{awa.id}/appreciation?trimestre=T1", data={"appreciation": "Élève sérieuse, doit persévérer en sciences."})

    pages, texte = _texte(client.get(f"/notes/bulletin/{awa.id}/pdf?trimestre=T1").data)
    assert pages == 1
    assert "Observation générale Élève sérieuse" in texte and "TOTAL 14" in texte


def test_bulletin_du_primaire_complet_tient_sur_une_page(client, db, creer_utilisateur, creer_classe, creer_eleve):
    """Les 21 disciplines du modèle des CE."""
    from app.models.matiere import MatiereEcole
    from app.models.note import Note

    creer_utilisateur("Fond", "f@t.com", "fondateur")
    classe = creer_classe(nom="CE2", niveau=4)
    awa = creer_eleve("Awa Deby", classe, sexe="F", matricule="ET26-CE2-001")
    matieres = ["Lecture", "Récitation / chant", "Dictée - Questions", "Écriture", "Vocabulaire", "Grammaire",
                "Conjugaison", "Orthographe", "Expression écrite", "Calcul écrit", "Calcul mental", "Histoire",
                "Géographie", "Arabe", "Anglais", "Informatique", "Science d'observation", "Morale", "Hygiène",
                "Dessin", "Conduite"]
    for rang, nom in enumerate(matieres):
        db.session.add(MatiereEcole(nom=nom, ordre=rang))
        db.session.add(Note(eleve_id=awa.id, classe_id=classe.id, matiere=nom, valeur=4 + rang % 6, bareme=10,
                            trimestre="T3", annee_scolaire=classe.annee_scolaire))
    db.session.commit()
    connecter(client, "f@t.com")
    _choisir_modele_officiel(client)

    pages, texte = _texte(client.get(f"/notes/bulletin/{awa.id}/pdf?trimestre=T3").data)
    assert pages == 1 and "Conduite" in texte and "Le Directeur du primaire" in texte


def test_seuils_d_appreciation_des_classeurs_de_l_ecole():
    from app.services.bulletins import mention

    assert mention(8.5, 10, True) == "Très bien" and mention(7, 10, True) == "Bien"
    assert mention(3, 10, True) == "Faible" and mention(2, 10, True) == "Très faible"
    assert mention(18, 20, False) == "Excellent" and mention(8, 20, False) == "Insuffisant" and mention(4, 20, False) == "Très faible"
    assert mention(8.5, 10) == "Très bien"  # seuils d'origine inchangés hors modèle officiel
