"""Courrier d'invitation d'accès, avec le QR code du lien d'activation (services/invitations_acces.py)."""
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table

from app.services.emailer import _date_fr
from app.services.pdf_base import page_margins, register_fonts, style


def _qr(url: str, taille: float = 42 * mm) -> Drawing:
    w = QrCodeWidget(url)
    x0, y0, x1, y1 = w.getBounds()
    d = Drawing(taille, taille, transform=[taille / (x1 - x0), 0, 0, taille / (y1 - y0), 0, 0])
    d.add(w)
    return d


def courrier_pdf(copro, user, salut: str, paragraphes: list[str], url: str, signature: str, jour) -> BytesIO:
    register_fonts()
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, title=f"Invitation Proprietas — {copro.nom}", **page_margins())
    adresse_copro = " ".join(x for x in (copro.adresse, copro.code_postal, copro.ville) if x)
    expediteur = [f"<b>Copropriété {escape(copro.nom)}</b>"] + ([escape(adresse_copro)] if adresse_copro else []) \
        + [f"Le syndic : {escape(signature)}"]
    destinataire = [f"<b>{escape(user.nom_complet or user.nom)}</b>"] + \
        [escape(l) for l in (user.adresse or "").split(",") if l.strip()]
    entete = Table([[Paragraph("<br/>".join(expediteur), style("normal")),
                     Paragraph("<br/>".join(destinataire), style("normal"))]],
                   colWidths=[90 * mm, 80 * mm])
    el = [entete, Spacer(1, 14), Paragraph(f"Le {_date_fr(jour)}", style("normal", spaceAfter=10)),
          Paragraph("<b>Objet : votre accès à la plateforme de la copropriété</b>", style("normal", spaceAfter=10)),
          Paragraph(escape(salut), style("normal", spaceAfter=6))]
    for p in paragraphes:
        if p == url:
            el.append(Table([[_qr(url), Paragraph(
                "Scannez ce code avec l'appareil photo de votre téléphone, ou tapez l'adresse :<br/><br/>"
                f"<font name='DejaVu-Bold'>{escape(url)}</font>", style("normal", fontSize=9, leading=13))]],
                colWidths=[48 * mm, 122 * mm]))
            el.append(Spacer(1, 6))
        else:
            el.append(Paragraph(escape(p), style("normal", fontSize=10, leading=14, spaceAfter=6)))
    el += [Spacer(1, 10), Paragraph(f"{escape(signature)}, syndic", style("normal"))]
    doc.build(el)
    buf.seek(0)
    return buf
