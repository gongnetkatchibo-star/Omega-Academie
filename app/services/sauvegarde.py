"""Sauvegarde complète d'un établissement et restauration.

Le fichier `donnees.json` de l'archive contient TOUTES les tables de
l'école, dans un format fidèle (dates, montants, fichiers binaires,
mots de passe hachés), pour pouvoir tout remettre en place à
l'identique. La restauration remplace les données de l'école par celles
de l'archive, dans une seule transaction : en cas d'erreur, rien ne
change."""

import base64
import datetime as dt
import json
from decimal import Decimal

from sqlalchemy import Boolean, Date, DateTime, LargeBinary, Numeric, Time, select

from app.extensions import db
from app.services.temps import maintenant

VERSION_FORMAT = 2
NOM_FICHIER_DONNEES = "donnees.json"

# Références « souples » (pas de clé étrangère en base) à recalculer
# après restauration : colonne -> {valeur du module: table visée}.
REFERENCES_SOUPLES = {
    "mouvements_caisse": ("origine_module", "origine_id", {"finances": "paiements", "salaires": "salaires"}),
}

TOUS = {"tous_etablissements": True}


# Rôles qu'une restauration ne crée jamais : une archive retouchée ne
# doit pas pouvoir fabriquer un administrateur de la plateforme.
ROLES_INTERDITS = ("developpeur", "super_administrateur")
# Taille maximale du fichier de données une fois décompressé.
TAILLE_MAX_DONNEES = 2 * 1024 * 1024 * 1024
# Réglages de l'école repris par la sauvegarde (en plus de ses tables).
CHAMPS_ECOLE = (
    "ville", "pays", "slogan", "nom_arabe", "ville_arabe", "couleur_theme", "couleur_accent",
    "logo", "logo_mime", "filigrane", "filigrane_mime", "signature", "cachet",
)


class ErreurRestauration(Exception):
    pass


def _canonique(valeur):
    """Écriture JSON sur laquelle porte la signature : clés triées, sans
    espace. `ecrire_donnees` produit exactement le même texte, morceau
    par morceau."""
    return json.dumps(valeur, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _empreinte(donnees):
    """Signature de l'archive (HMAC avec la clé secrète du serveur)."""
    import hashlib
    import hmac
    from flask import current_app

    contenu = {k: v for k, v in donnees.items() if k != "signature"}
    texte = _canonique(contenu).encode("utf-8")
    return hmac.new(current_app.config["SECRET_KEY"].encode("utf-8"), texte, hashlib.sha256).hexdigest()


def signature_valide(donnees):
    """True : signée par ce serveur et intacte ; False : retouchée ou
    signée ailleurs ; None : sans signature (archive ancienne, ou
    signature retirée). Seul True garantit que l'archive est intacte."""
    import hmac

    if not donnees.get("signature"):
        return None
    return hmac.compare_digest(str(donnees["signature"]), _empreinte(donnees))


def archive_de_cette_ecole(ecole, donnees):
    identite = donnees.get("ecole") or {}
    return bool(
        (identite.get("prefixe_matricule") and identite.get("prefixe_matricule") == ecole.prefixe_matricule)
        or (identite.get("sigle") and (identite.get("sigle") or "").lower() == (ecole.sigle or "").lower())
    )


def tables_de_l_ecole():
    """Tables rattachées à une école, dans l'ordre où on peut les
    remplir (une table vient toujours après celles qu'elle référence)."""
    from app.services.tenant import modeles_rattaches

    rattachees = {m.__table__.name for m in modeles_rattaches()}
    return [t for t in db.metadata.sorted_tables if t.name in rattachees]


def _table_parents():
    return db.metadata.tables["eleve_parents"]


def _vers_json(valeur):
    if valeur is None or isinstance(valeur, (bool, int, float, str)):
        return valeur
    if isinstance(valeur, (dt.datetime, dt.date, dt.time)):
        return valeur.isoformat()
    if isinstance(valeur, Decimal):
        return str(valeur)
    if isinstance(valeur, (bytes, memoryview)):
        return base64.b64encode(bytes(valeur)).decode("ascii")
    return str(valeur)


def _depuis_json(valeur, colonne):
    if valeur is None:
        return None
    type_colonne = colonne.type
    if isinstance(type_colonne, LargeBinary):
        return base64.b64decode(valeur)
    if isinstance(type_colonne, DateTime):
        return dt.datetime.fromisoformat(valeur)
    if isinstance(type_colonne, Date):
        return dt.date.fromisoformat(valeur[:10])
    if isinstance(type_colonne, Time):
        return dt.time.fromisoformat(valeur)
    if isinstance(type_colonne, Numeric):
        return Decimal(str(valeur))
    if isinstance(type_colonne, Boolean):
        return bool(valeur)
    return valeur


# Lignes lues à la fois pendant l'export : peu quand la table contient des
# fichiers (jusqu'à 20 Mo chacun), pour ne jamais en avoir plus de
# quelques-uns en mémoire.
LOT_LIGNES = 500
LOT_FICHIERS = 4


def _lignes(table, ecole_id):
    """Lignes de l'école dans cette table, lues par petits lots."""
    lot = LOT_FICHIERS if any(isinstance(c.type, LargeBinary) for c in table.columns) else LOT_LIGNES
    ids = db.session.execute(
        select(table.c.id).where(table.c.ecole_id == ecole_id).order_by(table.c.id), execution_options=TOUS
    ).scalars().all()
    for debut in range(0, len(ids), lot):
        lignes = db.session.execute(
            select(table).where(table.c.id.in_(ids[debut:debut + lot])).order_by(table.c.id), execution_options=TOUS
        ).mappings().all()
        for ligne in lignes:
            yield {c: _vers_json(v) for c, v in ligne.items()}


def _liens_parents(ecole_id):
    eleves = db.metadata.tables["eleves"]
    parents = _table_parents()
    liens = db.session.execute(
        select(parents).where(parents.c.eleve_id.in_(select(eleves.c.id).where(eleves.c.ecole_id == ecole_id))),
        execution_options=TOUS,
    ).mappings().all()
    return [dict(lien) for lien in liens]


def _entete(ecole):
    """Tout ce que contient la sauvegarde en dehors des tables."""
    from app.models.permission import Permission

    permissions = db.session.execute(
        select(Permission.role, Permission.module, Permission.autorise).where(Permission.ecole_id == ecole.id)
    ).all()
    return {
        "version": VERSION_FORMAT,
        "date": maintenant().isoformat(timespec="seconds"),
        "ecole": {"nom": ecole.nom, "sigle": ecole.sigle, "prefixe_matricule": ecole.prefixe_matricule},
        "reglages_ecole": {champ: _vers_json(getattr(ecole, champ, None)) for champ in CHAMPS_ECOLE},
        "permissions": [{"role": r, "module": m, "autorise": bool(a)} for r, m, a in permissions],
    }


def exporter_ecole(ecole):
    """Dictionnaire complet des données de l'école, prêt pour json.dumps.
    Tout est en mémoire : pour écrire une archive, préférer `ecrire_donnees`."""
    donnees = _entete(ecole)
    tables = {table.name: list(_lignes(table, ecole.id)) for table in tables_de_l_ecole()}
    tables[_table_parents().name] = _liens_parents(ecole.id)
    donnees["tables"] = tables
    donnees["signature"] = _empreinte(donnees)
    return donnees


def ecrire_donnees(ecole, sortie):
    """Écrit dans `sortie` (fichier binaire) le même contenu que
    json.dumps(exporter_ecole(ecole)), ligne après ligne : la mémoire
    utilisée ne dépend plus de la taille de l'école (une bibliothèque de
    plusieurs Go faisait échouer la sauvegarde, audit déc. 2026).

    La signature porte sur l'écriture « canonique » du contenu (voir
    _empreinte) : on écrit donc dans cet ordre exact, clés triées, et la
    signature vient à la fin du fichier."""
    import hashlib
    import hmac
    from flask import current_app

    signature = hmac.new(current_app.config["SECRET_KEY"].encode("utf-8"), digestmod=hashlib.sha256)

    def ecrire(texte):
        morceau = texte.encode("utf-8")
        signature.update(morceau)
        sortie.write(morceau)

    entete = _entete(ecole)
    # Ordre alphabétique des clés : date, ecole, permissions, reglages_ecole, tables, version.
    ecrire("{" + ",".join(
        f"{_canonique(cle)}:{_canonique(entete[cle])}" for cle in ("date", "ecole", "permissions", "reglages_ecole")
    ))
    ecrire(',"tables":{')
    sources = {table.name: (lambda table=table: _lignes(table, ecole.id)) for table in tables_de_l_ecole()}
    sources[_table_parents().name] = lambda: _liens_parents(ecole.id)
    for rang, nom in enumerate(sorted(sources)):
        ecrire(("," if rang else "") + _canonique(nom) + ":[")
        for position, ligne in enumerate(sources[nom]()):
            ecrire(("," if position else "") + _canonique(ligne))
        ecrire("]")
    ecrire('},"version":' + _canonique(entete["version"]))
    signature.update(b"}")  # l'accolade finale fait partie du texte signé
    sortie.write((',"signature":' + _canonique(signature.hexdigest()) + "}").encode("utf-8"))


def lire_archive(archive):
    """Extrait et contrôle le contenu d'une archive de sauvegarde."""
    if NOM_FICHIER_DONNEES not in archive.namelist():
        raise ErreurRestauration(
            "Cette archive ne contient pas de fichier de restauration (sauvegarde d'une ancienne version)."
        )
    if archive.getinfo(NOM_FICHIER_DONNEES).file_size > TAILLE_MAX_DONNEES:
        raise ErreurRestauration("Le fichier de sauvegarde est anormalement volumineux : restauration refusée.")
    try:
        donnees = json.loads(archive.read(NOM_FICHIER_DONNEES).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise ErreurRestauration("Le fichier de sauvegarde est illisible.")
    if donnees.get("version") != VERSION_FORMAT or not isinstance(donnees.get("tables"), dict):
        raise ErreurRestauration("Format de sauvegarde non reconnu.")
    return donnees


def _vider_ecole(ecole_id):
    eleves = db.metadata.tables["eleves"]
    parents = _table_parents()
    db.session.execute(
        parents.delete().where(parents.c.eleve_id.in_(select(eleves.c.id).where(eleves.c.ecole_id == ecole_id))),
        execution_options=TOUS,
    )
    _detacher_comptes_hors_ecole(ecole_id)
    for table in reversed(tables_de_l_ecole()):
        db.session.execute(table.delete().where(table.c.ecole_id == ecole_id), execution_options=TOUS)


def _detacher_comptes_hors_ecole(ecole_id):
    """Les tables de la plateforme qui ne sont pas sauvegardées avec l'école
    (demandes d'assistance et leurs messages, par exemple) peuvent citer un
    compte de l'école. Ces lignes sont gardées, mais le lien vers le compte
    est vidé : sinon la base refuse de remplacer les comptes et toute la
    restauration échoue (incident du 14/12/2026)."""
    users = db.metadata.tables["users"]
    comptes = select(users.c.id).where(users.c.ecole_id == ecole_id)
    rattachees = {t.name for t in tables_de_l_ecole()}
    for table in db.metadata.sorted_tables:
        if table.name in rattachees or table.name in ("users", _table_parents().name):
            continue
        for colonne in table.columns:
            if _cible(colonne) != "users":
                continue
            if not colonne.nullable:
                raise ErreurRestauration(
                    f"Restauration impossible : la table {table.name} cite des comptes de l'école sans pouvoir s'en détacher."
                )
            db.session.execute(
                table.update().where(colonne.in_(comptes)).values({colonne.name: None}),
                execution_options=TOUS,
            )


def _cible(colonne):
    """Table visée par une clé étrangère, ou None."""
    for cle in colonne.foreign_keys:
        return cle.column.table.name
    return None


def restaurer_ecole(ecole, donnees):
    """Remplace les données de l'école par celles de la sauvegarde.
    Retourne {table: nombre de lignes restaurées}. Lève ErreurRestauration
    (après annulation complète) si quoi que ce soit échoue."""
    from sqlalchemy.exc import IntegrityError

    tables_sauvegardees = donnees["tables"]
    correspondances = {}  # {table: {ancien id: nouvel id}}
    bilan = {}

    try:
        _vider_ecole(ecole.id)
        db.session.flush()

        for table in tables_de_l_ecole():
            nouvelles = correspondances.setdefault(table.name, {})
            restaurees = 0
            for ligne in tables_sauvegardees.get(table.name, []):
                valeurs, ignorer = {}, False
                for colonne in table.columns:
                    if colonne.name == "id" or colonne.name not in ligne:
                        continue
                    valeur = ligne[colonne.name]
                    cible = _cible(colonne)
                    if colonne.name == "ecole_id":
                        valeur = ecole.id
                    elif table.name == "users" and colonne.name == "role" and valeur in ROLES_INTERDITS:
                        valeur = "personnel"
                    elif table.name == "users" and colonne.name == "statut" and ligne.get("role") in ROLES_INTERDITS:
                        valeur = "verrouille"
                    elif cible and valeur is not None:
                        valeur = correspondances.get(cible, {}).get(valeur)
                        if valeur is None and not colonne.nullable:
                            ignorer = True  # référence à une donnée absente de la sauvegarde
                            break
                    else:
                        valeur = _depuis_json(valeur, colonne)
                    valeurs[colonne.name] = valeur
                if ignorer:
                    continue
                resultat = db.session.execute(table.insert().values(**valeurs), execution_options=TOUS)
                nouvelles[ligne["id"]] = resultat.inserted_primary_key[0]
                restaurees += 1
            bilan[table.name] = restaurees

        parents = _table_parents()
        liens = 0
        for lien in tables_sauvegardees.get(parents.name, []):
            eleve_id = correspondances.get("eleves", {}).get(lien.get("eleve_id"))
            parent_id = correspondances.get("users", {}).get(lien.get("parent_id"))
            if eleve_id and parent_id:
                db.session.execute(parents.insert().values(eleve_id=eleve_id, parent_id=parent_id), execution_options=TOUS)
                liens += 1
        bilan[parents.name] = liens

        for nom_table, (col_module, col_id, cibles) in REFERENCES_SOUPLES.items():
            table = db.metadata.tables[nom_table]
            for origine in tables_sauvegardees.get(nom_table, []):
                nouveau = correspondances.get(nom_table, {}).get(origine["id"])
                table_cible = cibles.get(origine.get(col_module))
                if nouveau is None or table_cible is None or origine.get(col_id) is None:
                    continue
                db.session.execute(
                    table.update().where(table.c.id == nouveau).values(
                        **{col_id: correspondances.get(table_cible, {}).get(origine[col_id])}
                    ),
                    execution_options=TOUS,
                )

        # Réglages de l'école et permissions propres à l'école.
        from app.models.ecole import Ecole
        from app.models.permission import Permission, MODULES_CLES
        from app.models.user import ROLES
        reglages = donnees.get("reglages_ecole") or {}
        from app.services.images_ecole import FORMATS_IMAGE
        from app.services.theme import FORMAT as FORMAT_COULEUR
        for champ in CHAMPS_ECOLE:
            if champ in reglages:
                valeur = _depuis_json(reglages[champ], Ecole.__table__.c[champ])
                # Une archive retouchée ne fait rien entrer d'actif dans les
                # pages (couleur glissée dans la feuille de style, faux type
                # d'image) : valeur invalide = réglage retiré.
                if champ.startswith("couleur_") and valeur and not FORMAT_COULEUR.match(str(valeur)):
                    valeur = None
                if champ.endswith("_mime") and valeur not in FORMATS_IMAGE:
                    valeur = None
                setattr(ecole, champ, valeur)
        if "permissions" in donnees:
            Permission.query.filter_by(ecole_id=ecole.id).delete()
            for p in donnees["permissions"]:
                if p.get("role") in ROLES and p.get("role") not in ROLES_INTERDITS and p.get("module") in MODULES_CLES:
                    db.session.add(Permission(ecole_id=ecole.id, role=p["role"], module=p["module"], autorise=bool(p.get("autorise"))))

        db.session.flush()
    except IntegrityError as erreur:
        db.session.rollback()
        detail = str(getattr(erreur, "orig", erreur)).splitlines()[0][:200]
        raise ErreurRestauration(
            "Restauration annulée, rien n'a été modifié : une donnée de la sauvegarde existe déjà "
            f"dans un autre établissement (email ou matricule). Détail : {detail}"
        )
    except ErreurRestauration:
        db.session.rollback()
        raise
    except Exception as erreur:  # archive abîmée, colonne inattendue...
        db.session.rollback()
        raise ErreurRestauration(f"Restauration annulée, rien n'a été modifié : sauvegarde invalide ({erreur}).")

    return bilan
