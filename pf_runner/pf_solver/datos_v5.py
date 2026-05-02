"""
datos_v5.py
Convierte el dict de DataFrames filtradas (salida de FiltroIslaPrincipalV2)
al formato dict-of-numpy-arrays con indices posicionales pre-computados.

Ventajas vs DataFrames:
  - Acceso O(1) a arrays contiguos
  - Sin overhead pandas en el hot-path del solver
  - Indices de buses pre-mapeados (no bus-numbers en ramas)
  - Campos de generadores y transformadores ya adaptados

Formato de salida (todos los arrays son readonly-safe):
  Metadatos:   base_mva, version, frecuencia_hz
  Buses:       n_buses, bus_num[n], bus_tipo[n], bus_vbase[n],
               bus_vm0[n], bus_va0[n], bus_is_star[n], bus_nombre[n]
  Cargas:      n_loads, load_bus_idx, load_status, load_PL_pu, load_QL_pu
  Generadores: n_gens,  gen_bus_idx,  gen_status,  gen_PG_pu,
               gen_VS_pu, gen_QT_pu, gen_QB_pu
  Lineas:      n_lines, lin_fi, lin_ti, lin_fnum, lin_tnum,
               lin_R, lin_X, lin_B, lin_status, lin_RATA
  Trafos:      n_trafos, tr_fi, tr_ti, tr_fnum, tr_tnum,
               tr_R, tr_X, tr_tap, tr_ang, tr_status, tr_RATA,
               tr_is_arm, tr_name
  Shunts:      n_shunts, sh_bus_idx, sh_status, sh_GL_pu, sh_BL_pu
  Mapping:     bus_num_to_idx (dict int->int)
"""

import numpy as np
import pandas as pd


def _df(datos, key):
    v = datos.get(key)
    return v if (v is not None and not (hasattr(v, "empty") and v.empty)) else pd.DataFrame()


def _col(df, name, default, dtype=np.float64):
    if name in df.columns:
        return df[name].to_numpy(dtype=dtype)
    return np.full(len(df), default, dtype=dtype)


def dataframes_to_arrays(datos):
    """
    Convierte dict-of-DataFrames (filtrado por isla) a dict-of-arrays.

    Parametros
    ----------
    datos : dict producido por FiltroIslaPrincipalV2._filtrar()

    Retorna
    -------
    dict con todas las secciones en arrays numpy tipados
    """
    base_mva      = float(datos.get("base_MVA", 100.0))
    version       = int(datos.get("version") or 33)
    frecuencia_hz = float(datos.get("frecuencia_Hz", 60.0))

    # ------------------------------------------------------------------
    # Buses
    # ------------------------------------------------------------------
    df_b = _df(datos, "buses").reset_index(drop=True)
    n    = len(df_b)

    bus_num      = df_b["numero"].to_numpy(dtype=np.int32)
    bus_num_to_idx = {int(num): idx for idx, num in enumerate(bus_num)}

    bus_tipo   = _col(df_b, "tipo",      1,   np.int8)
    bus_vbase  = _col(df_b, "V_base_kV", 138, np.float64)
    bus_vm0    = _col(df_b, "V_mag_pu",  1.0, np.float64)
    bus_va0    = _col(df_b, "V_ang_deg", 0.0, np.float64)
    bus_is_star = _col(df_b, "is_star",  False, np.bool_)
    bus_nombre  = df_b["nombre"].tolist() if "nombre" in df_b.columns else [""]*n

    # ------------------------------------------------------------------
    # Cargas
    # ------------------------------------------------------------------
    df_l = _df(datos, "cargas")
    if not df_l.empty:
        load_bnum    = df_l["bus_numero"].to_numpy(dtype=np.int32)
        load_bus_idx = np.array([bus_num_to_idx.get(int(k), -1) for k in load_bnum], np.int32)
        load_status  = _col(df_l, "status", 1,   np.int8)
        load_PL_pu   = _col(df_l, "PL_pu",  0.0, np.float64)
        load_QL_pu   = _col(df_l, "QL_pu",  0.0, np.float64)
        mask = load_bus_idx >= 0
        load_bus_idx = load_bus_idx[mask]; load_status = load_status[mask]
        load_PL_pu   = load_PL_pu[mask];   load_QL_pu  = load_QL_pu[mask]
    else:
        load_bus_idx = np.empty(0, np.int32);  load_status = np.empty(0, np.int8)
        load_PL_pu   = np.empty(0, np.float64); load_QL_pu = np.empty(0, np.float64)

    # ------------------------------------------------------------------
    # Generadores  (adaptar a PG_pu / VS_pu / QT_pu / QB_pu)
    # ------------------------------------------------------------------
    df_g = _df(datos, "generadores")
    if not df_g.empty:
        gen_bnum    = df_g["bus_numero"].to_numpy(dtype=np.int32)
        gen_bus_idx = np.array([bus_num_to_idx.get(int(k), -1) for k in gen_bnum], np.int32)
        gen_status  = _col(df_g, "status", 1, np.int8)

        # PG_pu: primero buscar PG_pu, luego P_pu (nombre del parser v4)
        if "PG_pu" in df_g.columns:
            gen_PG_pu = df_g["PG_pu"].to_numpy(np.float64)
        elif "P_pu" in df_g.columns:
            gen_PG_pu = df_g["P_pu"].to_numpy(np.float64)
        else:
            gen_PG_pu = np.zeros(len(df_g), np.float64)

        # VS_pu
        if "VS_pu" in df_g.columns:
            gen_VS_pu = df_g["VS_pu"].to_numpy(np.float64)
        elif "V_set_pu" in df_g.columns:
            gen_VS_pu = df_g["V_set_pu"].to_numpy(np.float64)
        else:
            gen_VS_pu = np.ones(len(df_g), np.float64)

        # QT_pu (max reactive in pu)
        if "QT_pu" in df_g.columns:
            gen_QT_pu = df_g["QT_pu"].to_numpy(np.float64)
        elif "Q_max_MVAR" in df_g.columns:
            gen_QT_pu = df_g["Q_max_MVAR"].to_numpy(np.float64) / base_mva
        else:
            gen_QT_pu = np.full(len(df_g), 999.0, np.float64)

        # QB_pu (min reactive in pu)
        if "QB_pu" in df_g.columns:
            gen_QB_pu = df_g["QB_pu"].to_numpy(np.float64)
        elif "Q_min_MVAR" in df_g.columns:
            gen_QB_pu = df_g["Q_min_MVAR"].to_numpy(np.float64) / base_mva
        else:
            gen_QB_pu = np.full(len(df_g), -999.0, np.float64)

        mask = gen_bus_idx >= 0
        gen_bus_idx = gen_bus_idx[mask]; gen_status = gen_status[mask]
        gen_PG_pu   = gen_PG_pu[mask];   gen_VS_pu  = gen_VS_pu[mask]
        gen_QT_pu   = gen_QT_pu[mask];   gen_QB_pu  = gen_QB_pu[mask]
    else:
        gen_bus_idx = np.empty(0, np.int32);  gen_status = np.empty(0, np.int8)
        gen_PG_pu   = np.empty(0, np.float64); gen_VS_pu = np.empty(0, np.float64)
        gen_QT_pu   = np.empty(0, np.float64); gen_QB_pu = np.empty(0, np.float64)

    # ------------------------------------------------------------------
    # Lineas
    # ------------------------------------------------------------------
    df_ln = _df(datos, "lineas")
    if not df_ln.empty:
        lin_fnum = df_ln["from_bus_numero"].to_numpy(np.int32)
        lin_tnum = df_ln["to_bus_numero"].to_numpy(np.int32)
        lin_fi   = np.array([bus_num_to_idx.get(int(k), -1) for k in lin_fnum], np.int32)
        lin_ti   = np.array([bus_num_to_idx.get(int(k), -1) for k in lin_tnum], np.int32)
        lin_R      = _col(df_ln, "R_pu",       0.0, np.float64)
        lin_X      = _col(df_ln, "X_pu",       0.0, np.float64)
        lin_B      = _col(df_ln, "B_pu",       0.0, np.float64)
        lin_status = _col(df_ln, "status",     1,   np.int8)
        lin_RATA   = _col(df_ln, "rate_A_MVA", 0.0, np.float64)
        mask = (lin_fi >= 0) & (lin_ti >= 0)
        lin_fi=lin_fi[mask]; lin_ti=lin_ti[mask]; lin_fnum=lin_fnum[mask]; lin_tnum=lin_tnum[mask]
        lin_R=lin_R[mask]; lin_X=lin_X[mask]; lin_B=lin_B[mask]
        lin_status=lin_status[mask]; lin_RATA=lin_RATA[mask]
    else:
        lin_fi=np.empty(0,np.int32); lin_ti=np.empty(0,np.int32)
        lin_fnum=np.empty(0,np.int32); lin_tnum=np.empty(0,np.int32)
        lin_R=lin_X=lin_B=lin_RATA=np.empty(0,np.float64); lin_status=np.empty(0,np.int8)

    # ------------------------------------------------------------------
    # Transformadores
    # ------------------------------------------------------------------
    df_t = _df(datos, "transformadores")
    if not df_t.empty:
        tr_fnum = df_t["from_bus_index"].to_numpy(np.int32)
        tr_tnum = df_t["to_bus_index"].to_numpy(np.int32)
        tr_fi   = np.array([bus_num_to_idx.get(int(k), -1) for k in tr_fnum], np.int32)
        tr_ti   = np.array([bus_num_to_idx.get(int(k), -1) for k in tr_tnum], np.int32)

        # R, X: usar tap si ya existe (v5 parser) o R1_2_pu
        tr_R = _col(df_t, "R1_2_pu",  0.0, np.float64)
        tr_X = _col(df_t, "X1_2_pu",  0.0, np.float64)

        # tap: usar columna tap si existe (v5 parser), sino calcular de WINDV
        if "tap" in df_t.columns:
            tr_tap = df_t["tap"].to_numpy(np.float64)
        else:
            w1 = _col(df_t, "WINDV1", 1.0, np.float64)
            w2 = _col(df_t, "WINDV2", 1.0, np.float64)
            w2 = np.where(np.abs(w2) < 1e-10, 1.0, w2)
            tr_tap = w1 / w2
        tr_tap = np.where((tr_tap == 0) | np.isnan(tr_tap), 1.0, tr_tap)

        tr_ang    = _col(df_t, "ANG1",           0.0,   np.float64)
        tr_status = _col(df_t, "STAT",           1,     np.int8)
        tr_RATA   = _col(df_t, "rate_limit_MVA", 9999., np.float64)
        tr_is_arm = _col(df_t, "is_3w_arm",      False, np.bool_)
        tr_name   = df_t["NAME"].tolist() if "NAME" in df_t.columns else [""]*len(df_t)

        mask = (tr_fi >= 0) & (tr_ti >= 0)
        tr_fi=tr_fi[mask]; tr_ti=tr_ti[mask]; tr_fnum=tr_fnum[mask]; tr_tnum=tr_tnum[mask]
        tr_R=tr_R[mask]; tr_X=tr_X[mask]; tr_tap=tr_tap[mask]; tr_ang=tr_ang[mask]
        tr_status=tr_status[mask]; tr_RATA=tr_RATA[mask]; tr_is_arm=tr_is_arm[mask]
        tr_name = [tr_name[i] for i, ok in enumerate(mask) if ok]
    else:
        tr_fi=tr_ti=tr_fnum=tr_tnum=np.empty(0,np.int32)
        tr_R=tr_X=tr_tap=tr_ang=tr_RATA=np.empty(0,np.float64)
        tr_status=np.empty(0,np.int8); tr_is_arm=np.empty(0,np.bool_); tr_name=[]

    # ------------------------------------------------------------------
    # Shunts
    # ------------------------------------------------------------------
    df_sh = _df(datos, "shunts")
    if not df_sh.empty:
        sh_bnum    = df_sh["bus_numero"].to_numpy(np.int32)
        sh_bus_idx = np.array([bus_num_to_idx.get(int(k), -1) for k in sh_bnum], np.int32)
        sh_status  = _col(df_sh, "status", 1,   np.int8)
        sh_GL_pu   = _col(df_sh, "GL_pu",  0.0, np.float64)
        sh_BL_pu   = _col(df_sh, "BL_pu",  0.0, np.float64)
        mask = sh_bus_idx >= 0
        sh_bus_idx=sh_bus_idx[mask]; sh_status=sh_status[mask]
        sh_GL_pu=sh_GL_pu[mask]; sh_BL_pu=sh_BL_pu[mask]
    else:
        sh_bus_idx=np.empty(0,np.int32); sh_status=np.empty(0,np.int8)
        sh_GL_pu=sh_BL_pu=np.empty(0,np.float64)

    return {
        # Metadatos
        "base_mva":      base_mva,
        "version":       version,
        "frecuencia_hz": frecuencia_hz,
        # Buses
        "n_buses":       n,
        "bus_num":       bus_num,
        "bus_num_to_idx": bus_num_to_idx,
        "bus_tipo":      bus_tipo,
        "bus_vbase":     bus_vbase,
        "bus_vm0":       bus_vm0,
        "bus_va0":       bus_va0,
        "bus_is_star":   bus_is_star,
        "bus_nombre":    bus_nombre,
        # Cargas
        "n_loads":       len(load_bus_idx),
        "load_bus_idx":  load_bus_idx,
        "load_status":   load_status,
        "load_PL_pu":    load_PL_pu,
        "load_QL_pu":    load_QL_pu,
        # Generadores
        "n_gens":        len(gen_bus_idx),
        "gen_bus_idx":   gen_bus_idx,
        "gen_status":    gen_status,
        "gen_PG_pu":     gen_PG_pu,
        "gen_VS_pu":     gen_VS_pu,
        "gen_QT_pu":     gen_QT_pu,
        "gen_QB_pu":     gen_QB_pu,
        # Lineas
        "n_lines":       len(lin_fi),
        "lin_fi":        lin_fi,
        "lin_ti":        lin_ti,
        "lin_fnum":      lin_fnum,
        "lin_tnum":      lin_tnum,
        "lin_R":         lin_R,
        "lin_X":         lin_X,
        "lin_B":         lin_B,
        "lin_status":    lin_status,
        "lin_RATA":      lin_RATA,
        # Transformadores
        "n_trafos":      len(tr_fi),
        "tr_fi":         tr_fi,
        "tr_ti":         tr_ti,
        "tr_fnum":       tr_fnum,
        "tr_tnum":       tr_tnum,
        "tr_R":          tr_R,
        "tr_X":          tr_X,
        "tr_tap":        tr_tap,
        "tr_ang":        tr_ang,
        "tr_status":     tr_status,
        "tr_RATA":       tr_RATA,
        "tr_is_arm":     tr_is_arm,
        "tr_name":       tr_name,
        # Shunts
        "n_shunts":      len(sh_bus_idx),
        "sh_bus_idx":    sh_bus_idx,
        "sh_status":     sh_status,
        "sh_GL_pu":      sh_GL_pu,
        "sh_BL_pu":      sh_BL_pu,
    }
