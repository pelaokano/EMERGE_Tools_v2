"""
FiltroIslaPrincipalV2 - Filtro de isla principal vectorizado.

Interfaz publica identica a FiltroIslaPrincipal. Cambios internos:
    - Grafo construido con arrays vectorizados (numpy)
    - Componentes conexas via scipy.sparse.csgraph.connected_components
    - Sin dependencia de networkx en este modulo

Matematicamente equivalente: mismas componentes conexas, misma eleccion
de isla principal (mayor numero de buses), misma correccion de slack.
"""

import numpy as np
import pandas as pd
import scipy.sparse as sp
from scipy.sparse.csgraph import connected_components


class FiltroIslaPrincipalV2:
    """Filtro topologico de isla principal, vectorizado."""

    def __init__(self, raw_data: dict):
        if not isinstance(raw_data, dict):
            raise TypeError(
                "raw_data debe ser el dict producido por RawParser.obtener_dataframes()."
            )
        buses = raw_data.get("buses")
        if buses is None or (hasattr(buses, "empty") and buses.empty):
            raise ValueError("raw_data no contiene buses validos.")

        self.data          = raw_data
        self.data_filtrada = None
        self.estadisticas  = {}

    @staticmethod
    def _df(raw_data, key):
        df = raw_data.get(key)
        return df if (df is not None and not df.empty) else pd.DataFrame()

    def _edge_arrays(self, num_to_idx):
        """Return (from_idx, to_idx) arrays of active edges in internal indexing."""
        from_parts, to_parts = [], []

        df_l = self._df(self.data, "lineas")
        if not df_l.empty:
            mask = (df_l["status"].to_numpy() == 1) & (np.abs(df_l["X_pu"].to_numpy()) > 1e-10)
            f = df_l.loc[mask, "from_bus_numero"].to_numpy(dtype=np.int64)
            t = df_l.loc[mask, "to_bus_numero"].to_numpy(dtype=np.int64)
            for a, b in zip(f, t):
                ia, ib = num_to_idx.get(int(a), -1), num_to_idx.get(int(b), -1)
                if ia >= 0 and ib >= 0:
                    from_parts.append(ia); to_parts.append(ib)

        df_t = self._df(self.data, "transformadores")
        if not df_t.empty:
            mask = (df_t["STAT"].to_numpy() == 1) & (np.abs(df_t["X1_2_pu"].to_numpy()) > 1e-10)
            f = df_t.loc[mask, "from_bus_index"].to_numpy(dtype=np.int64)
            t = df_t.loc[mask, "to_bus_index"].to_numpy(dtype=np.int64)
            for a, b in zip(f, t):
                ia, ib = num_to_idx.get(int(a), -1), num_to_idx.get(int(b), -1)
                if ia >= 0 and ib >= 0:
                    from_parts.append(ia); to_parts.append(ib)

        if not from_parts:
            return np.array([], dtype=np.int64), np.array([], dtype=np.int64)
        return (
            np.asarray(from_parts, dtype=np.int64),
            np.asarray(to_parts, dtype=np.int64),
        )

    def encontrar_isla_principal(self):
        """Return sorted list of bus numbers in the largest island."""
        df_buses = self._df(self.data, "buses")
        bus_numbers = df_buses["numero"].astype(int).to_numpy()
        n = len(bus_numbers)
        num_to_idx = {int(b): i for i, b in enumerate(bus_numbers)}

        f_idx, t_idx = self._edge_arrays(num_to_idx)
        if len(f_idx) == 0:
            isla_nums = [int(bus_numbers[0])] if n > 0 else []
            self.estadisticas = {
                "total_buses":         int(n),
                "total_conexiones":    0,
                "num_islas":           int(n),
                "buses_aislados":      int(n),
                "isla_principal_size": len(isla_nums),
                "islas_secundarias":   [[int(b)] for b in bus_numbers[1:]],
            }
            return isla_nums

        # Build symmetric adjacency
        rows = np.concatenate([f_idx, t_idx])
        cols = np.concatenate([t_idx, f_idx])
        data = np.ones(len(rows), dtype=np.int8)
        adj  = sp.csr_matrix((data, (rows, cols)), shape=(n, n))

        n_comp, labels = connected_components(adj, directed=False)
        sizes  = np.bincount(labels)
        main   = int(np.argmax(sizes))
        mask   = labels == main
        isla_nums = sorted(int(b) for b in bus_numbers[mask])

        secondary_ids = [i for i in range(n_comp) if i != main]
        secondary_ids.sort(key=lambda c: -int(sizes[c]))
        secondary = [
            sorted(int(b) for b in bus_numbers[labels == c])
            for c in secondary_ids
        ]

        degree = np.asarray(adj.sum(axis=1)).ravel()
        isolated = int((degree == 0).sum())

        self.estadisticas = {
            "total_buses":         int(n),
            "total_conexiones":    int(len(f_idx)),
            "num_islas":           int(n_comp),
            "buses_aislados":      isolated,
            "isla_principal_size": int(mask.sum()),
            "islas_secundarias":   secondary,
        }
        return isla_nums

    def _filtrar(self, buses_isla):
        s   = set(buses_isla)
        src = self.data
        datos = {}

        for key, col in [
            ("buses", "numero"),
            ("cargas", "bus_numero"),
            ("generadores", "bus_numero"),
            ("shunts", "bus_numero"),
        ]:
            df = self._df(src, key)
            datos[key] = df[df[col].isin(s)].reset_index(drop=True) if not df.empty else df

        df_l = self._df(src, "lineas")
        if not df_l.empty:
            mask = df_l["from_bus_numero"].isin(s) & df_l["to_bus_numero"].isin(s)
            datos["lineas"] = df_l[mask].reset_index(drop=True)
        else:
            datos["lineas"] = df_l

        df_t = self._df(src, "transformadores")
        if not df_t.empty:
            mask = df_t["from_bus_index"].isin(s) & df_t["to_bus_index"].isin(s)
            datos["transformadores"] = df_t[mask].reset_index(drop=True)
        else:
            datos["transformadores"] = df_t

        for key in ("base_MVA", "frecuencia_Hz", "version"):
            datos[key] = src.get(key)
        return datos

    def _verificar_slack(self, df_buses):
        slacks    = df_buses[df_buses["tipo"] == 3]
        num_slack = len(slacks)
        return {
            "slack_buses": slacks["numero"].tolist(),
            "num_slack":   int(num_slack),
            "problema": (
                None if num_slack == 1
                else "Sin bus slack" if num_slack == 0
                else f"{num_slack} buses slack"
            ),
        }

    def _corregir_slack(self, datos):
        df_buses = datos["buses"]
        info     = self._verificar_slack(df_buses)
        if info["problema"] is None:
            return False

        if info["num_slack"] == 0:
            df_gens = self._df(datos, "generadores")
            if not df_gens.empty:
                gens_activos = (
                    df_gens[df_gens["status"] == 1] if "status" in df_gens.columns else df_gens
                )
                if gens_activos.empty:
                    gens_activos = df_gens
                col = "P_max_MW" if "P_max_MW" in gens_activos.columns else "P_MW"
                bus_slack = int(gens_activos.loc[gens_activos[col].idxmax(), "bus_numero"])
            else:
                bus_slack = int(df_buses.iloc[0]["numero"])
            df_buses.loc[df_buses["numero"] == bus_slack, "tipo"] = 3
            return True

        primer_slack = info["slack_buses"][0]
        mask = (df_buses["tipo"] == 3) & (df_buses["numero"] != primer_slack)
        df_buses.loc[mask, "tipo"] = 2
        return True

    def obtener_datos(self, corregir_slack=True):
        buses_isla         = self.encontrar_isla_principal()
        self.data_filtrada = self._filtrar(buses_isla)
        slack_corregido = False
        if corregir_slack:
            slack_corregido = self._corregir_slack(self.data_filtrada)
        self.estadisticas.update({
            "buses_filtrados":           len(self._df(self.data_filtrada, "buses")),
            "lineas_filtradas":          len(self._df(self.data_filtrada, "lineas")),
            "transformadores_filtrados": len(self._df(self.data_filtrada, "transformadores")),
            "generadores_filtrados":     len(self._df(self.data_filtrada, "generadores")),
            "cargas_filtradas":          len(self._df(self.data_filtrada, "cargas")),
            "slack_corregido":           slack_corregido,
        })
        return self.data_filtrada

    def obtener_estadisticas(self):
        if not self.estadisticas:
            self.obtener_datos()
        return self.estadisticas.copy()

    def verificar_slack_bus(self):
        if self.data_filtrada is None:
            self.obtener_datos()
        return self._verificar_slack(self.data_filtrada["buses"])
