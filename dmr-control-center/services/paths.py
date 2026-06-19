from pathlib import Path


CONTROL_DIR = Path(__file__).resolve().parents[1]
SERVER_DIR = CONTROL_DIR.parent

HBLINK_DIR = SERVER_DIR / "hblink3"
IPSC2HBP_DIR = SERVER_DIR / "ipsc2hbp"
HYTERA_DIR = SERVER_DIR / "Hytera_Homebrew_Bridge"
CERTS_DIR = SERVER_DIR / "certs"

HBLINK_CFG = HBLINK_DIR / "hblink.cfg"
RULES_PY = HBLINK_DIR / "rules.py"
IPSC_TOML = IPSC2HBP_DIR / "ipsc2hbp.toml"
HYTERA_INI = HYTERA_DIR / "settings.ini"

BACKUP_DIR = CONTROL_DIR / "backups"
LOG_DIR = SERVER_DIR / "logs"
CONTROL_LOG_DIR = CONTROL_DIR / "logs"
USERS_FILE = CONTROL_DIR / "users.json"
SESSION_KEY_FILE = CONTROL_DIR / ".session.key"
DMR_ENV = CONTROL_DIR / "dmr.env"

SERVICE_LOGS = {
    "hblink": LOG_DIR / "hblink.log",
    "webptt": LOG_DIR / "hblink.log",
    "ipsc2hbp": LOG_DIR / "ipsc2hbp.log",
    "hytera": LOG_DIR / "hytera.log",
}
