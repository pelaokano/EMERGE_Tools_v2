"""
dc_power_flow_v5.py  -  Flujo DC linealizado sin CasADi.

Reemplaza ca.DM / ca.Linsol por scipy.sparse + factorized().
API publica identica a dc_power_flow.py.

Cambios vs version CasADi:
  - B construida como lil_matrix (sparse desde el origen, sin matriz densa n*n)
  - factorized(B_red) reemplaza sfact+nfact de KLU
  - construir_matriz_susceptancias vectorizado con COO arrays
"""

import numpy as np
import pandas as pd
import scipy.sparse as sp
import scipy.sparse.linalg as spla


class DCPowerFlowV5:

    def __init__(self, raw_data):
        self.base_mva  = raw_data['base_MVA']
        self.frequency = raw_data['frecuencia_Hz']

        self.df_buses        = raw_data['buses'].copy()
        self.df_lines        = raw_data['lineas'].copy() if raw_data['lineas'] is not None else pd.DataFrame()
        self.df_transformers = raw_data['transformadores'].copy() if raw_data['transformadores'] is not None else pd.DataFrame()
        self.df_loads        = raw_data['cargas'].copy() if raw_data['cargas'] is not None else pd.DataFrame()
        self.df_generators   = raw_data['generadores'].copy() if raw_data['generadores'] is not None else pd.DataFrame()

        self._crear_mapeo_buses()
        self.num_buses = len(self.df_buses)

        self.B_sp        = None   # scipy.sparse.csc_matrix (n x n)
        self._solve_fn   = None   # closure de factorized(B_red)
        self._active_idx = None
        self._slack_idx  = None

        self.P_injection = None
        self.theta       = None
        self.theta_deg   = None
        self.P_flows     = None
        self.converged   = False

    def _crear_mapeo_buses(self):
        self.df_buses = self.df_buses.reset_index(drop=True)
        self.bus_num_to_idx = {n: i for i, n in enumerate(self.df_buses['numero'])}
        self.df_buses['idx']      = range(len(self.df_buses))
        self.df_buses['is_slack'] = self.df_buses['tipo'] == 3

        if not self.df_loads.empty:
            self.df_loads['bus_idx'] = self.df_loads['bus_numero'].map(self.bus_num_to_idx)
        if not self.df_generators.empty:
            self.df_generators['bus_idx'] = self.df_generators['bus_numero'].map(self.bus_num_to_idx)
        if not self.df_lines.empty:
            self.df_lines['from_idx'] = self.df_lines['from_bus_numero'].map(self.bus_num_to_idx)
            self.df_lines['to_idx']   = self.df_lines['to_bus_numero'].map(self.bus_num_to_idx)
        if not self.df_transformers.empty:
            self.df_transformers['from_idx'] = self.df_transformers['from_bus_index'].map(self.bus_num_to_idx)
            self.df_transformers['to_idx']   = self.df_transformers['to_bus_index'].map(self.bus_num_to_idx)

    # ------------------------------------------------------------------
    # Construccion de B (vectorizada, sparse desde el origen)
    # ------------------------------------------------------------------

    def construir_matriz_susceptancias(self):
        n = self.num_buses
        rows, cols, data = [], [], []

        def _add_branch(i, j, b):
            rows.extend([i, j, i, j])
            cols.extend([j, i, i, j])
            data.extend([-b, -b, b, b])

        # Lineas activas con X != 0
        if not self.df_lines.empty:
            mask = (
                (self.df_lines['status'] == 1) &
                self.df_lines['from_idx'].notna() &
                self.df_lines['to_idx'].notna()
            )
            active = self.df_lines[mask]
            for _, line in active.iterrows():
                X = line['X_pu']
                if abs(X) > 1e-10:
                    _add_branch(int(line['from_idx']), int(line['to_idx']), 1.0 / X)

        # Transformadores activos (todos 2W, 3W ya expandidos en el parser)
        if not self.df_transformers.empty:
            mask = (
                (self.df_transformers.get('STAT', pd.Series(1, index=self.df_transformers.index)) == 1) &
                self.df_transformers['from_idx'].notna() &
                self.df_transformers['to_idx'].notna()
            )
            active = self.df_transformers[mask]
            for _, tr in active.iterrows():
                X = tr['X1_2_pu']
                if abs(X) > 1e-10:
                    _add_branch(int(tr['from_idx']), int(tr['to_idx']), 1.0 / X)

        self.B_sp = sp.csc_matrix(
            (data, (rows, cols)), shape=(n, n), dtype=np.float64
        )

    def prepare(self):
        self.construir_matriz_susceptancias()

        slack_buses = self.df_buses[self.df_buses['is_slack']]
        if slack_buses.empty:
            raise ValueError("No se encontro bus slack (tipo=3)")

        self._slack_idx  = int(slack_buses['idx'].iloc[0])
        self._active_idx = [i for i in range(self.num_buses) if i != self._slack_idx]

        # Verificar buses aislados
        diag = np.array(self.B_sp.diagonal())
        aislados = [
            i for i in self._active_idx if abs(diag[i]) < 1e-10
        ]
        if aislados:
            buses_num = [int(self.df_buses.iloc[i]['numero']) for i in aislados]
            raise ValueError(f"Buses aislados detectados: {buses_num}.")

        idx = self._active_idx
        B_red = self.B_sp[idx, :][:, idx].tocsc()
        self._solve_fn = spla.factorized(B_red)

    def invalidar_topologia(self):
        self._solve_fn   = None
        self._active_idx = None
        self._slack_idx  = None
        self.B_sp        = None
        self.converged   = False

    # ------------------------------------------------------------------
    # Inyecciones y solucion
    # ------------------------------------------------------------------

    def calcular_inyecciones_potencia(self):
        P = np.zeros(self.num_buses)
        if not self.df_generators.empty:
            for _, gen in self.df_generators.iterrows():
                if gen.get('status', 1) != 1:
                    continue
                idx = gen['bus_idx']
                if not pd.isna(idx):
                    P[int(idx)] += gen['P_pu']
        if not self.df_loads.empty:
            for _, load in self.df_loads.iterrows():
                if load.get('status', 1) != 1:
                    continue
                idx = load['bus_idx']
                if not pd.isna(idx):
                    P[int(idx)] -= load['PL_pu']
        self.P_injection = P

    def resolver(self):
        if self._solve_fn is None:
            self.prepare()

        self.calcular_inyecciones_potencia()
        idx = self._active_idx

        theta_red = self._solve_fn(self.P_injection[idx])

        self.theta = np.zeros(self.num_buses)
        self.theta[idx] = theta_red
        self.theta[self._slack_idx] = 0.0
        self.theta_deg = np.degrees(self.theta)

        self.converged = True
        self._calcular_flujos_ramas()
        return True

    # ------------------------------------------------------------------
    # Flujos por rama
    # ------------------------------------------------------------------

    def _calcular_flujos_ramas(self):
        rows = []

        if not self.df_lines.empty:
            mask = (
                (self.df_lines['status'] == 1) &
                self.df_lines['from_idx'].notna() &
                self.df_lines['to_idx'].notna()
            )
            for _, line in self.df_lines[mask].iterrows():
                i, j = int(line['from_idx']), int(line['to_idx'])
                X = line['X_pu']
                if abs(X) < 1e-10:
                    continue
                P_ij    = (self.theta[i] - self.theta[j]) / X
                rate    = line['rate_A_MVA']
                loading = abs(P_ij * self.base_mva) / rate * 100 if rate > 0 else 0.0
                rows.append({
                    'tipo':        'Linea',
                    'from_bus':    line['from_bus_numero'],
                    'to_bus':      line['to_bus_numero'],
                    'circuito':    line.get('_CKT', '1'),
                    'P_ij_MW':     P_ij * self.base_mva,
                    'P_ji_MW':    -P_ij * self.base_mva,
                    'loading_pct': loading,
                    'rate_MVA':    rate,
                    'is_3w_arm':   False,
                    'origin_3w':   '',
                })

        if not self.df_transformers.empty:
            stat_col = 'STAT' if 'STAT' in self.df_transformers.columns else None
            mask = (
                self.df_transformers['from_idx'].notna() &
                self.df_transformers['to_idx'].notna()
            )
            if stat_col:
                mask = mask & (self.df_transformers[stat_col] == 1)
            for _, tr in self.df_transformers[mask].iterrows():
                i, j = int(tr['from_idx']), int(tr['to_idx'])
                X = tr['X1_2_pu']
                if abs(X) < 1e-10:
                    continue
                P_ij    = (self.theta[i] - self.theta[j]) / X
                rate    = tr.get('rate_limit_MVA', 0) or 0.0
                rated   = rate > 0
                if not rated:
                    rate = self.base_mva
                loading = abs(P_ij * self.base_mva) / rate * 100 if rate > 0 else 0.0
                is_arm  = bool(tr.get('is_3w_arm', False))
                rows.append({
                    'tipo':          'Trafo 3D-arm' if is_arm else 'Trafo 2D',
                    'from_bus':      tr['from_bus_index'],
                    'to_bus':        tr['to_bus_index'],
                    'circuito':      tr.get('ckt_id', '1'),
                    'P_ij_MW':       P_ij * self.base_mva,
                    'P_ji_MW':      -P_ij * self.base_mva,
                    'loading_pct':   loading,
                    'rate_MVA':      tr.get('rate_limit_MVA', 0) or 0.0,
                    'rated':         rated,
                    'is_3w_arm':     is_arm,
                    'origin_3w':     tr.get('origin_3w_name', ''),
                    'origin_3w_arm': tr.get('origin_3w_arm', ''),
                })

        self.P_flows = pd.DataFrame(rows)

    # ------------------------------------------------------------------
    # Salida
    # ------------------------------------------------------------------

    def obtener_resultados_buses(self):
        if not self.converged:
            return None
        r = self.df_buses.copy()
        r['theta_rad']      = self.theta
        r['theta_deg']      = self.theta_deg
        r['V_pu']           = 1.0
        r['P_injection_pu'] = self.P_injection
        r['P_injection_MW'] = self.P_injection * self.base_mva
        return r

    def obtener_resultados_flujos(self):
        return self.P_flows if self.converged else None
