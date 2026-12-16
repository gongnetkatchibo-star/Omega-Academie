"""Contrôle au démarrage : ce qui doit rester identique d'une mise à jour à
l'autre (clé secrète des sessions, comptes en base).

Si la clé secrète change, toutes les sessions ouvertes sont fermées et les
cases « appareil de confiance » sont perdues : les personnes doivent se
reconnecter (et pensent devoir refaire leur mot de passe). Si le nombre de
comptes baisse, la base n'est plus la même qu'avant la mise à jour. Dans les
deux cas on l'écrit dans le journal du serveur, avec le jour et l'heure
(sudo journalctl -u toumai-edu-school | grep EMPREINTE). Rien n'est modifié."""

import hashlib
import json
import os


def controler_empreinte(app, db):
    from sqlalchemy import func, select
    from app.models.user import User

    if app.config.get("TESTING"):
        return
    chemin = os.path.join(app.instance_path, "empreinte_demarrage.json")
    try:
        cle = app.config.get("SECRET_KEY") or ""
        actuelle = {
            "cle": hashlib.sha256(cle.encode("utf-8")).hexdigest()[:12],
            "comptes": db.session.execute(
                select(func.count(User.id)).execution_options(tous_etablissements=True)
            ).scalar() or 0,
            "provisoires": db.session.execute(
                select(func.count(User.id)).where(User.mot_de_passe_provisoire.is_(True))
                .execution_options(tous_etablissements=True)
            ).scalar() or 0,
        }
        precedente = None
        try:
            with open(chemin, encoding="utf-8") as f:
                precedente = json.load(f)
        except (FileNotFoundError, ValueError):
            pass
        if precedente:
            if precedente.get("cle") != actuelle["cle"]:
                app.logger.warning(
                    "EMPREINTE : la clé secrète a changé depuis le dernier démarrage - les sessions "
                    "ouvertes sont fermées (les mots de passe, eux, ne sont pas touchés). "
                    "Vérifiez que SECRET_KEY du fichier .env n'a pas été remplacée."
                )
            if actuelle["comptes"] < precedente.get("comptes", 0):
                app.logger.warning(
                    "EMPREINTE : %s compte(s) avant, %s maintenant - la base n'est plus la même qu'avant la mise à jour.",
                    precedente.get("comptes"), actuelle["comptes"],
                )
            if actuelle["provisoires"] > precedente.get("provisoires", 0) + 5:
                app.logger.warning(
                    "EMPREINTE : %s comptes avec mot de passe provisoire (%s avant).",
                    actuelle["provisoires"], precedente.get("provisoires"),
                )
        with open(chemin, "w", encoding="utf-8") as f:
            json.dump(actuelle, f)
    except Exception:
        db.session.rollback()
        app.logger.exception("EMPREINTE : contrôle impossible (sans conséquence).")
