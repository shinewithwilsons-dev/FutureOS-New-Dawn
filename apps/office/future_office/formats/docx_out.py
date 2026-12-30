# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Writes what is in Future Write as a Word document (.docx)."""
from __future__ import annotations

import datetime as _dt
import re
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

from PySide6.QtCore import QBuffer, QIODevice, Qt, QUrl
from PySide6.QtGui import QImage, QTextCursor, QTextDocument, QTextFormat, QTextLength, QTextListFormat, QTextTable

from .. import track

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
HEAD = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<w:%s xmlns:w="{W}" xmlns:r="{R}" '
        'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">')
STYLE_PROP = QTextFormat.UserProperty + 1
PX = 15                 # twentieths of a point in a pixel at 96 dpi
BAD = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufdd0-\ufdef\ufffe\uffff\ud800-\udfff]")
FMT = {QTextListFormat.ListDecimal: "decimal", QTextListFormat.ListLowerAlpha: "lowerLetter", QTextListFormat.ListUpperAlpha: "upperLetter",
       QTextListFormat.ListLowerRoman: "lowerRoman", QTextListFormat.ListUpperRoman: "upperRoman"}
BULLET = {QTextListFormat.ListCircle: "\u25cb", QTextListFormat.ListSquare: "\u25aa"}
STYLES = {"Heading 1": ("Heading1", 16, "2F5496", 12, 4, 0), "Heading 2": ("Heading2", 13, "2F5496", 6, 2, 1), "Heading 3": ("Heading3", 12, "1F3763", 4, 2, 2),
          "Heading 4": ("Heading4", 11, "2F5496", 4, 2, 3), "Heading 5": ("Heading5", 11, "2F5496", 4, 2, 4), "Heading 6": ("Heading6", 11, "1F3763", 4, 2, 5),
          "Title": ("Title", 28, "000000", 0, 6, None), "Subtitle": ("Subtitle", 13, "5A5A5A", 0, 8, None), "Quote": ("Quote", 11, "404040", 10, 10, None),
          "No Spacing": ("NoSpacing", 11, "", 0, 0, None)}


def clean(s: str) -> str:
    return escape(BAD.sub("", s))


class Writer:
    def __init__(self, doc: QTextDocument, author: str) -> None:
        self.doc, self.author = doc, author
        self.now = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.rels: list[tuple[str, str, str, bool]] = []        # id, kind, target, external
        self.media: dict[str, bytes] = {}
        self.pics: dict[str, str] = {}
        self.lists: dict[int, int] = {}
        self.nums: list[QTextListFormat] = []
        self.comments: list[tuple[str, str]] = []
        self.n = 0
        f = doc.defaultFont()
        self.font, self.size = f.family() or "Carlito", f.pointSizeF() if f.pointSizeF() > 0 else 11

    def rel(self, kind: str, target: str, external: bool = False) -> str:
        for i, k, t, e in self.rels:
            if (k, t, e) == (kind, target, external):
                return i
        i = f"rId{len(self.rels) + 1}"
        self.rels.append((i, kind, target, external))
        return i

    def uid(self) -> int:
        self.n += 1
        return self.n

    # ---- runs ------------------------------------------------------------
    def rpr(self, f, head: bool) -> str:
        o = []
        fam = f.fontFamilies() or []
        fam = fam if isinstance(fam, (list, tuple)) else [fam]
        if fam and fam[0]:
            a = quoteattr(BAD.sub("", fam[0]))
            o.append(f"<w:rFonts w:ascii={a} w:hAnsi={a} w:cs={a}/>")
        if f.hasProperty(QTextFormat.FontWeight):
            o.append("<w:b/>" if f.fontWeight() >= 600 else '<w:b w:val="0"/>')
        if f.fontItalic():
            o.append("<w:i/>")
        caps = f.fontCapitalization()
        if caps.name == "AllUppercase":
            o.append("<w:caps/>")
        elif caps.name == "SmallCaps":
            o.append("<w:smallCaps/>")
        marked = f.boolProperty(track.INS) or f.boolProperty(track.DEL)
        if f.fontStrikeOut() and not f.boolProperty(track.DEL):
            o.append("<w:strike/>")
        colour = f.stringProperty(track.OLD_COLOUR) if marked else (f.foreground().color().name() if f.foreground().style() != Qt.NoBrush else "")
        if colour:
            o.append(f'<w:color w:val="{colour.lstrip("#").upper()}"/>')
        s = f.fontPointSize() or (f.intProperty(QTextFormat.FontPixelSize) * 0.75 if f.hasProperty(QTextFormat.FontPixelSize) else 0)
        if s:
            o.append(f'<w:sz w:val="{max(2, round(s * 2))}"/>')
        if f.fontUnderline() and not f.boolProperty(track.INS):
            o.append('<w:u w:val="single"/>')
        if f.background().style() != Qt.NoBrush and f.background().color().alpha():
            o.append(f'<w:shd w:val="clear" w:color="auto" w:fill="{f.background().color().name()[1:].upper()}"/>')
        v = f.verticalAlignment().name
        if v in ("AlignSuperScript", "AlignSubScript"):
            o.append(f'<w:vertAlign w:val="{"superscript" if v == "AlignSuperScript" else "subscript"}"/>')
        return f"<w:rPr>{''.join(o)}</w:rPr>" if o else ""

    @staticmethod
    def words(text: str, tag: str) -> str:
        out = []
        for piece in re.split("([\t\u2028\n])", text):
            if piece == "\t":
                out.append("<w:tab/>")
            elif piece in ("\u2028", "\n"):
                out.append("<w:br/>")
            elif piece:
                out.append(f'<w:{tag} xml:space="preserve">{clean(piece)}</w:{tag}>')
        return "".join(out)

    def fragment(self, fr, head: bool) -> str:
        f, text = fr.charFormat(), fr.text()
        if f.isImageFormat():
            return "".join(self.picture(f.toImageFormat()) for _ in range(max(1, len(text))))
        rpr = self.rpr(f, head)
        gone = f.boolProperty(track.DEL)
        run = f"<w:r>{rpr}{self.words(text.replace(chr(0xfffc), ''), 'delText' if gone else 't')}</w:r>"
        who = quoteattr(BAD.sub("", f.stringProperty(track.AUTHOR) or self.author or "Author"))
        if gone or f.boolProperty(track.INS):
            run = f'<w:{"del" if gone else "ins"} w:id="{self.uid()}" w:author={who} w:date="{self.now}">{run}</w:{"del" if gone else "ins"}>'
        href = f.anchorHref()
        if f.isAnchor() and href:
            if href.startswith("#"):
                run = f"<w:hyperlink w:anchor={quoteattr(href[1:])}>{run}</w:hyperlink>"
            else:
                run = f'<w:hyperlink r:id="{self.rel("hyperlink", href, True)}">{run}</w:hyperlink>'
        for name in f.anchorNames() if f.isAnchor() else ():
            i = self.uid()
            run = f'<w:bookmarkStart w:id="{i}" w:name={quoteattr(name[:40])}/><w:bookmarkEnd w:id="{i}"/>' + run
        tip = f.toolTip()
        if tip:
            who, _, said = tip.partition(": ") if ": " in tip else (self.author, "", tip)
            i = len(self.comments)
            self.comments.append((who or "Author", said))
            run = f'<w:commentRangeStart w:id="{i}"/>{run}<w:commentRangeEnd w:id="{i}"/><w:r><w:commentReference w:id="{i}"/></w:r>'
        return run

    def picture(self, f) -> str:
        name = f.name()
        if name not in self.pics:
            r = self.doc.resource(QTextDocument.ImageResource, QUrl(name))
            img = r if isinstance(r, QImage) else r.toImage() if hasattr(r, "toImage") else QImage.fromData(r) if r else QImage()
            if img.isNull():
                self.pics[name] = ""
            else:
                b = QBuffer(); b.open(QIODevice.WriteOnly); img.save(b, "PNG")
                file = f"image{len(self.media) + 1}.png"
                self.media[file] = bytes(b.data())
                self.pics[name] = self.rel("image", f"media/{file}")
                self.__dict__.setdefault("sizes", {})[name] = (img.width(), img.height())
        i = self.pics[name]
        if not i:
            return ""
        iw, ih = self.sizes[name]
        w, h = f.width(), f.height()
        if w <= 0 and h <= 0:
            w, h = iw, ih
        elif w <= 0:
            w = iw * h / max(1, ih)
        elif h <= 0:
            h = ih * w / max(1, iw)
        cx, cy, u = round(w * 9525), round(h * 9525), self.uid()
        return (f'<w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="{cx}" cy="{cy}"/><wp:docPr id="{u}" name="Picture {u}"/>'
                '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic>'
                f'<pic:nvPicPr><pic:cNvPr id="{u}" name="Picture {u}"/><pic:cNvPicPr/></pic:nvPicPr><pic:blipFill><a:blip r:embed="{i}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
                f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
                '</pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r>')

    # ---- paragraphs ------------------------------------------------------
    def paragraph(self, b) -> str:
        f, o = b.blockFormat(), []
        name = f.property(STYLE_PROP)
        if f.headingLevel():
            name = f"Heading {min(6, f.headingLevel())}"
        if name in STYLES:
            o.append(f'<w:pStyle w:val="{STYLES[name][0]}"/>')
        if f.pageBreakPolicy() & QTextFormat.PageBreak_AlwaysBefore:
            o.append("<w:pageBreakBefore/>")
        lst = b.textList()
        if lst is not None:
            k = lst.objectIndex()
            if k not in self.lists:
                self.nums.append(lst.format())
                self.lists[k] = len(self.nums)
            o.append(f'<w:numPr><w:ilvl w:val="{min(8, max(0, lst.format().indent() - 1))}"/><w:numId w:val="{self.lists[k]}"/></w:numPr>')
        if f.hasProperty(QTextFormat.BlockTrailingHorizontalRulerWidth):
            o.append('<w:pBdr><w:bottom w:val="single" w:sz="6" w:space="1" w:color="auto"/></w:pBdr>')
        if f.background().style() != Qt.NoBrush:
            o.append(f'<w:shd w:val="clear" w:color="auto" w:fill="{f.background().color().name()[1:].upper()}"/>')
        rtl = f.layoutDirection() == Qt.RightToLeft
        if rtl:
            o.append("<w:bidi/>")
        sp = f' w:before="{round(f.topMargin() * PX)}" w:after="{round(f.bottomMargin() * PX)}"'
        if f.lineHeightType() == 1 and f.lineHeight():
            sp += f' w:line="{round(f.lineHeight() * 2.4)}" w:lineRule="auto"'
        elif f.lineHeightType() in (2, 3) and f.lineHeight():
            sp += f' w:line="{round(f.lineHeight() * PX)}" w:lineRule="{"exact" if f.lineHeightType() == 2 else "atLeast"}"'
        o.append(f"<w:spacing{sp}/>")
        left = f.leftMargin() + (0 if lst is not None else f.indent() * self.doc.indentWidth())
        if lst is None and (left or f.rightMargin() or f.textIndent()):
            t = f.textIndent()
            o.append(f'<w:ind w:left="{round(left * PX)}" w:right="{round(f.rightMargin() * PX)}"'
                     + (f' w:hanging="{round(-t * PX)}"' if t < 0 else f' w:firstLine="{round(t * PX)}"') + "/>")
        al = f.alignment()
        jc = "center" if al & Qt.AlignHCenter else "right" if al & Qt.AlignRight else "both" if al & Qt.AlignJustify else ""
        if jc:
            o.append(f'<w:jc w:val="{jc}"/>')
        runs, it = [], b.begin()
        while not it.atEnd():
            if it.fragment().isValid():
                runs.append(self.fragment(it.fragment(), bool(f.headingLevel())))
            it += 1
        if not runs and b.charFormat().fontPointSize():
            o.append(f'<w:rPr><w:sz w:val="{round(b.charFormat().fontPointSize() * 2)}"/></w:rPr>')
        end = '<w:p><w:r><w:br w:type="page"/></w:r></w:p>' if f.pageBreakPolicy() & QTextFormat.PageBreak_AlwaysAfter else ""
        return f"<w:p><w:pPr>{''.join(o)}</w:pPr>{''.join(runs)}</w:p>{end}"

    def frame(self, it) -> str:
        """Everything a frame (the page, a table cell) holds, in order."""
        out = []
        while not it.atEnd():
            fr = it.currentFrame()
            if isinstance(fr, QTextTable):
                out.append(self.table(fr))
            elif fr is not None:
                out.append(self.frame(fr.begin()))
            elif it.currentBlock().isValid():
                out.append(self.paragraph(it.currentBlock()))
            it += 1
        return "".join(out)

    def table(self, t: QTextTable) -> str:
        f = t.format()
        rows, cols = t.rows(), t.columns()
        room = self.room
        wl = f.width()
        total = room if wl.type() == QTextLength.VariableLength else round(wl.rawValue() * room / 100) if wl.type() == QTextLength.PercentageLength else round(wl.rawValue() * PX)
        total = max(cols * 100, total)
        cw = []
        for c in f.columnWidthConstraints():
            cw.append(c.rawValue() * total / 100 if c.type() == QTextLength.PercentageLength else c.rawValue() * PX if c.type() == QTextLength.FixedLength else 0)
        cw = (cw + [0] * cols)[:cols]
        spare = [i for i, w in enumerate(cw) if w <= 0]
        for i in spare:
            cw[i] = max(200, (total - sum(cw)) / max(1, len(spare))) if i == spare[0] else cw[spare[0]]
        line = ('w:val="single" w:sz="%d" w:space="0" w:color="%s"' % (max(2, round(f.border() * 6)), f.borderBrush().color().name()[1:].upper() if f.borderBrush().style() != Qt.NoBrush else "auto")
                if f.border() > 0 else 'w:val="nil"')
        o = [f'<w:tbl><w:tblPr><w:tblW w:w="{round(sum(cw))}" w:type="dxa"/>']
        jc = "center" if f.alignment() & Qt.AlignHCenter else "right" if f.alignment() & Qt.AlignRight else ""
        if jc:
            o.append(f'<w:jc w:val="{jc}"/>')
        o.append("<w:tblBorders>" + "".join(f"<w:{s} {line}/>" for s in ("top", "left", "bottom", "right", "insideH", "insideV")) + "</w:tblBorders>")
        pad = round(f.cellPadding() * PX)
        o.append(f'<w:tblCellMar><w:left w:w="{pad}" w:type="dxa"/><w:right w:w="{pad}" w:type="dxa"/></w:tblCellMar></w:tblPr><w:tblGrid>')
        o += [f'<w:gridCol w:w="{round(w)}"/>' for w in cw] + ["</w:tblGrid>"]
        for r in range(rows):
            o.append("<w:tr>" + ("<w:trPr><w:tblHeader/></w:trPr>" if r < f.headerRowCount() else ""))
            c = 0
            while c < cols:
                cell = t.cellAt(r, c)
                span = max(1, cell.columnSpan())
                w = round(sum(cw[c:c + span]))
                p = [f'<w:tcW w:w="{w}" w:type="dxa"/>']
                if span > 1:
                    p.append(f'<w:gridSpan w:val="{span}"/>')
                top = cell.row() == r
                if cell.rowSpan() > 1:
                    p.append('<w:vMerge w:val="restart"/>' if top else "<w:vMerge/>")
                cf = cell.format().toTableCellFormat()
                if cf.background().style() != Qt.NoBrush:
                    p.append(f'<w:shd w:val="clear" w:color="auto" w:fill="{cf.background().color().name()[1:].upper()}"/>')
                va = cf.verticalAlignment().name
                if va in ("AlignMiddle", "AlignBottom"):
                    p.append(f'<w:vAlign w:val="{"center" if va == "AlignMiddle" else "bottom"}"/>')
                body = ""
                if top:
                    keep, self.room = self.room, w
                    body = self.frame(cell.begin())
                    self.room = keep
                if not body.endswith("</w:p>"):
                    body += "<w:p/>"                 # Word insists that a cell ends with a paragraph
                o.append(f"<w:tc><w:tcPr>{''.join(p)}</w:tcPr>{body}</w:tc>")
                c = cell.column() + span
            o.append("</w:tr>")
        o.append("</w:tbl>")
        return "".join(o)

    # ---- the other parts --------------------------------------------------
    def styles(self) -> str:
        fam = quoteattr(self.font)
        o = [HEAD % "styles", f"<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii={fam} w:hAnsi={fam} w:cs={fam}/><w:sz w:val=\"{round(self.size * 2)}\"/></w:rPr></w:rPrDefault>"
             "<w:pPrDefault/></w:docDefaults>", '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>']
        for name, (sid, size, col, before, after, lvl) in STYLES.items():
            low = name.lower() if name.startswith("Heading") else name
            o.append(f'<w:style w:type="paragraph" w:styleId="{sid}"><w:name w:val="{low}"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/>'
                     f'<w:pPr>{"<w:keepNext/>" if lvl is not None else ""}<w:spacing w:before="{before * 20}" w:after="{after * 20}"/>{f"<w:outlineLvl w:val={quoteattr(str(lvl))}/>" if lvl is not None else ""}</w:pPr>'
                     f'<w:rPr>{"<w:i/>" if name == "Quote" else ""}{f"<w:color w:val={quoteattr(col)}/>" if col else ""}<w:sz w:val="{size * 2}"/></w:rPr></w:style>')
        return "".join(o) + "</w:styles>"

    def numbering(self) -> str:
        o = [HEAD % "numbering"]
        for i, f in enumerate(self.nums, 1):
            o.append(f'<w:abstractNum w:abstractNumId="{i}"><w:multiLevelType w:val="hybridMultilevel"/>')
            for lv in range(9):
                kind = FMT.get(f.style())
                text = f"{f.numberPrefix()}%{lv + 1}{f.numberSuffix() or '.'}" if kind else BULLET.get(f.style(), "\u2022")
                start = f.start() if hasattr(f, "start") and f.start() > 0 else 1
                o.append(f'<w:lvl w:ilvl="{lv}"><w:start w:val="{start}"/><w:numFmt w:val="{kind or "bullet"}"/><w:lvlText w:val={quoteattr(clean(text))}/><w:lvlJc w:val="left"/>'
                         f'<w:pPr><w:ind w:left="{720 * (lv + 1)}" w:hanging="360"/></w:pPr></w:lvl>')
            o.append("</w:abstractNum>")
        o += [f'<w:num w:numId="{i}"><w:abstractNumId w:val="{i}"/></w:num>' for i in range(1, len(self.nums) + 1)]
        return "".join(o) + "</w:numbering>"

    def band(self, tag: str, text: str, title: str) -> str:
        """A header or footer: left | centre | right, with {page}, {pages}, {date} and {title}."""
        parts = (text.split("|") + ["", ""])[:3] if "|" in text else ["", text, ""]
        o = []
        for i, part in enumerate(parts):
            if i:
                o.append("<w:r><w:tab/></w:r>")
            for bit in re.split(r"(\{page\}|\{pages\}|\{date\}|\{title\})", part.strip()):
                field = {"{page}": "PAGE", "{pages}": "NUMPAGES", "{date}": 'DATE \\@ "d MMMM yyyy"'}.get(bit)
                if field:
                    o.append(f"<w:fldSimple w:instr={quoteattr(' ' + field + ' ')}><w:r><w:t>1</w:t></w:r></w:fldSimple>")
                elif bit:
                    o.append(f'<w:r><w:t xml:space="preserve">{clean(title if bit == "{title}" else bit)}</w:t></w:r>')
        return (HEAD % tag + f'<w:p><w:pPr><w:tabs><w:tab w:val="center" w:pos="{self.room // 2}"/><w:tab w:val="right" w:pos="{self.room}"/></w:tabs></w:pPr>{"".join(o)}</w:p></w:{tag}>')

    def write(self, path: Path, w_mm: float, h_mm: float, margin_mm: float, header: str, footer: str, title: str) -> None:
        tw = lambda mm: round(mm * 56.6929)
        self.room = tw(w_mm - 2 * margin_mm)
        body = self.frame(self.doc.rootFrame().begin())
        parts = {}
        sect = ""
        for tag, short, text in (("header", "hdr", header), ("footer", "ftr", footer)):
            if text:
                parts[f"word/{tag}1.xml"] = self.band(short, text, title)
                sect += f'<w:{tag}Reference w:type="default" r:id="{self.rel(tag, tag + "1.xml")}"/>'
        land = ' w:orient="landscape"' if w_mm > h_mm else ""
        m = tw(margin_mm)
        sect += (f'<w:pgSz w:w="{tw(w_mm)}" w:h="{tw(h_mm)}"{land}/><w:pgMar w:top="{m}" w:right="{m}" w:bottom="{m}" w:left="{m}" w:header="{min(709, m // 2)}" w:footer="{min(709, m // 2)}" w:gutter="0"/>')
        if not body.endswith("</w:p>"):
            body += "<w:p/>"
        parts["word/document.xml"] = HEAD % "document" + f"<w:body>{body}<w:sectPr>{sect}</w:sectPr></w:body></w:document>"
        parts["word/styles.xml"] = self.styles()
        self.rel("styles", "styles.xml")
        if self.nums:
            parts["word/numbering.xml"] = self.numbering()
            self.rel("numbering", "numbering.xml")
        if self.comments:
            parts["word/comments.xml"] = HEAD % "comments" + "".join(
                f'<w:comment w:id="{i}" w:author={quoteattr(BAD.sub("", who))} w:date="{self.now}"><w:p><w:r><w:t xml:space="preserve">{clean(said)}</w:t></w:r></w:p></w:comment>'
                for i, (who, said) in enumerate(self.comments)) + "</w:comments>"
            self.rel("comments", "comments.xml")
        base = "application/vnd.openxmlformats-officedocument.wordprocessingml."
        kinds = {"document": "document.main", "styles": "styles", "numbering": "numbering", "comments": "comments", "header1": "header", "footer1": "footer"}
        xml = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        relx = "http://schemas.openxmlformats.org/package/2006/relationships"
        parts["[Content_Types].xml"] = (xml + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                                        '<Default Extension="xml" ContentType="application/xml"/><Default Extension="png" ContentType="image/png"/>'
                                        '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
                                        + "".join(f'<Override PartName="/{n}" ContentType="{base}{kinds[n[5:-4]]}+xml"/>' for n in parts) + "</Types>")
        parts["_rels/.rels"] = (xml + f'<Relationships xmlns="{relx}"><Relationship Id="rId1" Type="{R}/officeDocument" Target="word/document.xml"/>'
                                '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/></Relationships>')
        parts["word/_rels/document.xml.rels"] = (xml + f'<Relationships xmlns="{relx}">' + "".join(
            f'<Relationship Id="{i}" Type="{R}/{k}" Target={quoteattr(BAD.sub("", t))}{" TargetMode=" + quoteattr("External") if e else ""}/>' for i, k, t, e in self.rels) + "</Relationships>")
        parts["docProps/core.xml"] = (xml + '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" '
                                      'xmlns:dcterms="http://purl.org/dc/terms/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
                                      f'<dc:title>{clean(title)}</dc:title><dc:creator>{clean(self.author)}</dc:creator><dcterms:modified xsi:type="dcterms:W3CDTF">{self.now}</dcterms:modified></cp:coreProperties>')
        path = Path(path)
        tmp = path.with_name(path.name + ".tmp")
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for n in ["[Content_Types].xml"] + [n for n in parts if n != "[Content_Types].xml"]:
                z.writestr(n, parts[n])
            for n, d in self.media.items():
                z.writestr(f"word/media/{n}", d, compress_type=zipfile.ZIP_STORED)
        tmp.replace(path)


def write(doc: QTextDocument, path, w_mm: float = 210, h_mm: float = 297, margin_mm: float = 25.4, header: str = "", footer: str = "", title: str = "", author: str = "") -> None:
    Writer(doc, author).write(Path(path), w_mm, h_mm, margin_mm, header, footer, title)
