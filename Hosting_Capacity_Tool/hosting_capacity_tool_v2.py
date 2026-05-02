import logging
logging.basicConfig(format='%(levelname)s:%(message)s', level=logging.INFO)

import pathlib
import sys
import pandas as pd
import sqlite3
from datetime import datetime
import os
from rich.console import Console
from rich.table import Table
from tqdm import tqdm
import matplotlib.pyplot as plt
import numpy as np

_HERE      = pathlib.Path(__file__).parent.resolve()
_ADAPTER   = (_HERE.parent / 'pf_adapter').resolve()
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
            print(f"[ERROR] Se produjo una excepcion: {exc_type.__name__} - {exc_val}")
            self.connection.rollback()
        else:
            self.connection.commit()
        self.connection.close()


class HostingCapacity:

    def __init__(self, name_model='caso.raw', list_hours=[], power_down=0,
                 power_up=100, power_step=5, list_buses=['all'], result2sqlite=True,
                 result2excel=False, verbose=False, profiles_generators=None,
                 profiles_loads=None, type_pf='AC'):
        self.name_model   = name_model
        self.list_hours   = list_hours
        self.power_down   = power_down
        self.power_up     = power_up
        self.power_step   = power_step
        self.list_buses   = list_buses
        self.verbose      = verbose
        self.result2sqlite = result2sqlite
        self.result2excel  = result2excel
        self.type_pf      = type_pf.upper()

        self.model        = None
        self.list_branchs = []
        self.conn         = None
        self.results_query = None
        self.name_result_with_date = datetime.now().strftime('%Y%m%d_%H%M%S')

        if profiles_generators:
            self.profiles_generators = pd.read_csv(profiles_generators)
        else:
            self.profiles_generators = None

        if profiles_loads:
            self.profiles_loads = pd.read_csv(profiles_loads)
        else:
            self.profiles_loads = None

        self.list_generators = None
        self.list_loads      = None

    def validate_profiles(self):
        if self.model:
            self.list_generators = self.model.get_generators()
            self.list_loads      = self.model.get_loads()

            if self.profiles_generators is not None and not self.profiles_generators.empty:
                for gen in self.list_generators:
                    if gen.name not in self.profiles_generators.columns:
                        raise ValueError(f"Generator: '{gen.name}' not found in generators profiles.")

            if self.profiles_loads is not None and not self.profiles_loads.empty:
                for load in self.list_loads:
                    if load.name not in self.profiles_loads.columns:
                        raise ValueError(f"Load: '{load.name}' not found in loads profiles.")

    def open_model(self):
        self.model = GridModel(self.name_model, type_pf=self.type_pf)

        self.list_branchs = self.model.get_branches()

        all_buses = self.model.get_buses()
        if len(self.list_buses) == 1 and str(self.list_buses[0]).lower() == 'all':
            self.list_buses = all_buses
        else:
            target = set(self.list_buses)
            self.list_buses = [b for b in all_buses if b.name in target]
            if not self.list_buses:
                raise ValueError('The list of buses does not correspond to any buses in the electrical model.')

        result_base = self.model.run()
        if not result_base.converged:
            logging.info('The power flow does not converge.')

    def _init_convergence_table(self):
        self.conn.execute('''
            CREATE TABLE IF NOT EXISTS convergence_errors (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                bus_name   TEXT,
                hour       INTEGER,
                power_mw   REAL,
                error_type TEXT)''')
        self.conn.commit()

    def _log_convergence_error(self, bus_name, hour, power_mw, error_type='hc_diverged'):
        self.conn.execute(
            'INSERT INTO convergence_errors (bus_name, hour, power_mw, error_type) VALUES (?,?,?,?)',
            (bus_name, hour, float(power_mw), error_type))
        self.conn.commit()

    def calculate_hosting(self):
        self.validate_profiles()

        if self.result2sqlite:
            self.conn = sqlite3.connect(f'results_{self.name_result_with_date}.db')
            self._init_convergence_table()

        results_total_branch = pd.DataFrame()
        results_total_bus    = pd.DataFrame()

        if not self.list_hours:
            self.list_hours = [0]

        total_iterations = len(self.list_hours) * len(self.list_buses)

        with tqdm(total=total_iterations, desc="Progreso Total") as pbar:
            for hour in self.list_hours:
                # aplicar perfil de generadores
                if self.profiles_generators is not None and self.list_generators:
                    for gen in self.list_generators:
                        if gen.name in self.profiles_generators.columns:
                            p_gen = self.profiles_generators[gen.name].to_list()[hour]
                            if isinstance(p_gen, (float, int)):
                                gen.P = float(p_gen)

                # aplicar perfil de cargas
                if self.profiles_loads is not None and self.list_loads:
                    for load in self.list_loads:
                        if load.name in self.profiles_loads.columns:
                            p_load = self.profiles_loads[load.name].to_list()[hour]
                            if isinstance(p_load, (float, int)):
                                load.P = float(p_load)

                for bus in self.list_buses:
                    name_bus = str(bus.name)

                    gen = self.model.add_generator(bus, P_MW=0.0)

                    for p in range(self.power_down, self.power_up, self.power_step):
                        gen.P = float(p)
                        result_pf = self.model.run()
                        converged = result_pf.converged

                        if not converged:
                            logging.info(
                                f'bus: {name_bus}, potencia: {p}, gen: {gen.name}, no converge'
                            )
                            if self.result2sqlite:
                                self._log_convergence_error(name_bus, hour, p, 'hc_diverged')
                            continue

                        if self.verbose:
                            logging.info(
                                f'bus: {name_bus}, potencia: {p}, gen: {gen.name}, converge: {converged}'
                            )

                        results_branch = result_pf.get_branch_df()
                        results_bus    = result_pf.get_bus_df()

                        if p == self.power_down:
                            results_branch_0 = results_branch.copy()

                        results_branch['power_active'] = p
                        results_branch['name_bus2']    = name_bus
                        results_branch['converged']    = converged
                        results_branch['hour']         = hour
                        results_branch['diff']         = abs(results_branch['loading'] - results_branch_0['loading'])
                        results_branch['loading']      = abs(results_branch['loading'])

                        results_bus['power_active'] = p
                        results_bus['name_bus2']    = name_bus
                        results_bus['converged']    = converged
                        results_bus['hour']         = hour

                        # el indice de branch ya se llama 'name_branch'; el de bus es 'nombre'
                        results_branch = results_branch.reset_index()
                        results_bus    = results_bus.reset_index().rename(columns={'nombre': 'name_bus'})

                        results_total_branch = pd.concat([results_total_branch, results_branch])
                        results_total_bus    = pd.concat([results_total_bus,    results_bus])

                        if self.result2sqlite:
                            results_branch.to_sql('table_branch', self.conn, if_exists='append', index=False)
                            results_bus.to_sql(   'table_bus',    self.conn, if_exists='append', index=False)

                    pbar.update(1)
                    self.model.delete_generator(gen)

        if self.result2sqlite:
            self.conn.close()
            self.conn = None

        if self.result2excel:
            results_total_branch.to_excel('results_branch.xlsx')
            results_total_bus.to_excel(   'results_bus.xlsx')

    def process_result(self, name_db=None):
        if name_db:
            self.name_db = name_db
        else:
            self.name_db = f'results_{self.name_result_with_date}'

        with ManagerSqlite(path=self.name_db) as self.conn:
            cursor = self.conn.cursor()
            query  = cursor.execute(
                'SELECT name_bus2, MIN(power_active), hour '
                'FROM table_branch '
                'WHERE abs(diff) > 5 AND abs(loading) > 100 '
                'GROUP BY name_bus2, hour '
                'ORDER BY name_bus2, hour'
            )
            self.results_query = query.fetchall()

        if self.results_query:
            self.results_query = sorted(self.results_query, key=lambda x: x[1], reverse=True)
            export_results = pd.DataFrame(self.results_query, columns=['Name SE', 'Power Active', 'Hours'])
            export_results['Power Active'] = export_results['Power Active'] - self.power_step
            export_results.to_excel(f'summary_results_{self.name_result_with_date}.xlsx')

            console = Console()
            table   = Table()
            table.add_column("Name SE",       style="green", justify="center")
            table.add_column("Power Active",  style="green", justify="center")
            table.add_column("Hours",         style="green", justify="center")

            for row in self.results_query:
                capacity = row[1] - self.power_step
                if capacity > 0:
                    table.add_row(row[0], str(capacity), str(row[2]))

            console.print("[bold green]Results of Hosting Capacity:[/bold green]\n")
            console.print(table)

    def manager_kpi(self, name_db=None):
        if name_db:
            self.name_db = name_db
        else:
            self.name_db = f'results_{self.name_result_with_date}'

        # loading vs power injection
        fig, axs = plt.subplots(2, 3, figsize=(15, 8))
        fig.suptitle("Power vs Loading", fontsize=16)
        exes = [(0, 0), (0, 1), (0, 2), (1, 0), (1, 1), (1, 2)]
        with ManagerSqlite(path=self.name_db) as self.conn:
            cursor = self.conn.cursor()
            for i, row in enumerate(self.results_query[:6]):
                query = cursor.execute('''
                    SELECT name_branch, loading, power_active
                    FROM table_branch
                    WHERE name_branch IN (
                        SELECT name_branch FROM table_branch
                        WHERE name_bus2 = ?
                        GROUP BY name_branch
                        ORDER BY MAX(diff) DESC
                        LIMIT 5
                    ) AND name_bus2 = ?
                    GROUP BY name_branch, power_active
                    ORDER BY name_branch
                ''', (row[0], row[0]))
                results = query.fetchall()
                data = pd.DataFrame(results, columns=['branch', 'loading', 'power'])
                j, k = exes[i]
                for bra in data['branch'].unique():
                    x = data[data['branch'] == bra]['power']
                    y = data[data['branch'] == bra]['loading']
                    axs[j, k].scatter(x, y, label=bra)
                axs[j, k].set_title(f'Power vs Loading, bus {row[0]}')
                axs[j, k].set_xlabel("Power injection [MW]")
                axs[j, k].set_ylabel("Loading [%]")
                axs[j, k].legend(fontsize='x-small')
                axs[j, k].grid(True)
        plt.tight_layout()

        # loss vs power injection — solo en AC (DC tiene Ploss=0)
        if self.type_pf == 'AC':
            fig, axs = plt.subplots(2, 3, figsize=(15, 8))
            fig.suptitle("Power vs Loss", fontsize=16)
            with ManagerSqlite(path=self.name_db) as self.conn:
                cursor = self.conn.cursor()
                for i, row in enumerate(self.results_query[:6]):
                    query = cursor.execute('''
                        SELECT name_branch, Ploss, power_active
                        FROM table_branch
                        WHERE name_branch IN (
                            SELECT name_branch FROM table_branch
                            WHERE name_bus2 = ?
                            GROUP BY name_branch
                            ORDER BY MAX(diff) DESC
                            LIMIT 5
                        ) AND name_bus2 = ?
                        GROUP BY name_branch, power_active
                        ORDER BY name_branch
                    ''', (row[0], row[0]))
                    results = query.fetchall()
                    data = pd.DataFrame(results, columns=['branch', 'loss', 'power'])
                    j, k = exes[i]
                    for bra in data['branch'].unique():
                        x = data[data['branch'] == bra]['power']
                        y = data[data['branch'] == bra]['loss']
                        axs[j, k].scatter(x, y, label=bra)
                    axs[j, k].set_title(f'Power vs Loss, bus {row[0]}')
                    axs[j, k].set_xlabel("Power injection [MW]")
                    axs[j, k].set_ylabel("Loss [MW]")
                    axs[j, k].legend(fontsize='x-small')
                    axs[j, k].grid(True)
            plt.tight_layout()

        # tension vs power injection
        fig, axs = plt.subplots(2, 3, figsize=(15, 8))
        fig.suptitle("Power injection vs Voltage variation", fontsize=16)
        with ManagerSqlite(path=self.name_db) as self.conn:
            cursor = self.conn.cursor()
            for i, row in enumerate(self.results_query[:6]):
                query = cursor.execute('''
                    SELECT name_bus, Vm, power_active
                    FROM table_bus
                    WHERE name_bus IN (
                        SELECT name_bus FROM table_bus
                        WHERE name_bus2 = ?
                        GROUP BY name_bus
                        ORDER BY ABS(AVG(Vm * Vm) - AVG(Vm) * AVG(Vm)) DESC
                        LIMIT 5
                    ) AND name_bus2 = ?
                    GROUP BY name_bus, power_active
                    ORDER BY name_bus
                ''', (row[0], row[0]))
                results = query.fetchall()
                data = pd.DataFrame(results, columns=['bus', 'vm', 'power'])
                j, k = exes[i]
                for b in data['bus'].unique():
                    x = data[data['bus'] == b]['power']
                    y = data[data['bus'] == b]['vm']
                    axs[j, k].scatter(x, y, label=b)
                axs[j, k].set_title(f'Power vs Voltage, bus {row[0]}')
                axs[j, k].set_xlabel("Power injection [MW]")
                axs[j, k].set_ylabel("Voltage [pu]")
                axs[j, k].legend(fontsize='x-small')
                axs[j, k].grid(True)
        plt.tight_layout()
        plt.show()


def run_hosting_capacity():
    console = ut.InteractiveArgConsole()

    console.add_argument('name_model',  type=str, default='caso.raw',
                         help="Model file for power flow (.raw)", validator=ut.validate_file_exists)
    console.add_argument('power_down',  type=int, default=0,
                         help="Minimum power (MW)", validator=ut.validate_positive_int)
    console.add_argument('power_up',    type=int, default=100,
                         help="Maximum power (MW)", validator=ut.validate_power_up)
    console.add_argument('power_step',  type=int, default=10,
                         help="Step power (MW)", validator=ut.validate_power_step)
    console.add_argument('result2excel', help="Save to Excel", action='store_true',
                         validator=ut.validate_bool_flag)
    console.add_argument('list_buses',  nargs='*', default=['all'],
                         help="List of buses to evaluate, separate with semicolon (;).")
    console.add_argument('list_hours',  nargs='*', default=[],
                         help="List of hours to evaluate, separate with semicolon (;).",
                         validator=ut.validate_list_hour)
    console.add_argument('profiles_generators', type=str, default=None,
                         help="CSV profile for generators", validator=ut.validate_file_exists_csv)
    console.add_argument('profiles_loads', type=str, default=None,
                         help="CSV profile for loads", validator=ut.validate_file_exists_csv)
    console.add_argument('type_pf', type=str, default='AC',
                         help="Type of power flow: AC or DC", validator=ut.validate_type_pf)

    print(logos.logo_hosting)
    print("Emerge Project and Circe Technology Center\n")

    args = console.prompt_arguments()
    if args is None:
        return

    hosting = HostingCapacity(**args)
    hosting.open_model()
    hosting.calculate_hosting()
    hosting.process_result()
    hosting.manager_kpi()


def main():
    print(logos.logo_circe)
    print()
    while True:
        run_hosting_capacity()
        again = input("\nDo you want to run another analysis? (y/n): ").strip().lower()
        if again not in ['y', 'yes']:
            print("Exiting Hosting Capacity Tool.")
            break


if __name__ == '__main__':
    main()
