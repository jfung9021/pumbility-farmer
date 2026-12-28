"""Build the production tier insights PDF from a frozen, audited analysis JSON.

Usage: python scripts/build_tier_insights_report.py --data tmp/pdfs/tier-insights-data.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate, Flowable, Frame, Image, KeepTogether, PageBreak,
    PageTemplate, Paragraph, Spacer, Table, TableStyle,
)

ROOT = Path(__file__).resolve().parents[1]
NAVY = colors.HexColor("#142C46")
INK = colors.HexColor("#24364B")
MUTED = colors.HexColor("#596B7D")
BLUE = colors.HexColor("#2563EB")
ORANGE = colors.HexColor("#DC6B2F")
TEAL = colors.HexColor("#087F8C")
PALE = colors.HexColor("#F1F5F8")
RULE = colors.HexColor("#D9E3EC")
PAGE_W, PAGE_H = A4
MARGIN = 48
WIDTH = PAGE_W - MARGIN * 2
MODES = ("singles", "doubles")
METRIC_NAMES = {"scoring": "Scoring", "clearing": "Clearing", "pumbility": "Pumbility"}
DELTA_KEYS = {"scoring": "score_delta", "clearing": "clear_delta", "pumbility": "pumbility_delta"}


def register_fonts() -> None:
    from matplotlib import font_manager
    folder = Path(font_manager.findfont("DejaVu Sans")).parent
    for name, filename in (("Report", "DejaVuSans.ttf"), ("Report-Bold", "DejaVuSans-Bold.ttf"),
                           ("Report-Italic", "DejaVuSans-Oblique.ttf"),
                           ("Report-BoldItalic", "DejaVuSans-BoldOblique.ttf")):
        pdfmetrics.registerFont(TTFont(name, str(folder / filename)))
    pdfmetrics.registerFontFamily("Report", normal="Report", bold="Report-Bold",
                                 italic="Report-Italic", boldItalic="Report-BoldItalic")


def make_styles():
    styles = getSampleStyleSheet()
    definitions = {
        "Body": dict(fontSize=10.4, leading=15.2, textColor=INK, spaceAfter=8),
        "Small": dict(fontSize=8.8, leading=12.5, textColor=MUTED, spaceAfter=6),
        "Tiny": dict(fontSize=7.7, leading=10.5, textColor=MUTED, spaceAfter=4),
        "Section": dict(fontName="Report-Bold", fontSize=23, leading=29, textColor=NAVY, spaceAfter=11),
        "Sub": dict(fontName="Report-Bold", fontSize=12, leading=16.5, textColor=NAVY, spaceBefore=10, spaceAfter=7),
        "Kicker": dict(fontName="Report-Bold", fontSize=8.7, leading=12, textColor=TEAL, spaceAfter=9),
        "Cover": dict(fontName="Report-Bold", fontSize=34, leading=41, textColor=NAVY, spaceAfter=16),
        "Deck": dict(fontSize=13, leading=19, textColor=MUTED, spaceAfter=14),
        "Table": dict(fontSize=9, leading=12, textColor=INK),
        "TableSmall": dict(fontSize=8.2, leading=10.9, textColor=INK),
        "TableHead": dict(fontName="Report-Bold", fontSize=8.2, leading=11, textColor=NAVY),
        "Number": dict(fontSize=9, leading=12, textColor=INK, alignment=TA_RIGHT),
        "Stat": dict(fontName="Report-Bold", fontSize=26, leading=31, textColor=TEAL, alignment=TA_CENTER),
        "StatLabel": dict(fontSize=8.2, leading=12, textColor=MUTED, alignment=TA_CENTER),
    }
    for name, properties in definitions.items():
        styles.add(ParagraphStyle(name, **{"fontName": "Report", **properties}))
    return styles


class Rule(Flowable):
    def __init__(self, width=WIDTH, height=13):
        super().__init__()
        self.width, self.height = width, height

    def draw(self):
        self.canv.setStrokeColor(RULE)
        self.canv.line(0, self.height / 2, self.width, self.height / 2)


class ReportDoc(BaseDocTemplate):
    def __init__(self, filename, source_date):
        super().__init__(filename, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN,
                         topMargin=53, bottomMargin=47, title="Pumbility Farmer | Production tier insights",
                         author="Pumbility Farmer", subject="Scoring, clearing and combined chart difficulty",
                         pageCompression=1)
        self.source_date = source_date
        self.section_name = "Production tier insights"
        self.page_sections = []
        frame = Frame(MARGIN, 47, WIDTH, PAGE_H - 100, leftPadding=0, rightPadding=0,
                      topPadding=0, bottomPadding=0)
        self.addPageTemplates([PageTemplate(id="report", frames=[frame], onPage=self.decorate)])

    def decorate(self, canvas, doc):
        canvas.saveState()
        canvas.setFont("Report-Bold", 8)
        canvas.setFillColor(NAVY)
        canvas.drawString(MARGIN, PAGE_H - 29, "PUMBILITY FARMER")
        canvas.setFont("Report", 7.5)
        canvas.setFillColor(MUTED)
        canvas.drawRightString(PAGE_W - MARGIN, PAGE_H - 29, "PRODUCTION TIER INSIGHTS")
        canvas.setStrokeColor(RULE)
        canvas.line(MARGIN, 33, PAGE_W - MARGIN, 33)
        canvas.setFont("Report", 7.5)
        canvas.drawString(MARGIN, 21, f"Analysis generation: {self.source_date} UTC")
        canvas.drawRightString(PAGE_W - MARGIN, 21, f"{doc.page:02d}")
        canvas.restoreState()

    def afterFlowable(self, flowable):
        if isinstance(flowable, Paragraph) and flowable.style.name in {"Section", "Cover"}:
            title = flowable.getPlainText()
            key = f"section-{len(self.page_sections)}"
            self.canv.bookmarkPage(key)
            self.canv.addOutlineEntry(title, key, level=0)
            self.page_sections.append({"page": self.page, "title": title})


class Builder:
    def __init__(self, data, figures):
        self.data, self.figures = data, Path(figures)
        self.styles = make_styles()
        self.story = []
        self.meta = data["metadata"]
        self.headlines = data["headlines"]
        self.rankings = data["rankings"]
        settings = self.meta["settings"]
        assert settings["scoring"]["percentiles"] == self.meta["profile_percentiles"]
        assert settings["scoring"]["profileWeights"] == self.meta["profile_weights"]
        self.maximum = self.meta["pumbility_aggregation"] == "maximum"
        self.profile_description = ", ".join(f"{q * 100:g}th" for q in self.meta["profile_percentiles"])
        self.weight_description = ", ".join(str(w) for w in self.meta["profile_weights"])
        clearing = settings["tierMetrics"]["clearing"]
        assert clearing["percentile"] == .1 and clearing["difficultyDeltaScale"] == .7
        assert clearing["skillMethod"]["ranks"] == [1, 50]
        assert clearing["skillMethod"]["requiredClearCount"] == 50

    def p(self, text, style="Body"):
        return Paragraph(text, self.styles[style])

    def add(self, text, style="Body"):
        self.story.append(self.p(text, style))

    def section(self, number, title, deck=None):
        if self.story:
            self.story.append(PageBreak())
        self.add(f"{number:02d} / PRODUCTION FINDINGS", "Kicker")
        self.add(title, "Section")
        if deck:
            self.add(deck)

    def figure(self, stem, max_height=465):
        path = self.figures / f"{stem}.png"
        if not path.exists():
            raise FileNotFoundError(f"Build figures first: {path}")
        image = Image(str(path))
        scale = min(WIDTH / image.imageWidth, max_height / image.imageHeight)
        image.drawWidth, image.drawHeight = image.imageWidth * scale, image.imageHeight * scale
        image.hAlign = "CENTER"
        self.story.append(image)
        self.story.append(Spacer(1, 6))

    def table(self, headers, rows, widths, *, small=False):
        style = "TableSmall" if small else "Table"
        cells = [[self.p(escape(str(x)), "TableHead") for x in headers]]
        for row in rows:
            cells.append([x if isinstance(x, Paragraph) else self.p(str(x), style) for x in row])
        table = Table(cells, colWidths=widths, hAlign="LEFT", repeatRows=1)
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), PALE),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 7),
            ("RIGHTPADDING", (0, 0), (-1, -1), 7),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ("LINEBELOW", (0, 0), (-1, 0), .8, RULE),
            ("LINEBELOW", (0, 1), (-1, -1), .35, RULE),
        ]))
        self.story.append(table)
        self.story.append(Spacer(1, 7))

    def chart(self, row, *, small=False):
        mark = "*" if row.get("extrapolated") else ""
        return self.p(f'<b>{escape(row["difficulty"])}</b> &nbsp; {escape(row["name"])}{mark}',
                      "TableSmall" if small else "Table")

    def support(self, row):
        return f'{row.get("score_n", 0):,} / {row.get("clear_n", 0):,}'

    def best(self, path, *, reverse=False):
        rows = []
        for mode in MODES:
            value = self.rankings[mode]
            for key in path.split("."):
                value = value[key]
            if value:
                rows.append(value[0])
        key = ("gap" if path.startswith("gap") else "pumbility_delta")
        return sorted(rows, key=lambda r: r[key], reverse=reverse)[0]

    def cover(self):
        h = self.headlines
        self.story.append(Spacer(1, 12))
        self.add("THE CHARTS BEHIND THE RATINGS", "Kicker")
        self.add("Where the tier lists <br/>tell different stories", "Cover")
        self.add("A production-data field guide to misrated charts, hidden trade-offs and unusual difficulty ranges.", "Deck")
        stats = [
            (f'{h["rated_count"]:,}', "rated Singles + Doubles charts"),
            (f'{h["paired20_count"]:,}', "charts meeting paired support of 20"),
            (f'{h["gap_one_plus_count"]:,}', "supported charts with a 1+ level gap"),
        ]
        table = Table([[self.p(v, "Stat") for v, _ in stats],
                       [self.p(l, "StatLabel") for _, l in stats]], colWidths=[WIDTH / 3] * 3)
        table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), PALE),
                                  ("TOPPADDING", (0, 0), (-1, 0), 14),
                                  ("BOTTOMPADDING", (0, -1), (-1, -1), 13)]))
        self.story += [table, Spacer(1, 15)]
        clear_harder = self.best("gap_clear_harder", reverse=True)
        score_harder = self.best("gap_score_harder")
        self.add("Three ways to read the findings", "Sub")
        self.add(f'<b>Misrating is a difference from the folder midpoint.</b> An S20 starts at 20.50; a proposed 21.50 is +1.00. The separate mode leaderboards show where each model disagrees most with that baseline.')
        self.add(f'<b>The components can disagree sharply.</b> {escape(clear_harder["label"])} has clearing {fmt(clear_harder["clearing"])} versus scoring {fmt(clear_harder["scoring"])}. In the other direction, {escape(score_harder["label"])} has scoring {fmt(score_harder["scoring"])} versus clearing {fmt(score_harder["clearing"])}.')
        if self.maximum:
            self.add(f'<b>The harder component determines Pumbility.</b> {h["gap_one_plus_count"]:,} supported charts have components at least 1.00 apart. Their combined rating follows the higher estimate, so the lower component remains useful context. Page 6 compares the largest gaps.')
        else:
            self.add(f'<b>An ordinary average can hide an unusual chart.</b> {h["hidden_average_count"]:,} supported charts sit within 0.15 of their official midpoint while their components differ by at least 1.00. Page 6 shows the largest of those gaps.')
        self.story.append(Rule())
        self.add('Colors throughout: <font color="#2563EB"><b>scoring</b></font>, <font color="#DC6B2F"><b>clearing</b></font>, <font color="#087F8C"><b>Pumbility</b></font>. Ratings are model estimates from observed players. Differences are calculated before display rounding.', "Small")
        story = "maximum and agreement" if self.maximum else "cancellation and agreement"
        self.add(f"Reading guide: pages 2-3, misratings; 4-5, component gaps; 6-7, {story}; 8-10, distributions and score profiles; 11-12, methods and evidence.", "Small")

    def leaderboard(self, mode, number):
        name = mode.capitalize()
        self.section(number, f"{name}: the biggest misratings",
                     "Pumbility combines scoring and clearing. These are the largest differences from the official folder midpoint among charts with at least 20 contributors to each component.")
        for direction, title in (("harder", "Higher than the official midpoint"), ("easier", "Lower than the official midpoint")):
            self.add(title, "Sub")
            rows = self.rankings[mode]["pumbility"][direction][:5]
            self.table(["Chart", "Score", "Clear", "Combined", "Delta", "N S / C"],
                       [[self.chart(r), fmt(r["scoring"]), fmt(r["clearing"]), fmt(r["pumbility"]), signed(r["pumbility_delta"]), self.support(r)] for r in rows],
                       [231, 45, 45, 62, 43, WIDTH - 426])
        self.add("The component extremes", "Sub")
        rows = []
        for metric in ("scoring", "clearing"):
            for direction in ("harder", "easier"):
                r = self.rankings[mode][metric][direction][0]
                n = r["score_n"] if metric == "scoring" else r["clear_n"]
                rows.append([METRIC_NAMES[metric], self.chart(r, small=True), fmt(r[metric]), signed(r[DELTA_KEYS[metric]]), str(n)])
        self.table(["Model", "Largest positive / negative delta", "Rating", "Delta", "N"], rows,
                   [64, 280, 52, 52, WIDTH - 448], small=True)
        self.add("N S / C = scoring contributors / clearers with usable clearing skill. Component extremes use their own support threshold. * Raw scoring profile match falls outside the fitted reference range, before final centering and scaling.", "Tiny")

    def gaps(self, clearing, number):
        key = "gap_clear_harder" if clearing else "gap_score_harder"
        title = "Harder to clear than to score" if clearing else "Harder to score than to clear"
        deck = "Clearing exceeds scoring for these charts. The gap describes disagreement between two model estimates; it does not identify the chart mechanic responsible." if clearing else "These charts reverse the pattern: their scoring estimates exceed their clearing estimates. A clear alone says little about the difficulty of earning a high score."
        self.section(number, title, deck)
        self.figure("gap_clearing" if clearing else "gap_scoring", max_height=449)
        self.add("The comparison stays within each mode", "Sub")
        for mode in MODES:
            r = self.rankings[mode][key][0]
            self.add(f'<b>{mode.capitalize()} leader:</b> {escape(r["label"])}. Scoring {fmt(r["scoring"])}, clearing {fmt(r["clearing"])}, gap {abs(r["gap"]):.2f}; contributors {self.support(r)} (scoring / clearing).', "Small")
        self.add("Plotted positions are differences from official level + 0.50. Endpoint labels show the proposed ratings. All entries have at least 20 contributors to both components. * Raw scoring profile match outside the fitted reference range, before final centering and scaling.", "Tiny")

    def cancellation(self):
        if self.maximum:
            self.section(6, "The harder component sets the tier",
                         "Pumbility takes the higher of scoring and clearing before rounding. These examples have the largest component gaps; the easier component cannot offset the harder one.")
        else:
            self.section(6, "What the average can hide",
                         "A combined rating can look perfectly ordinary while the two underlying difficulties tell very different stories. These examples have Pumbility within 0.15 of their official midpoint.")
        selected = []
        for mode in MODES:
            self.add(mode.capitalize(), "Sub")
            rows = self.rankings[mode]["maximum_gap" if self.maximum else "hidden_average"][:4]
            selected += rows
            self.table(["Chart", "Score", "Clear", "Combined", "Gap", "N S / C"],
                       [[self.chart(r), fmt(r["scoring"]), fmt(r["clearing"]), fmt(r["pumbility"]), signed(r["gap"]), self.support(r)] for r in rows],
                       [231, 45, 45, 62, 43, WIDTH - 426])
        self.add("A useful combined tier still needs its components", "Sub")
        if selected:
            row = max(selected, key=lambda r: abs(r["gap"]))
            if self.maximum:
                winner = "clearing" if row["clearing"] >= row["scoring"] else "scoring"
                self.add(f'{escape(row["label"])} has Pumbility {fmt(row["pumbility"])}, matching its {winner} estimate. Its components are {abs(row["gap"]):.2f} apart. Read the separate tiers when choosing between a scoring or clearing goal.')
            else:
                self.add(f'{escape(row["label"])} sits at {fmt(row["pumbility"])} combined, only {abs(row["pumbility_delta"]):.2f} from the official midpoint of {fmt(row["baseline"])}. Its components are {abs(row["gap"]):.2f} apart. That is why the combined tier should be read alongside the scoring and clearing tiers.')
        selection = "large component gaps" if self.maximum else "cancellation"
        self.add(f"Gap = clearing minus scoring; positive means the clearing estimate is higher. Both components require support of 20. This selection deliberately looks for {selection}, so it is not a representative sample of all charts.", "Small")

    def agreement(self):
        self.section(7, "When both models agree",
                     "These charts move in the same direction under scoring and clearing. Ranking uses the smaller of the two component deviations, rewarding agreement rather than one extreme component.")
        for key, title in (("agreement_harder", "Both components above the official midpoint"),
                           ("agreement_easier", "Both components below the official midpoint")):
            self.add(title, "Sub")
            rows = [r for mode in MODES for r in self.rankings[mode][key][:3]]
            self.table(["Chart", "Score Δ", "Clear Δ", "Combined", "N S / C"],
                       [[self.chart(r), signed(r["score_delta"]), signed(r["clear_delta"]), fmt(r["pumbility"]), self.support(r)] for r in rows],
                       [256, 57, 57, 62, WIDTH - 432])
        self.add("Agreement is useful corroboration inside this model, not an independent validation of physical difficulty. The models share the observed chart population and the official-level framework. All entries meet paired support of 20.", "Small")

    def folders(self):
        self.section(8, "How wide is each folder?",
                     "Central 80% ranges show where most estimates sit, without allowing a few extremes to dominate. Each range runs from the 10th to the 90th percentile of chart ratings within a mode and official level.")
        self.figure("folder_spreads", max_height=466)
        self.add("Read the center and the width separately", "Sub")
        operation = "takes the maximum of" if self.maximum else "averages"
        self.add(f"The scoring and clearing algorithms center their folder reference signals near level + 0.50. That centering is a model choice, not evidence that every official folder is equally accurate. Shrinkage and official overlays can shift published medians. The combined median can differ because it {operation} chart-level components.", "Small")
        sparse = [f["folder"] for f in self.data["folders"] if 0 < f["metrics"]["pumbility"].get("n", 0) < 5]
        if sparse:
            self.add(f'Sparse supported folders ({", ".join(sparse)}) should not be interpreted as uniformly difficult just because their plotted ranges are narrow or collapse to a point.', "Small")
        for mode in MODES:
            valid = [f for f in self.data["folders"] if f["mode"] == mode and f["metrics"]["pumbility"].get("n", 0) >= 5]
            if valid:
                widest = max(valid, key=lambda f: f["metrics"]["pumbility"]["width"])
                self.add(f'<b>{mode.capitalize()} widest combined central range:</b> {escape(widest["folder"])} spans {fmt(widest["metrics"]["pumbility"]["q10"])} to {fmt(widest["metrics"]["pumbility"]["q90"])} ({widest["metrics"]["pumbility"]["width"]:.2f} levels; n={widest["metrics"]["pumbility"]["n"]}).', "Small")

    def boundaries(self):
        self.section(9, "Crossing a level boundary",
                     "A grade move compares the integer part of the proposed rating with the official grade. For an S21, 23.00 or 19.99 is a two-grade move even though the distances from 21.50 are different.")
        self.figure("grade_moves", max_height=262)
        rows = []
        for mode in MODES:
            for metric in ("scoring", "clearing", "pumbility"):
                s = self.data["grade_moves"][mode][metric]
                rows.append([f'{mode.capitalize()} / {METRIC_NAMES[metric]}', str(s["n"]), f'{s["moved"]:,} ({s["moved_rate"]:.1%})', f'{s["up_two_plus"]} / {s["down_two_plus"]}'])
        self.table(["Mode / model", "Supported", "Any grade move", "2+ up / down"], rows,
                   [197, 80, 133, WIDTH - 410], small=True)
        totals = {metric: sum(self.data["grade_moves"][mode][metric]["two_plus"] for mode in MODES)
                  for metric in ("scoring", "clearing", "pumbility")}
        self.add(f'<b>Two-grade moves:</b> {totals["scoring"]} scoring, {totals["clearing"]} clearing and {totals["pumbility"]} Pumbility charts in the supported cohorts.', "Small")
        self.add("Adjacent folders can overlap", "Sub")
        overlap = self.data.get("adjacent_overlap", [])
        if overlap:
            self.add("The adjacent-folder analysis compares their central 80% intervals. An intersection means part of the typical estimated ranges overlaps; it does not mean every chart in one folder outranks every chart in the other.", "Small")
            self.adjacent_table(overlap)
        self.add("Counts use support of 20 for the relevant model. A two-grade move is measured at grade boundaries, not as a two-point change from the midpoint.", "Tiny")

    def adjacent_table(self, overlaps):
        # The data builder owns interval definitions; display its computed result.
        candidates = [r for r in overlaps if r.get("metric") == "pumbility"]
        def overlap_value(r):
            return r.get("central80_overlap_width") or 0
        candidates.sort(key=overlap_value, reverse=True)
        rows = []
        for r in candidates[:3]:
            prefix = "S" if r["mode"] == "singles" else "D"
            label = f'{prefix}{r["lower_level"]} / {prefix}{r["upper_level"]}'
            rows.append([escape(str(label)), f'{overlap_value(r):.2f} levels'])
        if rows:
            self.table(["Largest combined central-range intersections", "Overlap"], rows, [WIDTH - 120, 120], small=True)

    def profiles(self):
        self.section(10, f"The {len(self.meta['profile_percentiles'])}-percentile score fingerprint",
                     "The submitted-score model uses observed best scores after version normalization. These examples compare chart profiles with the median profile of their official folder. Official player-gap overlays have no score profile and are excluded from these panels.")
        self.figure("score_profiles", max_height=449)
        self.add("The upper end matters twice", "Sub")
        self.add(f"This generation uses the {self.profile_description} score percentiles. Their matching weights are {self.weight_description}. The 90th percentile therefore contributes twice as much as each other coordinate to the squared profile distance.", "Small")
        self.add("These percentiles describe successful unique-player chart observations after best-score and source precedence rules. They are not percentiles of all attempts, and they are not adjusted to a common player population. The folder line is a descriptive median score profile, not the model's smoothed reference curve.", "Small")

    def methods(self):
        self.section(11, "How the ratings and this report work",
                     "The production snapshot is the source of every ranking, chart and selected example. This report does not refresh PIUScores or fit a new model.")
        scoring_text = f"Submitted records retain one successful Phoenix 2 best score per player and chart. The {self.profile_description} percentiles use weights {self.weight_description}. Separate mode reference curves match profiles to a difficulty coordinate; folder centering and adaptive scaling yield published ratings."
        clearing_text = "Submitted clearing skill averages the official levels of a player's top 50 unique clears, requiring 50 in that mode. Chart difficulty uses the 10th-percentile eligible clearer skill, centered on its folder reference with multiplier 0.70."
        if self.meta["official_overlay"]:
            scoring_text += " Official overlays replace S23+ and D25+ with equal-player same-folder score gaps adjusted for fitted chart effects, using at least three other charts where available and provisional sparse-folder comparisons."
            clearing_text += " Official S25+ and D26+ overlays use the 20th-percentile leave-one-chart-out ability: top 25 other distinct S22+/D23+ clears. Their centered signal is multiplied by 0.70, coverage/prior-player shrinkage, and robust folder scale. Capped boards default to the lowest uncapped chart in the folder, or its midpoint if none."
        composite_text = ("Pumbility takes the maximum of the unrounded scoring and clearing estimates. Both components must exist. The higher component determines the combined tier; the lower estimate does not offset it."
                          if self.maximum else "Pumbility is the arithmetic mean of the unrounded scoring and clearing estimates. Both components must exist. Opposite component deviations can cancel even when the individual ratings are far apart.")
        sections = [
            ("Scoring difficulty", scoring_text),
            ("Clearing skill and difficulty", clearing_text),
            ("Pumbility difficulty", composite_text),
            ("Comparison and selection rules", "Rating difference is proposed difficulty minus (official level + 0.50). Component gap is clearing minus scoring. Rankings use full precision; displayed values use two decimals. Scoring-only findings require 20 scoring contributors, clearing-only findings require 20 eligible clearers, and combined or gap findings require both. All rankings keep Singles and Doubles separate. Co-op is excluded from the paired analysis."),
            ("Uncertainty and interpretation", "Player populations differ across charts. Profile scoring intervals hold the curve, center and scale fixed; official scoring intervals hold chart effects and scale fixed. Official clearer intervals hold histories, references and scale fixed. None quantifies component-gap uncertainty. An asterisk marks raw profile extrapolation before centering/scaling. Thin-data entries belong to the watchlist, not the headline rankings."),
        ]
        for title, body in sections:
            self.add(title, "Sub")
            self.add(body, "Small")
        self.add("A note on rounded ties", "Sub")
        self.add("Equal displayed values can have different underlying ranks. Grade-move counts use the unrounded proposed values, while the chart labels use two decimals. Contributor counts refer to the relevant analysis population, not necessarily every player who has ever played a chart.", "Small")

    def appendix(self):
        self.section(12, "Evidence coverage and the watchlist",
                     "The headline threshold is deliberately consistent. Raising it to 50 contributors checks support sensitivity; it is not a new model fit or a confidence interval.")
        h = self.headlines
        self.add(f'<b>{h["paired20_count"]:,}</b> charts meet paired support of 20; <b>{h["paired50_count"]:,}</b> meet paired support of 50. The rated population contains <b>{h["rated_count"]:,}</b> Singles and Doubles charts. Co-op is outside the paired comparisons.', "Small")
        leaders = []
        for mode in MODES:
            for path in ("pumbility.harder", "pumbility.easier", "gap_clear_harder", "gap_score_harder"):
                original, strict = self.rankings[mode], self.data["sensitivity"][mode]["rankings"]
                for part in path.split("."):
                    original, strict = original[part], strict[part]
                if original and strict:
                    leaders.append(original[0]["id"] == strict[0]["id"])
        self.add(f'{sum(leaders)} of {len(leaders)} headline leaders remain unchanged at support 50: the largest positive and negative combined-rating differences from the midpoint, and both component-gap directions, separately for each mode.', "Small")
        sensitivities = self.data.get("sensitivity", {})
        rows = []
        for mode in MODES:
            retained = sensitivities.get(mode, {}).get("top10_retained", {})
            for key, title in (("pumbility.harder", "Higher combined"), ("pumbility.easier", "Lower combined"),
                               ("gap_clear_harder", "Clear > score"), ("gap_score_harder", "Score > clear")):
                if key in retained:
                    count = retained[key]
                    if isinstance(count, dict):
                        count = count.get("retained", count.get("count", ""))
                    rows.append([f'{mode.capitalize()} / {title}', f'{count} / 10'])
        if rows:
            self.table(["Original top 10 retaining support of 50", "Retained"], rows,
                       [WIDTH - 100, 100], small=True)
        self.add("Thin-data discoveries to revisit", "Sub")
        watch = [r for mode in MODES for r in self.data.get("watchlist", {}).get(mode, [])[:2]]
        ems = next((r for r in self.data["rows"] if r["difficulty"] == "D26" and r["name"] == "Extreme Music School 2nd period feat. Nanahira"), None)
        if ems is not None and not ems["eligible20"] and ems.get("gap") is not None and ems not in watch:
            watch.append(ems)
        self.table(["Chart", "Score / clear", "Gap", "N S / C"],
                   [[self.chart(r, small=True), f'{fmt(r["scoring"])} / {fmt(r["clearing"])}', signed(r["gap"]), self.support(r)] for r in watch],
                   [263, 85, 55, WIDTH - 403], small=True)
        self.add("At least one component has fewer than 20 contributors. Large estimates here are leads for future data, not headline findings. * Raw scoring profile match outside the fitted reference range.", "Tiny")
        self.add("Snapshot provenance", "Sub")
        url = self.meta["source_url"]
        self.add(f'Source: <link href="{escape(url)}" color="#2563EB">production tier API</link> | <link href="https://pumbility-farmer.vercel.app/tier-list" color="#2563EB">open tier lists</link><br/>Analysis generation: {escape(self.meta["generated_at_utc"])}<br/>Schema: {self.meta["schema_version"]} | Script: {escape(self.meta["script_version"])}', "Tiny")
        digest = self.meta["snapshot_sha256"]
        self.add(f'Snapshot SHA-256:<br/><font face="Report">{digest[:32]}<br/>{digest[32:]}</font>', "Tiny")
        self.add("The analysis generation timestamp is not a claim about when underlying scores were last refreshed. The frozen payload and structured results are retained with the local report build for reproducibility.", "Tiny")

    def build_story(self):
        self.cover()
        self.leaderboard("singles", 2)
        self.leaderboard("doubles", 3)
        self.gaps(True, 4)
        self.gaps(False, 5)
        self.cancellation()
        self.agreement()
        self.folders()
        self.boundaries()
        self.profiles()
        self.methods()
        self.appendix()
        return self.story


def fmt(value):
    return "-" if value is None else f"{value:.2f}"


def signed(value):
    return "-" if value is None else f"{value:+.2f}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "tmp/pdfs/tier-insights-data.json")
    parser.add_argument("--figures", type=Path, default=ROOT / "tmp/pdfs/figures")
    parser.add_argument("--output", type=Path, default=ROOT / "output/pdf/tier-list-insights-production.pdf")
    args = parser.parse_args()
    register_fonts()
    data = json.loads(args.data.read_text(encoding="utf-8"))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    builder = Builder(data, args.figures)
    source_date = data["metadata"]["generated_at_utc"].replace("T", " ")[:16]
    doc = ReportDoc(str(args.output), source_date)
    doc.build(builder.build_story())
    manifest = {"output": str(args.output.resolve()), "page_count": doc.page,
                "sections": doc.page_sections, "source_sha256": data["metadata"]["snapshot_sha256"],
                "data_sha256": hashlib.sha256(args.data.read_bytes()).hexdigest(),
                "pdf_sha256": hashlib.sha256(args.output.read_bytes()).hexdigest()}
    manifest_path = args.data.parent / "tier-insights-pdf-build.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
