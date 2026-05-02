"""
main.py -- Entry point for EMERGE Tools
Handles both normal execution and PyInstaller --onefile packaging.
"""
import sys
import io
import pathlib

# PyInstaller --console=False sets stdout/stderr to None (no terminal).
# tqdm, rich and other libs crash if they try to write to None.
# Redirect both to a silent buffer before importing anything else.
if getattr(sys, 'frozen', False):
    if sys.stdout is None:
        sys.stdout = io.StringIO()
    if sys.stderr is None:
        sys.stderr = io.StringIO()

# PyInstaller sets sys.frozen = True and extracts files to sys._MEIPASS
if getattr(sys, 'frozen', False):
    _BASE = pathlib.Path(sys._MEIPASS)
else:
    _BASE = pathlib.Path(__file__).parent.resolve()

for _sub in ['pf_runner/pf_solver', 'pf_adapter',
             'Hosting_Capacity_Tool', 'Optimal_Storage_Placement_Tool']:
    _p = str(_BASE / _sub)
    if _p not in sys.path:
        sys.path.insert(0, _p)

if str(_BASE) not in sys.path:
    sys.path.insert(0, str(_BASE))

from gui_emerge_v2 import EmergeApp

if __name__ == '__main__':
    app = EmergeApp()
    app.mainloop()
