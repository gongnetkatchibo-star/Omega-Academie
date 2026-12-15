"""Lecture sur place d'un PDF verrouillé (déc. 2026).

Un PDF ouvert dans le lecteur du navigateur peut toujours être
enregistré ou imprimé. Pour une ressource « consultation sur place », le
serveur ne remet donc jamais le fichier : il envoie chaque page en image
JPEG, marquée au nom de l'école et à la date, que la page de lecture
affiche sans menu, sans sélection ni impression. Aucun nom de personne
n'apparaît dans le filigrane, ni celui du lecteur ni celui de qui a mis
le document en ligne (demande de la direction, déc. 2026)."""

import io

from app.services.temps import aujourd_hui

LARGEUR_PAGE = 1100
MAX_PAGES = 600


def est_image(contenu):
    try:
        from PIL import Image
        Image.open(io.BytesIO(contenu)).verify()
        return True
    except Exception:
        return False


def nombre_de_pages(contenu):
    """Nombre de pages du PDF (1 pour une image), ou None s'il est illisible."""
    if est_image(contenu):
        return 1
    try:
        import pypdfium2
        document = pypdfium2.PdfDocument(contenu)
        try:
            return min(len(document), MAX_PAGES)
        finally:
            document.close()
    except Exception:
        return None


def page_en_jpeg(contenu, numero, lecteur):
    """JPEG de la page `numero` (à partir de 1) portant le filigrane du
    lecteur, ou None."""
    try:
        import pypdfium2
        from PIL import Image, ImageDraw, ImageFont

        if est_image(contenu):
            # Image verrouillée : même traitement qu'une page de PDF.
            if numero != 1:
                return None
            image = Image.open(io.BytesIO(contenu)).convert("RGB")
            if image.width > LARGEUR_PAGE:
                image = image.resize((LARGEUR_PAGE, max(1, image.height * LARGEUR_PAGE // image.width)))
        else:
            document = pypdfium2.PdfDocument(contenu)
            try:
                if not 1 <= numero <= min(len(document), MAX_PAGES):
                    return None
                page = document[numero - 1]
                largeur = page.get_width() or LARGEUR_PAGE
                image = page.render(scale=min(3.0, max(0.5, LARGEUR_PAGE / largeur))).to_pil().convert("RGB")
            finally:
                document.close()

        texte = f"{lecteur} · Consultation sur place · {aujourd_hui().strftime('%d/%m/%Y')}"
        calque = Image.new("RGBA", image.size, (255, 255, 255, 0))
        dessin = ImageDraw.Draw(calque)
        try:
            police = ImageFont.load_default(size=max(18, image.width // 40))
        except TypeError:
            police = ImageFont.load_default()
        pas_x, pas_y = image.width // 2, image.height // 5
        for y in range(pas_y // 2, image.height, pas_y):
            for x in range(0, image.width, pas_x):
                dessin.text((x + (pas_x // 3 if (y // pas_y) % 2 else 0), y), texte, fill=(90, 90, 90, 46), font=police)
        image = Image.alpha_composite(image.convert("RGBA"), calque).convert("RGB")
        sortie = io.BytesIO()
        image.save(sortie, "JPEG", quality=82)
        return sortie.getvalue()
    except Exception:
        return None
