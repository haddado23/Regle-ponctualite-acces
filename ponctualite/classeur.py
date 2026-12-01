"""Classeur Excel (.xlsx) minimal, écrit avec la seule bibliothèque standard.

L'outil n'a ainsi aucune dépendance à installer sur le serveur. Chaque feuille a un titre, une note,
une ligne d'en-tête figée avec filtre automatique, et une couleur de statut par ligne.
"""
from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass
from typing import Callable, Sequence
from xml.sax.saxutils import escape

# Index des styles déclarés dans styles.xml (voir _STYLES)
NORMAL, TITRE, NOTE, ENTETE, CELLULE, VERT, JAUNE, ROUGE = range(8)

_NS = ('xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
       'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"')
_ENTETE_XML = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml"


@dataclass
class Feuille:
    nom: str
    titre: str
    note: str
    entetes: Sequence[str]
    lignes: Sequence[Sequence]  # valeurs str ou int
    largeurs: Sequence[float]
    style_ligne: Callable[[Sequence], int] | None = None  # couleur de statut d'une ligne


def _nom_feuille(nom: str) -> str:
    """Nom accepté par Excel : 31 caractères au plus, sans [ ] : * ? / \\."""
    return re.sub(r"[\[\]:*?/\\]", "-", nom)[:31] or "Feuille"


def _colonne(i: int) -> str:
    if not 0 <= i < 26:
        raise ValueError("26 colonnes au plus")
    return chr(65 + i)


def _cellule(ref: str, valeur, style: int) -> str:
    if isinstance(valeur, int) and not isinstance(valeur, bool):
        return f'<c r="{ref}" s="{style}"><v>{valeur}</v></c>'
    return f'<c r="{ref}" t="inlineStr" s="{style}"><is><t xml:space="preserve">{escape(str(valeur))}</t></is></c>'


def _feuille_xml(f: Feuille) -> str:
    derniere = _colonne(len(f.entetes) - 1)
    lignes = [f'<row r="1">{_cellule("A1", f.titre, TITRE)}</row>',
              f'<row r="2" ht="26" customHeight="1">{_cellule("A2", f.note, NOTE)}</row>',
              '<row r="3">' + "".join(_cellule(f"{_colonne(j)}3", h, ENTETE) for j, h in enumerate(f.entetes)) + "</row>"]
    for k, ligne in enumerate(f.lignes, 4):
        style = f.style_ligne(ligne) if f.style_ligne else CELLULE
        lignes.append(f'<row r="{k}">' + "".join(_cellule(f"{_colonne(j)}{k}", v, style) for j, v in enumerate(ligne)) + "</row>")
    colonnes = "".join(f'<col min="{j + 1}" max="{j + 1}" width="{w}" customWidth="1"/>' for j, w in enumerate(f.largeurs))
    fin = f"{derniere}{max(3, len(f.lignes) + 3)}"
    return (f'{_ENTETE_XML}<worksheet {_NS}>'
            '<sheetViews><sheetView workbookViewId="0"><pane ySplit="3" topLeftCell="A4" activePane="bottomLeft" state="frozen"/>'
            f'</sheetView></sheetViews><cols>{colonnes}</cols><sheetData>{"".join(lignes)}</sheetData>'
            f'<autoFilter ref="A3:{fin}"/><mergeCells count="2"><mergeCell ref="A1:{derniere}1"/>'
            f'<mergeCell ref="A2:{derniere}2"/></mergeCells></worksheet>')


def _styles() -> str:
    remplissages = "".join(f'<fill><patternFill patternType="solid"><fgColor rgb="FF{c}"/></patternFill></fill>'
                           for c in ("1F4E79", "E2F0D9", "FFF2CC", "F8D7DA"))

    def xf(police: int, remplissage: int, bordure: int) -> str:
        return (f'<xf numFmtId="0" fontId="{police}" fillId="{remplissage}" borderId="{bordure}" applyFont="1" '
                'applyFill="1" applyBorder="1"><alignment vertical="top" wrapText="1"/></xf>')

    trait = '<{0} style="thin"><color rgb="FFD9DFE6"/></{0}>'
    return (f'{_ENTETE_XML}<styleSheet {_NS}><fonts count="4">'
            '<font><sz val="10"/><name val="Arial"/></font>'
            '<font><b/><sz val="14"/><color rgb="FF1F4E79"/><name val="Arial"/></font>'
            '<font><i/><sz val="9"/><color rgb="FF566273"/><name val="Arial"/></font>'
            '<font><b/><sz val="10"/><color rgb="FFFFFFFF"/><name val="Arial"/></font></fonts>'
            f'<fills count="6"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>{remplissages}</fills>'
            '<borders count="2"><border/><border>' + "".join(trait.format(c) for c in ("left", "right", "top", "bottom")) + '</border></borders>'
            '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
            # NORMAL, TITRE, NOTE, ENTETE, CELLULE, VERT, JAUNE, ROUGE
            f'<cellXfs count="8">{xf(0, 0, 0)}{xf(1, 0, 0)}{xf(2, 0, 0)}{xf(3, 2, 1)}{xf(0, 0, 1)}{xf(0, 3, 1)}{xf(0, 4, 1)}{xf(0, 5, 1)}</cellXfs>'
            '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')


def classeur(feuilles: Sequence[Feuille]) -> bytes:
    """Contenu binaire d'un fichier .xlsx contenant les feuilles données."""
    n = len(feuilles)
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
                   f'{_ENTETE_XML}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   f'<Override PartName="/xl/workbook.xml" ContentType="{_TYPE}.sheet.main+xml"/>'
                   f'<Override PartName="/xl/styles.xml" ContentType="{_TYPE}.styles+xml"/>'
                   + "".join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="{_TYPE}.worksheet+xml"/>'
                             for i in range(1, n + 1)) + "</Types>")
        z.writestr("_rels/.rels",
                   f'{_ENTETE_XML}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   f'<Relationship Id="rId1" Type="{_REL}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr("xl/workbook.xml",
                   f'{_ENTETE_XML}<workbook {_NS}><sheets>'
                   + "".join(f'<sheet name="{escape(_nom_feuille(f.nom), {chr(34): "&quot;"})}" sheetId="{i}" r:id="rId{i}"/>'
                             for i, f in enumerate(feuilles, 1)) + "</sheets></workbook>")
        z.writestr("xl/_rels/workbook.xml.rels",
                   f'{_ENTETE_XML}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   + "".join(f'<Relationship Id="rId{i}" Type="{_REL}/worksheet" Target="worksheets/sheet{i}.xml"/>'
                             for i in range(1, n + 1))
                   + f'<Relationship Id="rId{n + 1}" Type="{_REL}/styles" Target="styles.xml"/></Relationships>')
        z.writestr("xl/styles.xml", _styles())
        for i, f in enumerate(feuilles, 1):
            z.writestr(f"xl/worksheets/sheet{i}.xml", _feuille_xml(f))
    return tampon.getvalue()
