"""Remise en ordre des matricules d'une classe après un changement de
préfixe : numéro d'inscription conservé, préfixe de l'école, matricules modifiables."""

from tests.conftest import connecter


def _classe_melangee(creer_classe, creer_eleve):
    """Une classe comme après un changement de préfixe : deux anciens
    matricules « ET- », puis deux nouveaux « ET26- » repartis de 001."""
    classe = creer_classe("CP1")
    zara = creer_eleve("Zara Mahamat", classe, matricule="ET-CP1-001")
    eric = creer_eleve("Éric Abakar", classe, matricule="ET-CP1-002")
    brahim = creer_eleve("Brahim Idriss", classe, matricule="ET26-CP1-001")
    awa = creer_eleve("awa Deby", classe, matricule="ET26-CP1-002")
    return classe, zara, eric, brahim, awa


def _saisie(lignes):
    return {f"matricule_{eleve.id}": matricule for eleve, matricule in lignes}


def test_proposition_garde_le_numero_et_change_le_prefixe(client, creer_utilisateur, creer_classe, creer_eleve):
    import re

    classe, zara, eric, brahim, awa = _classe_melangee(creer_classe, creer_eleve)
    creer_utilisateur("Fondateur", "fondateur@test.com", "fondateur")
    connecter(client, "fondateur@test.com")

    page = client.get(f"/developpeur/matricules/{classe.id}").data.decode()
    proposes = re.findall(r'name="matricule_(\d+)" value="([^"]+)"', page)
    # L'ordre d'inscription est respecté (jamais l'ordre alphabétique) :
    # Zara et Éric gardent 001 et 002 ; Brahim et Awa, dont les numéros
    # sont en doublon, reçoivent les suivants.
    assert proposes == [
        (str(zara.id), "ET26-CP1-001"), (str(eric.id), "ET26-CP1-002"),
        (str(brahim.id), "ET26-CP1-003"), (str(awa.id), "ET26-CP1-004"),
    ]
    liste = client.get("/developpeur/matricules").data.decode()
    assert "Voir et corriger" in liste and "ET26" in liste


def test_la_page_applique_la_proposition_meme_quand_des_matricules_s_echangent(client, db, creer_utilisateur, creer_classe, creer_eleve):
    from app.models.eleve import Eleve
    from app.services import matricules

    classe, zara, eric, brahim, awa = _classe_melangee(creer_classe, creer_eleve)
    creer_utilisateur("Fondateur", "fondateur@test.com", "fondateur")
    connecter(client, "fondateur@test.com")

    page = client.get(f"/developpeur/matricules/{classe.id}").data.decode()
    assert "ET-CP1-001" in page and 'value="ET26-CP1-004"' in page

    # Brahim et Awa échangent 001 et 002 : la base ne doit pas s'y opposer.
    r = client.post(f"/developpeur/matricules/{classe.id}", data=_saisie(matricules.proposition(classe)), follow_redirects=True)
    assert "4 matricule(s) changé(s)" in r.data.decode()
    db.session.expire_all()
    assert {e.nom_complet: e.matricule for e in Eleve.query.all()} == {
        "Zara Mahamat": "ET26-CP1-001", "Éric Abakar": "ET26-CP1-002",
        "Brahim Idriss": "ET26-CP1-003", "awa Deby": "ET26-CP1-004",
    }
    assert matricules.a_corriger(classe) == 0
    assert "En ordre" in client.get("/developpeur/matricules").data.decode()


def test_un_matricule_peut_etre_corrige_a_la_main(client, db, creer_utilisateur, creer_classe, creer_eleve):
    from app.services import matricules

    classe, zara, eric, brahim, awa = _classe_melangee(creer_classe, creer_eleve)
    creer_utilisateur("Fondateur", "fondateur@test.com", "fondateur")
    connecter(client, "fondateur@test.com")

    saisie = _saisie(matricules.proposition(classe))
    saisie[f"matricule_{zara.id}"] = " et26-cp1-017 "  # le numéro du registre papier
    client.post(f"/developpeur/matricules/{classe.id}", data=saisie)
    db.session.expire_all()
    assert db.session.get(type(zara), zara.id).matricule == "ET26-CP1-017"


def test_doublon_ou_matricule_deja_pris_rien_ne_change(client, db, creer_utilisateur, creer_classe, creer_eleve):
    from app.services import matricules

    classe, zara, eric, brahim, awa = _classe_melangee(creer_classe, creer_eleve)
    autre = creer_classe("CP2", niveau=2)
    creer_eleve("Moussa Ali", autre, matricule="ET26-CP2-001")
    creer_utilisateur("Fondateur", "fondateur@test.com", "fondateur")
    connecter(client, "fondateur@test.com")

    saisie = _saisie(matricules.proposition(classe))
    saisie[f"matricule_{zara.id}"] = "ET26-CP1-004"  # déjà proposé à Awa
    r = client.post(f"/developpeur/matricules/{classe.id}", data=saisie)
    assert "est donné à la fois" in r.data.decode()
    # La saisie est gardée à l'écran.
    assert r.data.decode().count('value="ET26-CP1-004"') == 2

    saisie[f"matricule_{zara.id}"] = "ET26-CP2-001"  # porté par un élève d'une autre classe
    r = client.post(f"/developpeur/matricules/{classe.id}", data=saisie)
    assert "déjà porté par Moussa Ali" in r.data.decode()

    saisie[f"matricule_{zara.id}"] = "ET26 CP1 004"
    r = client.post(f"/developpeur/matricules/{classe.id}", data=saisie)
    assert "ne doit contenir que" in r.data.decode()

    db.session.expire_all()
    assert db.session.get(type(zara), zara.id).matricule == "ET-CP1-001"
    assert db.session.get(type(awa), awa.id).matricule == "ET26-CP1-002"


def test_le_compte_de_l_eleve_suit_son_matricule(client, db, creer_utilisateur, creer_classe, creer_eleve):
    from app.models.user import User
    from app.services import matricules

    classe, zara, eric, brahim, awa = _classe_melangee(creer_classe, creer_eleve)
    compte = creer_utilisateur("Zara Mahamat", "et-cp1-001@eleves.local", "eleve")
    zara.user_id = compte.id
    db.session.commit()
    creer_utilisateur("Fondateur", "fondateur@test.com", "fondateur")
    connecter(client, "fondateur@test.com")

    client.post(f"/developpeur/matricules/{classe.id}", data=_saisie(matricules.proposition(classe)))
    db.session.expire_all()
    assert db.session.get(User, compte.id).email == "et26-cp1-001@eleves.local"

    # La connexion par matricule retrouve bien ce compte.
    from app.auth.routes import _eleve_par_matricule
    assert _eleve_par_matricule("et26-cp1-001").compte.id == compte.id
    assert _eleve_par_matricule("ET-CP1-001") is None


def test_inscription_suivante_prend_la_suite(client, creer_utilisateur, creer_classe, creer_eleve):
    from app.models.eleve import Eleve
    from app.services import matricules

    classe, *_ = _classe_melangee(creer_classe, creer_eleve)
    creer_utilisateur("Fondateur", "fondateur@test.com", "fondateur")
    connecter(client, "fondateur@test.com")
    with client:
        client.post(f"/developpeur/matricules/{classe.id}", data=_saisie(matricules.proposition(classe)))
        assert Eleve.generer_matricule(classe) == "ET26-CP1-005"


def test_page_reservee_a_la_direction(client, creer_utilisateur, creer_classe, creer_eleve):
    classe, *_ = _classe_melangee(creer_classe, creer_eleve)
    creer_utilisateur("Secrétaire", "secretaire@test.com", "secretaire")
    connecter(client, "secretaire@test.com")
    assert client.get("/developpeur/matricules").status_code == 403
    assert client.post(f"/developpeur/matricules/{classe.id}", data={}).status_code == 403


def test_changer_le_prefixe_met_a_jour_toutes_les_classes(client, db, creer_utilisateur, creer_classe, creer_eleve):
    from app.models.ecole import Ecole
    from app.models.eleve import Eleve

    cp1, *_ = _classe_melangee(creer_classe, creer_eleve)
    sixieme = creer_classe("6ème A")
    creer_eleve("Moussa Ali", sixieme, matricule="ET-6-009")
    ecole = db.session.get(Ecole, 1)
    creer_utilisateur("Fondateur", "fondateur@test.com", "fondateur")
    connecter(client, "fondateur@test.com")

    r = client.post("/developpeur/parametres", data={"nom": ecole.nom, "sigle": ecole.sigle, "prefixe_matricule": "OA27"},
                    follow_redirects=True)
    # Rien n'est renuméroté en silence : la direction voit la proposition...
    assert "Vérifiez les changements proposés" in r.data.decode()
    db.session.expire_all()
    assert Eleve.query.filter(Eleve.matricule.like("OA27-%")).count() == 0
    # ... puis confirme.
    r = client.post("/developpeur/matricules/tout", follow_redirects=True)
    assert "5 matricule(s) mis à jour dans toutes les classes" in r.data.decode()
    db.session.expire_all()
    assert {e.nom_complet: e.matricule for e in Eleve.query.all()} == {
        "Zara Mahamat": "OA27-CP1-001", "Éric Abakar": "OA27-CP1-002",
        "Brahim Idriss": "OA27-CP1-003", "awa Deby": "OA27-CP1-004",
        "Moussa Ali": "OA27-6ÈME A-009",
    }


def test_un_bouton_met_a_jour_toutes_les_classes_et_les_comptes_suivent(client, db, creer_utilisateur, creer_classe, creer_eleve):
    from app.models.eleve import Eleve

    classe, zara, eric, brahim, awa = _classe_melangee(creer_classe, creer_eleve)
    # Deux comptes d'élèves dont les matricules vont s'échanger.
    for eleve in (brahim, awa):
        eleve.compte = creer_utilisateur(eleve.nom_complet, f"{eleve.matricule.lower()}@eleves.local", "eleve")
    db.session.commit()
    creer_utilisateur("Fondateur", "fondateur@test.com", "fondateur")
    connecter(client, "fondateur@test.com")

    assert "Mettre à jour toutes les classes" in client.get("/developpeur/matricules").data.decode()
    r = client.post("/developpeur/matricules/tout", follow_redirects=True)
    assert "4 matricule(s) mis à jour" in r.data.decode()
    db.session.expire_all()
    for eleve in Eleve.query.filter(Eleve.nom_complet.in_(["awa Deby", "Brahim Idriss"])):
        assert eleve.compte.email == f"{eleve.matricule.lower()}@eleves.local"
    assert "Mettre à jour toutes les classes" not in client.get("/developpeur/matricules").data.decode()


def test_enregistrer_les_parametres_rattrape_un_ancien_prefixe(client, db, creer_utilisateur, creer_classe, creer_eleve):
    """Le préfixe a été changé avant : un simple enregistrement suffit."""
    from app.models.ecole import Ecole
    from app.models.eleve import Eleve

    _classe_melangee(creer_classe, creer_eleve)
    ecole = db.session.get(Ecole, 1)
    creer_utilisateur("Fondateur", "fondateur@test.com", "fondateur")
    connecter(client, "fondateur@test.com")
    r = client.post("/developpeur/parametres", data={"nom": ecole.nom, "sigle": ecole.sigle, "prefixe_matricule": "ET26"},
                    follow_redirects=True)
    assert "Vérifiez les changements proposés" in r.data.decode()
    client.post("/developpeur/matricules/tout")
    db.session.expire_all()
    assert sorted(e.matricule for e in Eleve.query.all()) == [f"ET26-CP1-00{i}" for i in range(1, 5)]


def test_la_console_plateforme_met_aussi_les_matricules_a_jour(client, db, creer_utilisateur, creer_classe, creer_eleve):
    from app.models.ecole import Ecole
    from app.models.eleve import Eleve

    _classe_melangee(creer_classe, creer_eleve)
    ecole = db.session.get(Ecole, 1)
    creer_utilisateur("Dev", "dev@test.com", "developpeur")
    connecter(client, "dev@test.com")
    r = client.post("/plateforme/1/modifier", data={"nom": ecole.nom, "sigle": ecole.sigle, "prefixe_matricule": "NV"},
                    follow_redirects=True)
    assert r.status_code == 200
    db.session.expire_all()
    assert sorted(e.matricule for e in Eleve.query.all()) == [f"NV-CP1-00{i}" for i in range(1, 5)]
