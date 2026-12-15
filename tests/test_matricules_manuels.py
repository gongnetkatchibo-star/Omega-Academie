"""Modification manuelle des matricules (incident du 15/12/2026) : classes
à accent (6ème, 5ème) et échange de numéros entre deux camarades."""
import re

from tests.conftest import connecter


def _formulaire(client, eleve_id):
    page = client.get(f"/eleves/{eleve_id}/modifier").data.decode()
    champs = dict(re.findall(r'name="([a-z_]+)"[^>]*value="([^"]*)"', page))
    champs.pop("echanger_matricule", None)  # case à cocher : non cochée par défaut
    return champs


def test_dossier_d_un_eleve_de_6eme(client, db, creer_utilisateur, creer_classe, creer_eleve):
    sixieme = creer_classe("6ème", niveau=7)
    a = creer_eleve("Adam A", sixieme, matricule="OA26-6ÈME-002")
    creer_utilisateur("Fondateur", "f@t.td", "fondateur")
    connecter(client, "f@t.td")
    champs = _formulaire(client, a.id)
    champs["matricule"] = "OA26-6ème-001"
    r = client.post(f"/eleves/{a.id}/modifier", data=champs, follow_redirects=True).data.decode()
    db.session.expire_all()
    assert a.matricule == "OA26-6ÈME-001", r


def test_echange_de_numeros_entre_deux_camarades(client, db, creer_utilisateur, creer_classe, creer_eleve):
    cp = creer_classe("CP1")
    a = creer_eleve("Alice A", cp, matricule="OA26-CP1-001")
    b = creer_eleve("Boris B", cp, matricule="OA26-CP1-002")
    creer_utilisateur("Fondateur", "f@t.td", "fondateur")
    connecter(client, "f@t.td")
    champs = _formulaire(client, b.id)
    champs["matricule"] = "OA26-CP1-001"
    r = client.post(f"/eleves/{b.id}/modifier", data=champs, follow_redirects=True).data.decode()
    assert "Échanger" in r
    db.session.expire_all()
    assert (a.matricule, b.matricule) == ("OA26-CP1-001", "OA26-CP1-002")
    champs["echanger_matricule"] = "1"
    client.post(f"/eleves/{b.id}/modifier", data=champs, follow_redirects=True)
    db.session.expire_all()
    assert (a.matricule, b.matricule) == ("OA26-CP1-002", "OA26-CP1-001")


def test_page_de_la_classe_6eme_enregistre_les_saisies(client, db, creer_utilisateur, creer_classe, creer_eleve):
    sixieme = creer_classe("6ème", niveau=7)
    a = creer_eleve("Adam A", sixieme, matricule="OA26-6ÈME-002")
    b = creer_eleve("Bella B", sixieme, matricule="OA26-6ÈME-001")
    creer_utilisateur("Fondateur", "f@t.td", "fondateur")
    connecter(client, "f@t.td")
    r = client.post(f"/developpeur/matricules/{sixieme.id}", data={
        f"matricule_{a.id}": "OA26-6ÈME-001", f"matricule_{b.id}": "OA26-6ÈME-002"}, follow_redirects=True).data.decode()
    db.session.expire_all()
    assert (a.matricule, b.matricule) == ("OA26-6ÈME-001", "OA26-6ÈME-002"), r
