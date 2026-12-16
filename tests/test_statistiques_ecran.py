"""Écran des statistiques : vue d'ensemble, détail d'une classe, finances."""

from tests.conftest import connecter


def test_statistiques_vue_d_ensemble_classe_et_finances(client, db, creer_utilisateur, creer_classe, creer_eleve):
    from app.services.statistiques import stats_par_classe

    creer_utilisateur("Fond", "f@t.td", "fondateur")
    cp1, cm2 = creer_classe(nom="CP1", niveau=1, frais_inscription=10000), creer_classe(nom="CM2", niveau=6)
    eleves = [creer_eleve("Awa", cp1, sexe="F", matricule="M1"), creer_eleve("Ben", cp1, sexe="M", matricule="M2"),
              creer_eleve("Cora", cm2, sexe="F", matricule="M3")]

    lignes = stats_par_classe(eleves, cp1.annee_scolaire, [cp1, cm2], {e.id: e.classe for e in eleves})
    assert [(l["classe"].nom, l["effectif"], l["filles"], l["garcons"], l["taux_reussite"]) for l in lignes] == [
        ("CP1", 2, 1, 1, None), ("CM2", 1, 1, 0, None)]

    connecter(client, "f@t.td")
    page = client.get("/statistiques/").get_data(as_text=True)
    # Chiffres clés en ligne, secteurs pour le sexe, barres pour les classes.
    assert 'class="stat-chiffres"' in page and "Effectif total" in page
    # Sans aucune note, le disque des résultats est masqué (audit, déc. 2026).
    assert "Répartition par sexe" in page and page.count('class="stat-secteurs"') == 1
    # Effectif et réussite par classe réunis dans un seul tableau, et toute la
    # page dans une grille qui tient sur un écran (déc. 2026).
    assert "Effectif et réussite par classe" in page and f"vue=classe_{cp1.id}" in page
    assert 'class="stat-ecran avec-classes"' in page and "banniere" not in page
    assert "Aucun élève n'a encore de notes" in page  # pas d'histogramme sans notes
    detail = client.get(f"/statistiques/?vue=classe_{cp1.id}").get_data(as_text=True)
    assert "Effectif et réussite par classe" not in detail and "Effectif total" in detail
    finances = client.get("/statistiques/?vue=finances").get_data(as_text=True)
    assert "Total encaissé" in finances and "Élèves par situation de paiement" in finances
    assert "Attendu et encaissé par échéance" in finances and 'class="stat-graphique"' in finances
    # Une adresse mal écrite ne fait plus planter la page.
    assert client.get("/statistiques/?vue=classe_abc").status_code == 200


def test_statistiques_sans_aucun_eleve(client, creer_utilisateur):
    creer_utilisateur("Fond", "f@t.td", "fondateur")
    connecter(client, "f@t.td")
    assert client.get("/statistiques/").status_code == 200
    assert client.get("/statistiques/?vue=finances").status_code == 200


def test_histogramme_des_moyennes_quand_il_y_a_des_notes(client, db, creer_utilisateur, creer_classe, creer_eleve):
    from app.models.note import Note

    creer_utilisateur("Fond", "f@t.td", "fondateur")
    sixieme = creer_classe(nom="6e", niveau=7)
    for rang, valeur in enumerate((4, 11, 15)):
        eleve = creer_eleve(f"Élève {rang}", sixieme, sexe="F" if rang else "M", matricule=f"N{rang}")
        db.session.add(Note(eleve_id=eleve.id, classe_id=sixieme.id, matiere="Maths", valeur=valeur, bareme=20,
                            trimestre="T1", annee_scolaire=sixieme.annee_scolaire))
    db.session.commit()
    connecter(client, "f@t.td")
    page = client.get(f"/statistiques/?vue=classe_{sixieme.id}").get_data(as_text=True)
    assert "Distribution des moyennes" in page and 'class="stat-graphique"' in page
    assert "[4 ; 6[ : 1" in page and "[10 ; 12[ : 1" in page and "[14 ; 16[ : 1" in page
    assert "Admis : 2 (66.7 %)" in page and "Non admis : 1 (33.3 %)" in page


def test_geometrie_des_graphiques():
    from app.services import graphiques

    parts = graphiques.secteurs([("Garçons", 30, "garcons"), ("Filles", 10, "filles"), ("Non précisé", 0, "neutre")])
    assert parts["total"] == 40 and [l["pourcent"] for l in parts["lignes"]] == [75.0, 25.0, 0.0]
    assert parts["lignes"][0]["trace"].startswith("M0 0 L0.0 -100.0 A100 100 0 1 1")  # plus de la moitié : grand arc
    assert parts["lignes"][2]["trace"] is None
    seul = graphiques.secteurs([("Filles", 5, "filles")])
    assert seul["lignes"][0]["pourcent"] == 100.0 and seul["lignes"][0]["trace"].count("A") == 2  # disque entier
    assert graphiques.secteurs([("Filles", 0, "filles")])["total"] == 0

    h = graphiques.histogramme([0, 9.99, 10, 19.5, 20], 20, 2, seuil=10)
    assert [b["effectif"] for b in h["barres"]] == [1, 0, 0, 0, 1, 1, 0, 0, 0, 2]  # 20 entre dans la dernière classe
    assert h["barres"][-1]["intervalle"] == "[18 ; 20]" and h["barres"][0]["intervalle"] == "[0 ; 2["
    assert [b["sous_le_seuil"] for b in h["barres"]] == [True] * 5 + [False] * 5
    # Barres collées : chacune commence où finit la précédente.
    assert all(abs(a["x"] + a["largeur"] - b["x"]) < 0.2 for a, b in zip(h["barres"], h["barres"][1:]))

    c = graphiques.colonnes_groupees([("Inscription", [100000, 50000]), ("Tranche 1", [0, 0])],
                                     [("Attendu", "attendu"), ("Encaissé", "encaisse")])
    grande, petite = c["blocs"][0]["barres"]
    assert grande["hauteur"] == 2 * petite["hauteur"] and grande["court"] == "100 k"
    assert graphiques.montant_court(1250000) == "1,25 M" and graphiques.montant_court(950) == "950"
