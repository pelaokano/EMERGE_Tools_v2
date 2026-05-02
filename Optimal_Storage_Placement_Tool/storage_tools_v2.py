import logging
logging.basicConfig(format='%(levelname)s:%(message)s', level=logging.INFO)

import pathlib
import sys
import sqlite3
import random
from datetime import datetime

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from tqdm import tqdm
from rich.console import Console
from rich.table import Table

_HERE    = pathlib.Path(__file__).parent.resolve()
_ADAPTER = (_HERE.parent / 'pf_adapter').resolve()
if str(_ADAPTER) not in sys.path:
    sys.path.insert(0, str(_ADAPTER))

from pf_adapter import GridModel, PFResult

import utils_tools_v2 as ut
import logos


class ManagerSqlite:
    def __init__(self, path, extension='.db'):
        self.path = path
        self.extension = extension
        self.connection = None

    def __enter__(self):
        self.connection = sqlite3.connect(f'{self.path}{self.extension}')
        return self.connection

    def __exit__(self, exc_type, exc_val, exc_tb):
        if exc_type is not None:
            self.connection.rollback()
            raise ValueError(f"[ERROR]: {exc_type.__name__} - {exc_val}")
        else:
            self.connection.commit()
        self.connection.close()


class WorkerGridCal:

    def __init__(self, name_model):
        self.name_model  = name_model
        self.model       = None
        self.list_branch = []
        self.list_buses  = []
        self.list_loads  = []
        self.list_generators = []
        self.name_result_with_date = datetime.now().strftime('%Y%m%d_%H%M%S')

    def open_model(self, type_pf='AC'):
        self.type_pf = type_pf.upper()
        if self.type_pf == 'DC':
            logging.warning(
                'Storage Placement con DC: Ploss=0 siempre, delta_loss sera 0 para todos los buses.'
            )
        self.model       = GridModel(self.name_model, type_pf=self.type_pf)
        self.list_branch = self.model.get_branches()
        self.list_buses  = self.model.get_buses()

        result_base = self.model.run()
        if not result_base.converged:
            raise ValueError('El flujo de potencia base no converge.')
        self._result_base = result_base

    def load_base_case(self):
        result = self._result_base
        if not result.converged:
            return

        results_branch = result.get_branch_df()
        results_bus    = result.get_bus_df()

        sum_loss    = results_branch['Ploss'].sum()
        avg_loading = results_branch['loading'].mean()
        std_loading = results_branch['loading'].std()
        avg_vm      = results_bus['Vm'].mean()
        std_vm      = results_bus['Vm'].std()

        name_db = f'results_storage_{self.name_result_with_date}'
        with ManagerSqlite(path=name_db) as conn:
            cursor = conn.cursor()
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS resultados_pf (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    bus_name    TEXT,
                    hour        INTEGER,
                    sum_loss    REAL,
                    avg_loading REAL,
                    std_loading REAL,
                    avg_vm      REAL,
                    std_vm      REAL)''')
            cursor.execute('''
                INSERT INTO resultados_pf
                    (bus_name, hour, sum_loss, avg_loading, std_loading, avg_vm, std_vm)
                VALUES (?, ?, ?, ?, ?, ?, ?)''',
                ('base', -1, sum_loss, avg_loading, std_loading, avg_vm, std_vm))


class OptimalStorage(WorkerGridCal):

    def __init__(self, name_model='caso.raw', profiles_generators=None,
                 profiles_loads=None, profile_bess=None,
                 type_pf='AC', list_buses=['all'], period_time=24,
                 result2sqlite=True, result2excel=False):

        super().__init__(name_model)
        self.open_model(type_pf=type_pf)
        self.load_base_case()

        # capturar valores base de generadores y cargas
        self.list_generators = self.model.get_generators()
        self.list_loads      = self.model.get_loads()
        self.dict_generators = {gen.name: [gen.P, gen.Pf] for gen in self.list_generators}
        self.dict_loads      = {load.name: [load.P, load.Q] for load in self.list_loads}

        # filtrar buses
        all_buses = self.model.get_buses()
        if len(list_buses) == 1 and str(list_buses[0]).lower() == 'all':
            self.list_buses = all_buses
        elif list_buses:
            target = set(list_buses)
            self.list_buses = [b for b in all_buses if b.name in target]
            if not self.list_buses:
                raise ValueError('The list of buses does not correspond to any buses in the electrical model.')

        self.list_name_buses = [b.name for b in self.list_buses]

        if profiles_generators:
            self.profiles_generators = pd.read_csv(profiles_generators)
        else:
            self.profiles_generators = None

        if profiles_loads:
            self.profiles_loads = pd.read_csv(profiles_loads)
        else:
            self.profiles_loads = None

        if profile_bess:
            self.profile_bess = pd.read_csv(profile_bess)
        else:
            self.profile_bess = None

        self.period_time   = period_time
        self.result2sqlite = result2sqlite
        self.result2excel  = result2excel
        self.results_query = None
        self.curve_base    = None

    def generate_curve_duck(self, add_noise=False):
        hours      = np.arange(24)
        base_curve = 1 - np.exp(-((hours - 14) ** 2) / 18) + 0.1 * np.sin(hours / 2)
        normalized = (base_curve - base_curve.min()) / (base_curve.max() - base_curve.min())
        scaled     = normalized * 0.6 + 0.4   # [0.4, 1.0]
        if add_noise:
            scaled = scaled * (1 + np.random.normal(0.0, 0.05, scaled.shape))
        self.curve_base = np.clip(scaled, 0.4, 1.0)

    def get_bus_for_name(self, name_bus):
        return next((b for b in self.list_buses if b.name == name_bus), None)

    def validate_profiles(self):
        if self.profiles_generators is not None and not self.profiles_generators.empty:
            for gen in self.list_generators:
                if gen.name not in self.profiles_generators.columns:
                    logging.warning(f"Generator: '{gen.name}' not found in generators profiles.")

        if self.profiles_loads is not None and not self.profiles_loads.empty:
            for load in self.list_loads:
                if load.name not in self.profiles_loads.columns:
                    logging.warning(f"Load: '{load.name}' not found in loads profiles.")

    def calculate_pf_time(self, p_battery_nom=20):
        self.generate_curve_duck()
        self.validate_profiles()

        total_iterations = self.period_time * len(self.list_name_buses)

        if self.result2sqlite:
            db_path  = f'results_storage_{self.name_result_with_date}.db'
            self.conn = sqlite3.connect(db_path)
            cursor   = self.conn.cursor()
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS convergence_errors (
                    id         INTEGER PRIMARY KEY AUTOINCREMENT,
                    bus_name   TEXT,
                    hour       INTEGER,
                    power_mw   REAL,
                    error_type TEXT)''')
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS resultados_pf (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    bus_name    TEXT,
                    hour        INTEGER,
                    sum_loss    REAL,
                    avg_loading REAL,
                    std_loading REAL,
                    avg_vm      REAL,
                    std_vm      REAL)''')
            self.conn.commit()

        with tqdm(total=total_iterations, desc="Progreso Total") as pbar:
            for name_bus in self.list_name_buses:
                bus_proxy = self.get_bus_for_name(name_bus)
                if bus_proxy is None:
                    raise ValueError(f'Bus {name_bus} no encontrado en el modelo.')

                bess = self.model.add_battery(bus_proxy, P_MW=0.0)

                for i in range(self.period_time):
                    value_base = self.curve_base[i % len(self.curve_base)]

                    # perfil bateria
                    if self.profile_bess is None or self.profile_bess.empty:
                        bess.P = p_battery_nom * random.uniform(-1, 1)
                    else:
                        bess.P = float(self.profile_bess['p_bess'].to_list()[i])

                    # perfil generadores
                    for gen in self.list_generators:
                        if self.profiles_generators is not None and \
                                not self.profiles_generators.empty and \
                                gen.name in self.profiles_generators.columns:
                            p_gen = self.profiles_generators[gen.name].to_list()[i]
                        else:
                            p_gen = self.dict_generators[gen.name][0] * value_base

                        if isinstance(p_gen, (float, int)):
                            gen.P = float(p_gen) * 0.25
                        else:
                            gen.P = float(self.dict_generators[gen.name][0]) * value_base

                    # perfil cargas
                    for load in self.list_loads:
                        if self.profiles_loads is not None and \
                                not self.profiles_loads.empty and \
                                load.name in self.profiles_loads.columns:
                            p_load = self.profiles_loads[load.name].to_list()[i]
                        else:
                            p_load = self.dict_loads[load.name][0] * value_base

                        if isinstance(p_load, (float, int)):
                            load.P = float(p_load) * 0.25
                        else:
                            load.P = float(self.dict_loads[load.name][0]) * value_base

                    result_pf  = self.model.run()
                    converged  = result_pf.converged

                    if not converged:
                        logging.info(f'bus: {name_bus}, hora: {i}, no converge')
                        if self.result2sqlite:
                            cursor.execute(
                                'INSERT INTO convergence_errors (bus_name, hour, power_mw, error_type) VALUES (?,?,?,?)',
                                (name_bus, i, float(bess.P), 'osp_diverged'))
                            self.conn.commit()
                        pbar.update(1)
                        continue

                    results_branch = result_pf.get_branch_df()
                    results_bus    = result_pf.get_bus_df()

                    # normalizar indices
                    results_branch = results_branch.reset_index()
                    results_bus    = results_bus.reset_index().rename(columns={'nombre': 'name_bus'})

                    results_branch['loading']  = results_branch['loading'].abs()
                    results_branch['Ploss']    = results_branch['Ploss'].abs()

                    results_branch['name_bus2'] = name_bus
                    results_bus['name_bus2']    = name_bus
                    results_branch['hour']      = i
                    results_bus['hour']         = i
                    results_branch['converged'] = converged
                    results_bus['converged']    = converged

                    sum_loss    = results_branch['Ploss'].sum()
                    avg_loading = results_branch['loading'].mean()
                    std_loading = results_branch['loading'].std()
                    avg_vm      = results_bus['Vm'].mean()
                    std_vm      = results_bus['Vm'].std()

                    if self.result2sqlite:
                        results_branch.to_sql('table_branch', self.conn, if_exists='append', index=False)
                        results_bus.to_sql(   'table_bus',    self.conn, if_exists='append', index=False)
                        cursor.execute('''
                            INSERT INTO resultados_pf
                                (bus_name, hour, sum_loss, avg_loading, std_loading, avg_vm, std_vm)
                            VALUES (?, ?, ?, ?, ?, ?, ?)''',
                            (name_bus, i, sum_loss, avg_loading, std_loading, avg_vm, std_vm))
                        self.conn.commit()

                    pbar.update(1)

                self.model.delete_battery(bess)
                bess = None

        if self.result2sqlite:
            self.conn.close()
            self.conn = None

    def process_result(self, name_db=None):
        if not name_db:
            name_db = f'results_storage_{self.name_result_with_date}'

        with ManagerSqlite(path=name_db) as conn:
            cursor = conn.cursor()
            query  = cursor.execute('''
                SELECT bus_name,
                       AVG(sum_loss) AS avg_loss,
                       (SELECT sum_loss FROM resultados_pf WHERE hour = -1) - AVG(sum_loss) AS delta_loss
                FROM resultados_pf
                WHERE hour >= 0
                GROUP BY bus_name
                ORDER BY delta_loss DESC
                LIMIT 10
            ''')
            self.results_query = query.fetchall()

        if self.results_query:
            self.results_query = sorted(self.results_query, key=lambda x: x[1], reverse=True)

            export = pd.DataFrame(
                self.results_query,
                columns=['Name SE', 'Average Losses', 'Difference in Losses']
            )
            export.to_excel(f'summary_results_storage_{self.name_result_with_date}.xlsx')

            console = Console()
            table   = Table()
            table.add_column("Name SE",             style="green", justify="center")
            table.add_column("Average Losses",      style="green", justify="center")
            table.add_column("Decrease in Losses",  style="green", justify="center")

            for row in self.results_query:
                table.add_row(row[0], str(round(row[1], 4)), str(round(row[2], 4)))

            console.print("[bold green]Optimal Storage Placement:[/bold green]\n")
            console.print(table)

    def manager_kpi(self, name_db=None):
        if not name_db:
            name_db = f'results_storage_{self.name_result_with_date}'

        exes = [(0, 0), (0, 1), (0, 2), (1, 0), (1, 1), (1, 2)]

        # loading vs hour
        fig, axs = plt.subplots(2, 3, figsize=(15, 8))
        fig.suptitle("Loading", fontsize=16)
        with ManagerSqlite(path=name_db) as conn:
            cursor = conn.cursor()
            for i, row in enumerate(self.results_query[:6]):
                query = cursor.execute('''
                    SELECT name_branch, loading, hour
                    FROM table_branch
                    WHERE name_branch IN (
                        SELECT name_branch FROM table_branch
                        WHERE name_bus2 = ?
                        GROUP BY name_branch
                        ORDER BY AVG(loading) DESC
                        LIMIT 5
                    ) AND name_bus2 = ?
                    ORDER BY name_branch
                ''', (row[0], row[0]))
                data = pd.DataFrame(query.fetchall(), columns=['branch', 'loading', 'hour'])
                j, k = exes[i]
                for bra in data['branch'].unique():
                    d = data[data['branch'] == bra]
                    axs[j, k].scatter(d['hour'], d['loading'], label=bra)
                axs[j, k].set_title(f'Loading vs Hours, BESS in {row[0]}')
                axs[j, k].set_xlabel("Hours [H]")
                axs[j, k].set_ylabel("Loading [%]")
                axs[j, k].legend(fontsize='x-small')
                axs[j, k].grid(True)
        plt.tight_layout()

        # loss vs hour — solo en AC
        if self.type_pf == 'AC':
            fig, axs = plt.subplots(2, 3, figsize=(15, 8))
            fig.suptitle("Power vs Loss", fontsize=16)
            with ManagerSqlite(path=name_db) as conn:
                cursor = conn.cursor()
                for i, row in enumerate(self.results_query[:6]):
                    query = cursor.execute('''
                        SELECT name_branch, Ploss, hour
                        FROM table_branch
                        WHERE name_branch IN (
                            SELECT name_branch FROM table_branch
                            WHERE name_bus2 = ?
                            GROUP BY name_branch
                            ORDER BY AVG(Ploss) DESC
                            LIMIT 5
                        ) AND name_bus2 = ?
                        ORDER BY name_branch
                    ''', (row[0], row[0]))
                    data = pd.DataFrame(query.fetchall(), columns=['branch', 'loss', 'hour'])
                    j, k = exes[i]
                    for bra in data['branch'].unique():
                        d = data[data['branch'] == bra]
                        axs[j, k].scatter(d['hour'], d['loss'], label=bra)
                    axs[j, k].set_title(f'Loss vs Hours, BESS in {row[0]}')
                    axs[j, k].set_xlabel("Hours [H]")
                    axs[j, k].set_ylabel("Loss [MW]")
                    axs[j, k].legend(fontsize='x-small')
                    axs[j, k].grid(True)
            plt.tight_layout()

        # tension vs hour
        fig, axs = plt.subplots(2, 3, figsize=(15, 8))
        fig.suptitle("Voltage variation", fontsize=16)
        with ManagerSqlite(path=name_db) as conn:
            cursor = conn.cursor()
            for i, row in enumerate(self.results_query[:6]):
                query = cursor.execute('''
                    SELECT name_bus, Vm, hour
                    FROM table_bus
                    WHERE name_bus IN (
                        SELECT name_bus FROM table_bus
                        WHERE name_bus2 = ?
                        GROUP BY name_bus
                        ORDER BY ABS(AVG(Vm * Vm) - AVG(Vm) * AVG(Vm)) DESC
                        LIMIT 5
                    ) AND name_bus2 = ?
                    ORDER BY name_bus
                ''', (row[0], row[0]))
                data = pd.DataFrame(query.fetchall(), columns=['bus', 'vm', 'hour'])
                j, k = exes[i]
                for b in data['bus'].unique():
                    d = data[data['bus'] == b]
                    axs[j, k].scatter(d['hour'], d['vm'], label=b)
                axs[j, k].set_title(f'Voltage vs Hours, BESS in {row[0]}')
                axs[j, k].set_xlabel("Hours [H]")
                axs[j, k].set_ylabel("Voltage [pu]")
                axs[j, k].legend(fontsize='x-small')
                axs[j, k].grid(True)
        plt.tight_layout()
        plt.show()

    def export_results_to_excel(self, name_db=None):
        if not name_db:
            name_db = f'results_storage_{self.name_result_with_date}'

        if self.result2excel:
            with ManagerSqlite(path=name_db) as conn:
                pd.read_sql_query("SELECT * FROM table_branch", conn).to_excel(
                    f'summary_{name_db}_branch.xlsx', index=False, engine='openpyxl')
                pd.read_sql_query("SELECT * FROM table_bus", conn).to_excel(
                    f'summary_{name_db}_bus.xlsx', index=False, engine='openpyxl')


def run_optimal_storage_placement():
    console = ut.InteractiveArgConsole()

    console.add_argument('name_model', type=str, default='caso.raw',
                         help="Model file for power flow (.raw)", validator=ut.validate_file_exists)
    console.add_argument('list_buses', nargs='*', default=['all'],
                         help="List of buses to evaluate, separate with semicolon (;).")
    console.add_argument('period_time', type=int, default=24,
                         help="Period for calculation (hours)")
    console.add_argument('profiles_generators', type=str, default=None,
                         help="CSV profile for generators", validator=ut.validate_file_exists_csv)
    console.add_argument('profiles_loads', type=str, default=None,
                         help="CSV profile for loads", validator=ut.validate_file_exists_csv)
    console.add_argument('profile_bess', type=str, default=None,
                         help="CSV profile for BESS", validator=ut.validate_file_exists_csv)
    console.add_argument('result2excel', help="Save to Excel", action='store_true',
                         validator=ut.validate_bool_flag)
    console.add_argument('type_pf', type=str, default='AC',
                         help="Type of power flow: AC or DC", validator=ut.validate_type_pf)

    print(logos.logo_storage)
    print("Emerge Project and Circe Technology Center\n")

    args = console.prompt_arguments()
    if args is None:
        return

    storage = OptimalStorage(**args)
    storage.calculate_pf_time()
    storage.process_result()
    storage.manager_kpi()
    storage.export_results_to_excel()


def main():
    print(logos.logo_circe)
    print()
    while True:
        run_optimal_storage_placement()
        again = input("\nDo you want to run another analysis? (y/n): ").strip().lower()
        if again not in ['y', 'yes']:
            print("Exiting Optimal Storage Placement Tool.")
            break


if __name__ == '__main__':
    main()
