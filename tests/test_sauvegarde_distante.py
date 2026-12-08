"""Copie des sauvegardes hors du serveur (déc. 2026)."""

import pytest
import requests

from app.services import sauvegarde_distante as sd

ADRESSE = "https://compte.blob.core.windows.net/sauvegardes?sv=2024&sig=SECRET123"


class FauxStockage:
    """Conteneur Azure en mémoire : PUT, DELETE et liste."""

    def __init__(self, fichiers=None, panne=None):
        self.fichiers = dict(fichiers or {})  # nom -> date (texte HTTP)
        self.panne = panne
        self.appels = []

    def __call__(self, methode, adresse, timeout=None, data=None, headers=None):
        self.appels.append((methode, adresse))
        if self.panne == "reseau":
            raise requests.ConnectionError(f"échec vers {adresse}")
        if self.panne:
            return self._reponse(self.panne)
        chemin = adresse.split("?")[0]
        if methode == "GET":
            blobs = "".join(
                f"<Blob><Name>{n}</Name><Properties><Last-Modified>{d}</Last-Modified></Properties></Blob>"
                for n, d in self.fichiers.items()
            )
            return self._reponse(200, f"<EnumerationResults><Blobs>{blobs}</Blobs><NextMarker/></EnumerationResults>")
        nom = chemin.rsplit("/", 1)[1]
        if methode == "PUT":
            assert headers["x-ms-blob-type"] == "BlockBlob"
            self.fichiers[nom] = "Tue, 08 Dec 2026 01:00:00 GMT"
            self.contenu = data.read()
            return self._reponse(201)
        if methode == "DELETE":
            self.fichiers.pop(nom, None)
            return self._reponse(202)
        raise AssertionError(methode)

    @staticmethod
    def _reponse(code, texte=""):
        reponse = requests.Response()
        reponse.status_code = code
        reponse._content = texte.encode()
        return reponse


def _dossier(tmp_path, *noms):
    for nom in noms:
        (tmp_path / nom).write_bytes(b"contenu de " + nom.encode())
    return str(tmp_path)


def test_envoie_ce_qui_manque_et_rien_d_autre(tmp_path, monkeypatch):
    stockage = FauxStockage({"base_20261207_010000.dump": "Mon, 07 Dec 2026 01:00:00 GMT"})
    monkeypatch.setattr(sd.requests, "request", stockage)
    dossier = _dossier(
        tmp_path, "base_20261207_010000.dump", "base_20261208_010000.dump",
        "ecole1_sauvegarde_omega_2026-12-08.zip", "notes.txt", "base_20261208_010000.dump.partiel",
    )
    envoyees, supprimees = sd.copier(dossier, ADRESSE, garder=30, journal=lambda _: None)
    assert (envoyees, supprimees) == (2, 0)
    assert set(stockage.fichiers) == {
        "base_20261207_010000.dump", "base_20261208_010000.dump", "ecole1_sauvegarde_omega_2026-12-08.zip",
    }
    # Rien à renvoyer la nuit suivante.
    assert sd.copier(dossier, ADRESSE, journal=lambda _: None) == (0, 0)


def test_les_plus_anciennes_copies_sont_retirees_par_serie(tmp_path, monkeypatch):
    stockage = FauxStockage({
        "base_20261201_010000.dump": "Tue, 01 Dec 2026 01:00:00 GMT",
        "base_20261202_010000.dump": "Wed, 02 Dec 2026 01:00:00 GMT",
        "base_20261203_010000.dump": "Thu, 03 Dec 2026 01:00:00 GMT",
        "ecole1_sauvegarde_a.zip": "Tue, 01 Dec 2026 01:00:00 GMT",
        "ecole2_sauvegarde_a.zip": "Tue, 01 Dec 2026 01:00:00 GMT",
        "autre_fichier.txt": "Thu, 01 Jan 2026 01:00:00 GMT",
    })
    monkeypatch.setattr(sd.requests, "request", stockage)
    assert sd.copier(_dossier(tmp_path), ADRESSE, garder=2, journal=lambda _: None) == (0, 1)
    assert "base_20261201_010000.dump" not in stockage.fichiers
    # Chaque école garde les siennes ; un fichier étranger n'est pas touché.
    assert {"ecole1_sauvegarde_a.zip", "ecole2_sauvegarde_a.zip", "autre_fichier.txt"} <= set(stockage.fichiers)


@pytest.mark.parametrize("panne", ["reseau", 403])
def test_echec_signale_sans_reveler_la_signature(tmp_path, monkeypatch, panne):
    monkeypatch.setattr(sd.requests, "request", FauxStockage(panne=panne))
    with pytest.raises(sd.EchecCopie) as erreur:
        sd.copier(_dossier(tmp_path, "base_20261208_010000.dump"), ADRESSE)
    assert "SECRET123" not in str(erreur.value)
    assert "blob.core" not in str(erreur.value)


@pytest.mark.parametrize("adresse", ["", "http://compte.blob.core.windows.net/c?sig=x", "https://compte.blob.core.windows.net/c", "https://compte.blob.core.windows.net/?sig=x"])
def test_adresse_refusee(adresse):
    with pytest.raises(sd.EchecCopie):
        sd.controler_adresse(adresse)


def test_commande_sans_reglage_ne_fait_rien(app):
    resultat = app.test_cli_runner().invoke(args=["copier-sauvegardes-ailleurs"])
    assert resultat.exit_code == 0
    assert "non réglée" in resultat.output


def test_commande_envoie_et_echoue_proprement(app, tmp_path, monkeypatch):
    stockage = FauxStockage()
    monkeypatch.setattr(sd.requests, "request", stockage)
    app.config["SAUVEGARDE_DISTANTE_URL"] = ADRESSE
    dossier = _dossier(tmp_path, "base_20261208_010000.dump")
    resultat = app.test_cli_runner().invoke(args=["copier-sauvegardes-ailleurs", "--dossier", dossier])
    assert resultat.exit_code == 0, resultat.output
    assert stockage.contenu == b"contenu de base_20261208_010000.dump"
    assert "SECRET123" not in resultat.output

    stockage.panne = 403
    resultat = app.test_cli_runner().invoke(args=["copier-sauvegardes-ailleurs", "--dossier", dossier])
    assert resultat.exit_code != 0
    assert "SECRET123" not in resultat.output
