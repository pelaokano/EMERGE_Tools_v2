# EMERGE Tools

Power systems analysis platform for distribution networks. Built for the CIRCE EMERGE project.

## Features

- **Hosting Capacity** — determines the maximum distributed generation that can be connected at each bus without violating voltage or loading limits
- **Optimal Storage Placement** — evaluates candidate buses for BESS installation using a composite index (losses, loading, voltage deviation) and compares against the base case
- **RAW ↔ Excel Converter** — bidirectional conversion between PSS/E `.raw` models and Excel, with model validation (isolated buses, zero-impedance branches, invalid references)
- **Network Viewer** — interactive graph visualization of the network with branch loading color-coding
- **Profile Generator** — creates 24-hour CSV profiles for generators, loads and BESS with configurable shapes (Solar PV, Residential, Wind, etc.)
- **Embedded Charts** — Loading, Loss and Voltage plots per bus after each calculation
- **Best Result Popup** — automatic recommendation of the optimal bus after each calculation

## Requirements

- Python 3.10 or higher
- Windows / Linux / macOS

## Installation

```bash
git clone https://github.com/your-username/emerge_tools.git
cd emerge_tools
pip install -r requirements.txt
```

## Usage

### Run from source

```bash
python main.py
```

### Run with Windows executable

Double-click `EmergeTools.exe` (see [Building the executable](#building-the-executable)).

## Project structure

```
emerge_tools/
├── main.py                              # Entry point
├── gui_emerge_v2.py                     # Main GUI (tkinter)
├── raw_excel_converter.py               # RAW <-> Excel converter
├── pf_adapter/
│   └── pf_adapter.py                    # Unified power flow interface
├── pf_runner/
│   └── pf_solver/
│       ├── raw_parser_v5.py             # PSS/E RAW parser
│       ├── ac_power_flow_v5.py          # Newton-Raphson AC solver
│       ├── dc_power_flow_v5.py          # DC power flow solver
│       ├── datos_v5.py                  # Network data structures
│       └── island_filter_v2.py          # Island detection
├── Hosting_Capacity_Tool/
│   └── hosting_capacity_tool_v2.py
├── Optimal_Storage_Placement_Tool/
│   └── storage_tools_v2.py
├── examples/
│   └── mozambique.raw                   # Example network model
├── requirements.txt
├── emerge_tools.spec                    # PyInstaller build spec
└── build_exe.bat                        # Windows build script
```

## CSV Profile Format

### Generators and Loads
One column per element (named by internal bus ID), one row per hour:

```
2_1,4_1,7_1
15.2,8.5,22.1
15.0,8.3,21.9
...
```

### BESS
Single column `p_bess`, positive = discharge, negative = charge:

```
p_bess
-20.0
-20.0
20.0
...
```

## Non-convergence handling

When a power flow does not converge, the calculation continues and the event is logged to the `convergence_errors` table in the results SQLite database. The Charts tab marks non-converged points with a red `×` marker (HC) or a red dashed vertical line (OSP).

## Building the executable

Requires Python and PyInstaller installed on a Windows machine.

```bat
build_exe.bat
```

Output: `dist\EmergeTools.exe` — single self-contained executable, no installation needed.

## Dependencies

| Package | Version |
|---------|---------|
| matplotlib | 3.10.8 |
| numpy | 2.2.6 |
| pandas | 2.3.3 |
| openpyxl | 3.1.5 |
| scipy | 1.15.3 |
| networkx | latest |
| rich | 15.0.0 |
| tqdm | 4.67.3 |

## License

MIT License. See `LICENSE` for details.
