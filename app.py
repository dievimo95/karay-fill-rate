from __future__ import annotations

import hashlib
import hmac
import io
import json
import os
import re
import unicodedata
from difflib import SequenceMatcher
from datetime import date, datetime
from pathlib import Path
from typing import Iterable

import pandas as pd
import pdfplumber
import streamlit as st
from sqlalchemy import (
    Column, Date as SQLDate, DateTime, Float, ForeignKey, Index, Integer,
    MetaData, String, Table, Text, UniqueConstraint, create_engine, delete,
    insert, select, text as sql_text, update,
)


APP_DIR = Path(__file__).resolve().parent
DB_PATH = APP_DIR / "fillrate.db"
BUSINESS_LINES = ["Karay", "Lácteos El Pino"]

metadata = MetaData()
cargas_table = Table(
    "cargas", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("fecha", DateTime, nullable=False),
    Column("cliente", String(200), nullable=False, default=""),
    Column("linea_negocio", String(80), nullable=False, default="Karay"),
    Column("usuario", String(120), nullable=False, default=""),
    Column("fill_rate", Float, nullable=False),
    Column("venta_potencial", Float, nullable=False),
    Column("venta_facturada", Float, nullable=False),
    Column("venta_perdida", Float, nullable=False),
    Column("unidades_pedidas", Float, nullable=False),
    Column("unidades_facturadas", Float, nullable=False),
    Column("pedidos_archivos", Integer, nullable=False),
    Column("facturas_archivos", Integer, nullable=False),
    Column("nombres_pedidos", Text, nullable=False, default="[]"),
    Column("nombres_facturas", Text, nullable=False, default="[]"),
    Column("fingerprint", String(64), nullable=False, unique=True),
)
detalle_table = Table(
    "detalle_fillrate", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("carga_id", Integer, ForeignKey("cargas.id", ondelete="CASCADE"), nullable=False),
    Column("oc", String(40), nullable=False, default=""),
    Column("codigo", String(40), nullable=False, default=""),
    Column("producto", Text, nullable=False, default=""),
    Column("pedidas", Float, nullable=False),
    Column("facturadas", Float, nullable=False),
    Column("pendientes", Float, nullable=False),
    Column("precio_unitario", Float, nullable=False),
    Column("venta_potencial", Float, nullable=False),
    Column("venta_facturada", Float, nullable=False),
    Column("venta_perdida", Float, nullable=False),
    Column("fill_rate", Float, nullable=False),
    Column("no_enviado_planta", Float, nullable=False, default=0),
    Column("fecha_oc", SQLDate, nullable=True),
    Column("excluido_fillrate", Integer, nullable=False, default=0, server_default="0"),
)
Index("idx_detalle_carga", detalle_table.c.carga_id)
Index("idx_detalle_oc", detalle_table.c.oc)
Index("idx_cargas_fecha", cargas_table.c.fecha)

forecast_table = Table(
    "forecast", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("periodo", String(80), nullable=False, unique=True),
    Column("archivo", String(255), nullable=False, default=""),
    Column("actualizado", DateTime, nullable=False),
)
forecast_detalle_table = Table(
    "forecast_detalle", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("forecast_id", Integer, ForeignKey("forecast.id", ondelete="CASCADE"), nullable=False),
    Column("codigo_interno", String(20), nullable=False),
    Column("ean", String(20), nullable=False, default=""),
    Column("producto", Text, nullable=False, default=""),
    Column("unidades", Float, nullable=False),
    UniqueConstraint("forecast_id", "codigo_interno", name="uq_forecast_producto"),
)
forecast_diario_table = Table(
    "forecast_diario", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("forecast_id", Integer, ForeignKey("forecast.id", ondelete="CASCADE"), nullable=False),
    Column("fecha", SQLDate, nullable=False),
    Column("codigo_interno", String(20), nullable=False),
    Column("unidades", Float, nullable=False),
    UniqueConstraint("forecast_id", "fecha", "codigo_interno", name="uq_forecast_diario_sku"),
)
produccion_table = Table(
    "produccion", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("periodo", String(80), nullable=False, unique=True),
    Column("archivo", String(255), nullable=False, default=""),
    Column("actualizado", DateTime, nullable=False),
)
produccion_detalle_table = Table(
    "produccion_detalle", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("produccion_id", Integer, ForeignKey("produccion.id", ondelete="CASCADE"), nullable=False),
    Column("codigo_interno", String(20), nullable=False),
    Column("ean", String(20), nullable=False, default=""),
    Column("producto", Text, nullable=False, default=""),
    Column("unidades", Float, nullable=False),
    UniqueConstraint("produccion_id", "codigo_interno", name="uq_produccion_producto"),
)
facturas_acumuladas_table = Table(
    "facturas_acumuladas", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("archivo_hash", String(64), nullable=False),
    Column("archivo", String(255), nullable=False),
    Column("linea_negocio", String(80), nullable=False, default="Karay"),
    Column("linea", Integer, nullable=False),
    Column("fecha_documento", SQLDate, nullable=False),
    Column("codigo_interno", String(20), nullable=False, default=""),
    Column("ean", String(20), nullable=False, default=""),
    Column("producto", Text, nullable=False, default=""),
    Column("unidades", Float, nullable=False),
    UniqueConstraint("archivo_hash", "linea", name="uq_factura_archivo_linea"),
)
usuarios_table = Table(
    "usuarios", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("username", String(80), nullable=False, unique=True),
    Column("nombre", String(120), nullable=False),
    Column("password_hash", String(128), nullable=False),
    Column("salt", String(64), nullable=False),
    Column("iterations", Integer, nullable=False, default=390000),
    Column("rol", String(30), nullable=False, default="operador"),
    Column("activo", Integer, nullable=False, default=1),
    Column("creado", DateTime, nullable=False),
    Column("actualizado", DateTime, nullable=False),
)
plant_actions_table = Table(
    "plant_actions", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("linea_negocio", String(80), nullable=False),
    Column("periodo", String(7), nullable=False),
    Column("sku_key", Text, nullable=False),
    Column("producto", Text, nullable=False),
    Column("ean", String(20), nullable=False, default=""),
    Column("causa", String(100), nullable=False),
    Column("responsable", String(120), nullable=False, default=""),
    Column("accion", Text, nullable=False, default=""),
    Column("fecha_solucion", SQLDate, nullable=True),
    Column("estado", String(30), nullable=False),
    Column("actualizado_por", String(120), nullable=False, default=""),
    Column("actualizado", DateTime, nullable=False),
    UniqueConstraint("linea_negocio", "periodo", "sku_key", name="uq_plant_action_period_sku"),
)

Index("idx_usuarios_username", usuarios_table.c.username)
Index("idx_forecast_periodo", forecast_table.c.periodo)
Index("idx_produccion_periodo", produccion_table.c.periodo)
Index("idx_facturas_fecha", facturas_acumuladas_table.c.fecha_documento)
Index("idx_facturas_codigo", facturas_acumuladas_table.c.codigo_interno)

DETAIL_COLUMNS = [
    "oc", "codigo", "producto", "pedidas", "facturadas", "pendientes",
    "precio_unitario", "venta_potencial", "venta_facturada", "venta_perdida", "fill_rate",
]


def secret_value(key: str, default=None):
    try:
        return st.secrets.get(key, default)
    except Exception:
        return default


@st.cache_resource
def get_engine():
    database_url = os.getenv("DATABASE_URL") or secret_value("database_url")
    if database_url:
        # Some providers still show the legacy postgres:// prefix.
        database_url = str(database_url).replace("postgres://", "postgresql+psycopg://", 1)
        if database_url.startswith("postgresql://"):
            database_url = database_url.replace("postgresql://", "postgresql+psycopg://", 1)
        return create_engine(database_url, pool_pre_ping=True)
    return create_engine(f"sqlite:///{DB_PATH}")


@st.cache_resource
def init_database() -> bool:
    """Initialize once per process; migrate only when the schema needs it."""
    from sqlalchemy import inspect
    engine = get_engine()
    with engine.begin() as db:
        if engine.dialect.name == "postgresql":
            # Serialize startup migrations across app instances.
            db.execute(sql_text("SELECT pg_advisory_xact_lock(7264182604)"))
        metadata.create_all(db)
        inspector = inspect(db)
        for table_name in ("cargas", "facturas_acumuladas"):
            columns = {col["name"] for col in inspector.get_columns(table_name)}
            if "linea_negocio" not in columns:
                db.execute(sql_text(
                    f"ALTER TABLE {table_name} ADD COLUMN linea_negocio VARCHAR(80) NOT NULL DEFAULT 'Karay'"
                ))
        columns = {col["name"] for col in inspector.get_columns("detalle_fillrate")}
        if "excluido_fillrate" not in columns:
            db.execute(sql_text("ALTER TABLE detalle_fillrate ADD COLUMN excluido_fillrate INTEGER NOT NULL DEFAULT 0"))
        if "fecha_oc" not in columns:
            db.execute(sql_text("ALTER TABLE detalle_fillrate ADD COLUMN fecha_oc DATE"))
        if "no_enviado_planta" not in columns:
            db.execute(sql_text(
                "ALTER TABLE detalle_fillrate ADD COLUMN no_enviado_planta FLOAT NOT NULL DEFAULT 0"
            ))
        if engine.dialect.name == "postgresql":
            for table_name in ("forecast", "produccion"):
                period = next(col for col in inspector.get_columns(table_name) if col["name"] == "periodo")
                length = getattr(period["type"], "length", None)
                if length is not None and length < 80:
                    db.execute(sql_text(f"ALTER TABLE {table_name} ALTER COLUMN periodo TYPE VARCHAR(80)"))
        for table_name in ("forecast", "produccion"):
            if db.execute(sql_text(
                f"SELECT 1 FROM {table_name} WHERE periodo NOT LIKE '%|%' LIMIT 1"
            )).first():
                db.execute(sql_text(
                    f"UPDATE {table_name} SET periodo = periodo || '|Karay' WHERE periodo NOT LIKE '%|%'"
                ))
    return True


def read_sql_with_retry(statement) -> pd.DataFrame:
    """Retry transient PostgreSQL deadlocks in a fresh read transaction."""
    from sqlalchemy.exc import DBAPIError
    from time import sleep
    for attempt in range(3):
        try:
            with get_engine().connect() as db:
                return pd.read_sql(statement, db)
        except DBAPIError as exc:
            state = getattr(exc.orig, "sqlstate", None) or getattr(exc.orig, "pgcode", None)
            if state not in ("40P01", "40001") or attempt == 2:
                raise
            sleep(0.2 * (2 ** attempt))


def period_key(period: str, business_line: str) -> str:
    return f"{period}|{business_line}"


def period_from_key(value: str) -> str:
    return str(value).split("|", 1)[0]


def line_from_period_key(value: str) -> str:
    parts = str(value).split("|", 1)
    return parts[1] if len(parts) == 2 else "Karay"


def normalize_number(value: object) -> float:
    text = str(value or "").strip().replace("$", "").replace(" ", "")
    if not text:
        return 0.0
    if "," in text and "." in text:
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    elif "," in text:
        # Ecuadorian invoices use a comma with 4-5 decimal places (132,0000).
        # A lone comma is therefore decimal, not a thousands separator.
        text = text.replace(",", ".")
    try:
        return float(re.sub(r"[^0-9.\-]", "", text))
    except ValueError:
        return 0.0


def clean_code(value: object) -> str:
    match = re.search(r"\d{6,14}", str(value or "").replace(" ", ""))
    return match.group(0) if match else str(value or "").strip()


def extract_pdf(uploaded_file) -> tuple[str, list[list[list[str | None]]]]:
    uploaded_file.seek(0)
    with pdfplumber.open(io.BytesIO(uploaded_file.read())) as pdf:
        texts, tables = [], []
        for page in pdf.pages:
            texts.append(page.extract_text(x_tolerance=2, y_tolerance=3) or "")
            tables.extend(page.extract_tables() or [])
    uploaded_file.seek(0)
    # Form-feed keeps page boundaries. It is harmless whitespace for the
    # existing readers and lets a multi-invoice PDF be separated correctly.
    return "\n\f\n".join(texts), tables


def find_context(text: str) -> tuple[str, str]:
    oc_patterns = [r"(?:orden\s+de\s+compra|orden|pedido|o\.?c\.?)\s*[:#Nº°-]*\s*((?:\d[ ]*){6,20})"]
    client_patterns = [r"(?:cliente|raz[oó]n\s+social)\s*[:\-]\s*([^\n]{3,80})"]
    oc = next((re.sub(r"\D", "", m.group(1)) for p in oc_patterns if (m := re.search(p, text, re.I))), "")
    cliente = next((m.group(1).strip() for p in client_patterns if (m := re.search(p, text, re.I))), "")
    if not cliente and re.search(r"corporaci[oó]n\s+favorita|supermaxi", text, re.I):
        cliente = "Corporación Favorita"
    return oc, cliente


def invoice_oc(text: str) -> str:
    """Return numeric or alphanumeric OC printed in an invoice footer."""
    explicit = re.search(
        # El Rosado prints the destination between OC and the number, for
        # example "OC GYE: 5401477656" or "OC UIO: 5401477656".
        r"\bOC(?:\s+(?:GYE|UIO))?\s*:\s*((?:[A-Z]{1,3}\s*)?\d(?:[A-Z0-9 ]{3,18}\d))",
        text,
        re.I,
    )
    if explicit:
        return re.sub(r"\s+", "", explicit.group(1)).upper()
    # Casa Deli uses the Odoo sales-order origin as its order reference.
    if re.search(r"CASA DELI", text, re.I):
        origin = re.search(r"\bOrigen\s*:\s*([A-Z]\d{4,})", text, re.I)
        if origin:
            return origin.group(1).upper()
    return find_context(text)[0]


def known_customer(text: str) -> str:
    return next((
        name for marker, name in (
            (r"CORPORACION FAVORITA|SUPERMAXI", "Corporación Favorita"),
            (r"CENTRO\s+DISTRIBUCI[ÓO]N\s+VIRTUAL\s+MSM|\bSANTA\s+MAR[ÍI]A\b", "Santa María"),
            (r"\bFARMAENLACE\b", "Farmaenlace"),
            (r"CASA DELI", "Casa Deli"),
            (r"GERARDO ORTIZ E HIJOS", "Coral / Gerardo Ortiz"),
            (r"TIENDAS INDUSTRIAL(?:ES)? ASOCIADAS|\bTIA S\.A", "Tía"),
            (r"CORPORACION EL ROSADO", "Corporación El Rosado"),
        ) if re.search(marker, text, re.I)
    ), "")


def excluded_product(row: dict | pd.Series) -> bool:
    """Products discontinued by the business and excluded from every KPI."""
    product = re.sub(r"\s+", " ", str(row.get("producto", ""))).upper()
    codes = {
        re.sub(r"\D", "", str(row.get("codigo", ""))),
        re.sub(r"\D", "", str(row.get("codigo_interno", ""))),
    }
    # Aceite de Coco 270 ml Sunshine (El Rosado).  The customer order can
    # expose either its internal reference or its article number.
    return (
        "SUNSHINE" in product
        or bool(codes & {"1140001", "01140001", "40633856", "000000000040633856"})
    )


def favorita_order_rows(text: str) -> list[dict]:
    """Read Corporacion Favorita orders: Pedida is cases and UC is units/case."""
    if "CORPORACION FAVORITA" not in text.upper() or "ORDEN COMPRA" not in text.upper():
        return []
    section_pattern = re.compile(
        r"ORDEN COMPRA[^\n:]*:\s*((?:\d[ ]*){8,20})(.*?)(?=ORDEN COMPRA[^\n:]*:|\Z)",
        re.I | re.S,
    )
    line_pattern = re.compile(
        r"^\d{2}(?P<product>.+?)\s+(?P<internal>\d{6})\s+\*?\s*"
        r"(?P<ean>\d{13})\s+(?P<uc>\d+)\s+(?P<price>\d+[.,]\d{4})"
        r"(?:\s+\d+[.,]\d+)*\s+(?P<cases>\d+)\s*$",
        re.M,
    )
    rows = []
    for section_index, section in enumerate(section_pattern.finditer(text)):
        oc = re.sub(r"\D", "", section.group(1))
        date_match = re.search(r"Fecha\s+Elabora\s*:\s*(\d{1,2})/([A-Z]{3})/(\d{4})", section.group(2), re.I)
        order_date = None
        if date_match:
            day, mon, year = date_match.groups()
            months = {m: i for i, m in enumerate("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split(), 1)}
            months.update(ENE=1, ABR=4, AGO=8, DIC=12, SET=9)
            try:
                order_date = date(int(year), months[mon.upper()], int(day))
            except (KeyError, ValueError):
                pass
        for match in line_pattern.finditer(section.group(2)):
            units_per_case = normalize_number(match.group("uc"))
            cases = normalize_number(match.group("cases"))
            rows.append({
                "oc": oc,
                "_order_section": section_index,
                "fecha_oc": order_date,
                "codigo_interno": "",
                "codigo": match.group("ean"),
                "producto": re.sub(r"\s+", " ", match.group("product")).strip(),
                "cantidad": cases * units_per_case,
                "precio": normalize_number(match.group("price")),
                "tipo": "pedido",
            })
    return rows


def farmaenlace_order_rows(text: str) -> list[dict]:
    """Read Farmaenlace's UMEP/UMB/CANT order layout."""
    if not re.search(r"\bFARMAENLACE\b", text, re.I):
        return []
    order = re.search(r"ORDEN\s+DE\s+COMPRA\s*#?\s*(\d+)", text, re.I)
    if not order:
        raise ValueError("Farmaenlace: falta número de orden.")
    n = r"\d+(?:[.,]\d+)*"
    pattern = re.compile(
        rf"^\s*(?P<ean>\d{{13}})\s+(?P<product>.+?)\s+(?P<pack>{n})\s+"
        rf"(?P<umb>[A-Z]+)\s+(?P<units>{n})\s+(?P<bonus>{n})\s+"
        rf"(?P<price>{n})\s+(?P<discount>{n})\s+(?P<discount1>{n})\s+"
        rf"(?P<discount2>{n})\s+(?P<total>{n})\s*$", re.I
    )
    lines = text.splitlines()
    rows = []
    for i, line in enumerate(lines):
        if not re.match(r"^\s*\d{13}\s", line):
            continue
        m = pattern.fullmatch(line)
        if not m:
            raise ValueError("Farmaenlace: línea de producto no reconocida.")
        units, price, total, pack, bonus = (
            normalize_number(m.group(k)) for k in ("units", "price", "total", "pack", "bonus")
        )
        if units <= 0 or pack <= 0 or bonus != 0 or abs(units * price - total) > 0.02:
            raise ValueError("Farmaenlace: cantidades, bonificación o descuentos requieren revisión.")
        product = m.group("product").strip()
        if i + 1 < len(lines) and re.match(r"^\s*FCO\s*\*", lines[i + 1], re.I):
            product += " " + lines[i + 1].strip()
        rows.append({
            "oc": order.group(1), "codigo_interno": "", "codigo": m.group("ean"),
            "producto": product, "cantidad": units, "precio": price,
            "unidades_por_caja": pack, "tipo": "pedido",
        })
    if not rows:
        raise ValueError("Farmaenlace: no se reconocieron productos.")
    return rows


def santa_maria_order_rows(text: str) -> list[dict]:
    """Santa María: boxes, U/E and total units are distinct columns."""
    if not re.search(r"CENTRO\s+DISTRIBUCI[ÓO]N\s+VIRTUAL\s+MSM|\bSANTA\s+MAR[ÍI]A\b", text, re.I):
        return []
    order_match = re.search(r"Orden\s+de\s+compra\s*[:#]?\s*(\d+)", text, re.I)
    if not order_match:
        return []
    number = r"\d+(?:[.,]\d+)*"
    pattern = re.compile(
        rf"^\s*\d+\s+(?P<ean>\d{{13}})\s+(?P<product>.+?)\s+"
        rf"(?P<boxes>{number})\s+(?P<pack>\d+)\s+(?P<units>{number})\s+"
        rf"(?P<price>{number})\s+(?P<irbp>{number})\s+(?P<total>{number})\s*$"
    )
    rows = []
    for line in text.splitlines():
        if not re.match(r"^\s*\d+\s+\d{13}\b", line):
            continue
        match = pattern.fullmatch(line)
        if not match:
            raise ValueError("Santa María: línea de producto no reconocida; revisar el PDF.")
        boxes, pack, units, price, total = (
            normalize_number(match.group(key)) for key in ("boxes", "pack", "units", "price", "total")
        )
        if pack <= 0 or units <= 0 or abs(boxes * pack - units) > 0.001 or abs(units * price - total) > 0.05:
            raise ValueError("Santa María: cantidades o valores de la OC no coinciden.")
        rows.append({
            "oc": order_match.group(1), "codigo_interno": "", "codigo": match.group("ean"),
            "producto": match.group("product").strip(), "cantidad": units, "precio": price,
            "unidades_por_caja": pack, "tipo": "pedido",
        })
    if not rows:
        raise ValueError("Santa María: no se reconocieron productos de la orden.")
    return rows


def odoo_order_rows(text: str) -> list[dict]:
    """Read customer sales orders exported from Odoo (for example S04899)."""
    has_order_header = bool(re.search(r"(?:ORDEN|ORDER)\s*#", text, re.I))
    has_product_header = bool(re.search(
        r"DESCRIP(?:CI[ÓO]N|TION)\s+(?:CANTIDAD|QUANTITY)", text, re.I
    ))
    if not has_order_header or not has_product_header:
        return []
    order_match = re.search(r"(?:Orden|Order)\s*#\s*([A-Z0-9-]+)", text, re.I)
    # Odoo's sales-order number (S04754) is the invoice Source.  When the
    # customer purchase order is printed as OC, that value must be used for
    # reconciliation with the invoice.
    oc = invoice_oc(text) or (order_match.group(1) if order_match else "")
    row_pattern = re.compile(
        r"^\[(?P<internal>[A-Z0-9]+)\]\s+(?P<body>.*?)"
        r"(?=^\[[A-Z0-9]+\]|^(?:Base imponible|Subtotal|VAT|IVA|Total)\b|\Z)",
        re.M | re.S | re.I,
    )
    qty_price = re.compile(
        r"(?P<qty>(?:\d{1,3}(?:[.,]\d{3})+|\d+)[.,]\d{4})\s+"
        r"(?:(?:Unidades|Units)\s+)?(?P<price>\d+[.,]\d{5})",
        re.I,
    )
    rows = []
    for match in row_pattern.finditer(text):
        internal = match.group("internal")
        if not internal.isdigit():
            continue
        body = re.sub(r"\s+", " ", match.group("body")).strip()
        amounts = qty_price.search(body)
        if not amounts:
            continue
        eans = re.findall(r"(?<!\d)(\d{12,13})(?!\d)", body)
        description = body[:amounts.start()].strip(" -")
        rows.append({
            "oc": oc,
            "codigo_interno": internal.zfill(8),
            "codigo": eans[-1] if eans else internal.zfill(8),
            "producto": description,
            "cantidad": normalize_number(amounts.group("qty")),
            "precio": normalize_number(amounts.group("price")),
            "tipo": "pedido",
        })
    return rows


def coral_order_rows(text: str, tables: Iterable[list[list[str | None]]]) -> list[dict]:
    """Read Gerardo Ortiz / Coral purchase orders."""
    if "GERARDO ORTIZ E HIJOS" not in text.upper():
        return []
    # The invoice uses the short document reference (BM156427/CA078886),
    # printed in the order header, rather than the numeric purchase ID.
    oc_match = re.search(r"GERARDO ORTIZ E HIJOS CIA\s+([A-Z]{2}\d+)", text, re.I)
    if not oc_match:
        oc_match = re.search(r"Ped\.\s*Compra:\s*(\d+)", text, re.I)
    oc = oc_match.group(1) if oc_match else ""
    rows = []
    for table in tables:
        if not table or "Cod.Prov" not in " ".join(str(x or "") for x in table[0]):
            continue
        for cells in table[1:]:
            if not cells or not str(cells[0] or "").strip().isdigit():
                continue
            codes = re.findall(r"\d{7,13}", str(cells[1] or ""))
            internal = next((code.zfill(8) for code in codes if len(code) <= 8), "")
            ean = next((code for code in codes if len(code) >= 12), "")
            product = re.sub(r"^[A-Z]\s*\n", "", str(cells[2] or "")).replace("\n", " ").strip()
            quantity = normalize_number(cells[4] if len(cells) > 4 else 0)
            if quantity <= 0:
                continue
            rows.append({
                "oc": oc,
                "codigo_interno": internal,
                "codigo": ean or internal,
                "producto": product,
                "cantidad": quantity,
                "precio": normalize_number(cells[5] if len(cells) > 5 else 0),
                "tipo": "pedido",
            })
    return rows


def tia_order_rows(text: str, tables: Iterable[list[list[str | None]]]) -> list[dict]:
    """Read TIA orders and use their product-homologation section for EANs."""
    if "TIENDAS INDUSTRIALES ASOCIADAS" not in text.upper():
        return []
    oc_match = re.search(r"ORDEN DE COMPRA\s*N?[º°]?\s*(\d+)", text, re.I)
    oc = oc_match.group(1) if oc_match else ""
    homologation = {}
    for line in text.splitlines():
        values = re.findall(r"(?<!\d)(\d{8,13})(?!\d)", line)
        if len(values) >= 2 and len(values[0]) == 9:
            ean = next((value for value in values[1:] if len(value) >= 12), "")
            internal = next((value.zfill(8) for value in values[1:] if len(value) == 8), "")
            homologation[values[0]] = (ean, internal)
    rows = []
    for table in tables:
        if not table:
            continue
        header_index = next((i for i, row in enumerate(table) if "CCAANNTT ((UUNNIIDD))" in str((row or [""])[0] or "")), None)
        if header_index is None:
            continue

        # TIA has changed the physical position of some columns between PDF
        # versions. The headings in these files duplicate every character
        # (for example EESSTTAADDÍÍSSTTIICCOO), so collapse those duplicates
        # and locate the fields by heading instead of relying on fixed indexes.
        def tia_heading(value: object) -> str:
            heading = re.sub(r"\s+", " ", str(value or "")).upper()
            return re.sub(r"(.)\1", r"\1", heading)

        headers = [tia_heading(cell) for cell in table[header_index]]
        quantity_index = next(
            (i for i, heading in enumerate(headers) if "CANT" in heading and "UNID" in heading), 0
        )
        product_index = next(
            (i for i, heading in enumerate(headers) if "DESCRIP" in heading), 6
        )
        statistic_index = next(
            (i for i, heading in enumerate(headers) if "ESTAD" in heading), None
        )
        price_index = next(
            (i for i, heading in enumerate(headers) if "COSTO" in heading and "UNIT" in heading), None
        )
        for cells in table[header_index + 1:]:
            if not cells:
                continue
            cells = list(cells)
            quantity_value = cells[quantity_index] if quantity_index < len(cells) else ""
            if not re.fullmatch(r"\d+(?:[.,]\d+)?", str(quantity_value or "").strip()):
                continue
            quantity = normalize_number(quantity_value)
            statistic_value = cells[statistic_index] if statistic_index is not None and statistic_index < len(cells) else ""
            client_code = re.sub(r"\D", "", str(statistic_value or ""))
            # Last-resort scan for older/newer layouts whose extracted heading
            # is blank but whose product row still contains one 9-digit code.
            if len(client_code) != 9:
                client_code = next((
                    digits for cell in cells
                    if len((digits := re.sub(r"\D", "", str(cell or "")))) == 9
                ), "")
            product = (
                str(cells[product_index] or "").replace("\n", " ").strip()
                if product_index < len(cells) else ""
            )
            # Ignore homologation/footer tables that happen to begin with a
            # numeric code but are not actual ordered product lines.
            if len(client_code) != 9 or not product:
                continue
            ean, internal = homologation.get(client_code, ("", ""))
            rows.append({
                "oc": oc,
                "codigo_interno": internal,
                "codigo": ean or internal or client_code,
                "producto": product,
                "cantidad": quantity,
                "precio": normalize_number(
                    cells[price_index] if price_index is not None and price_index < len(cells) else 0
                ),
                "tipo": "pedido",
            })
    return rows


def rosado_order_rows(text: str, tables: Iterable[list[list[str | None]]]) -> list[dict]:
    """Read El Rosado orders; CANTIDAD is cases and UXC is units per case."""
    if "CORPORACION EL ROSADO" not in text.upper():
        return []
    rows = []
    for table in tables:
        if not table:
            continue
        header_index = next((i for i, row in enumerate(table) if row and str(row[0] or "").strip() == "ITEN"), None)
        if header_index is None:
            continue
        oc = ""
        for header_row in table[:header_index]:
            if header_row and str(header_row[0] or "").strip() == "NUMERO DE ORDEN":
                oc = re.sub(r"\D", "", str(header_row[2] or ""))
                break
        for cells in table[header_index + 1:]:
            if not cells or not str(cells[0] or "").strip().isdigit():
                continue
            reference = re.sub(r"\D", "", str(cells[5] or ""))
            internal = reference.zfill(8) if 1 <= len(reference) <= 8 else ""
            ean = reference if len(reference) >= 12 else ""
            units_per_case = normalize_number(cells[7] if len(cells) > 7 else 0)
            cases = normalize_number(cells[8] if len(cells) > 8 else 0)
            if units_per_case <= 0 or cases <= 0:
                continue
            case_cost = normalize_number(cells[9] if len(cells) > 9 else 0)
            rows.append({
                "oc": oc,
                "codigo_interno": internal,
                "codigo": ean or internal,
                "producto": str(cells[2] or "").replace("\n", " ").strip(),
                "cantidad": units_per_case * cases,
                "precio": case_cost / units_per_case if units_per_case else 0,
                "tipo": "pedido",
            })
    return rows


def odoo_invoice_rows(text: str, default_oc: str) -> list[dict]:
    """Read the Odoo/SRI invoice layout used by DISLUB."""
    upper_text = text.upper()
    if "FACTURA" not in upper_text and "INVOICE" not in upper_text:
        return []
    if not re.search(
        r"DESCRIP(?:CI[ÓO]N|TION)\s+(?:CANTIDAD|QUANTITY)", text, re.I
    ):
        return []
    row_pattern = re.compile(
        r"^(?P<internal>\d{8})\s+\[(?P=internal)\]\s*(?P<body>.*?)"
        r"(?=^\d{8}\s+\[|^(?:FORMA DE PAGO|PAYMENT METHODS)|^Page:|\Z)",
        re.M | re.S,
    )
    # Quantities may use Ecuadorian thousands separators (for example
    # 3.624,0000). Matching only the final digits would turn that into 624.
    number_with_4_decimals = r"(?:\d{1,3}(?:[.,]\d{3})+|\d+)[.,]\d{4}"
    qty_price = re.compile(
        rf"(?P<qty>{number_with_4_decimals})\s+(?:(?:Unidades|Units)\s+)?"
        rf"(?P<price>\d+[.,]\d{{5}})",
        re.I,
    )
    spanish_date = re.search(r"Fecha de emisi[oó]n:\s*(\d{2}/\d{2}/\d{4})", text, re.I)
    english_date = re.search(r"Emission Date:\s*(\d{2}/\d{2}/\d{4})", text, re.I)
    try:
        document_date = datetime.strptime(
            (spanish_date or english_date).group(1),
            "%d/%m/%Y" if spanish_date else "%m/%d/%Y",
        ).date()
    except (AttributeError, ValueError):
        document_date = date.today()
    rows = []
    for match in row_pattern.finditer(text):
        body = re.sub(r"\s+", " ", match.group("body")).strip()
        amounts = qty_price.search(body)
        eans = re.findall(r"(?<!\d)(\d{12,13})(?!\d)", body)
        if not amounts:
            continue
        description = body[:amounts.start()].strip(" -")
        description = re.sub(r"\s*-?\s*Ref\.?\s*$", "", description, flags=re.I)
        rows.append({
            "oc": default_oc,
            "codigo_interno": match.group("internal"),
            # A few source invoices contain a truncated 12-digit barcode.
            # The internal code remains authoritative for matching.
            "codigo": eans[-1] if eans else match.group("internal"),
            "producto": description,
            "cantidad": normalize_number(amounts.group("qty")),
            "precio": normalize_number(amounts.group("price")),
            "fecha_documento": document_date,
            "tipo": "factura",
        })
    # Keep the official document total once per invoice. This lets the UI show
    # both the taxable/base sale and the amount including VAT without counting
    # the same invoice total once for every product line.
    total_matches = re.findall(r"^Total\s+\$\s*([\d.,]+)\s*$", text, re.I | re.M)
    if rows and total_matches:
        rows[0]["total_documento"] = normalize_number(total_matches[-1])
    return rows


def odoo_invoice_bundle_rows(text: str) -> list[dict]:
    """Separate a PDF containing many consecutive Odoo invoices by page."""
    pages = re.split(r"\f", text)
    grouped: list[list[str]] = []
    current_invoice = ""
    for page in pages:
        header = re.search(r"No\.?:\s*(\d{3}-\d{3}-\d{9})", page, re.I)
        invoice_number = header.group(1) if header else current_invoice
        if header and invoice_number != current_invoice:
            grouped.append([page])
            current_invoice = invoice_number
        elif grouped:
            grouped[-1].append(page)
        elif page.strip():
            grouped.append([page])
    rows: list[dict] = []
    for pages_for_invoice in grouped:
        invoice_text = "\n".join(pages_for_invoice)
        number_match = re.search(r"No\.?:\s*(\d{3}-\d{3}-\d{9})", invoice_text, re.I)
        invoice_number = number_match.group(1) if number_match else ""
        parsed = odoo_invoice_rows(invoice_text, invoice_oc(invoice_text))
        source_match = re.search(r"\b(?:Source|Origen)\s*:\s*(S\d{4,})\b", invoice_text, re.I)
        source_order = source_match.group(1).upper() if source_match else ""
        for line_number, row in enumerate(parsed, start=1):
            row["factura_numero"] = invoice_number
            row["source_order"] = source_order
            row["linea_factura"] = line_number
            row["cliente"] = known_customer(invoice_text) or "Cliente sin identificar"
        rows.extend(parsed)
    return rows


def table_rows(tables: Iterable[list[list[str | None]]], document_type: str, default_oc: str) -> list[dict]:
    rows: list[dict] = []
    aliases = {
        "codigo": ("codigo", "código", "ean", "barra", "sku", "item"),
        "producto": ("producto", "descripcion", "descripción", "articulo", "artículo"),
        "cantidad": ("cantidad", "cant", "unidades", "pedido", "facturado"),
        "precio": ("precio unitario", "precio", "p.unit", "valor unitario"),
        "oc": ("orden", "oc", "pedido"),
    }
    for table in tables:
        if not table or len(table) < 2:
            continue
        header_index = next((i for i, row in enumerate(table[:5]) if row and any("cant" in str(c or "").lower() for c in row)), None)
        if header_index is None:
            continue
        headers = [re.sub(r"\s+", " ", str(c or "")).strip().lower() for c in table[header_index]]
        positions = {}
        for field, names in aliases.items():
            positions[field] = next((i for i, h in enumerate(headers) if any(n in h for n in names)), None)
        if positions["cantidad"] is None:
            continue
        for cells in table[header_index + 1:]:
            cells = list(cells or []) + [None] * len(headers)
            quantity = normalize_number(cells[positions["cantidad"]])
            code_value = cells[positions["codigo"]] if positions["codigo"] is not None else ""
            code = clean_code(code_value)
            product = str(cells[positions["producto"]] or "").replace("\n", " ").strip() if positions["producto"] is not None else ""
            if quantity <= 0 or (not code and not product):
                continue
            rows.append({
                "oc": clean_code(cells[positions["oc"]]) if positions["oc"] is not None else default_oc,
                "codigo_interno": "",
                "codigo": code,
                "producto": product,
                "cantidad": quantity,
                "precio": normalize_number(cells[positions["precio"]]) if positions["precio"] is not None else 0,
                "tipo": document_type,
            })
    return rows


def text_rows(text: str, document_type: str, default_oc: str) -> list[dict]:
    rows = []
    # Fallback for visually separated electronic-invoice/order lines. A line must contain
    # an EAN/SKU plus at least one numeric field; table extraction remains the preferred route.
    pattern = re.compile(
        r"(?P<code>\d{8,14})\s+(?P<description>.*?\S)\s+"
        r"(?P<quantity>\d+(?:[.,]\d{1,3})?)"
        r"(?:\s+(?P<price>\d+[.,]\d{2,6}))?(?:\s|$)"
    )
    for line in text.splitlines():
        line = re.sub(r"\s+", " ", line).strip()
        match = pattern.search(line)
        if not match:
            continue
        quantity = normalize_number(match.group("quantity"))
        if quantity <= 0:
            continue
        rows.append({
            "oc": default_oc,
            "codigo_interno": "",
            "codigo": clean_code(match.group("code")),
            "producto": match.group("description").strip(" -"),
            "cantidad": quantity,
            "precio": normalize_number(match.group("price")),
            "tipo": document_type,
        })
    return rows


def parse_files(files, document_type: str) -> tuple[pd.DataFrame, list[str], list[str], list[dict]]:
    all_rows, clients, warnings, diagnostics = [], [], [], []
    seen_files, seen_orders, seen_invoice_lines = set(), {}, {}
    for uploaded in files:
        diagnostic = {
            "archivo": uploaded.name,
            "tipo": "Pedido" if document_type == "pedido" else "Factura",
            "parser": "Sin reconocer",
            "productos": 0,
            "estado": "No reconocido",
            "motivo": "No se encontró una tabla de productos compatible.",
        }
        try:
            uploaded.seek(0)
            file_hash = hashlib.sha256(uploaded.read()).hexdigest()
            uploaded.seek(0)
            if file_hash in seen_files:
                diagnostic.update(estado="Duplicado", motivo="Mismo contenido; archivo omitido.")
                warnings.append(f"{uploaded.name}: archivo duplicado omitido.")
                diagnostics.append(diagnostic)
                continue
            seen_files.add(file_hash)
            text, tables = extract_pdf(uploaded)
            oc, client = find_context(text)
            if not client:
                customer_markers = (
                    (r"CASA DELI", "Casa Deli"),
                    (r"GERARDO ORTIZ E HIJOS", "Coral / Gerardo Ortiz"),
                    (r"TIENDAS INDUSTRIALES ASOCIADAS", "Tía"),
                    (r"CORPORACION EL ROSADO", "Corporación El Rosado"),
                )
                client = next((name for marker, name in customer_markers if re.search(marker, text, re.I)), "")
            if client:
                clients.append(client)
            if document_type == "pedido":
                parsers = (
                    ("Farmaenlace", lambda: farmaenlace_order_rows(text)),
                    ("Santa María", lambda: santa_maria_order_rows(text)),
                    ("Corporación Favorita", lambda: favorita_order_rows(text)),
                    ("Odoo Pedido", lambda: odoo_order_rows(text)),
                    ("Coral / Gerardo Ortiz", lambda: coral_order_rows(text, tables)),
                    ("Tía", lambda: tia_order_rows(text, tables)),
                    ("Corporación El Rosado", lambda: rosado_order_rows(text, tables)),
                )
            else:
                parsers = (
                    ("Odoo Facturas múltiples", lambda: odoo_invoice_bundle_rows(text)),
                    ("Odoo Factura", lambda: odoo_invoice_rows(text, oc)),
                )
            rows = []
            for parser_name, parser in parsers:
                rows = parser()
                if rows:
                    diagnostic["parser"] = parser_name
                    break
            if not rows:
                rows = table_rows(tables, document_type, oc)
                if rows:
                    diagnostic["parser"] = "Tabla genérica"
            if not rows:
                rows = text_rows(text, document_type, oc)
                if rows:
                    diagnostic["parser"] = "Texto genérico"
            rows = [row for row in rows if not excluded_product(row)]
            if document_type == "pedido":
                detected_order_client = known_customer(text) or client or "Cliente sin identificar"
                for row in rows:
                    row["cliente"] = detected_order_client
            if not rows:
                warnings.append(f"{uploaded.name}: no se reconocieron líneas de productos.")
            else:
                diagnostic.update({
                    "productos": len(rows),
                    "estado": "Correcto",
                    "motivo": "Productos extraídos correctamente.",
                })
            if document_type == "factura":
                uploaded.seek(0)
                file_hash = hashlib.sha256(uploaded.read()).hexdigest()
                uploaded.seek(0)
                for line_number, row in enumerate(rows, start=1):
                    invoice_number = str(row.get("factura_numero", "")).strip()
                    row["archivo_hash"] = (
                        hashlib.sha256(f"FACTURA:{invoice_number}".encode("utf-8")).hexdigest()
                        if invoice_number else file_hash
                    )
                    row["archivo_nombre"] = uploaded.name
                    row["linea"] = int(row.get("linea_factura", line_number))
            if document_type == "pedido":
                by_order = {}
                for row in rows:
                    order_number = re.sub(r"\s+", "", str(row.get("oc", ""))).upper()
                    row["oc"] = order_number
                    key = (str(row.get("cliente", "")), order_number, row.get("_order_section", 0))
                    by_order.setdefault(key, []).append(row)
                unique_rows = []
                for (customer, order_number, section), group in by_order.items():
                    if not order_number:
                        unique_rows.extend(group)
                        continue
                    key = (customer, order_number)
                    signature = sorted((str(item.get("codigo", "")), str(item.get("codigo_interno", "")),
                                        float(item.get("cantidad", 0)), float(item.get("precio", 0)))
                                       for item in group)
                    if key in seen_orders:
                        if signature != seen_orders[key]:
                            warnings.append(f"CONFLICTO: OC {order_number} tiene dos versiones diferentes. Revisa antes de guardar.")
                        else:
                            warnings.append(f"OC {order_number}: repetida, omitida.")
                        continue
                    seen_orders[key] = signature
                    unique_rows.extend(group)
                rows = unique_rows
            else:
                unique_rows = []
                for row in rows:
                    key = (row["archivo_hash"], row["linea"])
                    signature = (str(row.get("codigo", "")), str(row.get("codigo_interno", "")),
                                 float(row.get("cantidad", 0)), float(row.get("precio", 0)))
                    if key in seen_invoice_lines:
                        if signature != seen_invoice_lines[key]:
                            warnings.append(f"CONFLICTO: factura {row.get('factura_numero', uploaded.name)} tiene líneas diferentes.")
                        continue
                    seen_invoice_lines[key] = signature
                    unique_rows.append(row)
                if len(unique_rows) != len(rows):
                    warnings.append(f"{uploaded.name}: {len(rows)-len(unique_rows)} líneas de factura duplicadas omitidas.")
                rows = unique_rows
            if diagnostic["estado"] == "Correcto":
                diagnostic["productos"] = len(rows)
                if not rows:
                    diagnostic.update(estado="Duplicado", motivo="Documentos ya incluidos en la carga.")
            all_rows.extend(rows)
        except Exception as exc:
            warnings.append(f"{uploaded.name}: no se pudo leer ({exc}).")
            diagnostic["motivo"] = f"No se pudo leer el PDF: {exc}"
        diagnostics.append(diagnostic)
    return pd.DataFrame(all_rows), clients, warnings, diagnostics


def save_invoice_ledger(invoice_rows: pd.DataFrame, business_line: str, connection=None) -> None:
    """Refresh uploaded invoices in the cumulative ledger without duplicating files."""
    if invoice_rows.empty or "archivo_hash" not in invoice_rows:
        return
    from contextlib import nullcontext
    with (nullcontext(connection) if connection is not None else get_engine().begin()) as db:
        # Remove legacy rows previously saved from an individual PDF whose
        # filename contains the same official invoice number.
        if "factura_numero" in invoice_rows:
            for invoice_number in invoice_rows["factura_numero"].dropna().unique():
                sequence = re.sub(r"\D", "", str(invoice_number))[-9:]
                if sequence:
                    db.execute(delete(facturas_acumuladas_table).where(
                        facturas_acumuladas_table.c.archivo.like(f"%{sequence}%"),
                        facturas_acumuladas_table.c.linea_negocio == business_line,
                    ))
        for file_hash in invoice_rows["archivo_hash"].dropna().unique():
            db.execute(delete(facturas_acumuladas_table).where(
                facturas_acumuladas_table.c.archivo_hash == str(file_hash),
                facturas_acumuladas_table.c.linea_negocio == business_line,
            ))
        records = []
        for _, row in invoice_rows.iterrows():
            records.append({
                "archivo_hash": str(row.get("archivo_hash", "")),
                "archivo": str(row.get("archivo_nombre", "")),
                "linea_negocio": business_line,
                "linea": int(row.get("linea", 0)),
                "fecha_documento": row.get("fecha_documento") or date.today(),
                "codigo_interno": str(row.get("codigo_interno", "")).strip().zfill(8),
                "ean": str(row.get("codigo", "")).strip(),
                "producto": str(row.get("producto", "")),
                "unidades": float(row.get("cantidad", 0)),
            })
        if records:
            db.execute(insert(facturas_acumuladas_table), records)


def dairy_daily_forecast(uploaded_file, month_value: date):
    """Read the El Pino daily units grid without counting adjacent case columns."""
    uploaded_file.seek(0)
    raw = uploaded_file.read()
    uploaded_file.seek(0)
    if not uploaded_file.name.lower().endswith((".xlsx", ".xls")):
        return None
    book = pd.ExcelFile(io.BytesIO(raw))
    if "Pedido para Producción" not in book.sheet_names:
        return None
    source = book.parse("Pedido para Producción", dtype=str)
    columns = {str(c).strip().lower(): c for c in source.columns}
    if not all(k in columns for k in ("código", "producto", "um plan")):
        raise ValueError("El forecast diario requiere Código, Producto y UM plan.")
    weekday = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
    selected = []
    days = set()
    for col in source.columns:
        match = re.fullmatch(r"(Lunes|Martes|Miércoles|Jueves|Viernes|Sábado|Domingo)\s+(\d{1,2})/(\d{1,2})", str(col).strip(), re.I)
        if not match or int(match.group(3)) != month_value.month:
            continue
        day = int(match.group(2))
        actual = date(month_value.year, month_value.month, day)
        if weekday[actual.weekday()] != match.group(1).lower():
            raise ValueError("El año seleccionado no coincide con los días de semana del archivo.")
        if day in days:
            raise ValueError("Fecha duplicada en el forecast diario.")
        days.add(day)
        selected.append(col)
    if not selected:
        raise ValueError("El archivo no contiene fechas del mes seleccionado.")
    rows = []
    daily_rows = []
    provisional = []
    for _, item in source.iterrows():
        product_raw = item.get(columns["producto"])
        if pd.isna(product_raw) or not str(product_raw).strip():
            continue
        product = str(product_raw).strip()
        eans = re.findall(r"(?<!\d)\d{13}(?!\d)", product)
        ean = eans[-1] if eans else ""
        raw_code = item.get(columns["código"])
        code = "" if pd.isna(raw_code) else re.sub(r"\.0$", "", str(raw_code).strip())
        units = 0.0
        by_date = {}
        for col in selected:
            value = item[col]
            number = 0.0 if pd.isna(value) or not str(value).strip() else float(str(value).strip().replace(",", "."))
            if not 0 <= number < float("inf"):
                raise ValueError(f"Unidades inválidas para {product}, {col}.")
            units += number
            day = int(re.search(r"(\d{1,2})/\d{1,2}$", str(col).strip()).group(1))
            by_date[date(month_value.year, month_value.month, day)] = number
        if code.isdigit():
            code = code.zfill(8)
        elif ean and not code:
            code = ean
            provisional.append(product)
        elif units == 0 and not code:
            continue
        else:
            raise ValueError(f"Producto sin código válido ni EAN: {product}")
        rows.append({"codigo_interno": code, "ean": ean, "producto": product, "unidades": units})
        daily_rows.extend({"codigo_interno": code, "fecha": d, "unidades": qty} for d, qty in by_date.items())
    result = pd.DataFrame(rows)
    if result.empty:
        raise ValueError("No hay productos válidos en el forecast diario.")
    result = result.groupby("codigo_interno", as_index=False).agg(
        ean=("ean", "first"), producto=("producto", "first"), unidades=("unidades", "sum")
    )
    daily = pd.DataFrame(daily_rows).groupby(["codigo_interno", "fecha"], as_index=False)["unidades"].sum()
    return result, sorted(days), provisional, daily


def forecast_dataframe(uploaded_file) -> pd.DataFrame:
    uploaded_file.seek(0)
    raw = uploaded_file.read()
    uploaded_file.seek(0)
    name = uploaded_file.name.lower()

    def header_key(value):
        return str(value).strip().lower().replace("ó", "o").replace("í", "i").replace("ú", "u")

    def is_code(key):
        return key in ("cod", "codigo", "codigo producto")

    def is_units(key):
        return key == "numeros" or "unidad" in key or "forecast" in key

    if name.endswith((".xlsx", ".xls")):
        preview = pd.read_excel(io.BytesIO(raw), header=None, nrows=30, dtype=str)
        header_index = next(
            (i for i, row in preview.iterrows()
             if any(is_code(header_key(v)) for v in row)
             and any(is_units(header_key(v)) for v in row)),
            None,
        )
        if header_index is None:
            raise ValueError("No se encontraron encabezados COD y Unidades, Forecast o NUMEROS.")
        source = pd.read_excel(io.BytesIO(raw), header=header_index, dtype=str)
    else:
        source = pd.read_csv(io.BytesIO(raw), sep=None, engine="python", dtype=str)
    normalized = {header_key(column): column for column in source.columns}
    code_column = next((original for key, original in normalized.items() if is_code(key)), None)
    product_column = next((original for key, original in normalized.items() if "producto" in key or "descripcion" in key), None)
    units_column = next((original for key, original in normalized.items() if is_units(key)), None)
    if code_column is None or units_column is None:
        raise ValueError("El archivo debe incluir COD y Unidades, Forecast o NUMEROS.")
    rows = []
    for _, item in source.iterrows():
        raw_code = item.get(code_column)
        if pd.isna(raw_code):
            continue
        code = re.sub(r"\.0+$", "", str(raw_code).strip()).strip("[] ")
        if not re.fullmatch(r"\d{1,13}", code):
            raise ValueError(f"Código de producto no válido: {raw_code}")
        raw_product = item.get(product_column, "") if product_column is not None else ""
        product = "" if pd.isna(raw_product) else str(raw_product).strip().lstrip("] ").strip()
        eans = re.findall(r"(?<!\d)(\d{12,13})(?!\d)", product)
        raw_units = item.get(units_column)
        if pd.isna(raw_units) or not str(raw_units).strip():
            units = 0.0
        else:
            unit_text = str(raw_units).strip()
            if not re.fullmatch(r"[+-]?\d+(?:[.,]\d+)*", unit_text):
                raise ValueError(f"Cantidad inválida para {code}: {raw_units}")
            units = normalize_number(unit_text)
            if not 0 <= units < float("inf"):
                raise ValueError(f"Cantidad negativa o inválida para {code}.")
        rows.append({
            "codigo_interno": code.zfill(8),
            "ean": eans[-1] if eans else "",
            "producto": product,
            "unidades": units,
        })
    result = pd.DataFrame(rows)
    if result.empty:
        raise ValueError("No se encontraron productos válidos en el forecast.")
    repeated = sorted(result.loc[result["codigo_interno"].duplicated(keep=False), "codigo_interno"].unique())
    if repeated:
        st.warning("Códigos repetidos consolidados sumando sus unidades: " + ", ".join(repeated))
    return result.groupby("codigo_interno", as_index=False).agg(
        ean=("ean", "first"), producto=("producto", "first"), unidades=("unidades", "sum")
    )


def save_forecast(period: str, business_line: str, uploaded_file, forecast_rows: pd.DataFrame, daily_rows=None) -> int:
    storage_period = period_key(period, business_line)
    with get_engine().begin() as db:
        existing = db.execute(
            select(forecast_table.c.id).where(forecast_table.c.periodo == storage_period)
        ).first()
        if existing:
            forecast_id = int(existing.id)
            db.execute(update(forecast_table).where(forecast_table.c.id == forecast_id).values(
                archivo=uploaded_file.name, actualizado=datetime.now()
            ))
            db.execute(delete(forecast_detalle_table).where(forecast_detalle_table.c.forecast_id == forecast_id))
        else:
            created = db.execute(insert(forecast_table).values(
                periodo=storage_period, archivo=uploaded_file.name, actualizado=datetime.now()
            ))
            forecast_id = int(created.inserted_primary_key[0])
        db.execute(insert(forecast_detalle_table), [
            {
                "forecast_id": forecast_id,
                "codigo_interno": str(row.codigo_interno),
                "ean": str(row.ean),
                "producto": str(row.producto),
                "unidades": float(row.unidades),
            }
            for row in forecast_rows.itertuples(index=False)
        ])
        db.execute(delete(forecast_diario_table).where(forecast_diario_table.c.forecast_id == forecast_id))
        if daily_rows is not None and not daily_rows.empty:
            db.execute(insert(forecast_diario_table), [
                dict(forecast_id=forecast_id, codigo_interno=str(row.codigo_interno),
                     fecha=row.fecha, unidades=float(row.unidades))
                for row in daily_rows.itertuples(index=False)
            ])
    return forecast_id


def save_production(period: str, business_line: str, uploaded_file, production_rows: pd.DataFrame) -> int:
    """Save or replace the production assigned to a monthly forecast."""
    storage_period = period_key(period, business_line)
    with get_engine().begin() as db:
        existing = db.execute(
            select(produccion_table.c.id).where(produccion_table.c.periodo == storage_period)
        ).first()
        if existing:
            production_id = int(existing.id)
            db.execute(update(produccion_table).where(produccion_table.c.id == production_id).values(
                archivo=uploaded_file.name, actualizado=datetime.now()
            ))
            db.execute(delete(produccion_detalle_table).where(
                produccion_detalle_table.c.produccion_id == production_id
            ))
        else:
            created = db.execute(insert(produccion_table).values(
                periodo=storage_period, archivo=uploaded_file.name, actualizado=datetime.now()
            ))
            production_id = int(created.inserted_primary_key[0])
        db.execute(insert(produccion_detalle_table), [
            {
                "produccion_id": production_id,
                "codigo_interno": str(row.codigo_interno),
                "ean": str(row.ean),
                "producto": str(row.producto),
                "unidades": float(row.unidades),
            }
            for row in production_rows.itertuples(index=False)
        ])
    return production_id


def reconcile(order_rows: pd.DataFrame, invoice_rows: pd.DataFrame) -> pd.DataFrame:
    if order_rows.empty:
        raise ValueError("No se encontraron líneas válidas en los pedidos.")
    orders = order_rows.copy()
    invoices = invoice_rows.copy()
    for frame in (orders, invoices):
        for column in ("oc", "codigo", "codigo_interno", "producto"):
            if column not in frame:
                frame[column] = ""
            frame[column] = frame[column].fillna("").astype(str).str.strip()
        if "cantidad" not in frame:
            frame["cantidad"] = 0.0
        if "precio" not in frame:
            frame["precio"] = 0.0
    if "cliente" not in orders:
        orders["cliente"] = "Cliente sin identificar"
    orders["cliente"] = orders["cliente"].fillna("Cliente sin identificar").astype(str).str.strip()

    def normalize_internal(value: object) -> str:
        digits = re.sub(r"\D", "", str(value or ""))
        return digits.zfill(8) if digits and len(digits) <= 8 else digits

    for frame in (orders, invoices):
        frame["codigo"] = frame["codigo"].map(clean_code)
        frame["codigo_interno"] = frame["codigo_interno"].map(normalize_internal)

    # The invoice normally contains both identifiers. Use it as a homologation
    # table so an order carrying only EAN can still match by internal code, but
    # only when that EAN maps to one internal code. Some customers reuse the
    # same EAN with a different internal reference, so a global first-match
    # mapping would assign those orders to the wrong product.
    invoice_codes = invoices[
        (invoices["codigo"] != "") & (invoices["codigo_interno"] != "")
    ].groupby("codigo")["codigo_interno"].agg(lambda values: list(dict.fromkeys(values)))
    ean_to_internal = {
        ean: internal_codes[0]
        for ean, internal_codes in invoice_codes.items()
        if len(internal_codes) == 1
    }
    orders["codigo_interno"] = orders.apply(
        lambda row: row.codigo_interno or ean_to_internal.get(row.codigo, ""), axis=1
    )

    # A missing OC must not discard an entire invoice. Compare the full
    # customer invoice profile (EAN and quantities) with each uploaded OC.
    # Only a unique exact match is automatically inferred; never guess from
    # a similar product description or from the total quantity alone.
    for frame in (orders, invoices):
        frame["oc"] = frame["oc"].str.replace(r"\s+", "", regex=True).str.upper()
        frame["cantidad"] = pd.to_numeric(frame["cantidad"], errors="coerce").fillna(0.0)
    inferred_ocs = []
    # Source/Origen is a sales order reference, not a retailer purchase OC.
    # Use it only if a matching sales order is actually present in the upload.
    # Never overwrite an explicit external OC or infer from product name.
    if "source_order" in invoices:
        for number, group in invoices.groupby("factura_numero", dropna=False):
            if group["oc"].ne("").any():
                continue
            sources = group["source_order"].fillna("").str.upper().unique()
            if len(sources) != 1 or not re.fullmatch(r"S\d{4,}", sources[0]):
                continue
            candidates = orders[orders["oc"].eq(sources[0])]
            if candidates.empty or candidates["cliente"].nunique() != 1:
                continue
            compatible = True
            for item in group.itertuples():
                exact = candidates[candidates["codigo"].eq(item.codigo)] if item.codigo else candidates.iloc[0:0]
                if exact.empty and item.codigo_interno:
                    exact = candidates[candidates["codigo_interno"].eq(item.codigo_interno)]
                    if len(item.codigo) == 13:
                        exact = exact[(exact["codigo"].str.len() != 13) | exact["codigo"].eq(item.codigo)]
                if exact.empty:
                    compatible = False
                    break
            if compatible:
                invoices.loc[group.index, "oc"] = sources[0]
                inferred_ocs.append({"Factura": str(number), "OC inferida": sources[0],
                                     "Productos": int(len(group)), "Unidades": float(group["cantidad"].sum()),
                                     "Validación": "Source/Origen de Odoo y códigos exactos"})
    def exact_profile(frame):
        if frame.empty or not frame["codigo"].str.fullmatch(r"\d{13}").all():
            return None
        return {str(k): round(float(v), 6) for k, v in
                frame.groupby("codigo")["cantidad"].sum().items()}
    if not invoices.empty and "factura_numero" in invoices and "cliente" in invoices:
        order_profiles = {}
        for (customer, oc), group in orders[orders["oc"].ne("")].groupby(["cliente", "oc"]):
            profile = exact_profile(group)
            if profile is not None:
                order_profiles[(customer, oc)] = profile
        # Already referenced orders cannot be re-assigned to a second invoice
        # merely because they have the same quantities.
        referenced = set(zip(invoices.loc[invoices["oc"].ne(""), "cliente"],
                             invoices.loc[invoices["oc"].ne(""), "oc"]))
        for number, group in invoices.groupby("factura_numero", dropna=True):
            if not str(number).strip() or group["oc"].ne("").any():
                continue
            clients = group["cliente"].dropna().unique()
            if len(clients) != 1 or clients[0] == "Cliente sin identificar":
                continue
            customer = clients[0]
            profile = exact_profile(group)
            if profile is None:
                continue
            matches = [oc for (client, oc), expected in order_profiles.items()
                       if client == customer and (client, oc) not in referenced and expected == profile]
            if len(matches) == 1:
                oc = matches[0]
                invoices.loc[group.index, "oc"] = oc
                referenced.add((customer, oc))
                inferred_ocs.append({"Factura": str(number), "OC inferida": oc,
                                     "Productos": len(profile), "Unidades": sum(profile.values()),
                                     "Validación": "EAN y cantidades exactos; OC ausente"})
    # Match partial invoices without OC only when one customer's order
    # uniquely contains all invoiced EANs and has enough remaining units.
    if not invoices.empty and "factura_numero" in invoices and "cliente" in invoices:
        remaining_profiles = {key: profile.copy() for key, profile in order_profiles.items()}
        for (customer, oc), group in invoices[invoices["oc"].ne("")].groupby(["cliente", "oc"]):
            remaining = remaining_profiles.get((customer, oc))
            if remaining is not None:
                for code, qty in group.groupby("codigo")["cantidad"].sum().items():
                    if code in remaining:
                        remaining[code] = max(0, remaining[code] - float(qty))
        proposals = {}
        for number, group in invoices.groupby("factura_numero", dropna=True):
            if not str(number).strip() or group["oc"].ne("").any():
                continue
            clients = group["cliente"].dropna().unique()
            if len(clients) != 1 or clients[0] == "Cliente sin identificar":
                continue
            profile = exact_profile(group)
            if not profile or not all(qty > 0 for qty in profile.values()):
                continue
            customer = clients[0]
            matches = [key for key, remaining in remaining_profiles.items()
                       if key[0] == customer and all(remaining.get(code, 0) + 1e-6 >= qty
                                                      for code, qty in profile.items())]
            if len(matches) == 1:
                proposals.setdefault(matches[0], []).append((number, group.index, profile))
        for (customer, oc), proposed in proposals.items():
            combined = {}
            for _, _, profile in proposed:
                for code, qty in profile.items():
                    combined[code] = combined.get(code, 0) + qty
            remaining = remaining_profiles[(customer, oc)]
            if any(remaining.get(code, 0) + 1e-6 < qty for code, qty in combined.items()):
                continue
            for number, index, profile in proposed:
                invoices.loc[index, "oc"] = oc
                inferred_ocs.append({"Factura": str(number), "OC inferida": oc,
                                     "Productos": len(profile), "Unidades": sum(profile.values()),
                                     "Validación": "Coincidencia única de EAN y saldo del pedido; OC ausente"})
    if "cliente" not in invoices:
        invoices["cliente"] = "Cliente sin identificar"
    invoices["cliente"] = invoices["cliente"].fillna("Cliente sin identificar").astype(str)

    def normalized_product(value: object) -> str:
        value = unicodedata.normalize("NFKD", str(value or ""))
        value = "".join(character for character in value if not unicodedata.combining(character))
        value = re.sub(r"(?<=\d)\s+(?=[A-Z])", "", value.upper())
        words = re.findall(r"[A-Z0-9]+", value)
        ignored = {"DE", "DEL", "LA", "EL", "EN", "DOYPACK", "FRASCO"}
        normalized = []
        for word in words:
            if word in ignored:
                continue
            # A light singularization makes SEMILLA/SEMILLAS and similar
            # descriptions comparable without changing their meaning.
            if len(word) > 4 and word.endswith("S"):
                word = word[:-1]
            normalized.append(word)
        return " ".join(normalized)

    orders["product_key"] = orders["producto"].map(normalized_product)
    invoices["product_key"] = invoices["producto"].map(normalized_product)
    # Favorita orders use a real EAN. Do not merge distinct barcodes solely
    # because an internal code or a similar description happens to coincide.
    for frame in (orders, invoices):
        frame["oc"] = frame["oc"].str.replace(r"\s+", "", regex=True).str.upper()
        frame["cantidad"] = pd.to_numeric(frame["cantidad"], errors="coerce").fillna(0.0)
    orders["match_key"] = orders.apply(
        lambda row: f"{row.oc}|{row.codigo if len(row.codigo) == 13 else (row.codigo_interno or row.codigo or row.product_key)}", axis=1
    )

    def unique_key(candidates):
        keys = candidates["match_key"].drop_duplicates().tolist()
        return keys[0] if len(keys) == 1 else None

    def invoice_match_key(row: pd.Series):
        # Restrict matching to the stated OC; never transfer an explicit
        # invoice to another order just because the product is the same.
        candidates = orders[orders["oc"] == row.oc] if row.oc else orders
        if not row.oc:
            if row.cliente == "Cliente sin identificar":
                return None
            candidates = candidates[candidates["cliente"] == row.cliente]
        if candidates.empty:
            return None
        if row.codigo:
            exact = candidates[candidates["codigo"] == row.codigo]
            if not exact.empty:
                return unique_key(exact)
        if row.codigo_interno:
            exact = candidates[candidates["codigo_interno"] == row.codigo_interno]
            # If both sides have full EANs, conflicting EANs are not matches.
            if len(row.codigo) == 13:
                exact = exact[(exact["codigo"].str.len() != 13) | (exact["codigo"] == row.codigo)]
            if not exact.empty:
                return unique_key(exact)

        # Preserve the TIA description fallback only when the order has no
        # usable identifier, with a stated OC and an unambiguous match.
        if row.oc and row.product_key:
            unknown = candidates[(candidates["codigo"].str.len() != 13) &
                                 candidates["codigo_interno"].eq("")]
            scored = {}
            for candidate in unknown.itertuples():
                if candidate.product_key:
                    score = SequenceMatcher(None, row.product_key, candidate.product_key).ratio()
                    scored[candidate.match_key] = max(score, scored.get(candidate.match_key, 0))
            ranked = sorted(scored.items(), key=lambda item: item[1], reverse=True)
            if ranked and ranked[0][1] >= 0.72 and (
                len(ranked) == 1 or ranked[0][1] - ranked[1][1] >= 0.08
            ):
                return ranked[0][0]
        return None

    if not invoices.empty:
        invoices["match_key"] = invoices.apply(invoice_match_key, axis=1)
    else:
        invoices["match_key"] = pd.Series(dtype="object")
    order_group = orders.groupby("match_key", as_index=False).agg(
        cliente=("cliente", "first"), oc=("oc", "first"),
        codigo=("codigo", "first"), producto=("producto", "first"),
        pedidas=("cantidad", "sum"), precio_unitario=("precio", "max"),
    )
    billed = invoices.groupby("match_key", as_index=False)["cantidad"].sum().rename(columns={"cantidad": "facturadas_raw"}) if not invoices.empty else pd.DataFrame(columns=["match_key", "facturadas_raw"])
    result = order_group.merge(billed, on="match_key", how="left")
    result["facturadas_raw"] = result["facturadas_raw"].fillna(0.0)
    result["facturadas"] = result[["pedidas", "facturadas_raw"]].min(axis=1)
    result["pendientes"] = (result["pedidas"] - result["facturadas"]).clip(lower=0)
    result["venta_potencial"] = result["pedidas"] * result["precio_unitario"]
    result["venta_facturada"] = result["facturadas"] * result["precio_unitario"]
    result["venta_perdida"] = result["pendientes"] * result["precio_unitario"]
    result["fill_rate"] = result.apply(lambda r: 100 * r.facturadas / r.pedidas if r.pedidas else 0.0, axis=1)
    detail = result[["cliente", *DETAIL_COLUMNS]].sort_values(["cliente", "oc", "producto"]).reset_index(drop=True)
    detail.attrs["total_con_iva"] = (
        float(pd.to_numeric(invoices.get("total_documento", 0), errors="coerce").fillna(0).sum())
        if "total_documento" in invoices else 0.0
    )
    unmatched = invoices[invoices["match_key"].isna()].copy()
    excess = result[result["facturadas_raw"] > result["pedidas"]].copy()
    excess["exceso"] = excess["facturadas_raw"] - excess["pedidas"]
    if "fecha_oc" in orders:
        dates_by_oc = {}
        for oc, group in orders.groupby("oc"):
            dates = group["fecha_oc"].dropna().unique()
            if len(dates) == 1:
                dates_by_oc[str(oc)] = dates[0]
        detail["fecha_oc"] = detail["oc"].map(dates_by_oc)
    invoice_control = pd.DataFrame()
    if not invoices.empty:
        invoice_audit = invoices.copy()
        invoice_audit["Documento"] = invoice_audit.get("factura_numero", pd.Series("", index=invoices.index)).fillna("").replace("", "Sin número reconocido")
        invoice_audit["Unidades sin cruce"] = invoice_audit["cantidad"].where(invoice_audit["match_key"].isna(), 0)
        invoice_control = invoice_audit.groupby(["Documento", "cliente", "oc"], dropna=False, as_index=False).agg(
            Productos=("codigo", "size"), Unidades_leidas=("cantidad", "sum"),
            Sin_cruce=("Unidades sin cruce", "sum"))
    oc_control = result.groupby(["cliente", "oc"], dropna=False, as_index=False).agg(
        Pedidas=("pedidas", "sum"), Conciliadas=("facturadas", "sum"), Pendientes=("pendientes", "sum"))
    oc_control["Fill Rate"] = 100 * oc_control["Conciliadas"] / oc_control["Pedidas"].where(oc_control["Pedidas"] > 0)
    detail.attrs["reconciliation_audit"] = {
        "por_factura": invoice_control,
        "por_oc": oc_control.sort_values("Pendientes", ascending=False),
        "ocs_inferidas": pd.DataFrame(inferred_ocs),
        "unidades_leidas": float(invoices["cantidad"].sum()),
        "unidades_conciliadas": float(result["facturadas"].sum()),
        "unidades_sin_cruce": float(unmatched["cantidad"].sum()),
        "unidades_excedentes": float(excess["exceso"].sum()),
        "sin_cruce": unmatched.reindex(columns=["factura_numero", "oc", "codigo", "codigo_interno", "producto", "cantidad"]),
        "excedentes": excess.reindex(columns=["oc", "codigo", "producto", "pedidas", "facturadas_raw", "exceso"]),
    }
    return detail


def eligible_fillrate(detail: pd.DataFrame) -> pd.DataFrame:
    if "excluido_fillrate" not in detail.columns:
        return detail.copy()
    return detail.loc[pd.to_numeric(detail["excluido_fillrate"], errors="coerce").fillna(0).eq(0)].copy()


def totals(detail: pd.DataFrame) -> dict[str, float]:
    ordered = float(detail["pedidas"].sum())
    billed = float(detail["facturadas"].sum())
    summary = {
        "unidades_pedidas": ordered,
        "unidades_facturadas": billed,
        "fill_rate": (100 * billed / ordered) if ordered else 0.0,
        "venta_potencial": float(detail["venta_potencial"].sum()),
        "venta_facturada": float(detail["venta_facturada"].sum()),
        "venta_perdida": float(detail["venta_perdida"].sum()),
    }
    summary["total_con_iva"] = float(detail.attrs.get("total_con_iva", summary["venta_facturada"]))
    return summary


def ranking_product_code(value):
    if pd.isna(value):
        return ""
    code = str(value).strip()
    return re.sub(r"\s+", "", code) if re.fullmatch(r"[\d\s]+", code) else code


def ranking_product_name(value):
    if pd.isna(value):
        return ""
    name = re.sub(r"\s+", " ", str(value)).strip()
    # Catalog exports may append the barcode or a Ref. label to the name.
    name = re.sub(r"\s+(?:[-–]\s*)?(?:Ref\.?\s*[:\-]?\s*)?\d{12,14}\s*$", "", name, flags=re.I)
    return re.sub(r"\s*[-–]?\s*Ref\.?\s*$", "", name, flags=re.I).strip()


def ranking_name_sources(business_line, current_invoices=None):
    """Read product descriptions from existing records; never write operational data."""
    sources = []
    if current_invoices is not None and not current_invoices.empty:
        sources.append(current_invoices)
    with get_engine().connect() as db:
        for master, items, foreign_key in (
            (forecast_table, forecast_detalle_table, forecast_detalle_table.c.forecast_id),
            (produccion_table, produccion_detalle_table, produccion_detalle_table.c.produccion_id),
        ):
            sources.append(pd.read_sql(
                select(items.c.codigo_interno, items.c.ean, items.c.producto)
                .select_from(items.join(master, foreign_key == master.c.id))
                .where(master.c.periodo.endswith("|" + business_line)).distinct(), db
            ))
        sources.append(pd.read_sql(
            select(facturas_acumuladas_table.c.codigo_interno,
                   facturas_acumuladas_table.c.ean, facturas_acumuladas_table.c.producto)
            .where(facturas_acumuladas_table.c.linea_negocio == business_line).distinct(), db
        ))
    return sources


def ranking_full_names(detail, sources=()):
    """Use the longest available real description matched by exact code."""
    view = detail.copy()
    names = {}
    for frame in (detail, *sources):
        if "producto" not in frame:
            continue
        for row in frame.to_dict("records"):
            name = ranking_product_name(row["producto"])
            if not name:
                continue
            for field in ("codigo", "ean", "codigo_interno"):
                code = ranking_product_code(row.get(field))
                if not code or (code.isdigit() and not code.strip("0")):
                    continue
                if code not in names or len(name) > len(names[code]):
                    names[code] = name
    view["codigo"] = view["codigo"].map(ranking_product_code)
    view["producto"] = [
        names.get(code, ranking_product_name(name))
        for code, name in zip(view["codigo"], view["producto"])
    ]
    return view


def fulfillment_ranking(detail, by_product=True, pending_only=True, order_by="pendientes"):
    """Group by product code, never by competing customer descriptions."""
    view = ranking_full_names(detail)
    if by_product:
        # Missing codes must not collapse unrelated products into one row.
        view["_sin_codigo"] = view["producto"].where(view["codigo"].eq(""), "")
        view = view.groupby(["codigo", "_sin_codigo"], as_index=False, dropna=False).agg(
            producto=("producto", "first"),
            pedidas=("pedidas", "sum"),
            facturadas=("facturadas", "sum"),
            pendientes=("pendientes", "sum"),
            venta_potencial=("venta_potencial", "sum"),
            venta_facturada=("venta_facturada", "sum"),
            venta_perdida=("venta_perdida", "sum"),
        ).drop(columns="_sin_codigo")
        view["fill_rate"] = 100 * view["facturadas"].div(view["pedidas"].where(view["pedidas"] > 0)).fillna(0)
    if pending_only:
        view = view[view["pendientes"] > 0]
    return view.sort_values(order_by, ascending=order_by == "fill_rate", kind="stable").reset_index(drop=True)


def customer_unit_summary(detail: pd.DataFrame) -> pd.DataFrame:
    """Summarize requested, billed and pending units for each customer."""
    if "cliente" not in detail or detail.empty:
        return pd.DataFrame()
    summary = detail.groupby("cliente", as_index=False).agg(
        unidades_solicitadas=("pedidas", "sum"),
        unidades_facturadas=("facturadas", "sum"),
        unidades_pendientes=("pendientes", "sum"),
    )
    summary["cumplimiento"] = summary.apply(
        lambda row: 100 * row.unidades_facturadas / row.unidades_solicitadas
        if row.unidades_solicitadas else 0.0,
        axis=1,
    )
    return summary.sort_values("cliente").reset_index(drop=True)


def clear_operational_data() -> None:
    """Reset both business lines, including planning and meeting records, preserving access."""
    if st.session_state.get("role") != "admin":
        raise PermissionError("Solo administradores pueden reiniciar datos.")
    with get_engine().begin() as db:
        if db.dialect.name == "postgresql":
            db.execute(sql_text("SELECT pg_advisory_xact_lock(7264182605)"))
        for table in (detalle_table, cargas_table, facturas_acumuladas_table,
                      forecast_diario_table, forecast_detalle_table, forecast_table,
                      produccion_detalle_table, produccion_table, plant_actions_table):
            db.execute(delete(table))


def delete_saved_run(run_id: int) -> tuple[list[str], list[str]]:
    """Delete one saved run and its unreferenced invoices from the monthly ledger."""
    with get_engine().begin() as db:
        saved = db.execute(select(
            cargas_table.c.nombres_pedidos,
            cargas_table.c.nombres_facturas,
            cargas_table.c.linea_negocio,
        ).where(cargas_table.c.id == int(run_id))).first()
        if not saved:
            return [], []
        try:
            order_names = list(json.loads(saved.nombres_pedidos or "[]"))
        except (TypeError, json.JSONDecodeError):
            order_names = []
        try:
            invoice_names = list(json.loads(saved.nombres_facturas or "[]"))
        except (TypeError, json.JSONDecodeError):
            invoice_names = []

        # Keep ledger rows if another saved run still references that invoice.
        remaining = db.execute(select(cargas_table.c.nombres_facturas).where(
            cargas_table.c.id != int(run_id)
        )).all()
        referenced_elsewhere: set[str] = set()
        for row in remaining:
            try:
                referenced_elsewhere.update(json.loads(row.nombres_facturas or "[]"))
            except (TypeError, json.JSONDecodeError):
                continue
        removable_invoices = [name for name in invoice_names if name not in referenced_elsewhere]
        if removable_invoices:
            db.execute(delete(facturas_acumuladas_table).where(
                facturas_acumuladas_table.c.archivo.in_(removable_invoices),
                facturas_acumuladas_table.c.linea_negocio == saved.linea_negocio,
            ))
        db.execute(delete(detalle_table).where(detalle_table.c.carga_id == int(run_id)))
        db.execute(delete(cargas_table).where(cargas_table.c.id == int(run_id)))
    return order_names, invoice_names


def file_fingerprint(order_files, invoice_files, business_line: str = "Karay") -> str:
    digest = hashlib.sha256()
    digest.update(business_line.encode("utf-8"))
    for role, files in (("PEDIDO", order_files), ("FACTURA", invoice_files)):
        digest.update(role.encode("ascii"))
        hashes = set()
        for uploaded in files:
            uploaded.seek(0)
            hashes.add(hashlib.sha256(uploaded.read()).hexdigest())
            uploaded.seek(0)
        for value in sorted(hashes):
            digest.update(value.encode("ascii"))
    return digest.hexdigest()


def saved_document_overlaps(db, detail, invoice_rows, business_line):
    duplicates = []
    ocs = {re.sub(r"\s+", "", str(value)).upper() for value in detail["oc"] if str(value).strip()}
    if ocs:
        previous = db.execute(select(detalle_table.c.oc).select_from(
            detalle_table.join(cargas_table, detalle_table.c.carga_id == cargas_table.c.id)
        ).where(cargas_table.c.linea_negocio == business_line).distinct()).scalars()
        repeated = sorted(ocs & {re.sub(r"\s+", "", str(value)).upper() for value in previous})
        if repeated:
            duplicates.append("OC " + ", ".join(repeated))
    if invoice_rows is not None and not invoice_rows.empty and "archivo_hash" in invoice_rows:
        hashes = set(invoice_rows["archivo_hash"].dropna().astype(str))
        if hashes:
            stored = set(db.execute(select(facturas_acumuladas_table.c.archivo_hash).where(
                facturas_acumuladas_table.c.linea_negocio == business_line,
                facturas_acumuladas_table.c.archivo_hash.in_(hashes)).distinct()).scalars())
            if stored:
                repeated = invoice_rows[invoice_rows["archivo_hash"].isin(stored)]
                numbers = repeated.get("factura_numero", repeated["archivo_nombre"]).fillna("").astype(str)
                labels = sorted(set(number or str(name) for number, name in zip(numbers, repeated["archivo_nombre"])))
                duplicates.append("Facturas " + ", ".join(labels))
    return duplicates


def save_run(
    detail: pd.DataFrame, summary: dict, cliente: str, usuario: str,
    business_line: str, order_files, invoice_files, invoice_rows=None,
) -> tuple[int, bool]:
    fingerprint = file_fingerprint(order_files, invoice_files, business_line)
    with get_engine().begin() as db:
        if db.dialect.name == "postgresql":
            db.execute(sql_text("SELECT pg_advisory_xact_lock(7264182605)"))
        overlaps = saved_document_overlaps(db, detail, invoice_rows, business_line)
        if overlaps:
            raise ValueError("Documentos ya registrados: " + "; ".join(overlaps) +
                             ". No se guardó esta carga. Retira los documentos repetidos y procesa nuevamente.")
        existing = db.execute(select(cargas_table.c.id).where(cargas_table.c.fingerprint == fingerprint)).first()
        values = dict(
            fecha=datetime.now(), cliente=cliente, usuario=usuario,
            linea_negocio=business_line,
            fill_rate=float(summary["fill_rate"]), venta_potencial=float(summary["venta_potencial"]),
            venta_facturada=float(summary["venta_facturada"]), venta_perdida=float(summary["venta_perdida"]),
            unidades_pedidas=float(summary["unidades_pedidas"]),
            unidades_facturadas=float(summary["unidades_facturadas"]),
            pedidos_archivos=len(order_files), facturas_archivos=len(invoice_files),
            nombres_pedidos=json.dumps([f.name for f in order_files], ensure_ascii=False),
            nombres_facturas=json.dumps([f.name for f in invoice_files], ensure_ascii=False),
            fingerprint=fingerprint,
        )
        if existing:
            run_id = int(existing.id)
            db.execute(update(cargas_table).where(cargas_table.c.id == run_id).values(**values))
            db.execute(delete(detalle_table).where(detalle_table.c.carga_id == run_id))
            created = False
        else:
            result = db.execute(insert(cargas_table).values(**values))
            run_id = int(result.inserted_primary_key[0])
            created = True
        records = []
        for _, row in detail.iterrows():
            record = {"carga_id": run_id}
            for column in DETAIL_COLUMNS:
                record[column] = str(row[column]) if column in ("oc", "codigo", "producto") else float(row[column])
            record["no_enviado_planta"] = float(row.get("no_enviado_planta", 0))
            record["excluido_fillrate"] = int(bool(row.get("excluido_fillrate", 0)))
            oc_date = row.get("fecha_oc")
            record["fecha_oc"] = pd.Timestamp(oc_date).date() if pd.notna(oc_date) else None
            records.append(record)
        db.execute(insert(detalle_table), records)
        if invoice_rows is not None:
            save_invoice_ledger(invoice_rows, business_line, connection=db)
    return run_id, created


def money(value: float) -> str:
    return f"${value:,.2f}"


def show_metrics(summary: dict) -> None:
    columns = st.columns(5)
    columns[0].metric("Fill Rate", f"{summary['fill_rate']:.2f}%")
    columns[1].metric("Venta potencial", money(summary["venta_potencial"]))
    columns[2].metric("Venta facturada", money(summary["venta_facturada"]))
    columns[3].metric("Total facturas con IVA", money(summary["total_con_iva"]))
    columns[4].metric("Venta dejada de facturar", money(summary["venta_perdida"]))
    st.caption(f"{summary['unidades_facturadas']:,.0f} de {summary['unidades_pedidas']:,.0f} unidades atendidas")


def show_pdf_diagnostics(diagnostics: list[dict]) -> None:
    """Show a compact preview for successful and failed PDF parsers."""
    if not diagnostics:
        return
    successful = sum(item["estado"] == "Correcto" for item in diagnostics)
    with st.expander(
        f"🔍 Diagnóstico de lectura PDF ({successful}/{len(diagnostics)} reconocidos)",
        expanded=successful != len(diagnostics),
    ):
        st.dataframe(
            pd.DataFrame(diagnostics),
            width="stretch",
            hide_index=True,
            column_config={
                "archivo": st.column_config.TextColumn("Archivo"),
                "tipo": st.column_config.TextColumn("Tipo"),
                "parser": st.column_config.TextColumn("Parser utilizado"),
                "productos": st.column_config.NumberColumn("Productos", format="%d"),
                "estado": st.column_config.TextColumn("Estado"),
                "motivo": st.column_config.TextColumn("Detalle"),
            },
        )


def show_reconciliation_audit(detail):
    audit = detail.attrs.get("reconciliation_audit")
    if not audit:
        return
    has_gap = audit["unidades_sin_cruce"] != 0 or audit["unidades_excedentes"] != 0
    has_inferred = not audit.get("ocs_inferidas", pd.DataFrame()).empty
    if has_gap:
        st.warning("Hay unidades facturadas sin cruce o superiores al pedido. Revisa el diagnóstico antes de guardar.")
    with st.expander("🔎 Control de conciliación: pedidos vs. facturas", expanded=has_gap or has_inferred or (float(detail["pedidas"].sum()) > 0 and float(detail["facturadas"].sum()) / float(detail["pedidas"].sum()) < 0.9)):
        cols = st.columns(4)
        cols[0].metric("Unidades leídas", f'{audit["unidades_leidas"]:,.0f}')
        cols[1].metric("Conciliadas", f'{audit["unidades_conciliadas"]:,.0f}')
        cols[2].metric("Sin cruce", f'{audit["unidades_sin_cruce"]:,.0f}')
        cols[3].metric("Excedentes", f'{audit["unidades_excedentes"]:,.0f}')
        st.caption("Las facturas sin cruce y los excedentes no se suman al Fill Rate del pedido.")
        if not audit.get("por_oc", pd.DataFrame()).empty:
            st.markdown("**Control por orden de compra**")
            st.dataframe(audit["por_oc"], hide_index=True, width="stretch",
                         column_config={"Fill Rate": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%.2f%%")})
        if not audit.get("por_factura", pd.DataFrame()).empty:
            st.markdown("**Facturas reconocidas y unidades leídas por documento**")
            st.dataframe(audit["por_factura"], hide_index=True, width="stretch")
        inferred = audit.get("ocs_inferidas", pd.DataFrame())
        if not inferred.empty:
            st.markdown("**Órdenes inferidas mediante códigos de producto y cantidades**")
            st.dataframe(inferred, hide_index=True, width="stretch")
        if not audit["sin_cruce"].empty:
            st.markdown("**Líneas de factura sin coincidencia de OC y producto**")
            st.dataframe(audit["sin_cruce"], hide_index=True, width="stretch")
        if not audit["excedentes"].empty:
            st.markdown("**Facturación superior a lo pedido**")
            st.dataframe(audit["excedentes"], hide_index=True, width="stretch")


def processing_tab() -> None:
    if st.session_state.get("role") not in ("admin", "supervisor", "operador"):
        return
    st.subheader("Procesar Fill Rate")
    st.write("Carga uno o varios pedidos y facturas en PDF. Los resultados se consolidan y guardan en el histórico.")
    business_line = st.selectbox(
        "Línea de negocio",
        BUSINESS_LINES,
        key="processing_business_line",
        help="Separa el Histórico y los Indicadores de Karay y Lácteos El Pino.",
    )
    left, right = st.columns(2)
    # Some customers deliver valid PDF documents without the .pdf extension
    # (for example El Rosado). Leaving the extension filter open lets those
    # files through; pdfplumber still validates their real content on reading.
    order_files = left.file_uploader(
        "Pedidos PDF (también sin extensión)", accept_multiple_files=True, key="orders"
    )
    invoice_files = right.file_uploader(
        "Facturas PDF (también sin extensión)", accept_multiple_files=True, key="invoices"
    )
    # The uploader's compact chips truncate filenames; show each complete name below.
    from html import escape
    def show_uploaded_names(column, files, heading):
        if not files:
            return
        names = "".join(
            f'<div style="font-size:13px;line-height:1.35;overflow-wrap:anywhere;padding:3px 0;">'
            f'{i}. {escape(str(file.name))}</div>'
            for i, file in enumerate(files, start=1)
        )
        with column:
            st.html(f'<div style="margin:0 0 5px;"><div style="font-size:12px;font-weight:600;margin-bottom:2px;">'
                    f'{heading} ({len(files)})</div>{names}</div>')
    show_uploaded_names(left, order_files, "Pedidos cargados")
    show_uploaded_names(right, invoice_files, "Facturas cargadas")
    meta_left, meta_right = st.columns(2)
    cliente = meta_left.text_input("Cliente (opcional)", placeholder="Ej. Corporación Favorita")
    usuario = meta_right.text_input("Responsable", value=st.session_state.get("username", "Operador"), disabled=True)

    action_left, action_right = st.columns(2)
    process_clicked = action_left.button("1. Procesar y revisar", width="stretch")

    if process_clicked:
        if not order_files or not invoice_files:
            st.error("Selecciona al menos un pedido y una factura PDF.")
            return
        with st.spinner("Leyendo y conciliando los documentos..."):
            order_rows, order_clients, order_warnings, order_diagnostics = parse_files(
                order_files, "pedido"
            )
            invoice_rows, invoice_clients, invoice_warnings, invoice_diagnostics = parse_files(
                invoice_files, "factura"
            )
            pdf_diagnostics = order_diagnostics + invoice_diagnostics
            st.session_state.pop("pending_result", None)
            if any(w.startswith("CONFLICTO:") for w in order_warnings + invoice_warnings):
                for warning in order_warnings + invoice_warnings:
                    st.warning(warning)
                st.error("Existen versiones diferentes de un documento. Corrige la carga antes de procesar.")
                return
            try:
                detail = reconcile(order_rows, invoice_rows)
            except ValueError as exc:
                st.error(str(exc))
                show_pdf_diagnostics(pdf_diagnostics)
                for warning in order_warnings + invoice_warnings:
                    st.warning(warning)
                return
            detail["no_enviado_planta"] = 0.0
            detail["excluido_fillrate"] = 0
            summary = totals(detail)
            st.session_state["fillrate_review_version"] = int(st.session_state.get("fillrate_review_version", 0)) + 1
            st.session_state["invalid_production_attribution"] = False
            detected_client = cliente.strip() or next(iter(order_clients + invoice_clients), "Sin especificar")
            st.session_state["pending_result"] = {
                "detail": detail,
                "summary": summary,
                "invoice_rows": invoice_rows,
                "cliente": detected_client,
                "usuario": usuario.strip() or "Operador",
                "business_line": business_line,
                "fingerprint": file_fingerprint(order_files, invoice_files, business_line),
                "warnings": order_warnings + invoice_warnings,
                "diagnostics": pdf_diagnostics,
            }
            st.session_state["last_result"] = (detail, summary)
            st.session_state["ranking_invoice_names"] = invoice_rows.reindex(columns=["codigo", "codigo_interno", "producto"]).drop_duplicates()
            st.session_state["ranking_business_line"] = business_line
        st.info(
            "Resultados procesados para revisión. Todavía no se guardaron en el Histórico "
            "ni se actualizó el Forecast. Revisa la información y luego pulsa Guardar."
        )
        show_pdf_diagnostics(pdf_diagnostics)
        for warning in order_warnings + invoice_warnings:
            st.warning(warning)

    pending_review = st.session_state.get("pending_result")
    if pending_review and pending_review["business_line"] == business_line:
        raw = pending_review["detail"].copy()
        if "excluido_fillrate" not in raw:
            raw["excluido_fillrate"] = 0
        version = st.session_state.get("fillrate_review_version", 0)
        # The options are per reconciled OC line, not global product codes.
        # Keep every raw row in storage so the audit and forecast stay intact.
        with st.expander("Excluir ítems del Fill Rate (por orden de compra)", expanded=False):
            st.caption("Selecciona los ítems que no deben evaluarse. Se excluyen sus unidades pedidas y facturadas del indicador, no del forecast ni de las facturas reales.")
            def line_label(idx):
                item = raw.loc[idx]
                return f"{item['oc']} | {item['codigo']} | {item['producto']} | Pedidas: {item['pedidas']:,.0f} · Facturadas: {item['facturadas']:,.0f}"
            selected = st.multiselect("Ítems a excluir", raw.index.tolist(),
                default=raw.index[raw["excluido_fillrate"].eq(1)].tolist(),
                format_func=line_label, key=f"fillrate_exclusions_{version}_{pending_review['fingerprint'][:12]}",
                placeholder="Buscar por OC, código de barras o producto")
            raw["excluido_fillrate"] = raw.index.isin(selected).astype(int)
            excluded = raw[raw["excluido_fillrate"].eq(1)]
            eligible = eligible_fillrate(raw)
            cols = st.columns(3)
            cols[0].metric("Ítems excluidos", len(excluded))
            cols[1].metric("Unidades pedidas excluidas", f"{excluded['pedidas'].sum():,.0f}")
            cols[2].metric("Fill Rate ajustado", f"{100*eligible['facturadas'].sum()/eligible['pedidas'].sum():.2f}%" if eligible["pedidas"].sum() else "N/D")
            if not excluded.empty:
                st.dataframe(excluded[["oc","codigo","producto","pedidas","facturadas","pendientes"]], hide_index=True, width="stretch")
        pending_review["detail"] = raw
        pending_review["summary"] = totals(eligible)
        st.session_state["last_result"] = (raw, pending_review["summary"])
    save_clicked = action_right.button(
        "2. Guardar y actualizar Forecast",
        type="primary",
        width="stretch",
        disabled="pending_result" not in st.session_state,
    )
    if save_clicked:
        pending = st.session_state.get("pending_result")
        if not pending or not order_files or not invoice_files:
            st.error("Primero carga los archivos y pulsa Procesar y revisar.")
        elif eligible_fillrate(pending["detail"])["pedidas"].sum() <= 0:
            st.error("Deja al menos un ítem con unidades pedidas para calcular el Fill Rate.")
        elif st.session_state.get("invalid_production_attribution"):
            st.error("Corrige primero las unidades excluidas del indicador de Producción.")
        elif business_line != pending["business_line"]:
            st.error("La línea de negocio cambió después de la revisión. Procesa nuevamente.")
        elif file_fingerprint(order_files, invoice_files, business_line) != pending["fingerprint"]:
            st.error("Los archivos cambiaron después de la revisión. Pulsa nuevamente Procesar y revisar.")
        else:
            try:
                with st.spinner("Guardando el Histórico y actualizando el Forecast..."):
                    run_id, created = save_run(
                        pending["detail"], pending["summary"], pending["cliente"],
                        pending["usuario"], pending["business_line"], order_files, invoice_files,
                        invoice_rows=pending["invoice_rows"],
                    )
            except ValueError as exc:
                st.warning(str(exc))
                return
            del st.session_state["pending_result"]
            if created:
                st.success(
                    f"Procesamiento #{run_id} guardado. El Histórico y el Forecast fueron actualizados."
                )
            else:
                st.info(
                    f"Procesamiento #{run_id} actualizado sin duplicados. El Forecast fue recalculado."
                )

    if "last_result" in st.session_state:
        raw_detail, summary = st.session_state["last_result"]
        detail = eligible_fillrate(raw_detail)
        show_reconciliation_audit(raw_detail)
        if len(raw_detail) != len(detail):
            st.caption(f"{len(raw_detail)-len(detail)} ítems excluidos del Fill Rate. El total de facturas con IVA conserva la facturación original.")
        regular_tab, attribution_tab = st.tabs(["📊 Cumplimiento general", "🏭 Incumplimientos de Producción"])
        with regular_tab:
            show_metrics(summary)
            customer_summary = customer_unit_summary(detail)
            if not customer_summary.empty:
                st.markdown("### Cumplimiento por cliente (unidades)")
                st.dataframe(customer_summary, width="stretch", hide_index=True, column_config={
                    "cliente": st.column_config.TextColumn("Cliente"),
                    "unidades_solicitadas": st.column_config.NumberColumn("Unidades solicitadas", format="%.0f"),
                    "unidades_facturadas": st.column_config.NumberColumn("Unidades facturadas", format="%.0f"),
                    "unidades_pendientes": st.column_config.NumberColumn("Unidades pendientes", format="%.0f"),
                    "cumplimiento": st.column_config.ProgressColumn(
                        "Cumplimiento", min_value=0, max_value=100, format="%.2f%%"
                    ),
                })
                st.download_button(
                    "Descargar resumen por cliente CSV",
                    customer_summary.to_csv(index=False).encode("utf-8-sig"),
                    "cumplimiento_por_cliente.csv",
                    "text/csv",
                )
            st.markdown("#### Detalle completo de cumplimiento")
            rank_col1, rank_col2, rank_col3 = st.columns([1, 1, 2])
            rank_pending = rank_col1.toggle(
                "Solo incumplidos", value=True, key="full_detail_pending"
            )
            rank_view = rank_col2.selectbox(
                "Agrupar por", ["Producto (SKU)", "Orden de compra"],
                key="full_detail_view",
            )
            rank_orders = {
                "Mayor cantidad incumplida": "pendientes",
                "Mayor venta perdida ($)": "venta_perdida",
                "Menor Fill Rate (%)": "fill_rate",
            }
            rank_order = rank_col3.selectbox(
                "Ordenar por", list(rank_orders), key="full_detail_order"
            )
            ranking_line = st.session_state.get(
                "ranking_business_line",
                st.session_state.get("pending_result", {}).get("business_line", business_line),
            )
            ranking_invoices = st.session_state.get("ranking_invoice_names")
            if ranking_invoices is None:
                ranking_invoices = st.session_state.get("pending_result", {}).get("invoice_rows")
            try:
                name_sources = ranking_name_sources(ranking_line, ranking_invoices)
            except Exception:
                name_sources = [ranking_invoices] if ranking_invoices is not None else []
                st.warning("No se pudieron consultar las descripciones históricas. Se muestran las disponibles en esta carga.")
            named_detail = ranking_full_names(detail, name_sources)
            ranked_detail = fulfillment_ranking(
                named_detail, by_product=rank_view == "Producto (SKU)",
                pending_only=rank_pending, order_by=rank_orders[rank_order],
            )
            st.caption(
                "La vista por producto consolida las OC por código, aunque sus nombres sean diferentes. "
                "Se utiliza la descripción más completa disponible en pedidos, facturas y registros de Forecast/Producción. "
                "Los indicadores generales no cambian."
            )
            if ranked_detail.empty:
                st.info("No hay productos que coincidan con la selección.")
            st.dataframe(
                ranked_detail, width="stretch", hide_index=True,
                column_config={
                    "producto": st.column_config.TextColumn("Descripción completa del producto", width=420),
                    "fill_rate": st.column_config.NumberColumn("Fill Rate", format="%.2f%%"),
                    "precio_unitario": st.column_config.NumberColumn("Precio unitario", format="$%.2f"),
                    "venta_potencial": st.column_config.NumberColumn("Venta potencial", format="$%.2f"),
                    "venta_facturada": st.column_config.NumberColumn("Venta facturada", format="$%.2f"),
                    "venta_perdida": st.column_config.NumberColumn("Venta perdida", format="$%.2f"),
                },
            )
            st.download_button(
                "Descargar selección del ranking CSV",
                ranked_detail.to_csv(index=False).encode("utf-8-sig"),
                "fill_rate_ranking.csv", "text/csv",
            )
            st.download_button(
                "Descargar detalle completo CSV",
                raw_detail.to_csv(index=False).encode("utf-8-sig"),
                "fill_rate_completo.csv", "text/csv",
            )
            st.divider()
            st.markdown("#### Análisis rápido por marca")

            st.caption("Selecciona una marca para revisar sus productos de inmediato.")
            st.markdown("""
            <style>
            .st-key-detail_quick_brand [data-testid="stSegmentedControl"] button {
                min-height: 58px !important;
                min-width: 145px !important;
                padding: 14px 26px !important;
                font-size: 22.5px !important;
                font-weight: 650 !important;
                border-radius: 12px !important;
            }
            .st-key-detail_quick_brand [data-testid="stSegmentedControl"] {
                gap: 12px !important;
                flex-wrap: wrap !important;
            }
            </style>
            """, unsafe_allow_html=True)
            marca = st.segmented_control(
                "Marca", ["Todas", "El Artesanal", "El Pino", "Otros"],
                default="Todas", selection_mode="single",
                key="detail_quick_brand",
            )
            q1, q2 = st.columns([3, 1])
            search_value = q1.text_input(
                "Buscar producto, código u OC", placeholder="Escribe Ghee, Yogurt, un código o una OC...",
                key="detail_quick_search"
            ).strip()
            pending_only = q2.toggle(
                "Solo incumplidos", key="detail_quick_pending"
            )
            filtered_detail = detail.copy()
            product_names = filtered_detail["producto"].fillna("").astype(str).str.upper()
            brand_values = product_names.map(
                lambda value: "El Artesanal" if "ARTESANAL" in value
                else "El Pino" if "EL PINO" in value else "Otros"
            )
            if marca != "Todas":
                filtered_detail = filtered_detail[brand_values == marca]
            if pending_only:
                filtered_detail = filtered_detail[filtered_detail["pendientes"] > 0]
            if search_value:
                match = filtered_detail[["producto", "codigo", "oc"]].fillna("").astype(str).apply(
                    lambda col: col.str.contains(search_value, case=False, regex=False)
                ).any(axis=1)
                filtered_detail = filtered_detail[match]
            with st.expander("⚙️ Más filtros", expanded=False):
                client_options = sorted(detail["cliente"].dropna().unique().tolist())
                selected_clients = st.multiselect(
                    "Clientes", client_options, default=client_options,
                    key="detail_advanced_clients"
                )
                min_fill, max_fill = st.slider(
                    "Rango de Fill Rate por producto (%)", 0, 100, (0, 100),
                    key="detail_advanced_fill"
                )
            filtered_detail = filtered_detail[
                filtered_detail["cliente"].isin(selected_clients)
                & filtered_detail["fill_rate"].between(min_fill, max_fill)
            ]
            ordered = float(filtered_detail["pedidas"].sum())
            delivered = float(filtered_detail["facturadas"].sum())
            pending_units = float(filtered_detail["pendientes"].sum())
            subset_rate = 100 * delivered / ordered if ordered else 0.0
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Fill Rate selección", f"{subset_rate:.2f}%" if ordered else "—")
            m2.metric("Pedidas", f"{ordered:,.0f}")
            m3.metric("Facturadas", f"{delivered:,.0f}")
            m4.metric("Pendientes", f"{pending_units:,.0f}")
            st.caption(
                f"{len(filtered_detail)} de {len(detail)} filas · Estas cifras corresponden solo al filtro. "
                "Los indicadores generales de arriba no cambian."
            )
            compact = filtered_detail[[
                "producto", "pedidas", "facturadas", "pendientes", "fill_rate"
            ]].copy()
            st.dataframe(
                compact, width="stretch", hide_index=True,
                column_config={
                    "producto": st.column_config.TextColumn("Producto", width="large"),
                    "pedidas": st.column_config.NumberColumn("Pedidas", format="%.0f"),
                    "facturadas": st.column_config.NumberColumn("Facturadas", format="%.0f"),
                    "pendientes": st.column_config.NumberColumn("Pendientes", format="%.0f"),
                    "fill_rate": st.column_config.ProgressColumn(
                        "Cumplimiento", min_value=0, max_value=100, format="%.1f%%"
                    ),
                },
            )
            st.download_button(
                "Descargar selección CSV",
                filtered_detail.to_csv(index=False).encode("utf-8-sig"),
                "fill_rate_filtrado.csv", "text/csv"
            )

        with attribution_tab:
            st.write("Clasifica los incumplimientos sin modificar el cumplimiento general.")
        # The general customer Fill Rate remains unchanged. Only missing units
        # explicitly not sent to the plant are removed from the plant denominator.
        pending_review = st.session_state.get("pending_result")
        if pending_review:
            st.markdown("### 🏭 Clasificar incumplimientos de Producción")
            st.caption(
                "De forma predeterminada, todo pendiente se atribuye a Producción. "
                "En 'No enviado a planta' escribe las unidades pendientes que "
                "Comercial no solicitó fabricar (por ejemplo, el Ghee). "
                "Puedes excluir parcialmente un producto."
            )
            review = pending_review["detail"].copy()
            if "no_enviado_planta" not in review:
                review["no_enviado_planta"] = 0.0
            missing = eligible_fillrate(review)
            missing = missing[missing["pendientes"] > 0].copy()
            if not missing.empty:
                editor = st.data_editor(
                    missing[["cliente", "oc", "codigo", "producto", "pedidas", "facturadas",
                             "pendientes", "no_enviado_planta"]],
                    key=f"production_attribution_editor_{st.session_state.get('fillrate_review_version', 0)}_{hashlib.sha256(repr(missing.index.tolist()).encode()).hexdigest()[:12]}",
                    hide_index=True, width="stretch", num_rows="fixed",
                    disabled=["cliente", "oc", "codigo", "producto", "pedidas", "facturadas", "pendientes"],
                    column_config={
                        "no_enviado_planta": st.column_config.NumberColumn(
                            "No enviado a planta (unidades)", min_value=0, step=1,
                            help="Solo unidades pendientes que NO fueron enviadas a Producción.",
                        ),
                    },
                )
                exclusions = pd.to_numeric(editor["no_enviado_planta"], errors="coerce")
                bad = exclusions.isna() | (exclusions < 0) | (exclusions > missing["pendientes"] + 0.000001)
                if bad.any():
                    st.error("Las unidades no enviadas a planta deben estar entre 0 y las unidades pendientes de cada fila.")
                    st.session_state["invalid_production_attribution"] = True
                else:
                    st.session_state["invalid_production_attribution"] = False
                    review.loc[missing.index, "no_enviado_planta"] = exclusions
                    pending_review["detail"] = review
                    st.session_state["last_result"] = (review, pending_review["summary"])
            else:
                st.info("Todos los productos están cumplidos; no hay pendientes que clasificar.")
                st.session_state["invalid_production_attribution"] = False


            if st.session_state.get("pending_result"):
                detail = eligible_fillrate(st.session_state["pending_result"]["detail"])
            excluded = float(detail.get("no_enviado_planta", pd.Series(dtype=float)).sum())
            plant_requested = float(detail["pedidas"].sum()) - excluded
            billed = float(detail["facturadas"].sum())
            rate = 100 * billed / plant_requested if plant_requested else 100.0
            c1, c2, c3 = st.columns(3)
            c1.metric("Fill Rate Producción", f"{rate:.2f}%")
            c2.metric("Unidades incumplidas por planta", f"{max(plant_requested - billed, 0):,.0f}")
            c3.metric("Unidades no enviadas a planta", f"{excluded:,.0f}")
            st.download_button("Descargar clasificación CSV", detail.to_csv(index=False).encode("utf-8-sig"), "incumplimientos_produccion.csv", "text/csv")


def history_tab() -> None:
    if st.session_state.get("role") not in ("admin", "jefe"):
        return
    can_edit = st.session_state.get("role") == "admin"
    st.subheader("Histórico")
    if st.session_state.get("role") == "admin":
        with st.expander("🗑️ Reiniciar TODOS los datos de KARAY y DISLUB"):
            st.warning(
                "Elimina permanentemente todos los pedidos, facturas, históricos, exclusiones "
                "del Fill Rate, forecasts mensuales y diarios, registros de producción y causas "
                "de incumplimiento de ambas empresas. Solo conserva usuarios, roles y configuración. "
                "Esta operación no se puede deshacer."
            )
            with get_engine().connect() as db:
                from sqlalchemy import func
                def count_rows(table):
                    return db.execute(select(func.count()).select_from(table)).scalar_one()
                runs = count_rows(cargas_table)
                details = count_rows(detalle_table)
                invoices = count_rows(facturas_acumuladas_table)
                forecasts = count_rows(forecast_table)
                forecast_details = count_rows(forecast_detalle_table)
                daily = count_rows(forecast_diario_table)
                production = count_rows(produccion_table) + count_rows(produccion_detalle_table)
                causes = count_rows(plant_actions_table)
            cols = st.columns(3)
            cols[0].metric("Procesamientos", runs)
            cols[1].metric("Detalles de pedidos", details)
            cols[2].metric("Líneas de facturas", invoices)
            cols = st.columns(3)
            cols[0].metric("Forecasts mensuales", forecasts)
            cols[1].metric("Registros diarios de forecast", daily)
            cols[2].metric("Registros de producción y causas", production + causes)
            confirmation = st.text_input(
                "Escribe BORRAR TODO para confirmar el reinicio completo de ambas empresas",
                key="confirm_reset_all_data",
            )
            if st.button(
                "Borrar todos los datos de KARAY y DISLUB", type="primary",
                disabled=confirmation.strip() != "BORRAR TODO" or not any(
                    (runs, details, invoices, forecasts, forecast_details, daily, production, causes)),
                key="reset_all_data_button",
            ):
                try:
                    clear_operational_data()
                except Exception:
                    st.error("No se pudo completar el reinicio. No se confirmó la eliminación.")
                else:
                    # Retain login only; remove stale review results and all UI selections.
                    keep = {"authenticated", "username", "role", "user_id"}
                    for key in list(st.session_state.keys()):
                        if key not in keep:
                            st.session_state.pop(key, None)
                    st.session_state["operations_reset_success"] = True
                    st.rerun()
        if st.session_state.pop("operations_reset_success", False):
            st.success("Datos comerciales y de planificación eliminados de ambas empresas. Usuarios y permisos conservados.")

    with get_engine().connect() as db:
        history = pd.read_sql(select(cargas_table).order_by(cargas_table.c.fecha.desc()), db)

    if history.empty:
        st.info("Todavía no hay procesamientos guardados.")
        return
    history["fecha_dt"] = pd.to_datetime(history["fecha"])
    c1, c2, c3, c4 = st.columns(4)
    start = c1.date_input("Desde", value=history["fecha_dt"].dt.date.min())
    end = c2.date_input("Hasta", value=date.today())
    clients = sorted(x for x in history["cliente"].dropna().unique() if x)
    client = c3.selectbox("Cliente", ["Todos", *clients])
    business_line = c4.selectbox("Línea de negocio", ["Todas", *BUSINESS_LINES], key="history_line")
    filtered = history[(history["fecha_dt"].dt.date >= start) & (history["fecha_dt"].dt.date <= end)]
    if client != "Todos":
        filtered = filtered[filtered["cliente"] == client]
    if business_line != "Todas":
        filtered = filtered[filtered["linea_negocio"] == business_line]
    display = filtered[["id", "fecha_dt", "linea_negocio", "cliente", "usuario", "fill_rate", "venta_perdida", "pedidos_archivos", "facturas_archivos"]].copy()
    display.columns = ["ID", "Fecha", "Línea de negocio", "Cliente", "Usuario", "Fill Rate", "Venta perdida", "Pedidos", "Facturas"]
    st.dataframe(display, width="stretch", hide_index=True, column_config={
        "Fecha": st.column_config.DatetimeColumn(format="DD/MM/YYYY HH:mm"),
        "Fill Rate": st.column_config.NumberColumn(format="%.2f%%"),
        "Venta perdida": st.column_config.NumberColumn(format="$%.2f"),
    })
    if filtered.empty:
        return
    selected = st.selectbox(
        "Ver detalle del procesamiento",
        [None, *filtered["id"].tolist()],
        format_func=lambda x: "Selecciona una carga" if x is None else f"Procesamiento #{x}",
        index=0,
        key="selected_history_run",
    )
    if selected is None:
        st.info("Selecciona una carga para ver su detalle" + (" o eliminarla individualmente." if can_edit else "."))
        return
    selected_row = history.loc[history["id"] == int(selected)].iloc[0]
    try:
        selected_orders = json.loads(selected_row.get("nombres_pedidos") or "[]")
    except (TypeError, json.JSONDecodeError):
        selected_orders = []
    try:
        selected_invoices = json.loads(selected_row.get("nombres_facturas") or "[]")
    except (TypeError, json.JSONDecodeError):
        selected_invoices = []

    if can_edit:
        with st.expander("✏️ Modificar o eliminar esta carga"):
            st.error(
                f"Se eliminará únicamente el procesamiento #{selected}, del "
                f"{pd.to_datetime(selected_row['fecha']).strftime('%d/%m/%Y %H:%M')}, "
                f"cliente {selected_row.get('cliente') or 'sin cliente'}."
            )
            st.write(
                "Elimina este procesamiento para corregir sus archivos y volverlos a cargar desde "
                "**📦 Procesar pedidos**. También se retirarán sus facturas del acumulado de indicadores."
            )
            files_left, files_right = st.columns(2)
            files_left.caption("Pedidos de esta carga")
            files_left.write("\n".join(f"• {name}" for name in selected_orders) or "Sin archivos registrados")
            files_right.caption("Facturas de esta carga")
            files_right.write("\n".join(f"• {name}" for name in selected_invoices) or "Sin archivos registrados")
            confirmation_id = st.text_input(
                f"Para confirmar, escribe el número {selected}",
                key=f"confirm_delete_run_{selected}",
                placeholder=str(selected),
            )
            if st.button(
                f"Eliminar solamente el procesamiento #{selected}",
                type="primary",
                disabled=confirmation_id.strip() != str(selected),
                key=f"delete_run_{selected}",
            ):
                delete_saved_run(int(selected))
                st.session_state.pop("last_result", None)
                st.session_state.pop("pending_result", None)
                st.success(
                    f"Procesamiento #{selected} eliminado. Ya puedes corregir y volver a cargar sus archivos."
                )
                st.rerun()

    else:
        with st.expander("Archivos de esta carga"):
            files_left, files_right = st.columns(2)
            files_left.caption("Pedidos")
            files_left.write("\n".join(f"• {name}" for name in selected_orders) or "Sin archivos registrados")
            files_right.caption("Facturas")
            files_right.write("\n".join(f"• {name}" for name in selected_invoices) or "Sin archivos registrados")

    detail_columns = [detalle_table.c[c] for c in DETAIL_COLUMNS] + [detalle_table.c.excluido_fillrate, detalle_table.c.no_enviado_planta]
    with get_engine().connect() as db:
        detail = pd.read_sql(
            select(*detail_columns).where(detalle_table.c.carga_id == int(selected)).order_by(detalle_table.c.oc, detalle_table.c.producto),
            db,
        )
    eligible = eligible_fillrate(detail)
    if len(detail) != len(eligible):
        st.caption(f"{len(detail)-len(eligible)} ítems excluidos del Fill Rate. Se conservan en este histórico.")
    if "no_enviado_planta" in eligible:
        excluded = float(eligible["no_enviado_planta"].sum())
        requested_plant = float(eligible["pedidas"].sum()) - excluded
        billed_plant = float(eligible["facturadas"].sum())
        st.metric("Fill Rate Producción (histórico)",
                  f"{100 * billed_plant / requested_plant if requested_plant else 100:.2f}%")
    st.dataframe(detail, width="stretch", hide_index=True, column_config={"excluido_fillrate": st.column_config.NumberColumn("Excluido del Fill Rate (1=Sí)")})
    st.download_button("Descargar este detalle", detail.to_csv(index=False).encode("utf-8-sig"), f"fill_rate_{selected}.csv", "text/csv")


def forecast_performance(order_detail, forecast_rows):
    plan = forecast_rows[["codigo_interno", "producto", "forecast"]].copy()
    plan["codigo_interno"] = plan["codigo_interno"].astype(str)
    if order_detail.empty:
        real = pd.DataFrame(columns=["codigo_interno", "pedido_real", "facturado", "producto_real"])
    else:
        real = order_detail.groupby("codigo_interno", as_index=False).agg(
            pedido_real=("pedidas", "sum"), facturado=("facturadas", "sum"), producto_real=("producto", "first"))
        real["codigo_interno"] = real["codigo_interno"].astype(str)
    report = plan.merge(real, on="codigo_interno", how="outer")
    report["producto"] = report["producto"].fillna(report["producto_real"]).fillna("")
    for col in ("forecast", "pedido_real", "facturado"):
        report[col] = pd.to_numeric(report[col], errors="coerce").fillna(0.0)
    report["avance"] = 100 * report["pedido_real"] / report["forecast"].where(report["forecast"] > 0)
    report["diferencia"] = report["forecast"] - report["pedido_real"]
    report["error_absoluto"] = report["diferencia"].abs()
    return report


def dairy_period_dashboard(forecast_id, selected_period, indicator_line):
    import altair as alt
    st.markdown("#### Evolución del forecast | día, semana y mes")
    daily = read_sql_with_retry(select(forecast_diario_table.c.fecha,
        forecast_diario_table.c.unidades, forecast_diario_table.c.codigo_interno).where(
        forecast_diario_table.c.forecast_id == forecast_id))
    if daily.empty:
        st.info("Vuelve a cargar el Excel original de El Pino para habilitar el forecast diario y semanal. El total mensual guardado no permite reconstruir la distribución real.")
        return
    start = pd.Timestamp(selected_period + "-01")
    end = start + pd.offsets.MonthBegin(1)
    invoice = read_sql_with_retry(select(facturas_acumuladas_table.c.fecha_documento,
        facturas_acumuladas_table.c.unidades, facturas_acumuladas_table.c.ean,
        facturas_acumuladas_table.c.codigo_interno, facturas_acumuladas_table.c.producto).where(
        facturas_acumuladas_table.c.linea_negocio == indicator_line,
        facturas_acumuladas_table.c.fecha_documento >= start.date(),
        facturas_acumuladas_table.c.fecha_documento < end.date()))
    orders = read_sql_with_retry(select(detalle_table.c.fecha_oc, detalle_table.c.pedidas,
        detalle_table.c.codigo, detalle_table.c.producto).select_from(
        detalle_table.join(cargas_table, detalle_table.c.carga_id == cargas_table.c.id)).where(
        cargas_table.c.linea_negocio == indicator_line,
        detalle_table.c.fecha_oc >= start.date(), detalle_table.c.fecha_oc < end.date()))
    if not invoice.empty:
        invoice = invoice[~invoice.rename(columns={"ean": "codigo"}).apply(excluded_product, axis=1)]
    if not orders.empty:
        orders = orders[~orders.apply(excluded_product, axis=1)]
    # Actual dates are independent of upload date. Missing source dates are
    # never filled in with a guessed distribution.
    dated = daily.assign(Dia=pd.to_datetime(daily["fecha"])).groupby("Dia")["unidades"].sum()
    billed = invoice.assign(Dia=pd.to_datetime(invoice["fecha_documento"])).groupby("Dia")["unidades"].sum()
    requested = orders.assign(Dia=pd.to_datetime(orders["fecha_oc"])).groupby("Dia")["pedidas"].sum()
    calendar = pd.DataFrame(index=pd.date_range(start, end-pd.Timedelta(days=1), freq="D"))
    calendar["Forecast"] = dated
    calendar["Facturado"] = billed
    calendar["Pedidos con fecha"] = requested
    calendar["Facturado"] = calendar["Facturado"].fillna(0)
    calendar["Pedidos con fecha"] = calendar["Pedidos con fecha"].fillna(0)
    today = pd.Timestamp(date.today())
    # Do not label future dates as unfulfilled.
    elapsed = calendar.index < today
    calendar.loc[~elapsed & calendar["Facturado"].eq(0), "Facturado"] = float("nan")
    calendar.loc[~elapsed & calendar["Pedidos con fecha"].eq(0), "Pedidos con fecha"] = float("nan")
    mode = st.radio("Vista del forecast", ["Diario", "Semanal", "Mensual"],
                    index=1, horizontal=True, key=f"dairy_view_{selected_period}")
    cutoff = min(today, end)
    completed = calendar[calendar.index < cutoff]
    planned_to_date = float(completed["Forecast"].sum())
    billed_to_date = float(completed["Facturado"].sum())
    cards = st.columns(3)
    cards[0].metric("Forecast hasta ayer", f"{planned_to_date:,.0f}")
    cards[1].metric("Facturado hasta ayer", f"{billed_to_date:,.0f}")
    cards[2].metric("Alcance hasta ayer", f"{100*billed_to_date/planned_to_date:.1f}%" if planned_to_date else "N/D")
    display = calendar.copy()
    if mode == "Semanal":
        weeks = display.index - pd.to_timedelta(display.index.weekday, unit="D")
        display = display.groupby(weeks).sum(min_count=1)
        display.index = [f"S{d.isocalendar().week:02d} | {max(d,start):%d/%m}–{min(d+pd.Timedelta(days=6),end-pd.Timedelta(days=1)):%d/%m}" for d in display.index]
    elif mode == "Mensual":
        display = pd.DataFrame([display.sum(min_count=1)], index=[selected_period])
    else:
        display.index = display.index.strftime("%d/%m")
    display.index.name = "Periodo"
    display = display.reset_index()
    display["Alcance facturado"] = 100 * display["Facturado"] / display["Forecast"].where(display["Forecast"] > 0)
    chart = display.melt(id_vars=["Periodo"], value_vars=["Forecast", "Facturado"],
                         var_name="Indicador", value_name="Unidades").dropna(subset=["Unidades"])
    if not chart.empty:
        plot = alt.Chart(chart).mark_bar().encode(
            x=alt.X("Periodo:N", sort=display["Periodo"].tolist(), title=None,
                    axis=alt.Axis(labelAngle=-45 if mode == "Diario" else 0)),
            xOffset="Indicador:N", y=alt.Y("Unidades:Q", title="Unidades"),
            color=alt.Color("Indicador:N", scale=alt.Scale(domain=["Forecast", "Facturado"],
                       range=["#94A3B8", "#3265B7"])),
            tooltip=[alt.Tooltip("Periodo:N"), alt.Tooltip("Indicador:N"), alt.Tooltip("Unidades:Q", format=",.0f")]
        ).properties(height=240)
        st.altair_chart(plot, use_container_width=True)
    st.dataframe(display, hide_index=True, width="stretch", height=min(420, 40+35*len(display)),
        column_config={
            "Forecast": st.column_config.NumberColumn(format="%.0f"),
            "Facturado": st.column_config.NumberColumn(format="%.0f"),
            "Pedidos con fecha": st.column_config.NumberColumn(format="%.0f"),
            "Alcance facturado": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%.1f%%")
        })
    st.caption("Forecast = unidades del Excel original; facturación = fecha de emisión del comprobante; pedidos = fecha Elabora de OC. Los pedidos históricos sin fecha original no aparecen en el desglose. Las semanas son de lunes a domingo y se limitan al mes seleccionado. El día actual puede estar incompleto.")


def forecast_accuracy_dashboard(order_detail, forecast_rows, indicator_line, selected_period, end_dt, forecast_id=None):
    import altair as alt
    closed = date.today() >= end_dt.date()
    st.markdown(f"### Control del forecast | {indicator_line}")
    st.caption(f"Periodo: {selected_period} · " + ("Mes cerrado" if closed else "Mes abierto"))
    report = forecast_performance(order_detail, forecast_rows)
    plan = float(report["forecast"].sum())
    actual = float(report["pedido_real"].sum())
    advance = 100 * actual / plan if plan > 0 else None
    wape = 100 * report["error_absoluto"].sum() / actual if actual > 0 else None
    cards = st.columns(4)
    cards[0].metric("Forecast (u)", f"{plan:,.0f}")
    cards[1].metric("Pedidos acumulados (u)", f"{actual:,.0f}")
    cards[2].metric("Avance general", f"{advance:.1f}%" if advance is not None else "N/D")
    cards[3].metric("Brecha neta (u)", f"{plan-actual:,.0f}")
    if advance is not None:
        st.progress(min(max(advance / 100, 0.0), 1.0))
    if not closed:
        st.info("Mes abierto: la brecha pendiente no implica sobreestimación definitiva. Exactitud al cierre.")
    cards = st.columns(4)
    cards[0].metric("Exactitud al cierre", f"{max(0, 100-wape):.1f}%" if closed and wape is not None else "N/D")
    cards[1].metric("SKU sin pedidos", int(((report["forecast"] > 0) & (report["pedido_real"] == 0)).sum()))
    cards[2].metric("SKU sobre forecast", int(((report["forecast"] > 0) & (report["pedido_real"] > report["forecast"])).sum()))
    cards[3].metric("Pedidos sin forecast (u)", f'{report.loc[report["forecast"].eq(0), "pedido_real"].sum():,.0f}')

    if indicator_line == "Lácteos El Pino":
        dairy_period_dashboard(forecast_id, selected_period, indicator_line)

    groups = ["0% · Sin pedidos", ">0% a <50%", "50% a <88%", "88% a <100%",
              "100% a 112%", ">112%", "Sin forecast", "Sin movimiento"]
    def bucket(row):
        if row.forecast <= 0:
            return groups[6] if row.pedido_real > 0 else groups[7]
        if row.pedido_real == 0:
            return groups[0]
        if row.avance < 50:
            return groups[1]
        if row.avance < 88:
            return groups[2]
        if row.avance < 100:
            return groups[3]
        return groups[4] if row.avance <= 112 else groups[5]
    report["estado"] = report.apply(bucket, axis=1)
    st.markdown("#### Top 10 productos pendientes de facturar")
    st.caption("Unidades que faltan para alcanzar el forecast mensual. Ordenados de mayor a menor pendiente.")
    priority = report[report["forecast"] > 0].copy()
    priority["pendiente_facturar"] = (priority["forecast"] - priority["facturado"]).clip(lower=0)
    total_pending = float(priority["pendiente_facturar"].sum())
    priority = priority[priority["pendiente_facturar"] > 0].sort_values(
        ["pendiente_facturar", "codigo_interno"], ascending=[False, True]).head(10).copy()
    if priority.empty:
        st.info("No hay productos pendientes de alcanzar el forecast de facturación.")
    else:
        priority["SKU"] = priority["producto"].str.slice(0, 72) + " | " + priority["codigo_interno"]
        priority["avance_facturado"] = 100 * priority["facturado"] / priority["forecast"]
        ordered = priority["SKU"].tolist()
        axis_y = alt.Y("SKU:N", sort=ordered, title=None,
                       axis=alt.Axis(labelLimit=420, labelOverlap=False, labelFontSize=11))
        axis_x = alt.Scale(domain=[0, max(1.0, float(priority["pendiente_facturar"].max()) * 1.25)])
        base = alt.Chart(priority).encode(
            y=axis_y, x=alt.X("pendiente_facturar:Q", scale=axis_x, title="Unidades pendientes de facturar"),
            tooltip=[alt.Tooltip("producto:N", title="Producto"),
                     alt.Tooltip("forecast:Q", title="Forecast (u)", format=",.0f"),
                     alt.Tooltip("facturado:Q", title="Facturado (u)", format=",.0f"),
                     alt.Tooltip("pendiente_facturar:Q", title="Pendiente (u)", format=",.0f"),
                     alt.Tooltip("avance_facturado:Q", title="Avance (%)", format=".1f")])
        bars = base.mark_bar(size=17, color="#D43848")
        labels = base.mark_text(align="left", dx=6, fontWeight="bold", fontSize=12).encode(
            text=alt.Text("pendiente_facturar:Q", format=",.0f"))
        st.altair_chart((bars + labels).properties(height=max(100, len(priority)*38)), use_container_width=True)
        top_pending = float(priority["pendiente_facturar"].sum())
        st.caption(f"Estos {len(priority)} productos concentran {top_pending:,.0f} unidades pendientes "
                   f"({100*top_pending/total_pending:.1f}% del total pendiente de facturar). "
                   "El detalle y porcentaje de avance de todos los productos se muestran en la tabla inferior.")
    st.markdown("#### Avance de facturación por producto")
    st.caption("Avance = unidades facturadas / forecast del SKU. Los indicadores de exactitud anteriores siguen comparando pedidos reales con forecast.")
    billing = report.copy()
    billing["avance"] = 100 * billing["facturado"] / billing["forecast"].where(billing["forecast"] > 0)
    billing["diferencia"] = billing["forecast"] - billing["facturado"]
    billing_groups = ["0% · Sin facturación", ">0% a <50%", "50% a <88%", "88% a <100%",
                      "100% a 112%", ">112%", "Facturado sin forecast", "Sin movimiento"]
    def billing_bucket(row):
        if row.forecast <= 0:
            return billing_groups[6] if row.facturado > 0 else billing_groups[7]
        if row.facturado == 0:
            return billing_groups[0]
        if row.avance < 50:
            return billing_groups[1]
        if row.avance < 88:
            return billing_groups[2]
        if row.avance < 100:
            return billing_groups[3]
        return billing_groups[4] if row.avance <= 112 else billing_groups[5]
    billing["estado"] = billing.apply(billing_bucket, axis=1)
    cols = st.columns(2)
    states = cols[0].multiselect("Filtrar por avance de cada producto", billing_groups,
        key=f"forecast_billing_states_{indicator_line}", placeholder="Todos los rangos")
    search = cols[1].text_input("Buscar código o producto", key=f"forecast_search_{indicator_line}")
    cols = st.columns(2)
    custom = cols[0].checkbox("Filtrar por porcentaje exacto", key=f"forecast_custom_{indicator_line}")
    order = cols[1].selectbox("Ordenar por", ["Avance: menor a mayor", "Avance: mayor a menor",
        "Mayor forecast", "Mayor facturación", "Mayor brecha pendiente"], key=f"forecast_billing_sort_{indicator_line}", index=2)
    filtered = billing.copy()
    if states:
        filtered = filtered[filtered["estado"].isin(states)]
    if search.strip():
        term = search.strip()
        filtered = filtered[filtered["producto"].str.contains(term, case=False, regex=False, na=False) |
                            filtered["codigo_interno"].str.contains(term, case=False, regex=False, na=False)]
    if custom:
        upper = int(max(150.0, float(billing["avance"].max()) if billing["avance"].notna().any() else 150.0)) + 1
        lo, hi = st.slider("Avance por producto (%)", 0, upper, (0, upper),
                           key=f"forecast_billing_range_{indicator_line}_{selected_period}_{upper}")
        filtered = filtered[filtered["avance"].between(lo, hi)]
    sort_col, ascending = {
        "Avance: menor a mayor": ("avance", True), "Avance: mayor a menor": ("avance", False),
        "Mayor forecast": ("forecast", False), "Mayor facturación": ("facturado", False),
        "Mayor brecha pendiente": ("diferencia", False),
    }[order]
    filtered = filtered.sort_values(sort_col, ascending=ascending, na_position="last")
    st.caption(f"{len(filtered):,} de {len(billing):,} productos · Sin forecast = avance no aplicable.")
    display = filtered[["codigo_interno", "producto", "forecast", "facturado", "avance"]].copy()
    st.dataframe(display, hide_index=True, width="stretch", height=560, column_config={
        "codigo_interno": st.column_config.TextColumn("Código", width="small"),
        "producto": st.column_config.TextColumn("Producto", width="large"),
        "forecast": st.column_config.NumberColumn("Forecast", format="%.0f"),
        "facturado": st.column_config.NumberColumn("Facturado", format="%.0f"),
        "avance": st.column_config.ProgressColumn("Avance", min_value=0, max_value=100,
            format="%.1f%%", width="medium", help="100% de la barra representa el forecast completo. El porcentaje puede superar el 100%."),
    })
    st.download_button("Descargar productos filtrados CSV", display.to_csv(index=False).encode("utf-8-sig"),
        file_name=f"forecast_{indicator_line}_{selected_period}.csv", mime="text/csv",
        key=f"forecast_filtered_{indicator_line}_{selected_period}")
    st.caption("Unidades facturadas registradas en el periodo. La barra representa el 100% del forecast; el porcentaje indica el avance real.")


def plant_meeting_dashboard(history, ranking_detail, forecast_rows, resolve_product,
                            indicator_line, selected_period, target, week_start):
    """Plant meeting: observed gaps and manually confirmed causes, never automatic blame."""
    if st.session_state.get("role") not in ("admin", "jefe"):
        return
    st.divider()
    st.markdown("### Mesa de trabajo | Comercial y Planta")
    st.caption("Revisión de abastecimiento y causas confirmadas. No es un indicador de servicio de producción.")

    current = ranking_detail.groupby("_group", as_index=False).agg(
        Producto=("_name", lambda values: max(values, key=len)),
        EAN13=("_ean", "first"),
        Pedidos=("pedidas", "sum"), Facturado=("facturadas", "sum"),
        Potencial=("venta_potencial", "sum"), Venta=("venta_facturada", "sum"),
    )
    current["Pendientes"] = (current["Pedidos"] - current["Facturado"]).clip(lower=0)
    current["Venta no facturada"] = (current["Potencial"] - current["Venta"]).clip(lower=0)
    current["Fill Rate"] = 100 * current["Facturado"] / current["Pedidos"].where(current["Pedidos"] > 0)
    affected = current[(current["Pendientes"] > 0) | (current["Venta no facturada"] > 0)].copy()

    st.markdown("#### 1. Incumplimientos recurrentes | últimas 4 semanas")
    week_dates = [week_start - pd.Timedelta(weeks=i) for i in range(3, -1, -1)]
    week_labels = [f"{d.isocalendar().year}-S{d.isocalendar().week:02d}" for d in week_dates]
    if history.empty:
        st.info("No hay histórico semanal disponible.")
    else:
        recent = history[pd.to_datetime(history["fecha"]) >= week_dates[0]].copy()
        if not recent.empty:
            recent["codigo_interno"] = recent["codigo"].map(ranking_product_code)
            identities = [resolve_product(row) for row in recent.to_dict("records")]
            recent[["_group", "_ean", "_name"]] = pd.DataFrame(identities, index=recent.index)
            recent["Semana"] = pd.to_datetime(recent["fecha"]).map(
                lambda d: f"{d.isocalendar().year}-S{d.isocalendar().week:02d}")
            wk = recent.groupby(["_group", "Semana"], as_index=False).agg(
                Pedidos=("pedidas", "sum"), Facturado=("facturadas", "sum"))
            wk["Fill Rate"] = 100 * wk["Facturado"] / wk["Pedidos"].where(wk["Pedidos"] > 0)
            matrix = wk.pivot(index="_group", columns="Semana", values="Fill Rate").reindex(columns=week_labels)
            matrix["Semanas bajo meta"] = matrix[week_labels].lt(target).sum(axis=1)
            names = recent.groupby("_group").agg(
                Producto=("_name", lambda values: max(values, key=len)), EAN13=("_ean", "first"))
            matrix = names.join(matrix).sort_values("Semanas bajo meta", ascending=False)
            recurring = matrix[matrix["Semanas bajo meta"] >= 2]
            cols = st.columns(2)
            cols[0].metric("SKU recurrentes (2+ semanas)", len(recurring))
            cols[1].metric("Meta semanal", f"{target:.1f}%")
            show_all = st.checkbox("Mostrar también productos sin recurrencia", key=f"plant_all_{indicator_line}_{selected_period}")
            visible = matrix if show_all else recurring
            def cell_color(value):
                if pd.isna(value):
                    return ""
                if value >= target:
                    return "background-color:#D5EFDF;color:#14532D"
                if value >= max(0, target - 8):
                    return "background-color:#FFF1B8;color:#713F12"
                return "background-color:#FAD6D6;color:#991B1B"
            if visible.empty:
                st.info("No se observan dos semanas bajo meta para un mismo SKU con los datos disponibles.")
            else:
                display = visible[["EAN13", "Producto", *week_labels, "Semanas bajo meta"]].reset_index(drop=True)
                styled = display.style.map(cell_color, subset=week_labels).format(
                    {col: "{:.1f}%" for col in week_labels}, na_rep="—")
                st.dataframe(styled, hide_index=True, width="stretch", height=min(420, 38 + 35*len(display)))
            st.caption("— = sin pedidos registrados; no equivale a 0%. Semanas según fecha de registro; la semana actual puede estar incompleta.")
        else:
            st.info("Sin pedidos registrados en las últimas cuatro semanas.")

    st.markdown("#### 2. Forecast vs. pedidos vs. facturado")
    planned = forecast_rows.copy()
    planned["codigo"] = planned["ean"].fillna("")
    ids = [resolve_product(row) for row in planned.to_dict("records")]
    if len(planned):
        planned[["_group", "_ean", "_name"]] = pd.DataFrame(ids, index=planned.index)
        plan = planned.groupby("_group", as_index=False).agg(
            Forecast=("forecast", "sum"), Nombre_plan=("_name", "first"), EAN_plan=("_ean", "first"))
    else:
        plan = pd.DataFrame(columns=["_group", "Forecast", "Nombre_plan", "EAN_plan"])
    comp = current.merge(plan, on="_group", how="outer")
    comp["Producto"] = comp["Producto"].fillna(comp["Nombre_plan"])
    comp["EAN13"] = comp["EAN13"].fillna(comp["EAN_plan"])
    for col in ["Forecast", "Pedidos", "Facturado"]:
        comp[col] = pd.to_numeric(comp[col], errors="coerce").fillna(0)
    comp["Pendientes"] = (comp["Pedidos"] - comp["Facturado"]).clip(lower=0)
    comp["Fill Rate"] = 100 * comp["Facturado"] / comp["Pedidos"].where(comp["Pedidos"] > 0)
    comp["Avance forecast"] = 100 * comp["Facturado"] / comp["Forecast"].where(comp["Forecast"] > 0)
    comp["Pedido sobre forecast"] = (comp["Pedidos"] - comp["Forecast"]).clip(lower=0)
    filter_key = f"{indicator_line}_{selected_period}"
    only_gaps = st.checkbox("Solo productos con pedidos no atendidos", value=True,
                            key=f"plant_gaps_{filter_key}")
    filter_left, filter_right = st.columns(2)
    sort_options = {
        "Menor avance del forecast": ("Avance forecast", True),
        "Mayor avance del forecast": ("Avance forecast", False),
        "Menor Fill Rate": ("Fill Rate", True),
        "Mayor Fill Rate": ("Fill Rate", False),
        "Mayor cantidad pendiente": ("Pendientes", False),
        "Menor cantidad pendiente": ("Pendientes", True),
    }
    sort_choice = filter_left.selectbox("Ordenar productos por", list(sort_options),
        key=f"plant_comp_sort_{filter_key}")
    range_choice = filter_right.selectbox("Filtrar alcance del forecast", [
        "Todos los productos", "0% — Sin facturación", "Más de 0% a menos de 50%",
        "50% a menos de 80%", "80% a menos de 100%", "100% o más",
        "Sin forecast registrado"
    ], key=f"plant_comp_range_{filter_key}")
    total_products = len(comp)
    if only_gaps:
        comp = comp[comp["Pendientes"] > 0]
    advance = comp["Avance forecast"]
    if range_choice == "0% — Sin facturación":
        comp = comp[advance.eq(0)]
    elif range_choice == "Más de 0% a menos de 50%":
        comp = comp[advance.gt(0) & advance.lt(50)]
    elif range_choice == "50% a menos de 80%":
        comp = comp[advance.ge(50) & advance.lt(80)]
    elif range_choice == "80% a menos de 100%":
        comp = comp[advance.ge(80) & advance.lt(100)]
    elif range_choice == "100% o más":
        comp = comp[advance.ge(100)]
    elif range_choice == "Sin forecast registrado":
        comp = comp[comp["Forecast"].le(0)]
    sort_col, ascending = sort_options[sort_choice]
    comp = comp.sort_values(sort_col, ascending=ascending, na_position="last")
    st.caption(f"{len(comp):,} de {total_products:,} productos. Alcance = facturado / forecast. Desmarca 'Solo productos con pedidos no atendidos' para revisar todos los SKU.")
    comp_view = comp[["EAN13", "Producto", "Forecast", "Pedidos", "Facturado", "Pendientes",
                      "Pedido sobre forecast", "Fill Rate", "Avance forecast"]]
    st.dataframe(comp_view, hide_index=True, width="stretch", height=min(420, max(110, 38 + 35*len(comp_view))),
        column_config={
            **{col: st.column_config.NumberColumn(format="%.0f") for col in
               ["Forecast", "Pedidos", "Facturado", "Pendientes", "Pedido sobre forecast"]},
            "Fill Rate": st.column_config.ProgressColumn("Fill Rate", min_value=0, max_value=100, format="%.1f%%"),
            "Avance forecast": st.column_config.ProgressColumn("Avance forecast", min_value=0, max_value=100, format="%.1f%%"),
        })
    st.caption("Esta mesa usa únicamente ítems evaluados en Fill Rate. Los pedidos excluidos se conservan en Exactitud del Forecast. Pendientes = pedidos menos facturado, nunca negativo.")

    st.markdown("#### 3. Causas de incumplimiento")
    causes = ["Por confirmar", "Falta de producto terminado", "Falta de materia prima",
              "Empaque", "Pedido superior al forecast", "Logística", "Error comercial",
              "Calidad", "Otro"]
    try:
        records = read_sql_with_retry(select(plant_actions_table).where(
            plant_actions_table.c.linea_negocio == indicator_line))
    except Exception:
        st.warning("No se pudieron consultar las causas. Revisa la conexión de la base de datos.")
        return
    saved = records[records["periodo"] == selected_period].copy()
    cause_map = dict(zip(saved["sku_key"], saved["causa"]))
    affected["Causa"] = affected["_group"].map(cause_map).fillna("Por confirmar")
    cause_summary = affected.groupby("Causa", as_index=False).agg(
        Unidades=("Pendientes", "sum"), Dolares=("Venta no facturada", "sum"))
    cause_summary = cause_summary.sort_values("Dolares", ascending=False)
    if not cause_summary.empty:
        import altair as alt
        cause_chart = alt.Chart(cause_summary).mark_bar(size=18).encode(
            y=alt.Y("Causa:N", sort="-x", title=None, axis=alt.Axis(labelLimit=280)),
            x=alt.X("Dolares:Q", title="Venta no facturada (USD)"),
            color=alt.condition(alt.datum.Causa == "Por confirmar", alt.value("#94A3B8"), alt.value("#3265B7")),
            tooltip=[alt.Tooltip("Causa:N"), alt.Tooltip("Unidades:Q", format=",.0f"),
                     alt.Tooltip("Dolares:Q", title="USD", format=",.2f")],
        ).properties(height=max(85, 32*len(cause_summary)))
        st.altair_chart(cause_chart, use_container_width=True)
    else:
        st.info("Sin incumplimientos registrados para clasificar en el periodo.")
    st.caption("Impacto actual por causa principal registrada para cada SKU y mes. No se atribuyen causas automáticamente ni se divide el impacto entre varias causas.")

    if st.session_state.get("role") != "admin":
        return
    if st.session_state.pop(f"plant_cause_saved_{indicator_line}", False):
        st.success("Causa guardada.")
    if not affected.empty:
        with st.expander("Clasificar causa por producto", expanded=False):
            options = affected.sort_values("Venta no facturada", ascending=False).set_index("_group")
            selected = st.selectbox(
                "Producto", options.index.tolist(),
                format_func=lambda key: f"{options.loc[key, 'Producto']} | {options.loc[key, 'EAN13'] or 'EAN no registrado'}",
                key=f"plant_cause_product_{indicator_line}_{selected_period}")
            current_cause = cause_map.get(selected, "Por confirmar")
            token = hashlib.sha256(repr((indicator_line, selected_period, selected)).encode()).hexdigest()[:16]
            with st.form(f"plant_cause_{token}"):
                cause = st.selectbox("Causa principal", causes,
                    index=causes.index(current_cause) if current_cause in causes else 0)
                submit = st.form_submit_button("Guardar causa", type="primary")
            if submit:
                values = dict(linea_negocio=indicator_line, periodo=selected_period, sku_key=selected,
                    producto=str(options.loc[selected, "Producto"]), ean=str(options.loc[selected, "EAN13"] or ""),
                    causa=cause, actualizado_por=st.session_state.get("username", ""), actualizado=datetime.now())
                try:
                    with get_engine().begin() as db:
                        if db.dialect.name == "postgresql":
                            from sqlalchemy.dialects.postgresql import insert as upsert_insert
                        elif db.dialect.name == "sqlite":
                            from sqlalchemy.dialects.sqlite import insert as upsert_insert
                        else:
                            raise ValueError("Motor de base de datos no compatible.")
                        stmt = upsert_insert(plant_actions_table).values(**values, estado="Pendiente")
                        db.execute(stmt.on_conflict_do_update(
                            index_elements=["linea_negocio", "periodo", "sku_key"],
                            set_={key: values[key] for key in ("producto", "ean", "causa", "actualizado_por", "actualizado")}))
                except Exception:
                    st.error("No se pudo guardar la causa. Intenta nuevamente.")
                else:
                    st.session_state[f"plant_cause_saved_{indicator_line}"] = True
                    st.rerun()


def executive_dashboard(
    order_detail: pd.DataFrame, forecast_rows: pd.DataFrame,
    indicator_line: str, selected_period: str, start_dt: datetime, end_dt: datetime,
    forecast_actual_detail=None,
) -> None:
    """Read-only executive view, shared by both business lines."""
    st.markdown(f"### Dashboard ejecutivo | {indicator_line}")
    st.caption(f"Periodo: {selected_period} · Basado en pedidos y facturas registrados.")
    # Use the invoice document date, not the date on which the PDF was uploaded.
    from sqlalchemy import func
    try:
        latest_invoice = read_sql_with_retry(
            select(func.max(facturas_acumuladas_table.c.fecha_documento).label("ultima_factura"))
            .where(
                facturas_acumuladas_table.c.linea_negocio == indicator_line,
                facturas_acumuladas_table.c.fecha_documento >= pd.Timestamp(start_dt).date(),
                facturas_acumuladas_table.c.fecha_documento < pd.Timestamp(end_dt).date(),
            )
        )
        last_date = latest_invoice["ultima_factura"].iloc[0] if not latest_invoice.empty else None
        if pd.notna(last_date):
            st.markdown(f"**Última factura registrada: {pd.Timestamp(last_date):%d/%m/%Y}**")
        else:
            st.caption("Última factura registrada: sin facturas en este periodo.")
    except Exception:
        st.caption("Última factura registrada: fecha no disponible.")
    target = st.number_input(
        "Meta Fill Rate (%)", min_value=0.0, max_value=100.0,
        value=98.0, step=0.5, key=f"executive_target_{indicator_line}",
    )
    if order_detail.empty:
        st.info("No hay pedidos registrados para este periodo.")
        return

    requested = float(order_detail["pedidas"].sum())
    delivered = float(order_detail["facturadas"].sum())
    pending = max(requested - delivered, 0.0)
    potential = float(order_detail["venta_potencial"].sum())
    billed = float(order_detail["venta_facturada"].sum())
    missed = max(potential - billed, 0.0)
    unit_rate = 100 * delivered / requested if requested else None
    money_rate = 100 * billed / potential if potential else None
    accuracy = forecast_performance(order_detail if forecast_actual_detail is None else forecast_actual_detail, forecast_rows)
    forecast_total = float(accuracy["forecast"].sum())
    real_total = float(accuracy["pedido_real"].sum())
    forecast_advance = 100 * real_total / forecast_total if forecast_total > 0 else None
    exactitude = max(0.0, 100 * (1 - float(accuracy["error_absoluto"].sum()) / real_total)) if real_total > 0 else None
    closed = date.today() >= end_dt.date()

    cards = st.columns(4)
    cards[0].metric(
        "Fill Rate unidades", f"{unit_rate:.1f}%" if unit_rate is not None else "N/D",
        delta=f"{unit_rate - target:+.1f} pp vs. meta" if unit_rate is not None else None,
    )
    cards[1].metric(
        "Fill Rate dólares", f"{money_rate:.1f}%" if money_rate is not None else "N/D",
        delta=f"{money_rate - target:+.1f} pp vs. meta" if money_rate is not None else None,
    )
    cards[2].metric("Venta no facturada", f"${missed:,.2f}")
    cards[3].metric("Exactitud del forecast" if closed else "Avance del forecast",
                    f"{exactitude:.1f}%" if closed and exactitude is not None else
                    f"{forecast_advance:.1f}%" if not closed and forecast_advance is not None else "N/D")
    cards = st.columns(4)
    cards[0].metric("Unidades pedidas", f"{requested:,.0f}")
    cards[1].metric("Unidades entregadas", f"{delivered:,.0f}")
    cards[2].metric("Unidades pendientes", f"{pending:,.0f}")
    cards[3].metric("Venta facturada", f"${billed:,.2f}")
    if unit_rate is not None:
        st.progress(min(max(unit_rate / 100, 0.0), 1.0))
        if unit_rate >= target:
            st.success("Fill Rate en meta.")
        elif unit_rate >= max(target - 3, 0):
            st.warning("Fill Rate por debajo de la meta.")
        else:
            st.error("Fill Rate crítico: priorizar los incumplimientos.")
    st.caption("En meses abiertos se muestra avance; al cierre, exactitud basada en error absoluto por SKU. Entregas = unidades facturadas.")

    st.markdown("#### Evolución semanal | últimas 12 semanas")
    # Use the selected month's end (or today for the current month) as the cutoff.
    cutoff = min(pd.Timestamp(end_dt), pd.Timestamp(date.today()) + pd.Timedelta(days=1))
    last_day = cutoff - pd.Timedelta(days=1)
    week_start = last_day.normalize() - pd.Timedelta(days=last_day.weekday())
    history_start = (week_start - pd.Timedelta(weeks=11)).to_pydatetime()
    history_end = cutoff.to_pydatetime()
    try:
        history = read_sql_with_retry(
            select(
                cargas_table.c.fecha, detalle_table.c.codigo, detalle_table.c.producto,
                detalle_table.c.pedidas, detalle_table.c.facturadas,
                detalle_table.c.venta_potencial, detalle_table.c.venta_facturada,
            ).select_from(detalle_table.join(cargas_table, detalle_table.c.carga_id == cargas_table.c.id)).where(
                detalle_table.c.excluido_fillrate == 0,
                cargas_table.c.fecha >= history_start,
                cargas_table.c.fecha < history_end,
                cargas_table.c.linea_negocio == indicator_line,
            )
        )
    except Exception as exc:
        from sqlalchemy.exc import DBAPIError
        if not isinstance(exc, DBAPIError):
            raise
        st.warning("No se pudo consultar la evolución semanal en este momento. Actualiza la página para reintentar.")
        history = pd.DataFrame()
    if not history.empty:
        history = history[~history.apply(excluded_product, axis=1)].copy()
    if not history.empty:
        import altair as alt
        dates = pd.to_datetime(history["fecha"])
        history["Inicio semana"] = dates.dt.normalize() - pd.to_timedelta(dates.dt.weekday, unit="D")
        weekly = history.groupby("Inicio semana", as_index=False)[
            ["pedidas", "facturadas", "venta_potencial", "venta_facturada"]
        ].sum().sort_values("Inicio semana")
        iso = weekly["Inicio semana"].dt.isocalendar()
        weekly["Semana"] = iso["year"].astype(str) + "-S" + iso["week"].astype(str).str.zfill(2)
        weekly["Unidades (%)"] = 100 * weekly["facturadas"] / weekly["pedidas"].where(weekly["pedidas"] > 0)
        weekly["Dólares (%)"] = 100 * weekly["venta_facturada"] / weekly["venta_potencial"].where(weekly["venta_potencial"] > 0)
        weekly["Meta (%)"] = target
        chart_data = weekly.melt(
            id_vars=["Inicio semana", "Semana"],
            value_vars=["Unidades (%)", "Dólares (%)", "Meta (%)"],
            var_name="Indicador", value_name="Cumplimiento",
        ).dropna(subset=["Cumplimiento"])
        chart = alt.Chart(chart_data).mark_line(point=True).encode(
            x=alt.X("Semana:O", sort=weekly["Semana"].tolist(), title="Semana ISO",
                    axis=alt.Axis(labelAngle=0)),
            y=alt.Y("Cumplimiento:Q", title="Fill Rate (%)",
                    scale=alt.Scale(zero=True, domainMin=0, domainMax=max(100.0, float(chart_data["Cumplimiento"].max())))),
            color=alt.Color("Indicador:N", scale=alt.Scale(
                domain=["Unidades (%)", "Dólares (%)", "Meta (%)"],
                range=["#2563EB", "#16A34A", "#9CA3AF"])),
            strokeDash=alt.StrokeDash("Indicador:N", scale=alt.Scale(
                domain=["Unidades (%)", "Dólares (%)", "Meta (%)"],
                range=[[1, 0], [1, 0], [6, 4]]), legend=None),
            tooltip=[alt.Tooltip("Semana:O"), alt.Tooltip("Indicador:N"),
                     alt.Tooltip("Cumplimiento:Q", format=".1f")],
        ).properties(height=300)
        st.altair_chart(chart, use_container_width=True)
        st.caption("Semanas ISO de lunes a domingo, según fecha de registro. Solo semanas con datos; la semana en curso puede estar incompleta.")
    else:
        st.info("No hay histórico disponible para graficar.")

    def summarize(data: pd.DataFrame, group: str) -> pd.DataFrame:
        report = data.groupby(group, as_index=False, dropna=False).agg(
            Pedidas=("pedidas", "sum"), Entregadas=("facturadas", "sum"),
            Potencial=("venta_potencial", "sum"), Facturada=("venta_facturada", "sum"),
        )
        report["Pendientes"] = (report["Pedidas"] - report["Entregadas"]).clip(lower=0)
        report["Venta no facturada"] = (report["Potencial"] - report["Facturada"]).clip(lower=0)
        report["Fill Rate %"] = 100 * report["Entregadas"] / report["Pedidas"].where(report["Pedidas"] > 0)
        return report

    st.markdown("#### Prioridades comerciales")
    customers = summarize(order_detail, "cliente").rename(columns={"cliente": "Cliente"})
    # Resolve barcodes from actual product records, not from padded internal codes.
    sources = [forecast_rows]
    try:
        sources.extend(ranking_name_sources(indicator_line))
    except Exception:
        st.caption("No se pudo consultar el catálogo histórico; se usan las referencias del periodo.")
    def valid_ean(value):
        code = ranking_product_code(value)
        return code if re.fullmatch(r"\d{13}", code) and code.strip("0") else ""

    def internal_key(value):
        code = ranking_product_code(value)
        return code.zfill(8) if code.isdigit() and len(code) <= 8 else ""

    def description_ean(value):
        if pd.isna(value):
            return ""
        found = set(re.findall(r"(?<!\d)\d{13}(?!\d)", str(value)))
        return next(iter(found)) if len(found) == 1 else ""

    internal_eans = {}
    names_by_ean = {}
    names_by_internal = {}
    def remember_name(store, key, name):
        if key and name and len(name) > len(store.get(key, "")):
            store[key] = name

    for frame in sources:
        for row in frame.to_dict("records"):
            internal = internal_key(row.get("codigo_interno"))
            ean = valid_ean(row.get("ean")) or valid_ean(row.get("codigo")) or description_ean(row.get("producto"))
            name = ranking_product_name(row.get("producto"))
            if internal and ean:
                internal_eans.setdefault(internal, set()).add(ean)
            remember_name(names_by_ean, ean, name)
            remember_name(names_by_internal, internal, name)

    ranking_detail = order_detail.copy()
    for row in ranking_detail.to_dict("records"):
        internal = internal_key(row.get("codigo_interno"))
        ean = valid_ean(row.get("codigo")) or description_ean(row.get("producto"))
        if internal and ean:
            internal_eans.setdefault(internal, set()).add(ean)
        name = ranking_product_name(row.get("producto"))
        remember_name(names_by_ean, ean, name)
        remember_name(names_by_internal, internal, name)

    def resolve_product(row):
        internal = internal_key(row.get("codigo_interno"))
        ean = valid_ean(row.get("codigo")) or description_ean(row.get("producto"))
        candidates = internal_eans.get(internal, set())
        if not ean and len(candidates) == 1:
            ean = next(iter(candidates))
        name = ranking_product_name(row.get("producto"))
        if ean:
            name = max((name, names_by_ean.get(ean, ""),
                        names_by_internal.get(internal, "") if len(candidates) == 1 and ean in candidates else ""), key=len)
        elif internal:
            name = max((name, names_by_internal.get(internal, "")), key=len)
        key = "EAN:" + ean if ean else "COD:" + (internal or ranking_product_code(row.get("codigo")) or name)
        return key, ean, name

    resolved = [resolve_product(row) for row in ranking_detail.to_dict("records")]
    ranking_detail[["_group", "_ean", "_name"]] = pd.DataFrame(resolved, index=ranking_detail.index)
    products = summarize(ranking_detail, "_group")
    identities = ranking_detail.groupby("_group", as_index=False).agg(
        Código=("codigo_interno", lambda values: " / ".join(sorted(set(str(v) for v in values if str(v))))),
        EAN13=("_ean", "first"),
        Producto=("_name", lambda values: max(values, key=len)),
    )
    products = products.merge(identities, on="_group", how="left").drop(columns=["_group"])
    products["SKU"] = products["Producto"].fillna("") + " | EAN: " + products["EAN13"].replace("", "No registrado")
    ranking = st.radio(
        "Ordenar por", ["Venta no facturada", "Pendientes"], horizontal=True,
        key=f"executive_ranking_{indicator_line}",
    )
    def full_width_ranking(data, name_col, title):
        from html import escape

        st.markdown(f"##### {title}")
        top = data[data[ranking] > 0].sort_values(ranking, ascending=False).head(10).copy()
        if top.empty:
            st.info("Sin incumplimientos para este criterio.")
            return
        top["Nombre"] = top[name_col].fillna("").astype(str)
        top["Valor"] = top[ranking].astype(float)
        max_value = float(top["Valor"].max())
        rows = []
        for i, item in enumerate(top.itertuples(index=False), start=1):
            name = escape(str(item.Nombre).strip() or "Sin descripción")
            value = escape(f"${item.Valor:,.2f}" if ranking == "Venta no facturada" else f"{item.Valor:,.0f} u")
            pct = max(0.0, min(100.0, 100 * item.Valor / max_value))
            rows.append(
                '<div style="margin:0 0 8px 0;">'
                f'<div style="font-size:13px;font-weight:600;line-height:1.25;overflow-wrap:anywhere;margin-bottom:3px;">{i}. {name}</div>'
                '<div style="display:flex;align-items:center;gap:8px;min-height:17px;">'
                '<div style="flex:1;min-width:0;">'
                f'<div style="height:11px;width:{pct:.4f}%;background:#3265B7;border-radius:2px;"></div>'
                '</div>'
                f'<div style="min-width:92px;text-align:right;white-space:nowrap;font-size:12px;font-weight:600;line-height:1.2;font-variant-numeric:tabular-nums;">{value}</div>'
                '</div></div>'
            )
        st.html('<div style="width:100%;padding:2px 0;">' + "".join(rows) + '</div>')
        st.caption("Todas las barras de esta sección usan la misma escala. " +
                   ("Valores en USD." if ranking == "Venta no facturada" else "Valores en unidades."))

    full_width_ranking(customers, "Cliente", "Clientes con mayor incumplimiento")
    st.divider()
    full_width_ranking(products, "SKU", "Productos con mayor incumplimiento")
    st.markdown("##### Pareto de incumplimientos por SKU")
    pareto = products[products[ranking] > 0].sort_values(ranking, ascending=False).copy()
    total_gap = float(pareto[ranking].sum())
    pareto["Participación %"] = 100 * pareto[ranking] / total_gap if total_gap else 0.0
    pareto["Acumulado %"] = pareto["Participación %"].cumsum()
    st.dataframe(
        pareto[["EAN13", "Producto", "Pedidas", "Entregadas", "Pendientes", "Venta no facturada",
                "Fill Rate %", "Participación %", "Acumulado %"]],
        hide_index=True, width="stretch",
        column_config={
            "EAN13": st.column_config.TextColumn("Código de barras"),
            "Venta no facturada": st.column_config.NumberColumn(format="$%.2f"),
            "Fill Rate %": st.column_config.NumberColumn(format="%.1f%%"),
            "Participación %": st.column_config.NumberColumn(format="%.1f%%"),
            "Acumulado %": st.column_config.NumberColumn(format="%.1f%%"),
        },
    )
    st.download_button(
        "Descargar prioridades por SKU (CSV)", pareto.to_csv(index=False).encode("utf-8-sig"),
        f"dashboard_{indicator_line}_{selected_period}.csv", "text/csv",
        key=f"executive_download_{indicator_line}_{selected_period}",
    )
    st.caption("Los incumplimientos por SKU o cliente se calculan por grupo; su suma puede diferir del pendiente neto general.")
    plant_meeting_dashboard(history, ranking_detail, forecast_rows, resolve_product,
                            indicator_line, selected_period, target, week_start)


def fill_rate_excel(order_detail, forecast_rows, indicator_line, selected_period) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.comments import Comment
    from openpyxl.formatting.rule import FormulaRule
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = "ZICO 2026" if indicator_line == "Karay" else "DISLUB"
    ws.append(["SEMANA", "FECHA", "CLIENTE", "EAN13", "PRODUCTO", "PRECIO UNITARIO",
               "UNIDADES POR CAJA", "CAJAS PEDIDAS", "UNIDADES PEDIDAS", "VALOR PEDIDO",
               "CAJAS FACTURADAS", "UNIDADES FACTURADAS", "VALOR FACTURADO",
               "CAJAS FALTANTES", "UNIDADES FALTANTES", "VALOR FALTANTE",
               "%FACTURADO", "% FALTANTE", "OBSERVACIONES"])
    def valid_ean(value):
        value = str(value or "").strip()
        return value if re.fullmatch(r"\d{13}", value) else ""

    # Reference: ZICO 2026 sheet in November 2026 commercial workbook.
    case_sizes = {ean: qty for qty, codes in {
        6: "7861223834482 7862123514641 7862123515952 7862123515815",
        8: "7862123514146",
        12: "7862123510391 7862123511916 7862123515594 7862123515891 7862123513712 7862123513705 7862123515648 7862123514054 7862123511121 7861223805345 7861223805352 7861223834468 7862123510506 7862123510568 7862123510711 7862123511107 7862123512593 7862123512630 7862123513941 7862123515600 7862123516034 7862123512241 7861223844498 7862123510384 7862123515631 7861223806014 7861223806021 7862123510599 7862123510834 7862123511152 7862123512203 7862123513989 7862123514221 7862123515617 7862123515662 7861003037553 7862123515570 7862123515846 7861223844504 7861223844511 7861223844528 7862123517345 7862123515686 7862123513361 7862123510216 7862123514238 7861223834499 7861223834505 7861223834512 7862123512623 7862123513682 7862123513729 7862123513743 7862123515174 7861223855241 7861223855265 7862123516836 7862123515495 7862123513842 7862123514245 7862123510377 7862123514443 7862123510209 7861223844542 7862123516133",
        15: "7862123516430 7862123516447 7862123516478 7862123516874 7862123516843",
        18: "7861223844146",
        24: "7862123510018 7862123517239 7862123517215 7862123510049 7862123512418 7862123512500 7861223805369 7862123510001 7862123510025 7862123510759 7862123512487 7862123515587 7862123512517 7862123510056 7862123517192 7862123510704 7861223834529 7861223834536 7861223844535 7862123514139 7862123512234",
    }.items() for ean in codes.split()}
    # Two EANs have different pack sizes depending on customer.
    special_cases = {
        "7862123510698": {"FAVORITA": 24, "GERARDO ORTIZ": 12},
        "7862123511169": {"FAVORITA": 12, "GERARDO ORTIZ": 24},
    }
    eans = {}
    for item in forecast_rows.itertuples(index=False):
        candidate = valid_ean(item.ean)
        if candidate:
            eans.setdefault(str(item.codigo_interno), set()).add(candidate)
    detail = order_detail.sort_values(["fecha", "cliente", "oc", "producto"], kind="stable")
    for i, row in enumerate(detail.itertuples(index=False), start=2):
        d = pd.Timestamp(row.fecha).date()
        candidates = eans.get(str(row.codigo_interno), set())
        description_codes = set(re.findall(r"(?<!\d)\d{13}(?!\d)", str(row.producto or "")))
        ean = valid_ean(row.codigo) or (next(iter(candidates)) if len(candidates) == 1 else "")
        if not ean and len(description_codes) == 1:
            ean = next(iter(description_codes))
        pack = None
        if indicator_line == "Karay":
            pack = case_sizes.get(ean)
            if ean in special_cases:
                customer = str(row.cliente or "").upper()
                matches = [qty for name, qty in special_cases[ean].items() if name in customer]
                pack = matches[0] if len(matches) == 1 else None
            # Do not prefill if ordered or billed units contradict the reference pack.
            if pack and any(abs(float(qty) / pack - round(float(qty) / pack)) > 1e-8
                            for qty in (row.pedidas, row.facturadas)):
                pack = None
        ws.append([
            f"S{d.isocalendar().week:02d}", d, str(row.cliente or ""), ean, str(row.producto or ""),
            float(row.precio_unitario), pack, f'=IF(OR(G{i}="",G{i}<=0),"",I{i}/G{i})',
            float(row.pedidas), float(row.venta_potencial),
            f'=IF(OR(G{i}="",G{i}<=0),"",L{i}/G{i})',
            float(row.facturadas), float(row.venta_facturada),
            f'=IF(OR(G{i}="",G{i}<=0),"",O{i}/G{i})',
            float(row.pendientes), float(row.venta_perdida),
            f'=IF(J{i}>0,(J{i}-P{i})/J{i},"")', f'=IF(J{i}>0,P{i}/J{i},"")',
            None,
        ])
        for col in (1, 3, 4, 5):
            ws.cell(i, col).data_type = "s"
        ws.cell(i, 2).number_format = "dd/mm/yyyy"
        ws.cell(i, 4).number_format = "@"
        ws.cell(i, 6).number_format = "0.########"
        for col in (10, 13, 16):
            ws.cell(i, col).number_format = '"$" #,##0.00;-"$" #,##0.00;"$" -'
        for col in (7, 8, 9, 11, 12, 14, 15):
            ws.cell(i, col).number_format = "#,##0.##"
        for col in (17, 18):
            ws.cell(i, col).number_format = "0%"
        for cell in ws[i][:18]:
            cell.font = Font(name="Aptos Narrow", size=11)
            cell.border = Border(left=Side(style="thin", color="C0C0C0"), right=Side(style="thin", color="C0C0C0"),
                                 top=Side(style="thin", color="C0C0C0"), bottom=Side(style="thin", color="C0C0C0"))
        if pack is None:
            ws.cell(i, 7).comment = Comment("Sin equivalencia de caja confirmada. Ingresar unidades por caja.", "Fill Rate")
        else:
            ws.cell(i, 7).comment = Comment("Referencia del formato ZICO noviembre 2026; verificar vigencia.", "Fill Rate")
    for col, cell in enumerate(ws[1], start=1):
        color = "8ECBE1" if 8 <= col <= 10 else "B7DEB7" if 11 <= col <= 13 else "F6B58E" if 14 <= col <= 16 else "FFFFFF"
        cell.fill = PatternFill("solid", fgColor=color)
        cell.font = Font(name="Aptos Narrow", bold=True, color="000000", size=12)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = Border(left=Side(style="thin"), right=Side(style="thin"), top=Side(style="thin"), bottom=Side(style="thin"))
    widths = [10.14, 13.29, 48.57, 17.57, 84.14, 12.29, 14.14, 9.71, 16.14, 13.43, 14.43, 14.57, 13.29, 11.71, 13.57, 13, 15.86, 11.43, 40]
    for col, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(col)].width = width
    ws.row_dimensions[1].height = 68.1
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:R{ws.max_row}"
    if ws.max_row > 1:
        for formula, color in [
            ("AND(ISNUMBER(Q2),Q2>=1)", "A9D18E"),
            ("AND(ISNUMBER(Q2),Q2>0,Q2<1)", "FFF066"),
            ("AND(ISNUMBER(Q2),Q2<=0)", "FF6666"),
        ]:
            ws.conditional_formatting.add(f"Q2:Q{ws.max_row}", FormulaRule(
                formula=[formula], fill=PatternFill("solid", fgColor=color)))
    ws.print_title_rows = "1:1"
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A3
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws["B1"].comment = Comment("Fecha de registro en la app, no fecha original de la orden.", "Fill Rate")
    ws["G1"].comment = Comment("Karay: referencias de noviembre 2026 si son compatibles. DISLUB y equivalencias no confirmadas: completar manualmente.", "Fill Rate")
    ws["Q1"].comment = Comment("Porcentaje en dólares: (valor pedido - valor faltante) / valor pedido, como en el formato original.", "Fill Rate")
    output = io.BytesIO()
    wb.save(output)
    return output.getvalue()


def filter_fill_rate_detail(indicator_line, selected_period, period_start, period_end, forecast_rows):
    """Read-only filters for Fill Rate; order date is preferred over upload date."""
    from sqlalchemy import and_, or_
    st.markdown("#### Filtrar Fill Rate por producto y fechas")
    key = f"fill_filter_{indicator_line}_{selected_period}"
    dates_left, dates_right = st.columns(2)
    first = dates_left.date_input("Desde", value=period_start, key=f"{key}_start", format="DD/MM/YYYY")
    last = dates_right.date_input("Hasta", value=(pd.Timestamp(period_end) - pd.Timedelta(days=1)).date(),
                                 key=f"{key}_end", format="DD/MM/YYYY")
    st.caption("Fecha de elaboración de la OC; si no está registrada, se utiliza la fecha de carga. Puedes seleccionar fechas de otros meses.")
    if first > last:
        st.warning("La fecha inicial debe ser anterior o igual a la final.")
        return None
    first_dt = datetime.combine(first, datetime.min.time())
    last_dt = datetime.combine((pd.Timestamp(last) + pd.Timedelta(days=1)).date(), datetime.min.time())
    detail = read_sql_with_retry(select(
        cargas_table.c.cliente, cargas_table.c.fecha, detalle_table.c.fecha_oc,
        detalle_table.c.oc, detalle_table.c.codigo, detalle_table.c.producto,
        detalle_table.c.pedidas, detalle_table.c.facturadas, detalle_table.c.pendientes,
        detalle_table.c.precio_unitario, detalle_table.c.venta_potencial,
        detalle_table.c.venta_facturada, detalle_table.c.venta_perdida,
    ).select_from(detalle_table.join(cargas_table, detalle_table.c.carga_id == cargas_table.c.id)).where(
        cargas_table.c.linea_negocio == indicator_line,
        detalle_table.c.excluido_fillrate == 0,
        or_(
            and_(detalle_table.c.fecha_oc >= first, detalle_table.c.fecha_oc <= last),
            and_(detalle_table.c.fecha_oc.is_(None), cargas_table.c.fecha >= first_dt, cargas_table.c.fecha < last_dt),
        ),
    ))
    if detail.empty:
        st.info("No hay pedidos evaluables en las fechas seleccionadas.")
        return None
    detail = detail[~detail.apply(excluded_product, axis=1)].copy()
    if detail.empty:
        st.info("No hay pedidos evaluables en las fechas seleccionadas.")
        return None
    fallback = int(detail["fecha_oc"].isna().sum())
    detail["fecha"] = pd.to_datetime(detail["fecha_oc"]).fillna(pd.to_datetime(detail["fecha"]))
    try:
        sources = [forecast_rows, *ranking_name_sources(indicator_line)]
    except Exception:
        sources = [forecast_rows]
    detail = ranking_full_names(detail, sources)
    # Keep different full EANs separate, even if a description or internal
    # code is shared. For missing codes, use the exact available description.
    detail["sku_filter"] = [
        "COD:" + str(code) if str(code).strip() else "NOMBRE:" + str(name)
        for code, name in zip(detail["codigo"], detail["producto"])
    ]
    eans_by_internal = {}
    for source in sources:
        if not {"codigo_interno", "ean"}.issubset(source.columns):
            continue
        for row in source[["codigo_interno", "ean"]].dropna().itertuples(index=False):
            code, ean = ranking_product_code(row.codigo_interno), ranking_product_code(row.ean)
            if code and re.fullmatch(r"\d{13}", ean):
                eans_by_internal.setdefault(code, set()).add(ean)
    detail["ean_visible"] = [
        str(code) if re.fullmatch(r"\d{13}", str(code)) else
        next(iter(eans_by_internal[str(code)])) if len(eans_by_internal.get(str(code), set())) == 1 else ""
        for code in detail["codigo"]
    ]
    # Only homologate an internal code when its EAN is unambiguous.
    detail["sku_filter"] = detail["sku_filter"].where(
        detail["ean_visible"].eq(""), "COD:" + detail["ean_visible"])
    detail["codigo_interno"] = detail["codigo"].map(ranking_product_code)
    ean_to_internal = {}
    for internal, eans in eans_by_internal.items():
        for ean in eans:
            ean_to_internal.setdefault(ean, set()).add(internal)
    detail["codigo_interno"] = [
        next(iter(ean_to_internal[ean])) if len(ean_to_internal.get(ean, set())) == 1 else code
        for ean, code in zip(detail["ean_visible"], detail["codigo_interno"])
    ]
    def brand(name):
        name = unicodedata.normalize("NFKD", str(name).upper())
        name = "".join(c for c in name if not unicodedata.combining(c))
        for pattern, label in (
            (r"\bARTESANAL\b", "El Artesanal"), (r"\bEL PINO\b", "El Pino"),
            (r"\bESY\b", "ESY"), (r"\bOMEGASOL\b", "Omegasol"),
            (r"\bLA ORIGINAL\b", "La Original"), (r"\bAVENUT\b", "Avenut"),
            (r"\bKARAY\b", "Karay"), (r"\bZICO\b", "ZICO"),
            (r"\bSUPERMAXI\b|\bSX\.", "Supermaxi"),
        ):
            if re.search(pattern, name):
                return label
        return "Otros"
    detail["marca"] = detail["producto"].map(brand)
    # Use a shared name/brand per unique product for all its orders.
    names = detail.groupby("sku_filter")["producto"].agg(lambda values: max(values, key=len))
    detail["producto"] = detail["sku_filter"].map(names)
    detail["marca"] = detail["producto"].map(brand)
    brands = ["Todas", *sorted(detail["marca"].unique())]
    chosen_brand = st.segmented_control("Marca", brands, default="Todas", selection_mode="single",
        key=f"{key}_brand")
    if chosen_brand and chosen_brand != "Todas":
        detail = detail[detail["marca"].eq(chosen_brand)].copy()
    options = detail.groupby("sku_filter", as_index=False).agg(
        producto=("producto", "first"), codigo=("codigo", "first"), ean=("ean_visible", "first"))
    options = options.sort_values(["producto", "codigo"])
    labels = {row.sku_filter: f"{row.producto} | {row.ean or row.codigo or 'Sin código'}"
              for row in options.itertuples(index=False)}
    selected = st.multiselect("Seleccionar productos (uno o varios)", options["sku_filter"].tolist(),
        format_func=lambda value: labels.get(value, value), key=f"{key}_products",
        placeholder="Todos los productos de la marca seleccionada")
    if selected:
        detail = detail[detail["sku_filter"].isin(selected)].copy()
    left, right = st.columns([3, 1])
    search = left.text_input("Buscar producto, código u OC", key=f"{key}_search",
                             placeholder="Nombre, EAN, código interno u orden de compra").strip()
    pending_only = right.toggle("Solo incumplidos", key=f"{key}_pending")
    if search:
        match = detail[["producto", "codigo", "ean_visible", "codigo_interno", "oc"]].fillna("").astype(str).apply(
            lambda col: col.str.contains(search, case=False, regex=False)).any(axis=1)
        detail = detail[match].copy()
    with st.expander("Más filtros", expanded=False):
        clients = sorted(detail["cliente"].dropna().unique().tolist())
        selected_clients = st.multiselect("Clientes (vacío = todos)", clients, key=f"{key}_clients")
        min_fill, max_fill = st.slider("Rango de Fill Rate por producto (%)", 0, 100, (0, 100),
                                       key=f"{key}_rate")
    if selected_clients:
        detail = detail[detail["cliente"].isin(selected_clients)].copy()
    # Determine product compliance over the selected dates/customers, not
    # per individual order. Keep all lines of each selected SKU in the KPI.
    totals_by_sku = detail.groupby("sku_filter").agg(
        requested=("pedidas", "sum"), delivered=("facturadas", "sum"))
    rates = 100 * totals_by_sku["delivered"].div(totals_by_sku["requested"].where(
        totals_by_sku["requested"] > 0)).fillna(0)
    selected_skus = rates.index[rates.between(min_fill, max_fill)]
    if pending_only:
        selected_skus = selected_skus.intersection(totals_by_sku.index[
            totals_by_sku["requested"] > totals_by_sku["delivered"]])
    detail = detail[detail["sku_filter"].isin(selected_skus)].copy()
    st.caption(f"{len(detail)} líneas de OC · {detail['sku_filter'].nunique()} productos · "
               f"{first:%d/%m/%Y} al {last:%d/%m/%Y}. Los indicadores de esta pestaña y su Excel reflejan la selección. "
               f"En el rango original, {fallback} líneas usan fecha de carga por no tener fecha de OC.")
    if detail.empty:
        st.info("No hay productos que coincidan con los filtros.")
        return None
    return detail


def forecast_tab() -> None:
    role = st.session_state.get("role")
    if role not in ("admin", "supervisor", "jefe"):
        return
    is_admin = role == "admin"
    full_view = role in ("admin", "jefe")
    st.subheader("📊 Indicadores" if full_view else "🚚 Fill Rate")
    st.write("Control mensual por unidades: pedidos, entregas y forecast." if full_view else
             "Control de pedidos, entregas e incumplimientos por cliente y producto.")
    indicator_line = st.selectbox(
        "Línea de negocio",
        BUSINESS_LINES,
        key="indicator_business_line",
    )

    if is_admin:
        with st.expander("⚙️ Cargar o reemplazar forecast", expanded=False):
            upload_left, upload_right = st.columns([2, 1])
            forecast_file = upload_left.file_uploader(
                "Forecast Excel, CSV o TXT", type=["xlsx", "xls", "csv", "txt"], key="forecast_file"
            )
            month_value = upload_right.date_input(
                "Mes del forecast", value=date.today().replace(day=1), key="forecast_month"
            )
            if indicator_line == "Lácteos El Pino":
                st.caption("Formato diario El Pino: selecciona el mes y año del archivo. Las columnas Cajas no se suman. Repite la carga para cada mes.")
            if st.button("Guardar o reemplazar forecast", type="primary", width="stretch"):
                if forecast_file is None:
                    st.error("Selecciona el archivo del forecast.")
                else:
                    try:
                        daily = dairy_daily_forecast(forecast_file, month_value) if indicator_line == "Lácteos El Pino" else None
                        if daily is not None:
                            rows, days, provisional, daily_rows = daily
                            from calendar import monthrange
                            full_days = monthrange(month_value.year, month_value.month)[1]
                            if len(days) != full_days:
                                st.warning(f"Forecast parcial: {len(days)} de {full_days} días; solo se guardan los días presentes, sin extrapolar.")
                            if provisional:
                                st.warning("Productos sin código interno: se usa el EAN provisionalmente. " + "; ".join(provisional))
                        else:
                            rows = forecast_dataframe(forecast_file)
                            daily_rows = None
                        period = month_value.strftime("%Y-%m")
                        save_forecast(period, indicator_line, forecast_file, rows, daily_rows)
                        st.success(
                            f"Forecast {period} de {indicator_line} guardado: {len(rows)} productos y "
                            f"{rows['unidades'].sum():,.0f} unidades."
                        )
                    except Exception as exc:
                        st.error(f"No se pudo cargar el forecast: {exc}")

    with get_engine().connect() as db:
        available = pd.read_sql(select(forecast_table).order_by(forecast_table.c.periodo.desc()), db)
    if not available.empty:
        available["linea_negocio"] = available["periodo"].map(line_from_period_key)
        available["periodo_visible"] = available["periodo"].map(period_from_key)
        available = available[available["linea_negocio"] == indicator_line].copy()
    if full_view:
        if available.empty:
            st.info(f"Carga el primer forecast de {indicator_line} para habilitar los indicadores.")
            return
        periods = available["periodo_visible"].tolist()
    else:
        # Supervisor's Fill Rate is available even when no forecast is loaded.
        with get_engine().connect() as db:
            dates = pd.read_sql(select(cargas_table.c.fecha).where(
                cargas_table.c.linea_negocio == indicator_line).distinct(), db)
        periods = sorted(pd.to_datetime(dates["fecha"]).dt.strftime("%Y-%m").dropna().unique().tolist(), reverse=True)
        if not periods:
            st.info("No hay pedidos guardados para esta línea de negocio.")
            return
    selected_period = st.selectbox(
        "Periodo de análisis", periods,
        key=f"indicator_period_{indicator_line}_{role}",
    )
    matching_forecast = available.loc[available["periodo_visible"] == selected_period] if not available.empty else available
    forecast_id = int(matching_forecast["id"].iloc[0]) if not matching_forecast.empty else None
    year, month = map(int, selected_period.split("-"))
    period_start = date(year, month, 1)
    period_end = date(year + (month == 12), 1 if month == 12 else month + 1, 1)
    start_dt = datetime.combine(period_start, datetime.min.time())
    end_dt = datetime.combine(period_end, datetime.min.time())

    with get_engine().connect() as db:
        forecast_rows = pd.read_sql(
            select(
                forecast_detalle_table.c.codigo_interno,
                forecast_detalle_table.c.ean,
                forecast_detalle_table.c.producto,
                forecast_detalle_table.c.unidades.label("forecast"),
            ).where(forecast_detalle_table.c.forecast_id == forecast_id), db,
        )
        order_detail = pd.read_sql(
            select(
                cargas_table.c.cliente,
                cargas_table.c.fecha,
                detalle_table.c.oc,
                detalle_table.c.codigo,
                detalle_table.c.producto,
                detalle_table.c.pedidas,
                detalle_table.c.facturadas,
                detalle_table.c.pendientes,
                detalle_table.c.precio_unitario,
                detalle_table.c.venta_potencial,
                detalle_table.c.venta_facturada,
                detalle_table.c.venta_perdida,
                detalle_table.c.excluido_fillrate,
            ).select_from(detalle_table.join(cargas_table, detalle_table.c.carga_id == cargas_table.c.id)).where(
                cargas_table.c.fecha >= start_dt,
                cargas_table.c.fecha < end_dt,
                cargas_table.c.linea_negocio == indicator_line,
            ), db,
        )
    if not order_detail.empty:
        order_detail = order_detail[
            ~order_detail.apply(excluded_product, axis=1)
        ].reset_index(drop=True)

    # Relate order codes to the internal forecast code using either COD or EAN.
    internal_codes = set(forecast_rows["codigo_interno"].astype(str))
    ean_to_internal = {
        str(row.ean): str(row.codigo_interno)
        for row in forecast_rows.itertuples(index=False) if str(row.ean).strip()
    }
    if not order_detail.empty:
        def indicator_code(value: object) -> str:
            digits = re.sub(r"\D", "", str(value or ""))
            internal = digits.zfill(8) if digits and len(digits) <= 8 else digits
            if internal in internal_codes:
                return internal
            return ean_to_internal.get(digits, internal)
        order_detail["codigo_interno"] = order_detail["codigo"].map(indicator_code)

    forecast_actual_detail = order_detail.copy()
    order_detail = eligible_fillrate(order_detail)
    if len(forecast_actual_detail) != len(order_detail):
        st.caption(f"{len(forecast_actual_detail)-len(order_detail)} ítems excluidos del Fill Rate del periodo. El forecast conserva los pedidos y facturación originales.")
    if full_view:
        executive_tab, fill_tab, accuracy_tab = st.tabs([
            "📊 Dashboard ejecutivo", "🚚 Fill Rate", "🎯 Exactitud del Forecast"
        ])
        with executive_tab:
            executive_dashboard(order_detail, forecast_rows, indicator_line, selected_period, start_dt, end_dt, forecast_actual_detail)
    else:
        from contextlib import nullcontext
        fill_tab = nullcontext()

    with fill_tab:
        fill_detail = filter_fill_rate_detail(indicator_line, selected_period, period_start, period_end, forecast_rows)
        if fill_detail is not None:
            st.markdown("#### Pedidas vs. entregadas | selección")
            requested = float(fill_detail["pedidas"].sum())
            delivered = float(fill_detail["facturadas"].sum())
            pending = max(requested - delivered, 0.0)
            fill_rate = 100 * delivered / requested if requested else 0.0
            cards = st.columns(4)
            cards[0].metric("Unidades pedidas", f"{requested:,.0f}")
            cards[1].metric("Unidades entregadas", f"{delivered:,.0f}")
            cards[2].metric("Unidades pendientes", f"{pending:,.0f}")
            cards[3].metric("Fill Rate selección", f"{fill_rate:.1f}%")
            st.progress(min(max(fill_rate / 100, 0.0), 1.0))

            st.markdown("#### Cumplimiento en dólares")
            potential_sales = float(fill_detail["venta_potencial"].sum())
            billed_sales = float(fill_detail["venta_facturada"].sum())
            missed_sales = max(potential_sales - billed_sales, 0.0)
            value_fill_rate = 100 * billed_sales / potential_sales if potential_sales else 0.0
            value_cards = st.columns(4)
            value_cards[0].metric("Venta potencial", f"${potential_sales:,.2f}")
            value_cards[1].metric("Venta facturada", f"${billed_sales:,.2f}")
            value_cards[2].metric("Venta dejada de facturar", f"${missed_sales:,.2f}")
            value_cards[3].metric("Fill Rate en dólares", f"{value_fill_rate:.1f}%")
            st.progress(min(max(value_fill_rate / 100, 0.0), 1.0))

            by_customer = fill_detail.groupby("cliente", as_index=False).agg(
                pedidas=("pedidas", "sum"),
                entregadas=("facturadas", "sum"),
                venta_potencial=("venta_potencial", "sum"),
                venta_facturada=("venta_facturada", "sum"),
            )
            by_customer["pendientes"] = (by_customer["pedidas"] - by_customer["entregadas"]).clip(lower=0)
            by_customer["fill_rate"] = by_customer.apply(
                lambda row: 100 * row.entregadas / row.pedidas if row.pedidas else 0.0, axis=1
            )
            by_customer["venta_pendiente"] = (
                by_customer["venta_potencial"] - by_customer["venta_facturada"]
            ).clip(lower=0)
            by_customer["fill_rate_dolares"] = by_customer.apply(
                lambda row: 100 * row.venta_facturada / row.venta_potencial
                if row.venta_potencial else 0.0,
                axis=1,
            )
            by_product = fill_detail.groupby(
                ["sku_filter", "producto"], as_index=False
            ).agg(
                codigo=("codigo", "first"),
                ean=("ean_visible", "first"),
                pedidas=("pedidas", "sum"),
                entregadas=("facturadas", "sum"),
                venta_potencial=("venta_potencial", "sum"),
                venta_facturada=("venta_facturada", "sum"),
            ).drop(columns="sku_filter")
            by_product["codigo"] = by_product["ean"].where(by_product["ean"].ne(""), by_product["codigo"])
            by_product = by_product.drop(columns="ean")
            by_product["pendientes"] = (by_product["pedidas"] - by_product["entregadas"]).clip(lower=0)
            by_product["fill_rate"] = by_product.apply(
                lambda row: 100 * row.entregadas / row.pedidas if row.pedidas else 0.0, axis=1
            )
            by_product["venta_pendiente"] = (
                by_product["venta_potencial"] - by_product["venta_facturada"]
            ).clip(lower=0)
            by_product["fill_rate_dolares"] = by_product.apply(
                lambda row: 100 * row.venta_facturada / row.venta_potencial
                if row.venta_potencial else 0.0,
                axis=1,
            )
            money_columns = {
                "venta_potencial": st.column_config.NumberColumn("Venta potencial", format="$%.2f"),
                "venta_facturada": st.column_config.NumberColumn("Venta facturada", format="$%.2f"),
                "venta_pendiente": st.column_config.NumberColumn("Venta pendiente", format="$%.2f"),
                "fill_rate": st.column_config.ProgressColumn("Fill Rate unidades", min_value=0, max_value=100, format="%.1f%%"),
                "fill_rate_dolares": st.column_config.ProgressColumn("Fill Rate dólares", min_value=0, max_value=100, format="%.1f%%"),
            }
            st.markdown("##### Resultado por cliente")
            st.dataframe(
                by_customer.sort_values("fill_rate"), width="stretch", hide_index=True,
                column_config=money_columns,
            )
            st.markdown("##### Resultado por producto")
            st.dataframe(
                by_product[["codigo", "producto", "pedidas", "entregadas", "pendientes", "fill_rate", "venta_potencial", "venta_facturada", "venta_pendiente", "fill_rate_dolares"]].sort_values("fill_rate"), width="stretch", hide_index=True,
                column_config={**money_columns, "codigo": "EAN / Código", "producto": st.column_config.TextColumn("Producto", width="large"), "pedidas": "Pedidas", "entregadas": "Facturadas", "pendientes": "Pendientes"},
            )

            st.divider()
            st.download_button(
                "📥 Descargar Fill Rate detallado en Excel",
                data=fill_rate_excel(fill_detail, forecast_rows, indicator_line, selected_period),
                file_name=f"Fill_Rate_{indicator_line}_{st.session_state[f'fill_filter_{indicator_line}_{selected_period}_start']:%Y%m%d}_{st.session_state[f'fill_filter_{indicator_line}_{selected_period}_end']:%Y%m%d}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                key=f"fill_rate_excel_{indicator_line}_{selected_period}",
                width="stretch",
            )
            st.caption("Detalle de la selección por orden y producto. Fecha OC si existe; de lo contrario, fecha de carga. Unidades por caja y observaciones editables.")

    if full_view:
        with accuracy_tab:
            forecast_accuracy_dashboard(forecast_actual_detail, forecast_rows, indicator_line, selected_period, end_dt, forecast_id)


PASSWORD_ITERATIONS = 390000


def configured_users() -> dict[str, str]:
    try:
        users = st.secrets.get("users", {})
        return {str(user): str(password) for user, password in dict(users).items()}
    except Exception:
        return {}


def hash_password(password: str, salt: bytes | None = None, iterations: int = PASSWORD_ITERATIONS) -> tuple[str, str, int]:
    salt = salt or os.urandom(16)
    password_hash = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        iterations,
    ).hex()
    return password_hash, salt.hex(), iterations


def authenticate_database_user(username: str, password: str) -> dict | None:
    normalized = username.strip().lower()
    if not normalized:
        return None
    with get_engine().connect() as db:
        row = db.execute(
            select(usuarios_table).where(usuarios_table.c.username == normalized)
        ).mappings().first()
    if row is None or int(row["activo"] or 0) != 1:
        return None
    try:
        candidate = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            bytes.fromhex(str(row["salt"])),
            int(row["iterations"]),
        ).hex()
    except Exception:
        return None
    if not hmac.compare_digest(candidate, str(row["password_hash"])):
        return None
    return dict(row)


ROLE_LABELS = {"operador": "Operador", "supervisor": "Supervisor", "jefe": "Jefe", "admin": "Administrador"}
ROLE_IDS = {label: role for role, label in ROLE_LABELS.items()}


def create_app_user(username: str, nombre: str, password: str, rol: str) -> tuple[bool, str]:
    normalized = username.strip().lower()
    display_name = nombre.strip()
    if not re.fullmatch(r"[a-z0-9._-]{3,40}", normalized):
        return False, "El usuario debe tener entre 3 y 40 caracteres y usar solo letras, números, punto, guion o guion bajo."
    if len(display_name) < 2:
        return False, "Ingresa el nombre de la persona."
    if len(password) < 8:
        return False, "La contraseña debe tener al menos 8 caracteres."
    if rol not in ROLE_LABELS:
        return False, "Rol no válido."
    if any(normalized == user.strip().lower() for user in configured_users()):
        return False, "Ese usuario ya existe como usuario administrador de la aplicación."

    password_hash, salt, iterations = hash_password(password)
    now = datetime.now()
    try:
        with get_engine().begin() as db:
            existing = db.execute(
                select(usuarios_table.c.id).where(usuarios_table.c.username == normalized)
            ).first()
            if existing:
                return False, "Ese nombre de usuario ya existe."
            db.execute(insert(usuarios_table).values(
                username=normalized,
                nombre=display_name,
                password_hash=password_hash,
                salt=salt,
                iterations=iterations,
                rol=rol,
                activo=1,
                creado=now,
                actualizado=now,
            ))
    except Exception as exc:
        return False, f"No se pudo crear el usuario: {exc}"
    return True, f"Usuario {normalized} creado correctamente."


def update_app_user(user_id: int, nombre: str, rol: str, activo: bool, new_password: str = "") -> tuple[bool, str]:
    values = {
        "nombre": nombre.strip(),
        "rol": rol,
        "activo": 1 if activo else 0,
        "actualizado": datetime.now(),
    }
    if len(values["nombre"]) < 2:
        return False, "Ingresa el nombre de la persona."
    if rol not in ROLE_LABELS:
        return False, "Rol no válido."
    if new_password:
        if len(new_password) < 8:
            return False, "La nueva contraseña debe tener al menos 8 caracteres."
        password_hash, salt, iterations = hash_password(new_password)
        values.update({
            "password_hash": password_hash,
            "salt": salt,
            "iterations": iterations,
        })
    try:
        with get_engine().begin() as db:
            db.execute(
                update(usuarios_table)
                .where(usuarios_table.c.id == int(user_id))
                .values(**values)
            )
    except Exception as exc:
        return False, f"No se pudo actualizar el usuario: {exc}"
    return True, "Usuario actualizado correctamente."


def users_tab() -> None:
    if st.session_state.get("role") not in ("admin", "jefe"):
        return
    can_edit = st.session_state.get("role") == "admin"
    st.subheader("👥 Usuarios")
    st.write("Gestiona los accesos de tu equipo." if can_edit else "Consulta de usuarios y roles. Solo lectura.")

    if can_edit:
        with st.expander("➕ Crear nuevo usuario", expanded=True):
            with st.form("create_user_form", clear_on_submit=True):
                left, right = st.columns(2)
                username = left.text_input("Usuario", placeholder="ej. maria")
                nombre = right.text_input("Nombre", placeholder="ej. María Pérez")
                role_label = left.selectbox("Rol", list(ROLE_LABELS.values()),
                    help="Supervisor: procesa y consulta Fill Rate. Jefe: consulta todos los módulos, sin editar.")
                password = right.text_input("Contraseña", type="password")
                confirm_password = right.text_input("Confirmar contraseña", type="password")
                submitted = st.form_submit_button("Crear usuario", type="primary", width="stretch")
            if submitted:
                if password != confirm_password:
                    st.error("Las contraseñas no coinciden.")
                else:
                    rol = ROLE_IDS[role_label]
                    ok, message = create_app_user(username, nombre, password, rol)
                    if ok:
                        st.success(message)
                        st.rerun()
                    else:
                        st.error(message)

    with get_engine().connect() as db:
        users_df = pd.read_sql(
            select(
                usuarios_table.c.id,
                usuarios_table.c.username,
                usuarios_table.c.nombre,
                usuarios_table.c.rol,
                usuarios_table.c.activo,
                usuarios_table.c.creado,
                usuarios_table.c.actualizado,
            ).order_by(usuarios_table.c.nombre),
            db,
        )

    if users_df.empty:
        st.info("Todavía no has creado usuarios desde este módulo.")
        return

    display = users_df.copy()
    display["Rol"] = display["rol"].map(ROLE_LABELS).fillna(display["rol"])
    display["Estado"] = display["activo"].map({1: "Activo", 0: "Inactivo"})
    display = display[["username", "nombre", "Rol", "Estado", "creado"]]
    display.columns = ["Usuario", "Nombre", "Rol", "Estado", "Creado"]
    st.dataframe(
        display,
        width="stretch",
        hide_index=True,
        column_config={"Creado": st.column_config.DatetimeColumn(format="DD/MM/YYYY HH:mm")},
    )

    if not can_edit:
        return
    st.markdown("#### Editar usuario")
    selected_username = st.selectbox(
        "Selecciona un usuario",
        users_df["username"].tolist(),
        key="manage_user_selector",
    )
    selected = users_df.loc[users_df["username"] == selected_username].iloc[0]
    with st.form("edit_user_form"):
        edit_left, edit_right = st.columns(2)
        edit_name = edit_left.text_input("Nombre", value=str(selected["nombre"]))
        edit_role = edit_right.selectbox(
            "Rol",
            list(ROLE_LABELS.values()),
            index=list(ROLE_LABELS).index(selected["rol"]) if selected["rol"] in ROLE_LABELS else 0,
        )
        active = edit_left.checkbox("Usuario activo", value=bool(selected["activo"]))
        new_password = edit_right.text_input(
            "Nueva contraseña (opcional)",
            type="password",
            help="Déjalo vacío si no quieres cambiarla.",
        )
        confirm_new_password = edit_right.text_input("Confirmar nueva contraseña", type="password")
        save_changes = st.form_submit_button("Guardar cambios", type="primary", width="stretch")
    if save_changes:
        if new_password != confirm_new_password:
            st.error("Las nuevas contraseñas no coinciden.")
        else:
            rol = ROLE_IDS[edit_role]
            ok, message = update_app_user(
                int(selected["id"]),
                edit_name,
                rol,
                active,
                new_password,
            )
            if ok:
                st.success(message)
                st.rerun()
            else:
                st.error(message)


def login_required() -> bool:
    users = configured_users()
    if st.session_state.get("authenticated"):
        # Refresh database-managed permissions on every rerun, including demotions.
        user_id = st.session_state.get("user_id")
        if user_id is not None:
            with get_engine().connect() as db:
                current = db.execute(select(usuarios_table.c.rol, usuarios_table.c.activo)
                    .where(usuarios_table.c.id == int(user_id))).first()
            if current is None or not current.activo or current.rol not in ROLE_LABELS:
                st.session_state.clear()
                st.rerun()
            st.session_state["role"] = current.rol
        top_left, top_right = st.columns([8, 1])
        role_label = ROLE_LABELS.get(st.session_state.get("role"), "Sin acceso")
        top_left.caption(f"Sesión: {st.session_state['username']} · {role_label}")
        if top_right.button("Salir"):
            st.session_state.clear()
            st.rerun()
        return True

    st.title("📦 Karay Fill Rate")
    st.subheader("Iniciar sesión")
    with st.form("login"):
        username = st.text_input("Usuario")
        password = st.text_input("Contraseña", type="password")
        submitted = st.form_submit_button("Ingresar", type="primary", width="stretch")
    if submitted:
        typed_username = username.strip()
        expected = users.get(typed_username)
        if expected is not None and hmac.compare_digest(password, expected):
            st.session_state["authenticated"] = True
            st.session_state["username"] = typed_username
            st.session_state["role"] = "admin"
            st.rerun()

        db_user = authenticate_database_user(typed_username, password)
        if db_user is not None:
            st.session_state["authenticated"] = True
            st.session_state["username"] = str(db_user.get("nombre") or db_user["username"])
            st.session_state["role"] = str(db_user.get("rol") or "operador")
            st.session_state["user_id"] = int(db_user["id"])
            st.rerun()
        st.error("Usuario o contraseña incorrectos.")
    return False


def main() -> None:
    st.set_page_config(page_title="Karay Fill Rate", page_icon="📦", layout="wide")
    init_database()
    if not login_required():
        return
    st.title("📦 Karay Fill Rate")
    role = st.session_state.get("role")
    if role == "operador":
        st.info("Sesión de operador: puedes procesar pedidos y facturas para calcular y guardar el Fill Rate.")
        processing_tab()
        return
    if role == "supervisor":
        process, fill = st.tabs(["📦 Procesar pedidos", "🚚 Fill Rate"])
        with process:
            processing_tab()
        with fill:
            forecast_tab()
        return
    if role == "jefe":
        st.info("Sesión de Jefe · Solo lectura. Puedes consultar, filtrar y descargar información; no modificar registros.")
        history, forecast, users = st.tabs(["🕘 Histórico", "📊 Indicadores", "👥 Usuarios"])
        with history:
            history_tab()
        with forecast:
            forecast_tab()
        with users:
            users_tab()
        return
    if role != "admin":
        st.error("Tu usuario no tiene permisos asignados.")
        return

    process, history, forecast, users = st.tabs([
        "📦 Procesar pedidos", "🕘 Histórico", "📊 Indicadores", "👥 Usuarios"
    ])
    with process:
        processing_tab()
    with history:
        history_tab()
    with forecast:
        forecast_tab()
    with users:
        users_tab()


if __name__ == "__main__":
    main()
