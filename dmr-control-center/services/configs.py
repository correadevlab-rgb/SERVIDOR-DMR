import ast
import configparser
import json
import re
import shutil
import socket
import tomllib
from datetime import datetime
from pathlib import Path

from .paths import BACKUP_DIR, HBLINK_CFG, HYTERA_INI, IPSC_TOML, RULES_PY
from .security import safe_backup_name


class ConfigError(ValueError):
    pass


PORT_FIELDS = {"PORT", "master_port", "bind_port", "hbp_master_port", "p2p_port", "dmr_port", "rdac_port", "master_port", "local_port"}
ACL_RE = re.compile(r"^(PERMIT|DENY):(ALL|NONE|[0-9,\-]+)$", re.IGNORECASE)


def validate_port(value, field: str = "porta") -> int:
    try:
        port = int(value)
    except (TypeError, ValueError):
        raise ConfigError(f"{field}: porta invalida.")
    if not 1 <= port <= 65535:
        raise ConfigError(f"{field}: porta fora do intervalo 1-65535.")
    return port


def validate_int(value, field: str, minimum: int = 0, maximum: int | None = None) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ConfigError(f"{field}: valor numerico invalido.")
    if number < minimum:
        raise ConfigError(f"{field}: valor minimo {minimum}.")
    if maximum is not None and number > maximum:
        raise ConfigError(f"{field}: valor maximo {maximum}.")
    return number


def validate_ip(value: str, field: str) -> str:
    value = (value or "").strip()
    try:
        socket.ip_address(value)
    except ValueError:
        raise ConfigError(f"{field}: IP invalido.")
    return value


def validate_acl(value: str, field: str) -> str:
    value = (value or "").strip().upper()
    if not ACL_RE.match(value):
        raise ConfigError(f"{field}: use PERMIT:ALL, DENY:ALL, PERMIT:1,2,3 ou faixas como PERMIT:1-999.")
    return value


def validate_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).lower() in {"1", "true", "on", "yes", "sim"}


def backup_file(path: Path) -> Path:
    if not path.exists():
        raise ConfigError(f"Arquivo nao encontrado: {path}")
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = BACKUP_DIR / f"{safe_backup_name(path.name)}.{stamp}.bak"
    shutil.copy2(path, backup)
    return backup


def manual_backup(path: Path) -> Path:
    return backup_file(path)


def _section_values(path: Path, section: str) -> dict:
    values = {}
    current = None
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            current = stripped[1:-1]
            continue
        if current == section and ":" in line:
            key, value = line.split(":", 1)
            values[key.strip()] = value.strip()
    return values


def _replace_section_values(path: Path, section: str, updates: dict[str, str]) -> None:
    lines = path.read_text(encoding="utf-8").splitlines()
    output = []
    current = None
    seen = set()
    inserted = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if current == section and not inserted:
                for key, value in updates.items():
                    if key not in seen:
                        output.append(f"{key}: {value}")
                inserted = True
            current = stripped[1:-1]
            output.append(line)
            continue
        if current == section and ":" in line:
            key, _value = line.split(":", 1)
            clean_key = key.strip()
            if clean_key in updates:
                indent = key[: len(key) - len(key.lstrip())]
                output.append(f"{indent}{clean_key}: {updates[clean_key]}")
                seen.add(clean_key)
                continue
        output.append(line)
    if current == section and not inserted:
        for key, value in updates.items():
            if key not in seen:
                output.append(f"{key}: {value}")
    path.write_text("\n".join(output) + "\n", encoding="utf-8")


def load_hblink_master() -> dict:
    data = _section_values(HBLINK_CFG, "MASTER-1")
    if not data:
        raise ConfigError("Secao MASTER-1 nao encontrada no hblink.cfg.")
    keys = ["PORT", "PASSPHRASE", "MAX_PEERS", "GROUP_HANGTIME", "REPEAT", "REG_ACL", "SUB_ACL", "TGID_TS1_ACL", "TGID_TS2_ACL"]
    return {key: data.get(key, "") for key in keys}


def save_hblink_master(form: dict) -> Path:
    updates = {
        "PORT": str(validate_port(form.get("PORT"), "PORT")),
        "PASSPHRASE": str(form.get("PASSPHRASE", "")).strip(),
        "MAX_PEERS": str(validate_int(form.get("MAX_PEERS"), "MAX_PEERS", 1, 500)),
        "GROUP_HANGTIME": str(validate_int(form.get("GROUP_HANGTIME"), "GROUP_HANGTIME", 0, 3600)),
        "REPEAT": "True" if validate_bool(form.get("REPEAT")) else "False",
        "REG_ACL": validate_acl(form.get("REG_ACL"), "REG_ACL"),
        "SUB_ACL": validate_acl(form.get("SUB_ACL"), "SUB_ACL"),
        "TGID_TS1_ACL": validate_acl(form.get("TGID_TS1_ACL"), "TGID_TS1_ACL"),
        "TGID_TS2_ACL": validate_acl(form.get("TGID_TS2_ACL"), "TGID_TS2_ACL"),
    }
    if not updates["PASSPHRASE"]:
        raise ConfigError("PASSPHRASE nao pode ficar vazia.")
    backup = backup_file(HBLINK_CFG)
    _replace_section_values(HBLINK_CFG, "MASTER-1", updates)
    return backup


def _literal_assignment(source: str, name: str, default):
    tree = ast.parse(source, filename=str(RULES_PY))
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == name:
                    return ast.literal_eval(node.value)
    return default


def load_rules() -> list[dict]:
    source = RULES_PY.read_text(encoding="utf-8")
    route_rules = _literal_assignment(source, "ROUTES", [])
    if route_rules:
        return [_normalize_loaded_route(route) for route in route_rules]

    bridges = _literal_assignment(source, "BRIDGES", {})
    return _legacy_routes_from_bridges(bridges)


def _normalize_loaded_route(route: dict) -> dict:
    return {
        "name": route.get("NAME") or route.get("name", ""),
        "source_system": route.get("SOURCE_SYSTEM") or route.get("source_system", "MASTER-1"),
        "dest_system": route.get("DEST_SYSTEM") or route.get("dest_system", "MASTER-1"),
        "source_tgid": route.get("SOURCE_TGID") or route.get("source_tgid", ""),
        "dest_tgid": route.get("DEST_TGID") or route.get("dest_tgid", ""),
        "source_ts": route.get("SOURCE_TS") or route.get("source_ts", 1),
        "dest_ts": route.get("DEST_TS") or route.get("dest_ts", 1),
        "timeout": route.get("TIMEOUT") or route.get("timeout", 2),
        "direction": str(route.get("DIRECTION") or route.get("direction") or "ONEWAY").lower(),
        "active": bool(route.get("ACTIVE", route.get("active", True))),
    }


def _legacy_routes_from_bridges(bridges: dict) -> list[dict]:
    routes = []
    for name, entries in bridges.items():
        if len(entries) < 2:
            continue
        src = entries[0]
        dst = entries[1] if len(entries) > 1 else entries[0]
        routes.append({
            "name": name,
            "source_system": src.get("SYSTEM", "MASTER-1"),
            "dest_system": dst.get("SYSTEM", "MASTER-1"),
            "source_tgid": src.get("TGID", ""),
            "dest_tgid": dst.get("TGID", src.get("TGID", "")),
            "source_ts": src.get("TS", 1),
            "dest_ts": dst.get("TS", src.get("TS", 1)),
            "timeout": src.get("TIMEOUT", 2),
            "direction": "both" if len(entries) > 1 else "oneway",
            "active": bool(src.get("ACTIVE", True)),
        })
    return routes


def _rule_entry(system: str, ts: int, tgid: int, active: bool, timeout: int) -> dict:
    return {
        "SYSTEM": system,
        "TS": ts,
        "TGID": tgid,
        "ACTIVE": active,
        "TIMEOUT": timeout,
        "TO_TYPE": "NONE",
        "ON": [],
        "OFF": [],
        "RESET": [],
    }


def normalize_routes(routes: list[dict]) -> list[dict]:
    clean = []
    names = set()
    for route in routes:
        name = str(route.get("name", "")).strip()
        if not name:
            raise ConfigError("Toda rota precisa de nome.")
        if name in names:
            raise ConfigError(f"Nome de rota duplicado: {name}.")
        names.add(name)
        direction = str(route.get("direction", route.get("DIRECTION", "oneway"))).strip().lower()
        if direction in {"both", "bidirectional", "ida_volta", "ida-e-volta"}:
            direction = "both"
        elif direction in {"oneway", "one-way", "unidirectional", "somente_ida", "ida"}:
            direction = "oneway"
        else:
            raise ConfigError(f"{name} direcao invalida.")
        item = {
            "name": name,
            "source_system": str(route.get("source_system", "")).strip() or "MASTER-1",
            "dest_system": str(route.get("dest_system", "")).strip() or "MASTER-1",
            "source_tgid": validate_int(route.get("source_tgid"), f"{name} TGID origem", 1, 16_777_215),
            "dest_tgid": validate_int(route.get("dest_tgid"), f"{name} TGID destino", 1, 16_777_215),
            "source_ts": validate_int(route.get("source_ts"), f"{name} TS origem", 1, 2),
            "dest_ts": validate_int(route.get("dest_ts"), f"{name} TS destino", 1, 2),
            "timeout": validate_int(route.get("timeout"), f"{name} TIMEOUT", 0, 3600),
            "direction": direction,
            "active": validate_bool(route.get("active")),
        }
        if (
            item["source_system"],
            item["source_ts"],
            item["source_tgid"],
        ) == (
            item["dest_system"],
            item["dest_ts"],
            item["dest_tgid"],
        ):
            raise ConfigError(f"{name}: origem e destino sao iguais; informe TG/sistema/slot de destino diferente.")
        clean.append(item)
    return clean


def generate_rules_source(routes: list[dict]) -> str:
    routes = normalize_routes(routes)
    route_rules = []
    for route in routes:
        route_rules.append({
            "NAME": route["name"],
            "SOURCE_SYSTEM": route["source_system"],
            "SOURCE_TS": route["source_ts"],
            "SOURCE_TGID": route["source_tgid"],
            "DEST_SYSTEM": route["dest_system"],
            "DEST_TS": route["dest_ts"],
            "DEST_TGID": route["dest_tgid"],
            "DIRECTION": "BOTH" if route["direction"] == "both" else "ONEWAY",
            "ACTIVE": route["active"],
            "TIMEOUT": route["timeout"],
        })
    source = (
        "# Gerado pelo DMR Control Center.\n"
        "# BRIDGES = conferencia tradicional HBLink.\n"
        "# ROUTES = roteamento direcional de TG: origem -> destino.\n\n"
        "BRIDGES = {}\n\n"
        "ROUTES = " + repr(route_rules) + "\n\n"
        "UNIT = []\n\n"
    )
    source += "if __name__ == '__main__':\n    from pprint import pprint\n    pprint(BRIDGES)\n    pprint(ROUTES)\n    print(UNIT)\n"
    ast.parse(source)
    compile(source, str(RULES_PY), "exec")
    return source


def save_rules(routes: list[dict]) -> Path:
    source = generate_rules_source(routes)
    backup = backup_file(RULES_PY)
    RULES_PY.write_text(source, encoding="utf-8")
    return backup


def emergency_routes() -> list[dict]:
    return [
        {"name": f"TG10_TO_TG{tg}", "source_system": "MASTER-1", "dest_system": "MASTER-1", "source_tgid": 10, "dest_tgid": tg, "source_ts": 1, "dest_ts": 1, "timeout": 2, "direction": "oneway", "active": True}
        for tg in (29, 105, 200, 300)
    ]


def load_ipsc() -> dict:
    with IPSC_TOML.open("rb") as fh:
        return tomllib.load(fh)


def _toml_value(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, list):
        return "[" + ", ".join(_toml_value(item) for item in value) + "]"
    return json.dumps(str(value))


def dump_toml(data: dict) -> str:
    lines = []
    for section, values in data.items():
        scalars = {k: v for k, v in values.items() if not isinstance(v, dict)}
        if scalars:
            lines.append(f"[{section}]")
            for key, value in scalars.items():
                lines.append(f"{key} = {_toml_value(value)}")
            lines.append("")
        for child, child_values in values.items():
            if isinstance(child_values, dict):
                lines.append(f"[{section}.{child}]")
                for key, value in child_values.items():
                    lines.append(f"{key} = {_toml_value(value)}")
                lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def save_ipsc(form: dict) -> Path:
    data = load_ipsc()
    mode = str(form.get("mode", "MASTER")).upper()
    if mode not in {"MASTER", "PEER"}:
        raise ConfigError("Modo IPSC invalido.")
    data.setdefault("ipsc", {})["mode"] = mode
    data["ipsc"]["bind_ip"] = validate_ip(form.get("bind_ip", "0.0.0.0"), "bind_ip")
    data["ipsc"]["bind_port"] = validate_port(form.get("bind_port"), "bind_port")
    data["ipsc"]["ipsc_master_id"] = validate_int(form.get("master_id") or form.get("peer_id"), "master_id/peer_id", 1)
    data["ipsc"]["master_ip"] = validate_ip(form.get("master_ip", "127.0.0.1"), "master_ip")
    data["ipsc"]["master_port"] = validate_port(form.get("master_port"), "master_port")
    data["hbp"]["passphrase"] = str(form.get("passphrase", "")).strip()
    data["hbp"]["callsign"] = str(form.get("callsign", "")).strip()
    data["hbp"]["hbp_repeater_id"] = validate_int(form.get("hbp_id"), "hbp_id", 1)
    data["hbp"]["master_ip"] = validate_ip(form.get("hbp_master_ip", "127.0.0.1"), "hbp_master_ip")
    data["hbp"]["master_port"] = validate_port(form.get("hbp_master_port"), "hbp_master_port")
    if not data["hbp"]["passphrase"] or not data["hbp"]["callsign"]:
        raise ConfigError("passphrase e callsign sao obrigatorios.")
    backup = backup_file(IPSC_TOML)
    IPSC_TOML.write_text(dump_toml(data), encoding="utf-8")
    return backup


def load_hytera() -> configparser.ConfigParser:
    parser = configparser.ConfigParser()
    parser.optionxform = str
    parser.read(HYTERA_INI, encoding="utf-8")
    return parser


def save_hytera(form: dict) -> Path:
    parser = load_hytera()
    def setv(section: str, key: str, value) -> None:
        if not parser.has_section(section):
            parser.add_section(section)
        parser.set(section, key, str(value))

    setv("ip-site-connect", "ip", validate_ip(form.get("ip", "0.0.0.0"), "ip-site-connect ip"))
    for key in ("p2p_port", "dmr_port", "rdac_port"):
        setv("ip-site-connect", key, validate_port(form.get(key), key))
    setv("ip-site-connect", "disable_rdac", "True" if validate_bool(form.get("disable_rdac")) else "False")
    for key in ("protocol", "password", "callsign"):
        value = str(form.get(key, "")).strip()
        if not value:
            raise ConfigError(f"{key}: campo obrigatorio.")
        setv("homebrew", key, value)
    setv("homebrew", "master_ip", validate_ip(form.get("master_ip", "127.0.0.1"), "homebrew master_ip"))
    setv("homebrew", "master_port", validate_port(form.get("master_port"), "homebrew master_port"))
    setv("homebrew", "repeater_dmr_id", validate_int(form.get("repeater_dmr_id"), "repeater_dmr_id", 1))
    setv("homebrew", "color_code", validate_int(form.get("color_code"), "color_code", 0, 15))
    setv("homebrew", "timeslots", validate_int(form.get("timeslots"), "timeslots", 1, 2))
    setv("homebrew", "rx_freq", validate_int(form.get("rx_freq"), "rx_freq", 1))
    setv("homebrew", "tx_freq", validate_int(form.get("tx_freq"), "tx_freq", 1))
    setv("homebrew", "tx_power", validate_int(form.get("tx_power"), "tx_power", 0, 1000))
    setv("snmp", "enabled", "yes" if validate_bool(form.get("snmp_enabled")) else "no")
    setv("snmp", "family", str(form.get("snmp_family", "public")).strip() or "public")
    backup = backup_file(HYTERA_INI)
    with HYTERA_INI.open("w", encoding="utf-8") as fh:
        parser.write(fh)
    return backup


def list_backups() -> list[dict]:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    rows = []
    targets = {"hblink.cfg": HBLINK_CFG, "rules.py": RULES_PY, "ipsc2hbp.toml": IPSC_TOML, "settings.ini": HYTERA_INI}
    for path in sorted(BACKUP_DIR.glob("*.bak"), key=lambda p: p.stat().st_mtime, reverse=True):
        target_name = next((name for name in targets if path.name.startswith(f"{name}.")), "")
        rows.append({
            "name": path.name,
            "target": target_name,
            "size": path.stat().st_size,
            "mtime": datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
        })
    return rows


def restore_backup(name: str) -> Path:
    backup = BACKUP_DIR / safe_backup_name(name)
    if not backup.exists() or backup.suffix != ".bak":
        raise ConfigError("Backup nao encontrado.")
    targets = {"hblink.cfg": HBLINK_CFG, "rules.py": RULES_PY, "ipsc2hbp.toml": IPSC_TOML, "settings.ini": HYTERA_INI}
    target = next((path for base, path in targets.items() if backup.name.startswith(f"{base}.")), None)
    if target is None:
        raise ConfigError("Nao foi possivel identificar o destino do backup.")
    backup_file(target)
    if target == RULES_PY:
        ast.parse(backup.read_text(encoding="utf-8"))
    shutil.copy2(backup, target)
    return target
