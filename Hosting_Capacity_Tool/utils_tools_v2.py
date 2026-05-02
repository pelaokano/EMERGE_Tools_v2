import os
import numpy as np


class InteractiveArgConsole:
    def __init__(self):
        self.arguments = {}
        self.validators = {}
        self.valid_bus_names = []

    def add_argument(self, name, type=str, default=None, help="", action=None, nargs=None,
                     validator=None):
        self.arguments[name] = {
            "type":    type,
            "default": default,
            "help":    help,
            "action":  action,
            "nargs":   nargs
        }
        if validator:
            self.validators[name.lstrip('-')] = validator

    def set_valid_bus_names(self, bus_names):
        self.valid_bus_names = bus_names

    def prompt_arguments(self):
        parsed_args = {}
        print("Configure the input parameters (type 'exit' anytime to cancel):\n")

        for name, config in self.arguments.items():
            arg_name = name.lstrip('-')
            prompt = f"{arg_name} ({'flag' if config['action'] == 'store_true' else config['type'].__name__}"
            if config['default'] is not None:
                prompt += f", default={config['default']}"
            prompt += f"): {config['help']}\n> "

            while True:
                response = input(prompt)

                if response.strip().lower() == 'exit':
                    print("Exiting configuration.")
                    return None

                if config['action'] == 'store_true':
                    value = response.strip() or 'false'
                    validator = self.validators.get(arg_name)
                    if validator:
                        try:
                            parsed_args[arg_name] = validator(value, parsed_args)
                            break
                        except Exception as e:
                            print(f"Validation error: {e}")
                            continue
                    else:
                        parsed_args[arg_name] = value.lower() in ('yes', 'y', 'true', '1')
                        break

                elif config['nargs'] == '*':
                    if not response:
                        parsed_args[arg_name] = config['default']
                        break
                    else:
                        value = response.split(';')
                        validator = self.validators.get(arg_name)
                        if validator:
                            try:
                                parsed_args[arg_name] = validator(value, parsed_args)
                                break
                            except Exception as e:
                                print(f"Validation error: {e}")
                                continue
                        else:
                            parsed_args[arg_name] = value
                            break

                else:
                    if not response:
                        value = config['default']
                    else:
                        try:
                            value = config['type'](response)
                        except ValueError:
                            print(f"Invalid type. Expected {config['type'].__name__}.")
                            continue

                    validator = self.validators.get(arg_name)
                    if validator:
                        try:
                            validator(value, parsed_args)
                        except Exception as e:
                            print(f"Validation error: {e}")
                            continue

                    parsed_args[arg_name] = value
                    break

        return parsed_args


def validate_file_exists(value, _):
    if not os.path.isfile(value):
        raise ValueError(f"File '{value}' not found in current directory.")
    return value


def validate_positive_int(value, _):
    if not isinstance(value, int) or value < 0:
        raise ValueError("Must be a positive integer (>= 0).")
    return value


def validate_power_up(value, args):
    if value <= 0:
        raise ValueError("Must be greater than 0.")
    if 'power_down' in args and value <= args['power_down']:
        raise ValueError("Must be greater than power_down.")
    return value


def validate_power_step(value, args):
    if value <= 0:
        raise ValueError("Must be greater than 0.")
    return value


def validate_bool_flag(value, _):
    val = value.lower()
    if val in ('yes', 'y', 'true', '1'):
        return True
    elif val in ('no', 'n', 'false', '0'):
        return False
    else:
        raise ValueError("Must be a boolean value: yes/no or true/false.")


def validate_list(value, _):
    if not isinstance(value, list):
        raise ValueError("Must be a list.")
    return value


def validate_list_hour(value, _):
    if not isinstance(value, list):
        raise ValueError("Must be a list.")
    result = []
    for digit in value:
        try:
            result.append(int(digit))
        except ValueError:
            raise ValueError("Must be a list of integers.")
    return result


def validate_file_exists_csv(value, _):
    if value is None:
        return None
    if not os.path.isfile(value):
        raise ValueError(f"File '{value}' not found.")
    if not value.lower().endswith('.csv'):
        raise ValueError("File must have a .csv extension.")
    return value


def validate_type_pf(value, _):
    if value is None or not isinstance(value, str):
        raise ValueError("Must be a string.")
    if value.upper() not in ('AC', 'DC'):
        raise ValueError("Must be AC or DC.")
    return value.upper()


def generate_base_curve(n=24, min_val=0.8, max_val=1.0, variation=0.02, seed=None):
    if seed is not None:
        np.random.seed(seed)
    noise    = np.random.normal(loc=0.0, scale=variation, size=n)
    base     = np.clip((min_val + max_val) / 2 + noise, min_val, max_val)
    smoothed = np.convolve(base, np.ones(5) / 5, mode='same')
    return np.clip(smoothed, min_val, max_val)
