"""Modèle de bulletin choisi par l'école (déc. 2026).

« standard » : le bulletin de la plateforme (notes/bulletin_pdf.html).
« tchad » : le modèle officiel remis par le Complexe scolaire Oméga
Académie — en-tête de la République et de la tutelle, puis
  - au primaire : Disciplines / Note / Maîtrise / Appréciation ;
  - au collège : matières littéraires, scientifiques et diverses, avec
    moyenne des devoirs, composition, moyenne générale et points.

Aucun chiffre n'est recalculé ici : tout vient de services/bulletins.py.
Ce module ne fait que ranger les lignes et compléter l'identité."""

from collections import defaultdict

from app.services.moyennes import est_primaire

STANDARD, TCHAD = "standard", "tchad"
MODELES = {
    STANDARD: "Bulletin standard",
    TCHAD: "Modèle officiel (Tchad) : disciplines et maîtrise au primaire, groupes de matières au collège",
}

GROUPES = [("litteraire", "Matières littéraires"), ("scientifique", "Matières scientifiques"), ("divers", "Matières diverses")]
LIBELLES_GROUPES = dict(GROUPES)
# Rangement par défaut quand l'école n'a pas choisi (début du nom, sans
# majuscules ni accents). Le reste est littéraire.
_SCIENTIFIQUES = ("math", "physique", "chimie", "pc", "svt", "science", "geographie", "calcul", "technologie")
_DIVERSES = ("eps", "education physique", "sport", "art", "dessin", "informatique", "conduite", "musique", "travail manuel")

# Part minimale du barème pour chaque degré de maîtrise (primaire).
MAITRISES = [(0.7, "M"), (0.5, "EC")]

ENTETE_FR = [
    "RÉPUBLIQUE DU TCHAD",
    "MINISTÈRE DE L'ÉDUCATION NATIONALE, DU BILINGUISME ET DE LA PROMOTION CIVIQUE",
    "SECRÉTARIAT GÉNÉRAL",
]
DELEGATION_FR = "DÉLÉGATION PROVINCIALE DE L'ÉDUCATION NATIONALE, DU BILINGUISME ET DE LA PROMOTION CIVIQUE"
INSPECTION_FR = "INSPECTION DÉPARTEMENTALE DE L'ÉDUCATION NATIONALE, DU BILINGUISME ET DE LA PROMOTION CIVIQUE"
DEVISE_FR, DEVISE_AR = "Unité-Travail-Progrès", "وحدة - عمل - تقدم"
ENTETE_AR = [
    ["جمهورية تشاد"],
    ["وزارة التربية الوطنية والثنائية اللغوية وترقية", "المواطنة"],
    ["الأمانة العامة"],
]
DELEGATION_AR = ["المندوبية الإقليمية للتربية الوطنية والثنائية اللغوية", "وترقية المواطنة"]
INSPECTION_AR = ["المفتشية المقاطعية للتربية الوطنية والثنائية اللغوية", "وترقية المواطنة"]

TITRES_PERIODE = {
    "T1": "DU PREMIER TRIMESTRE", "T2": "DU DEUXIÈME TRIMESTRE", "T3": "DU TROISIÈME TRIMESTRE",
    "S1": "DU PREMIER SEMESTRE", "S2": "DU DEUXIÈME SEMESTRE",
    "Q1": "DE LA PREMIÈRE SÉQUENCE", "Q2": "DE LA DEUXIÈME SÉQUENCE", "Q3": "DE LA TROISIÈME SÉQUENCE",
    "Q4": "DE LA QUATRIÈME SÉQUENCE", "Q5": "DE LA CINQUIÈME SÉQUENCE", "Q6": "DE LA SIXIÈME SÉQUENCE",
}


def _case_a_cocher():
    """Petite case vide en image : le moteur PDF ne dessine pas de
    bordure autour d'une cellule de tableau imbriqué."""
    import base64
    from io import BytesIO
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (52, 32), "white")
    ImageDraw.Draw(image).rectangle([1, 1, 50, 30], outline="black", width=3)
    tampon = BytesIO()
    image.save(tampon, format="PNG")
    return "data:image/png;base64," + base64.b64encode(tampon.getvalue()).decode()


def modele_de_l_ecole():
    from app.models.parametre import ParametreEtablissement

    modele = ParametreEtablissement.get().modele_bulletin
    return modele if modele in MODELES else STANDARD


def maitrise(note, bareme):
    """M (maîtrisé), EC (en cours d'acquisition) ou AR (à renforcer)."""
    if note is None or not bareme:
        return ""
    part = note / bareme
    return next((code for seuil, code in MAITRISES if part >= seuil), "AR")


def groupe_par_defaut(matiere):
    from app.services.matricules import cle_alphabetique

    nom = cle_alphabetique(matiere)
    if nom.startswith(_SCIENTIFIQUES):
        return "scientifique"
    if nom.startswith(_DIVERSES):
        return "divers"
    return "litteraire"


def _matieres_de_l_ecole():
    """({nom: rang}, {nom: groupe choisi}) d'après la liste des matières."""
    from app.models.matiere import MatiereEcole

    matieres = MatiereEcole.query.order_by(MatiereEcole.ordre, MatiereEcole.nom).all()
    return {m.nom: rang for rang, m in enumerate(matieres)}, {m.nom: m.groupe for m in matieres if m.groupe}


def _statuts(eleves, classe):
    """{eleve_id: statut} : redoublant, ancien ou nouveau, d'après les
    années passées de chaque élève dans l'école (une seule requête)."""
    from app.models.historique import HistoriqueScolaire

    ids = [e.id for e in eleves]
    passes = defaultdict(list)
    if ids:
        lignes = HistoriqueScolaire.query.filter(
            HistoriqueScolaire.eleve_id.in_(ids), HistoriqueScolaire.annee_scolaire < classe.annee_scolaire,
        ).order_by(HistoriqueScolaire.annee_scolaire).all()
        for ligne in lignes:
            passes[ligne.eleve_id].append(ligne)
    statuts = {}
    for eleve in eleves:
        feminin = eleve.sexe == "F"
        if not passes[eleve.id]:
            statuts[eleve.id] = "Nouvelle" if feminin else "Nouveau"
        elif passes[eleve.id][-1].resultat == "redouble":
            statuts[eleve.id] = "Redoublante" if feminin else "Redoublant"
        else:
            statuts[eleve.id] = "Ancienne" if feminin else "Ancien"
    return statuts


def _retards(classe):
    """{eleve_id: nombre de retards} notés au registre de discipline pour la classe."""
    from app.models.discipline import Incident

    compte = defaultdict(int)
    for incident in Incident.query.filter_by(classe_id=classe.id, type="retard").all():
        compte[incident.eleve_id] += 1
    return compte


def _enseignant_de_la_classe(classe):
    """Au primaire, l'enseignant de la classe : celui qui y a le plus de matières."""
    from app.models.enseignant import Affectation

    compte = defaultdict(int)
    for affectation in Affectation.query.filter_by(classe_id=classe.id).all():
        compte[affectation.enseignant.nom_complet] += 1
    return max(sorted(compte), key=compte.get) if compte else ""


def _directeur_du_primaire(parametre):
    from app.models.user import User

    if parametre.directeur_primaire:
        return parametre.directeur_primaire
    directeur = User.query.filter_by(role="directeur_primaire", statut="actif").order_by(User.id).first()
    return directeur.nom_complet if directeur else ""


def _groupes(lignes, groupes_choisis):
    """Lignes du collège rangées par groupe, avec la moyenne de chaque
    groupe (pondérée par les coefficients, comme la moyenne générale)."""
    par_groupe = defaultdict(list)
    for ligne in lignes:
        par_groupe[groupes_choisis.get(ligne["matiere"]) or groupe_par_defaut(ligne["matiere"])].append(ligne)
    resultat = []
    for code, libelle in GROUPES:
        membres = par_groupe.get(code)
        if not membres:
            continue
        poids = sum(l["coefficient"] for l in membres)
        resultat.append({
            "libelle": libelle, "lignes": membres,
            "moyenne": round(sum(l["points"] for l in membres) / poids, 2) if poids else None,
        })
    return resultat


def contexte(classe, calcul, pages):
    """Variables du gabarit notes/bulletin_tchad_pdf.html."""
    from app.models.parametre import ParametreEtablissement
    from app.services.bulletins import bulletins_de_la_classe
    from app.services.periodes import ANNUEL, periodes
    from app.services.tenant import ecole_courante

    parametre = ParametreEtablissement.get()
    ecole = ecole_courante()
    primaire = est_primaire(classe)
    rangs, groupes_choisis = _matieres_de_l_ecole()
    eleves = [eleve for eleve, _ in pages]

    # Moyenne et rang annuels : seulement sur le bulletin de la dernière période.
    annuel = None
    if primaire and calcul["periode"] == periodes()[-1]:
        annuel = bulletins_de_la_classe(classe, ANNUEL, calcul["annee"])

    details = {}
    for eleve, bulletin in pages:
        lignes = sorted(bulletin["lignes"], key=lambda l: (rangs.get(l["matiere"], len(rangs)), l["matiere"]))
        fin_d_annee = annuel["bulletins"].get(eleve.id) if annuel else None
        details[eleve.id] = {
            "lignes": [dict(l, maitrise=maitrise(l["moyenne"], calcul["bareme"])) for l in lignes],
            "groupes": [] if primaire else _groupes(lignes, groupes_choisis),
            "total_notes": round(sum(l["moyenne"] for l in lignes), 2),
            "annuel": fin_d_annee,
        }

    # L'en-tête du modèle est toujours bilingue (français à gauche, arabe à droite).
    tutelle_fr = list(ENTETE_FR)
    tutelle_ar = [list(bloc) for bloc in ENTETE_AR]
    if parametre.delegation_provinciale:
        tutelle_fr.append(f"{DELEGATION_FR} {parametre.delegation_provinciale.upper()}")
        tutelle_ar.append(DELEGATION_AR[:-1] + [f"{DELEGATION_AR[-1]} {parametre.delegation_arabe or ''}".strip()])
    if parametre.inspection_departementale:
        tutelle_fr.append(f"{INSPECTION_FR} {parametre.inspection_departementale.upper()}")
        tutelle_ar.append(INSPECTION_AR[:-1] + [f"{INSPECTION_AR[-1]} {parametre.inspection_arabe or ''}".strip()])

    lieu = " – ".join(v for v in ((ecole.ville if ecole else None), (ecole.pays if ecole else None)) if v)
    return {
        "primaire": primaire, "details": details, "case_uri": "" if primaire else _case_a_cocher(),
        "tutelle_fr": tutelle_fr, "tutelle_ar": tutelle_ar,
        "devise_fr": DEVISE_FR, "devise_ar": DEVISE_AR,
        "slogan": (ecole.slogan if ecole else None) or "", "lieu": lieu,
        "email_ecole": parametre.email_documents or "",
        "titre_periode": TITRES_PERIODE.get(calcul["periode"], f"— {calcul['libelle_periode'].upper()}"),
        "cycle": classe.cycle.upper(),
        "statuts": _statuts(eleves, classe), "retards": {} if primaire else _retards(classe),
        "enseignant": _enseignant_de_la_classe(classe) if primaire else "",
        "directeur_primaire": _directeur_du_primaire(parametre) if primaire else "",
    }
