"""Pages de couverture de la bibliothèque (déc. 2026).

Chaque ressource numérique et chaque livre papier s'affiche avec sa
couverture, comme sur une étagère :

- une image choisie par la personne qui ajoute le document ;
- sinon la première page du PDF, ou l'image elle-même si le document en
  est une ;
- sinon une couverture dessinée par la page (titre sur fond de couleur).

La couverture est une petite image JPEG rangée en base à côté du
fichier : la liste ne charge jamais le document entier."""

import io
import threading

from app.services.images_ecole import FORMATS_IMAGE

LARGEUR_COUVERTURE = 360
HAUTEUR_COUVERTURE = 480
TAILLE_MAX_IMAGE = 8 * 1024 * 1024
# Valeur de `couverture_mime` quand on a déjà essayé sans succès : on ne
# recharge pas le document à chaque affichage de la liste.
AUCUNE = "aucune"
EXTENSIONS_IMAGE = ("jpg", "jpeg", "png", "webp", "gif")

# Une seule couverture fabriquée à la fois : ouvrir un PDF de 20 Mo dans
# plusieurs requêtes en même temps épuiserait la mémoire du serveur.
_verrou = threading.Lock()


def _extension(nom_fichier):
    return nom_fichier.rsplit(".", 1)[1].lower() if nom_fichier and "." in nom_fichier else ""


def couverture_possible(nom_fichier):
    """Peut-on tirer une couverture de ce fichier (PDF ou image) ?"""
    return _extension(nom_fichier) in EXTENSIONS_IMAGE + ("pdf",)


def _en_jpeg(image):
    from PIL import ImageOps

    image = ImageOps.exif_transpose(image)
    if image.mode in ("RGBA", "LA", "P"):
        # Fond blanc sous les zones transparentes (sinon elles sortent noires).
        from PIL import Image
        image = image.convert("RGBA")
        fond = Image.new("RGB", image.size, "#ffffff")
        fond.paste(image, mask=image.split()[-1])
        image = fond
    image = image.convert("RGB")
    image.thumbnail((LARGEUR_COUVERTURE, HAUTEUR_COUVERTURE))
    sortie = io.BytesIO()
    image.save(sortie, "JPEG", quality=82)
    return sortie.getvalue()


def depuis_image(contenu):
    """JPEG réduit, ou None si le contenu n'est pas une image lisible."""
    if not contenu or len(contenu) > TAILLE_MAX_IMAGE:
        return None
    try:
        from PIL import Image
        return _en_jpeg(Image.open(io.BytesIO(contenu)))
    except Exception:
        return None


def depuis_pdf(contenu):
    """Première page du PDF en JPEG, ou None (PDF illisible, protégé, ou
    outil de rendu absent du serveur)."""
    try:
        import pypdfium2
    except ImportError:
        return None
    try:
        document = pypdfium2.PdfDocument(contenu)
        try:
            page = document[0]
            largeur = page.get_width() or LARGEUR_COUVERTURE
            echelle = min(2.0, max(0.1, LARGEUR_COUVERTURE / largeur))
            return _en_jpeg(page.render(scale=echelle).to_pil())
        finally:
            document.close()
    except Exception:
        return None


def depuis_fichier(contenu, nom_fichier):
    """Couverture tirée du document lui-même, ou None."""
    extension = _extension(nom_fichier)
    with _verrou:
        if extension == "pdf":
            return depuis_pdf(contenu)
        if extension in EXTENSIONS_IMAGE:
            return depuis_image(contenu)
    return None


def image_televersee(fichier):
    """Image de couverture choisie dans un formulaire.
    Renvoie (jpeg, None), (None, message d'erreur) ou (None, None) si
    aucun fichier n'a été choisi."""
    if not fichier or not fichier.filename:
        return None, None
    if fichier.mimetype not in FORMATS_IMAGE:
        return None, "Couverture refusée : formats acceptés PNG, JPEG ou WEBP."
    contenu = fichier.read()
    if len(contenu) > TAILLE_MAX_IMAGE:
        return None, "Couverture refusée : 8 Mo maximum."
    jpeg = depuis_image(contenu)
    if jpeg is None:
        return None, "Couverture refusée : le fichier n'est pas une image valide."
    return jpeg, None


def reponse_image(contenu):
    """Réponse HTTP d'une couverture : gardée quelques minutes par le
    navigateur de la personne, jamais par un intermédiaire."""
    from flask import Response

    reponse = Response(contenu, mimetype="image/jpeg")
    reponse.headers["Cache-Control"] = "private, max-age=600"
    return reponse
