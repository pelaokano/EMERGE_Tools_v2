"""
gui_emerge_v2.py  —  Emerge Tools  (English, large fonts, scrollable panels)
"""
import contextlib, io, os, pathlib, queue, sys, tempfile, threading, tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk

_HERE      = pathlib.Path(__file__).parent.resolve()
for _p in [_HERE/'pf_runner'/'pf_solver', _HERE/'pf_adapter',
           _HERE/'Hosting_Capacity_Tool', _HERE/'Optimal_Storage_Placement_Tool']:
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

try:
    import networkx as nx, matplotlib
    matplotlib.use('TkAgg')
    import matplotlib.pyplot as plt, matplotlib.cm as cm
    from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
    _NET_OK = True
except ImportError:
    _NET_OK = False

# ---------------------------------------------------------------------------
PAD       = 8
FONT_UI   = ('Segoe UI', 11)
FONT_BOLD = ('Segoe UI', 11, 'bold')
FONT_HEAD = ('Segoe UI', 13, 'bold')
FONT_MONO = ('Consolas', 10)
FONT_SM   = ('Segoe UI', 9)

C_BG  = '#f0f2f5'; C_PANEL = '#ffffff'; C_HEADER = '#1e293b'
C_ACC = '#2563eb'; C_OK    = '#16a34a'; C_WARN   = '#d97706'
C_ERR = '#dc2626'; C_PURP  = '#7c3aed'; C_MUTED  = '#64748b'


# ---------------------------------------------------------------------------
# Scrollable frame helper
# ---------------------------------------------------------------------------
class _ScrollFrame(tk.Frame):
    """A frame whose content is inside a scrollable canvas."""
    def __init__(self, parent, bg=C_PANEL, width=0, **kw):
        super().__init__(parent, bg=bg, **kw)
        self._canvas = tk.Canvas(self, bg=bg, highlightthickness=0,
                                 width=width or 1)
        self._sb     = ttk.Scrollbar(self, orient='vertical',
                                     command=self._canvas.yview)
        self._canvas.configure(yscrollcommand=self._sb.set)
        self._canvas.pack(side='left', fill='both', expand=True)
        self._sb.pack(side='right', fill='y')
        self.inner = tk.Frame(self._canvas, bg=bg)
        self._win_id = self._canvas.create_window(
            (0, 0), window=self.inner, anchor='nw')
        self.inner.bind('<Configure>', self._on_configure)
        self._canvas.bind('<Configure>', self._on_canvas_resize)
        self._canvas.bind('<Enter>',  self._bind_scroll)
        self._canvas.bind('<Leave>',  self._unbind_scroll)

    def _on_configure(self, _e):
        self._canvas.configure(scrollregion=self._canvas.bbox('all'))

    def _on_canvas_resize(self, e):
        self._canvas.itemconfig(self._win_id, width=e.width)

    def _bind_scroll(self, _e):
        self._canvas.bind_all('<MouseWheel>', self._on_mousewheel)

    def _unbind_scroll(self, _e):
        self._canvas.unbind_all('<MouseWheel>')

    def _on_mousewheel(self, e):
        self._canvas.yview_scroll(int(-1 * (e.delta / 120)), 'units')


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
class _QStream:
    def __init__(self, q, tag):
        self._q, self._tag = q, tag
    def write(self, t):
        if t and t.strip():
            self._q.put((self._tag, t.rstrip(), 'info'))
    def flush(self): pass


def _log_widget(parent):
    st = scrolledtext.ScrolledText(parent, font=FONT_MONO, height=9,
                                   bg='#0f172a', fg='#e2e8f0',
                                   insertbackground='white', relief='flat')
    for tag, fg in [('ok','#4ade80'),('warn','#fbbf24'),
                    ('err','#f87171'),('info','#93c5fd')]:
        st.tag_config(tag, foreground=fg)
    return st


def _log(w, text, tag='info'):
    w.config(state='normal')
    w.insert('end', text + '\n', tag)
    w.see('end')
    w.config(state='disabled')


def _section(parent, title, color):
    outer = ttk.Frame(parent)
    tk.Frame(outer, bg=color, height=4).pack(fill='x')
    tk.Label(outer, text=title, font=FONT_BOLD, bg=C_PANEL, fg=color
             ).pack(anchor='w', padx=PAD, pady=(4, 2))
    inner = tk.Frame(outer, bg=C_PANEL)
    inner.pack(fill='both', expand=True, padx=PAD, pady=(0, PAD))
    return outer, inner


def _file_row(parent, label, var, mode='open', ftypes=None, row=0):
    ftypes = ftypes or [('All','*.*')]
    ttk.Label(parent, text=label, font=FONT_UI).grid(
        row=row, column=0, sticky='w', padx=(0, PAD), pady=3)
    ttk.Entry(parent, textvariable=var, width=36).grid(
        row=row, column=1, sticky='ew', pady=3)
    def _pick():
        p = (filedialog.askopenfilename(filetypes=ftypes) if mode == 'open'
             else filedialog.asksaveasfilename(
                 filetypes=ftypes, defaultextension=ftypes[0][1].lstrip('*')))
        if p: var.set(p)
    ttk.Button(parent, text='…', width=3, command=_pick).grid(
        row=row, column=2, padx=(4, 0), pady=3)
    parent.columnconfigure(1, weight=1)


def _gen_flat_profiles(model, period, outdir):
    import pandas as pd
    gp = lp = None
    try:
        gens  = model.get_generators()
        loads = model.get_loads()
        if gens:
            gp = str(pathlib.Path(outdir)/'default_gen_profile.csv')
            pd.DataFrame({g.name: [float(g.P)]*period for g in gens}
                         ).to_csv(gp, index=False)
        if loads:
            lp = str(pathlib.Path(outdir)/'default_load_profile.csv')
            pd.DataFrame({ld.name: [float(ld.P)]*period for ld in loads}
                         ).to_csv(lp, index=False)
    except Exception:
        pass
    return gp, lp


def _gen_flat_bess(period, p_nom, outdir):
    import pandas as pd
    bp = str(pathlib.Path(outdir)/'default_bess_profile.csv')
    pd.DataFrame({'p_bess': [float(p_nom)]*period}).to_csv(bp, index=False)
    return bp


# ===========================================================================
# TAB 1  —  Converter
# ===========================================================================
class ConverterTab(ttk.Frame):
    def __init__(self, nb, app):
        super().__init__(nb); self.app = app; self._build()

    def _build(self):
        self.columnconfigure(0, weight=1)
        sec1, f1 = _section(self, 'RAW  →  Excel', C_ACC)
        sec1.grid(row=0, column=0, sticky='ew', padx=PAD, pady=(PAD, 4))
        self.v_ri = tk.StringVar(); self.v_xo = tk.StringVar()
        _file_row(f1, 'Input .raw  :', self.v_ri, 'open',
                  [('PSS/E RAW','*.raw'),('All','*.*')], 0)
        _file_row(f1, 'Output .xlsx:', self.v_xo, 'save',
                  [('Excel','*.xlsx')], 1)
        ttk.Button(f1, text='Convert  RAW → Excel',
                   command=self._to_excel).grid(
                   row=2, column=0, columnspan=3, pady=(8,2))

        sec2, f2 = _section(self, 'Excel  →  RAW', C_OK)
        sec2.grid(row=1, column=0, sticky='ew', padx=PAD, pady=4)
        self.v_xi = tk.StringVar(); self.v_ro = tk.StringVar()
        _file_row(f2, 'Input .xlsx :', self.v_xi, 'open',
                  [('Excel','*.xlsx')], 0)
        _file_row(f2, 'Output .raw :', self.v_ro, 'save',
                  [('PSS/E RAW','*.raw')], 1)
        ttk.Button(f2, text='Convert  Excel → RAW',
                   command=self._to_raw).grid(
                   row=2, column=0, columnspan=3, pady=(8,2))

        tk.Label(self, text='Log', font=FONT_BOLD, bg=C_BG
                 ).grid(row=2, column=0, sticky='w', padx=PAD+4)
        self.log = _log_widget(self)
        self.log.grid(row=3, column=0, sticky='nsew', padx=PAD, pady=(0,PAD))
        self.rowconfigure(3, weight=1)

    def _to_excel(self):
        r, x = self.v_ri.get().strip(), self.v_xo.get().strip()
        if not r or not x:
            messagebox.showwarning('Missing files','Select input RAW and output path.'); return
        self._run(lambda: self._exec_r2x(r, x))

    def _to_raw(self):
        x, r = self.v_xi.get().strip(), self.v_ro.get().strip()
        if not x or not r:
            messagebox.showwarning('Missing files','Select input Excel and output path.'); return
        self._run(lambda: self._exec_x2r(x, r))

    def _exec_r2x(self, r, x):
        from raw_excel_converter import raw_to_excel
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            issues = raw_to_excel(r, x)
        self.app.queue.put(('conv_log', f'Saved: {x}', 'ok'))
        for level, msg in (issues or []):
            tag = 'warn' if level == 'warn' else 'err'
            self.app.queue.put(('conv_log', f'[{"WARNING" if level=="warn" else "ERROR"}] {msg}', tag))
        if not any(l == 'error' for l, _ in (issues or [])):
            self.app.queue.put(('conv_summary', issues or []))

    def _exec_x2r(self, x, r):
        from raw_excel_converter import excel_to_raw
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            issues = excel_to_raw(x, r)
        self.app.queue.put(('conv_log', f'Saved: {r}', 'ok'))
        for level, msg in (issues or []):
            tag = 'warn' if level == 'warn' else 'err'
            self.app.queue.put(('conv_log', f'[{"WARNING" if level=="warn" else "ERROR"}] {msg}', tag))

    def _run(self, fn):
        _log(self.log, 'Processing…', 'info')
        self.app.set_status('Converting…', C_ACC)
        def worker():
            try: fn()
            except Exception as e:
                self.app.queue.put(('conv_log', f'ERROR: {e}', 'err'))
                self.app.queue.put(('status', f'Error: {e}', C_ERR))
            else:
                self.app.queue.put(('status', 'Conversion complete.', C_OK))
        threading.Thread(target=worker, daemon=True).start()

    def handle_queue(self, msg):
        if msg[0] == 'conv_log':
            _log(self.log, msg[1], msg[2])
        elif msg[0] == 'conv_summary':
            issues = msg[1]
            warns  = [m for l, m in issues if l == 'warn']
            if warns:
                _log(self.log, f'Conversion OK — {len(warns)} warning(s). Check log.', 'warn')
            else:
                _log(self.log, 'Conversion OK — no warnings found.', 'ok')


# ===========================================================================
# TAB 2  —  Hosting Capacity
# ===========================================================================
class HostingTab(ttk.Frame):
    def __init__(self, nb, app):
        super().__init__(nb)
        self.app = app; self._running = False
        self._model = None; self._tmpdir = None
        self._db_path = None
        self._build()

    def _build(self):
        self.columnconfigure(0, weight=0, minsize=380)
        self.columnconfigure(1, weight=1)
        self.rowconfigure(0, weight=1)

        # ---- scrollable left panel ----
        sf = _ScrollFrame(self, bg=C_PANEL)
        sf.grid(row=0, column=0, sticky='nsew', padx=(PAD,4), pady=PAD)
        lf = sf.inner   # pack widgets into lf

        tk.Label(lf, text='Parameters', font=FONT_HEAD,
                 bg=C_PANEL, fg=C_OK).pack(anchor='w', padx=PAD, pady=(PAD,4))

        frm = tk.Frame(lf, bg=C_PANEL); frm.pack(fill='x', padx=PAD)
        frm.columnconfigure(1, weight=1)

        def row(lbl, w, r):
            tk.Label(frm, text=lbl, font=FONT_UI, bg=C_PANEL, anchor='w'
                     ).grid(row=r, column=0, sticky='w', pady=2)
            w.grid(row=r, column=1, sticky='ew', pady=2, padx=(6,0))

        self.v_model   = tk.StringVar()
        self.v_pdown   = tk.IntVar(value=0)
        self.v_pup     = tk.IntVar(value=100)
        self.v_pstep   = tk.IntVar(value=10)
        self.v_type_pf = tk.StringVar(value='AC')
        self.v_hours   = tk.StringVar(value='0')
        self.v_gp      = tk.StringVar()
        self.v_lp      = tk.StringVar()

        row('Model .raw', ttk.Entry(frm, textvariable=self.v_model, width=18), 0)
        ttk.Button(frm, text='…', width=3,
                   command=lambda: self._pick_raw(self.v_model)
                   ).grid(row=0, column=2, padx=(2,0))
        row('Power down (MW)', ttk.Spinbox(frm, from_=0, to=9999,
            textvariable=self.v_pdown, width=8), 1)
        row('Power up (MW)',   ttk.Spinbox(frm, from_=1, to=9999,
            textvariable=self.v_pup, width=8), 2)
        row('Power step (MW)', ttk.Spinbox(frm, from_=1, to=999,
            textvariable=self.v_pstep, width=8), 3)
        pff = tk.Frame(frm, bg=C_PANEL)
        ttk.Radiobutton(pff, text='AC', variable=self.v_type_pf, value='AC').pack(side='left')
        ttk.Radiobutton(pff, text='DC', variable=self.v_type_pf, value='DC').pack(side='left', padx=8)
        row('PF type', pff, 4)
        row('Hours (comma)', ttk.Entry(frm, textvariable=self.v_hours, width=12), 5)
        row('Gen. profile', ttk.Entry(frm, textvariable=self.v_gp, width=18), 6)
        ttk.Button(frm, text='…', width=3,
                   command=lambda: self._pick_csv(self.v_gp)
                   ).grid(row=6, column=2, padx=(2,0))
        row('Load profile', ttk.Entry(frm, textvariable=self.v_lp, width=18), 7)
        ttk.Button(frm, text='…', width=3,
                   command=lambda: self._pick_csv(self.v_lp)
                   ).grid(row=7, column=2, padx=(2,0))

        tk.Label(lf, text='Empty profiles → constant base-case values.',
                 font=FONT_SM, bg=C_PANEL, fg=C_MUTED).pack(anchor='w', padx=PAD, pady=(2,0))
        ttk.Separator(lf, orient='horizontal').pack(fill='x', padx=PAD, pady=6)

        ttk.Button(lf, text='Load model & buses',
                   command=self._load_buses).pack(fill='x', padx=PAD, pady=2)
        self.btn_prof = ttk.Button(lf, text='Generate flat profiles from model',
                                   command=self._gen_profiles, state='disabled')
        self.btn_prof.pack(fill='x', padx=PAD, pady=2)

        ttk.Separator(lf, orient='horizontal').pack(fill='x', padx=PAD, pady=6)
        tk.Label(lf, text='Buses to evaluate', font=FONT_BOLD,
                 bg=C_PANEL).pack(anchor='w', padx=PAD, pady=(0,2))

        lbf = tk.Frame(lf, bg=C_PANEL); lbf.pack(fill='x', padx=PAD)
        self.bus_lb = tk.Listbox(lbf, selectmode='extended', font=FONT_MONO,
                                 height=6, exportselection=False)
        sb = ttk.Scrollbar(lbf, orient='vertical', command=self.bus_lb.yview)
        self.bus_lb.config(yscrollcommand=sb.set)
        self.bus_lb.pack(side='left', fill='both', expand=True)
        sb.pack(side='right', fill='y')

        ttk.Button(lf, text='Select all',
                   command=lambda: self.bus_lb.select_set(0,'end')
                   ).pack(fill='x', padx=PAD, pady=2)

        self.btn_run = ttk.Button(lf, text='▶  Run Hosting Capacity',
                                  command=self._run)
        self.btn_run.pack(fill='x', padx=PAD, pady=(8,4))
        self.pbar = ttk.Progressbar(lf, mode='indeterminate')
        self.pbar.pack(fill='x', padx=PAD, pady=(0,PAD))

        # ---- right panel: sub-notebook Results / Charts ----
        right_nb = ttk.Notebook(self)
        right_nb.grid(row=0, column=1, sticky='nsew', padx=(0,PAD), pady=PAD)

        # -- sub-tab Results + Log --
        res_tab = tk.Frame(right_nb, bg=C_BG)
        res_tab.rowconfigure(1, weight=1); res_tab.rowconfigure(3, weight=1)
        res_tab.columnconfigure(0, weight=1)
        right_nb.add(res_tab, text='  Results  ')

        tk.Label(res_tab, text='Results', font=FONT_HEAD, bg=C_BG, fg=C_OK
                 ).grid(row=0, column=0, sticky='w', pady=(4,4), padx=4)
        cols = ('Bus','HC (MW)','Hour')
        self.tree = ttk.Treeview(res_tab, columns=cols, show='headings', height=10)
        for c in cols:
            self.tree.heading(c, text=c)
            self.tree.column(c, width=120, anchor='center')
        _hc_sb = ttk.Scrollbar(res_tab, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=_hc_sb.set)
        self.tree.grid(row=1, column=0, sticky='nsew', padx=(4,0))
        _hc_sb.grid(row=1, column=1, sticky='ns')
        btn_row = tk.Frame(res_tab, bg=C_BG)
        btn_row.grid(row=2, column=0, columnspan=2, sticky='ew', pady=(4,2), padx=4)
        ttk.Button(btn_row, text='Export to Excel',
                   command=self._export).pack(side='left')
        self.btn_best = ttk.Button(btn_row, text='★  Best Result',
                                   command=self._show_best, state='disabled')
        self.btn_best.pack(side='left', padx=(8, 0))
        tk.Label(btn_row, text='Log', font=FONT_BOLD, bg=C_BG).pack(side='right')
        self.log = _log_widget(res_tab)
        self.log.grid(row=3, column=0, columnspan=2, sticky='nsew', padx=4)
        self._results = []

        # -- sub-tab Charts --
        self.charts = _ChartsPanel(right_nb, tool='hc')
        right_nb.add(self.charts, text='  Charts  ')

    def _pick_raw(self, v):
        p = filedialog.askopenfilename(filetypes=[('RAW','*.raw'),('All','*.*')])
        if p: v.set(p)

    def _pick_csv(self, v):
        p = filedialog.askopenfilename(filetypes=[('CSV','*.csv'),('All','*.*')])
        if p: v.set(p)

    def _load_buses(self):
        raw = self.v_model.get().strip()
        if not raw:
            messagebox.showwarning('Model','Select a .raw file first.'); return
        self.bus_lb.delete(0,'end'); self._model = None
        self.btn_prof.config(state='disabled')
        _log(self.log, 'Loading model…', 'info')
        def worker():
            try:
                from pf_adapter import GridModel
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    m = GridModel(raw, type_pf='AC')
                buses = [b.name for b in m.get_buses()]
                self.app.queue.put(('hc_buses', buses, m))
            except Exception as e:
                self.app.queue.put(('hc_log', f'ERROR: {e}', 'err'))
        threading.Thread(target=worker, daemon=True).start()

    def _gen_profiles(self):
        if self._model is None:
            messagebox.showwarning('Model','Load the model first.'); return
        try:
            hs = [int(h.strip()) for h in self.v_hours.get().split(',') if h.strip()]
            period = max(hs)+1 if hs else 1
        except ValueError:
            period = 24
        if self._tmpdir is None:
            self._tmpdir = tempfile.mkdtemp()
        _log(self.log, f'Generating flat profiles ({period} h)…', 'info')
        def worker():
            try:
                gp, lp = _gen_flat_profiles(self._model, period, self._tmpdir)
                self.app.queue.put(('hc_profiles', gp, lp))
            except Exception as e:
                self.app.queue.put(('hc_log', f'Profile error: {e}', 'err'))
        threading.Thread(target=worker, daemon=True).start()

    def _run(self):
        if self._running: return
        raw = self.v_model.get().strip()
        if not raw:
            messagebox.showwarning('Model','Select a .raw file.'); return
        sel = self.bus_lb.curselection()
        buses = [self.bus_lb.get(i) for i in sel] if sel else ['all']
        try:
            hours = [int(h.strip()) for h in self.v_hours.get().split(',') if h.strip()]
        except ValueError:
            messagebox.showerror('Hours','Use integers separated by commas.'); return
        params = dict(name_model=raw, power_down=self.v_pdown.get(),
                      power_up=self.v_pup.get(), power_step=self.v_pstep.get(),
                      type_pf=self.v_type_pf.get(), list_buses=buses,
                      list_hours=hours or [0], result2sqlite=True, result2excel=False,
                      profiles_generators=self.v_gp.get().strip() or None,
                      profiles_loads=self.v_lp.get().strip() or None)
        self._running = True; self.btn_run.config(state='disabled')
        self.pbar.start(12)
        for i in self.tree.get_children(): self.tree.delete(i)
        _log(self.log, 'Starting…', 'info')
        self.app.set_status('Hosting Capacity running…', C_OK)
        type_pf = params['type_pf']
        def worker():
            tmp = tempfile.mkdtemp(); orig = os.getcwd(); os.chdir(tmp)
            try:
                from hosting_capacity_tool_v2 import HostingCapacity
                qs = _QStream(self.app.queue, 'hc_log')
                with contextlib.redirect_stdout(qs):
                    hc = HostingCapacity(**params)
                    hc.open_model(); hc.calculate_hosting(); hc.process_result()
                import sqlite3 as _sq
                db = os.path.join(tmp, f'results_{hc.name_result_with_date}.db')
                # resumen convergencia
                try:
                    nc = _sq.connect(db).execute(
                        'SELECT COUNT(*) FROM convergence_errors').fetchone()[0]
                    if nc:
                        self.app.queue.put(('hc_log',
                            f'WARNING: {nc} non-converged point(s) recorded in DB.','warn'))
                except Exception:
                    pass
                self.app.queue.put(('hc_done', hc.results_query or [],
                                    params['power_step'], db, type_pf))
            except Exception as e:
                import traceback
                self.app.queue.put(('hc_log', traceback.format_exc(), 'err'))
                self.app.queue.put(('hc_error', str(e)))
            finally:
                os.chdir(orig)
        threading.Thread(target=worker, daemon=True).start()

    def _show_best(self):
        _BestResultDialog(self, 'hc', self._results,
                          self._db_path, self.v_type_pf.get())

    def _export(self):
        if not self._results:
            messagebox.showinfo('No results','Run the calculation first.'); return
        path = filedialog.asksaveasfilename(defaultextension='.xlsx',
                   filetypes=[('Excel','*.xlsx')], initialfile='hc_results.xlsx')
        if not path: return
        try:
            import pandas as pd
            pd.DataFrame(self._results, columns=['Bus','HC (MW)','Hour']
                         ).to_excel(path, index=False)
            messagebox.showinfo('Exported', f'Saved:\n{path}')
        except Exception as e:
            messagebox.showerror('Error', str(e))

    def handle_queue(self, msg):
        t = msg[0]
        if t == 'hc_buses':
            _, buses, model = msg; self._model = model
            for b in buses: self.bus_lb.insert('end', b)
            self.btn_prof.config(state='normal')
            _log(self.log, f'{len(buses)} buses loaded. Flat profiles ready to generate.','ok')
        elif t == 'hc_profiles':
            _, gp, lp = msg
            if gp: self.v_gp.set(gp); _log(self.log, f'Gen profile: {gp}','ok')
            else: _log(self.log,'No generators in model.','warn')
            if lp: self.v_lp.set(lp); _log(self.log, f'Load profile: {lp}','ok')
            else: _log(self.log,'No loads in model.','warn')
        elif t == 'hc_log':
            _log(self.log, msg[1], msg[2])
        elif t == 'hc_done':
            _, rows, step, db, type_pf = msg; self._results = []
            for r in rows:
                cap = r[1] - step
                if cap >= 0:
                    self.tree.insert('','end', values=(r[0], cap, r[2]))
                    self._results.append((r[0], cap, r[2]))
            self._db_path = db
            self.pbar.stop(); self.btn_run.config(state='normal'); self._running = False
            self.btn_best.config(state='normal')
            _log(self.log, f'Done. {len(self._results)} constrained buses.','ok')
            self.app.set_status('Hosting Capacity complete.', C_OK)
            if db and _NET_OK:
                self.charts.activate(db, self._results, type_pf)
            if self._results:
                _BestResultDialog(self, 'hc', self._results,
                                  self._db_path, type_pf)
        elif t == 'hc_error':
            self.pbar.stop(); self.btn_run.config(state='normal'); self._running = False
            self.app.set_status(f'Error: {msg[1]}', C_ERR)


# ===========================================================================
# TAB 3  —  Storage Placement
# ===========================================================================
class StorageTab(ttk.Frame):
    def __init__(self, nb, app):
        super().__init__(nb)
        self.app = app; self._running = False
        self._model = None; self._tmpdir = None
        self._db_path = None
        self._build()

    def _build(self):
        self.columnconfigure(0, weight=0, minsize=380)
        self.columnconfigure(1, weight=1)
        self.rowconfigure(0, weight=1)

        sf = _ScrollFrame(self, bg=C_PANEL)
        sf.grid(row=0, column=0, sticky='nsew', padx=(PAD,4), pady=PAD)
        lf = sf.inner

        tk.Label(lf, text='Parameters', font=FONT_HEAD,
                 bg=C_PANEL, fg=C_WARN).pack(anchor='w', padx=PAD, pady=(PAD,4))

        frm = tk.Frame(lf, bg=C_PANEL); frm.pack(fill='x', padx=PAD)
        frm.columnconfigure(1, weight=1)

        def row(lbl, w, r):
            tk.Label(frm, text=lbl, font=FONT_UI, bg=C_PANEL, anchor='w'
                     ).grid(row=r, column=0, sticky='w', pady=2)
            w.grid(row=r, column=1, sticky='ew', pady=2, padx=(6,0))

        self.v_model    = tk.StringVar()
        self.v_type_pf  = tk.StringVar(value='AC')
        self.v_period   = tk.IntVar(value=24)
        self.v_bess_nom = tk.DoubleVar(value=20.0)
        self.v_gp       = tk.StringVar()
        self.v_lp       = tk.StringVar()
        self.v_bp       = tk.StringVar()

        row('Model .raw', ttk.Entry(frm, textvariable=self.v_model, width=18), 0)
        ttk.Button(frm, text='…', width=3,
                   command=lambda: self._pick(self.v_model,'raw')
                   ).grid(row=0, column=2, padx=(2,0))
        pff = tk.Frame(frm, bg=C_PANEL)
        ttk.Radiobutton(pff, text='AC', variable=self.v_type_pf, value='AC').pack(side='left')
        ttk.Radiobutton(pff, text='DC', variable=self.v_type_pf, value='DC').pack(side='left', padx=8)
        row('PF type', pff, 1)
        row('Period (hours)', ttk.Spinbox(frm, from_=1, to=8760,
            textvariable=self.v_period, width=8), 2)
        row('BESS nom. P (MW)', ttk.Spinbox(frm, from_=0.1, to=9999,
            textvariable=self.v_bess_nom, width=8, increment=5), 3)
        row('Gen. profile', ttk.Entry(frm, textvariable=self.v_gp, width=18), 4)
        ttk.Button(frm, text='…', width=3,
                   command=lambda: self._pick(self.v_gp,'csv')
                   ).grid(row=4, column=2, padx=(2,0))
        row('Load profile', ttk.Entry(frm, textvariable=self.v_lp, width=18), 5)
        ttk.Button(frm, text='…', width=3,
                   command=lambda: self._pick(self.v_lp,'csv')
                   ).grid(row=5, column=2, padx=(2,0))
        row('BESS profile', ttk.Entry(frm, textvariable=self.v_bp, width=18), 6)
        ttk.Button(frm, text='…', width=3,
                   command=lambda: self._pick(self.v_bp,'csv')
                   ).grid(row=6, column=2, padx=(2,0))

        tk.Label(lf,
                 text='Empty profiles → constant base-case values.\nBESS profile column: "p_bess".',
                 font=FONT_SM, bg=C_PANEL, fg=C_MUTED).pack(anchor='w', padx=PAD, pady=(2,0))
        ttk.Separator(lf, orient='horizontal').pack(fill='x', padx=PAD, pady=6)

        ttk.Button(lf, text='Load model & buses',
                   command=self._load_buses).pack(fill='x', padx=PAD, pady=2)
        self.btn_prof = ttk.Button(lf, text='Generate flat profiles from model',
                                   command=self._gen_profiles, state='disabled')
        self.btn_prof.pack(fill='x', padx=PAD, pady=2)

        ttk.Separator(lf, orient='horizontal').pack(fill='x', padx=PAD, pady=6)
        tk.Label(lf, text='Candidate buses', font=FONT_BOLD,
                 bg=C_PANEL).pack(anchor='w', padx=PAD, pady=(0,2))

        lbf = tk.Frame(lf, bg=C_PANEL); lbf.pack(fill='x', padx=PAD)
        self.bus_lb = tk.Listbox(lbf, selectmode='extended', font=FONT_MONO,
                                 height=6, exportselection=False)
        sb = ttk.Scrollbar(lbf, orient='vertical', command=self.bus_lb.yview)
        self.bus_lb.config(yscrollcommand=sb.set)
        self.bus_lb.pack(side='left', fill='both', expand=True)
        sb.pack(side='right', fill='y')

        ttk.Button(lf, text='Select all',
                   command=lambda: self.bus_lb.select_set(0,'end')
                   ).pack(fill='x', padx=PAD, pady=2)

        self.btn_run = ttk.Button(lf, text='▶  Run Storage Placement',
                                  command=self._run)
        self.btn_run.pack(fill='x', padx=PAD, pady=(8,4))
        self.pbar = ttk.Progressbar(lf, mode='indeterminate')
        self.pbar.pack(fill='x', padx=PAD, pady=(0,PAD))

        # ---- right panel: sub-notebook Results / Charts ----
        right_nb = ttk.Notebook(self)
        right_nb.grid(row=0, column=1, sticky='nsew', padx=(0,PAD), pady=PAD)

        # -- sub-tab Results + Log --
        res_tab = tk.Frame(right_nb, bg=C_BG)
        res_tab.rowconfigure(1, weight=1); res_tab.rowconfigure(3, weight=1)
        res_tab.columnconfigure(0, weight=1)
        right_nb.add(res_tab, text='  Results  ')

        tk.Label(res_tab, text='Results by bus', font=FONT_HEAD, bg=C_BG, fg=C_WARN
                 ).grid(row=0, column=0, sticky='w', pady=(4,4), padx=4)
        cols = ('Bus','Avg Loss (MW)','Avg Loading (%)','Avg Vm (pu)')
        self.tree = ttk.Treeview(res_tab, columns=cols, show='headings', height=10)
        for c in cols:
            self.tree.heading(c, text=c)
            self.tree.column(c, width=125, anchor='center')
        _osp_sb = ttk.Scrollbar(res_tab, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=_osp_sb.set)
        self.tree.grid(row=1, column=0, sticky='nsew', padx=(4,0))
        _osp_sb.grid(row=1, column=1, sticky='ns')
        btn_row2 = tk.Frame(res_tab, bg=C_BG)
        btn_row2.grid(row=2, column=0, columnspan=2, sticky='ew', pady=(4,2), padx=4)
        ttk.Button(btn_row2, text='Export to Excel',
                   command=self._export).pack(side='left')
        self.btn_best = ttk.Button(btn_row2, text='★  Best Placement',
                                   command=self._show_best, state='disabled')
        self.btn_best.pack(side='left', padx=(8, 0))
        tk.Label(btn_row2, text='Log', font=FONT_BOLD, bg=C_BG).pack(side='right')
        self.log = _log_widget(res_tab)
        self.log.grid(row=3, column=0, columnspan=2, sticky='nsew', padx=4)
        self._results = []

        # -- sub-tab Charts --
        self.charts = _ChartsPanel(right_nb, tool='osp')
        right_nb.add(self.charts, text='  Charts  ')

    def _show_best(self):
        _BestResultDialog(self, 'osp', self._results,
                          self._db_path, self.v_type_pf.get())

    def _pick(self, v, kind):
        ft = [('RAW','*.raw')] if kind=='raw' else [('CSV','*.csv')]
        p = filedialog.askopenfilename(filetypes=ft+[('All','*.*')])
        if p: v.set(p)

    def _load_buses(self):
        raw = self.v_model.get().strip()
        if not raw:
            messagebox.showwarning('Model','Select a .raw file first.'); return
        self.bus_lb.delete(0,'end'); self._model = None
        self.btn_prof.config(state='disabled')
        _log(self.log, 'Loading model…', 'info')
        def worker():
            try:
                from pf_adapter import GridModel
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    m = GridModel(raw, type_pf='AC')
                buses = [b.name for b in m.get_buses()]
                self.app.queue.put(('osp_buses', buses, m))
            except Exception as e:
                self.app.queue.put(('osp_log', f'ERROR: {e}', 'err'))
        threading.Thread(target=worker, daemon=True).start()

    def _gen_profiles(self):
        if self._model is None:
            messagebox.showwarning('Model','Load the model first.'); return
        period = self.v_period.get()
        p_nom  = self.v_bess_nom.get()
        if self._tmpdir is None:
            self._tmpdir = tempfile.mkdtemp()
        _log(self.log, f'Generating flat profiles ({period} h, BESS={p_nom} MW)…','info')
        def worker():
            try:
                gp, lp = _gen_flat_profiles(self._model, period, self._tmpdir)
                bp = _gen_flat_bess(period, p_nom, self._tmpdir)
                self.app.queue.put(('osp_profiles', gp, lp, bp))
            except Exception as e:
                self.app.queue.put(('osp_log', f'Profile error: {e}', 'err'))
        threading.Thread(target=worker, daemon=True).start()

    def _run(self):
        if self._running: return
        raw = self.v_model.get().strip()
        if not raw:
            messagebox.showwarning('Model','Select a .raw file.'); return
        sel = self.bus_lb.curselection()
        buses = [self.bus_lb.get(i) for i in sel] if sel else ['all']
        type_pf = self.v_type_pf.get()
        params = dict(name_model=raw, type_pf=type_pf,
                      list_buses=buses, period_time=self.v_period.get(),
                      result2sqlite=True, result2excel=False,
                      profiles_generators=self.v_gp.get().strip() or None,
                      profiles_loads=self.v_lp.get().strip() or None,
                      profile_bess=self.v_bp.get().strip() or None)
        bess_nom = self.v_bess_nom.get()
        self._running = True; self.btn_run.config(state='disabled')
        self.pbar.start(12)
        for i in self.tree.get_children(): self.tree.delete(i)
        _log(self.log,'Starting…','info')
        self.app.set_status('Storage Placement running…', C_WARN)
        def worker():
            tmp = tempfile.mkdtemp(); orig = os.getcwd(); os.chdir(tmp)
            try:
                from storage_tools_v2 import OptimalStorage
                import sqlite3
                qs = _QStream(self.app.queue,'osp_log')
                with contextlib.redirect_stdout(qs):
                    osp = OptimalStorage(**params)
                    osp.calculate_pf_time(p_battery_nom=bess_nom)
                db_name = f'results_storage_{osp.name_result_with_date}.db'
                db_full = os.path.join(tmp, db_name)
                results = []
                if os.path.isfile(db_full):
                    conn = sqlite3.connect(db_full)
                    rows = conn.execute(
                        'SELECT bus_name,AVG(sum_loss),AVG(avg_loading),AVG(avg_vm) '
                        'FROM resultados_pf WHERE bus_name!="base" '
                        'GROUP BY bus_name ORDER BY AVG(sum_loss) ASC'
                    ).fetchall()
                    # convergencia
                    try:
                        nc = conn.execute(
                            'SELECT COUNT(*) FROM convergence_errors').fetchone()[0]
                        if nc:
                            self.app.queue.put(('osp_log',
                                f'WARNING: {nc} non-converged hour(s) recorded in DB.','warn'))
                    except Exception:
                        pass
                    conn.close()
                    results = [(r[0],round(r[1],3),round(r[2],2),round(r[3],4)) for r in rows]
                self.app.queue.put(('osp_done', results, db_full, type_pf))
            except Exception as e:
                import traceback
                self.app.queue.put(('osp_log', traceback.format_exc(),'err'))
                self.app.queue.put(('osp_error', str(e)))
            finally:
                os.chdir(orig)
        threading.Thread(target=worker, daemon=True).start()

    def _export(self):
        if not self._results:
            messagebox.showinfo('No results','Run the calculation first.'); return
        path = filedialog.asksaveasfilename(defaultextension='.xlsx',
                   filetypes=[('Excel','*.xlsx')], initialfile='storage_results.xlsx')
        if not path: return
        try:
            import pandas as pd
            pd.DataFrame(self._results,
                columns=['Bus','Avg Loss (MW)','Avg Loading (%)','Avg Vm (pu)']
                ).to_excel(path, index=False)
            messagebox.showinfo('Exported', f'Saved:\n{path}')
        except Exception as e:
            messagebox.showerror('Error', str(e))

    def handle_queue(self, msg):
        t = msg[0]
        if t == 'osp_buses':
            _, buses, model = msg; self._model = model
            for b in buses: self.bus_lb.insert('end', b)
            self.btn_prof.config(state='normal')
            _log(self.log, f'{len(buses)} buses loaded.','ok')
        elif t == 'osp_profiles':
            _, gp, lp, bp = msg
            if gp: self.v_gp.set(gp); _log(self.log,f'Gen profile: {gp}','ok')
            if lp: self.v_lp.set(lp); _log(self.log,f'Load profile: {lp}','ok')
            if bp: self.v_bp.set(bp); _log(self.log,f'BESS profile: {bp}','ok')
        elif t == 'osp_log':
            _log(self.log, msg[1], msg[2])
        elif t == 'osp_done':
            _, results, db, type_pf = msg
            self._results = results; self._db_path = db
            for r in self._results: self.tree.insert('','end',values=r)
            self.pbar.stop(); self.btn_run.config(state='normal'); self._running = False
            self.btn_best.config(state='normal')
            _log(self.log,f'Done. {len(self._results)} buses analyzed.','ok')
            self.app.set_status('Storage Placement complete.', C_WARN)
            if db and _NET_OK:
                self.charts.activate(db, self._results, type_pf)
            if self._results:
                _BestResultDialog(self, 'osp', self._results,
                                  self._db_path, type_pf)
        elif t == 'osp_error':
            self.pbar.stop(); self.btn_run.config(state='normal'); self._running = False
            self.app.set_status(f'Error: {msg[1]}', C_ERR)


# ===========================================================================
# TAB 4  —  Network Viewer
# ===========================================================================
class NetworkTab(ttk.Frame):
    def __init__(self, nb, app):
        super().__init__(nb); self.app = app; self._build()

    def _build(self):
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        tb = tk.Frame(self, bg=C_PANEL, pady=8)
        tb.grid(row=0, column=0, sticky='ew', padx=PAD)
        self.v_model  = tk.StringVar()
        self.v_layout = tk.StringVar(value='kamada_kawai')
        self.v_labels = tk.BooleanVar(value=False)
        tk.Label(tb, text='Model .raw', font=FONT_UI, bg=C_PANEL
                 ).pack(side='left', padx=(0,6))
        ttk.Entry(tb, textvariable=self.v_model, width=36).pack(side='left')
        ttk.Button(tb, text='…', command=self._browse).pack(side='left', padx=4)
        ttk.Button(tb, text='Load & Draw', command=self._draw
                   ).pack(side='left', padx=(10,4))
        tk.Label(tb, text='Layout:', font=FONT_UI, bg=C_PANEL
                 ).pack(side='left', padx=(12,4))
        ttk.Combobox(tb, textvariable=self.v_layout, width=14, state='readonly',
                     values=['kamada_kawai','spring','spectral','circular']
                     ).pack(side='left')
        ttk.Checkbutton(tb, text='Labels', variable=self.v_labels
                        ).pack(side='left', padx=12)

        if _NET_OK:
            self._cf = tk.Frame(self, bg=C_BG)
            self._cf.grid(row=1, column=0, sticky='nsew', padx=PAD, pady=PAD)
            self._cf.rowconfigure(0, weight=1)
            self._cf.columnconfigure(0, weight=1)
            self._init_canvas()
        else:
            tk.Label(self, text='networkx and matplotlib required.\npip install networkx matplotlib',
                     font=FONT_UI, bg=C_BG, fg=C_ERR, justify='center'
                     ).grid(row=1, column=0)

    def _init_canvas(self):
        self.fig, self.ax = plt.subplots(figsize=(8,5))
        self.fig.patch.set_facecolor('#0f172a')
        self.ax.set_facecolor('#0f172a'); self.ax.axis('off')
        nav_frm = tk.Frame(self._cf, bg=C_BG)
        nav_frm.grid(row=1, column=0, sticky='ew')
        self.canvas = FigureCanvasTkAgg(self.fig, master=self._cf)
        self.canvas.get_tk_widget().grid(row=0, column=0, sticky='nsew')
        self._cf.rowconfigure(1, weight=0)
        NavigationToolbar2Tk(self.canvas, nav_frm).update()

    def _browse(self):
        p = filedialog.askopenfilename(filetypes=[('RAW','*.raw'),('All','*.*')])
        if p: self.v_model.set(p)

    def _draw(self):
        if not _NET_OK: return
        raw = self.v_model.get().strip()
        if not raw:
            messagebox.showwarning('Model','Select a .raw file.'); return
        self.app.set_status('Loading network…', C_PURP)
        def worker():
            try:
                from pf_adapter import GridModel
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    m = GridModel(raw, type_pf='DC')
                result = m.run()
                self.app.queue.put(('net_data', m.get_buses(),
                                    m.get_branches(), result.get_branch_df(), m))
            except Exception as e:
                import traceback
                self.app.queue.put(('net_error', traceback.format_exc()))
        threading.Thread(target=worker, daemon=True).start()

    def handle_queue(self, msg):
        if not _NET_OK: return
        if msg[0] == 'net_data':
            _, buses, branches, df_br, model = msg
            self._render(buses, branches, df_br, model)
        elif msg[0] == 'net_error':
            messagebox.showerror('Viewer error', msg[1][-500:])
            self.app.set_status('Error loading network.', C_ERR)

    def _render(self, buses, branches, df_br, model):
        self.ax.clear(); self.ax.set_facecolor('#0f172a'); self.ax.axis('off')
        G = nx.Graph()
        kv_map = {}
        for b in buses:
            try:
                kv = float(model._datos['buses'].loc[
                    model._datos['buses']['numero']==b.numero,'V_base_kV'].values[0])
            except Exception:
                kv = 0.0
            kv_map[b.name] = kv; G.add_node(b.name, kv=kv)
        loading_map = {}
        for br in branches:
            parts = br.name.split('_')
            if len(parts) >= 2: G.add_edge(parts[0], parts[1], name=br.name)
            if br.name in df_br.index:
                loading_map[br.name] = float(df_br.at[br.name,'loading'])
        layout = self.v_layout.get()
        try:
            pos = {'kamada_kawai': nx.kamada_kawai_layout,
                   'spring':  lambda G: nx.spring_layout(G, seed=42, k=0.5),
                   'spectral': nx.spectral_layout,
                   'circular': nx.circular_layout}[layout](G)
        except Exception:
            pos = nx.spring_layout(G, seed=42)
        kv_vals = list(kv_map.values()) or [0]
        kv_min, kv_max = min(kv_vals), max(kv_vals)
        if kv_max == kv_min: kv_max = kv_min + 1
        cmap = matplotlib.colormaps['plasma']
        nc = [cmap((kv_map.get(n,0)-kv_min)/(kv_max-kv_min)) for n in G.nodes()]
        ec = []
        for u, v, d in G.edges(data=True):
            ld = loading_map.get(d.get('name',''), 0)
            ec.append('#ef4444' if ld>=90 else '#f97316' if ld>=70
                      else '#eab308' if ld>=50 else '#22c55e')
        nx.draw_networkx_edges(G, pos, ax=self.ax, edge_color=ec, alpha=0.7, width=1.4)
        nx.draw_networkx_nodes(G, pos, ax=self.ax, node_color=nc, node_size=70, alpha=0.9)
        if self.v_labels.get():
            nx.draw_networkx_labels(G, pos, ax=self.ax, font_size=7, font_color='white')
        from matplotlib.patches import Patch
        self.ax.legend(handles=[Patch(color='#22c55e',label='< 50%'),
                                  Patch(color='#eab308',label='50–70%'),
                                  Patch(color='#f97316',label='70–90%'),
                                  Patch(color='#ef4444',label='> 90%')],
                       loc='lower right', fontsize=8, facecolor='#1e293b',
                       labelcolor='white', framealpha=0.8,
                       title='Loading', title_fontsize=8)
        self.ax.set_title(
            f'{pathlib.Path(self.v_model.get()).name}  '
            f'— {G.number_of_nodes()} buses, {G.number_of_edges()} branches',
            color='white', fontsize=10, pad=6)
        self.canvas.draw()
        self.app.set_status(
            f'Network: {G.number_of_nodes()} buses, {G.number_of_edges()} branches.', C_PURP)


# ============================================================================
# CHARTS MODULE  —  clases para gráficos embebidos y generador de perfiles
# Se añaden a gui_emerge_v2.py
# ============================================================================

# ---------------------------------------------------------------------------
# Helper: panel de gráficos (3 figuras 2×3 en sub-notebook)
# ---------------------------------------------------------------------------
class _ChartsPanel(ttk.Frame):
    """
    Sub-notebook con 3 pestañas: Loading, Loss, Voltage.
    Cada una contiene una figura matplotlib 2×3 embebida.
    """
    def __init__(self, parent, tool='hc'):
        super().__init__(parent)
        self.tool  = tool        # 'hc' o 'osp'
        self._figs = {}          # tab_name -> (fig, ax_array)
        self._db_path   = None
        self._results   = []
        self._type_pf   = 'AC'
        self._build()

    def _build(self):
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        # barra superior
        top = tk.Frame(self, bg=C_BG)
        top.grid(row=0, column=0, sticky='ew', padx=PAD, pady=(4,0))
        self.btn_gen = ttk.Button(top, text='Generate Charts',
                                  command=self._generate, state='disabled')
        self.btn_gen.pack(side='left', padx=(0,8))
        self.btn_exp = ttk.Button(top, text='Export PNG/PDF',
                                  command=self._export, state='disabled')
        self.btn_exp.pack(side='left')
        self._lbl = tk.Label(top, text='Run the calculation first.',
                             font=FONT_SM, bg=C_BG, fg=C_MUTED)
        self._lbl.pack(side='left', padx=12)

        # sub-notebook
        self.nb = ttk.Notebook(self)
        self.nb.grid(row=1, column=0, sticky='nsew', padx=PAD, pady=PAD)

        tabs = ['Loading', 'Loss (AC only)', 'Voltage']
        for name in tabs:
            frame = tk.Frame(self.nb, bg='#0f172a')
            frame.rowconfigure(0, weight=1)
            frame.columnconfigure(0, weight=1)
            self.nb.add(frame, text=f'  {name}  ')

            fig, axes = plt.subplots(2, 3, figsize=(12, 6))
            fig.patch.set_facecolor('#0f172a')
            for ax in axes.flat:
                ax.set_facecolor('#1e293b')
                ax.tick_params(colors='#94a3b8', labelsize=7)
                for sp in ax.spines.values():
                    sp.set_color('#334155')
            fig.tight_layout(pad=2.5)

            nav_frm = tk.Frame(frame, bg='#0f172a')
            nav_frm.grid(row=1, column=0, sticky='ew')
            canvas = FigureCanvasTkAgg(fig, master=frame)
            canvas.get_tk_widget().grid(row=0, column=0, sticky='nsew')
            frame.rowconfigure(1, weight=0)
            NavigationToolbar2Tk(canvas, nav_frm).update()

            self._figs[name] = (fig, axes, canvas)

    def activate(self, db_path, results, type_pf='AC'):
        """Llamar tras completar el cálculo."""
        self._db_path = db_path
        self._results = results
        self._type_pf = type_pf
        self.btn_gen.config(state='normal')
        self._lbl.config(text=f'DB: {pathlib.Path(db_path).name}  |  {len(results)} buses')

    def _generate(self):
        if not self._db_path:
            return
        self.btn_gen.config(state='disabled')
        self._lbl.config(text='Generating charts…')
        threading.Thread(target=self._worker, daemon=True).start()

    def _worker(self):
        try:
            import sqlite3
            conn = sqlite3.connect(self._db_path)
            top6 = [r[0] for r in self._results[:6]]
            exes = [(0,0),(0,1),(0,2),(1,0),(1,1),(1,2)]

            if self.tool == 'hc':
                self._plot_hc(conn, top6, exes)
            else:
                self._plot_osp(conn, top6, exes)

            conn.close()
            self.btn_gen.config(state='normal')
            self.btn_exp.config(state='normal')
            self._lbl.config(text='Charts ready.')
        except Exception as e:
            self._lbl.config(text=f'Error: {e}')
            self.btn_gen.config(state='normal')

    # ---- HC plots ----
    def _plot_hc(self, conn, top6, exes):
        import pandas as pd
        c = conn.cursor()

        # Loading
        fig, axes, canvas = self._figs['Loading']
        for ax in axes.flat:
            ax.cla(); ax.set_facecolor('#1e293b')
            ax.tick_params(colors='#94a3b8', labelsize=7)
        for i, bus in enumerate(top6):
            rows = c.execute('''
                SELECT name_branch, loading, power_active, converged
                FROM table_branch
                WHERE name_branch IN (
                    SELECT name_branch FROM table_branch WHERE name_bus2=?
                    GROUP BY name_branch ORDER BY MAX(diff) DESC LIMIT 5
                ) AND name_bus2=?
                GROUP BY name_branch, power_active ORDER BY name_branch
            ''', (bus, bus)).fetchall()
            df = pd.DataFrame(rows, columns=['branch','loading','power','converged'])
            j, k = exes[i]
            ax = axes[j, k]
            for br in df['branch'].unique():
                d = df[df['branch']==br]
                ok  = d[d['converged']==1]
                bad = d[d['converged']==0]
                ax.scatter(ok['power'], ok['loading'], label=br, s=18)
                if not bad.empty:
                    ax.scatter(bad['power'], bad['loading'], marker='x',
                               color='#ef4444', s=30, zorder=5, label=f'{br} (nc)')
            ax.set_title(f'Bus {bus}', color='white', fontsize=8)
            ax.set_xlabel('Power [MW]', color='#94a3b8', fontsize=7)
            ax.set_ylabel('Loading [%]', color='#94a3b8', fontsize=7)
            ax.legend(fontsize=5, facecolor='#1e293b', labelcolor='white')
            ax.grid(True, color='#334155', linewidth=0.5)
        fig.suptitle('Power vs Loading', color='white', fontsize=10)
        fig.tight_layout(pad=2.0)
        canvas.draw()

        # Loss (AC only)
        fig2, axes2, canvas2 = self._figs['Loss (AC only)']
        for ax in axes2.flat:
            ax.cla(); ax.set_facecolor('#1e293b')
            ax.tick_params(colors='#94a3b8', labelsize=7)
        if self._type_pf == 'AC':
            for i, bus in enumerate(top6):
                rows = c.execute('''
                    SELECT name_branch, Ploss, power_active, converged
                    FROM table_branch
                    WHERE name_branch IN (
                        SELECT name_branch FROM table_branch WHERE name_bus2=?
                        GROUP BY name_branch ORDER BY MAX(diff) DESC LIMIT 5
                    ) AND name_bus2=?
                    GROUP BY name_branch, power_active ORDER BY name_branch
                ''', (bus, bus)).fetchall()
                df = pd.DataFrame(rows, columns=['branch','loss','power','converged'])
                j, k = exes[i]
                ax = axes2[j, k]
                for br in df['branch'].unique():
                    d = df[df['branch']==br]
                    ok  = d[d['converged']==1]
                    bad = d[d['converged']==0]
                    ax.scatter(ok['power'], ok['loss'], label=br, s=18)
                    if not bad.empty:
                        ax.scatter(bad['power'], bad['loss'], marker='x',
                                   color='#ef4444', s=30, zorder=5)
                ax.set_title(f'Bus {bus}', color='white', fontsize=8)
                ax.set_xlabel('Power [MW]', color='#94a3b8', fontsize=7)
                ax.set_ylabel('Loss [MW]', color='#94a3b8', fontsize=7)
                ax.legend(fontsize=5, facecolor='#1e293b', labelcolor='white')
                ax.grid(True, color='#334155', linewidth=0.5)
        else:
            axes2[0,0].text(0.5, 0.5, 'Loss not available\nin DC mode',
                            ha='center', va='center', color='#94a3b8',
                            transform=axes2[0,0].transAxes, fontsize=10)
        fig2.suptitle('Power vs Loss', color='white', fontsize=10)
        fig2.tight_layout(pad=2.0)
        canvas2.draw()

        # Voltage
        fig3, axes3, canvas3 = self._figs['Voltage']
        for ax in axes3.flat:
            ax.cla(); ax.set_facecolor('#1e293b')
            ax.tick_params(colors='#94a3b8', labelsize=7)
        for i, bus in enumerate(top6):
            rows = c.execute('''
                SELECT name_bus, Vm, power_active, converged
                FROM table_bus
                WHERE name_bus IN (
                    SELECT name_bus FROM table_bus WHERE name_bus2=?
                    GROUP BY name_bus
                    ORDER BY ABS(AVG(Vm*Vm)-AVG(Vm)*AVG(Vm)) DESC LIMIT 5
                ) AND name_bus2=?
                GROUP BY name_bus, power_active ORDER BY name_bus
            ''', (bus, bus)).fetchall()
            df = pd.DataFrame(rows, columns=['bus','vm','power','converged'])
            j, k = exes[i]
            ax = axes3[j, k]
            for b in df['bus'].unique():
                d = df[df['bus']==b]
                ok  = d[d['converged']==1]
                bad = d[d['converged']==0]
                ax.scatter(ok['power'], ok['vm'], label=b, s=18)
                if not bad.empty:
                    ax.scatter(bad['power'], bad['vm'], marker='x',
                               color='#ef4444', s=30, zorder=5)
            ax.set_title(f'Bus {bus}', color='white', fontsize=8)
            ax.set_xlabel('Power [MW]', color='#94a3b8', fontsize=7)
            ax.set_ylabel('Voltage [pu]', color='#94a3b8', fontsize=7)
            ax.legend(fontsize=5, facecolor='#1e293b', labelcolor='white')
            ax.grid(True, color='#334155', linewidth=0.5)
        fig3.suptitle('Power vs Voltage', color='white', fontsize=10)
        fig3.tight_layout(pad=2.0)
        canvas3.draw()

    # ---- OSP plots ----
    def _plot_osp(self, conn, top6, exes):
        import pandas as pd
        c = conn.cursor()

        specs = [
            ('Loading', 'table_branch', 'name_branch', 'loading', 'Loading [%]'),
            ('Loss (AC only)', 'table_branch', 'name_branch', 'Ploss', 'Loss [MW]'),
            ('Voltage', 'table_bus', 'name_bus', 'Vm', 'Voltage [pu]'),
        ]
        for tab_name, table, id_col, val_col, ylabel in specs:
            fig, axes, canvas = self._figs[tab_name]
            for ax in axes.flat:
                ax.cla(); ax.set_facecolor('#1e293b')
                ax.tick_params(colors='#94a3b8', labelsize=7)

            if tab_name == 'Loss (AC only)' and self._type_pf != 'AC':
                axes[0,0].text(0.5, 0.5, 'Loss not available\nin DC mode',
                               ha='center', va='center', color='#94a3b8',
                               transform=axes[0,0].transAxes, fontsize=10)
                fig.tight_layout(pad=2.0); canvas.draw(); continue

            order_col = 'AVG(loading)' if val_col == 'loading' else \
                        'AVG(Ploss)'   if val_col == 'Ploss'   else \
                        'ABS(AVG(Vm*Vm)-AVG(Vm)*AVG(Vm))'

            for i, bus in enumerate(top6):
                rows = c.execute(f'''
                    SELECT {id_col}, {val_col}, hour
                    FROM {table}
                    WHERE {id_col} IN (
                        SELECT {id_col} FROM {table} WHERE name_bus2=?
                        GROUP BY {id_col} ORDER BY {order_col} DESC LIMIT 5
                    ) AND name_bus2=?
                    ORDER BY {id_col}, hour
                ''', (bus, bus)).fetchall()
                df = pd.DataFrame(rows, columns=['item', val_col, 'hour'])
                j, k = exes[i]
                ax = axes[j, k]
                for item in df['item'].unique():
                    d = df[df['item']==item]
                    ax.scatter(d['hour'], d[val_col], label=item, s=18)

                # marcar horas no convergidas
                nc = c.execute(
                    'SELECT hour FROM convergence_errors WHERE bus_name=? AND error_type="osp_diverged"',
                    (bus,)).fetchall()
                for (h,) in nc:
                    ax.axvline(x=h, color='#ef4444', linewidth=0.8,
                               linestyle='--', alpha=0.6)

                ax.set_title(f'BESS @ {bus}', color='white', fontsize=8)
                ax.set_xlabel('Hour', color='#94a3b8', fontsize=7)
                ax.set_ylabel(ylabel, color='#94a3b8', fontsize=7)
                ax.legend(fontsize=5, facecolor='#1e293b', labelcolor='white')
                ax.grid(True, color='#334155', linewidth=0.5)

            fig.suptitle(f'{tab_name} vs Hours', color='white', fontsize=10)
            fig.tight_layout(pad=2.0)
            canvas.draw()

    # ---- Export ----
    def _export(self):
        path = filedialog.asksaveasfilename(
            title='Export charts',
            filetypes=[('PDF','*.pdf'),('PNG folder','*.png')],
            defaultextension='.pdf')
        if not path:
            return
        try:
            if path.endswith('.pdf'):
                from matplotlib.backends.backend_pdf import PdfPages
                with PdfPages(path) as pdf:
                    for name, (fig, _, _) in self._figs.items():
                        pdf.savefig(fig, facecolor='#0f172a')
                messagebox.showinfo('Exported', f'PDF saved:\n{path}')
            else:
                base = pathlib.Path(path).with_suffix('')
                base.mkdir(parents=True, exist_ok=True)
                for name, (fig, _, _) in self._figs.items():
                    safe = name.replace(' ','_').replace('/','_')
                    fig.savefig(str(base / f'{safe}.png'),
                                facecolor='#0f172a', dpi=150)
                messagebox.showinfo('Exported', f'PNGs saved in:\n{base}')
        except Exception as e:
            messagebox.showerror('Export error', str(e))


# ============================================================================
# PROFILE GENERATOR TAB
# ============================================================================
class ProfileTab(ttk.Frame):
    """
    Pestaña para generar perfiles CSV de 24 horas para generadores,
    cargas y BESS, con formas típicas y variación configurable.
    """
    SHAPES_GEN  = ['Flat (constant)','Thermal (±3%)','Hydro (seasonal)',
                   'Solar PV','Wind']
    SHAPES_LOAD = ['Flat (constant)','Residential','Industrial',
                   'Commercial','Rural']
    SHAPES_BESS = ['Charge night / Discharge day','Discharge peak only',
                   'Flat charge','Flat discharge','Custom (flat at nom.)']

    # Perfiles base normalizados 24h
    _PROFILES = {
        'Flat (constant)':            [1.0]*24,
        'Thermal (±3%)':              [1.0+0.03*__import__('math').sin(h*__import__('math').pi/12) for h in range(24)],
        'Hydro (seasonal)':           [0.85+0.15*__import__('math').sin((h-6)*__import__('math').pi/12) for h in range(24)],
        'Solar PV':                   [max(0, __import__('math').sin((h-6)*__import__('math').pi/12)) for h in range(24)],
        'Wind':                       [0.6+0.4*abs(__import__('math').sin(h*__import__('math').pi/8)) for h in range(24)],
        'Residential':                [0.65,0.60,0.58,0.57,0.58,0.62,0.70,0.80,
                                       0.88,0.92,0.94,0.95,0.93,0.90,0.88,0.87,
                                       0.90,0.95,1.00,0.98,0.93,0.85,0.78,0.70],
        'Industrial':                 [0.70,0.70,0.70,0.70,0.70,0.72,0.90,0.98,
                                       1.00,1.00,0.99,0.98,0.95,0.98,1.00,1.00,
                                       0.98,0.95,0.85,0.80,0.78,0.75,0.72,0.70],
        'Commercial':                 [0.40,0.38,0.37,0.37,0.38,0.42,0.55,0.75,
                                       0.90,0.95,0.97,0.98,0.95,0.93,0.92,0.92,
                                       0.90,0.88,0.80,0.70,0.62,0.55,0.48,0.43],
        'Rural':                      [0.50,0.48,0.47,0.46,0.48,0.55,0.65,0.72,
                                       0.75,0.73,0.70,0.68,0.65,0.63,0.62,0.63,
                                       0.68,0.80,0.92,0.95,0.90,0.78,0.65,0.55],
        'Charge night / Discharge day':None,  # especial
        'Discharge peak only':         None,
        'Flat charge':                 None,
        'Flat discharge':              None,
        'Custom (flat at nom.)':       None,
    }

    def __init__(self, nb, app):
        super().__init__(nb)
        self.app = app
        self._model   = None
        self._gens    = []
        self._loads   = []
        self._build()

    def _build(self):
        self.columnconfigure(0, weight=0, minsize=360)
        self.columnconfigure(1, weight=1)
        self.rowconfigure(0, weight=1)

        # ---- panel izquierdo scrollable ----
        sf = _ScrollFrame(self, bg=C_PANEL)
        sf.grid(row=0, column=0, sticky='nsew', padx=(PAD,4), pady=PAD)
        lf = sf.inner

        tk.Label(lf, text='Profile Generator', font=FONT_HEAD,
                 bg=C_PANEL, fg=C_PURP).pack(anchor='w', padx=PAD, pady=(PAD,4))

        # modelo
        frm = tk.Frame(lf, bg=C_PANEL); frm.pack(fill='x', padx=PAD)
        frm.columnconfigure(1, weight=1)
        self.v_model = tk.StringVar()
        tk.Label(frm, text='Model .raw', font=FONT_UI, bg=C_PANEL, anchor='w'
                 ).grid(row=0, column=0, sticky='w', pady=3)
        ttk.Entry(frm, textvariable=self.v_model, width=18
                  ).grid(row=0, column=1, sticky='ew', pady=3, padx=(6,0))
        ttk.Button(frm, text='…', width=3,
                   command=self._pick_model).grid(row=0, column=2, padx=(2,0))

        ttk.Button(lf, text='Load model',
                   command=self._load_model).pack(fill='x', padx=PAD, pady=(4,8))

        ttk.Separator(lf, orient='horizontal').pack(fill='x', padx=PAD, pady=4)

        # Generadores
        tk.Label(lf, text='Generator Profile', font=FONT_BOLD,
                 bg=C_PANEL, fg=C_OK).pack(anchor='w', padx=PAD)
        gf = tk.Frame(lf, bg=C_PANEL); gf.pack(fill='x', padx=PAD, pady=4)
        gf.columnconfigure(1, weight=1)
        self.v_gshape = tk.StringVar(value='Thermal (±3%)')
        self.v_gvar   = tk.DoubleVar(value=3.0)
        tk.Label(gf, text='Shape', font=FONT_UI, bg=C_PANEL, anchor='w'
                 ).grid(row=0, column=0, sticky='w', pady=2)
        ttk.Combobox(gf, textvariable=self.v_gshape, state='readonly',
                     values=self.SHAPES_GEN, width=20
                     ).grid(row=0, column=1, sticky='ew', pady=2, padx=(6,0))
        tk.Label(gf, text='Variation (%)', font=FONT_UI, bg=C_PANEL, anchor='w'
                 ).grid(row=1, column=0, sticky='w', pady=2)
        ttk.Spinbox(gf, from_=0, to=50, textvariable=self.v_gvar, width=8,
                    increment=1).grid(row=1, column=1, sticky='w', pady=2, padx=(6,0))

        # Cargas
        ttk.Separator(lf, orient='horizontal').pack(fill='x', padx=PAD, pady=4)
        tk.Label(lf, text='Load Profile', font=FONT_BOLD,
                 bg=C_PANEL, fg=C_ACC).pack(anchor='w', padx=PAD)
        ldf = tk.Frame(lf, bg=C_PANEL); ldf.pack(fill='x', padx=PAD, pady=4)
        ldf.columnconfigure(1, weight=1)
        self.v_lshape = tk.StringVar(value='Residential')
        self.v_lvar   = tk.DoubleVar(value=5.0)
        tk.Label(ldf, text='Shape', font=FONT_UI, bg=C_PANEL, anchor='w'
                 ).grid(row=0, column=0, sticky='w', pady=2)
        ttk.Combobox(ldf, textvariable=self.v_lshape, state='readonly',
                     values=self.SHAPES_LOAD, width=20
                     ).grid(row=0, column=1, sticky='ew', pady=2, padx=(6,0))
        tk.Label(ldf, text='Variation (%)', font=FONT_UI, bg=C_PANEL, anchor='w'
                 ).grid(row=1, column=0, sticky='w', pady=2)
        ttk.Spinbox(ldf, from_=0, to=50, textvariable=self.v_lvar, width=8,
                    increment=1).grid(row=1, column=1, sticky='w', pady=2, padx=(6,0))

        # BESS
        ttk.Separator(lf, orient='horizontal').pack(fill='x', padx=PAD, pady=4)
        tk.Label(lf, text='BESS Profile', font=FONT_BOLD,
                 bg=C_PANEL, fg=C_WARN).pack(anchor='w', padx=PAD)
        bf = tk.Frame(lf, bg=C_PANEL); bf.pack(fill='x', padx=PAD, pady=4)
        bf.columnconfigure(1, weight=1)
        self.v_bshape  = tk.StringVar(value='Charge night / Discharge day')
        self.v_bnom    = tk.DoubleVar(value=20.0)
        tk.Label(bf, text='Shape', font=FONT_UI, bg=C_PANEL, anchor='w'
                 ).grid(row=0, column=0, sticky='w', pady=2)
        ttk.Combobox(bf, textvariable=self.v_bshape, state='readonly',
                     values=self.SHAPES_BESS, width=20
                     ).grid(row=0, column=1, sticky='ew', pady=2, padx=(6,0))
        tk.Label(bf, text='Nom. P (MW)', font=FONT_UI, bg=C_PANEL, anchor='w'
                 ).grid(row=1, column=0, sticky='w', pady=2)
        ttk.Spinbox(bf, from_=0.1, to=9999, textvariable=self.v_bnom, width=8,
                    increment=5).grid(row=1, column=1, sticky='w', pady=2, padx=(6,0))

        ttk.Separator(lf, orient='horizontal').pack(fill='x', padx=PAD, pady=4)

        # carpeta de salida
        of = tk.Frame(lf, bg=C_PANEL); of.pack(fill='x', padx=PAD, pady=4)
        of.columnconfigure(1, weight=1)
        self.v_outdir = tk.StringVar()
        tk.Label(of, text='Output folder', font=FONT_UI, bg=C_PANEL, anchor='w'
                 ).grid(row=0, column=0, sticky='w', pady=3)
        ttk.Entry(of, textvariable=self.v_outdir, width=18
                  ).grid(row=0, column=1, sticky='ew', pady=3, padx=(6,0))
        ttk.Button(of, text='…', width=3,
                   command=self._pick_outdir).grid(row=0, column=2, padx=(2,0))

        self.btn_gen = ttk.Button(lf, text='Generate CSV profiles',
                                  command=self._generate, state='disabled')
        self.btn_gen.pack(fill='x', padx=PAD, pady=(8,PAD))

        # ---- panel derecho: preview ----
        right = tk.Frame(self, bg=C_BG)
        right.grid(row=0, column=1, sticky='nsew', padx=(0,PAD), pady=PAD)
        right.rowconfigure(1, weight=1)
        right.columnconfigure(0, weight=1)

        tk.Label(right, text='Profile Preview', font=FONT_HEAD,
                 bg=C_BG, fg=C_PURP).grid(row=0, column=0, sticky='w', pady=(0,4))

        # figura de preview
        self._fig_prev, self._axes_prev = plt.subplots(3, 1, figsize=(8, 7))
        self._fig_prev.patch.set_facecolor('#0f172a')
        for ax in self._axes_prev:
            ax.set_facecolor('#1e293b')
            ax.tick_params(colors='#94a3b8', labelsize=8)
            for sp in ax.spines.values():
                sp.set_color('#334155')
        self._fig_prev.tight_layout(pad=2.5)

        prev_cf = tk.Frame(right, bg='#0f172a')
        prev_cf.grid(row=1, column=0, sticky='nsew')
        prev_cf.rowconfigure(0, weight=1)
        prev_cf.columnconfigure(0, weight=1)
        nav_frm = tk.Frame(prev_cf, bg='#0f172a')
        nav_frm.grid(row=1, column=0, sticky='ew')
        self._canvas_prev = FigureCanvasTkAgg(self._fig_prev, master=prev_cf)
        self._canvas_prev.get_tk_widget().grid(row=0, column=0, sticky='nsew')
        NavigationToolbar2Tk(self._canvas_prev, nav_frm).update()

        self.log = _log_widget(right)
        self.log.grid(row=2, column=0, sticky='ew', pady=(4,0))
        right.rowconfigure(2, weight=0)

        # Actualizar preview al cambiar shapes
        for v in [self.v_gshape, self.v_lshape, self.v_bshape,
                  self.v_gvar, self.v_lvar, self.v_bnom]:
            v.trace_add('write', lambda *_: self._update_preview())
        self._update_preview()

    def _pick_model(self):
        p = filedialog.askopenfilename(filetypes=[('RAW','*.raw'),('All','*.*')])
        if p: self.v_model.set(p)

    def _pick_outdir(self):
        p = filedialog.askdirectory()
        if p: self.v_outdir.set(p)

    def _load_model(self):
        raw = self.v_model.get().strip()
        if not raw:
            messagebox.showwarning('Model','Select a .raw file first.'); return
        _log(self.log, 'Loading model…', 'info')
        def worker():
            try:
                from pf_adapter import GridModel
                import contextlib, io
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    m = GridModel(raw, type_pf='AC')
                self._model = m
                self._gens  = m.get_generators()
                self._loads = m.get_loads()
                self.app.queue.put(('prof_loaded',
                                    len(self._gens), len(self._loads)))
            except Exception as e:
                self.app.queue.put(('prof_log', f'ERROR: {e}', 'err'))
        threading.Thread(target=worker, daemon=True).start()

    def _get_bess_profile(self, p_nom):
        shape = self.v_bshape.get()
        if shape == 'Charge night / Discharge day':
            return [-p_nom]*6 + [0.0]*6 + [p_nom]*6 + [0.0]*6
        elif shape == 'Discharge peak only':
            return [0.0]*17 + [p_nom]*4 + [0.0]*3
        elif shape == 'Flat charge':
            return [-p_nom]*24
        elif shape == 'Flat discharge':
            return [p_nom]*24
        else:
            return [p_nom]*24

    def _get_shape(self, key, variation_pct, base_val):
        """Devuelve lista de 24 valores escalados por base_val con variación."""
        import random, math
        profile = self._PROFILES.get(key)
        if profile is None:
            profile = [1.0]*24
        var = variation_pct / 100.0
        result = []
        for v in profile:
            noise = random.uniform(-var, var) if var > 0 else 0
            result.append(base_val * v * (1 + noise))
        return result

    def _update_preview(self):
        try:
            import numpy as np
            hours = list(range(24))
            g_shape = self._PROFILES.get(self.v_gshape.get(), [1.0]*24) or [1.0]*24
            l_shape = self._PROFILES.get(self.v_lshape.get(), [1.0]*24) or [1.0]*24
            b_vals  = self._get_bess_profile(self.v_bnom.get())

            gv = self.v_gvar.get() / 100
            lv = self.v_lvar.get() / 100

            for ax in self._axes_prev:
                ax.cla()
                ax.set_facecolor('#1e293b')
                ax.tick_params(colors='#94a3b8', labelsize=8)
                for sp in ax.spines.values():
                    sp.set_color('#334155')

            ax0, ax1, ax2 = self._axes_prev

            # gen
            y_g = [v * (1 + gv) for v in g_shape]
            y_g_lo = [v * (1 - gv) for v in g_shape]
            ax0.fill_between(hours, y_g_lo, y_g, alpha=0.3, color='#4ade80')
            ax0.plot(hours, g_shape, color='#4ade80', linewidth=1.5,
                     label=self.v_gshape.get())
            ax0.set_title('Generator (normalized)', color='white', fontsize=9)
            ax0.set_ylabel('p.u.', color='#94a3b8', fontsize=8)
            ax0.legend(fontsize=7, facecolor='#1e293b', labelcolor='white')
            ax0.grid(True, color='#334155', linewidth=0.5)
            ax0.set_xlim(0, 23)

            # load
            y_l = [v * (1 + lv) for v in l_shape]
            y_l_lo = [v * (1 - lv) for v in l_shape]
            ax1.fill_between(hours, y_l_lo, y_l, alpha=0.3, color='#60a5fa')
            ax1.plot(hours, l_shape, color='#60a5fa', linewidth=1.5,
                     label=self.v_lshape.get())
            ax1.set_title('Load (normalized)', color='white', fontsize=9)
            ax1.set_ylabel('p.u.', color='#94a3b8', fontsize=8)
            ax1.legend(fontsize=7, facecolor='#1e293b', labelcolor='white')
            ax1.grid(True, color='#334155', linewidth=0.5)
            ax1.set_xlim(0, 23)

            # bess
            colors = ['#ef4444' if v < 0 else '#4ade80' for v in b_vals]
            ax2.bar(hours, b_vals, color=colors, alpha=0.8)
            ax2.axhline(0, color='white', linewidth=0.5)
            ax2.set_title(f'BESS — {self.v_bshape.get()}', color='white', fontsize=9)
            ax2.set_xlabel('Hour', color='#94a3b8', fontsize=8)
            ax2.set_ylabel('MW (+ discharge)', color='#94a3b8', fontsize=8)
            ax2.grid(True, color='#334155', linewidth=0.5, axis='y')
            ax2.set_xlim(-0.5, 23.5)

            self._fig_prev.suptitle('Profile Preview — 24 hours',
                                    color='white', fontsize=10)
            self._fig_prev.tight_layout(pad=2.0)
            self._canvas_prev.draw()
        except Exception:
            pass

    def _generate(self):
        if self._model is None:
            messagebox.showwarning('Model','Load the model first.'); return
        outdir = self.v_outdir.get().strip()
        if not outdir:
            messagebox.showwarning('Output','Select an output folder.'); return
        _log(self.log, 'Generating CSV profiles…', 'info')
        def worker():
            try:
                import pandas as pd, random, pathlib as pl
                out = pl.Path(outdir)
                out.mkdir(parents=True, exist_ok=True)
                gv = self.v_gvar.get()
                lv = self.v_lvar.get()
                g_shape = self._PROFILES.get(self.v_gshape.get(), [1.0]*24) or [1.0]*24
                l_shape = self._PROFILES.get(self.v_lshape.get(), [1.0]*24) or [1.0]*24
                b_vals  = self._get_bess_profile(self.v_bnom.get())

                # generadores
                gen_data = {}
                for g in self._gens:
                    gen_data[g.name] = [
                        round(float(g.P) * v * (1 + random.uniform(-gv/100, gv/100)), 4)
                        for v in g_shape
                    ]
                gp = str(out / 'generators_profile.csv')
                pd.DataFrame(gen_data).to_csv(gp, index=False)

                # cargas
                load_data = {}
                for ld in self._loads:
                    load_data[ld.name] = [
                        round(float(ld.P) * v * (1 + random.uniform(-lv/100, lv/100)), 4)
                        for v in l_shape
                    ]
                lp = str(out / 'loads_profile.csv')
                pd.DataFrame(load_data).to_csv(lp, index=False)

                # BESS
                bp = str(out / 'bess_profile.csv')
                pd.DataFrame({'p_bess': b_vals}).to_csv(bp, index=False)

                self.app.queue.put(('prof_done', gp, lp, bp))
            except Exception as e:
                self.app.queue.put(('prof_log', f'ERROR: {e}', 'err'))
        threading.Thread(target=worker, daemon=True).start()

    def handle_queue(self, msg):
        t = msg[0]
        if t == 'prof_loaded':
            _, ng, nl = msg
            _log(self.log, f'Model loaded: {ng} generators, {nl} loads.', 'ok')
            self.btn_gen.config(state='normal')
        elif t == 'prof_log':
            _log(self.log, msg[1], msg[2])
        elif t == 'prof_done':
            _, gp, lp, bp = msg
            _log(self.log, f'Generators: {gp}', 'ok')
            _log(self.log, f'Loads:      {lp}', 'ok')
            _log(self.log, f'BESS:       {bp}', 'ok')
            _log(self.log, 'All profiles saved.', 'ok')

# ===========================================================================
# Best Result Dialog
# ===========================================================================
class _BestResultDialog(tk.Toplevel):
    """
    Popup Toplevel que muestra la mejor barra recomendada.
    tool='hc'  : barra con mayor HC, comparada vs promedio.
    tool='osp' : barra con menor índice compuesto, mejora vs caso base.
    """
    def __init__(self, parent, tool, results, db_path=None, type_pf='AC'):
        super().__init__(parent)
        self.title('Best Result' if tool == 'hc' else 'Optimal Placement')
        self.resizable(False, False)
        self.configure(bg=C_BG)
        self.grab_set()

        if tool == 'hc':
            self._build_hc(results)
        else:
            self._build_osp(results, db_path, type_pf)

        self.update_idletasks()
        pw = parent.winfo_rootx() + parent.winfo_width()  // 2
        ph = parent.winfo_rooty() + parent.winfo_height() // 2
        w, h = self.winfo_width(), self.winfo_height()
        self.geometry(f'+{pw - w//2}+{ph - h//2}')

    # ---- HC ----
    def _build_hc(self, results):
        if not results:
            self._no_data(); return

        # results = [(bus, hc_mw, hour), ...]
        best     = max(results, key=lambda r: r[1])
        bus, hc, hour = best
        avg      = sum(r[1] for r in results) / len(results)
        pct_over = (hc - avg) / avg * 100 if avg else 0

        self._header('Recommended Connection Point', C_OK)

        body = tk.Frame(self, bg=C_BG, padx=24, pady=16)
        body.pack(fill='both', expand=True)

        # badge
        badge = tk.Frame(body, bg=C_OK, padx=16, pady=8)
        badge.pack(pady=(0, 14))
        tk.Label(badge, text=f'Bus  {bus}', font=('Segoe UI', 16, 'bold'),
                 bg=C_OK, fg='white').pack()
        tk.Label(badge, text='Best Hosting Capacity', font=FONT_SM,
                 bg=C_OK, fg='white').pack()

        metrics = [
            ('Hosting Capacity',    f'{hc:.1f} MW'),
            ('Critical hour',       f'h = {hour}'),
            ('Network average HC',  f'{avg:.1f} MW'),
            ('Above average',       f'+{pct_over:.1f} %'),
            ('Buses evaluated',     str(len(results))),
        ]
        self._metrics_table(body, metrics, C_OK)
        self._footer()

    # ---- OSP ----
    def _build_osp(self, results, db_path, type_pf):
        if not results:
            self._no_data(); return

        # results = [(bus, avg_loss, avg_loading, avg_vm), ...]
        # Índice compuesto: normalizar cada métrica y ponderar
        losses   = [r[1] for r in results]
        loadings = [r[2] for r in results]
        vms      = [abs(r[3] - 1.0) for r in results]   # desviación de 1 pu

        def norm(vals):
            mn, mx = min(vals), max(vals)
            if mx == mn: return [0.0] * len(vals)
            return [(v - mn) / (mx - mn) for v in vals]

        nl = norm(losses); nld = norm(loadings); nv = norm(vms)
        indices = [0.5*nl[i] + 0.3*nld[i] + 0.2*nv[i] for i in range(len(results))]
        best_i  = indices.index(min(indices))
        best    = results[best_i]
        bus, loss, loading, vm = best

        # caso base desde DB
        base_loss = base_loading = base_vm = None
        if db_path:
            try:
                import sqlite3
                conn = sqlite3.connect(db_path)
                row  = conn.execute(
                    'SELECT AVG(sum_loss), AVG(avg_loading), AVG(avg_vm) '
                    'FROM resultados_pf WHERE bus_name="base"'
                ).fetchone()
                conn.close()
                if row and row[0] is not None:
                    base_loss, base_loading, base_vm = row
            except Exception:
                pass

        self._header('Optimal BESS Placement', C_WARN)

        body = tk.Frame(self, bg=C_BG, padx=24, pady=16)
        body.pack(fill='both', expand=True)

        badge = tk.Frame(body, bg=C_WARN, padx=16, pady=8)
        badge.pack(pady=(0, 14))
        tk.Label(badge, text=f'Bus  {bus}', font=('Segoe UI', 16, 'bold'),
                 bg=C_WARN, fg='white').pack()
        tk.Label(badge, text='Lowest composite index', font=FONT_SM,
                 bg=C_WARN, fg='white').pack()

        metrics = [
            ('Avg losses',          f'{loss:.3f} MW'),
            ('Avg loading',         f'{loading:.2f} %'),
            ('Avg voltage',         f'{vm:.4f} pu'),
            ('Composite index',     f'{indices[best_i]:.4f}'),
            ('Buses evaluated',     str(len(results))),
        ]

        if base_loss is not None:
            dloss    = (base_loss - loss) / base_loss * 100 if base_loss else 0
            dloading = (base_loading - loading) / base_loading * 100 if base_loading else 0
            metrics += [
                ('Loss reduction vs base',     f'{dloss:+.1f} %'),
                ('Loading improvement vs base', f'{dloading:+.1f} %'),
            ]
            if type_pf == 'AC' and base_vm is not None:
                dvm = abs(base_vm - 1.0) - abs(vm - 1.0)
                metrics.append(('Voltage deviation improvement', f'{dvm*100:+.2f} %'))

        self._metrics_table(body, metrics, C_WARN)
        self._footer()

    # ---- helpers ----
    def _header(self, title, color):
        hdr = tk.Frame(self, bg=color, padx=20, pady=10)
        hdr.pack(fill='x')
        tk.Label(hdr, text=title, font=FONT_HEAD, bg=color, fg='white').pack(anchor='w')

    def _metrics_table(self, parent, metrics, accent):
        tbl = tk.Frame(parent, bg=C_BG)
        tbl.pack(fill='x')
        for i, (label, value) in enumerate(metrics):
            bg = '#e8f5e9' if i % 2 == 0 else C_BG
            row = tk.Frame(tbl, bg=bg, pady=4, padx=8)
            row.pack(fill='x')
            tk.Label(row, text=label, font=FONT_UI, bg=bg,
                     fg=C_MUTED, width=30, anchor='w').pack(side='left')
            tk.Label(row, text=value, font=FONT_BOLD, bg=bg,
                     fg=accent, anchor='e').pack(side='right')

    def _footer(self):
        tk.Frame(self, bg=C_BG, height=8).pack()
        ttk.Button(self, text='Close', command=self.destroy).pack(pady=(0, 14))

    def _no_data(self):
        self._header('No results available', C_ERR)
        tk.Label(self, text='Run the calculation first.',
                 font=FONT_UI, bg=C_BG, fg=C_MUTED).pack(padx=24, pady=24)
        ttk.Button(self, text='Close', command=self.destroy).pack(pady=(0, 14))


# ===========================================================================
# Main app
# ===========================================================================
class EmergeApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('Emerge Tools — v2')
        self.geometry('1300x840')
        self.minsize(1000, 680)
        self.configure(bg=C_BG)
        self.queue    = queue.Queue()
        self._alive   = True
        self._after_id = None
        self.protocol('WM_DELETE_WINDOW', self._on_close)
        self._set_icon()
        self._setup_styles()
        self._build_header()
        self._build_notebook()
        self._build_statusbar()
        self._after_id = self.after(80, self._poll_queue)

    def _set_icon(self):
        # Busca icon.png junto al ejecutable o al script
        for candidate in [
            pathlib.Path(__file__).parent / 'icon.png',
            pathlib.Path(getattr(__import__('sys'), '_MEIPASS', '')) / 'icon.png',
        ]:
            if candidate.exists():
                try:
                    img = tk.PhotoImage(file=str(candidate))
                    self.iconphoto(True, img)
                except Exception:
                    pass
                break

    def _on_close(self):
        self._alive = False
        if self._after_id:
            try: self.after_cancel(self._after_id)
            except Exception: pass
        self.quit()
        self.destroy()
        sys.exit(0)

    def _setup_styles(self):
        s = ttk.Style(self); s.theme_use('clam')
        s.configure('TFrame',       background=C_BG)
        s.configure('TLabel',       background=C_BG, font=FONT_UI)
        s.configure('TButton',      font=FONT_UI,  padding=6)
        s.configure('TEntry',       font=FONT_UI)
        s.configure('TSpinbox',     font=FONT_UI)
        s.configure('TCombobox',    font=FONT_UI)
        s.configure('TRadiobutton', background=C_PANEL, font=FONT_UI)
        s.configure('TCheckbutton', background=C_PANEL, font=FONT_UI)
        s.configure('Treeview',     font=FONT_UI, rowheight=26)
        s.configure('Treeview.Heading', font=FONT_BOLD)
        s.configure('TNotebook.Tab', font=FONT_BOLD, padding=(14,6))

    def _build_header(self):
        hdr = tk.Frame(self, bg=C_HEADER, height=52)
        hdr.pack(fill='x'); hdr.pack_propagate(False)
        tk.Label(hdr, text='EMERGE TOOLS', font=('Segoe UI',16,'bold'),
                 bg=C_HEADER, fg='white').pack(side='left', padx=16, pady=8)
        tk.Label(hdr, text='Power Systems Analysis Platform',
                 font=('Segoe UI',11), bg=C_HEADER, fg='#94a3b8'
                 ).pack(side='left', padx=4, pady=8)

    def _build_notebook(self):
        self.nb = ttk.Notebook(self)
        self.nb.pack(fill='both', expand=True, padx=6, pady=6)
        self.tab_conv = ConverterTab(self.nb, self)
        self.tab_hc   = HostingTab(self.nb, self)
        self.tab_osp  = StorageTab(self.nb, self)
        self.tab_net  = NetworkTab(self.nb, self)
        self.tab_prof = ProfileTab(self.nb, self)
        self.nb.add(self.tab_conv, text='  RAW \u2194 Excel  ')
        self.nb.add(self.tab_hc,   text='  Hosting Capacity  ')
        self.nb.add(self.tab_osp,  text='  Storage Placement  ')
        self.nb.add(self.tab_net,  text='  Network Viewer  ')
        self.nb.add(self.tab_prof, text='  Profile Generator  ')

    def _build_statusbar(self):
        bar = tk.Frame(self, bg=C_HEADER, height=26)
        bar.pack(fill='x', side='bottom'); bar.pack_propagate(False)
        self._sv  = tk.StringVar(value='Ready.')
        self._slbl = tk.Label(bar, textvariable=self._sv,
                              font=('Segoe UI',10), bg=C_HEADER,
                              fg='#94a3b8', anchor='w')
        self._slbl.pack(side='left', padx=12, fill='y')

    def set_status(self, text, color='#94a3b8'):
        self._sv.set(text); self._slbl.config(fg=color)

    def _poll_queue(self):
        if not self._alive: return
        try:
            while True:
                msg = self.queue.get_nowait()
                t = msg[0]
                if t == 'status':          self.set_status(msg[1], msg[2])
                elif t.startswith('conv_'): self.tab_conv.handle_queue(msg)
                elif t.startswith('hc_'):   self.tab_hc.handle_queue(msg)
                elif t.startswith('osp_'):  self.tab_osp.handle_queue(msg)
                elif t.startswith('net_'):  self.tab_net.handle_queue(msg)
                elif t.startswith('prof_'): self.tab_prof.handle_queue(msg)
        except queue.Empty:
            pass
        if self._alive:
            self._after_id = self.after(80, self._poll_queue)


if __name__ == '__main__':
    app = EmergeApp()
    app.mainloop()
