"""
buscar_ruc.py
-------------
Scraper para universidadperu.com/empresas/busqueda/
Recibe RUCs y retorna datos de la empresa si existe.

Retorna por RUC:
  - None                → no encontrado / empresa inactiva
  - dict con campos     → empresa encontrada

Requisitos:
  pip install selenium webdriver-manager beautifulsoup4

Uso rápido:
    from buscar_ruc import buscar_ruc, buscar_ruc_masivo

    # Una consulta
    print(buscar_ruc("20554545743"))

    # Muchas consultas en paralelo
    resultados = buscar_ruc_masivo(["20554545743", "20100070970", "99999999999"])
    for ruc, datos in resultados.items():
        print(ruc, datos)
"""

from __future__ import annotations

import time
import threading
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor, as_completed
from queue import Queue
from typing import Optional

from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, WebDriverException
from bs4 import BeautifulSoup
from webdriver_manager.chrome import ChromeDriverManager


# ---------------------------------------------------------------------------
# Configuración
# ---------------------------------------------------------------------------

URL_BUSQUEDA  = "https://www.universidadperu.com/empresas/busqueda/"
XPATH_INPUT   = '//*[@id="buscaempresa1"]'
TIMEOUT_LOAD  = 15   # segundos carga inicial
TIMEOUT_NAV   = 12   # segundos para que la página de resultado cargue
DELAY_REQ     = 1.2  # pausa entre consultas (mismo driver)


# ---------------------------------------------------------------------------
# Campos que se extraen del perfil de empresa
# ---------------------------------------------------------------------------

CAMPOS = {
    "RUC":                    "RUC",
    "Razón Social":           "razon_social",
    "Nombre Comercial":       "nombre_comercial",
    "Tipo Empresa":           "tipo_empresa",
    "Condición":              "condicion",
    "Fecha Inicio Actividades": "fecha_inicio",
    "Dirección Legal":        "direccion",
    "Urbanizacion":           "urbanizacion",
    "Distrito / Ciudad":      "distrito",
    "Departamento":           "departamento",
    "Estado Domicilio":       "estado_domicilio",
}


# ---------------------------------------------------------------------------
# Construcción del driver
# ---------------------------------------------------------------------------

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
    # User-agent real para evitar bloqueos básicos
    opts.add_argument(
        "user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    )
    opts.add_experimental_option("excludeSwitches", ["enable-automation"])
    opts.add_experimental_option("useAutomationExtension", False)

    service = Service(ChromeDriverManager().install())
    driver = webdriver.Chrome(service=service, options=opts)
    driver.execute_cdp_cmd(
        "Page.addScriptToEvaluateOnNewDocument",
        {"source": "Object.defineProperty(navigator,'webdriver',{get:()=>undefined})"},
    )
    # Cerrar popups/alertas automáticamente si aparecen
    driver.execute_cdp_cmd("Page.setBypassCSP", {"enabled": True})
    return driver


# ---------------------------------------------------------------------------
# Parser del HTML del perfil de empresa
# ---------------------------------------------------------------------------

def _parsear_perfil(html: str, ruc_buscado: str) -> Optional[dict]:
    """
    Extrae los datos del perfil de empresa desde el HTML de la página.
    Retorna None si no encontró empresa activa.
    """
    soup = BeautifulSoup(html, "html.parser")

    # Detectar página de "no encontrado"
    h1 = soup.find("h1")
    if h1 and "No hay ninguna empresa" in h1.text:
        return None

    resultado = {"ruc_buscado": ruc_buscado}

    # Extraer pares dt/dd del perfil
    for dt in soup.select("#infoempresa dl dt"):
        label = dt.get_text(strip=True)
        dd = dt.find_next_sibling("dd")
        if not dd:
            continue
        valor = dd.get_text(" ", strip=True)
        campo_norm = CAMPOS.get(label)
        if campo_norm:
            resultado[campo_norm] = valor

    # Extraer descripción "Acerca de"
    acerca_tag = soup.find("p", string=lambda t: t and "Acerca de" in t)
    if acerca_tag:
        desc = acerca_tag.find_next_sibling("p")
        if desc:
            resultado["descripcion"] = desc.get_text(strip=True)

    # URL canónica de la empresa
    canonical = soup.find("link", rel="canonical")
    if canonical:
        resultado["url"] = canonical.get("href", "")

    return resultado if len(resultado) > 1 else None


# ---------------------------------------------------------------------------
# Lógica de búsqueda con un driver
# ---------------------------------------------------------------------------

def _buscar_con_driver(
    driver: webdriver.Chrome,
    ruc: str,
) -> Optional[dict]:
    """
    Ejecuta la búsqueda de un RUC usando el driver dado.
    Reutiliza el driver si ya está en la página de búsqueda.
    """
    ruc = ruc.strip()
    wait = WebDriverWait(driver, TIMEOUT_LOAD)

    # Navegar a la página de búsqueda si no estamos ahí
    if URL_BUSQUEDA not in driver.current_url:
        driver.get(URL_BUSQUEDA)

    # Esperar el input
    try:
        input_el = wait.until(EC.presence_of_element_located((By.XPATH, XPATH_INPUT)))
    except TimeoutException:
        return None

    # Limpiar e ingresar RUC
    input_el.clear()
    input_el.send_keys(ruc)
    input_el.send_keys(Keys.RETURN)

    # Esperar navegación: puede ir al perfil directamente o mostrar resultado/error
    try:
        wait_nav = WebDriverWait(driver, TIMEOUT_NAV)
        # Esperamos que la URL cambie O que aparezca contenido relevante
        wait_nav.until(
            lambda d: d.current_url != URL_BUSQUEDA
            or d.find_elements(By.CSS_SELECTOR, "#infoempresa")
            or d.find_elements(By.XPATH, "//h1[contains(text(),'No hay')]")
        )
    except TimeoutException:
        return None

    html = driver.page_source
    resultado = _parsear_perfil(html, ruc)

    # Volver a la página de búsqueda para la próxima consulta
    driver.get(URL_BUSQUEDA)

    return resultado


# ---------------------------------------------------------------------------
# API pública: consulta simple
# ---------------------------------------------------------------------------

def buscar_ruc(ruc: str, headless: bool = True) -> Optional[dict]:
    """
    Busca un RUC en universidadperu.com.

    Retorna:
      None  → no encontrado o empresa inactiva
      dict  → datos de la empresa
    """
    driver = _build_driver(headless)
    try:
        return _buscar_con_driver(driver, ruc)
    finally:
        driver.quit()


# ---------------------------------------------------------------------------
# Pool de drivers para scraping en masa
# ---------------------------------------------------------------------------

class DriverPool:
    """
    Pool thread-safe de instancias Chrome para consultas concurrentes.

    Ejemplo:
        with DriverPool(size=3) as pool:
            resultado = pool.buscar_ruc("20554545743")
    """

    def __init__(self, size: int = 3, headless: bool = True):
        self._headless = headless
        self._size = size
        self._pool: Queue[webdriver.Chrome] = Queue()
        self._lock = threading.Lock()
        self._all_drivers: list[webdriver.Chrome] = []

        for _ in range(size):
            d = _build_driver(headless)
            self._pool.put(d)
            self._all_drivers.append(d)

    @contextmanager
    def _acquire(self):
        driver = self._pool.get(timeout=120)
        try:
            yield driver
        except WebDriverException:
            # Driver muerto → reemplazar
            with self._lock:
                if driver in self._all_drivers:
                    self._all_drivers.remove(driver)
                try:
                    driver.quit()
                except Exception:
                    pass
                driver = _build_driver(self._headless)
                self._all_drivers.append(driver)
            yield driver
        finally:
            self._pool.put(driver)

    def buscar_ruc(self, ruc: str) -> Optional[dict]:
        """Consulta thread-safe de un RUC usando el pool."""
        with self._acquire() as driver:
            time.sleep(DELAY_REQ)
            return _buscar_con_driver(driver, ruc)

    def close(self):
        for d in self._all_drivers:
            try:
                d.quit()
            except Exception:
                pass

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


# ---------------------------------------------------------------------------
# API pública: consulta masiva
# ---------------------------------------------------------------------------

def buscar_ruc_masivo(
    rucs: list[str],
    workers: int = 3,
    headless: bool = True,
    verbose: bool = True,
) -> dict[str, Optional[dict]]:
    """
    Busca una lista de RUCs en paralelo.

    Parámetros
    ----------
    rucs     : lista de RUCs a consultar
    workers  : número de drivers paralelos (no exceder 4-5 para evitar bloqueos)
    headless : True para modo sin ventana
    verbose  : imprime progreso en tiempo real

    Retorna
    -------
    dict { ruc: datos_empresa_o_None }
    """
    rucs = list(dict.fromkeys(r.strip() for r in rucs if r.strip()))  # deduplicar
    resultados: dict[str, Optional[dict]] = {}
    total = len(rucs)

    with DriverPool(size=workers, headless=headless) as pool:
        with ThreadPoolExecutor(max_workers=workers) as executor:
            futuros = {executor.submit(pool.buscar_ruc, ruc): ruc for ruc in rucs}

            for i, futuro in enumerate(as_completed(futuros), 1):
                ruc = futuros[futuro]
                try:
                    datos = futuro.result()
                except Exception as e:
                    datos = None
                    if verbose:
                        print(f"[{i}/{total}] ERROR {ruc}: {e}")

                resultados[ruc] = datos

                if verbose:
                    estado = datos.get("razon_social", "✓ encontrado") if datos else "✗ no encontrado"
                    print(f"[{i}/{total}] {ruc} → {estado}")

    return resultados


# ---------------------------------------------------------------------------
# Ejemplo de uso
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import json

    # --- Consulta simple ---
    print("=== Consulta simple ===")
    datos = buscar_ruc("20554545743")
    print(json.dumps(datos, ensure_ascii=False, indent=2))

    # --- Consulta masiva ---
    print("\n=== Consulta masiva ===")
    lista_rucs = [
        "20554545743",   # Corporación Primax (existe)
        "20100070970",   # otro RUC real
        "99999999999",   # RUC inventado
    ]
    resultados = buscar_ruc_masivo(lista_rucs, workers=2)

    print("\n=== Resumen ===")
    for ruc, d in resultados.items():
        if d:
            print(f"  {ruc} → {d.get('razon_social','?')} ({d.get('condicion','?')})")
        else:
            print(f"  {ruc} → No encontrado")