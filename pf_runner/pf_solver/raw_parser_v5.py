"""
raw_parser_v5.py
Parser de archivos .raw PSS/E v33 y v35.

Cambios respecto a v4 (raw_parser.py):
  - Fix comment stripping: '/' respeta comillas en nombres de buses
  - Fix CZ mode: convierte R/X de transformadores segun CZ=1/2/3
  - Fix CW mode: convierte WINDV segun CW=1/2/3, agrega columna 'tap'
  - Soporte v33 y v35: version leida del encabezado, campos condicionales
  - v35: tolerancia a campos adicionales al final de cada registro
"""

import pandas as pd
import numpy as np


_SECTION_MAP = {
    'BUS':                      'BUS DATA',
    'LOAD':                     'LOAD DATA',
    'FIXED SHUNT':              'FIXED SHUNT DATA',
    'GENERATOR':                'GENERATOR DATA',
    'BRANCH':                   'BRANCH DATA',
    'TRANSFORMER':              'TRANSFORMER DATA',
    'AREA INTERCHANGE':         'AREA INTERCHANGE DATA',
    'TWO-TERMINAL DC':          'TWO-TERMINAL DC DATA',
    'VOLTAGE SOURCE CONVERTER': 'VOLTAGE SOURCE CONVERTER DATA',
    'IMPEDANCE CORRECTION':     'IMPEDANCE CORRECTION DATA',
    'MULTI-TERMINAL DC':        'MULTI-TERMINAL DC DATA',
    'MULTI-SECTION LINE':       'MULTI-SECTION LINE DATA',
    'ZONE':                     'ZONE DATA',
    'INTERAREA TRANSFER':       'INTERAREA TRANSFER DATA',
    'OWNER':                    'OWNER DATA',
    'FACTS DEVICE':             'FACTS DEVICE DATA',
    'SWITCHED SHUNT':           'SWITCHED SHUNT DATA',
    'GNE DEVICE':               'GNE DEVICE DATA',
    'INDUCTION MACHINE':        'INDUCTION MACHINE DATA',
    # v35 nuevas secciones (ignoradas pero no crash)
    'SUBSTATION':               'SUBSTATION DATA',
    'NODE':                     'NODE DATA',
}

_STAR_BUS_OFFSET = 90000
_SUPPORTED_VERSIONS = (33, 35)


class RawParserV5:

    def __init__(self):
        self.version         = None
        self.base_mva        = 100.0
        self.frecuencia      = 60.0
        self.seccion_actual  = 'BUS DATA'

        self.buses           = []
        self.cargas          = []
        self.generadores     = []
        self.lineas          = []
        self.transformadores = []
        self.shunts          = []
        self.star_bus_info   = {}

    # ------------------------------------------------------------------
    # Lectura principal
    # ------------------------------------------------------------------

    def leer_archivo(self, archivo_raw):
        print(f"Leyendo archivo: {archivo_raw}")
        print("=" * 80)

        with open(archivo_raw, 'r', encoding='utf-8', errors='ignore') as f:
            lineas = f.readlines()

        self._parsear_encabezado(lineas[0:3])

        if self.version not in _SUPPORTED_VERSIONS:
            print(f"  AVISO: version={self.version} no probada (soportadas: {_SUPPORTED_VERSIONS})")

        # Usa indice entero para que la seccion TRANSFORMER pueda saltar
        # bloques completos (4 o 5 lineas) sin desincronizarse con blancos
        # o @markers dentro de la seccion.
        # i < 2: lineas 0 y 1 son encabezado y primer comentario; la linea 2
        # puede ser un segundo comentario O un @BUS (marroco) — debe procesarse.
        i = 0
        while i < len(lineas):
            linea = lineas[i]
            linea_strip = linea.rstrip('\n').strip()

            if not linea_strip:
                i += 1
                continue

            if i < 2:
                i += 1
                continue

            if linea_strip.upper() == 'Q':
                break

            if linea_strip.startswith('@'):
                key = linea_strip[1:].strip().upper()
                if key in _SECTION_MAP:
                    self.seccion_actual = _SECTION_MAP[key]
                i += 1
                continue

            if linea_strip.startswith('0 /'):
                parts = linea_strip.split(',')
                if len(parts) > 1:
                    raw_sec = parts[1]
                    for kw in ['BEGIN', 'END OF', 'begin', 'end of']:
                        raw_sec = raw_sec.replace(kw, '').strip()
                    raw_sec = raw_sec.strip()
                    if raw_sec:
                        self.seccion_actual = raw_sec
                i += 1
                continue

            sec = self.seccion_actual.upper()

            if 'BUS DATA' in sec:
                self._parsear_bus(linea_strip)
                i += 1
            elif 'LOAD DATA' in sec:
                self._parsear_carga(linea_strip)
                i += 1
            elif 'FIXED SHUNT DATA' in sec:
                self._parsear_shunt(linea_strip)
                i += 1
            elif 'GENERATOR DATA' in sec:
                self._parsear_generador(linea_strip)
                i += 1
            elif 'BRANCH DATA' in sec:
                self._parsear_linea(linea_strip)
                i += 1
            elif 'TRANSFORMER DATA' in sec:
                # parse_transformer_block usa acceso absoluto lineas[i+k],
                # por lo que saltar i += block_size es correcto
                # independientemente de blancos entre bloques.
                is_3w = self.parse_transformer_block(lineas, i)
                i += 5 if is_3w else 4
            else:
                i += 1

        self._expandir_tr3w_a_estrella()

    # ------------------------------------------------------------------
    # Encabezado
    # ------------------------------------------------------------------

    def _parsear_encabezado(self, lineas_encabezado):
        primera = self._strip_comment(lineas_encabezado[0])
        partes  = primera.split(',')
        if len(partes) >= 2:
            try:
                self.base_mva = float(partes[1].strip())
            except ValueError:
                self.base_mva = 100.0
        if len(partes) >= 3:
            try:
                self.version = int(float(partes[2].strip()))
            except ValueError:
                self.version = 33
        if len(partes) >= 6:
            try:
                self.frecuencia = float(partes[5].strip())
            except ValueError:
                self.frecuencia = 60.0

    # ------------------------------------------------------------------
    # Utilidades
    # ------------------------------------------------------------------

    def _strip_comment(self, linea):
        """Elimina comentario despues de '/' respetando strings entre comillas."""
        in_quote = False
        for idx, ch in enumerate(linea):
            if ch in ("'", '"'):
                in_quote = not in_quote
            elif ch == '/' and not in_quote:
                return linea[:idx]
        return linea

    def _parsear_linea_csv(self, linea):
        linea = self._strip_comment(linea)
        elementos       = []
        actual          = ''
        dentro_comillas = False
        for char in linea:
            if char in ("'", '"'):
                dentro_comillas = not dentro_comillas
            elif char == ',' and not dentro_comillas:
                elementos.append(actual.strip())
                actual = ''
            else:
                actual += char
        if actual.strip():
            elementos.append(actual.strip())
        return elementos

    def _convertir_tipo(self, valor, tipo_esperado='float'):
        if not valor or valor in ['', ' ']:
            return 0.0 if tipo_esperado == 'float' else 0 if tipo_esperado == 'int' else ''
        valor = valor.strip().strip("'").strip('"')
        try:
            if tipo_esperado == 'int':
                return int(float(valor))
            elif tipo_esperado == 'float':
                return float(valor)
            else:
                return valor
        except (ValueError, TypeError):
            return 0.0 if tipo_esperado == 'float' else 0 if tipo_esperado == 'int' else valor

    # ------------------------------------------------------------------
    # Parseo de secciones
    # ------------------------------------------------------------------

    def _parsear_bus(self, linea):
        partes = self._parsear_linea_csv(linea)
        if len(partes) < 4:
            return
        bus_num  = self._convertir_tipo(partes[0], 'int')
        bus_data = {
            'numero':    bus_num,
            'nombre':    self._convertir_tipo(partes[1], 'str')    if len(partes) > 1  else f'Bus_{bus_num}',
            'V_base_kV': self._convertir_tipo(partes[2], 'float')  if len(partes) > 2  else 138.0,
            'tipo':      self._convertir_tipo(partes[3], 'int')    if len(partes) > 3  else 1,
            'area':      self._convertir_tipo(partes[4], 'int')    if len(partes) > 4  else 1,
            'zona':      self._convertir_tipo(partes[5], 'int')    if len(partes) > 5  else 1,
            'ower':      self._convertir_tipo(partes[6], 'int')    if len(partes) > 6  else 1,
            'V_mag_pu':  self._convertir_tipo(partes[7], 'float')  if len(partes) > 7  else 1.0,
            'V_ang_deg': self._convertir_tipo(partes[8], 'float')  if len(partes) > 8  else 0.0,
            'V_max_pu':  self._convertir_tipo(partes[9], 'float')  if len(partes) > 9  else 1.1,
            'V_min_pu':  self._convertir_tipo(partes[10], 'float') if len(partes) > 10 else 0.9,
            'V_EVHI_pu': self._convertir_tipo(partes[11], 'float') if len(partes) > 11 else 1.1,
            'V_EVLO_pu': self._convertir_tipo(partes[12], 'float') if len(partes) > 12 else 0.9,
            'is_star':   False,
        }
        self.buses.append(bus_data)

    def _parsear_carga(self, linea):
        partes = self._parsear_linea_csv(linea)
        if len(partes) < 6:
            return
        cd = {
            'bus_numero': self._convertir_tipo(partes[0], 'int'),
            'id':         self._convertir_tipo(partes[1], 'str')    if len(partes) > 1  else '1',
            'status':     self._convertir_tipo(partes[2], 'int')    if len(partes) > 2  else 1,
            'area':       self._convertir_tipo(partes[3], 'int')    if len(partes) > 3  else 1,
            'zona':       self._convertir_tipo(partes[4], 'int')    if len(partes) > 4  else 1,
            'PL_MW':      self._convertir_tipo(partes[5], 'float')  if len(partes) > 5  else 0.0,
            'QL_MVAR':    self._convertir_tipo(partes[6], 'float')  if len(partes) > 6  else 0.0,
            'IP_MW':      self._convertir_tipo(partes[7], 'float')  if len(partes) > 7  else 0.0,
            'IQ_MVAR':    self._convertir_tipo(partes[8], 'float')  if len(partes) > 8  else 0.0,
            'YP_MW':      self._convertir_tipo(partes[9], 'float')  if len(partes) > 9  else 0.0,
            'YQ_MVAR':    self._convertir_tipo(partes[10], 'float') if len(partes) > 10 else 0.0,
            'OWNER':      self._convertir_tipo(partes[11], 'str')   if len(partes) > 11 else '1',
            'SCALE':      self._convertir_tipo(partes[12], 'int')   if len(partes) > 12 else 1,
            'INTRPT':     self._convertir_tipo(partes[13], 'int')   if len(partes) > 13 else 0,
            'PL_pu':      0.0,
            'QL_pu':      0.0,
        }
        cd['PL_pu'] = cd['PL_MW']   / self.base_mva
        cd['QL_pu'] = cd['QL_MVAR'] / self.base_mva
        self.cargas.append(cd)

    def _parsear_generador(self, linea):
        partes = self._parsear_linea_csv(linea)
        if len(partes) < 4:
            return
        # Campos 0-17: core v33/v35 identicos
        # Campos 18-25: owners (O1/F1..O4/F4) - identicos en v33 y v35
        # Campos 26-27: WMOD, WPF - v33+
        # Campos 28+  : extras v35 (ignorados por indexacion)
        gd = {
            'bus_numero': self._convertir_tipo(partes[0], 'int'),
            'id':         self._convertir_tipo(partes[1], 'str')    if len(partes) > 1  else '1',
            'P_MW':       self._convertir_tipo(partes[2], 'float')  if len(partes) > 2  else 0.0,
            'Q_MVAR':     self._convertir_tipo(partes[3], 'float')  if len(partes) > 3  else 0.0,
            'Q_max_MVAR': self._convertir_tipo(partes[4], 'float')  if len(partes) > 4  else 100.0,
            'Q_min_MVAR': self._convertir_tipo(partes[5], 'float')  if len(partes) > 5  else -100.0,
            'V_set_pu':   self._convertir_tipo(partes[6], 'float')  if len(partes) > 6  else 1.0,
            'IREG':       self._convertir_tipo(partes[7], 'float')  if len(partes) > 7  else 0.0,
            'MVA_base':   self._convertir_tipo(partes[8], 'float')  if len(partes) > 8  else self.base_mva,
            'ZR':         self._convertir_tipo(partes[9], 'float')  if len(partes) > 9  else 0.0,
            'ZX':         self._convertir_tipo(partes[10], 'float') if len(partes) > 10 else 0.0,
            'RT':         self._convertir_tipo(partes[11], 'float') if len(partes) > 11 else 0.0,
            'XT':         self._convertir_tipo(partes[12], 'float') if len(partes) > 12 else 0.0,
            'GTAP':       self._convertir_tipo(partes[13], 'float') if len(partes) > 13 else 0.0,
            'status':     self._convertir_tipo(partes[14], 'int')   if len(partes) > 14 else 1,
            'RMPCT':      self._convertir_tipo(partes[15], 'float') if len(partes) > 15 else 0.0,
            'P_max_MW':   self._convertir_tipo(partes[16], 'float') if len(partes) > 16 else 100.0,
            'P_min_MW':   self._convertir_tipo(partes[17], 'float') if len(partes) > 17 else 0.0,
            # campo 18: O1 en v33/v35 (no BASLOD que es v35+)
            'O1':         self._convertir_tipo(partes[18], 'int')   if len(partes) > 18 else 1,
            'P_pu':       0.0,
            'Q_pu':       0.0,
        }
        gd['P_pu'] = gd['P_MW']   / self.base_mva
        gd['Q_pu'] = gd['Q_MVAR'] / self.base_mva
        self.generadores.append(gd)

    def _parsear_linea(self, linea):
        partes = self._parsear_linea_csv(linea)
        if len(partes) < 6:
            return
        ld = {
            'from_bus_numero': self._convertir_tipo(partes[0], 'int'),
            'to_bus_numero':   self._convertir_tipo(partes[1], 'int'),
            '_CKT':            self._convertir_tipo(partes[2], 'str')    if len(partes) > 2  else '1',
            'R_pu':            self._convertir_tipo(partes[3], 'float')  if len(partes) > 3  else 0.0,
            'X_pu':            self._convertir_tipo(partes[4], 'float')  if len(partes) > 4  else 0.0,
            'B_pu':            self._convertir_tipo(partes[5], 'float')  if len(partes) > 5  else 0.0,
            'rate_A_MVA':      self._convertir_tipo(partes[6], 'float')  if len(partes) > 6  else 0.0,
            'rate_B_MVA':      self._convertir_tipo(partes[7], 'float')  if len(partes) > 7  else 0.0,
            'rate_C_MVA':      self._convertir_tipo(partes[8], 'float')  if len(partes) > 8  else 0.0,
            'GI_pu':           self._convertir_tipo(partes[9], 'float')  if len(partes) > 9  else 0.0,
            'BI_pu':           self._convertir_tipo(partes[10], 'float') if len(partes) > 10 else 0.0,
            'GJ_pu':           self._convertir_tipo(partes[11], 'float') if len(partes) > 11 else 0.0,
            'BJ_pu':           self._convertir_tipo(partes[12], 'float') if len(partes) > 12 else 0.0,
            'status':          self._convertir_tipo(partes[13], 'int')   if len(partes) > 13 else 1,
            'metodo':          self._convertir_tipo(partes[14], 'int')   if len(partes) > 14 else 1,
            'longitud_km':     self._convertir_tipo(partes[15], 'float') if len(partes) > 15 else 0.0,
        }
        self.lineas.append(ld)

    def _parsear_shunt(self, linea):
        partes = self._parsear_linea_csv(linea)
        if len(partes) < 5:
            return
        sd = {
            'bus_numero': self._convertir_tipo(partes[0], 'int'),
            'id':         self._convertir_tipo(partes[1], 'str')    if len(partes) > 1 else '1',
            'status':     self._convertir_tipo(partes[2], 'int')    if len(partes) > 2 else 1,
            'GL_MW':      self._convertir_tipo(partes[3], 'float')  if len(partes) > 3 else 0.0,
            'BL_MVAR':    self._convertir_tipo(partes[4], 'float')  if len(partes) > 4 else 0.0,
            'GL_pu':      0.0,
            'BL_pu':      0.0,
        }
        sd['GL_pu'] = sd['GL_MW']   / self.base_mva
        sd['BL_pu'] = sd['BL_MVAR'] / self.base_mva
        self.shunts.append(sd)

    # ------------------------------------------------------------------
    # Bloque transformador (2W: 4 lineas, 3W: 5 lineas)
    # ------------------------------------------------------------------

    def parse_transformer_block(self, lineas, i) -> bool:
        def _csv(idx):
            return [p.strip() for p in self._strip_comment(lineas[idx]).split(',')]

        # --- Linea 1 ---
        p1 = _csv(i)
        n1 = len(p1)
        tertiary_bus = self._convertir_tipo(p1[2], 'int') if n1 > 2 else 0
        is_3w        = (tertiary_bus != 0)

        cw = self._convertir_tipo(p1[4], 'int') if n1 > 4 else 1
        cz = self._convertir_tipo(p1[5], 'int') if n1 > 5 else 1
        cm = self._convertir_tipo(p1[6], 'int') if n1 > 6 else 1

        # Clamp a valores validos (archivos con CZ=0 o CM=0 por error de exportacion)
        if cz not in (1, 2, 3): cz = 1
        if cw not in (1, 2, 3): cw = 1
        if cm not in (1, 2):    cm = 1

        tr = {
            'from_bus_index':     self._convertir_tipo(p1[0], 'int')   if n1 > 0  else -1,
            'to_bus_index':       self._convertir_tipo(p1[1], 'int')   if n1 > 1  else -1,
            'tertiary_bus_index': tertiary_bus,
            'ckt_id':             self._convertir_tipo(p1[3], 'str')   if n1 > 3  else '1',
            'CW':  cw,
            'CZ':  cz,
            'CM':  cm,
            'MAG1':  self._convertir_tipo(p1[7], 'float') if n1 > 7  else 0.0,
            'MAG2':  self._convertir_tipo(p1[8], 'float') if n1 > 8  else 0.0,
            'NMETR': self._convertir_tipo(p1[9], 'int')   if n1 > 9  else 2,
            'NAME':  self._convertir_tipo(p1[10], 'str')  if n1 > 10 else '',
            'STAT':  self._convertir_tipo(p1[11], 'int')  if n1 > 11 else 1,
            # v35: VECGRP en campo 12+ (ignorado)
            'is_3w':     is_3w,
            'is_3w_arm': False,
        }

        # --- Linea 2: impedancias (dependen de CZ) ---
        p2 = _csv(i + 1)
        n2 = len(p2)
        R12_raw = self._convertir_tipo(p2[0], 'float') if n2 > 0 else 0.0
        X12_raw = self._convertir_tipo(p2[1], 'float') if n2 > 1 else 0.0
        S12     = self._convertir_tipo(p2[2], 'float') if n2 > 2 else self.base_mva
        if S12 <= 0:
            S12 = self.base_mva

        R12, X12 = self._convertir_impedancia(R12_raw, X12_raw, S12, cz)

        if is_3w:
            R23_raw = self._convertir_tipo(p2[3], 'float') if n2 > 3 else 0.0
            X23_raw = self._convertir_tipo(p2[4], 'float') if n2 > 4 else 0.0
            S23     = self._convertir_tipo(p2[5], 'float') if n2 > 5 else self.base_mva
            R31_raw = self._convertir_tipo(p2[6], 'float') if n2 > 6 else 0.0
            X31_raw = self._convertir_tipo(p2[7], 'float') if n2 > 7 else 0.0
            S31     = self._convertir_tipo(p2[8], 'float') if n2 > 8 else self.base_mva
            if S23 <= 0: S23 = self.base_mva
            if S31 <= 0: S31 = self.base_mva
            R23, X23 = self._convertir_impedancia(R23_raw, X23_raw, S23, cz)
            R31, X31 = self._convertir_impedancia(R31_raw, X31_raw, S31, cz)
        else:
            R23, X23, S23 = 0.0, 0.0, self.base_mva
            R31, X31, S31 = 0.0, 0.0, self.base_mva

        tr.update({
            'R1_2_pu':      R12,
            'X1_2_pu':      X12,
            'SBASE1_2_MVA': S12,
            'R2_3_pu':      R23,
            'X2_3_pu':      X23,
            'SBASE2_3_MVA': S23,
            'R3_1_pu':      R31,
            'X3_1_pu':      X31,
            'SBASE3_1_MVA': S31,
        })

        # --- Linea 3: devanado 1 ---
        p3 = _csv(i + 2)
        n3 = len(p3)
        ra1 = self._convertir_tipo(p3[3], 'float') if n3 > 3 else 0.0
        rb1 = self._convertir_tipo(p3[4], 'float') if n3 > 4 else 0.0
        rc1 = self._convertir_tipo(p3[5], 'float') if n3 > 5 else 0.0
        r1v = [r for r in [ra1, rb1, rc1] if r > 0.0]

        windv1_raw = self._convertir_tipo(p3[0], 'float') if n3 > 0 else 1.0
        nomv1      = self._convertir_tipo(p3[1], 'float') if n3 > 1 else 0.0
        ang1       = self._convertir_tipo(p3[2], 'float') if n3 > 2 else 0.0
        # TAB1 (campo 13), CR1 (14), CX1 (15), CNXA1 (16) - leidos pero no usados
        tr.update({
            'WINDV1':         windv1_raw,
            'NOMV1':          nomv1,
            'ANG1':           ang1,
            'RATA1_MVA':      ra1,
            'RATB1_MVA':      rb1,
            'RATC1_MVA':      rc1,
            'rate_limit_MVA': min(r1v) if r1v else 0.0,
            'COD1':  self._convertir_tipo(p3[6], 'int')   if n3 > 6  else 0,
            'CONT1': self._convertir_tipo(p3[7], 'int')   if n3 > 7  else 0,
            'RMA1':  self._convertir_tipo(p3[8], 'float') if n3 > 8  else 1.5,
            'RMI1':  self._convertir_tipo(p3[9], 'float') if n3 > 9  else 0.51,
            'VMA1':  self._convertir_tipo(p3[10], 'float') if n3 > 10 else 1.1,
            'VMI1':  self._convertir_tipo(p3[11], 'float') if n3 > 11 else 0.9,
            'NTP1':  self._convertir_tipo(p3[12], 'int')   if n3 > 12 else 33,
        })

        # --- Linea 4: devanado 2 ---
        p4 = _csv(i + 3)
        n4 = len(p4)
        ra2 = self._convertir_tipo(p4[3], 'float') if n4 > 3 else 0.0
        rb2 = self._convertir_tipo(p4[4], 'float') if n4 > 4 else 0.0
        rc2 = self._convertir_tipo(p4[5], 'float') if n4 > 5 else 0.0
        r2v = [r for r in [ra2, rb2, rc2] if r > 0.0]

        windv2_raw = self._convertir_tipo(p4[0], 'float') if n4 > 0 else 1.0
        nomv2      = self._convertir_tipo(p4[1], 'float') if n4 > 1 else 0.0
        ang2       = self._convertir_tipo(p4[2], 'float') if n4 > 2 else 0.0
        tr.update({
            'WINDV2':    windv2_raw,
            'NOMV2':     nomv2,
            'ANG2':      ang2,
            'RATA2_MVA': ra2,
            'RATB2_MVA': rb2,
            'RATC2_MVA': rc2,
            'rate_limit2_MVA': min(r2v) if r2v else 0.0,
        })

        # --- Linea 5: devanado 3 (solo TR3W) ---
        if is_3w and i + 4 < len(lineas):
            p5 = _csv(i + 4)
            n5 = len(p5)
            ra3 = self._convertir_tipo(p5[3], 'float') if n5 > 3 else 0.0
            rb3 = self._convertir_tipo(p5[4], 'float') if n5 > 4 else 0.0
            rc3 = self._convertir_tipo(p5[5], 'float') if n5 > 5 else 0.0
            r3v = [r for r in [ra3, rb3, rc3] if r > 0.0]
            windv3_raw = self._convertir_tipo(p5[0], 'float') if n5 > 0 else 1.0
            tr.update({
                'WINDV3':    windv3_raw,
                'NOMV3':     self._convertir_tipo(p5[1], 'float') if n5 > 1 else 0.0,
                'ANG3':      self._convertir_tipo(p5[2], 'float') if n5 > 2 else 0.0,
                'RATA3_MVA': ra3,
                'RATB3_MVA': rb3,
                'RATC3_MVA': rc3,
                'rate_limit3_MVA': min(r3v) if r3v else 0.0,
            })
        else:
            tr.update({
                'WINDV3': 1.0, 'NOMV3': 0.0, 'ANG3': 0.0,
                'RATA3_MVA': 0.0, 'RATB3_MVA': 0.0, 'RATC3_MVA': 0.0,
                'rate_limit3_MVA': 0.0,
            })

        # --- Calcular tap efectivo segun CW ---
        # tap = WINDV1 / WINDV2 (pu off-nominal cuando CW=1)
        # Para CW=2 (kV): tap = WINDV1_kV / WINDV2_kV (conversion simplificada)
        # Para CW=3 (pu en base devanado): tap = WINDV1 * NOMV1 / WINDV2 / NOMV2 (si NOMV > 0)
        windv1 = tr['WINDV1']
        windv2 = tr['WINDV2']

        if cw == 1:
            tap = windv1 / windv2 if abs(windv2) > 1e-10 else windv1
        elif cw == 2:
            # kV reales: ratio de tensiones nominales
            tap = windv1 / windv2 if abs(windv2) > 1e-10 else windv1
        else:  # cw == 3
            n1v = nomv1 if nomv1 > 0 else 1.0
            n2v = nomv2 if nomv2 > 0 else 1.0
            tap = (windv1 * n1v) / (windv2 * n2v) if abs(windv2 * n2v) > 1e-10 else windv1

        if abs(tap) < 1e-10:
            tap = 1.0
        tr['tap'] = tap

        self.transformadores.append(tr)
        return is_3w

    def _convertir_impedancia(self, R_raw, X_raw, S_base, cz):
        """
        Convierte R/X a pu en base del sistema segun modo CZ.
        cz=1: ya en pu sistema (Sbase=base_mva, kV=kV_bus) -> sin cambio
        cz=2: pu en base del devanado (S_base=SBASE1_2) -> escalar por base_mva/S_base
        cz=3: R en kW (perdidas en carga), X en pu devanado -> convertir
        """
        if cz == 1:
            return R_raw, X_raw
        elif cz == 2:
            f = self.base_mva / S_base if S_base > 0 else 1.0
            return R_raw * f, X_raw * f
        else:  # cz == 3
            # R en kW -> pu sistema: (R_kW/1000) / S_base * base_mva / S_base
            # X en pu devanado -> pu sistema: X * base_mva / S_base
            if S_base > 0:
                R_sys = (R_raw / 1000.0 / S_base) * (self.base_mva / S_base)
                X_sys = X_raw * self.base_mva / S_base
            else:
                R_sys, X_sys = R_raw, X_raw
            return R_sys, X_sys

    # ------------------------------------------------------------------
    # Expansion TR3W -> 3 x TR2W + star bus virtual
    # ------------------------------------------------------------------

    def _expandir_tr3w_a_estrella(self):
        star_counter    = 0
        nuevos_buses    = []
        nuevos_trafos   = []
        trafos_a_borrar = []

        for idx, tr in enumerate(self.transformadores):
            if not tr.get('is_3w', False):
                continue

            trafos_a_borrar.append(idx)

            I    = tr['from_bus_index']
            J    = tr['to_bus_index']
            K    = tr['tertiary_bus_index']
            stat = tr.get('STAT', 1)

            R12, X12 = tr['R1_2_pu'], tr['X1_2_pu']
            R23, X23 = tr['R2_3_pu'], tr['X2_3_pu']
            R31, X31 = tr['R3_1_pu'], tr['X3_1_pu']

            R1 = (R12 + R31 - R23) / 2.0
            R2 = (R12 + R23 - R31) / 2.0
            R3 = (R23 + R31 - R12) / 2.0
            X1 = (X12 + X31 - X23) / 2.0
            X2 = (X12 + X23 - X31) / 2.0
            X3 = (X23 + X31 - X12) / 2.0

            if abs(X1) < 1e-10: X1 = 1e-6
            if abs(X2) < 1e-10: X2 = 1e-6
            if abs(X3) < 1e-10: X3 = 1e-6

            star_num = _STAR_BUS_OFFSET + star_counter
            star_counter += 1

            nomv1 = tr.get('NOMV1', 0.0)
            if nomv1 <= 0:
                bus_i = next((b for b in self.buses if b['numero'] == I), None)
                nomv1 = bus_i['V_base_kV'] if bus_i else 1.0

            nuevos_buses.append({
                'numero':    star_num,
                'nombre':    f"STAR_{tr['NAME'][:8]}",
                'V_base_kV': nomv1,
                'tipo': 1, 'area': 1, 'zona': 1, 'ower': 1,
                'V_mag_pu': 1.0, 'V_ang_deg': 0.0,
                'V_max_pu': 1.1, 'V_min_pu': 0.9,
                'V_EVHI_pu': 1.1, 'V_EVLO_pu': 0.9,
                'is_star': True,
            })

            self.star_bus_info[star_num] = {
                'origin_name': tr['NAME'],
                'buses_IJK':   (I, J, K),
                'ckt_id':      tr.get('ckt_id', '1'),
            }

            def _arm(bus_from, bus_to, R, X, windv, tap_val, nomv, ang, ra, rb, rc, label):
                rv = [r for r in [ra, rb, rc] if r > 0.0]
                return {
                    'from_bus_index':     bus_from,
                    'to_bus_index':       bus_to,
                    'tertiary_bus_index': 0,
                    'ckt_id': tr.get('ckt_id', '1'),
                    'CW': 1, 'CZ': 1, 'CM': 1,
                    'MAG1': 0.0, 'MAG2': 0.0, 'NMETR': 2,
                    'NAME':  f"{tr['NAME'][:8]}_{label}",
                    'STAT':  stat,
                    'is_3w':          False,
                    'is_3w_arm':      True,
                    'origin_3w_name': tr['NAME'],
                    'origin_3w_arm':  label,
                    'R1_2_pu':       R,
                    'X1_2_pu':       X,
                    'SBASE1_2_MVA':  self.base_mva,
                    'R2_3_pu': 0.0, 'X2_3_pu': 0.0, 'SBASE2_3_MVA': self.base_mva,
                    'R3_1_pu': 0.0, 'X3_1_pu': 0.0, 'SBASE3_1_MVA': self.base_mva,
                    'WINDV1': windv,  'NOMV1': nomv,  'ANG1': ang,
                    'WINDV2': 1.0,    'NOMV2': 0.0,   'ANG2': 0.0,
                    'WINDV3': 1.0,    'NOMV3': 0.0,   'ANG3': 0.0,
                    'tap': tap_val,
                    'RATA1_MVA': ra, 'RATB1_MVA': rb, 'RATC1_MVA': rc,
                    'RATA2_MVA': 0.0, 'RATB2_MVA': 0.0, 'RATC2_MVA': 0.0,
                    'RATA3_MVA': 0.0, 'RATB3_MVA': 0.0, 'RATC3_MVA': 0.0,
                    'rate_limit_MVA':  min(rv) if rv else 0.0,
                    'rate_limit2_MVA': 0.0,
                    'rate_limit3_MVA': 0.0,
                    'COD1': 0, 'CONT1': 0,
                    'RMA1': 1.1, 'RMI1': 0.9, 'VMA1': 1.1, 'VMI1': 0.9, 'NTP1': 33,
                }

            # tap de cada brazo: WINDV/1.0 (star bus es referencia)
            nuevos_trafos.append(_arm(I, star_num, R1, X1,
                tr.get('WINDV1', 1.0), tr.get('WINDV1', 1.0), nomv1, tr.get('ANG1', 0.0),
                tr.get('RATA1_MVA', 0.0), tr.get('RATB1_MVA', 0.0), tr.get('RATC1_MVA', 0.0), 'W1'))

            nuevos_trafos.append(_arm(J, star_num, R2, X2,
                tr.get('WINDV2', 1.0), tr.get('WINDV2', 1.0), tr.get('NOMV2', 0.0), tr.get('ANG2', 0.0),
                tr.get('RATA2_MVA', 0.0), tr.get('RATB2_MVA', 0.0), tr.get('RATC2_MVA', 0.0), 'W2'))

            nuevos_trafos.append(_arm(K, star_num, R3, X3,
                tr.get('WINDV3', 1.0), tr.get('WINDV3', 1.0), tr.get('NOMV3', 0.0), tr.get('ANG3', 0.0),
                tr.get('RATA3_MVA', 0.0), tr.get('RATB3_MVA', 0.0), tr.get('RATC3_MVA', 0.0), 'W3'))

        for idx in sorted(trafos_a_borrar, reverse=True):
            del self.transformadores[idx]

        self.transformadores.extend(nuevos_trafos)
        self.buses.extend(nuevos_buses)

        n3w = len(trafos_a_borrar)
        if n3w:
            print(f"  TR3W expandidos: {n3w} -> {n3w * 3} brazos sinteticos + {n3w} star buses")

    # ------------------------------------------------------------------
    # Salida
    # ------------------------------------------------------------------

    def obtener_dataframes(self):
        return {
            'base_MVA':        self.base_mva,
            'frecuencia_Hz':   self.frecuencia,
            'version':         self.version,
            'buses':           pd.DataFrame(self.buses)           if self.buses           else None,
            'cargas':          pd.DataFrame(self.cargas)          if self.cargas          else None,
            'generadores':     pd.DataFrame(self.generadores)     if self.generadores     else None,
            'lineas':          pd.DataFrame(self.lineas)          if self.lineas          else None,
            'transformadores': pd.DataFrame(self.transformadores) if self.transformadores else None,
            'shunts':          pd.DataFrame(self.shunts)          if self.shunts          else None,
            'star_bus_info':   self.star_bus_info,
        }
