# EMERGE Tools — Tutorial Video Script
# Instrucciones en español / Texto en pantalla en inglés

---

## ESCENA 0 — Intro

**Acción:** Mostrar pantalla en negro o el logo de EMERGE Tools.

**Texto en pantalla:**
> EMERGE Tools
> Power Systems Analysis — Open Source
> Full Tutorial: Installation and Usage

**Duración sugerida:** 3 segundos

---

## PARTE 1 — VIRTUAL ENVIRONMENT AND INSTALLATION

---

### ESCENA 1 — Abrir terminal

**Acción:** Abrir Windows Terminal o PowerShell en la carpeta del proyecto (EMERGE_Tools).

**Texto en pantalla:**
> Step 1: Open a terminal inside the project folder

---

### ESCENA 2 — Crear entorno virtual

**Acción:** Escribir y ejecutar el comando. Se crea la carpeta `venv`.

**Texto en pantalla:**
> Create a Python virtual environment
> python -m venv venv

---

### ESCENA 3 — Activar entorno virtual

**Acción:** Ejecutar el comando de activación. El prompt cambia a `(venv)`.

**Texto en pantalla:**
> Activate the virtual environment
> venv\Scripts\activate
> The prompt changes to (venv)

---

### ESCENA 4 — Instalar dependencias

**Acción:** Ejecutar pip install. Se descargan e instalan matplotlib, numpy, scipy, pandas, openpyxl, networkx, rich, tqdm.

**Texto en pantalla:**
> Install all required libraries
> pip install -r requirements.txt
> This may take 1–2 minutes

---

### ESCENA 5 — Ejecutar la aplicación

**Acción:** Escribir y ejecutar `python main.py`. La ventana de EMERGE Tools se abre.

**Texto en pantalla:**
> Launch the application
> python main.py

---

## PARTE 2 — MAIN INTERFACE

---

### ESCENA 6 — Vista general de la interfaz

**Acción:** Mostrar la ventana completa con las 5 pestañas visibles en la parte superior.

**Texto en pantalla:**
> EMERGE Tools has 5 independent modules
> Each tab is a separate analysis tool

---

## PARTE 3 — TAB 1: CONVERTER

---

### ESCENA 7 — Abrir pestaña Converter

**Acción:** Hacer clic en la pestaña "Converter".

**Texto en pantalla:**
> Tab 1: Converter
> Convert power network files between RAW (PSS/E) and Excel formats

---

### ESCENA 8 — Seleccionar archivo RAW de entrada

**Acción:** Hacer clic en "…" junto a "Input .raw" y seleccionar `mozambique.raw` desde la carpeta examples.

**Texto en pantalla:**
> Select the input .raw file
> Example file included: mozambique.raw

---

### ESCENA 9 — Seleccionar ruta de salida Excel

**Acción:** Hacer clic en "…" junto a "Output .xlsx" y escribir `mozambique.xlsx` como nombre de salida.

**Texto en pantalla:**
> Choose the output path for the Excel file

---

### ESCENA 10 — Ejecutar conversión RAW → Excel

**Acción:** Hacer clic en "Convert RAW → Excel". El log muestra mensajes y termina con "Conversion OK".

**Texto en pantalla:**
> Click Convert RAW → Excel
> The log shows warnings and errors if any are found
> Output Excel contains one sheet per element type:
> BUSES, LOADS, GENERATORS, BRANCHES, TRANSFORMERS

---

### ESCENA 11 — Configurar conversión Excel → RAW

**Acción:** En la sección "Excel → RAW", cargar el archivo Excel generado como entrada y definir la ruta del archivo `.raw` de salida.

**Texto en pantalla:**
> Convert back from Excel to RAW format
> Useful for editing the network in Excel
> and returning to simulation

---

### ESCENA 12 — Ejecutar conversión Excel → RAW

**Acción:** Hacer clic en "Convert Excel → RAW". El log muestra "Conversion OK".

**Texto en pantalla:**
> The output .raw file is compatible with PSS/E
> and with all EMERGE calculation tools

---

## PARTE 4 — TAB 2: HOSTING CAPACITY

---

### ESCENA 13 — Abrir pestaña Hosting Capacity

**Acción:** Hacer clic en la pestaña "Hosting Capacity".

**Texto en pantalla:**
> Tab 2: Hosting Capacity
> Calculates the maximum generation that can be connected
> to each bus without violating voltage or loading limits

---

### ESCENA 14 — Seleccionar modelo RAW

**Acción:** Hacer clic en "…" junto a "Model .raw" y seleccionar `mozambique.raw`.

**Texto en pantalla:**
> Select the .raw network model file

---

### ESCENA 15 — Configurar parámetros del barrido

**Acción:** Ajustar los parámetros:
- Power down: 0
- Power up: 100
- Power step: 10
- PF type: AC
- Hours: 0

**Texto en pantalla:**
> Configure the power sweep range
> Power down → Power up in increments of Power step (MW)
> Hours: profile hours to evaluate (0 = base case hour)
> PF type: AC for full AC power flow, DC for linear approximation

---

### ESCENA 16 — Cargar buses

**Acción:** Hacer clic en "Load model & buses". La lista de buses se llena con los nombres de las barras.

**Texto en pantalla:**
> Load model & buses reads all buses from the network
> You can select a subset or evaluate all buses

---

### ESCENA 17 — Generar perfiles planos

**Acción:** Hacer clic en "Generate flat profiles from model". Los campos Gen. profile y Load profile se rellenan automáticamente.

**Texto en pantalla:**
> Generate flat profiles creates constant CSV profiles
> based on the base-case values from the model
> Gen. profile and Load profile are filled automatically

---

### ESCENA 18 — Seleccionar buses y ejecutar

**Acción:** Hacer clic en "Select all" y luego en "Run Hosting Capacity". La barra de progreso comienza a moverse.

**Texto en pantalla:**
> Select the buses to evaluate
> Click Run Hosting Capacity to start
> A power flow is solved for each power step and hour

---

### ESCENA 19 — Resultados en tabla

**Acción:** Esperar a que termine el cálculo. La tabla Results se llena con Bus, HC (MW), Hour.

**Texto en pantalla:**
> Results table: Hosting Capacity per bus
> HC (MW): maximum generation before a limit is violated
> Hour: critical hour where the limit is first reached

---

### ESCENA 20 — Popup Best Result

**Acción:** El popup "Best Result" aparece automáticamente al terminar el cálculo.

**Texto en pantalla:**
> Best Result popup: bus with the highest hosting capacity
> Shows the recommended bus for new generation connection
> Percentage improvement vs. average across all buses

---

### ESCENA 21 — Pestaña Charts

**Acción:** Hacer clic en la pestaña "Charts" en el panel derecho y luego en "Generate Charts".

**Texto en pantalla:**
> Charts tab: loading, losses, and voltage profiles per bus and hour
> Generated from the results database after the calculation

---

### ESCENA 22 — Exportar a Excel

**Acción:** Hacer clic en "Export to Excel" y guardar el archivo.

**Texto en pantalla:**
> Export to Excel saves the results table
> for further analysis or reporting

---

## PARTE 5 — TAB 3: STORAGE PLACEMENT

---

### ESCENA 23 — Abrir pestaña Storage Placement

**Acción:** Hacer clic en la pestaña "Storage Placement".

**Texto en pantalla:**
> Tab 3: Optimal Storage Placement
> Evaluates the impact of connecting a BESS at each candidate bus
> Objective: reduce losses, improve loading and voltage

---

### ESCENA 24 — Configurar modelo y parámetros

**Acción:** Seleccionar `mozambique.raw`. Ajustar:
- PF type: AC
- Period (hours): 24
- BESS nom. P (MW): 20

**Texto en pantalla:**
> Select the network model
> Period: number of hours to simulate (24 = one full day)
> BESS nom. P: nominal power of the battery in MW

---

### ESCENA 25 — Cargar buses y generar perfiles

**Acción:** Hacer clic en "Load model & buses" y luego "Generate flat profiles from model".

**Texto en pantalla:**
> Three profiles are generated: generators, loads, and BESS
> The BESS profile defines the hourly injection or absorption schedule

---

### ESCENA 26 — Ejecutar OSP

**Acción:** Hacer clic en "Select all" y luego en "Run Storage Placement". La barra de progreso se activa.

**Texto en pantalla:**
> The tool simulates the BESS connected at each candidate bus
> over the full simulation period
> Results are compared against a base case without storage

---

### ESCENA 27 — Resultados y Best Placement

**Acción:** Esperar a que termine. La tabla se llena con Bus, Avg Loss, Avg Loading, Avg Vm. El popup "Best Placement" aparece automáticamente.

**Texto en pantalla:**
> Results: average metrics per bus with BESS connected
> Best Placement: bus with the lowest composite index
> Index = 50% losses + 30% loading + 20% voltage deviation

---

### ESCENA 28 — Interpretar el popup OSP

**Acción:** Observar los valores del popup: bus recomendado, pérdidas, cargabilidad, tensión, índice compuesto y mejoras porcentuales.

**Texto en pantalla:**
> The popup shows improvement vs. the base case without BESS
> Loss reduction, loading improvement, voltage improvement
> Higher percentage = greater benefit of placing the battery there

---

## PARTE 6 — TAB 4: NETWORK VIEWER

---

### ESCENA 29 — Abrir Network Viewer

**Acción:** Hacer clic en la pestaña "Network Viewer".

**Texto en pantalla:**
> Tab 4: Network Viewer
> Visual diagram of the network topology
> Branch colors indicate loading level

---

### ESCENA 30 — Cargar y dibujar la red

**Acción:** Hacer clic en "…", seleccionar `mozambique.raw`, seleccionar layout "kamada_kawai" y hacer clic en "Load & Draw".

**Texto en pantalla:**
> Select the model and click Load & Draw
> A DC power flow is solved internally to compute branch loading

---

### ESCENA 31 — Interpretar el diagrama

**Acción:** Observar el gráfico de la red con ramas coloreadas y nodos con gradiente de color.

**Texto en pantalla:**
> Green: loading < 50%   |   Yellow: 50–70%
> Orange: 70–90%         |   Red: > 90%
> Node color: base voltage level (plasma color scale)

---

### ESCENA 32 — Cambiar layout y etiquetas

**Acción:** Seleccionar "spring" en el combobox, activar el checkbox "Labels" y hacer clic en "Load & Draw".

**Texto en pantalla:**
> Available layouts: kamada_kawai, spring, spectral, circular
> Enable Labels to display bus names on the diagram

---

## PARTE 7 — TAB 5: PROFILE GENERATOR

---

### ESCENA 33 — Abrir Profile Generator

**Acción:** Hacer clic en la pestaña "Profile Generator".

**Texto en pantalla:**
> Tab 5: Profile Generator
> Creates hourly CSV profiles for generators, loads, and BESS
> Used as input in Hosting Capacity and Storage Placement

---

### ESCENA 34 — Cargar modelo

**Acción:** Seleccionar `mozambique.raw` y hacer clic en "Load model".

**Texto en pantalla:**
> Load the model so profiles are scaled
> to the nominal power of each element

---

### ESCENA 35 — Configurar perfil de generadores

**Acción:** En "Generator Profile", seleccionar shape "Solar PV" y variation 5%.

**Texto en pantalla:**
> Generator Profile: hourly generation shape
> Shapes: Flat, Thermal, Hydro, Solar PV, Wind
> Variation (%): random noise added to each hour

---

### ESCENA 36 — Configurar perfil de cargas

**Acción:** En "Load Profile", seleccionar shape "Residential" y variation 8%.

**Texto en pantalla:**
> Load Profile: hourly demand shape
> Shapes: Flat, Residential, Industrial, Commercial, Rural

---

### ESCENA 37 — Configurar perfil BESS

**Acción:** En "BESS Profile", seleccionar "Charge night / Discharge day" y Nom. P = 20 MW.

**Texto en pantalla:**
> BESS Profile: battery operation pattern
> Charge night / Discharge day: charges at night, discharges during the day
> Nominal power scales the normalized profile

---

### ESCENA 38 — Vista previa en tiempo real

**Acción:** Cambiar el shape de cualquier perfil y observar cómo el panel derecho se actualiza instantáneamente.

**Texto en pantalla:**
> The right panel shows a live preview of all three profiles
> Updates in real time as you change shape or variation

---

### ESCENA 39 — Generar archivos CSV

**Acción:** Hacer clic en "…" junto a "Output folder", seleccionar una carpeta y hacer clic en "Generate CSV profiles".

**Texto en pantalla:**
> Select the output folder and click Generate CSV profiles
> Three files are created:
> profile_generators.csv, profile_loads.csv, profile_battery.csv

---

### ESCENA 40 — Usar los perfiles en HC u OSP

**Acción:** Ir a la pestaña Hosting Capacity o Storage Placement y cargar los CSV generados en los campos de perfil correspondientes.

**Texto en pantalla:**
> Load the generated CSV files in Hosting Capacity
> or Storage Placement for time-varying simulations
> This enables realistic hourly analysis

---

## PARTE 8 — STANDALONE EXECUTABLE

---

### ESCENA 41 — Usar el ejecutable .exe

**Acción:** Mostrar el archivo `EmergeTools.exe` en el explorador de Windows y hacer doble clic para abrirlo.

**Texto en pantalla:**
> Alternative: use the standalone EmergeTools.exe
> No Python or library installation required
> Just download and run

---

## ESCENA FINAL — Cierre

**Acción:** Mostrar la aplicación abierta o el logo de EMERGE.

**Texto en pantalla:**
> EMERGE Tools — Open Source
> Source code available on GitHub
> Requires Python 3.10+ and libraries listed in requirements.txt

---

## RESUMEN DE TIEMPOS SUGERIDOS

| Sección                  | Duración estimada |
|--------------------------|-------------------|
| Intro                    | 0:03              |
| Instalación (Esc 1–5)    | 1:30              |
| Vista general            | 0:15              |
| Converter (Esc 7–12)     | 1:30              |
| Hosting Capacity (13–22) | 3:00              |
| Storage Placement (23–28)| 2:30              |
| Network Viewer (29–32)   | 1:00              |
| Profile Generator (33–40)| 1:30              |
| Ejecutable + Cierre      | 0:30              |
| **Total**                | **~11:45**        |

---

## NOTAS PARA CLIPCHAMP

- Colocar el texto en la **parte inferior** (estilo subtítulo) para no tapar la GUI.
- Usar fondo semitransparente oscuro detrás del texto para legibilidad.
- Agregar un título de sección más grande y centrado al inicio de cada pestaña.
- Para señalar botones específicos, usar una imagen PNG de flecha superpuesta o el efecto de zoom de Clipchamp.
- Cortar los segundos donde la barra de progreso está corriendo y no ocurre nada visible; reemplazar con un corte directo al resultado final.
- Separar con una pantalla negra de 1 segundo entre cada parte principal.
