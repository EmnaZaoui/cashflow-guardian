"""Rendu PDF du rapport financier avec PyMuPDF (aucune dépendance supplémentaire)."""
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from app.extraction.content import _fitz
from app.risk.detectors import money

PAGE_W, PAGE_H, MARGIN = 595, 842, 40
CONTENT_W = PAGE_W - 2 * MARGIN
LIMIT = PAGE_H - MARGIN - 20
NAVY, GREY, LIGHT = (0.09, 0.20, 0.36), (0.40, 0.40, 0.40), (0.93, 0.95, 0.97)
RED, AMBER, GREEN, BLACK, WHITE = (0.78, 0.13, 0.13), (0.85, 0.50, 0.0), (0.13, 0.50, 0.20), (0, 0, 0), (1, 1, 1)

LEVELS = {"HIGH": ("Élevé", RED), "MEDIUM": ("Moyen", AMBER), "LOW": ("Faible", GREEN), "OK": ("Aucun risque", GREEN)}
STATUSES = {"OK": "Correct", "LOW": "Sous le seuil d'alerte", "CRITICAL": "Sous le seuil critique", "NEGATIVE": "Solde négatif"}
VERDICTS = {"IMPROVED": "Amélioration", "WORSENED": "Dégradation", "UNCHANGED": "Sans effet"}
EVENTS = {"RECEIVABLE": "Encaissement", "PAYABLE": "Paiement", "RECURRING_IN": "Entrée récurrente",
          "RECURRING_OUT": "Sortie récurrente"}
KINDS = {"COLLECT": "Encaissement", "SUPPLIER_DELAY": "Délai fournisseur", "DEFER_EXPENSE": "Report de dépense",
         "ADVICE": "Conseil", "FINANCING": "Financement"}
DECISIONS = {"PROPOSED": "Proposée", "ACCEPTED": "Acceptée", "REJECTED": "Rejetée"}
BUCKETS = (("overdue", "Échues"), ("0_7", "0-7 j"), ("8_30", "8-30 j"), ("31_60", "31-60 j"),
           ("61_90", "61-90 j"), ("over_90", "> 90 j"))

_MAP = str.maketrans({"→": "->", "≥": ">=", "≤": "<=", "≠": "!=", "’": "'", "‘": "'", "“": '"', "”": '"',
                      "…": "...", "–": "-", "—": "-", "−": "-", "\u00a0": " ", "\u202f": " ", "€": "EUR",
                      "œ": "oe", "Œ": "OE", "•": "-"})


def safe(text) -> str:
    """Texte compatible avec la police Helvetica intégrée (Latin-1)."""
    return str("" if text is None else text).translate(_MAP).encode("latin-1", "replace").decode("latin-1")


def amt(value, currency: str | None = None) -> str:
    if value is None:
        return "-"
    try:
        text = money(Decimal(str(value)))
    except InvalidOperation:
        return str(value)
    return f"{text} {currency}" if currency else text


def fdate(value) -> str:
    try:
        return date.fromisoformat(str(value)[:10]).strftime("%d/%m/%Y")
    except ValueError:
        return "-"


def pct(value) -> str:
    return "n/a" if value is None else f"{Decimal(str(value)):+.1f} %"


class Pdf:
    def __init__(self):
        self.fitz = _fitz()
        self.doc = self.fitz.open()
        self._new_page()

    # ----- mise en page
    def _new_page(self):
        self.page = self.doc.new_page(width=PAGE_W, height=PAGE_H)
        self.y = MARGIN

    def _space(self, height):
        if self.y + height > LIMIT:
            self._new_page()

    def _width(self, text, size, font="helv"):
        return self.fitz.get_text_length(text, fontname=font, fontsize=size)

    def _fit(self, text, size, width, font="helv"):
        text = safe(text)
        if self._width(text, size, font) <= width:
            return text
        while text and self._width(text + "...", size, font) > width:
            text = text[:-1]
        return text + "..."

    def _wrap(self, text, size, width, font):
        lines = []
        for paragraph in safe(text).split("\n"):
            current = ""
            for word in paragraph.split():
                trial = f"{current} {word}".strip()
                if self._width(trial, size, font) <= width:
                    current = trial
                else:
                    if current:
                        lines.append(current)
                    current = word
            lines.append(current)
        return lines

    # ----- éléments
    def banner(self, title, subtitle, note):
        self.page.draw_rect(self.fitz.Rect(0, 0, PAGE_W, 86), color=None, fill=NAVY)
        for text, y, size, font in ((title, 36, 22, "hebo"), (subtitle, 56, 13, "helv"), (note, 74, 8.5, "helv")):
            self.page.insert_text((MARGIN, y), self._fit(text, size, CONTENT_W, font), fontsize=size,
                                  fontname=font, color=WHITE)
        self.y = 100

    def heading(self, text):
        self._space(46)
        self.y += 8
        self.page.insert_text((MARGIN, self.y + 13), safe(text), fontsize=13, fontname="hebo", color=NAVY)
        self.y += 19
        self.page.draw_line((MARGIN, self.y), (PAGE_W - MARGIN, self.y), color=NAVY, width=0.8)
        self.y += 6

    def text(self, text, size=10, font="helv", color=BLACK, indent=0, gap=3):
        for line in self._wrap(text, size, CONTENT_W - indent, font):
            self._space(size + gap)
            self.page.insert_text((MARGIN + indent, self.y + size), line, fontsize=size, fontname=font, color=color)
            self.y += size + gap

    def cards(self, items):
        n, gap, height = len(items), 8, 44
        width = (CONTENT_W - gap * (n - 1)) / n
        self._space(height + 8)
        for i, (label, value, color) in enumerate(items):
            x = MARGIN + i * (width + gap)
            self.page.draw_rect(self.fitz.Rect(x, self.y, x + width, self.y + height),
                                color=(0.8, 0.85, 0.9), fill=LIGHT, width=0.6)
            self.page.insert_text((x + 6, self.y + 14), self._fit(label, 8, width - 12), fontsize=8,
                                  fontname="helv", color=GREY)
            self.page.insert_text((x + 6, self.y + 34), self._fit(value, 10.5, width - 12, "hebo"),
                                  fontsize=10.5, fontname="hebo", color=color)
        self.y += height + 8

    def _row(self, cells, cols, aligns, size, bold=False, fill=None, headers=None):
        height = size + 7
        if self.y + height > LIMIT:
            self._new_page()
            if headers is not None and not bold:
                self._row(headers, cols, aligns, size, True, LIGHT)
        if fill:
            self.page.draw_rect(self.fitz.Rect(MARGIN, self.y, PAGE_W - MARGIN, self.y + height), color=None, fill=fill)
        font, x = ("hebo" if bold else "helv"), MARGIN
        for cell, width, align in zip(cells, cols, aligns):
            text = self._fit(cell, size, width - 6, font)
            px = x + 3 if align == "l" else x + width - 3 - self._width(text, size, font)
            self.page.insert_text((px, self.y + size + 2), text, fontsize=size, fontname=font, color=BLACK)
            x += width
        self.y += height

    def table(self, headers, rows, widths, aligns=None, size=8.5):
        cols = [w / sum(widths) * CONTENT_W for w in widths]
        aligns = aligns or ["l"] * len(headers)
        self._row(headers, cols, aligns, size, True, LIGHT)
        for row in rows:
            self._row([str(c) for c in row], cols, aligns, size, headers=headers)
        if not rows:
            self.text("Aucune donnée.", 8.5, color=GREY)
        self.y += 6

    def line_chart(self, points, height=125):
        pts = [(date.fromisoformat(str(d)[:10]), float(v)) for d, v in points]
        if len(pts) < 2:
            self.text("Pas assez de points pour tracer la courbe.", 9, color=GREY)
            return
        self._space(height + 34)
        F = self.fitz
        left, right, top = MARGIN + 62, PAGE_W - MARGIN - 8, self.y + 4
        bottom = top + height
        lo, hi = min(min(v for _, v in pts), 0.0), max(max(v for _, v in pts), 0.0)
        if hi - lo < 1e-9:
            hi = lo + 1
        d0, span = pts[0][0].toordinal(), max(pts[-1][0].toordinal() - pts[0][0].toordinal(), 1)

        def px(day):
            return left + (right - left) * (day.toordinal() - d0) / span

        def py(value):
            return bottom - (bottom - top) * (value - lo) / (hi - lo)

        self.page.draw_rect(F.Rect(left, top, right, bottom), color=(0.75, 0.75, 0.75), width=0.5)
        if lo < 0 < hi:
            self.page.draw_line(F.Point(left, py(0)), F.Point(right, py(0)), color=RED, width=0.6)
        path = [F.Point(px(pts[0][0]), py(pts[0][1]))]
        for (_, previous), (day, value) in zip(pts, pts[1:]):  # courbe en escalier : le solde reste constant entre deux flux
            path += [F.Point(px(day), py(previous)), F.Point(px(day), py(value))]
        self.page.draw_polyline(path, color=NAVY, width=1.4)
        for value, y in ((hi, top + 3), (lo, bottom)):
            self.page.insert_text((MARGIN, y), safe(amt(value)), fontsize=7.5, fontname="helv", color=GREY)
        self.page.insert_text((left, bottom + 11), fdate(pts[0][0]), fontsize=7.5, fontname="helv", color=GREY)
        last = fdate(pts[-1][0])
        self.page.insert_text((right - self._width(last, 7.5), bottom + 11), last, fontsize=7.5,
                              fontname="helv", color=GREY)
        self.y = bottom + 24

    def finish(self, footer: str) -> bytes:
        total = self.doc.page_count
        for number, page in enumerate(self.doc, start=1):
            page.insert_text((MARGIN, PAGE_H - 28), self._fit(f"{footer}  -  Page {number}/{total}", 8, CONTENT_W),
                             fontsize=8, fontname="helv", color=GREY)
        data = self.doc.tobytes(garbage=3, deflate=True)
        self.doc.close()
        return data


# --------------------------------------------------------------------------- rapport
def render_report(data: dict, company_name: str, generated_by: str, generated_at: datetime) -> bytes:
    pdf, cur = Pdf(), data["currency"]
    f, cash, fc, fl = data["filters"], data["cash"]["balance"], data["forecast"], data["flows"]
    summary, totals = fc["summary"], fl["totals"]
    level = (data["risks"]["level"] or "OK")
    level_label, level_color = LEVELS.get(level, LEVELS["OK"])

    pdf.banner("Rapport financier", company_name,
               f"Généré le {generated_at:%d/%m/%Y à %H:%M} par {generated_by}  -  montants en {cur}")
    pdf.text(f"Situation au {fdate(data['as_of'])}  |  Période analysée : du {fdate(f['date_from'])} "
             f"au {fdate(f['date_to'])}", 9, color=GREY)
    parts = [f"{label} : {v}" for label, v in (
        ("Fournisseur", (f["supplier"] or {}).get("name")), ("Client", (f["customer"] or {}).get("name")),
        ("Catégorie", f["category"])) if v]
    pdf.text("Filtres : " + (" ; ".join(parts) if parts else "aucun"), 9, color=GREY)
    pdf.y += 4

    pdf.cards([
        ("Trésorerie actuelle", amt(cash["amount"]) if cash["known"] else "Inconnue", BLACK),
        (f"Solde prévu à {fc['horizon_days']} jours", amt(summary["closing_balance"]),
         RED if float(summary["closing_balance"]) < 0 else BLACK),
        ("Solde minimum prévu", amt(summary["min_balance"]), RED if float(summary["min_balance"]) < 0 else BLACK),
        ("Niveau de risque", level_label if data["risks"]["latest_assessment"] else "Non analysé", level_color),
    ])
    pdf.cards([
        ("Entrées de la période", amt(totals["inflow"]), GREEN),
        ("Sorties de la période", amt(totals["outflow"]), RED),
        ("Flux net", amt(totals["net"]), RED if float(totals["net"]) < 0 else GREEN),
        ("Position nette", amt(data["cash"]["net_position"]), BLACK),
    ])
    pdf.text(f"Documents en attente de validation : {data['documents']['to_review']}", 9, color=GREY)
    for warning in data["warnings"][:6]:
        pdf.text("- " + warning["message"], 8.5, color=AMBER, indent=4)

    # 1. entrées et sorties
    pdf.heading("1. Entrées et sorties")
    prev, change = fl["previous"], fl["change_pct"]
    pdf.table(["", "Période", "Période précédente", "Variation"], [
        ["Entrées", amt(totals["inflow"]), amt(prev["inflow"]), pct(change["inflow"])],
        ["Sorties", amt(totals["outflow"]), amt(prev["outflow"]), pct(change["outflow"])],
        ["Flux net", amt(totals["net"]), amt(prev["net"]), ""],
        ["Transactions", totals["count"], prev["count"], ""]], [2, 2, 2, 1.3], ["l", "r", "r", "r"])
    gran = fl["granularity"]
    label = {"day": fdate, "week": lambda p: "Sem. du " + fdate(p)[:5],
             "month": lambda p: fdate(p)[3:]}[gran]
    rows = [r for r in fl["series"] if gran != "day" or float(r["inflow"]) or float(r["outflow"])][-24:]
    pdf.table(["Période", "Entrées", "Sorties", "Net"],
              [[label(r["period"]), amt(r["inflow"]), amt(r["outflow"]), amt(r["net"])] for r in rows],
              [2, 2, 2, 2], ["l", "r", "r", "r"])
    if fl["by_category"]:
        pdf.text("Répartition des sorties par catégorie", 10, "hebo")
        pdf.table(["Catégorie", "Montant", "Part"], [[c["category"], amt(c["amount"]), f"{c['share_pct']} %"]
                                                      for c in fl["by_category"]], [4, 2, 1], ["l", "r", "r"])

    # 2. prévision
    pdf.heading(f"2. Prévision de trésorerie ({fc['horizon_days']} jours)")
    pdf.text(f"Statut : {STATUSES.get(summary['status'], summary['status'])}. Solde minimum {amt(summary['min_balance'], cur)} "
             f"le {fdate(summary['min_balance_date'])}.", 9.5)
    pdf.line_chart([(p["date"], p["balance"]) for p in fc["points"]])
    pdf.table(["Horizon", "Solde final", "Solde minimum", "Date du minimum", "1er jour négatif", "Statut"], [
        [f"{h} jours", amt(s["closing_balance"]), amt(s["min_balance"]), fdate(s["min_balance_date"]),
         fdate(s["first_negative_date"]) if s["first_negative_date"] else "-", STATUSES.get(s["status"], s["status"])]
        for h, s in sorted(fc["horizons"].items(), key=lambda kv: int(kv[0]))], [1.2, 1.7, 1.7, 1.6, 1.6, 2.2],
        ["l", "r", "r", "l", "l", "l"], 8)
    pdf.text("Prochains flux prévus", 10, "hebo")
    pdf.table(["Date", "Type", "Libellé", "Montant"], [
        [fdate(e["date"]), EVENTS.get(e["kind"], e["kind"]), e["label"], amt(e["amount"])]
        for e in fc["upcoming_events"]], [1.3, 2, 4, 2], ["l", "l", "l", "r"])

    # 3. factures
    pdf.heading("3. Factures en attente et échues")
    for title, key, due_label in (("Créances clients", "receivables", "Dans"), ("Dettes fournisseurs", "payables", "Dans")):
        side = data["invoices"][key]
        pdf.text(f"{title} : {side['count']} facture(s) ouverte(s) pour {amt(side['total'], cur)}, dont "
                 f"{side['overdue_count']} échue(s) ({amt(side['overdue_total'], cur)}).", 9.5, "hebo")
        pdf.table([lab for _, lab in BUCKETS], [[amt(side["buckets"][k]) for k, _ in BUCKETS]], [1] * 6, ["r"] * 6, 8)
        if side["overdue"]:
            pdf.text("Échues", 9, "hebo", RED)
            pdf.table(["Facture", "Tiers", "Échéance", "Retard", "Reste"], [
                [i["number"], i["party"]["name"], fdate(i["due_date"]), f"{i['days_overdue']} j", amt(i["remaining"])]
                for i in side["overdue"]], [2, 3, 1.5, 1.2, 2], ["l", "l", "l", "r", "r"])
        if side["upcoming"]:
            pdf.text("En attente", 9, "hebo")
            pdf.table(["Facture", "Tiers", "Échéance", due_label, "Reste"], [
                [i["number"], i["party"]["name"], fdate(i["due_date"]), f"{i['days_until_due']} j", amt(i["remaining"])]
                for i in side["upcoming"]], [2, 3, 1.5, 1.2, 2], ["l", "l", "l", "r", "r"])

    # 4. risques
    pdf.heading("4. Risques détectés")
    risks = data["risks"]
    if not risks["latest_assessment"]:
        pdf.text("Aucune analyse de risques n'a encore été lancée.", 9.5, color=GREY)
    else:
        a, counts = risks["latest_assessment"], risks["active_alerts"]
        pdf.text(f"Niveau global : {level_label} (analyse du {fdate(a['as_of'])}). Alertes actives : "
                 f"{counts['total']} ({counts['HIGH']} élevée(s), {counts['MEDIUM']} moyenne(s), {counts['LOW']} faible(s)).", 9.5)
        for alert in risks["top_alerts"]:
            name, color = LEVELS.get(alert["severity"], LEVELS["LOW"])
            pdf.text(f"[{name}] {alert['title']}", 9.5, "hebo", color)
            pdf.text(alert["message"], 9, indent=10)
    # 5. scénarios
    pdf.heading("5. Scénarios simulés")
    pdf.table(["Scénario", "Date", "Résultat", "Solde min. avant", "Solde min. après"], [
        [s["name"], fdate(s["as_of"]), VERDICTS.get(s["verdict"], "-"), amt(s["min_balance_before"]),
         amt(s["min_balance_after"])] for s in data["simulations"]["latest"]], [4, 1.5, 1.8, 2, 2], ["l", "l", "l", "r", "r"], 8)
    # 6. recommandations
    pdf.heading("6. Recommandations")
    reco = data["recommendations"]
    if reco["latest_run"]:
        pdf.text(reco["latest_run"]["summary"], 9.5)
        pdf.table(["Action proposée", "Type", "Statut", "Gain sur le solde min."], [
            [("* " if r["in_plan"] else "") + r["title"], KINDS.get(r["kind"], r["kind"]),
             DECISIONS.get(r["status"], r["status"]), amt(r["improvement"]) if r["improvement"] else "non simulé"]
            for r in reco["top"]], [5, 1.6, 1.2, 1.7], ["l", "l", "l", "r"], 8)
        pdf.text("* action incluse dans le plan combiné.", 8, color=GREY)
    else:
        pdf.text("Aucune recommandation n'a encore été générée.", 9.5, color=GREY)
    pdf.y += 6
    pdf.text("Ce rapport est généré automatiquement à partir des documents validés. Les prévisions et "
             "simulations sont des estimations, et les recommandations sont des propositions à valider par "
             "le responsable financier.", 8, color=GREY)
    return pdf.finish(f"{company_name} - Rapport financier")