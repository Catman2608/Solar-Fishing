from pathlib import Path
import json
import configparser

BASE_PATH = Path(__file__).parent.resolve()

folder = BASE_PATH / "configs"
output_folder = BASE_PATH / "configs_ini"
output_folder.mkdir(exist_ok=True)

json_files = list(folder.rglob("*.json"))

def to_pascal_case(key: str) -> str:
    # Split on underscores and hyphens, capitalize each part, join
    parts = key.replace("-", "_").split("_")
    return "".join(part[:1].upper() + part[1:] for part in parts if part)

def rgb_to_bgr(hex_str: str) -> str:
    h = hex_str.lstrip("#")
    return f"0x{h[4:6]}{h[2:4]}{h[0:2]}"

for file_path in json_files:
    # configs/<configname>/config.json  ->  <configname>
    config_name = file_path.parent.name
    ini_path = output_folder / f"{config_name}.ini"

    with open(file_path, "r", encoding="utf-8-sig") as file:
        try:
            data = json.load(file)
            for key, value in data.items():
                pass
        except json.JSONDecodeError:
            # print(f"Skipping empty or invalid JSON file: {file_path}")
            continue

    config = configparser.ConfigParser()
    config.optionxform = str  # Keeps exact key casing

    config["Settings"] = {}
    for key, value in data.items():
        try:
            if value.startswith("#"):
                value = rgb_to_bgr(value)
        except:
            pass
        config["Settings"][to_pascal_case(str(key))] = str(value)

    with open(ini_path, "w", encoding="utf-8") as configfile:
        config.write(configfile)

    # print(f"Saved: {ini_path}")