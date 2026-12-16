"""Remarques de Kanezouné (15/12/2026) : « Posez votre question » dans la
case, exemples de questions écrits comme de vraies questions, et
vouvoiement sur toute la plateforme."""
import glob
import re

from tests.conftest import connecter
from app.services.assistant import questions_suggerees, repondre


def test_case_de_l_assistant(client, db, creer_utilisateur):
    creer_utilisateur("Fond", "f@t.td", "fondateur")
    connecter(client, "f@t.td")
    page = client.get("/assistant/").get_data(as_text=True)
    assert 'placeholder="Posez votre question"' in page
    assert "Ta question" not in page and "tu peux" not in page


def test_exemples_sont_de_vraies_questions(db):
    for role in ("fondateur", "comptable", "secretaire", "enseignant", "parent", "directeur_primaire"):
        for q in questions_suggerees(role):
            assert q[0].isupper() and q.endswith(" ?"), q


def test_chaque_exemple_obtient_une_reponse(db, creer_utilisateur):
    for role, mail in (("fondateur", "f@t.td"), ("enseignant", "e@t.td"), ("parent", "p@t.td"), ("secretaire", "s@t.td")):
        u = creer_utilisateur("X", mail, role)
        for q in questions_suggerees(role):
            assert not repondre(u, q).startswith("Je ne sais pas"), (role, q)


def test_plus_de_tutoiement_dans_l_interface():
    motif = re.compile(r"(?<![\w'-])(tu|ton|tes|toi)(?![\w'-])", re.I)
    for f in glob.glob("app/templates/**/*.html", recursive=True):
        texte = open(f, encoding="utf-8").read()
        for bout in re.findall(r'_\(["\']([^"\']+)["\']\)', texte):
            assert not motif.search(bout), (f, bout)


def test_listes_en_tableaux(client, db, creer_utilisateur, creer_classe):
    creer_utilisateur("Fond", "f@t.td", "fondateur")
    creer_classe("CP1")
    connecter(client, "f@t.td")
    assert 'class="table table-classes"' in client.get("/classes/").get_data(as_text=True)
