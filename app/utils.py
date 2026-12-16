import re
from functools import wraps

from flask import abort
from flask_login import current_user


def roles_required(*roles, module=None):
    """Restreint une vue aux utilisateurs dont le rôle figure dans
    `roles` - sauf si `module` est précisé et qu'une permission
    explicite existe pour ce couple (rôle, module) depuis la matrice de
    permissions de l'espace développeur ; dans ce cas, elle prend le
    dessus sur `roles` (sept. 2026).

    Le rôle « developpeur » a toujours accès complet à toute vue protégée
    par ce décorateur, quels que soient les rôles listés - c'est la seule
    exception volontaire (décision du fondateur)."""

    def decorateur(f):
        @wraps(f)
        def enveloppe(*args, **kwargs):
            if not current_user.is_authenticated:
                abort(403)
            if module:
                from app.services.permissions import role_a_acces
                autorise = role_a_acces(current_user.role, module, roles)
            else:
                autorise = current_user.role == "developpeur" or current_user.role in roles
            if not autorise:
                abort(403)
            return f(*args, **kwargs)

        return enveloppe

    return decorateur


def module_ouvert(module, roles_par_defaut):
    """À poser sous roles_required pour une action réservée à quelques
    rôles (ex. la direction) : refuse aussi l'accès si le module a été
    fermé à ce rôle dans la matrice des permissions."""

    def decorateur(f):
        @wraps(f)
        def enveloppe(*args, **kwargs):
            from app.services.permissions import role_a_acces
            if not role_a_acces(current_user.role, module, roles_par_defaut):
                abort(403)
            return f(*args, **kwargs)

        return enveloppe

    return decorateur


def logo_officiel_data_uri():
    """Logo de l'école courante en data-URI (xhtml2pdf gère mal les
    chemins de fichiers). None si l'école n'a pas de logo."""
    from app.services.tenant import ecole_courante
    from app.services.images_ecole import data_uri

    ecole = ecole_courante()
    return data_uri(ecole.logo, ecole.logo_mime) if ecole else None


def filigrane_data_uri():
    """Filigrane de l'école courante en data-URI, ou None."""
    from app.services.tenant import ecole_courante
    from app.services.images_ecole import data_uri

    ecole = ecole_courante()
    return data_uri(ecole.filigrane, ecole.filigrane_mime) if ecole else None


def _ratio_image_filigrane():
    from io import BytesIO
    from PIL import Image
    from app.services.tenant import ecole_courante

    try:
        largeur, hauteur = Image.open(BytesIO(ecole_courante().filigrane)).size
        return largeur / hauteur
    except Exception:
        return 453.0 / 371.0


def html_vers_pdf(html):
    """Convertit un fragment HTML (déjà rendu par un template) en PDF,
    avec le filigrane officiel placé exactement comme sur le document de
    référence de l'école : sur une page A4 (595 x 842 pt), l'image occupe
    x 71 › 524 pt et y 260 › 631 pt depuis le haut (453 x 371 pt).
    Pour un autre format de page, la même proportion est conservée."""
    import re
    from io import BytesIO
    from xhtml2pdf import pisa

    # Marques d'isolement de l'interface arabe (voir le filtre fcfa) : inutiles
    # dans un PDF, où la police pourrait les dessiner comme des carrés.
    html = html.replace("\u2066", "").replace("\u2069", "")

    # Le moteur PDF écrase toute colonne dont une cellule est vide (la
    # colonne « Date de naissance » d'une liste devenait illisible quand un
    # dossier n'avait pas cette date). Une cellule vide reçoit donc un
    # espace insécable : règle valable pour tous les tableaux imprimés.
    html = re.sub(r"(<t[dh]\b[^>]*>)\s*(</t[dh]>)", r"\1&nbsp;\2", html)

    if 'class="ar' in html:
        # Document bilingue : polices arabes (voir services/langues.py).
        from app.services.langues import css_polices_arabes
        polices = css_polices_arabes()
        html = re.sub(r"(<head[^>]*>)", lambda m: m.group(1) + "<style>" + polices + "</style>", html, count=1)

    uri_filigrane = filigrane_data_uri()
    if not uri_filigrane:
        tampon = BytesIO()
        pisa.CreatePDF(src=html, dest=tampon, encoding="utf-8")
        tampon.seek(0)
        return tampon.read()

    largeur_page, hauteur_page = 595.0, 842.0
    taille = re.search(r"@page\s*\{[^}]*?size:\s*([\d.]+)pt\s+([\d.]+)pt", html)
    if taille:
        largeur_page, hauteur_page = float(taille.group(1)), float(taille.group(2))

    # Cadre du document de référence (453 x 371 pt), dans lequel l'image
    # de l'école est centrée en gardant ses propres proportions.
    echelle = min(largeur_page / 595.0, hauteur_page / 842.0)
    cadre_l, cadre_h = 453.0 * echelle, 371.0 * echelle
    cadre_haut = 260.0 / 842.0 * hauteur_page
    ratio = _ratio_image_filigrane()
    largeur_img, hauteur_img = cadre_l, cadre_l / ratio
    if hauteur_img > cadre_h:
        largeur_img, hauteur_img = cadre_h * ratio, cadre_h
    x = (largeur_page - largeur_img) / 2
    haut_depuis_le_haut = cadre_haut + (cadre_h - hauteur_img) / 2
    y_depuis_le_bas = hauteur_page - haut_depuis_le_haut - hauteur_img

    proprietes = (
        f'background-image: url("{uri_filigrane}"); '
        f"background-object-position: {x:.0f}pt {y_depuis_le_bas:.0f}pt; "
        f"background-width: {largeur_img:.0f}pt; background-height: {hauteur_img:.0f}pt;"
    )

    # xhtml2pdf ne fusionne pas deux règles @page : on complète celle du
    # modèle s'il en a une, sinon on en crée une.
    page_existante = re.search(r"@page\s*\{", html)
    if page_existante:
        html = html[:page_existante.end()] + proprietes + html[page_existante.end():]
    else:
        html = re.sub(r"(<head[^>]*>)", r"\1<style>@page {" + proprietes + "}</style>", html, count=1)

    tampon = BytesIO()
    pisa.CreatePDF(src=html, dest=tampon, encoding="utf-8")
    tampon.seek(0)
    return tampon.read()


def _disposition(mode, nom_fichier):
    import unicodedata
    from urllib.parse import quote

    nom = str(nom_fichier).replace("\r", "").replace("\n", "")
    simple = unicodedata.normalize("NFKD", nom).encode("ascii", "ignore").decode("ascii")
    simple = re.sub(r"[^A-Za-z0-9._-]+", "_", simple).strip("_") or "document"
    return f"{mode}; filename=\"{simple}\"; filename*=UTF-8''{quote(nom, safe='')}"


def piece_jointe(nom_fichier):
    """En-tête Content-Disposition d'un fichier à télécharger. Le nom peut
    venir d'une saisie (classe « 6e A », référence, nom en arabe) : une
    version ASCII sans espace pour les vieux navigateurs, et le nom exact
    encodé (RFC 6266). Un caractère hors latin-1 dans l'en-tête faisait
    échouer le téléchargement (erreur 500), audit oct. 2026."""
    return _disposition("attachment", nom_fichier)


def en_ligne(nom_fichier):
    """En-tête Content-Disposition d'un document à lire dans le navigateur
    (PDF produit par l'application : bulletin, reçu, certificat...). Le nom
    sert si la personne choisit ensuite de l'enregistrer (déc. 2026)."""
    return _disposition("inline", nom_fichier)


DEBUTS_FORMULE = ("=", "+", "-", "@", "\t", "\r")


def _cellule_csv(valeur):
    """Un texte saisi qui commence comme une formule (« =... ») resterait
    une formule à l'ouverture dans Excel : on le neutralise."""
    # Un simple tiret (« pas d'information ») est une cellule vide : il ne
    # doit pas devenir « '- » à l'ouverture.
    if valeur is None or (isinstance(valeur, str) and valeur.strip() in ("-", "–", "—")):
        return ""
    if isinstance(valeur, str) and valeur.startswith(DEBUTS_FORMULE):
        return "'" + valeur
    return valeur


def export_csv(entetes, lignes, nom_fichier):
    """Génère une réponse Flask téléchargeable au format CSV.
    `lignes` est une liste de tuples/listes, dans le même ordre que
    `entetes`."""
    import csv
    from io import StringIO
    from flask import Response

    tampon = StringIO()
    writer = csv.writer(tampon, delimiter=";")
    writer.writerow(entetes)
    writer.writerows([[_cellule_csv(v) for v in ligne] for ligne in lignes])
    return Response(
        tampon.getvalue().encode("utf-8-sig"),  # BOM pour un bon affichage des accents dans Excel
        mimetype="text/csv",
        headers={"Content-Disposition": piece_jointe(f"{nom_fichier}.csv")},
    )


def export_xlsx(entetes, lignes, nom_fichier, titre_feuille="Export"):
    """Génère une réponse Flask téléchargeable au format Excel (.xlsx)."""
    from io import BytesIO
    from flask import Response
    import openpyxl
    from openpyxl.styles import Font, PatternFill

    from openpyxl.styles import Alignment, Border, Side
    from openpyxl.utils import get_column_letter

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = titre_feuille[:31]  # limite Excel pour le nom d'un onglet

    trait = Side(style="thin", color="C9D3E0")
    cadre = Border(left=trait, right=trait, top=trait, bottom=trait)
    ws.append([str(e) for e in entetes])
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill(start_color="00387B", end_color="00387B", fill_type="solid")
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = cadre
    ws.row_dimensions[1].height = 26
    for ligne in lignes:
        ws.append([_cellule_csv(v) if isinstance(v, str) and v.strip() in ("-", "–", "—") else (v if v is not None else "") for v in ligne])
        rang = ws.max_row
        for cellule in ws[rang]:
            # Un texte qui commence par « = » est enregistré comme texte,
            # jamais comme formule.
            if isinstance(cellule.value, str) and cellule.value.startswith(DEBUTS_FORMULE):
                cellule.data_type = "s"
            cellule.border = cadre
            cellule.alignment = Alignment(
                vertical="center", horizontal="right" if isinstance(cellule.value, (int, float)) else "left",
            )
            if rang % 2 == 1:
                cellule.fill = PatternFill(start_color="F4F7FB", end_color="F4F7FB", fill_type="solid")
    for col in ws.columns:
        longueur = max((len(str(c.value)) for c in col if c.value is not None), default=10)
        ws.column_dimensions[col[0].column_letter].width = max(8, min(longueur + 3, 45))
    # Lecture et impression : en-tête figé et répété, filtres, largeur de page.
    ws.freeze_panes = "A2"
    if ws.max_row > 1:
        ws.auto_filter.ref = f"A1:{get_column_letter(ws.max_column)}{ws.max_row}"
    ws.print_title_rows = "1:1"
    ws.page_setup.orientation = "landscape" if ws.max_column > 6 else "portrait"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr = openpyxl.worksheet.properties.PageSetupProperties(fitToPage=True)

    tampon = BytesIO()
    wb.save(tampon)
    tampon.seek(0)
    return Response(
        tampon.read(),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": piece_jointe(f"{nom_fichier}.xlsx")},
    )


def export_pdf_liste(titre, sous_titre, entetes, lignes, nom_fichier):
    """Génère un PDF imprimable listant des lignes sous forme de tableau
    simple - utilisé pour les exports de listes (enseignants, élèves...).
    Porte l'en-tête officiel de l'école courante, comme tout document imprimé
    de l'établissement (sept. 2026)."""
    from flask import make_response, render_template
    from app.services.documents_officiels import contexte_entete_officiel
    from app.services.tenant import nom_ecole_courante

    # Largeur de chaque colonne selon son contenu (et non la même partout) :
    # un nom long a plus de place qu'un sexe ou un numéro. Paysage au-delà
    # de six colonnes.
    entetes = [str(e) for e in entetes]
    lignes = [["" if (isinstance(v, str) and v.strip() in ("-", "–", "—")) else v for v in l] for l in lignes]
    poids = []
    centrees = []
    for i, e in enumerate(entetes):
        valeurs = [str(l[i]) if i < len(l) and l[i] is not None else "" for l in lignes]
        longueur = max([len(v) for v in valeurs] + [0])
        poids.append(min(max(longueur, int(len(e) * 1.1), 6), 34))
        # Colonnes courtes ou de chiffres : centrées.
        centrees.append(longueur <= 12)
    paysage = len(entetes) > 6
    page = "841.89pt 595.28pt" if paysage else "595.28pt 841.89pt"
    largeur_totale = 25.9 if paysage else 17.2
    rang = 1.1
    reste = largeur_totale - rang
    somme = float(sum(poids)) or 1.0
    largeurs = [rang] + [round(reste * p / somme, 2) for p in poids]
    html = render_template(
        "exports/liste_pdf.html", titre=titre, sous_titre=sous_titre,
        entetes=entetes, lignes=lignes, etablissement=nom_ecole_courante(),
        page=page, largeurs=largeurs, largeur_totale=largeur_totale, centrees=centrees,
        **contexte_entete_officiel(),
    )
    reponse = make_response(html_vers_pdf(html))
    reponse.headers["Content-Type"] = "application/pdf"
    reponse.headers["Content-Disposition"] = en_ligne(f"{nom_fichier}.pdf")
    return reponse


# Extensions autorisées pour les fichiers envoyés par les utilisateurs -
# jamais d'exécutable ni de script, quel que soit le module (sept. 2026).
EXTENSIONS_DOCUMENTS = {"pdf", "doc", "docx", "ppt", "pptx", "xls", "xlsx", "txt", "csv"}
EXTENSIONS_IMAGES = {"jpg", "jpeg", "png", "gif", "webp"}
EXTENSIONS_VIDEOS = {"mp4", "webm", "mov"}
EXTENSIONS_BIBLIOTHEQUE = EXTENSIONS_DOCUMENTS | EXTENSIONS_IMAGES | EXTENSIONS_VIDEOS
EXTENSIONS_PIECE_JOINTE = EXTENSIONS_DOCUMENTS | EXTENSIONS_IMAGES


# Type de contenu déduit de l'extension (jamais celui annoncé par le
# navigateur de l'utilisateur, qui pourrait faire passer une page HTML
# pour une image et l'exécuter sur le site).
TYPES_MIME = {
    "pdf": "application/pdf", "doc": "application/msword",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "ppt": "application/vnd.ms-powerpoint",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "xls": "application/vnd.ms-excel",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "txt": "text/plain; charset=utf-8", "csv": "text/csv; charset=utf-8",
    "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "gif": "image/gif", "webp": "image/webp",
    "mp4": "video/mp4", "webm": "video/webm", "mov": "video/quicktime",
}


def type_mime_sur(nom_fichier):
    extension = nom_fichier.rsplit(".", 1)[-1].lower() if "." in (nom_fichier or "") else ""
    return TYPES_MIME.get(extension, "application/octet-stream")


# Ce qu'un navigateur sait afficher lui-même, sans rien exécuter : PDF,
# images, texte brut, vidéo. Tout le reste (Word, Excel...) est téléchargé.
# Jamais de HTML ni de SVG ici : ils s'exécuteraient dans le site.
EXTENSIONS_LISIBLES_EN_LIGNE = {"pdf", "txt", "mp4", "webm"} | EXTENSIONS_IMAGES

# Politique d'un fichier ouvert dans le navigateur : aucun script, aucune
# requête vers l'extérieur. Pas de « sandbox » : il empêche le lecteur PDF
# du navigateur de s'ouvrir (page blanche, déc. 2026).
CSP_FICHIER_EN_LIGNE = "default-src 'none'; img-src 'self' data: blob:; media-src 'self' blob:; style-src 'unsafe-inline'; frame-ancestors 'none'"


def _extension(nom_fichier):
    return nom_fichier.rsplit(".", 1)[-1].lower() if "." in (nom_fichier or "") else ""


def lisible_en_ligne(nom_fichier):
    return _extension(nom_fichier) in EXTENSIONS_LISIBLES_EN_LIGNE


def est_image(nom_fichier):
    return _extension(nom_fichier) in EXTENSIONS_IMAGES


def envoyer_fichier(contenu, nom_fichier, telecharger=False):
    """Réponse pour un fichier déposé par un utilisateur. Un PDF, une image,
    un texte ou une vidéo s'ouvre dans le navigateur ; les autres types, ou
    toute demande explicite (`telecharger`), partent en téléchargement.
    Le type de contenu vient toujours de l'extension (type_mime_sur)."""
    from io import BytesIO
    from flask import send_file

    ouvrir = lisible_en_ligne(nom_fichier) and not telecharger
    reponse = send_file(BytesIO(contenu), mimetype=type_mime_sur(nom_fichier), as_attachment=not ouvrir,
                        download_name=nom_fichier)
    reponse.headers["Content-Disposition"] = (en_ligne if ouvrir else piece_jointe)(nom_fichier)
    if ouvrir:
        reponse.headers["Content-Security-Policy"] = CSP_FICHIER_EN_LIGNE
    return reponse


def nom_fichier_sur(nom_fichier):
    """Nom sans danger pour le stockage, en gardant l'extension même quand
    le nom d'origine n'a aucun caractère latin (« دروس.pdf »)."""
    from werkzeug.utils import secure_filename

    if "." in nom_fichier:
        base, extension = nom_fichier.rsplit(".", 1)
        extension = secure_filename(extension.lower())
    else:
        base, extension = nom_fichier, ""
    base = secure_filename(base) or "fichier"
    return f"{base}.{extension}" if extension else base


def extension_autorisee(nom_fichier, extensions_autorisees):
    if "." not in nom_fichier:
        return False
    extension = nom_fichier.rsplit(".", 1)[1].lower()
    return extension in extensions_autorisees


def normaliser_numero_tchad(saisie):
    """Valide et normalise un numéro mobile tchadien.

    Accepte avec ou sans indicatif (+235, 00235, ou rien), espaces
    ignorés. Un mobile tchadien a 8 chiffres et commence par 6 ou 9
    (les numéros en 22 sont des lignes fixes, exclues ici puisqu'on veut
    pouvoir joindre la personne sur mobile). Retourne le numéro au
    format +235XXXXXXXX, ou None si invalide.

    Remarque : depuis la portabilité des numéros (2020), le premier
    chiffre ne garantit plus l'opérateur d'origine à 100% - c'est pour
    ça que l'opérateur est choisi par la personne elle-même dans le
    formulaire, plutôt que deviné automatiquement à partir du numéro."""
    import re

    chiffres = re.sub(r"[^0-9]", "", saisie)

    if chiffres.startswith("00235"):
        chiffres = chiffres[5:]
    elif chiffres.startswith("235"):
        chiffres = chiffres[3:]

    if len(chiffres) != 8 or chiffres[0] not in "69":
        return None

    return f"+235{chiffres}"


def montant_entier(valeur):
    """Montant saisi › entier strictement positif, ou None. Le franc CFA
    n'a pas de centimes : on refuse les décimales plutôt que d'arrondir
    en silence."""
    try:
        nombre = float(str(valeur).replace(" ", "").replace(",", "."))
    except (TypeError, ValueError):
        return None
    import math
    if not math.isfinite(nombre) or nombre <= 0 or nombre != int(nombre) or nombre > 1_000_000_000:
        return None
    return int(nombre)


def montant_positif_ou_nul(valeur):
    """Comme montant_entier, mais 0 (ou un champ vide) est accepté et vaut 0."""
    texte = str(valeur if valeur is not None else "").replace(" ", "").replace(",", ".")
    if texte in ("", "0", "0.0", "0.00"):
        return 0
    return montant_entier(texte)


_MOTS_DE_PASSE_COURANTS = {
    "12345678", "123456789", "1234567890", "00000000", "11111111", "87654321", "password", "password1",
    "passw0rd", "motdepasse", "azertyui", "azerty123", "azertyuiop", "qwertyui", "qwerty123", "iloveyou",
    "abcd1234", "admin123", "administrateur", "bienvenue", "toumai123", "ecole123", "chad2026", "tchad2026",
}


def mot_de_passe_courant(mot_de_passe):
    """True si le mot de passe figure parmi les plus courants (insensible à la casse)."""
    return (mot_de_passe or "").strip().lower() in _MOTS_DE_PASSE_COURANTS
