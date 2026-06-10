"""
Buscador de empresas por RUC - GUI
URL: https://www.universidadperu.com/empresas/busqueda/
Estilo monocromo Macintosh clasico
"""

import re
import time
import threading
import tkinter as tk
from datetime import date
from typing import Optional
from tkinter import filedialog, messagebox

import pandas as pd
from bs4 import BeautifulSoup
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait
from selenium.common.exceptions import TimeoutException, WebDriverException

URL_BUSQUEDA = "https://www.universidadperu.com/empresas/busqueda/"
XPATH_INPUT  = '//*[@id="buscaempresa1"]'
TIMEOUTS     = [2, 4, 6]
DELAY_QUERY  = 0.15

_LABEL_MAP = {
    "Razón Social":             "razon_social",
    "Nombre Comercial":         "nombre_comercial",
    "Tipo Empresa":             "tipo_empresa",
    "Condición":                "condicion",
    "Fecha Inicio Actividades": "fecha_inicio",
    "Dirección Legal":          "direccion",
    "Urbanizacion":             "urbanizacion",
    "Distrito / Ciudad":        "distrito",
    "Departamento":             "departamento",
    "Estado Domicilio":         "estado_domicilio",
}

COLS_EXPORT = [
    "ruc", "razon_social", "nombre_comercial", "tipo_empresa",
    "condicion", "fecha_inicio", "direccion", "urbanizacion",
    "distrito", "departamento", "estado_domicilio",
    "descripcion", "url", "error",
]

_CAMPOS_VACIOS = {c: "Sin Datos" for c in COLS_EXPORT if c not in ("ruc", "error")}

CAMPOS_ETIQUETAS = [
    ("ruc",             "RUC"),
    ("razon_social",    "Razon Social"),
    ("nombre_comercial","Nombre Comercial"),
    ("tipo_empresa",    "Tipo Empresa"),
    ("condicion",       "Condicion"),
    ("fecha_inicio",    "Fecha Inicio"),
    ("direccion",       "Direccion"),
    ("urbanizacion",    "Urbanizacion"),
    ("distrito",        "Distrito"),
    ("departamento",    "Departamento"),
    ("estado_domicilio","Estado Domicilio"),
    ("descripcion",     "Descripcion"),
    ("url",             "URL"),
]

FORMATOS = ["xlsx", "csv", "txt", "parquet", "html"]

BG        = "#FFFFFF"
FG        = "#000000"
SEPARADOR = "#DDDDDD"
LOG_OK    = "#006600"
LOG_ERR   = "#CC0000"

FONT       = ("Courier New", 9)
FONT_BOLD  = ("Courier New", 9, "bold")
FONT_TITLE = ("Courier New", 10, "bold")
FONT_SMALL = ("Courier New", 8)

PLACEHOLDER = (
    "Ingresa multiples RUCs separados por coma o por linea:\n"
    "\n"
    "Ejemplo por coma:\n"
    "20554545743,20100070970,20613009630\n"
    "\n"
    "Ejemplo por linea:\n"
    "20554545743\n"
    "20100070970\n"
    "20613009630"
)


def validar_ruc(ruc: str) -> bool:
    return bool(re.fullmatch(r"\d{11}", ruc.strip()))


def _empty_result(ruc: str) -> dict:
    return {"ruc": ruc, **_CAMPOS_VACIOS, "error": None}


def _error_result(ruc: str, msg: str) -> dict:
    return _empty_result(ruc) | {"error": msg}


def _build_driver(headless: bool = True) -> webdriver.Chrome:
    opts = Options()
    if headless:
        opts.add_argument("--headless=new")
    opts.add_argument("--no-sandbox")
    opts.add_argument("--disable-dev-shm-usage")
    opts.add_argument("--disable-gpu")
    opts.add_argument("--window-size=1280,900")
    opts.add_argument("--log-level=3")
    opts.add_argument("--disable-blink-features=AutomationControlled")
    opts.add_argument("--disable-extensions")
    opts.add_argument("--disable-infobars")
    opts.add_argument("--disable-notifications")
    opts.add_argument(
        "user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    )
    opts.add_experimental_option("excludeSwitches", ["enable-automation"])
    opts.add_experimental_option("useAutomationExtension", False)
    driver = webdriver.Chrome(options=opts)
    driver.execute_cdp_cmd(
        "Page.addScriptToEvaluateOnNewDocument",
        {"source": "Object.defineProperty(navigator,'webdriver',{get:()=>undefined})"},
    )
    return driver


def _parsear_perfil(html: str, ruc: str) -> Optional[dict]:
    soup = BeautifulSoup(html, "html.parser")

    h1 = soup.find("h1")
    if h1 and "No hay ninguna empresa" in h1.text:
        return None

    datos: dict = {}

    for dt in soup.select("#infoempresa dl dt"):
        label = dt.get_text(strip=True)
        dd = dt.find_next_sibling("dd")
        valor = dd.get_text(" ", strip=True) if dd else ""
        campo = _LABEL_MAP.get(label)
        if campo:
            datos[campo] = valor or "Sin Datos"

    for p in soup.find_all("p"):
        if "Acerca de" in p.get_text():
            sig = p.find_next_sibling("p")
            if sig:
                datos["descripcion"] = sig.get_text(strip=True) or "Sin Datos"
                break

    canonical = soup.find("link", rel="canonical")
    if canonical:
        datos["url"] = canonical.get("href", "") or "Sin Datos"

    if not datos:
        return None

    result = {"ruc": ruc}
    for campo in _CAMPOS_VACIOS:
        result[campo] = datos.get(campo, "Sin Datos")
    result["error"] = None
    return result


class RUCBuscador:
    def __init__(self, delay: float = DELAY_QUERY, headless: bool = True):
        self.delay = delay
        self.headless = headless
        self._driver: Optional[webdriver.Chrome] = None

    def _ensure_driver(self):
        if not self._driver:
            self._driver = _build_driver(self.headless)

    def _buscar_ruc(self, ruc: str) -> dict:
        self._ensure_driver()

        for intento, timeout in enumerate(TIMEOUTS, 1):
            try:
                wait = WebDriverWait(self._driver, timeout)

                if URL_BUSQUEDA not in self._driver.current_url:
                    self._driver.get(URL_BUSQUEDA)

                input_el = wait.until(
                    EC.presence_of_element_located((By.XPATH, XPATH_INPUT))
                )
                input_el.clear()
                input_el.send_keys(ruc)
                input_el.send_keys(Keys.RETURN)

                wait.until(
                    lambda d: d.current_url != URL_BUSQUEDA
                    or d.find_elements(By.CSS_SELECTOR, "#infoempresa")
                    or d.find_elements(By.XPATH, "//h1[contains(text(),'No hay')]")
                )

                html = self._driver.page_source
                datos = _parsear_perfil(html, ruc)

                try:
                    self._driver.get(URL_BUSQUEDA)
                except Exception:
                    pass

                return datos if datos is not None else _empty_result(ruc)

            except TimeoutException:
                if intento == len(TIMEOUTS):
                    return _error_result(ruc, f"Timeout {timeout}s")
                try:
                    self._driver.get(URL_BUSQUEDA)
                except Exception:
                    pass

            except WebDriverException as exc:
                if intento == len(TIMEOUTS):
                    return _error_result(ruc, str(exc)[:80])
                try:
                    self._driver.get(URL_BUSQUEDA)
                except Exception:
                    pass

        return _error_result(ruc, "Fallo desconocido")

    def consultar_ruc(self, ruc: str) -> dict:
        if not validar_ruc(ruc):
            return _error_result(ruc, "RUC invalido (11 digitos)")
        return self._buscar_ruc(ruc)

    def consultar_masiva(
        self,
        rucs: list,
        on_progress=None,
        on_log=None,
        is_running=None,
    ) -> list:
        validos   = [r for r in rucs if validar_ruc(r)]
        invalidos = [r for r in rucs if not validar_ruc(r)]
        total     = len(validos)
        procesados = 0
        resultados = []

        for ruc in validos:
            if is_running and not is_running():
                break

            res = self._buscar_ruc(ruc)
            resultados.append(res)
            procesados += 1

            if on_log:
                on_log(res)
            if on_progress:
                on_progress(procesados, total)

            if procesados < len(validos) and (not is_running or is_running()):
                time.sleep(self.delay)

        for ruc in invalidos:
            res = _error_result(ruc, "RUC invalido")
            resultados.append(res)
            if on_log:
                on_log(res)

        return resultados

    def close(self):
        if self._driver:
            try:
                self._driver.quit()
            except Exception:
                pass
            self._driver = None


def exportar_datos(datos: list, formato: str, ruta: str):
    df = pd.DataFrame([{c: r.get(c, "") or "" for c in COLS_EXPORT} for r in datos])
    fmt = formato.lower()
    if fmt == "xlsx":
        df.to_excel(ruta, index=False, engine="openpyxl")
    elif fmt == "csv":
        df.to_csv(ruta, index=False, encoding="utf-8-sig")
    elif fmt == "txt":
        df.to_csv(ruta, index=False, sep="\t", encoding="utf-8-sig")
    elif fmt == "parquet":
        df.to_parquet(ruta, index=False, engine="pyarrow")
    elif fmt == "html":
        df.to_html(ruta, index=False)
    else:
        raise ValueError(f"Formato desconocido: {formato}")


class MacProgressBar(tk.Canvas):
    def __init__(self, parent, height=12, **kwargs):
        super().__init__(parent, height=height, bg=BG,
                         highlightthickness=1, highlightbackground=FG, **kwargs)
        self._pct = 0.0
        self.bind("<Configure>", lambda e: self._draw())

    def set(self, value: float):
        self._pct = max(0.0, min(100.0, value))
        self._draw()

    def _draw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w <= 2:
            return
        fw = int((self._pct / 100.0) * (w - 2))
        if fw > 0:
            self.create_rectangle(1, 1, 1 + fw, h - 1, fill=FG, outline="")


def _mac_btn(parent, text, command, inverted=True):
    bg_n, fg_n = (FG, BG) if inverted else (BG, FG)
    b = tk.Label(parent, text=text, bg=bg_n, fg=fg_n, font=FONT_BOLD,
                 cursor="hand2", padx=10, pady=4, relief=tk.FLAT,
                 highlightthickness=1, highlightbackground=FG)
    b._enabled = True

    def _click(e):
        if b._enabled:
            command()

    def _enter(e):
        if b._enabled:
            b.config(bg=BG if inverted else FG, fg=FG if inverted else BG)

    def _leave(e):
        if b._enabled:
            b.config(bg=bg_n, fg=fg_n)

    b.bind("<Button-1>", _click)
    b.bind("<Enter>", _enter)
    b.bind("<Leave>", _leave)
    return b


def _entry(parent, textvariable, width=14, **kwargs):
    return tk.Entry(parent, textvariable=textvariable, width=width, font=FONT,
                    bg=BG, fg=FG, insertbackground=FG, relief=tk.FLAT,
                    highlightthickness=1, highlightbackground=FG, highlightcolor=FG,
                    **kwargs)


def _lbl(parent, text, font=None, **kwargs):
    return tk.Label(parent, text=text, bg=BG, fg=FG, font=font or FONT, **kwargs)


class AppRUCGUI(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Buscador de Empresas por RUC")
        self.configure(bg=BG)
        self.resizable(False, False)
        self.buscador: Optional[RUCBuscador] = None
        self._running = False
        self._resultados: list = []
        self._placeholder_activo = True
        self._tab_btns: dict = {}
        self._panels: dict = {}
        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._center_window()

    def _center_window(self):
        self.update_idletasks()
        w, h = self.winfo_width(), self.winfo_height()
        x = (self.winfo_screenwidth() - w) // 2
        y = (self.winfo_screenheight() - h) // 2
        self.geometry(f"+{x}+{y}")

    def _build_ui(self):
        self._build_header()
        self._build_tab_bar()
        self._content = tk.Frame(self, bg=BG, padx=12, pady=10)
        self._content.pack(fill=tk.BOTH)
        for tab_id, builder in [
            ("individual", self._build_panel_individual),
            ("masiva",     self._build_panel_masiva),
            ("tutorial",   self._build_panel_tutorial),
        ]:
            frame = tk.Frame(self._content, bg=BG)
            self._panels[tab_id] = frame
            builder(frame)
        self._show_tab("individual")
        self._build_status_bar()

    def _build_header(self):
        hdr = tk.Frame(self, bg=FG, padx=10, pady=6)
        hdr.pack(fill=tk.X)
        tk.Label(hdr, text="BUSCADOR DE EMPRESAS POR RUC",
                 bg=FG, fg=BG, font=FONT_TITLE).pack(side=tk.LEFT)
        tk.Label(hdr, text="RPAPP_BAHC_RUC",
                 bg=FG, fg=BG, font=FONT_SMALL).pack(side=tk.RIGHT, pady=2)

    def _build_tab_bar(self):
        bar = tk.Frame(self, bg=FG)
        bar.pack(fill=tk.X)
        for tab_id, label in [
            ("individual", "  INDIVIDUAL  "),
            ("masiva",     "  MASIVA  "),
            ("tutorial",   "  TUTORIAL  "),
        ]:
            btn = tk.Label(bar, text=label, bg=BG, fg=FG,
                           font=FONT_BOLD, cursor="hand2", pady=5)
            btn.pack(side=tk.LEFT)
            btn.bind("<Button-1>", lambda e, t=tab_id: self._show_tab(t))
            self._tab_btns[tab_id] = btn
        tk.Frame(bar, bg=BG).pack(side=tk.LEFT, fill=tk.X, expand=True)

    def _show_tab(self, tab: str):
        for t, frame in self._panels.items():
            if t == tab:
                frame.pack(fill=tk.BOTH)
            else:
                frame.pack_forget()
        for t, btn in self._tab_btns.items():
            btn.config(bg=FG if t == tab else BG, fg=BG if t == tab else FG)

    def _build_panel_individual(self, p: tk.Frame):
        row = tk.Frame(p, bg=BG)
        row.pack(fill=tk.X, pady=(0, 6))
        _lbl(row, "RUC:").pack(side=tk.LEFT)
        self._ruc_var = tk.StringVar()
        e = _entry(row, self._ruc_var, width=15)
        e.pack(side=tk.LEFT, padx=(6, 8), ipady=4)
        e.bind("<Return>", lambda ev: self._buscar_individual())
        _mac_btn(row, "BUSCAR", self._buscar_individual, inverted=True).pack(side=tk.LEFT)

        self._lbl_err_ind = tk.Label(p, text="", bg=BG, fg=FG,
                                     font=FONT_SMALL, anchor="w")
        self._lbl_err_ind.pack(fill=tk.X, pady=(0, 4))

        tbl = tk.Frame(p, bg=BG, highlightthickness=1, highlightbackground=FG)
        tbl.pack(fill=tk.X)

        hdr_row = tk.Frame(tbl, bg=FG)
        hdr_row.pack(fill=tk.X)
        tk.Label(hdr_row, text="CAMPO", bg=FG, fg=BG, font=FONT_BOLD,
                 width=18, anchor="w", padx=6, pady=3).pack(side=tk.LEFT)
        tk.Frame(hdr_row, bg=SEPARADOR, width=1).pack(side=tk.LEFT, fill=tk.Y)
        tk.Label(hdr_row, text="VALOR", bg=FG, fg=BG, font=FONT_BOLD,
                 anchor="w", padx=6, pady=3).pack(side=tk.LEFT, fill=tk.X, expand=True)

        self._res_labels: dict = {}
        for idx, (campo, etiqueta) in enumerate(CAMPOS_ETIQUETAS):
            row_bg = BG if idx % 2 == 0 else SEPARADOR
            dr = tk.Frame(tbl, bg=row_bg)
            dr.pack(fill=tk.X)
            tk.Label(dr, text=etiqueta, bg=row_bg, fg=FG, font=FONT_BOLD,
                     width=18, anchor="w", padx=6, pady=3).pack(side=tk.LEFT)
            tk.Frame(dr, bg=SEPARADOR, width=1).pack(side=tk.LEFT, fill=tk.Y)
            val = tk.Label(dr, text="-", bg=row_bg, fg=FG, font=FONT,
                           anchor="w", padx=6, pady=3, wraplength=300)
            val.pack(side=tk.LEFT, fill=tk.X, expand=True)
            self._res_labels[campo] = val

    def _build_panel_masiva(self, p: tk.Frame):
        _lbl(p, "RUCs a consultar (separados por coma o por linea):").pack(anchor="w")

        txt_frame = tk.Frame(p, bg=BG, highlightthickness=1, highlightbackground=FG)
        txt_frame.pack(fill=tk.X, pady=(2, 4))
        self._text_rucs = tk.Text(
            txt_frame, height=6, bg=BG, fg=FG, insertbackground=FG,
            font=FONT, relief=tk.FLAT, wrap=tk.WORD, highlightthickness=0,
        )
        scr = tk.Scrollbar(txt_frame, orient=tk.VERTICAL, command=self._text_rucs.yview,
                           bg=BG, troughcolor=SEPARADOR, relief=tk.FLAT, width=10)
        self._text_rucs.configure(yscrollcommand=scr.set)
        self._text_rucs.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scr.pack(side=tk.RIGHT, fill=tk.Y)
        self._set_placeholder()
        self._text_rucs.bind("<FocusIn>", self._on_focus_in)
        self._text_rucs.bind("<FocusOut>", self._on_focus_out)

        file_row = tk.Frame(p, bg=BG)
        file_row.pack(fill=tk.X, pady=(0, 6))
        _mac_btn(file_row, "CARGAR ARCHIVO (Excel/CSV)", self._cargar_archivo,
                 inverted=False).pack(side=tk.LEFT)
        self._lbl_archivo = tk.Label(file_row, text="", bg=BG, fg=FG,
                                     font=FONT_SMALL, anchor="w")
        self._lbl_archivo.pack(side=tk.LEFT, padx=(8, 0))

        ctrl_row = tk.Frame(p, bg=BG)
        ctrl_row.pack(fill=tk.X, pady=(0, 6))
        _lbl(ctrl_row, "Delay (seg):").pack(side=tk.LEFT)
        self._delay_var = tk.DoubleVar(value=0.15)
        tk.Spinbox(ctrl_row, from_=0.10, to=0.30, increment=0.05,
                   textvariable=self._delay_var, width=5, format="%.2f",
                   bg=BG, fg=FG, insertbackground=FG, relief=tk.FLAT,
                   highlightthickness=1, highlightbackground=FG, font=FONT,
                   buttonbackground=BG).pack(side=tk.LEFT, padx=(6, 0), ipady=2)

        prog_row = tk.Frame(p, bg=BG)
        prog_row.pack(fill=tk.X, pady=(6, 8))
        self._progressbar = MacProgressBar(prog_row, height=14)
        self._progressbar.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self._lbl_pct = tk.Label(prog_row, text="0%", bg=BG, fg=FG,
                                 font=FONT_SMALL, width=5)
        self._lbl_pct.pack(side=tk.LEFT, padx=(6, 0))

        tk.Frame(p, bg=SEPARADOR, height=1).pack(fill=tk.X, pady=(0, 8))

        exp_row = tk.Frame(p, bg=BG)
        exp_row.pack(fill=tk.X, pady=(0, 6))
        _lbl(exp_row, "Formato:").pack(side=tk.LEFT)
        self._formato_var = tk.StringVar(value="xlsx")
        om = tk.OptionMenu(exp_row, self._formato_var, *FORMATOS)
        om.config(bg=BG, fg=FG, font=FONT, relief=tk.FLAT,
                  highlightthickness=1, highlightbackground=FG,
                  activebackground=FG, activeforeground=BG, bd=0)
        om["menu"].config(bg=BG, fg=FG, font=FONT, relief=tk.FLAT, bd=0,
                          activebackground=FG, activeforeground=BG)
        om.pack(side=tk.LEFT, padx=(4, 10))
        _lbl(exp_row, "Nombre:").pack(side=tk.LEFT)
        self._nombre_var = tk.StringVar(
            value=f"consulta_ruc_{date.today().isoformat()}")
        _entry(exp_row, self._nombre_var, width=22).pack(
            side=tk.LEFT, padx=(4, 0), ipady=2)

        btn_row = tk.Frame(p, bg=BG)
        btn_row.pack(fill=tk.X, pady=(4, 0))
        self._btn_iniciar  = _mac_btn(btn_row, "INICIAR",  self._iniciar_masiva, inverted=True)
        self._btn_iniciar.pack(side=tk.LEFT)
        self._btn_cancelar = _mac_btn(btn_row, "CANCELAR", self._cancelar,        inverted=False)
        self._btn_cancelar.pack(side=tk.LEFT, padx=(6, 0))
        self._btn_exportar = _mac_btn(btn_row, "EXPORTAR", self._exportar,        inverted=False)
        self._btn_exportar.pack(side=tk.LEFT, padx=(6, 0))
        self._btn_cancelar._enabled = False
        self._btn_exportar._enabled = False
        self._btn_cancelar.config(cursor="")
        self._btn_exportar.config(cursor="")

        tk.Frame(p, bg=SEPARADOR, height=1).pack(fill=tk.X, pady=(8, 2))
        log_frame = tk.Frame(p, bg=BG, highlightthickness=1, highlightbackground=SEPARADOR)
        log_frame.pack(fill=tk.X)
        self._text_log = tk.Text(
            log_frame, height=4, bg=BG, fg=FG, insertbackground=FG,
            font=FONT_SMALL, relief=tk.FLAT, state=tk.DISABLED,
            wrap=tk.NONE, highlightthickness=0,
        )
        self._text_log.tag_config("ok",    foreground=LOG_OK)
        self._text_log.tag_config("error", foreground=LOG_ERR)
        lsy = tk.Scrollbar(log_frame, orient=tk.VERTICAL,   command=self._text_log.yview,
                           bg=BG, troughcolor=SEPARADOR, relief=tk.FLAT, width=10)
        lsx = tk.Scrollbar(log_frame, orient=tk.HORIZONTAL, command=self._text_log.xview,
                           bg=BG, troughcolor=SEPARADOR, relief=tk.FLAT)
        self._text_log.configure(yscrollcommand=lsy.set, xscrollcommand=lsx.set)
        self._text_log.grid(row=0, column=0, sticky="nsew")
        lsy.grid(row=0, column=1, sticky="ns")
        lsx.grid(row=1, column=0, sticky="ew")
        log_frame.grid_rowconfigure(0, weight=1)
        log_frame.grid_columnconfigure(0, weight=1)

    def _build_panel_tutorial(self, p: tk.Frame):
        texto = (
            "TUTORIAL - BUSCADOR DE EMPRESAS POR RUC\n"
            "\n"
            "Fuente: https://www.universidadperu.com/empresas/busqueda/\n"
            "Herramienta: Selenium Chrome headless + BeautifulSoup\n"
            "\n"
            "Consulta Individual:\n"
            "  1. Ingresa RUC de 11 digitos (ej: 20554545743)\n"
            "  2. Presiona Enter o haz clic en BUSCAR\n"
            "  3. Resultado: tabla con datos de la empresa\n"
            "\n"
            "Consulta Masiva:\n"
            "  1. Pega RUCs separados por coma o por linea\n"
            "  2. O carga archivo Excel/CSV con RUCs en columna A\n"
            "  3. Elige formato y nombre de archivo de salida\n"
            "  4. Haz clic en INICIAR y luego en EXPORTAR\n"
            "\n"
            "Columnas de resultado:\n"
            "  RUC              : identificador tributario (11 digitos)\n"
            "  Razon Social     : nombre legal registrado\n"
            "  Nombre Comercial : nombre comercial de la empresa\n"
            "  Tipo Empresa     : S.A.C., E.I.R.L., S.A.A., etc.\n"
            "  Condicion        : ACTIVO, BAJA DE OFICIO, etc.\n"
            "  Fecha Inicio     : fecha de inicio de actividades\n"
            "  Direccion        : direccion legal registrada en SUNAT\n"
            "  Urbanizacion     : urbanizacion de la direccion\n"
            "  Distrito         : distrito y ciudad\n"
            "  Departamento     : departamento\n"
            "  Estado Domicilio : HABIDO, NO HABIDO\n"
            "  Descripcion      : descripcion de la empresa (si existe)\n"
            "  URL              : enlace al perfil en UniversidadPeru.com\n"
            "\n"
            "RUCs de prueba:\n"
            "  20554545743  (Corporacion Primax S.A.A.)\n"
            "  20100070970\n"
            "  99999999999  (RUC inventado, sin datos)\n"
            "\n"
            "Notas:\n"
            "  'Sin Datos' indica que la empresa no fue encontrada o\n"
            "  el campo no esta disponible en la pagina.\n"
            "  Delay minimo recomendado: 0.15 seg entre consultas.\n"
            "  Chrome se inicia en modo headless (sin ventana visible)."
        )
        txt = tk.Text(p, height=30, bg=BG, fg=FG, font=FONT, relief=tk.FLAT,
                      wrap=tk.WORD, state=tk.NORMAL,
                      highlightthickness=1, highlightbackground=SEPARADOR,
                      padx=8, pady=6)
        txt.insert("1.0", texto)
        txt.configure(state=tk.DISABLED)
        txt.pack(fill=tk.BOTH)

    def _build_status_bar(self):
        tk.Frame(self, bg=SEPARADOR, height=1).pack(fill=tk.X, side=tk.BOTTOM)
        bar = tk.Frame(self, bg=BG, padx=8, pady=3)
        bar.pack(fill=tk.X, side=tk.BOTTOM)
        self._status_var = tk.StringVar(value="Listo.")
        tk.Label(bar, textvariable=self._status_var, bg=BG, fg=FG,
                 font=FONT_SMALL, anchor="w").pack(fill=tk.X)

    def _status(self, msg: str):
        self.after(0, lambda: self._status_var.set(msg))

    def _log_append(self, texto: str, tag: str = ""):
        def _ins():
            self._text_log.configure(state=tk.NORMAL)
            self._text_log.insert(tk.END, texto + "\n", tag)
            self._text_log.see(tk.END)
            self._text_log.configure(state=tk.DISABLED)
        self.after(0, _ins)

    def _set_placeholder(self):
        self._text_rucs.delete("1.0", tk.END)
        self._text_rucs.insert("1.0", PLACEHOLDER)
        self._placeholder_activo = True

    def _on_focus_in(self, e):
        if self._placeholder_activo:
            self._text_rucs.delete("1.0", tk.END)
            self._placeholder_activo = False

    def _on_focus_out(self, e):
        if not self._text_rucs.get("1.0", tk.END).strip():
            self._set_placeholder()

    def _get_text_rucs(self) -> str:
        return "" if self._placeholder_activo else self._text_rucs.get("1.0", tk.END)

    def _parse_rucs_texto(self) -> list:
        texto = self._get_text_rucs()
        return [t.strip() for t in re.split(r"[,\s\n]+", texto) if t.strip()]

    # ---- Individual ----

    def _buscar_individual(self):
        ruc = self._ruc_var.get().strip()
        if not validar_ruc(ruc):
            self._lbl_err_ind.config(
                text="El RUC debe tener exactamente 11 digitos numericos.")
            return
        self._lbl_err_ind.config(text="")
        for campo, _ in CAMPOS_ETIQUETAS:
            self._res_labels[campo].config(text="...")
        self._status(f"Consultando RUC {ruc}...")

        def _worker():
            try:
                if not self.buscador:
                    self.buscador = RUCBuscador()
                r = self.buscador.consultar_ruc(ruc)
            except Exception as exc:
                r = _error_result(ruc, str(exc))
            self.after(0, lambda: self._mostrar_individual(r))

        threading.Thread(target=_worker, daemon=True).start()

    def _mostrar_individual(self, r: dict):
        if r.get("error"):
            self._lbl_err_ind.config(text=f"Error: {r['error']}")
            for campo, _ in CAMPOS_ETIQUETAS:
                self._res_labels[campo].config(text="-")
        else:
            self._lbl_err_ind.config(text="")
            for campo, _ in CAMPOS_ETIQUETAS:
                self._res_labels[campo].config(
                    text=str(r.get(campo, "Sin Datos") or "Sin Datos"))
        self._status(
            f"RUC {r['ruc']} | {r.get('razon_social','Sin Datos')} "
            f"| {r.get('condicion','')}"
        )

    # ---- Masiva ----

    def _cargar_archivo(self):
        ruta = filedialog.askopenfilename(
            filetypes=[("Excel y CSV", "*.xlsx *.xls *.csv"),
                       ("Excel", "*.xlsx *.xls"), ("CSV", "*.csv")],
            title="Seleccionar archivo con RUCs",
        )
        if not ruta:
            return
        try:
            if ruta.lower().endswith((".xlsx", ".xls")):
                df = pd.read_excel(ruta, header=None, dtype=str)
            else:
                df = pd.read_csv(ruta, header=None, dtype=str)
            rucs = df.iloc[:, 0].fillna("").astype(str).str.strip().tolist()
            rucs = [r for r in rucs if r and r.lower() not in ("ruc", "nan")]
            if not rucs:
                messagebox.showwarning("Sin datos",
                                       "No se encontraron RUCs en la columna A.")
                return
            self._text_rucs.delete("1.0", tk.END)
            self._text_rucs.insert("1.0", "\n".join(rucs))
            self._placeholder_activo = False
            nombre = ruta.split("/")[-1].split("\\")[-1]
            self._lbl_archivo.config(text=f"{nombre} ({len(rucs)} RUCs)")
            self._status(f"Cargado: {nombre} ({len(rucs)} RUCs)")
        except Exception as exc:
            messagebox.showerror("Error al cargar archivo", str(exc))

    def _iniciar_masiva(self):
        rucs = self._parse_rucs_texto()
        if not rucs:
            messagebox.showwarning(
                "Sin datos",
                "Ingresa RUCs en el campo de texto o carga un archivo.")
            return

        invalidos = [r for r in rucs if not validar_ruc(r)]
        if invalidos:
            lista = ", ".join(invalidos[:6]) + ("..." if len(invalidos) > 6 else "")
            if not messagebox.askyesno(
                "RUC invalidos",
                f"{len(invalidos)} RUC invalidos seran marcados como error:\n{lista}"
                "\n\nContinuar?",
            ):
                return

        self._resultados = []
        self._running = True
        self._progressbar.set(0)
        self._lbl_pct.config(text="0%")
        self._text_log.configure(state=tk.NORMAL)
        self._text_log.delete("1.0", tk.END)
        self._text_log.configure(state=tk.DISABLED)

        self._btn_iniciar._enabled = False
        self._btn_iniciar.config(cursor="")
        self._btn_cancelar._enabled = True
        self._btn_cancelar.config(cursor="hand2")
        self._btn_exportar._enabled = False
        self._btn_exportar.config(cursor="")

        delay = max(0.10, self._delay_var.get())

        def _log_result(r: dict):
            if r.get("error"):
                self._log_append(f"RUC {r['ruc']}: ERROR - {r['error']}", "error")
            elif r.get("razon_social") == "Sin Datos":
                self._log_append(f"RUC {r['ruc']}: Sin Datos")
            else:
                self._log_append(
                    f"RUC {r['ruc']}: {r['razon_social']} | {r.get('condicion','')}",
                    "ok",
                )

        def _on_progress(proc, total):
            pct = (proc / total * 100) if total else 0
            self.after(0, lambda p=pct, pr=proc, t=total: (
                self._progressbar.set(p),
                self._lbl_pct.config(text=f"{p:.0f}%"),
                self._status_var.set(f"Procesando {pr}/{t} RUCs..."),
            ))

        def _worker():
            try:
                if not self.buscador:
                    self.buscador = RUCBuscador(delay=delay)
                else:
                    self.buscador.delay = delay

                self.buscador.consultar_masiva(
                    rucs,
                    on_progress=_on_progress,
                    on_log=lambda r: (self._resultados.append(r), _log_result(r)),
                    is_running=lambda: self._running,
                )
            except Exception as exc:
                self._log_append(f"Error fatal: {exc}", "error")
            finally:
                self._running = False
                self.after(0, self._finalizar_masiva)

        threading.Thread(target=_worker, daemon=True).start()

    def _finalizar_masiva(self):
        self._btn_iniciar._enabled = True
        self._btn_iniciar.config(cursor="hand2")
        self._btn_cancelar._enabled = False
        self._btn_cancelar.config(cursor="")
        if self._resultados:
            self._btn_exportar._enabled = True
            self._btn_exportar.config(cursor="hand2")
        total    = len(self._resultados)
        encontrados = sum(1 for r in self._resultados
                          if r.get("razon_social") != "Sin Datos" and not r.get("error"))
        errores  = sum(1 for r in self._resultados if r.get("error"))
        self._progressbar.set(100)
        self._lbl_pct.config(text="100%")
        self._status(
            f"Completado: {total} RUCs | Encontrados={encontrados} | Errores={errores}"
        )

    def _cancelar(self):
        if self._running:
            self._running = False
            self._status("Cancelando consulta actual...")

    def _exportar(self):
        if not self._resultados:
            messagebox.showwarning("Sin datos", "No hay resultados para exportar.")
            return
        fmt = self._formato_var.get()
        nombre = self._nombre_var.get().strip() or f"consulta_ruc_{date.today().isoformat()}"
        if not nombre.endswith(f".{fmt}"):
            nombre = f"{nombre}.{fmt}"
        ext_map = {
            "xlsx": [("Excel", "*.xlsx")], "csv": [("CSV", "*.csv")],
            "txt":  [("Texto tabulado", "*.txt")],
            "parquet": [("Parquet", "*.parquet")], "html": [("HTML", "*.html")],
        }
        ruta = filedialog.asksaveasfilename(
            defaultextension=f".{fmt}",
            filetypes=ext_map.get(fmt, [("Todos", "*.*")]),
            initialfile=nombre, title="Guardar resultados",
        )
        if not ruta:
            return
        try:
            exportar_datos(self._resultados, fmt, ruta)
            self._status(f"Exportado: {ruta}")
            messagebox.showinfo("Exportacion exitosa", f"Guardado en:\n{ruta}")
        except Exception as exc:
            messagebox.showerror("Error al exportar", str(exc))

    def _on_close(self):
        if self._running:
            if not messagebox.askyesno("En progreso",
                                       "Hay una consulta activa. Cerrar de todas formas?"):
                return
        self._running = False
        if self.buscador:
            self.buscador.close()
        self.destroy()


def main():
    app = AppRUCGUI()
    app.mainloop()


if __name__ == "__main__":
    main()
