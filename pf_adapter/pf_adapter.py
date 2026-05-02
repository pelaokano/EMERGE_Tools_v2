"""
pf_adapter.py
=============
Capa de adaptacion sobre pf_solver para uso en Hosting Capacity y Optimal Storage Placement.

Expone:
    GridModel    : modelo de red mutable con soporte AC / DC
    PFResult     : contenedor de resultados compatible con las herramientas
    _BusProxy    : proxy de bus         (.name, .numero)
    _BranchProxy : proxy de rama        (.name)
    _GenProxy    : proxy de generador   (.name, .P, .Pf)
    _LoadProxy   : proxy de carga       (.name, .P, .Q)

Uso tipico:
    model = GridModel('caso.raw', type_pf='AC')
    buses = model.get_buses()

    gen = model.add_generator(buses[5], P_MW=0.0)
    for p in range(0, 100, 10):
        gen.P = p
        result = model.run()
        df_b = result.get_branch_df()   # cols: loading, Ploss, ...
        df_u = result.get_bus_df()      # cols: Vm, theta_deg, ...
    model.delete_generator(gen)
"""

import contextlib
import io
import logging
import pathlib
import sys
import uuid

import numpy as np
import pandas as pd

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Resolver path a pf_solver
# ---------------------------------------------------------------------------
_HERE      = pathlib.Path(__file__).parent.resolve()
_PF_SOLVER = (_HERE.parent / 'pf_runner' / 'pf_solver').resolve()

if not _PF_SOLVER.exists():
    raise ImportError(f'pf_solver no encontrado en {_PF_SOLVER}')
if str(_PF_SOLVER) not in sys.path:
    sys.path.insert(0, str(_PF_SOLVER))

from raw_parser_v5    import RawParserV5            # noqa: E402
from island_filter_v2 import FiltroIslaPrincipalV2  # noqa: E402
from datos_v5         import dataframes_to_arrays   # noqa: E402
from dc_power_flow_v5 import DCPowerFlowV5          # noqa: E402
from ac_power_flow_v5 import ACPowerFlowV5          # noqa: E402


# ---------------------------------------------------------------------------
# Proxies
# ---------------------------------------------------------------------------

class _BusProxy:
    __slots__ = ('_model', '_idx')

    def __init__(self, model, idx):
        self._model = model
        self._idx   = idx

    @property
    def name(self):
        return str(self._model._datos['buses'].at[self._idx, 'nombre'])

    @property
    def numero(self):
        return int(self._model._datos['buses'].at[self._idx, 'numero'])

    def __repr__(self):
        return f'Bus({self.name})'


class _BranchProxy:
    __slots__ = ('_name',)

    def __init__(self, name):
        self._name = name

    @property
    def name(self):
        return self._name

    def __repr__(self):
        return f'Branch({self._name})'


class _GenProxy:
    __slots__ = ('_model', '_idx')

    def __init__(self, model, idx):
        self._model = model
        self._idx   = idx

    @property
    def name(self):
        df = self._model._datos['generadores']
        return f"{df.at[self._idx, 'bus_numero']}_{df.at[self._idx, 'id']}"

    @property
    def P(self):
        return float(self._model._datos['generadores'].at[self._idx, 'P_MW'])

    @P.setter
    def P(self, value):
        base = self._model._base_mva
        df   = self._model._datos['generadores']
        df.at[self._idx, 'P_MW'] = float(value)
        df.at[self._idx, 'P_pu'] = float(value) / base

    @property
    def Pf(self):
        return 0.98

    def __repr__(self):
        return f'Gen({self.name}, P={self.P:.1f}MW)'


class _LoadProxy:
    __slots__ = ('_model', '_idx')

    def __init__(self, model, idx):
        self._model = model
        self._idx   = idx

    @property
    def name(self):
        df = self._model._datos['cargas']
        return f"{df.at[self._idx, 'bus_numero']}_{df.at[self._idx, 'id']}"

    @property
    def P(self):
        return float(self._model._datos['cargas'].at[self._idx, 'PL_MW'])

    @P.setter
    def P(self, value):
        base = self._model._base_mva
        df   = self._model._datos['cargas']
        df.at[self._idx, 'PL_MW'] = float(value)
        df.at[self._idx, 'PL_pu'] = float(value) / base

    @property
    def Q(self):
        return float(self._model._datos['cargas'].at[self._idx, 'QL_MVAR'])

    def __repr__(self):
        return f'Load({self.name}, P={self.P:.1f}MW)'


# ---------------------------------------------------------------------------
# PFResult
# ---------------------------------------------------------------------------

class PFResult:
    def __init__(self, converged, df_branch, df_bus):
        self.converged  = bool(converged)
        self._df_branch = df_branch
        self._df_bus    = df_bus

    def get_branch_df(self):
        return self._df_branch.copy()

    def get_bus_df(self):
        return self._df_bus.copy()

    def __repr__(self):
        status = 'CONV' if self.converged else 'NO-CONV'
        return (f'PFResult({status}, '
                f'branches={len(self._df_branch)}, '
                f'buses={len(self._df_bus)})')


# ---------------------------------------------------------------------------
# GridModel
# ---------------------------------------------------------------------------

class GridModel:
    def __init__(self, raw_path, type_pf='AC'):
        self.raw_path  = str(raw_path)
        self.type_pf   = type_pf.upper()
        self._base_mva = 100.0
        self._datos    = {}
        self._branch_names = []
        self._virtual_set  = set()

        self._load()

    # ------------------------------------------------------------------
    # Carga del modelo
    # ------------------------------------------------------------------

    def _load(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            parser = RawParserV5()
            parser.leer_archivo(self.raw_path)
            raw = parser.obtener_dataframes()

        self._base_mva = float(raw.get('base_MVA', 100.0))

        buf2 = io.StringIO()
        with contextlib.redirect_stdout(buf2):
            filtro = FiltroIslaPrincipalV2(raw)
            datos  = filtro.obtener_datos(corregir_slack=True)

        for k, v in datos.items():
            if isinstance(v, pd.DataFrame):
                self._datos[k] = v.reset_index(drop=True).copy()
            else:
                self._datos[k] = v

        self._branch_names = self._build_branch_names()

        result = self.run()
        if not result.converged:
            raise ValueError(
                f'El flujo de potencia base no converge en {self.raw_path}.'
            )

    def _build_branch_names(self):
        dc = DCPowerFlowV5(self._datos)
        dc.resolver()
        r = dc.obtener_resultados_flujos()
        ckt_col = r['circuito'] if 'circuito' in r.columns \
                  else pd.Series(['1'] * len(r), index=r.index)
        return [
            f"{fb}_{tb}_{ck}"
            for fb, tb, ck in zip(r['from_bus'], r['to_bus'], ckt_col)
        ]

    # ------------------------------------------------------------------
    # Getters de elementos de red
    # ------------------------------------------------------------------

    def get_buses(self):
        return [_BusProxy(self, i) for i in self._datos['buses'].index]

    def get_branches(self):
        return [_BranchProxy(n) for n in self._branch_names]

    def get_generators(self):
        return [
            _GenProxy(self, i)
            for i in self._datos['generadores'].index
            if i not in self._virtual_set
        ]

    def get_loads(self):
        return [_LoadProxy(self, i) for i in self._datos['cargas'].index]

    # ------------------------------------------------------------------
    # Inyeccion de elementos virtuales
    # ------------------------------------------------------------------

    def _resolve_bus_num(self, bus):
        if isinstance(bus, _BusProxy):
            return bus.numero
        df   = self._datos['buses']
        mask = df['nombre'] == str(bus)
        if not mask.any():
            raise ValueError(f"Bus '{bus}' no encontrado en el modelo.")
        return int(df.loc[mask, 'numero'].iloc[0])

    def _next_idx(self, table):
        df = self._datos[table]
        return int(df.index.max()) + 1 if len(df) > 0 else 0

    def add_generator(self, bus, P_MW=0.0):
        bus_num = self._resolve_bus_num(bus)
        p       = float(P_MW)
        q_lim   = max(abs(p) * 1.5, 50.0)

        new_row = {
            'bus_numero':  bus_num,
            'id':          f'_v{uuid.uuid4().hex[:6]}',
            'P_MW':        p,
            'Q_MVAR':      0.0,
            'Q_max_MVAR':  q_lim,
            'Q_min_MVAR':  -q_lim,
            'V_set_pu':    0.0,
            'IREG':        0,
            'MVA_base':    self._base_mva,
            'ZR':  0.0, 'ZX': 0.0, 'RT': 0.0, 'XT': 0.0, 'GTAP': 0.0,
            'status':      1,
            'RMPCT':       0.0,
            'P_max_MW':    9999.0,
            'P_min_MW':    -9999.0,
            'O1':          1,
            'P_pu':        p / self._base_mva,
            'Q_pu':        0.0,
        }
        idx = self._next_idx('generadores')
        self._datos['generadores'].loc[idx] = new_row
        self._virtual_set.add(idx)
        return _GenProxy(self, idx)

    def delete_generator(self, proxy):
        idx = proxy._idx
        self._datos['generadores'].drop(index=idx, inplace=True)
        self._virtual_set.discard(idx)

    def add_battery(self, bus, P_MW=0.0):
        return self.add_generator(bus, P_MW=P_MW)

    def delete_battery(self, proxy):
        self.delete_generator(proxy)

    # ------------------------------------------------------------------
    # Ejecucion del flujo de potencia
    # ------------------------------------------------------------------

    def run(self):
        if self.type_pf == 'DC':
            return self._run_dc()
        return self._run_ac()

    def _run_dc(self):
        dc   = DCPowerFlowV5(self._datos)
        conv = dc.resolver()
        df_r = dc.obtener_resultados_flujos()
        df_b = dc.obtener_resultados_buses()
        if df_r is not None and 'P_loss_MW' not in df_r.columns:
            df_r['P_loss_MW'] = 0.0
        return PFResult(
            converged = conv,
            df_branch = self._norm_branch(df_r),
            df_bus    = self._norm_bus(df_b),
        )

    def _run_ac(self):
        arr  = dataframes_to_arrays(self._datos)
        ac   = ACPowerFlowV5(arr)
        conv = ac.resolver(tol=1e-6, max_iter=50, strategy='NR_WARM')
        df_r = ac.obtener_resultados_flujos()
        df_b = ac.obtener_resultados_buses()
        return PFResult(
            converged = conv,
            df_branch = self._norm_branch(df_r),
            df_bus    = self._norm_bus(df_b),
        )

    # ------------------------------------------------------------------
    # Normalizacion de salida
    # ------------------------------------------------------------------

    def _norm_branch(self, df_raw):
        if df_raw is None or df_raw.empty:
            return pd.DataFrame()
        df = df_raw.copy()
        df.insert(0, 'name_branch', self._branch_names)
        df = df.rename(columns={
            'loading_pct': 'loading',
            'P_loss_MW':   'Ploss',
        })
        if 'Ploss' not in df.columns:
            df['Ploss'] = 0.0
        return df.set_index('name_branch')

    def _norm_bus(self, df_raw):
        if df_raw is None or df_raw.empty:
            return pd.DataFrame()
        df = df_raw.copy()
        df = df.rename(columns={'V_pu': 'Vm'})
        if 'nombre' in df.columns:
            df = df.set_index('nombre')
        return df

    # ------------------------------------------------------------------
    # Utilidades
    # ------------------------------------------------------------------

    def patch_default_ratings(self, rating_map=None):
        """
        Asigna ratings termicos tipicos a las ramas con rate_MVA=0.

        rating_map: {V_base_kV: rate_MVA}. Si None usa mapa ENTSO-E/IEC tipico:
          66->150, 110->200, 132->250, 150->300, 220->500, 225->500,
          380->900, 400->1000, 735->2000

        Modifica self._datos en el lugar.
        Retorna el numero de ramas parcheadas.
        """
        if rating_map is None:
            rating_map = {
                66:  150.0,
                110: 200.0,
                132: 250.0,
                150: 300.0,
                220: 500.0,
                225: 500.0,
                380: 900.0,
                400: 1000.0,
                735: 2000.0,
            }

        buses  = self._datos.get('buses', pd.DataFrame())
        bus_kv = dict(zip(buses['numero'], buses['V_base_kV'])) if not buses.empty else {}

        def _nearest_rating(kv):
            if not rating_map or kv == 0.0:
                return 100.0
            keys = list(rating_map.keys())
            return rating_map[min(keys, key=lambda k: abs(k - kv))]

        n_patched = 0

        # lineas
        df_l = self._datos.get('lineas', pd.DataFrame())
        if not df_l.empty and 'rate_A_MVA' in df_l.columns:
            from_col = 'from_bus_numero' if 'from_bus_numero' in df_l.columns else 'from_bus'
            mask = df_l['rate_A_MVA'] == 0.0
            for idx in df_l[mask].index:
                kv  = bus_kv.get(int(df_l.at[idx, from_col]), 0.0)
                mva = _nearest_rating(kv)
                df_l.at[idx, 'rate_A_MVA'] = mva
                df_l.at[idx, 'rate_B_MVA'] = mva
                df_l.at[idx, 'rate_C_MVA'] = mva
                n_patched += 1

        # transformadores
        df_t = self._datos.get('transformadores', pd.DataFrame())
        if not df_t.empty:
            for rate_col in ('rate_limit_MVA', 'RATA1_MVA', 'RATCOA_MVA'):
                if rate_col in df_t.columns:
                    from_col = next(
                        (c for c in ('from_bus_index', 'from_bus_numero', 'from_bus')
                         if c in df_t.columns), None
                    )
                    mask = df_t[rate_col] == 0.0
                    for idx in df_t[mask].index:
                        kv  = bus_kv.get(int(df_t.at[idx, from_col]), 0.0) if from_col else 0.0
                        mva = _nearest_rating(kv)
                        df_t.at[idx, rate_col] = mva
                        n_patched += 1
                    break

        if n_patched:
            log.warning(
                'patch_default_ratings: %d ramas con rate=0 parcheadas '
                'con valores tipicos por tension.', n_patched
            )
        return n_patched

    def __repr__(self):
        nb = len(self._datos.get('buses', []))
        nl = len(self._branch_names)
        return f'GridModel({pathlib.Path(self.raw_path).name}, {self.type_pf}, {nb}b/{nl}r)'
