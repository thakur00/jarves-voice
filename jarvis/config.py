import logging
import os
from logging.handlers import RotatingFileHandler

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOME_DIR = os.path.expanduser("~/.jarvis")


def load_config(path=None):
    path = path or os.path.join(ROOT, "config.yaml")
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def setup_logging(verbose=False):
    log_dir = os.path.join(HOME_DIR, "logs")
    os.makedirs(log_dir, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    fh = RotatingFileHandler(os.path.join(log_dir, "jarvis.log"), maxBytes=2_000_000, backupCount=3,
                             encoding="utf-8")
    fh.setFormatter(fmt)
    root.addHandler(fh)
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    sh.setLevel(logging.DEBUG if verbose else logging.WARNING)
    root.addHandler(sh)
    # quiet noisy libraries
    for name in ("httpx", "faster_whisper", "urllib3"):
        logging.getLogger(name).setLevel(logging.WARNING)
    logging.getLogger("phonemizer").setLevel(logging.ERROR)
