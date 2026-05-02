"""
raw_excel_converter.py
======================
Conversor bidireccional entre archivos PSS/E .raw (v33/v35) y Excel.

Hojas del Excel generado:
    SISTEMA         : base_MVA, frecuencia_Hz, version
    BUSES           : datos de barras (incluye star buses de equivalente 3W)
    CARGAS          : datos de cargas
    GENERADORES     : datos de generadores
    LINEAS          : datos de ramas (lineas)
    TRANSFORMADORES : transformadores 2W y brazos de equivalente estrella 3W
    SHUNTS          : shunts fijos

Notas:
    - Star buses (is_star=True) se incluyen como buses PQ normales.
    - Brazos de star equivalente (is_3w_arm=True) se incluyen como trafos 2W.
    - Solo escribe columnas primarias (excluye _pu, is_star, is_3w_arm, tap).
"""

import contextlib
import io
import pathlib
import sys

import numpy as np
import pandas as pd
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

_HERE      = pathlib.Path(__file__).parent.resolve()
_PF_SOLVER = (_HERE.parent / 'emerge_tools' / 'pf_runner' / 'pf_solver').resolve()
_PF_SOLVER2 = pathlib.Path('/sessions/sharp-great-goodall/mnt/emerge_tools/pf_runner/pf_solver')
for _p in (_PF_SOLVER2, _PF_SOLVER):
    if _p.exists() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from raw_parser_v5 import RawParserV5

_COLS = {
    'BUSES': [
        'numero', 'nombre', 'V_base_kV', 'tipo', 'area', 'zona', 'ower',
        'V_mag_pu', 'V_ang_deg', 'V_max_pu', 'V_min_pu', 'V_EVHI_pu', 'V_EVLO_pu',
    ],
    'CARGAS': [
        'bus_numero', 'id', 'status', 'area', 'zona',
        'PL_MW', 'QL_MVAR', 'IP_MW', 'IQ_MVAR', 'YP_MW', 'YQ_MVAR',
        'OWNER', 'SCALE', 'INTRPT',
    ],
    'GENERADORES': [
        'bus_numero', 'id', 'P_MW', 'Q_MVAR', 'Q_max_MVAR', 'Q_min_MVAR',
        'V_set_pu', 'IREG', 'MVA_base', 'ZR', 'ZX', 'RT', 'XT', 'GTAP',
        'status', 'RMPCT', 'P_max_MW', 'P_min_MW', 'O1',
    ],
    'LINEAS': [
        'from_bus_numero', 'to_bus_numero', '_CKT',
        'R_pu', 'X_pu', 'B_pu',
        'rate_A_MVA', 'rate_B_MVA', 'rate_C_MVA',
        'GI_pu', 'BI_pu', 'GJ_pu', 'BJ_pu',
        'status', 'metodo', 'longitud_km',
    ],
    'TRANSFORMADORES': [
        'from_bus_index', 'to_bus_index', 'tertiary_bus_index', 'ckt_id',
        'CW', 'CZ', 'CM', 'MAG1', 'MAG2', 'NMETR', 'NAME', 'STAT', 'is_3w',
        'R1_2_pu', 'X1_2_pu', 'SBASE1_2_MVA',
        'R2_3_pu', 'X2_3_pu', 'SBASE2_3_MVA',
        'R3_1_pu', 'X3_1_pu', 'SBASE3_1_MVA',
        'WINDV1', 'NOMV1', 'ANG1', 'RATA1_MVA', 'RATB1_MVA', 'RATC1_MVA',
        'rate_limit_MVA', 'COD1', 'CONT1', 'RMA1', 'RMI1', 'VMA1', 'VMI1', 'NTP1',
        'WINDV2', 'NOMV2', 'ANG2', 'RATA2_MVA', 'RATB2_MVA', 'RATC2_MVA', 'rate_limit2_MVA',
        'WINDV3', 'NOMV3', 'ANG3', 'RATA3_MVA', 'RATB3_MVA', 'RATC3_MVA', 'rate_limit3_MVA',
    ],
    'SHUNTS': [
        'bus_numero', 'id', 'status', 'GL_MW', 'BL_MVAR',
    ],
}

# Sheet name mapping (internal -> Excel display)
_SHEET = {
    'SISTEMA':        'SYSTEM',
    'BUSES':          'BUSES',
    'CARGAS':         'LOADS',
    'GENERADORES':    'GENERATORS',
    'LINEAS':         'BRANCHES',
    'TRANSFORMADORES':'TRANSFORMERS',
    'SHUNTS':         'SHUNTS',
}
_SHEET_INV = {v: k for k, v in _SHEET.items()}

# Column name mapping (internal Spanish -> English display)
_COL = {
    'numero':          'number',
    'nombre':          'name',
    'tipo':            'type',
    'zona':            'zone',
    'ower':            'owner',
    'bus_numero':      'bus_number',
    'from_bus_numero': 'from_bus_number',
    'to_bus_numero':   'to_bus_number',
}
_COL_INV = {v: k for k, v in _COL.items()}

_HEADER_COLORS = {
    'SYSTEM':      'D6E4F7',
    'BUSES':       'C6EFCE',
    'LOADS':       'FFEB9C',
    'GENERATORS':  'FFC7CE',
    'BRANCHES':    'DDEBF7',
    'TRANSFORMERS':'E2EFDA',
    'SHUNTS':      'F2CCFD',
}


# ===========================================================================
# Validation
# ===========================================================================

def validate_raw(raw):
    """
    Valida dataframes obtenidos del parser RAW.
    Retorna lista de tuplas (nivel, mensaje): nivel = 'warn' | 'error'
    """
    issues = []

    buses  = raw.get('buses')
    lineas = raw.get('lineas')
    trafos = raw.get('transformadores')
    gens   = raw.get('generadores')
    cargas = raw.get('cargas')

    if buses is None or buses.empty:
        issues.append(('error', 'No buses found in the model.'))
        return issues

    bus_nums = set(buses['numero'].astype(int))

    # Isolated buses — not referenced in any branch or transformer
    connected = set()
    if lineas is not None and not lineas.empty:
        connected |= set(lineas['from_bus_numero'].astype(int))
        connected |= set(lineas['to_bus_numero'].astype(int))
    if trafos is not None and not trafos.empty:
        connected |= set(trafos['from_bus_index'].astype(int))
        connected |= set(trafos['to_bus_index'].astype(int))
    isolated = bus_nums - connected
    if isolated:
        issues.append(('warn',
            f'{len(isolated)} isolated bus(es) with no branches: {sorted(isolated)[:10]}'))

    # Buses with V_base_kV = 0
    zero_kv = buses[buses['V_base_kV'].astype(float) == 0]
    if not zero_kv.empty:
        nums = list(zero_kv['numero'].astype(int))
        issues.append(('warn',
            f'{len(nums)} bus(es) with V_base_kV=0: {nums[:10]}'))

    # Branches with zero reactance
    if lineas is not None and not lineas.empty and 'X_pu' in lineas.columns:
        zero_x = lineas[lineas['X_pu'].astype(float) == 0]
        if not zero_x.empty:
            issues.append(('warn',
                f'{len(zero_x)} branch(es) with X_pu=0 (possible short circuit).'))

    # Generators on PQ buses (type 1)
    if gens is not None and not gens.empty and 'bus_numero' in gens.columns:
        gen_buses = set(gens['bus_numero'].astype(int))
        tipo_map  = dict(zip(buses['numero'].astype(int),
                             buses['tipo'].astype(int)))
        gen_pq = [b for b in gen_buses if tipo_map.get(b, 1) == 1]
        if gen_pq:
            issues.append(('warn',
                f'{len(gen_pq)} generator(s) on PQ-type buses: {gen_pq[:10]}'))

    # Non-existent bus references in loads
    if cargas is not None and not cargas.empty and 'bus_numero' in cargas.columns:
        bad = set(cargas['bus_numero'].astype(int)) - bus_nums
        if bad:
            issues.append(('error',
                f'Loads reference non-existent buses: {sorted(bad)}'))

    # Non-existent bus references in generators
    if gens is not None and not gens.empty and 'bus_numero' in gens.columns:
        bad = set(gens['bus_numero'].astype(int)) - bus_nums
        if bad:
            issues.append(('error',
                f'Generators reference non-existent buses: {sorted(bad)}'))

    return issues


def validate_excel(buses, cargas, gens, lineas, trafos):
    """
    Valida tablas leídas desde Excel antes de generar RAW.
    Retorna lista de tuplas (nivel, mensaje).
    """
    issues = []

    if buses is None or buses.empty:
        issues.append(('error', 'BUSES sheet is empty or missing.'))
        return issues

    # Mandatory columns in BUSES
    required_bus = ['numero', 'nombre', 'V_base_kV', 'tipo']
    for col in required_bus:
        if col not in buses.columns:
            issues.append(('error', f'Mandatory column missing in BUSES: {col}'))
        elif buses[col].isnull().any():
            n = int(buses[col].isnull().sum())
            issues.append(('error', f'{n} null value(s) in BUSES.{col}'))

    bus_nums = set(buses['numero'].dropna().astype(int))

    # Cross-reference checks
    ref_checks = [
        (cargas,  'bus_numero', 'LOADS'),
        (gens,    'bus_numero', 'GENERATORS'),
        (lineas,  'from_bus_numero', 'BRANCHES (from)'),
        (lineas,  'to_bus_numero',   'BRANCHES (to)'),
        (trafos,  'from_bus_index',  'TRANSFORMERS (from)'),
        (trafos,  'to_bus_index',    'TRANSFORMERS (to)'),
    ]
    for df, col, label in ref_checks:
        if df is not None and not df.empty and col in df.columns:
            bad = set(df[col].dropna().astype(int)) - bus_nums
            if bad:
                issues.append(('error',
                    f'{label} references non-existent buses: {sorted(bad)}'))

    # Zero reactance in branches
    if lineas is not None and not lineas.empty and 'X_pu' in lineas.columns:
        zero_x = (lineas['X_pu'].astype(float) == 0).sum()
        if zero_x:
            issues.append(('warn',
                f'{zero_x} branch(es) with X_pu=0.'))

    return issues


# ===========================================================================
# RAW -> Excel
# ===========================================================================

def raw_to_excel(raw_path, excel_path):
    raw_path   = str(raw_path)
    excel_path = str(excel_path)

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        parser = RawParserV5()
        parser.leer_archivo(raw_path)
        raw = parser.obtener_dataframes()

    wb = Workbook()
    wb.remove(wb.active)

    _write_sistema(wb, raw)

    sections = {
        'BUSES':        _prep_buses(raw),
        'LOADS':        _prep_df(raw, 'cargas',          _COLS['CARGAS']),
        'GENERATORS':   _prep_df(raw, 'generadores',     _COLS['GENERADORES']),
        'BRANCHES':     _prep_df(raw, 'lineas',          _COLS['LINEAS']),
        'TRANSFORMERS': _prep_trafos(raw),
        'SHUNTS':       _prep_df(raw, 'shunts',          _COLS['SHUNTS']),
    }

    for sheet_name, df in sections.items():
        if df is not None and not df.empty:
            _write_sheet(wb, sheet_name, df)
        else:
            ws = wb.create_sheet(sheet_name)
            ws.append(['(no data)'])

    wb.save(excel_path)
    print(f'RAW -> Excel: {excel_path}')

    issues = validate_raw(raw)
    for level, msg in issues:
        prefix = 'WARNING' if level == 'warn' else 'ERROR'
        print(f'[{prefix}] {msg}')
    return issues


def _write_sistema(wb, raw):
    ws = wb.create_sheet('SYSTEM')
    color = _HEADER_COLORS['SYSTEM']
    data = [
        ('base_MVA',       raw.get('base_MVA',      100.0)),
        ('frecuencia_Hz',  raw.get('frecuencia_Hz', 50.0)),
        ('version',        raw.get('version',        33)),
        ('titulo',         raw.get('titulo',         '')),
    ]
    _style_header_row(ws, ['parametro', 'valor'], color)
    for row in data:
        ws.append(list(row))
    _autowidth(ws)


def _prep_buses(raw):
    df = raw.get('buses')
    if df is None or df.empty:
        return None
    # Include ALL buses — star buses are valid PQ nodes for the star equivalent
    cols = [c for c in _COLS['BUSES'] if c in df.columns]
    return df[cols].reset_index(drop=True)


def _prep_trafos(raw):
    df = raw.get('transformadores')
    if df is None or df.empty:
        return None
    # Include ALL trafos — arm trafos are valid 2W trafos connecting to star buses
    cols = [c for c in _COLS['TRANSFORMADORES'] if c in df.columns]
    return df[cols].reset_index(drop=True)


def _prep_df(raw, key, cols):
    df = raw.get(key)
    if df is None or df.empty:
        return None
    available = [c for c in cols if c in df.columns]
    return df[available].reset_index(drop=True)


def _write_sheet(wb, name, df):
    ws = wb.create_sheet(name)
    color = _HEADER_COLORS.get(name, 'BDD7EE')
    display_cols = [_COL.get(c, c) for c in df.columns]
    _style_header_row(ws, display_cols, color)
    for row in df.itertuples(index=False):
        ws.append([
            None if (isinstance(v, float) and np.isnan(v)) else v
            for v in row
        ])
    _autowidth(ws)
    ws.freeze_panes = 'A2'


def _style_header_row(ws, cols, hex_color):
    fill   = PatternFill('solid', start_color=hex_color)
    font   = Font(bold=True, name='Arial', size=10)
    border = Border(bottom=Side(style='thin'), right=Side(style='thin'))
    ws.append(cols)
    for cell in ws[1]:
        cell.fill      = fill
        cell.font      = font
        cell.border    = border
        cell.alignment = Alignment(horizontal='center', wrap_text=False)


def _autowidth(ws, min_w=8, max_w=40):
    for col in ws.columns:
        length = max(
            len(str(cell.value)) if cell.value is not None else 0
            for cell in col
        )
        ws.column_dimensions[get_column_letter(col[0].column)].width = \
            min(max(length + 2, min_w), max_w)


# ===========================================================================
# Excel -> RAW
# ===========================================================================

def excel_to_raw(excel_path, raw_path):
    excel_path = str(excel_path)
    raw_path   = str(raw_path)

    wb = load_workbook(excel_path, data_only=True)

    sistema  = _read_sistema(wb)
    buses    = _read_table(wb, 'BUSES')
    cargas   = _read_table(wb, 'LOADS')
    gens     = _read_table(wb, 'GENERATORS')
    lineas   = _read_table(wb, 'BRANCHES')
    trafos   = _read_table(wb, 'TRANSFORMERS')
    shunts   = _read_table(wb, 'SHUNTS')

    lines = []

    base_mva = sistema.get('base_MVA', 100.0)
    freq     = sistema.get('frecuencia_Hz', 50.0)
    version  = int(sistema.get('version', 33))
    titulo   = sistema.get('titulo', 'Exported by raw_excel_converter')
    lines.append(f' 0, {base_mva:.1f}, {version}, 0, 1, {freq:.1f} / {titulo}')
    lines.append(' / Converted by raw_excel_converter.py')
    lines.append(' /')

    lines.append('@BUS')
    for _, r in buses.iterrows():
        lines.append(
            f"{int(r['numero'])},'{str(r['nombre'])}',{float(r['V_base_kV']):.4f},"
            f"{int(r['tipo'])},{int(r.get('area',1))},{int(r.get('zona',1))},"
            f"{int(r.get('ower',1))},{float(r.get('V_mag_pu',1.0)):.4f},"
            f"{float(r.get('V_ang_deg',0.0)):.4f},"
            f" {int(r.get('V_max_pu',1))}, {int(r.get('V_min_pu',1))},"
            f" {float(r.get('V_EVHI_pu',1.1)):.2f}, {float(r.get('V_EVLO_pu',0.9)):.2f}"
        )
    lines.append('0 / END OF BUS DATA, BEGIN LOAD DATA')

    lines.append('@LOAD')
    if cargas is not None and not cargas.empty:
        for _, r in cargas.iterrows():
            lines.append(
                f"{int(r['bus_numero'])}, '{str(r['id'])}', {int(r.get('status',1))},"
                f" {int(r.get('area',1))}, {int(r.get('zona',1))},"
                f" {float(r.get('PL_MW',0)):.4f}, {float(r.get('QL_MVAR',0)):.4f},"
                f" {float(r.get('IP_MW',0)):.1f}, {float(r.get('IQ_MVAR',0)):.1f},"
                f" {float(r.get('YP_MW',0)):.1f}, {float(r.get('YQ_MVAR',0)):.1f},"
                f" {int(r.get('OWNER',1))}, {int(r.get('SCALE',0))}"
            )
    lines.append('0 / END OF LOAD DATA, BEGIN FIXED SHUNT DATA')

    lines.append('@FIXED SHUNT')
    if shunts is not None and not shunts.empty:
        for _, r in shunts.iterrows():
            lines.append(
                f"{int(r['bus_numero'])}, '{str(r['id'])}', {int(r.get('status',1))},"
                f" {float(r.get('GL_MW',0)):.4f}, {float(r.get('BL_MVAR',0)):.4f}"
            )
    lines.append('0 / END OF FIXED SHUNT DATA, BEGIN GENERATOR DATA')

    lines.append('@GENERATOR')
    if gens is not None and not gens.empty:
        for _, r in gens.iterrows():
            lines.append(
                f"{int(r['bus_numero'])}, '{str(r['id'])}',"
                f" {float(r.get('P_MW',0)):.4f}, {float(r.get('Q_MVAR',0)):.4f},"
                f" {float(r.get('Q_max_MVAR',9999)):.4f}, {float(r.get('Q_min_MVAR',-9999)):.4f},"
                f" {float(r.get('V_set_pu',1.0)):.4f}, {int(r.get('IREG',0))},"
                f" {float(r.get('MVA_base',100)):.4f},"
                f" {float(r.get('ZR',0)):.1f}, {float(r.get('ZX',1.0)):.1f},"
                f" {float(r.get('RT',0)):.1f}, {float(r.get('XT',0)):.1f},"
                f" {float(r.get('GTAP',1.0)):.1f},"
                f" {int(r.get('status',1))}, {float(r.get('RMPCT',100)):.1f},"
                f" {float(r.get('P_max_MW',9999)):.4f}, {float(r.get('P_min_MW',0)):.4f},"
                f" {int(r.get('O1',1))}, 1.0"
            )
    lines.append('0 / END OF GENERATOR DATA, BEGIN BRANCH DATA')

    lines.append('@BRANCH')
    if lineas is not None and not lineas.empty:
        for _, r in lineas.iterrows():
            lines.append(
                f"{int(r['from_bus_numero'])}, {int(r['to_bus_numero'])},"
                f" '{str(r['_CKT'])}',"
                f" {float(r.get('R_pu',0)):.8f}, {float(r.get('X_pu',0)):.8f},"
                f" {float(r.get('B_pu',0)):.8f},"
                f" {float(r.get('rate_A_MVA',0)):.4f}, {float(r.get('rate_B_MVA',0)):.4f},"
                f" {float(r.get('rate_C_MVA',0)):.4f},"
                f" {float(r.get('GI_pu',0)):.1f}, {float(r.get('BI_pu',0)):.1f},"
                f" {float(r.get('GJ_pu',0)):.1f}, {float(r.get('BJ_pu',0)):.1f},"
                f" {int(r.get('status',1))}, {int(r.get('metodo',1))},"
                f" {float(r.get('longitud_km',0)):.1f}, 1, 1.0"
            )
    lines.append('0 / END OF BRANCH DATA, BEGIN TRANSFORMER DATA')

    lines.append('@TRANSFORMER')
    if trafos is not None and not trafos.empty:
        for _, r in trafos.iterrows():
            _write_trafo_block(lines, r)
    lines.append('0 / END OF TRANSFORMER DATA, BEGIN AREA INTERCHANGE DATA')

    _SECTION_ORDER = [
        'AREA INTERCHANGE', 'TWO-TERMINAL DC', 'VOLTAGE SOURCE CONVERTER',
        'IMPEDANCE CORRECTION', 'MULTI-TERMINAL DC', 'MULTI-SECTION LINE',
        'ZONE', 'INTERAREA TRANSFER', 'OWNER', 'FACTS DEVICE',
        'SWITCHED SHUNT', 'GNE DEVICE', 'INDUCTION MACHINE',
    ]
    for i, label in enumerate(_SECTION_ORDER):
        next_label = _SECTION_ORDER[i+1] if i+1 < len(_SECTION_ORDER) else ''
        if next_label:
            lines.append(f'0 / END OF {label} DATA, BEGIN {next_label} DATA')
        else:
            lines.append(f'0 / END OF {label} DATA')

    issues = validate_excel(buses, cargas, gens, lineas, trafos)
    errors = [m for l, m in issues if l == 'error']
    if errors:
        for msg in errors:
            print(f'[ERROR] {msg}')
        raise ValueError(f'Excel model has {len(errors)} critical error(s). Fix before exporting.')

    with open(raw_path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')

    print(f'Excel -> RAW: {raw_path}')
    for level, msg in issues:
        prefix = 'WARNING' if level == 'warn' else 'ERROR'
        print(f'[{prefix}] {msg}')
    return issues


def _write_trafo_block(lines, r):
    I    = int(r['from_bus_index'])
    J    = int(r['to_bus_index'])
    K    = int(r.get('tertiary_bus_index', 0) or 0)
    ckt  = str(r.get('ckt_id', '1'))
    is3w = bool(r.get('is_3w', False))

    name  = str(r.get('NAME', ''))[:12]
    stat  = int(r.get('STAT', 1))
    CW    = int(r.get('CW', 1))
    CZ    = int(r.get('CZ', 1))
    CM    = int(r.get('CM', 1))
    MAG1  = float(r.get('MAG1', 0.0) or 0.0)
    MAG2  = float(r.get('MAG2', 0.0) or 0.0)
    NMETR = int(r.get('NMETR', 2))

    lines.append(
        f"{I}, {J}, {K}, '{ckt}', {CW}, {CZ}, {CM},"
        f" {MAG1:.4f}, {MAG2:.4f}, {NMETR}, '{name}', {stat}"
    )

    R12 = float(r.get('R1_2_pu', 0.0) or 0.0)
    X12 = float(r.get('X1_2_pu', 0.001) or 0.001)
    S12 = float(r.get('SBASE1_2_MVA', 100.0) or 100.0)
    if is3w:
        R23 = float(r.get('R2_3_pu', 0.0) or 0.0)
        X23 = float(r.get('X2_3_pu', 0.001) or 0.001)
        S23 = float(r.get('SBASE2_3_MVA', 100.0) or 100.0)
        R31 = float(r.get('R3_1_pu', 0.0) or 0.0)
        X31 = float(r.get('X3_1_pu', 0.001) or 0.001)
        S31 = float(r.get('SBASE3_1_MVA', 100.0) or 100.0)
        lines.append(
            f"{R12:.8f}, {X12:.8f}, {S12:.4f},"
            f" {R23:.8f}, {X23:.8f}, {S23:.4f},"
            f" {R31:.8f}, {X31:.8f}, {S31:.4f}"
        )
    else:
        lines.append(f"{R12:.8f}, {X12:.8f}, {S12:.4f}")

    W1   = float(r.get('WINDV1', 1.0) or 1.0)
    N1   = float(r.get('NOMV1', 0.0) or 0.0)
    A1   = float(r.get('ANG1', 0.0) or 0.0)
    RA1  = float(r.get('RATA1_MVA', 0.0) or 0.0)
    RB1  = float(r.get('RATB1_MVA', 0.0) or 0.0)
    RC1  = float(r.get('RATC1_MVA', 0.0) or 0.0)
    COD1 = int(r.get('COD1', 0) or 0)
    CNT1 = int(r.get('CONT1', 0) or 0)
    RMA1 = float(r.get('RMA1', 1.5) or 1.5)
    RMI1 = float(r.get('RMI1', 0.51) or 0.51)
    VMA1 = float(r.get('VMA1', 1.1) or 1.1)
    VMI1 = float(r.get('VMI1', 0.9) or 0.9)
    NTP1 = int(r.get('NTP1', 33) or 33)
    lines.append(
        f"{W1:.6f}, {N1:.1f}, {A1:.1f}, {RA1:.4f}, {RB1:.4f}, {RC1:.4f},"
        f" {COD1}, {CNT1}, {RMA1:.1f}, {RMI1:.2f}, {VMA1:.1f}, {VMI1:.1f}, {NTP1}, 0, 0.0, 0.0, 0.0"
    )

    W2  = float(r.get('WINDV2', 1.0) or 1.0)
    N2  = float(r.get('NOMV2', 0.0) or 0.0)
    A2  = float(r.get('ANG2', 0.0) or 0.0)
    RA2 = float(r.get('RATA2_MVA', 0.0) or 0.0)
    RB2 = float(r.get('RATB2_MVA', 0.0) or 0.0)
    RC2 = float(r.get('RATC2_MVA', 0.0) or 0.0)
    lines.append(f"{W2:.1f}, {N2:.1f}, {A2:.1f}, {RA2:.4f}, {RB2:.4f}, {RC2:.4f}")

    if is3w:
        W3  = float(r.get('WINDV3', 1.0) or 1.0)
        N3  = float(r.get('NOMV3', 0.0) or 0.0)
        A3  = float(r.get('ANG3', 0.0) or 0.0)
        RA3 = float(r.get('RATA3_MVA', 0.0) or 0.0)
        RB3 = float(r.get('RATB3_MVA', 0.0) or 0.0)
        RC3 = float(r.get('RATC3_MVA', 0.0) or 0.0)
        lines.append(f"{W3:.1f}, {N3:.1f}, {A3:.1f}, {RA3:.4f}, {RB3:.4f}, {RC3:.4f}")


def _read_sistema(wb):
    sheet = 'SYSTEM' if 'SYSTEM' in wb.sheetnames else 'SISTEMA'
    if sheet not in wb.sheetnames:
        return {}
    ws = wb[sheet]
    result = {}
    for row in ws.iter_rows(min_row=2, values_only=True):
        if row[0] and row[1] is not None:
            key = str(row[0])
            val = row[1]
            try:
                result[key] = float(val) if '.' in str(val) else int(val)
            except (ValueError, TypeError):
                result[key] = val
    return result


def _read_table(wb, sheet_name):
    # Accept both English and legacy Spanish sheet names
    alt = _SHEET_INV.get(sheet_name, sheet_name)
    name = sheet_name if sheet_name in wb.sheetnames else (
           alt if alt in wb.sheetnames else None)
    if name is None:
        return None
    ws = wb[name]
    data = list(ws.values)
    if not data or data[0][0] in ('(sin datos)', '(no data)'):
        return None
    headers = [_COL_INV.get(str(h), str(h)) for h in data[0]]
    rows    = [list(r) for r in data[1:] if any(v is not None for v in r)]
    return pd.DataFrame(rows, columns=headers) if rows else None


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(description='RAW <-> Excel bidirectional converter')
    sub = ap.add_subparsers(dest='cmd')
    p1 = sub.add_parser('to_excel')
    p1.add_argument('raw')
    p1.add_argument('excel')
    p2 = sub.add_parser('to_raw')
    p2.add_argument('excel')
    p2.add_argument('raw')
    args = ap.parse_args()
    if args.cmd == 'to_excel':
        raw_to_excel(args.raw, args.excel)
    elif args.cmd == 'to_raw':
        excel_to_raw(args.excel, args.raw)
    else:
        ap.print_help()
