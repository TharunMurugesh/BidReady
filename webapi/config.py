"""Settings for the Web API, read once from the environment (and the repo's .env when present)."""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_env_file(path):
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = v.strip().strip('"').strip("'")
        if v and k.strip() not in os.environ:
            os.environ[k.strip()] = v


_load_env_file(ROOT / ".env")


def env(name, default=""):
    return (os.environ.get(name) or default).strip()


def env_int(name, default):
    try:
        return int(env(name, str(default)))
    except ValueError:
        return default


def env_list(name, default=""):
    return [x.strip() for x in env(name, default).split(",") if x.strip()]


# Access: comma-separated keys accepted in the X-API-Key header. Empty = open (local development only).
API_KEYS = env_list("WEBAPI_KEYS")
RATE_LIMIT_PER_MIN = env_int("WEBAPI_RATE_LIMIT_PER_MIN", 120)

# Keys that may add documents to the shared search index (POST /v1/index). A subset of WEBAPI_KEYS.
INDEX_KEYS = env_list("WEBAPI_INDEX_KEYS")

# Crawler: fills our own search index.
BOT_NAME = "BidReadyBot"
BOT_USER_AGENT = env("WEBAPI_BOT_USER_AGENT", BOT_NAME + "/1.0")   # add a contact page URL before launch
CRAWL_SOURCES = env_list("WEBAPI_CRAWL_SOURCES", "gem,cppp,etenders,maha,tn")   # official sources
CRAWL_SITES = env_list("WEBAPI_CRAWL_SITES")     # other sites (host names) you have the right to index; none by default
CRAWL_PAGES_PER_RUN = env_int("WEBAPI_CRAWL_PAGES_PER_RUN", 100)
CRAWL_DELAY_S = env_int("WEBAPI_CRAWL_DELAY_S", 2)                 # least pause between two requests to one host
CRAWL_GEM_QUERIES = env_list("WEBAPI_CRAWL_GEM_QUERIES", "laptop,desktop computer,all in one pc,workstation,server,"
                             "printer,scanner,network switch,router,firewall,cctv camera,ups,projector,interactive panel")

# Fetch.
FETCH_TIMEOUT_S = env_int("WEBAPI_FETCH_TIMEOUT_S", 20)
FETCH_MAX_BYTES = env_int("WEBAPI_FETCH_MAX_BYTES", 15_000_000)
FETCH_CACHE_SECONDS = env_int("WEBAPI_FETCH_CACHE_SECONDS", 600)
FETCH_MAX_URLS = env_int("WEBAPI_FETCH_MAX_URLS", 10)
FETCH_PER_HOST = env_int("WEBAPI_FETCH_PER_HOST", 4)
BROWSER = env("WEBAPI_BROWSER", "auto")          # auto | off. auto = use Playwright when installed and needed
BROWSER_TIMEOUT_S = env_int("WEBAPI_BROWSER_TIMEOUT_S", 25)
ALLOW_PRIVATE_NETWORKS = env("WEBAPI_ALLOW_PRIVATE_NETWORKS") == "1"   # tests / trusted intranets only
USER_AGENT = env("WEBAPI_USER_AGENT", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                 "(KHTML, like Gecko) Chrome/131.0 Safari/537.36 BidReadyWeb/1.0")

# Monitors.
DB_PATH = env("WEBAPI_DB", str(ROOT / "webapi" / "data" / "webapi.sqlite3"))
SCHEDULER = env("WEBAPI_SCHEDULER", "off")       # on = run due monitors from a background thread
SCHEDULER_INTERVAL_S = env_int("WEBAPI_SCHEDULER_INTERVAL_S", 60)
CRON_SECRET = env("WEBAPI_CRON_SECRET") or env("CRON_SECRET")   # lets an external cron call /v1/cron/tick
WEBHOOK_SECRET = env("WEBAPI_WEBHOOK_SECRET")    # HMAC-SHA256 signature for change webhooks
MAX_MONITORS_PER_KEY = env_int("WEBAPI_MAX_MONITORS_PER_KEY", 500)
