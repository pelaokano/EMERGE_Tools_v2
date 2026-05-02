"""
pf_solver  -  Paquete de flujo de potencia AC/DC
=================================================
Interfaz publica limpia sobre RawParserV5, FiltroIslaPrincipalV2,
dataframes_to_arrays, ACPowerFlowV5 y DCPowerFlowV5.

Uso rapido
----------
    from pf_solver import run_powerflow

    res = run_powerflow(
        raw_path   = "ruta/al/caso.raw",
        mode       = "ac",          # "ac" o "dc"
        tol        = 1e-6,
        max_iter   = 50,
        strategy   = "NR_WARM",     # solo AC: "NR_WARM" o "NR_FLAT"
        verbose    = True,
    )
    if res.convergido:
        print(res.df_buses.head())
        print(res.df_ramas.head())

Objeto devuelto
---------------
PowerFlowResult
    .convergido  bool
    .iteraciones int
    .mismatch    float
    .base_mva    float
    .df_buses    DataFrame  (resultados de buses)
    .df_ramas    DataFrame  (resultados de ramas)
    .slack_bus   int        (numero de bus slack)
    .t_parse_s   float      (tiempo de parseo en segundos)
    .t_solver_s  float      (tiempo de solver en segundos)
    .estadisticas dict      (estadisticas de la isla principal)
"""

from __future__ import annotations
import sys
import pathlib
import time
import warnings
from dataclasses import dataclass, field
from typing import Optional

import pandas as pd

# ---- asegurar que este directorio esta en sys.path -------------------------
_PKG_DIR = pathlib.Path(__file__).parent
if str(_PKG_DIR) not in sys.path:
    sys.path.insert(0, str(_PKG_DIR))

# ---- imports internos -------------------------------------------------------
from raw_parser_v5    import RawParserV5
from island_filter_v2 import FiltroIslaPrincipalV2
from datos_v5         import dataframes_to_arrays

try:
    from ac_power_flow_v5 import ACPowerFlowV5
    _AC_SOURCE = "pyd"
except ImportError:
    from ac_power_flow_v5 import ACPowerFlowV5
    _AC_SOURCE = "py"

from dc_power_flow_v5 import DCPowerFlowV5


# ---------------------------------------------------------------------------
# Resultado
# ---------------------------------------------------------------------------

@dataclass
class PowerFlowResult:
    """Contenedor de resultados de un flujo de potencia."""
    mode:         str            = "ac"
    convergido:   bool           = False
    iteraciones:  int            = 0
    mismatch:     float          = float("inf")
    base_mva:     float          = 100.0
    slack_bus:    Optional[int]  = None
    df_buses:     pd.DataFrame   = field(default_factory=pd.DataFrame)
    df_ramas:     pd.DataFrame   = field(default_factory=pd.DataFrame)
    t_parse_s:    float          = 0.0
    t_filter_s:   float          = 0.0
    t_solver_s:   float          = 0.0
    estadisticas: dict           = field(default_factory=dict)
    mensaje:      str            = ""

    @property
    def t_total_s(self) -> float:
        return self.t_parse_s + self.t_filter_s + self.t_solver_s

    def resumen(self) -> str:
        lines = [
            f"Modo          : {self.mode.upper()}",
            f"Convergido    : {self.convergido}",
            f"Iteraciones   : {self.iteraciones}",
            f"Mismatch      : {self.mismatch:.3e}",
            f"Base MVA      : {self.base_mva:.1f}",
            f"Bus slack     : {self.slack_bus}",
            f"Buses         : {len(self.df_buses)}",
            f"Ramas         : {len(self.df_ramas)}",
            f"t parse       : {self.t_parse_s*1000:.1f} ms",
            f"t filtro isla : {self.t_filter_s*1000:.1f} ms",
            f"t solver      : {self.t_solver_s*1000:.1f} ms",
            f"t total       : {self.t_total_s*1000:.1f} ms",
        ]
        if self.convergido and not self.df_ramas.empty:
            if "P_loss_MW" in self.df_ramas.columns:
                lines.append(
                    f"Perdidas P    : {self.df_ramas['P_loss_MW'].sum():.2f} MW"
                )
        if self.mensaje:
            lines.append(f"Mensaje       : {self.mensaje}")
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# Funcion principal
# ---------------------------------------------------------------------------

def run_powerflow(
    raw_path:        str | pathlib.Path,
    mode:            str   = "ac",
    tol:             float = 1e-6,
    max_iter:        int   = 50,
    strategy:        str   = "NR_WARM",
    corregir_slack:  bool  = True,
    verbose:         bool  = False,
) -> PowerFlowResult:
    """
    Ejecuta flujo de potencia AC o DC sobre un archivo .raw PSS/E.

    Parametros
    ----------
    raw_path       : ruta al archivo .raw (v33 o v35)
    mode           : "ac" (Newton-Raphson polar) o "dc" (linealizado)
    tol            : tolerancia de convergencia AC (||mismatch|| en pu)
    max_iter       : maximo de iteraciones NR (solo AC)
    strategy       : punto de arranque AC: "NR_WARM" (DC warm-start)
                     o "NR_FLAT" (arranque plano V=1, theta=0)
    corregir_slack : si True y no hay bus slack, asigna uno automaticamente
    verbose        : imprimir progreso por consola

    Retorna
    -------
    PowerFlowResult
    """
    raw_path = pathlib.Path(raw_path)
    if not raw_path.exists():
        raise FileNotFoundError(f"Archivo no encontrado: {raw_path}")

    result = PowerFlowResult(mode=mode.lower())

    # ------------------------------------------------------------------
    # 1. Parsear RAW
    # ------------------------------------------------------------------
    t0 = time.perf_counter()
    if verbose:
        print(f"[1/3] Parseando {raw_path.name} ...")

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        _stdout_backup = sys.stdout
        if not verbose:
            import io
            sys.stdout = io.StringIO()
        try:
            parser = RawParserV5()
            parser.leer_archivo(str(raw_path))
            raw_data = parser.obtener_dataframes()
        finally:
            if not verbose:
                sys.stdout = _stdout_backup

    result.base_mva  = float(raw_data.get("base_MVA", 100.0))
    result.t_parse_s = time.perf_counter() - t0

    if verbose:
        print(f"      base_mva={result.base_mva}  "
              f"buses={len(raw_data['buses'])}  "
              f"lineas={len(raw_data['lineas'])}  "
              f"trafos={len(raw_data['transformadores'])}")

    # ------------------------------------------------------------------
    # 2. Filtrar isla principal
    # ------------------------------------------------------------------
    t1 = time.perf_counter()
    if verbose:
        print("[2/3] Filtrando isla principal ...")

    filtro = FiltroIslaPrincipalV2(raw_data)
    datos  = filtro.obtener_datos(corregir_slack=corregir_slack)
    stats  = filtro.obtener_estadisticas()
    result.estadisticas = stats
    result.t_filter_s   = time.perf_counter() - t1

    if verbose:
        print(f"      isla={stats.get('isla_principal_size')} buses  "
              f"islas={stats.get('num_islas')}  "
              f"slack_corregido={stats.get('slack_corregido')}")

    # ------------------------------------------------------------------
    # 3. Resolver
    # ------------------------------------------------------------------
    t2 = time.perf_counter()
    if verbose:
        print(f"[3/3] Resolviendo flujo de potencia ({mode.upper()}) ...")

    if mode.lower() == "dc":
        result = _resolver_dc(datos, result, verbose)
    else:
        result = _resolver_ac(datos, result, tol, max_iter, strategy, verbose)

    result.t_solver_s = time.perf_counter() - t2

    if verbose:
        print()
        print(result.resumen())

    return result


# ---------------------------------------------------------------------------
# Resolvers internos
# ---------------------------------------------------------------------------

def _resolver_ac(
    datos:    dict,
    result:   PowerFlowResult,
    tol:      float,
    max_iter: int,
    strategy: str,
    verbose:  bool,
) -> PowerFlowResult:
    arr    = dataframes_to_arrays(datos)
    solver = ACPowerFlowV5(arr)
    conv   = solver.resolver(tol=tol, max_iter=max_iter,
                              strategy=strategy, verbose=verbose)

    result.convergido  = conv
    result.iteraciones = solver.iterations
    result.mismatch    = solver.mismatch_final

    if solver.slack_idx is not None:
        result.slack_bus = int(solver.bus_num[solver.slack_idx])

    df_b = solver.obtener_resultados_buses()
    if df_b is not None:
        result.df_buses = df_b.rename(
            columns={"numero": "bus_num", "tipo": "tipo_bus"}
        )

    df_r = solver.obtener_resultados_flujos()
    if df_r is not None:
        result.df_ramas = df_r

    if not conv:
        result.mensaje = (
            f"No convergido en {max_iter} iteraciones. "
            f"Mismatch={solver.mismatch_final:.3e}"
        )
    return result


def _resolver_dc(
    datos:  dict,
    result: PowerFlowResult,
    verbose: bool,
) -> PowerFlowResult:
    solver = DCPowerFlowV5(datos)
    conv   = solver.resolver()

    result.convergido  = conv
    result.iteraciones = 1
    result.mismatch    = 0.0

    df_b = solver.obtener_resultados_buses()
    if df_b is not None:
        # Normalizar columnas para consistencia con AC
        df_b = df_b.rename(columns={"numero": "bus_num", "tipo": "tipo_bus"})
        result.df_buses  = df_b
        slacks = df_b[df_b["tipo_bus"] == 3]
        if not slacks.empty:
            result.slack_bus = int(slacks["bus_num"].iloc[0])

    df_r = solver.obtener_resultados_flujos()
    if df_r is not None:
        # DC no tiene Q; agregar columnas vacias para consistencia
        for col in ["Q_ij_MVAR", "Q_ji_MVAR", "Q_loss_MVAR"]:
            if col not in df_r.columns:
                df_r[col] = 0.0
        if "P_loss_MW" not in df_r.columns:
            df_r["P_loss_MW"] = 0.0
        result.df_ramas = df_r

    return result
