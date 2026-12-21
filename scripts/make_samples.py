"""Génère des documents de test réalistes dans ./samples

Usage :  python scripts/make_samples.py --company "Delta Services"
(--company = le nom de TON entreprise tel qu'enregistré à l'inscription)
"""
import argparse
import csv
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from openpyxl import Workbook

try:
    import pymupdf as fitz
except ImportError:
    import fitz

OUT = Path(__file__).resolve().parent.parent / "samples"


def fmt(value: float) -> str:
    return f"{value:,.3f}".replace(",", " ").replace(".", ",")


class Sheet:
    def __init__(self):
        self.doc = fitz.open()
        self.page = self.doc.new_page()
        self.y = 60

    def line(self, *cells, size=11, gap=20, bold=False):
        for x, text in cells:
            self.page.insert_text((x, self.y), text, fontsize=size,
                                  fontname="hebo" if bold else "helv")
        self.y += gap

    def skip(self, n=12):
        self.y += n

    def save(self, path):
        self.doc.save(str(path))
        self.doc.close()


def invoice(path, issuer, issuer_mf, customer, customer_mf, number, date_, due, ht, stamp=1.0):
    tva = round(ht * 0.19, 3)
    ttc = ht + tva + stamp
    s = Sheet()
    s.line((50, issuer), size=15, gap=22, bold=True)
    s.line((50, f"MF : {issuer_mf}"))
    s.line((50, "Adresse : Rue de la Liberte, Tunis"))
    s.skip(15)
    s.line((50, f"FACTURE N° {number}"), size=16, gap=26, bold=True)
    s.line((50, f"Date de facture : {date_}"))
    if due:
        s.line((50, f"Date d'échéance : {due}"))
    else:
        s.line((50, "Conditions : paiement à 30 jours"))
    s.skip()
    s.line((50, f"Client : {customer}"))
    s.line((50, f"MF : {customer_mf}"))
    s.skip(20)
    s.line((50, "Ordinateur portable"), (300, "2"), (380, fmt(ht * 0.75 / 2)), (470, fmt(ht * 0.75)))
    s.line((50, "Imprimante laser"), (300, "1"), (380, fmt(ht * 0.25)), (470, fmt(ht * 0.25)))
    s.skip(20)
    s.line((330, "Total HT"), (470, f"{fmt(ht)} DT"))
    s.line((330, "TVA 19%"), (470, f"{fmt(tva)} DT"))
    s.line((330, "Timbre fiscal"), (470, f"{fmt(stamp)} DT"))
    s.line((330, "Total TTC"), (470, f"{fmt(ttc)} DT"), bold=True)
    s.save(path)


def degrade_to_scan(pdf_path, png_path, scan_pdf_path):
    """Simule un scan : rotation, bruit, flou, compression JPEG."""
    with fitz.open(str(pdf_path)) as doc:
        pix = doc[0].get_pixmap(dpi=150, alpha=False)
    img = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, pix.n)
    img = cv2.cvtColor(img, cv2.COLOR_RGB2BGR)
    h, w = img.shape[:2]
    matrix = cv2.getRotationMatrix2D((w / 2, h / 2), 2.5, 1.0)
    img = cv2.warpAffine(img, matrix, (w, h), borderValue=(235, 235, 235))
    noise = np.random.default_rng(42).normal(0, 12, img.shape)
    img = np.clip(img.astype(np.float32) + noise, 0, 255).astype(np.uint8)
    img = cv2.GaussianBlur(img, (3, 3), 0)
    cv2.imwrite(str(png_path), img)

    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 70])
    doc = fitz.open()
    page = doc.new_page(width=pix.width * 72 / 150, height=pix.height * 72 / 150)
    page.insert_image(page.rect, stream=buf.tobytes())
    doc.save(str(scan_pdf_path))
    doc.close()


def payment_receipt(path):
    s = Sheet()
    s.line((50, "REÇU DE PAIEMENT"), size=16, gap=28, bold=True)
    s.line((50, "Reçu N° R-2026-044"))
    s.line((50, "Date de paiement : 20/12/2026"))
    s.line((50, "Reçu de : Societe Zeta"))
    s.line((50, "Reçu la somme de dix mille dinars"))
    s.line((50, "Facture N° F-2026-010"))
    s.line((50, "Mode de paiement : Virement"))
    s.line((50, "Montant payé : 10 000,000 DT"), bold=True)
    s.save(path)


def expense_ticket(path):
    s = Sheet()
    s.line((50, "STEG"), size=15, gap=24, bold=True)
    s.line((50, "Ticket de caisse"))
    s.line((50, "Date : 18/12/2026"))
    s.line((50, "Electricité T1"), (300, "120,500"))
    s.line((50, "Frais"), (300, "24,800"))
    s.line((50, "Total TTC"), (300, "145,300 DT"), bold=True)
    s.save(path)


STATEMENT_ROWS = [
    ("01/12/2026", "Loyer decembre", 1200.0, 8800.0),
    ("05/12/2026", "Virement client Zeta", -3000.0, 11800.0),
    ("10/12/2026", "Prelevement STEG", 145.3, 11654.7),
    ("12/12/2026", "Retrait DAB", 300.0, 11354.7),
]


def statement_pdf(path):
    s = Sheet()
    s.line((50, "Relevé de compte bancaire"), size=15, gap=26, bold=True)
    s.line((50, "RIB : 08 006 0123456789 12"))
    s.line((50, "Ancien solde"), (400, "10 000,000"))
    s.skip()
    for date_, label, debit, balance in STATEMENT_ROWS:
        s.line((50, date_), (120, label), (330, fmt(abs(debit))), (440, fmt(balance)))
    s.line((50, "Nouveau solde"), (400, fmt(STATEMENT_ROWS[-1][3])))
    s.save(path)


def statement_csv(path):
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["Date", "Libellé", "Débit", "Crédit", "Solde"])
        for date_, label, amount, balance in STATEMENT_ROWS:
            w.writerow([date_, label,
                        fmt(amount).replace(" ", "") if amount > 0 else "",
                        fmt(-amount).replace(" ", "") if amount < 0 else "",
                        fmt(balance).replace(" ", "")])


def transactions_xlsx(path):
    wb = Workbook()
    ws = wb.active
    ws.append(["Date", "Libellé", "Montant", "Catégorie"])
    ws.append([datetime(2026, 12, 1), "Loyer bureau", -1200.0, "Loyer"])
    ws.append([datetime(2026, 12, 4), "Vente Societe Zeta", 8500.0, "Ventes"])
    ws.append([datetime(2026, 12, 9), "Facture STEG", -145.3, "Electricité"])
    ws.append([datetime(2026, 12, 15), "Salaires", -8000.0, "Salaires"])
    wb.save(str(path))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--company", default="Delta Services", help="Nom de TON entreprise")
    args = parser.parse_args()
    OUT.mkdir(exist_ok=True)

    invoice(OUT / "01_facture_fournisseur_native.pdf", "ABC Informatique SARL", "1234567/A",
            args.company, "7654321/B", "F-2026-015", "10/12/2026", "10/01/2027", 4000.0)
    invoice(OUT / "02_facture_client_native.pdf", args.company, "7654321/B",
            "Societe Zeta SARL", "1112223/C", "V-2026-088", "12/12/2026", None, 2500.0)
    degrade_to_scan(OUT / "01_facture_fournisseur_native.pdf", OUT / "03_facture_scan.png",
                    OUT / "04_facture_scan.pdf")
    payment_receipt(OUT / "05_recu_paiement.pdf")
    expense_ticket(OUT / "06_ticket_steg.pdf")
    statement_pdf(OUT / "07_releve_bancaire.pdf")
    statement_csv(OUT / "08_releve_bancaire.csv")
    transactions_xlsx(OUT / "09_transactions.xlsx")
    print(f"{len(list(OUT.iterdir()))} fichiers générés dans {OUT}")


if __name__ == "__main__":
    main()