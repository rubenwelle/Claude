// Zet gebruikershandleiding.md om naar Word (.docx).
// Gebruik: node build-docx.js [uitvoer.docx]   (npm-pakket "docx" nodig)
// Ondersteunt alleen wat de handleiding gebruikt: koppen, alinea's, lijsten, tabellen, codeblokken,
// citaten, afbeeldingen en **vet** / `code` in de tekst.
const fs = require('fs');
const path = require('path');
const {
  Document, Packer, Paragraph, TextRun, HeadingLevel, ImageRun, Table, TableRow, TableCell, WidthType,
  ShadingType, BorderStyle, LevelFormat, AlignmentType, TableOfContents, Footer, PageNumber, PageBreak,
} = require('docx');

const DIR = __dirname;
const OUT = process.argv[2] || path.join(DIR, 'Gebruikershandleiding_CIS_M365_audit.docx');
const md = fs.readFileSync(path.join(DIR, 'gebruikershandleiding.md'), 'utf8').split('\n');
const FONT = 'Calibri', MONO = 'Consolas';
const PAGE_W = 11906, MARGIN = 1134, TEXT_W = PAGE_W - 2 * MARGIN; // A4, 2 cm marges

function runs(text, base = {}) {
  const out = [];
  const re = /(\*\*[^*]+\*\*|`[^`]+`)/g;
  let last = 0, m;
  text = text.replace(/\\\|/g, '|');
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(new TextRun({ text: text.slice(last, m.index), ...base }));
    const t = m[0];
    if (t.startsWith('**')) out.push(new TextRun({ text: t.slice(2, -2), bold: true, ...base }));
    else out.push(new TextRun({ text: t.slice(1, -1), font: MONO, size: 19, ...base }));
    last = m.index + t.length;
  }
  if (last < text.length) out.push(new TextRun({ text: text.slice(last), ...base }));
  return out;
}

function pngSize(file) {
  const b = fs.readFileSync(file);
  return { w: b.readUInt32BE(16), h: b.readUInt32BE(20) };
}

const border = { style: BorderStyle.SINGLE, size: 4, color: 'BFC5CE' };
const borders = { top: border, bottom: border, left: border, right: border };

function table(rows) {
  const cells = rows.map(r => r.replace(/^\||\|$/g, '').split(/(?<!\\)\|/).map(c => c.trim()));
  const head = cells[0], body = cells.slice(2);
  const n = head.length;
  // Eerste kolom smaller bij tabellen met 2 kolommen
  const widths = n === 2 ? [Math.round(TEXT_W * 0.38), TEXT_W - Math.round(TEXT_W * 0.38)]
    : n === 3 ? [Math.round(TEXT_W * 0.24), Math.round(TEXT_W * 0.52), TEXT_W - Math.round(TEXT_W * 0.24) - Math.round(TEXT_W * 0.52)]
    : Array(n).fill(Math.floor(TEXT_W / n));
  const mk = (r, hdr) => new TableRow({
    tableHeader: hdr,
    cantSplit: true,
    children: r.map((c, i) => new TableCell({
      width: { size: widths[i], type: WidthType.DXA }, borders,
      margins: { top: 60, bottom: 60, left: 100, right: 100 },
      shading: hdr ? { type: ShadingType.CLEAR, fill: '1F3864', color: 'auto' } : undefined,
      children: [new Paragraph({ spacing: { after: 0 }, children: runs(c, hdr ? { bold: true, color: 'FFFFFF', size: 20 } : { size: 20 }) })],
    })),
  });
  return new Table({ width: { size: TEXT_W, type: WidthType.DXA }, columnWidths: widths, rows: [mk(head, true), ...body.map(r => mk(r, false))] });
}

const children = [];
let title = '';
let numInstance = 1;
for (let i = 0; i < md.length; i++) {
  const line = md[i];
  if (!line.trim()) continue;
  if (line.startsWith('# ')) { title = line.slice(2); continue; }
  if (line.startsWith('## ')) {
    const t = line.slice(3);
    if (/^[1-9]/.test(t)) children.push(new Paragraph({ children: [new PageBreak()] }));
    children.push(new Paragraph({ heading: HeadingLevel.HEADING_1, children: [new TextRun(t)] }));
    continue;
  }
  if (line.startsWith('### ')) { children.push(new Paragraph({ heading: HeadingLevel.HEADING_2, children: [new TextRun(line.slice(4))] })); continue; }
  if (line.startsWith('```')) {
    const code = [];
    for (i++; i < md.length && !md[i].startsWith('```'); i++) code.push(md[i]);
    code.forEach((c, k) => children.push(new Paragraph({
      shading: { type: ShadingType.CLEAR, fill: 'F2F2F2', color: 'auto' },
      spacing: { after: k === code.length - 1 ? 160 : 0, line: 240 },
      indent: { left: 120, right: 120 },
      children: [new TextRun({ text: c, font: MONO, size: 17 })],
    })));
    continue;
  }
  if (line.startsWith('|')) {
    const rows = [];
    for (; i < md.length && md[i].startsWith('|'); i++) rows.push(md[i]);
    i--;
    children.push(table(rows));
    children.push(new Paragraph({ spacing: { after: 120 }, children: [] }));
    continue;
  }
  const img = line.match(/^!\[(.*)\]\((.*)\)$/);
  if (img) {
    const file = path.join(DIR, img[2]);
    const { w, h } = pngSize(file);
    const maxW = 620, maxH = 760; // pixels op 96 dpi binnen de tekstbreedte
    let dw = Math.min(maxW, w / 2), dh = dw * h / w;
    if (dh > maxH) { dh = maxH; dw = dh * w / h; }
    children.push(new Paragraph({ alignment: AlignmentType.CENTER, keepNext: true, spacing: { before: 120, after: 40, line: 240, lineRule: 'auto' },
      children: [new ImageRun({ type: 'png', data: fs.readFileSync(file), transformation: { width: Math.round(dw), height: Math.round(dh) } })] }));
    children.push(new Paragraph({ alignment: AlignmentType.CENTER, spacing: { after: 200 },
      children: [new TextRun({ text: img[1], italics: true, size: 18, color: '595959' })] }));
    continue;
  }
  if (line.startsWith('> ')) {
    children.push(new Paragraph({ indent: { left: 567 }, border: { left: { style: BorderStyle.SINGLE, size: 12, color: '1F3864', space: 8 } },
      children: runs(line.slice(2), { italics: true }) }));
    continue;
  }
  let m;
  if ((m = line.match(/^- (.*)/))) { children.push(new Paragraph({ numbering: { reference: 'bullets', level: 0 }, children: runs(m[1]) })); continue; }
  if ((m = line.match(/^(\d+)\. (.*)/))) {
    children.push(new Paragraph({ numbering: { reference: 'numbers', level: 0, instance: numInstance }, children: runs(m[2]) }));
    if (!(md[i + 1] || '').match(/^\d+\. /)) numInstance++;
    continue;
  }
  children.push(new Paragraph({ children: runs(line) }));
}

function build() {
  const doc = new Document({
    creator: 'CIS M365 audit-tool',
    title,
    styles: {
      default: { document: { run: { font: FONT, size: 22 }, paragraph: { spacing: { after: 120, line: 276, lineRule: 'auto' } } } },
      paragraphStyles: [
        { id: 'Title', name: 'Title', basedOn: 'Normal', run: { font: FONT, size: 52, bold: true, color: '1F3864' }, paragraph: { spacing: { before: 2400, after: 240 }, keepNext: true } },
        { id: 'Heading1', name: 'Heading 1', basedOn: 'Normal', next: 'Normal', quickFormat: true, run: { font: FONT, size: 32, bold: true, color: '1F3864' }, paragraph: { spacing: { before: 240, after: 160 }, keepNext: true, outlineLevel: 0 } },
        { id: 'Heading2', name: 'Heading 2', basedOn: 'Normal', next: 'Normal', quickFormat: true, run: { font: FONT, size: 26, bold: true, color: '2E5597' }, paragraph: { spacing: { before: 280, after: 120 }, keepNext: true, outlineLevel: 1 } },
      ],
    },
    numbering: { config: [
      { reference: 'bullets', levels: [{ level: 0, format: LevelFormat.BULLET, text: '•', alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 567, hanging: 283 } } } }] },
      { reference: 'numbers', levels: [{ level: 0, format: LevelFormat.DECIMAL, text: '%1.', alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 567, hanging: 283 } } } }] },
    ] },
    features: { updateFields: true },
    sections: [{
      properties: { page: { size: { width: PAGE_W, height: 16838 }, margin: { top: MARGIN, bottom: MARGIN, left: MARGIN, right: MARGIN } } },
      footers: { default: new Footer({ children: [new Paragraph({ alignment: AlignmentType.RIGHT, children: [
        new TextRun({ text: `${title} · pagina `, size: 16, color: '808080' }), new TextRun({ children: [PageNumber.CURRENT], size: 16, color: '808080' })] })] }) },
      children: [
        new Paragraph({ heading: HeadingLevel.TITLE, children: [new TextRun(title)] }),
        new Paragraph({ children: [new TextRun({ text: 'Ophalen met PowerShell, uploaden in de webapp, beoordelen en exporteren', size: 28, color: '595959' })] }),
        new Paragraph({ spacing: { before: 480 }, children: [new TextRun({ text: `Versie ${new Date().toISOString().slice(0, 10)}`, color: '595959' })] }),
        new Paragraph({ children: [new PageBreak()] }),
        new Paragraph({ heading: HeadingLevel.HEADING_1, children: [new TextRun('Inhoud')] }),
        new TableOfContents('Inhoud', { hyperlink: true, headingStyleRange: '1-2' }),
        ...children,
      ],
    }],
  });
  return Packer.toBuffer(doc).then(buf => { fs.writeFileSync(OUT, buf); console.log(OUT); });
}

build();
