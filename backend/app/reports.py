"""Geração de relatórios CSV, XLSX e PDF.

Os dados chegam já filtrados pela mesma consulta (e pelo mesmo RLS) das telas.
Todo relatório traz cabeçalho com eleição, filtros, UF do escopo, fonte e data de atualização.
"""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Sequence

FONTE_TSE = "Tribunal Superior Eleitoral - Portal de Dados Abertos (dadosabertos.tse.jus.br)"


@dataclass
class Relatorio:
    titulo: str
    colunas: Sequence[tuple[str, str]]            # (chave, rótulo)
    linhas: Sequence[dict[str, Any]]
    metadados: dict[str, Any] = field(default_factory=dict)

    def cabecalho(self) -> list[tuple[str, str]]:
        meta = [("Relatório", self.titulo)]
        meta += [(k, "" if v is None else str(v)) for k, v in self.metadados.items()]
        meta.append(("Fonte", FONTE_TSE))
        meta.append(("Gerado em (UTC)", datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")))
        return meta


def _valor(v: Any) -> Any:
    if v is None:
        return ""
    if hasattr(v, "is_finite"):  # Decimal
        return float(v)
    return v


def para_csv(rel: Relatorio) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";", lineterminator="\n")
    for k, v in rel.cabecalho():
        w.writerow([f"# {k}", v])
    w.writerow([])
    w.writerow([rot for _, rot in rel.colunas])
    for linha in rel.linhas:
        w.writerow([_valor(linha.get(k)) for k, _ in rel.colunas])
    return ("﻿" + buf.getvalue()).encode("utf-8")  # BOM: abre corretamente no Excel


def para_xlsx(rel: Relatorio) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = "Dados"
    linha = 1
    for k, v in rel.cabecalho():
        ws.cell(row=linha, column=1, value=k).font = Font(bold=True)
        ws.cell(row=linha, column=2, value=v)
        linha += 1
    linha += 1
    for i, (_, rot) in enumerate(rel.colunas, start=1):
        ws.cell(row=linha, column=i, value=rot).font = Font(bold=True)
    for dado in rel.linhas:
        linha += 1
        for i, (k, _) in enumerate(rel.colunas, start=1):
            ws.cell(row=linha, column=i, value=_valor(dado.get(k)))
    for i in range(1, len(rel.colunas) + 1):
        ws.column_dimensions[get_column_letter(i)].width = 20
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def para_pdf(rel: Relatorio) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    out = io.BytesIO()
    doc = SimpleDocTemplate(out, pagesize=landscape(A4), leftMargin=24, rightMargin=24,
                            topMargin=24, bottomMargin=24, title=rel.titulo)
    estilos = getSampleStyleSheet()
    corpo = [Paragraph(_esc(rel.titulo), estilos["Title"])]
    for k, v in rel.cabecalho()[1:]:
        corpo.append(Paragraph(f"<b>{_esc(k)}:</b> {_esc(v)}", estilos["Normal"]))
    corpo.append(Spacer(1, 10))
    dados = [[rot for _, rot in rel.colunas]]
    for linha in rel.linhas:
        dados.append([_fmt(_valor(linha.get(k))) for k, _ in rel.colunas])
    if len(dados) == 1:
        corpo.append(Paragraph("Nenhum registro para os filtros informados.", estilos["Normal"]))
    else:
        t = Table(dados, repeatRows=1)
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f3a5f")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f2f5f9")]),
        ]))
        corpo.append(t)
    doc.build(corpo)
    return out.getvalue()


def _esc(s: Any) -> str:
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _fmt(v: Any) -> str:
    if isinstance(v, bool):
        return "sim" if v else "não"
    if isinstance(v, int):
        return f"{v:,}".replace(",", ".")
    if isinstance(v, float):
        return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return str(v)


FORMATOS = {
    "csv": ("text/csv; charset=utf-8", para_csv),
    "xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", para_xlsx),
    "pdf": ("application/pdf", para_pdf),
}
