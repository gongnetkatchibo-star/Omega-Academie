"""Liste des élèves en PDF : document mis en page, pas une copie du tableau."""
from datetime import date

from app.models.classe import Classe
from app.models.eleve import Eleve
from tests.conftest import connecter


def test_liste_nominative_pdf(client, db, creer_utilisateur):
    creer_utilisateur("Direction", "d@t.td", "fondateur")
    classe = Classe(nom="6ème A", niveau=7, annee_scolaire="2026-2027")
    db.session.add(classe)
    db.session.flush()
    db.session.add_all([
        Eleve(nom_complet="Abakar Mahamat", matricule="OA001", sexe="M", classe_id=classe.id,
              date_naissance=date(2014, 3, 2), lieu_naissance="Moundou"),
        Eleve(nom_complet="Zara Ali", matricule="OA002", sexe="F", classe_id=classe.id),
    ])
    db.session.commit()
    connecter(client, "d@t.td")
    reponse = client.get(f"/eleves/export/pdf?classe_id={classe.id}")
    assert reponse.status_code == 200 and reponse.data[:4] == b"%PDF"


def test_liste_noms_seuls(client, db, creer_utilisateur):
    """Export « noms seuls » : aucune autre donnée personnelle."""
    import pypdfium2
    creer_utilisateur("Direction", "d@t.td", "fondateur")
    classe = Classe(nom="5ème B", niveau=8, annee_scolaire="2026-2027")
    db.session.add(classe)
    db.session.flush()
    db.session.add(Eleve(nom_complet="Abakar Mahamat", matricule="OA777", sexe="M", classe_id=classe.id,
                         date_naissance=date(2014, 3, 2), lieu_naissance="Moundou"))
    db.session.commit()
    connecter(client, "d@t.td")
    reponse = client.get(f"/eleves/export/pdf?classe_id={classe.id}&contenu=noms")
    assert reponse.status_code == 200
    document = pypdfium2.PdfDocument(reponse.data)
    texte = "".join(document[i].get_textpage().get_text_range() for i in range(len(document)))
    assert "ABAKAR MAHAMAT" in texte
    assert "OA777" not in texte and "Moundou" not in texte and "02/03/2014" not in texte


def test_csv_noms_seuls(client, db, creer_utilisateur):
    creer_utilisateur("Direction", "d@t.td", "fondateur")
    classe = Classe(nom="4ème C", niveau=9, annee_scolaire="2026-2027")
    db.session.add(classe)
    db.session.flush()
    db.session.add(Eleve(nom_complet="Zara Ali", matricule="OA888", sexe="F", classe_id=classe.id,
                         telephone_parent="+23566000000"))
    db.session.commit()
    connecter(client, "d@t.td")
    texte = client.get(f"/eleves/export/csv?classe_id={classe.id}&contenu=noms").data.decode("utf-8-sig")
    assert "Zara Ali" in texte and "OA888" not in texte and "66000000" not in texte
    assert client.get(f"/eleves/export/xlsx?classe_id={classe.id}&contenu=noms").status_code == 200
