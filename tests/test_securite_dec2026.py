"""Audit de sécurité de décembre 2026 : isolement entre écoles, journal
des connexions, lien de réinitialisation, en-têtes."""

from tests.conftest import connecter


def _autre_ecole(db, numero=2, actif=True):
    from app.models.ecole import Ecole

    ecole = Ecole(id=numero, nom=f"École {numero}", sigle=f"E{numero}", ville="Moundou", pays="Tchad",
                  prefixe_matricule=f"E{numero}26", actif=actif)
    db.session.add(ecole)
    db.session.commit()
    return ecole


def test_un_compte_ne_voit_ni_ne_modifie_l_eleve_d_une_autre_ecole(client, db, creer_utilisateur):
    from app.models.classe import Classe
    from app.models.eleve import Eleve

    _autre_ecole(db)
    annee = Eleve.annee_scolaire_courante()
    classe = Classe(nom="CM2", niveau=5, annee_scolaire=annee, ecole_id=2)
    db.session.add(classe)
    db.session.commit()
    voisin = Eleve(matricule="E226-0001", nom_complet="Élève Voisin", classe_id=classe.id, sexe="M", ecole_id=2)
    db.session.add(voisin)
    db.session.commit()

    voisin_id = voisin.id
    creer_utilisateur("Direction", "d@t.td", "administrateur_general")  # école n°1
    # Comme en production : chaque page repart d'une session de base vide.
    db.session.remove()
    connecter(client, "d@t.td")
    assert "Élève Voisin" not in client.get("/eleves/").get_data(as_text=True)
    for adresse in (f"/eleves/{voisin_id}", f"/eleves/{voisin_id}/modifier", f"/eleves/{voisin_id}/photo",
                    f"/finances/{voisin_id}", f"/notes/bulletin/{voisin_id}", f"/absences/eleve/{voisin_id}"):
        db.session.remove()
        assert client.get(adresse).status_code == 404, adresse
    db.session.remove()
    r = client.post(f"/eleves/{voisin_id}/modifier", data={"nom_complet": "Piraté", "sexe": "M"})
    assert r.status_code == 404
    db.session.remove()
    voisin = db.session.execute(
        db.select(Eleve).where(Eleve.id == voisin_id).execution_options(tous_etablissements=True)
    ).scalar_one()
    assert voisin.nom_complet == "Élève Voisin"


def test_compte_d_une_ecole_suspendue_deconnecte_meme_sur_la_page_de_connexion(client, db, creer_utilisateur):
    from app.models.ecole import Ecole

    ecole = _autre_ecole(db)
    creer_utilisateur("Directeur", "d2@t.td", "administrateur_general", ecole_id=2)
    connecter(client, "d2@t.td")
    assert client.get("/eleves/").status_code == 200

    db.session.get(Ecole, ecole.id).actif = False
    db.session.commit()
    # Avant : la page de connexion laissait la session ouverte, sans école
    # de travail (donc sans filtre). Elle la ferme maintenant.
    assert client.get("/auth/connexion").status_code == 200
    with client.session_transaction() as session:
        assert "_user_id" not in session
    assert client.get("/eleves/").status_code == 302


def test_connexions_reussies_et_ratees_au_journal_avec_l_adresse(client, db, creer_utilisateur):
    from app.models.journal import JournalAction

    compte = creer_utilisateur("Comptable", "c@t.td", "comptable")
    connecter(client, "c@t.td", "mauvais-mot-de-passe")
    connecter(client, "inconnu@t.td", "peu-importe")
    connecter(client, "c@t.td")

    # Sans filtre d'école : la tentative sur un compte inconnu n'appartient à aucune.
    ratees = (JournalAction.query.execution_options(tous_etablissements=True)
              .filter_by(action="connexion_echouee").order_by(JournalAction.id).all())
    assert [(j.utilisateur_id, j.ecole_id) for j in ratees] == [(compte.id, 1), (None, None)]
    assert "inconnu@t.td" in ratees[1].details and "peu-importe" not in ratees[1].details
    reussie = JournalAction.query.filter_by(action="connexion_reussie").one()
    assert (reussie.utilisateur_id, reussie.ecole_id, reussie.adresse_ip) == (compte.id, 1, "127.0.0.1")
    assert all(j.adresse_ip == "127.0.0.1" for j in ratees)


def test_alerte_unique_quand_une_adresse_accumule_les_echecs(app, db, monkeypatch):
    from app.models.journal import JournalAction
    from app.services import journal

    monkeypatch.setattr(journal, "SEUIL_ALERTE_ECHECS", 3)
    with app.test_request_context("/auth/connexion", environ_base={"REMOTE_ADDR": "10.9.8.7"}):
        for essai in range(2):
            journal.journaliser_securite("connexion_echouee", f"identifiant : a{essai}@t.td")
        assert journal.surveiller_echecs_de_connexion() is False
        journal.journaliser_securite("connexion_echouee", "identifiant : a3@t.td")
        assert journal.surveiller_echecs_de_connexion() is True
        assert journal.surveiller_echecs_de_connexion() is False  # pas d'alerte en double
    alertes = JournalAction.query.execution_options(tous_etablissements=True).filter_by(action="alerte_echecs_connexion").all()
    assert len(alertes) == 1 and "10.9.8.7" in alertes[0].details


def test_acces_refuse_garde_au_journal(client, db, creer_utilisateur):
    from app.models.journal import JournalAction

    parent = creer_utilisateur("Parent", "p@t.td", "parent")
    connecter(client, "p@t.td")
    assert client.get("/salaires/").status_code == 403
    refus = JournalAction.query.filter_by(action="acces_refuse").one()
    assert refus.utilisateur_id == parent.id and "/salaires/" in refus.details and refus.adresse_ip


def test_lien_de_reinitialisation_quinze_minutes_et_usage_unique(app, client, db, creer_utilisateur):
    from app.auth import routes as auth
    from app.models.journal import JournalAction

    compte = creer_utilisateur("Parent", "p@t.td", "parent")
    assert auth.DUREE_VALIDITE_TOKEN <= 15 * 60
    with app.test_request_context():
        jeton = auth.generer_token_reset(compte)
        assert auth.compte_depuis_token(jeton) is not None
        assert auth.compte_depuis_token(jeton, max_age=-1) is None  # lien expiré

    r = client.post(f"/auth/reinitialiser/{jeton}", data={"mot_de_passe": "nouveau-passe-1", "confirmation": "nouveau-passe-1"})
    assert r.status_code == 302
    assert JournalAction.query.filter_by(action="mot_de_passe_reinitialise").count() == 1
    # Le même lien ne sert pas deux fois.
    r = client.post(f"/auth/reinitialiser/{jeton}", data={"mot_de_passe": "autre-passe-22", "confirmation": "autre-passe-22"},
                    follow_redirects=True)
    assert "invalide ou a expiré" in r.get_data(as_text=True)
    r = client.post("/auth/connexion", data={"email": "p@t.td", "mot_de_passe": "nouveau-passe-1"})
    assert r.status_code == 302, r.get_data(as_text=True)[-3000:]
    with client.session_transaction() as session:
        assert "_user_id" in session


def test_la_session_ne_garde_rien_d_avant_la_connexion(client, db, creer_utilisateur):
    creer_utilisateur("Parent", "p@t.td", "parent")
    with client.session_transaction() as session:
        session["double_auth"] = {"id": 999, "next": None, "essais": 0}
        session["langue"] = "ar"
    connecter(client, "p@t.td")
    with client.session_transaction() as session:
        assert "double_auth" not in session and session.get("langue") == "ar" and "_user_id" in session


def test_code_de_connexion_compare_sans_erreur(db, creer_utilisateur):
    compte = creer_utilisateur("Comptable", "c@t.td", "comptable")
    code = compte.generer_code_2fa()
    assert compte.verifier_code_2fa(f" {code} ") is True
    assert compte.verifier_code_2fa("000000" if code != "000000" else "111111") is False
    assert compte.verifier_code_2fa("codé") is False  # saisie non numérique : refus, pas d'erreur


def test_en_tetes_de_securite(client):
    en_tetes = client.get("/auth/connexion").headers
    politique = en_tetes["Content-Security-Policy"]
    assert "form-action 'self'" in politique and "frame-ancestors 'none'" in politique and "object-src 'none'" in politique
    assert en_tetes["X-Frame-Options"] == "DENY" and en_tetes["X-Content-Type-Options"] == "nosniff"
    assert "geolocation=()" in en_tetes["Permissions-Policy"]
    assert en_tetes["Cross-Origin-Opener-Policy"] == "same-origin"
