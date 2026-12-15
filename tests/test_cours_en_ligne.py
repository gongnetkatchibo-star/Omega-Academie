"""Cours en ligne façon Moodle : ressources, devoir, quiz, forum,
achèvement, report au bulletin, droits d'accès."""
import io
from datetime import timedelta

from tests.conftest import connecter


def _contexte(db, creer_utilisateur, creer_classe, creer_eleve):
    from app.models.enseignant import Affectation, Enseignant

    prof = creer_utilisateur("Prof Math", "prof@t.td", "enseignant")
    autre = creer_utilisateur("Prof Autre", "autre@t.td", "enseignant")
    compte = creer_utilisateur("Awa Eleve", "awa@t.td", "eleve")
    parent = creer_utilisateur("Papa Awa", "papa@t.td", "parent")
    classe = creer_classe(nom="6ème A", niveau=7)
    eleve = creer_eleve("Awa Eleve", classe, sexe="F", matricule="M1")
    eleve.user_id = compte.id
    eleve.parents.append(parent)
    profil = Enseignant(user_id=prof.id)
    db.session.add_all([profil, Enseignant(user_id=autre.id)])
    db.session.flush()
    db.session.add(Affectation(enseignant_id=profil.id, classe_id=classe.id, matiere="Mathématiques"))
    db.session.commit()
    return classe, eleve


def _post(client, url, data=None, **kw):
    return client.post(url, data=data or {}, follow_redirects=True, **kw)


def test_parcours_complet(client, db, creer_utilisateur, creer_classe, creer_eleve):
    from app.models.cours_en_ligne import ActiviteCours, CoursEnLigne, RemiseDevoir, TentativeQuiz
    from app.models.note import Note
    from app.services.temps import maintenant

    classe, eleve = _contexte(db, creer_utilisateur, creer_classe, creer_eleve)

    # --- L'enseignant crée le cours et ses éléments
    connecter(client, "prof@t.td")
    assert "Créer le cours" in client.get("/cours/").get_data(as_text=True)
    _post(client, "/cours/nouveau", {"classe_id": classe.id, "matiere": "Mathématiques", "format": "semaines"})
    cours = CoursEnLigne.query.one()
    assert [s.titre for s in cours.sections] == ["Généralités", "Semaine 1", "Semaine 2", "Semaine 3"]
    s1 = cours.sections[1]
    base = f"/cours/section/{s1.id}/ajouter/"

    _post(client, base + "page", {"titre": "Les fractions", "contenu": "Une fraction...\n\nVoir https://exemple.org", "visible": "1"})
    _post(client, base + "url", {"titre": "Vidéo", "url": "https://www.youtube.com/watch?v=x", "visible": "1"})
    assert "doit commencer par http" in _post(client, base + "url", {"titre": "Mauvais", "url": "javascript:alert(1)", "visible": "1"}).get_data(as_text=True)
    _post(client, base + "fichier", {"titre": "Cours PDF", "visible": "1",
                                       "fichiers": (io.BytesIO(b"%PDF-1.4 test"), "cours.pdf")},
          content_type="multipart/form-data")
    _post(client, base + "dossier", {"titre": "Exercices", "visible": "1",
                                       "fichiers": [(io.BytesIO(b"a"), "ex1.txt"), (io.BytesIO(b"b"), "ex2.txt")]},
          content_type="multipart/form-data")
    _post(client, base + "etiquette", {"titre": "Note", "contenu": "Bienvenue en semaine 1", "visible": "1"})
    _post(client, base + "livre", {"titre": "Manuel", "visible": "1"})
    livre = ActiviteCours.query.filter_by(type="livre").one()
    _post(client, f"/cours/activite/{livre.id}/chapitre", {"titre": "Chapitre 1", "contenu": "Texte du chapitre"})
    limite = (maintenant() + timedelta(days=3)).strftime("%Y-%m-%dT%H:%M")
    _post(client, base + "devoir", {"titre": "Devoir 1", "contenu": "Résoudre", "visible": "1", "date_limite": limite,
                                      "remise_texte": "1", "remise_fichier": "1", "note_sur": "20",
                                      "compte_bulletin": "1", "periode": "T1", "coefficient": "2", "retard_accepte": "1"})
    _post(client, base + "quiz", {"titre": "Quiz 1", "visible": "1", "date_limite": limite, "essais_max": "2",
                                    "note_sur": "10", "montrer_corrige": "1"})
    _post(client, base + "forum", {"titre": "Questions", "visible": "1"})
    _post(client, base + "page", {"titre": "Brouillon", "contenu": "caché"})  # non visible
    types = sorted(a.type for a in ActiviteCours.query.all())
    assert types == sorted(["page", "url", "fichier", "dossier", "etiquette", "livre", "devoir", "quiz", "forum", "page"])

    quiz = ActiviteCours.query.filter_by(type="quiz").one()
    _post(client, f"/cours/activite/{quiz.id}/question", {"type": "qcm", "enonce": "1/2 + 1/2 ?", "choix_0": "1",
                                                          "choix_1": "2", "correct": ["0"], "points": "2"})
    _post(client, f"/cours/activite/{quiz.id}/question", {"type": "vrai_faux", "enonce": "1/3 > 1/2", "vrai_faux": "faux"})
    assert len(quiz.questions) == 2
    page_cours = client.get(f"/cours/{cours.id}").get_data(as_text=True)
    assert "Bienvenue en semaine 1" in page_cours and "Brouillon" in page_cours
    client.post("/auth/deconnexion")

    # --- Un autre enseignant ne peut rien modifier
    connecter(client, "autre@t.td")
    assert client.get(f"/cours/{cours.id}").status_code == 403
    assert client.post(f"/cours/section/{s1.id}/ajouter/page", data={"titre": "x"}).status_code == 403
    client.post("/auth/deconnexion")

    # --- L'élève lit, rend, fait le quiz, participe au forum
    connecter(client, "awa@t.td")
    assert "Mathématiques" in client.get("/cours/").get_data(as_text=True)
    page_eleve = client.get(f"/cours/{cours.id}").get_data(as_text=True)
    assert "Brouillon" not in page_eleve and "Les fractions" in page_eleve
    page = ActiviteCours.query.filter_by(titre="Les fractions").one()
    assert 'href="https://exemple.org"' in client.get(f"/cours/activite/{page.id}").get_data(as_text=True)
    cache = ActiviteCours.query.filter_by(titre="Brouillon").one()
    assert client.get(f"/cours/activite/{cache.id}").status_code == 404
    assert client.get(f"/cours/activite/{livre.id}").status_code == 200

    devoir = ActiviteCours.query.filter_by(type="devoir").one()
    _post(client, f"/cours/activite/{devoir.id}/remettre", {"texte": "Ma réponse",
                                                            "fichier": (io.BytesIO(b"photo"), "copie.jpg")},
          content_type="multipart/form-data")
    remise = RemiseDevoir.query.one()
    assert remise.texte == "Ma réponse" and remise.nom_fichier == "copie.jpg"
    assert client.get(f"/cours/remise/{remise.id}/fichier").status_code == 200

    reponse = client.post(f"/cours/activite/{quiz.id}/commencer", data={})
    tentative = TentativeQuiz.query.one()
    q1, q2 = quiz.questions
    bon_q1 = next(c.id for c in q1.choix if c.correct)
    bon_q2 = next(c.id for c in q2.choix if c.correct)
    _post(client, f"/cours/tentative/{tentative.id}", {f"q{q1.id}": str(bon_q1), f"q{q2.id}": str(bon_q2)})
    db.session.refresh(tentative)
    assert tentative.score == 3 and tentative.note == 10
    assert "10.0 / 10.0" in client.get(f"/cours/tentative/{tentative.id}/revue").get_data(as_text=True) or \
        "10 / 10" in client.get(f"/cours/tentative/{tentative.id}/revue").get_data(as_text=True)

    forum = ActiviteCours.query.filter_by(type="forum").one()
    _post(client, f"/cours/activite/{forum.id}/sujet", {"titre": "Question", "texte": "Je ne comprends pas"})

    # Achèvement manuel de la page
    _post(client, f"/cours/activite/{page.id}/achever")
    from app.services.cours_en_ligne import progression
    faits, total, pourcent = progression(eleve, cours)
    assert faits >= 4 and total == 8 and 0 < pourcent < 100
    client.post("/auth/deconnexion")

    # --- L'enseignant corrige : la note entre dans le bulletin
    connecter(client, "prof@t.td")
    assert "Remises de la classe" in client.get(f"/cours/activite/{devoir.id}").get_data(as_text=True)
    _post(client, f"/cours/activite/{devoir.id}/corriger", {f"note_{eleve.id}": "15", f"commentaire_{eleve.id}": "Bien"})
    note = Note.query.filter_by(eleve_id=eleve.id).one()
    assert note.trimestre == "T1" and note.matiere == "Mathématiques" and note.evaluation.coefficient == 2
    assert note.valeur == 15 and note.bareme == 20  # collège : sur 20
    assert client.get(f"/cours/{cours.id}/progression").status_code == 200
    client.post("/auth/deconnexion")

    # --- Le parent suit sans pouvoir rendre
    connecter(client, "papa@t.td")
    vue = client.get(f"/cours/activite/{devoir.id}").get_data(as_text=True)
    assert "15" in vue and "Bien" in vue and "Rendre mon devoir" not in vue
    assert client.post(f"/cours/activite/{devoir.id}/remettre", data={"texte": "x"}).status_code == 403
    assert client.get(f"/cours/remise/{remise.id}/fichier").status_code == 200
    assert "Devoir 1" in client.get("/calendrier/").get_data(as_text=True)


def test_echeance_rappel_unique(client, db, creer_utilisateur, creer_classe, creer_eleve, monkeypatch):
    from app.models.cours_en_ligne import ActiviteCours, CoursEnLigne, SectionCours
    from app.services import cours_en_ligne as regles
    from app.services.temps import maintenant

    classe, eleve = _contexte(db, creer_utilisateur, creer_classe, creer_eleve)
    cours = CoursEnLigne(classe_id=classe.id, matiere="Mathématiques", titre="Maths")
    db.session.add(cours)
    db.session.flush()
    section = SectionCours(cours_id=cours.id, titre="Généralités", position=0)
    db.session.add(section)
    db.session.flush()
    db.session.add(ActiviteCours(section_id=section.id, cours_id=cours.id, type="devoir", titre="D",
                                 date_limite=maintenant() + timedelta(hours=20)))
    db.session.commit()
    envois = []
    monkeypatch.setattr("app.services.notifications.notifier", lambda d, s, c: envois.append(d) or True)
    with client.application.test_request_context():
        assert regles.envoyer_rappels() == 1
        assert regles.envoyer_rappels() == 0  # un seul rappel par échéance
    assert "papa@t.td" in envois[0]
