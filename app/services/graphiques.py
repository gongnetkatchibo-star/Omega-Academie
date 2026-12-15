"""Géométrie des graphiques du tableau de bord (statistiques).

Chaque type de variable a son graphique :
- variable qualitative (sexe, admis / non admis, encaissé / reste) :
  diagramme en secteurs, tant qu'il y a peu de modalités ;
- variable qualitative à nombreuses modalités ou ordonnée (classes,
  échéances) : diagramme en barres, les barres séparées ;
- variable quantitative continue (moyennes) : histogramme, les barres
  collées, classes de même amplitude.

Ce module ne calcule aucun chiffre de l'école : il reçoit des effectifs
ou des montants déjà calculés (services/statistiques.py) et rend les
positions à dessiner. Les gabarits tracent ensuite le SVG."""

import math

RAYON = 100


def _point(angle_degres, rayon):
    angle = math.radians(angle_degres)
    return round(rayon * math.cos(angle), 2), round(rayon * math.sin(angle), 2)


def secteurs(parts):
    """`parts` : liste de (libellé, valeur, ton). Rend une ligne par
    modalité, y compris celles à zéro (elles restent dans la légende) :
    libellé, valeur, pourcentage, ton, tracé du secteur (ou None) et
    position de l'étiquette (seulement si le secteur est assez large)."""
    total = sum(valeur for _, valeur, _ in parts if valeur and valeur > 0)
    lignes = []
    angle = -90.0  # on part du haut, dans le sens des aiguilles d'une montre
    for libelle, valeur, ton in parts:
        valeur = valeur if valeur and valeur > 0 else 0
        part = valeur / total if total else 0
        ligne = {"libelle": libelle, "valeur": valeur, "pourcent": round(part * 100, 1), "ton": ton,
                 "trace": None, "etiquette": None}
        if part > 0:
            fin = angle + part * 360
            if part > 0.9999:
                ligne["trace"] = (f"M0 -{RAYON} A{RAYON} {RAYON} 0 1 1 0 {RAYON} "
                                  f"A{RAYON} {RAYON} 0 1 1 0 -{RAYON} Z")
                ligne["etiquette"] = (0, 0)
            else:
                x0, y0 = _point(angle, RAYON)
                x1, y1 = _point(fin, RAYON)
                grand = 1 if part > 0.5 else 0
                ligne["trace"] = f"M0 0 L{x0} {y0} A{RAYON} {RAYON} 0 {grand} 1 {x1} {y1} Z"
                if part >= 0.07:
                    ligne["etiquette"] = _point((angle + fin) / 2, RAYON * 0.62)
            angle = fin
        lignes.append(ligne)
    return {"lignes": lignes, "total": total}


def _graduations(maximum, nombre=4):
    """Valeur haute « ronde » de l'axe et ses graduations (0 compris)."""
    if maximum <= 0:
        return 1, [0, 1]
    brut = maximum / nombre
    puissance = 10 ** math.floor(math.log10(brut)) if brut >= 1 else 1
    pas = next((m * puissance for m in (1, 2, 5, 10) if m * puissance >= brut), 10 * puissance)
    pas = max(1, int(pas)) if maximum >= nombre else 1
    haut = int(math.ceil(maximum / pas) * pas)
    return haut, list(range(0, haut + 1, pas))


LARGEUR, HAUTEUR = 420, 230
MARGE_GAUCHE, MARGE_DROITE, MARGE_HAUT, MARGE_BAS = 34, 10, 16, 30


def _repere(maximum):
    haut, graduations = _graduations(maximum)
    zone_l = LARGEUR - MARGE_GAUCHE - MARGE_DROITE
    zone_h = HAUTEUR - MARGE_HAUT - MARGE_BAS
    base = MARGE_HAUT + zone_h

    def hauteur(valeur):
        return round(valeur / haut * zone_h, 1)

    lignes = [{"valeur": g, "y": round(base - hauteur(g), 1)} for g in graduations]
    return zone_l, base, hauteur, lignes


def histogramme(valeurs, maximum, amplitude, seuil=None):
    """Histogramme d'une variable continue comprise entre 0 et `maximum`,
    en classes de même amplitude : [0 ; a[, [a ; 2a[ ... la dernière classe
    contient aussi la valeur maximale. Les barres se touchent."""
    nombre = int(round(maximum / amplitude))
    effectifs = [0] * nombre
    for valeur in valeurs:
        rang = min(max(int(valeur // amplitude), 0), nombre - 1)
        effectifs[rang] += 1
    zone_l, base, hauteur, lignes = _repere(max(effectifs) if effectifs else 0)
    pas_x = zone_l / nombre

    def nombre_court(n):
        return str(int(n)) if float(n).is_integer() else str(n).replace(".", ",")

    barres = []
    for rang, effectif in enumerate(effectifs):
        debut, fin = rang * amplitude, (rang + 1) * amplitude
        dernier = rang == nombre - 1
        barres.append({
            "x": round(MARGE_GAUCHE + rang * pas_x, 1), "largeur": round(pas_x, 1),
            "y": round(base - hauteur(effectif), 1), "hauteur": hauteur(effectif), "effectif": effectif,
            "intervalle": f"[{nombre_court(debut)} ; {nombre_court(fin)}{']' if dernier else '['}",
            "sous_le_seuil": seuil is not None and fin <= seuil,
        })
    marques = [{"x": round(MARGE_GAUCHE + rang * pas_x, 1), "valeur": nombre_court(rang * amplitude)}
               for rang in range(nombre + 1)]
    return {
        "barres": barres, "lignes": lignes, "marques": marques, "base": base, "total": len(valeurs),
        "largeur": LARGEUR, "hauteur": HAUTEUR, "gauche": MARGE_GAUCHE, "droite": LARGEUR - MARGE_DROITE,
        "seuil_x": round(MARGE_GAUCHE + seuil / amplitude * pas_x, 1) if seuil is not None else None,
        "seuil": nombre_court(seuil) if seuil is not None else None,
    }


def montant_court(valeur):
    """1 250 000 › « 1,25 M », 85 000 › « 85 k » : pour les étiquettes
    posées sur un graphique, où la place manque."""
    valeur = int(valeur or 0)
    if abs(valeur) >= 1_000_000:
        return f"{valeur / 1_000_000:.2f}".rstrip("0").rstrip(".").replace(".", ",") + " M"
    if abs(valeur) >= 1_000:
        return f"{valeur / 1_000:.1f}".rstrip("0").rstrip(".").replace(".", ",") + " k"
    return str(valeur)


def colonnes_groupees(groupes, series):
    """Diagramme en barres groupées : pour chaque modalité (`groupes` :
    liste de (libellé, [valeur par série])), une barre par série, toutes
    sur le même axe. `series` : liste de (libellé, ton)."""
    maximum = max((v for _, valeurs in groupes for v in valeurs), default=0)
    zone_l, base, hauteur, lignes = _repere(maximum)
    for ligne in lignes:
        ligne["libelle"] = montant_court(ligne["valeur"])
    pas_x = zone_l / max(len(groupes), 1)
    largeur_barre = min(46, (pas_x * 0.7 - 2 * (len(series) - 1)) / max(len(series), 1))
    blocs = []
    for rang, (libelle, valeurs) in enumerate(groupes):
        depart = MARGE_GAUCHE + rang * pas_x + (pas_x - len(series) * largeur_barre - 2 * (len(series) - 1)) / 2
        barres = []
        for indice, valeur in enumerate(valeurs):
            barres.append({
                "x": round(depart + indice * (largeur_barre + 2), 1), "largeur": round(largeur_barre, 1),
                "y": round(base - hauteur(valeur), 1), "hauteur": hauteur(valeur), "valeur": valeur,
                "court": montant_court(valeur), "serie": series[indice][0], "ton": series[indice][1],
            })
        blocs.append({"libelle": libelle, "centre": round(MARGE_GAUCHE + (rang + 0.5) * pas_x, 1), "barres": barres})
    return {
        "blocs": blocs, "lignes": lignes, "base": base, "series": [{"libelle": l, "ton": t} for l, t in series],
        "largeur": LARGEUR, "hauteur": HAUTEUR, "gauche": MARGE_GAUCHE, "droite": LARGEUR - MARGE_DROITE,
    }
