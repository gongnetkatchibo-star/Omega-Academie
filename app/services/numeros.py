"""Numéros de téléphone mobiles, quel que soit le pays de l'école.

Un numéro saisi sans indicatif est lu comme un numéro du pays de l'école
(champ « Pays » de l'établissement). Un numéro saisi avec « + » ou « 00 »
est accepté tel quel, d'où qu'il soit : un parent installé à l'étranger
reste joignable.

Le Tchad garde exactement la règle d'origine (8 chiffres commençant par
6 ou 9, voir utils.normaliser_numero_tchad). Pour les autres pays, on
vérifie la longueur du numéro national quand elle est fixe."""

import re
import unicodedata

# Pays (minuscules, sans accents) › (indicatif, chiffres du numéro
# national ou None si variable, préfixe national à retirer devant).
PAYS = {
    "tchad": ("235", 8, ""),
    "cameroun": ("237", 9, ""),
    "centrafrique": ("236", 8, ""),
    "republique centrafricaine": ("236", 8, ""),
    "niger": ("227", 8, ""),
    "nigeria": ("234", 10, "0"),
    "soudan": ("249", 9, "0"),
    "congo": ("242", 9, ""),
    "republique du congo": ("242", 9, ""),
    "rdc": ("243", 9, "0"),
    "republique democratique du congo": ("243", 9, "0"),
    "gabon": ("241", None, ""),
    "guinee equatoriale": ("240", 9, ""),
    "senegal": ("221", 9, ""),
    "mali": ("223", 8, ""),
    "burkina faso": ("226", 8, ""),
    "cote d'ivoire": ("225", 10, ""),
    "benin": ("229", 10, ""),
    "togo": ("228", 8, ""),
    "guinee": ("224", 9, ""),
    "mauritanie": ("222", 8, ""),
    "france": ("33", 9, "0"),
}
PAYS_PAR_DEFAUT = "tchad"


def _cle_pays(pays):
    texte = unicodedata.normalize("NFKD", (pays or "").strip().lower())
    texte = "".join(c for c in texte if not unicodedata.combining(c)).replace("’", "'")
    return texte if texte in PAYS else PAYS_PAR_DEFAUT


def indicatif(pays):
    return PAYS[_cle_pays(pays)][0]


def normaliser_numero(saisie, pays=None):
    """Numéro saisi › « +<indicatif><numéro> », ou None s'il n'est pas
    valable. `pays` : celui de l'école (Tchad si vide ou inconnu)."""
    from app.utils import normaliser_numero_tchad

    saisie = (saisie or "").strip()
    chiffres = re.sub(r"[^0-9]", "", saisie)
    if not chiffres:
        return None
    international = saisie.startswith("+") or chiffres.startswith("00")
    if chiffres.startswith("00"):
        chiffres = chiffres[2:]

    cle = _cle_pays(pays)
    code, longueur, prefixe = PAYS[cle]

    if international:
        if chiffres.startswith("235"):  # numéro tchadien : la règle d'origine
            return normaliser_numero_tchad(chiffres)
        return f"+{chiffres}" if 8 <= len(chiffres) <= 15 else None

    if cle == "tchad":
        return normaliser_numero_tchad(chiffres)

    national = chiffres
    if longueur and len(national) == len(code) + longueur and national.startswith(code):
        national = national[len(code):]  # indicatif tapé sans « + »
    if prefixe and national.startswith(prefixe) and (longueur is None or len(national) == longueur + len(prefixe)):
        national = national[len(prefixe):]
    if longueur is not None and len(national) != longueur:
        return None
    if longueur is None and not 6 <= len(national) <= 12:
        return None
    return f"+{code}{national}"


def numero_lisible(numero):
    """« +23566123456 » › « +235 66 12 34 56 » ; « +237690112233 » ›
    « +237 690 11 22 33 ». Les chiffres sont groupés par deux, avec un
    groupe de trois en tête quand leur nombre est impair."""
    if not numero or not numero.startswith("+"):
        return numero or ""
    chiffres = numero[1:]
    code = next(
        (c for c in sorted({v[0] for v in PAYS.values()}, key=len, reverse=True) if chiffres.startswith(c)),
        None,
    )
    if code is None:
        return numero
    national = chiffres[len(code):]
    groupes = []
    if len(national) % 2:
        groupes.append(national[:3])
        national = national[3:]
    groupes += [national[i:i + 2] for i in range(0, len(national), 2)]
    return f"+{code} " + " ".join(groupes)


def normaliser_numero_ecole(saisie, longueur=30):
    """Pour un champ facultatif : le numéro au format international s'il
    est reconnu pour le pays de l'école, sinon la saisie telle quelle
    (tronquée), plutôt que de refuser un numéro inhabituel."""
    from app.services.tenant import ecole_courante

    saisie = (saisie or "").strip()
    if not saisie:
        return ""
    ecole = ecole_courante()
    return (normaliser_numero(saisie, ecole.pays if ecole else None) or saisie)[:longueur]


_SEPARATEURS = re.compile(r"[/;,\\|]|\s(?:et|ou|and)\s", re.IGNORECASE)


def verifier_numero(saisie):
    """(numéro à enregistrer, erreur) pour un champ « un seul numéro ».
    Deux numéros sur une même ligne (séparés par « / », « ; », « , » ou
    « et ») rendent le contact WhatsApp invalide : on refuse et on
    renvoie vers le champ « Autre numéro ». Un numéro non reconnu est
    signalé plutôt que gardé tel quel. Vide : accepté."""
    from app.services.tenant import ecole_courante

    saisie = (saisie or "").strip()
    if not saisie:
        return "", None
    if _SEPARATEURS.search(saisie):
        return saisie, "Un seul numéro par champ : mettez le second dans « Autre numéro » (pas de « / » entre deux numéros)."
    ecole = ecole_courante()
    numero = normaliser_numero(saisie, ecole.pays if ecole else None)
    if numero is None:
        return saisie, f"Le numéro « {saisie} » n'est pas valide pour le pays de l'école : vérifiez le nombre de chiffres."
    return numero, None


def separer_numeros(texte):
    """« 66123456 / 99123456 » -> ["66123456", "99123456"] (vide : [])."""
    return [morceau.strip() for morceau in _SEPARATEURS.split(texte or "") if morceau and morceau.strip()]


def corriger_numeros_existants(app):
    """Au démarrage : les dossiers enregistrés avant le contrôle « un seul
    numéro par champ » peuvent porter deux numéros séparés par « / ». Le
    premier reste dans « Téléphone du parent », le second passe dans
    « Autre numéro » si ce champ est vide (demande de la direction,
    déc. 2026). Si « Autre numéro » est déjà rempli, rien n'est perdu :
    le dossier est laissé tel quel et signalé dans le journal du serveur."""
    from app.extensions import db
    from app.models.ecole import Ecole
    from app.models.eleve import Eleve

    try:
        tous = {"tous_etablissements": True}
        pays = {e.id: e.pays for e in db.session.query(Ecole).execution_options(**tous).all()}
        corriges, a_voir = 0, []
        for eleve in db.session.query(Eleve).execution_options(**tous).all():
            for champ, autre in (("telephone_parent", "telephone_urgence"), ("telephone_urgence", "telephone_parent")):
                valeur = getattr(eleve, champ)
                if not valeur or not _SEPARATEURS.search(valeur):
                    continue
                morceaux = separer_numeros(valeur)
                libre = not getattr(eleve, autre)
                if len(morceaux) == 2 and libre:
                    p = pays.get(eleve.ecole_id)
                    premier, second = (normaliser_numero(m, p) or m for m in morceaux)
                    setattr(eleve, champ, premier[:30])
                    setattr(eleve, autre, second[:30])
                    corriges += 1
                elif len(morceaux) == 1:
                    setattr(eleve, champ, (normaliser_numero(morceaux[0], pays.get(eleve.ecole_id)) or morceaux[0])[:30])
                    corriges += 1
                else:
                    a_voir.append(f"{eleve.nom_complet} ({eleve.matricule})")
        if corriges:
            db.session.commit()
            app.logger.info("Numéros de parents : %s dossier(s) corrigé(s) (deux numéros séparés)", corriges)
        if a_voir:
            app.logger.warning("Numéros de parents à séparer à la main : %s", ", ".join(a_voir))
    except Exception:
        db.session.rollback()
        app.logger.exception("Correction des numéros de parents impossible")
