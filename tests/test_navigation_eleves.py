"""Dossier d'un élève : précédent / suivant et retour à la liste filtrée."""

from tests.conftest import connecter


def test_precedent_suivant_et_retour_gardent_la_classe(client, creer_utilisateur, creer_classe, creer_eleve):
    cp1, cp2 = creer_classe("CP1"), creer_classe("CP2", niveau=2)
    a = creer_eleve("Alice Abakar", cp1)
    b = creer_eleve("Brahim Idriss", cp1)
    c = creer_eleve("Zara Mahamat", cp1)
    autre = creer_eleve("Moussa Ali", cp2)
    creer_utilisateur("Fondateur", "fondateur@test.com", "fondateur")
    connecter(client, "fondateur@test.com")

    liste = client.get(f"/eleves/?classe_id={cp1.id}").data.decode()
    assert f"/eleves/{b.id}?classe_id={cp1.id}" in liste

    page = client.get(f"/eleves/{b.id}?classe_id={cp1.id}").data.decode()
    assert f"/eleves/{a.id}?classe_id={cp1.id}" in page and f"/eleves/{c.id}?classe_id={cp1.id}" in page
    assert f"/eleves/{autre.id}" not in page          # l'autre classe est ignorée
    assert f'href="/eleves/?classe_id={cp1.id}"' in page  # retour à la même classe
    assert "2 / 3" in page

    premier = client.get(f"/eleves/{a.id}?classe_id={cp1.id}").data.decode()
    assert "1 / 3" in premier and 'rel="prev"' not in premier
