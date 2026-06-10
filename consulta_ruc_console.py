"""
Buscador de empresas por RUC - Modo Consola
URL: https://www.universidadperu.com/empresas/busqueda/
Uso: python consulta_ruc_console.py [opciones]
"""

import argparse
import csv
import json
import re
import sys
import time
from typing import Optional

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

COLS_SALIDA = [
    "ruc", "razon_social", "nombre_comercial", "tipo_empresa",
    "condicion", "fecha_inicio", "direccion", "urbanizacion",
    "distrito", "departamento", "estado_domicilio",
    "descripcion", "url", "error",
]

_CAMPOS_VACIOS = {
    "razon_social": "Sin Datos", "nombre_comercial": "Sin Datos",
    "tipo_empresa": "Sin Datos", "condicion": "Sin Datos",
    "fecha_inicio": "Sin Datos", "direccion": "Sin Datos",
    "urbanizacion": "Sin Datos", "distrito": "Sin Datos",
    "departamento": "Sin Datos", "estado_domicilio": "Sin Datos",
    "descripcion": "Sin Datos", "url": "Sin Datos",
}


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

    def _ir_a_busqueda(self, timeout: float):
        wait = WebDriverWait(self._driver, timeout)
        self._driver.get(URL_BUSQUEDA)
        wait.until(EC.presence_of_element_located((By.XPATH, XPATH_INPUT)))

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
        verbose: bool = True,
        on_progress=None,
        on_log=None,
        is_running=None,
    ) -> list:
        validos   = [r for r in rucs if validar_ruc(r)]
        invalidos = [r for r in rucs if not validar_ruc(r)]
        total     = len(rucs)
        procesados = 0
        resultados = []

        for ruc in validos:
            if is_running and not is_running():
                break

            res = self._buscar_ruc(ruc)
            resultados.append(res)
            procesados += 1

            if verbose:
                if res.get("error"):
                    print(f"[ERROR] {ruc}: {res['error']}", file=sys.stderr)
                elif res.get("razon_social") == "Sin Datos":
                    print(f"[SIN DATOS] {ruc}")
                else:
                    print(
                        f"[OK] {ruc} | {res['razon_social']} "
                        f"({res.get('condicion', '')})"
                    )

            if on_log:
                on_log(res)
            if on_progress:
                on_progress(procesados, total)

            if procesados < len(validos):
                time.sleep(self.delay)

        for ruc in invalidos:
            res = _error_result(ruc, "RUC invalido")
            resultados.append(res)
            if verbose:
                print(f"[ERROR] {ruc}: RUC invalido (11 digitos)", file=sys.stderr)
            if on_log:
                on_log(res)

        return resultados

    def exportar(self, datos: list, formato: str, ruta: str):
        df = pd.DataFrame([{c: r.get(c, "") or "" for c in COLS_SALIDA} for r in datos])
        fmt = formato.lower().lstrip(".")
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
            raise ValueError(f"Formato no soportado: {formato}")

    def close(self):
        if self._driver:
            try:
                self._driver.quit()
            except Exception:
                pass
            self._driver = None


def _leer_rucs_de_archivo(ruta: str) -> list:
    if ruta.lower().endswith((".xlsx", ".xls")):
        df = pd.read_excel(ruta, header=0, dtype=str)
    else:
        df = pd.read_csv(ruta, header=0, dtype=str)
    col = df.iloc[:, 0].fillna("").astype(str).str.strip()
    return [v for v in col if v]


def _leer_rucs_de_texto(texto: str) -> list:
    return [t.strip() for t in re.split(r"[,\s\n]+", texto) if t.strip()]


def main():
    parser = argparse.ArgumentParser(
        description="Buscador de empresas por RUC en universidadperu.com"
    )
    parser.add_argument("rucs", nargs="*", help="RUC(s) directamente como argumentos")
    parser.add_argument("-f", "--archivo", metavar="ARCHIVO",
                        help="Archivo CSV/Excel con columna A de RUCs")
    parser.add_argument("-o", "--salida", metavar="SALIDA",
                        help="Archivo de salida (ej: resultados.xlsx)")
    parser.add_argument("--formato",
                        choices=["xlsx", "csv", "txt", "parquet", "html"],
                        default="csv")
    parser.add_argument("--delay", type=float, default=DELAY_QUERY, metavar="SEG",
                        help=f"Pausa entre consultas (default: {DELAY_QUERY})")
    parser.add_argument("--no-headless", action="store_true",
                        help="Mostrar ventana del navegador")
    parser.add_argument("--json", action="store_true", dest="salida_json",
                        help="Imprimir resultados en JSON (stdout)")

    args = parser.parse_args()

    headless = not args.no_headless
    delay = max(0.10, min(0.30, args.delay))
    buscador = RUCBuscador(delay=delay, headless=headless)

    rucs_input = list(args.rucs) if args.rucs else []

    if args.archivo:
        rucs_input.extend(_leer_rucs_de_archivo(args.archivo))

    if not rucs_input:
        print("Ingrese RUC(s) separados por coma o Enter. ENTER vacio para terminar:",
              file=sys.stderr)
        while True:
            try:
                linea = input().strip()
            except EOFError:
                break
            if not linea:
                break
            rucs_input.extend(_leer_rucs_de_texto(linea))

    if not rucs_input:
        print("No se proporcionaron RUC.", file=sys.stderr)
        buscador.close()
        sys.exit(1)

    try:
        if len(rucs_input) == 1:
            resultados = [buscador.consultar_ruc(rucs_input[0])]
        else:
            resultados = buscador.consultar_masiva(
                rucs_input, verbose=not args.salida_json
            )
    finally:
        buscador.close()

    if args.salida_json:
        print(json.dumps(resultados, ensure_ascii=False, indent=2))
    elif args.salida:
        tmp = RUCBuscador.__new__(RUCBuscador)
        RUCBuscador.exportar(tmp, resultados, args.formato, args.salida)
        print(f"Exportado: {args.salida}", file=sys.stderr)
    else:
        writer = csv.DictWriter(sys.stdout, fieldnames=COLS_SALIDA, extrasaction="ignore")
        writer.writeheader()
        for r in resultados:
            writer.writerow({k: r.get(k, "") or "" for k in COLS_SALIDA})


if __name__ == "__main__":
    main()
