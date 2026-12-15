"""Corrections de l'audit complet (déc. 2026) : chiffres trompeurs, menu,
tableaux de bord, filtres, registre matricule, version anglaise."""
from tests.conftest import connecter


def test_frais_non_fixes_n_est_jamais_paye(db, creer_classe, creer_eleve):
    from app.services.paiements import resume_paiements
    sans = creer_classe(nom="CP1", niveau=1)
    avec = creer_classe(nom="CP2", niveau=2, frais_inscription=10000)
    assert resume_paiements(creer_eleve("Awa", sans, matricule="A1"))["statut"] == "FRAIS NON FIXÉS"
    assert resume_paiements(creer_eleve("Ben", avec, matricule="B1"))["statut"] == "IMPAYÉ"


def test_tableau_de_bord_sans_frais(client, db, creer_utilisateur, creer_classe, creer_eleve):
    creer_utilisateur("Fond", "f@t.td", "fondateur")
    creer_eleve("Awa", creer_classe(nom="CP1", niveau=1), matricule="A1")
    connecter(client, "f@t.td")
    page = client.get("/").get_data(as_text=True)
    assert "Frais non fixés" in page and "Critique" not in page
    assert "Échéancier de la scolarité" not in page


def test_comptable_fixe_les_frais_et_filtre_les_finances(client, db, creer_utilisateur, creer_classe, creer_eleve):
    creer_utilisateur("Compta", "c@t.td", "comptable")
    cp1, cp2 = creer_classe(nom="CP1", niveau=1), creer_classe(nom="CP2", niveau=2, frais_inscription=5000)
    creer_eleve("Awa", cp1, matricule="A1")
    creer_eleve("Ben", cp2, matricule="B1")
    connecter(client, "c@t.td")
    classes = client.get("/classes/")
    assert classes.status_code == 200 and "Mettre à jour le groupe" in classes.get_data(as_text=True)
    assert "Frais par classe" in client.get("/").get_data(as_text=True)
    page = client.get(f"/finances/?classe_id={cp2.id}").get_data(as_text=True)
    assert "Ben" in page and "Awa" not in page
    page = client.get("/finances/?statut=FRAIS+NON+FIX%C3%89S").get_data(as_text=True)
    assert "Awa" in page and "Ben" not in page


def test_enseignant_voit_ses_classes(client, db, creer_utilisateur, creer_classe):
    from app.models.enseignant import Enseignant, Affectation
    u = creer_utilisateur("Prof", "p@t.td", "enseignant")
    cp1, cp2 = creer_classe(nom="CP1", niveau=1), creer_classe(nom="CP2", niveau=2)
    prof = Enseignant(user_id=u.id)
    db.session.add(prof)
    db.session.flush()
    db.session.add(Affectation(enseignant_id=prof.id, classe_id=cp1.id, matiere="Calcul"))
    db.session.commit()
    connecter(client, "p@t.td")
    accueil = client.get("/").get_data(as_text=True)
    assert "Mes classes" in accueil and "Calcul" in accueil and "Faire l&#39;appel" in accueil or "Faire l'appel" in accueil
    liste = client.get("/classes/").get_data(as_text=True)
    assert "CP1" in liste and "CP2" not in liste


def test_menu_regroupe_et_menu_du_compte(client, db, creer_utilisateur):
    creer_utilisateur("Fond", "f@t.td", "fondateur")
    connecter(client, "f@t.td")
    page = client.get("/").get_data(as_text=True)
    assert "Communication" in page and "Vie scolaire" in page and 'class="sidebar-utilisateur menu-compte"' in page
    assert page.count("Déconnexion") == 1 and "Statistiques" in page


def test_registre_matricule_et_fiche_rentree(client, db, creer_utilisateur, creer_classe, creer_eleve):
    creer_utilisateur("Fond", "f@t.td", "fondateur")
    creer_eleve("Awa", creer_classe(nom="CP1", niveau=1), matricule="A1")
    connecter(client, "f@t.td")
    for adresse in ("/eleves/registre-matricule", "/eleves/fiche-statistique-rentree"):
        reponse = client.get(adresse)
        assert reponse.status_code == 200 and reponse.data[:4] == b"%PDF"


def test_interface_anglaise_traduite(client, db, creer_utilisateur):
    creer_utilisateur("Fond", "f@t.td", "fondateur")
    connecter(client, "f@t.td")
    client.get("/langue/en")
    page = client.get("/").get_data(as_text=True)
    assert "Dashboard" in page and "School life" in page and "Vie scolaire" not in page
