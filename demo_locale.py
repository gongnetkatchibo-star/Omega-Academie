"""Démonstration locale de Toumaï Edu School (déc. 2026).

Lance l'application sur http://127.0.0.1:5000 avec une base SÉPARÉE
(instance/demo.db), remplie de données fictives au premier lancement.
La base en ligne (DATABASE_URL du fichier .env) n'est jamais utilisée.

Comptes (mot de passe : demo12345) :
  fondateur@csoa.td  — Fondateur (accès complet de l'école)
  dir@csoa.td        — Directeur du primaire
  prof@csoa.td       — Enseignant
"""
import io
import os
import sys
from datetime import date, timedelta

RACINE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, RACINE)
os.chdir(RACINE)
BASE = os.path.join(RACINE, "instance", "demo.db")
os.makedirs(os.path.dirname(BASE), exist_ok=True)
# Imposé AVANT le .env : load_dotenv ne remplace jamais une variable déjà définie.
os.environ["DATABASE_URL"] = "sqlite:///" + BASE.replace("\\", "/")
os.environ.setdefault("SECRET_KEY", "demo-locale-toumai-123456789")
os.environ["REDIS_URL"] = ""

from app import create_app  # noqa: E402
from app.extensions import db  # noqa: E402

app = create_app("development")


def remplir():
    from flask import g
    from PIL import Image, ImageDraw
    from app.models.classe import Classe
    from app.models.ecole import Ecole
    from app.models.eleve import Eleve
    from app.models.ressource import Ressource
    from app.models.user import User

    db.create_all()
    ecole = Ecole(nom="Complexe Scolaire Oméga Académie", sigle="CSOA", ville="Pala", pays="Tchad",
                  prefixe_matricule="CSOA26", identifiant="csoa", actif=True)
    db.session.add(ecole)
    db.session.commit()
    g.ecole_id = ecole.id

    def compte(nom, email, role):
        u = User(nom_complet=nom, email=email, role=role, statut="actif", ecole_id=ecole.id)
        u.set_mot_de_passe("demo12345")
        db.session.add(u)

    compte("Kanezouné Gongnet", "fondateur@csoa.td", "fondateur")
    compte("Directeur Primaire", "dir@csoa.td", "directeur_primaire")
    compte("Enseignant Démo", "prof@csoa.td", "enseignant")

    classes = {}
    for nom, niveau in (("CP1", 1), ("CP2", 2), ("CE1", 3), ("CE2", 4), ("CM1", 5), ("CM2", 6)):
        classes[nom] = Classe(nom=nom, niveau=niveau, annee_scolaire="2026-2027", ecole_id=ecole.id)
        db.session.add(classes[nom])
    db.session.commit()

    prenoms = ["Zara Mahamat", "Brahim Idriss", "Awa Deby", "Éric Abakar", "Fatimé Oumar", "Moussa Ali",
               "Hawa Saleh", "Youssouf Adoum", "Khadija Moussa", "Ousmane Kaya", "Salma Djibrine", "Ali Hassan"]
    for nom_classe, classe in classes.items():
        for i, nom in enumerate(prenoms[:8], 1):
            db.session.add(Eleve(nom_complet=nom, sexe="F" if nom.split()[0] in ("Zara", "Awa", "Fatimé", "Hawa") else "M",
                                 classe_id=classe.id, ecole_id=ecole.id, actif=True,
                                 # Ancien préfixe, pour montrer la correction des matricules.
                                 matricule=f"OA26-{nom_classe}-{i:03d}",
                                 date_inscription=date(2026, 9, 1) + timedelta(days=i)))
    # Deux élèves inscrits au dernier moment en CP1 (série repartie à 001).
    for i, nom in enumerate(["Mariam Tahir", "Ali Hassan"], 1):
        db.session.add(Eleve(nom_complet=nom, sexe="M", classe_id=classes["CP1"].id, ecole_id=ecole.id, actif=True,
                             matricule=f"CSOA26-CP1-{i:03d}", date_inscription=date(2026, 11, 25) + timedelta(days=i)))

    image = Image.new("RGB", (900, 600), (240, 245, 250))
    ImageDraw.Draw(image).text((60, 60), "Document protégé : consultation sur place", fill=(20, 60, 120))
    tampon = io.BytesIO()
    image.save(tampon, "PNG")
    db.session.add(Ressource(titre="Carte (consultation sur place)", type="cours", nom_fichier="carte.png",
                             contenu=tampon.getvalue(), type_mime="image/png", consultation_sur_place=True, public="tous"))
    db.session.commit()


if __name__ == "__main__":
    with app.app_context():
        db.create_all()
        from app.models.ecole import Ecole
        if db.session.query(Ecole).execution_options(tous_etablissements=True).filter_by(identifiant="csoa").first() is None:
            print("Création des données de démonstration...")
            remplir()
    print("\n=== Démonstration : http://127.0.0.1:5000  (fondateur@csoa.td / demo12345) ===\n")
    app.run(host="127.0.0.1", port=5000, debug=False, use_reloader=False)
