# Import Config Class
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

from navconfig import BASE_DIR, config
from navconfig.logging import logging

### Matplotlib Configuration
logging.getLogger(name='matplotlib').setLevel(logging.WARNING)
logging.getLogger(name='matplotlib.font_manager').setLevel(logging.ERROR)
logging.getLogger(name='PIL').setLevel(logging.ERROR)
logging.getLogger(name='PIL.PngImagePlugin').setLevel(logging.ERROR)
mpldir = config.get('MPLCONFIGDIR', fallback=BASE_DIR.joinpath('templates'))
os.environ['MPLCONFIGDIR'] = str(mpldir)

### Plugins Folder:
PLUGINS_FOLDER = BASE_DIR.joinpath('plugins')
### also, Add plugins folder to sys.path
sys.path.append(str(PLUGINS_FOLDER))
### Databases

# DB Default (database used for interaction (rw))
DBHOST = config.get('DBHOST', fallback='localhost')
DBUSER = config.get('DBUSER')
DBPWD = config.get('DBPWD')
DBNAME = config.get('DBNAME', fallback='navigator')
DBPORT = config.get('DBPORT', fallback=5432)
# database for changes (admin)
default_dsn = f'postgres://{DBUSER}:{DBPWD}@{DBHOST}:{DBPORT}/{DBNAME}'
async_default_dsn = f'postgresql+asyncpg://{DBUSER}:{DBPWD}@{DBHOST}:{DBPORT}/{DBNAME}'
sqlalchemy_url = f'postgresql://{DBUSER}:{DBPWD}@{DBHOST}:{DBPORT}/{DBNAME}'

# POSTGRESQL used by QuerySource:
PG_DRIVER = config.get('PG_DRIVER', fallback='pg')
PG_HOST = config.get('PG_HOST', fallback='localhost')
PG_USER = config.get('PG_USER')
PG_PWD = config.get('PG_PWD')
PG_DATABASE = config.get('PG_DATABASE', fallback='navigator')
PG_PORT = config.get('PG_PORT', fallback=5432)

asyncpg_url = f'postgres://{PG_USER}:{PG_PWD}@{PG_HOST}:{PG_PORT}/{PG_DATABASE}'
database_url = f'postgresql://{PG_USER}:{PG_PWD}@{PG_HOST}:{PG_PORT}/{PG_DATABASE}'
async_database_url = f'postgresql+asyncpg://{PG_USER}:{PG_PWD}@{PG_HOST}:{PG_PORT}/{PG_DATABASE}'
SQLALCHEMY_DATABASE_URI = database_url

# Optional PostgreSQL user per function (FEAT-187, querysource/db_roles.py).
# Unset: executor and MultiQuery reads use PG_*, everything else uses DB*.
QS_DATASOURCES_USER = config.get('QS_DATASOURCES_USER')
QS_DATASOURCES_PWD = config.get('QS_DATASOURCES_PWD')
QS_MANAGEMENT_USER = config.get('QS_MANAGEMENT_USER')
QS_MANAGEMENT_PWD = config.get('QS_MANAGEMENT_PWD')
QS_EXECUTOR_USER = config.get('QS_EXECUTOR_USER')
QS_EXECUTOR_PWD = config.get('QS_EXECUTOR_PWD')
QS_MULTIQUERY_USER = config.get('QS_MULTIQUERY_USER')
QS_MULTIQUERY_PWD = config.get('QS_MULTIQUERY_PWD')
QS_MULTIQUERY_WRITE_USER = config.get('QS_MULTIQUERY_WRITE_USER')
QS_MULTIQUERY_WRITE_PWD = config.get('QS_MULTIQUERY_WRITE_PWD')

POSTGRES_TIMEOUT = config.get('POSTGRES_TIMEOUT', fallback=3600000)
POSTGRES_MIN_CONNECTIONS = config.getint('POSTGRES_MIN_CONNECTIONS', fallback=2)
POSTGRES_MAX_CONNECTIONS = config.getint('POSTGRES_MAX_CONNECTIONS', fallback=200)

DB_TIMEOUT = config.getint("DB_TIMEOUT", fallback=3600)
DB_STATEMENT_TIMEOUT = config.get("DB_STATEMENT_TIMEOUT", fallback="3600000")
# Server-side session hygiene. QuerySource acquires a connection, runs a
# query and releases it (no cursors, no long-lived transactions), so idle
# backends can be reaped in minutes rather than the historical 60min. These
# are the values sent as ``server_settings`` on every QS.* connection.
DB_SESSION_TIMEOUT = config.get('DB_SESSION_TIMEOUT', fallback="10min")
DB_IDLE_IN_TRANSACTION_TIMEOUT = config.get(
    'DB_IDLE_IN_TRANSACTION_TIMEOUT',
    fallback="2min"
)
DB_KEEPALIVE_IDLE = config.get('DB_KEEPALIVE_IDLE', fallback="60s")
# Client-side pool pruning (asyncpg ``max_inactive_connection_lifetime``),
# in seconds. Keep it BELOW DB_SESSION_TIMEOUT so the pool closes its own
# idle connections cleanly before the server terminates them.
DB_POOL_MAX_INACTIVE = config.getint('DB_POOL_MAX_INACTIVE', fallback=240)
DB_MAX_WORKERS = config.get('DB_MAX_WORKERS', fallback=128)

POSTGRES_SSL = config.getboolean('POSTGRES_SSL', fallback=False)
POSTGRES_SSL_CA = config.get('POSTGRES_SSL_CA')
POSTGRES_SSL_CERT = config.get('POSTGRES_SSL_CERT')
POSTGRES_SSL_KEY = config.get('POSTGRES_SSL_KEY')

# Timezone (For parsedate)
TIMEZONE = config.get("timezone", section="l18n", fallback="UTC")
USE_TIMEZONE = config.getboolean("USE_TIMEZONE", fallback=True)

DEFAULT_TIMEZONE = config.get(
    "default_timezone", section="l18n", fallback="America/New_York"
)
SYSTEM_LOCALE = config.get("locale", section="l18n", fallback="en_US.UTF-8")

### QuerySet (for QuerySource)
CACHE_HOST = config.get('CACHE_HOST', fallback='localhost')
CACHE_PORT = config.get('CACHE_PORT', fallback=6379)
CACHE_DB = config.get('CACHE_DB', fallback=0)
CACHE_URL = f"redis://{CACHE_HOST}:{CACHE_PORT!s}/{CACHE_DB}"
DEFAULT_SLUG_CACHE_TTL = config.getint(
    'DEFAULT_SLUG_CACHE_TTL',
    fallback=3600
)

## Redis as Database:
REDIS_HOST = config.get('REDIS_HOST', fallback='localhost')
REDIS_PORT = config.get('REDIS_PORT', fallback=6379)
REDIS_DB = config.get('REDIS_DB', fallback=1)
REDIS_URL = f"redis://{REDIS_HOST}:{REDIS_PORT!s}/{REDIS_DB}"

# QuerySet Cache (cache for queries)
QUERYSET_DB = config.get('QUERYSET_DB', fallback=3)
QUERYSET_REDIS = f"redis://{REDIS_HOST}:{REDIS_PORT}/{QUERYSET_DB}"
DEFAULT_QUERY_TIMEOUT = config.getint('DEFAULT_QUERY_TIMEOUT', fallback=3600)

### Memcache
MEMCACHE_DRIVER = config.get('MEMCACHE_DRIVER', fallback='memcache')
MEMCACHE_HOST = config.get('MEMCACHE_HOST', fallback='localhost')
MEMCACHE_PORT = config.getint('MEMCACHE_PORT', fallback=11211)
MEMCACHE_SERVICE = {
    'host': MEMCACHE_HOST,
    'port': MEMCACHE_PORT,
}

### Redash System
REDASH_HOST = config.get('REDASH_HOST')
REDASH_API_KEY = config.get('REDASH_API_KEY')


## Profiling:
URL_PROFILING = config.get('URL_PROFILING', fallback='http://localhost:5000')
### Resource Usage
API_TIMEOUT = 36000  # 10 minutes
SEMAPHORE_LIMIT = int(
    config.getint('SEMAPHORE_LIMIT', fallback=163840)
)

### Other database support:
## MYSQL
MYSQL_DRIVER = config.get('MYSQL_DRIVER', fallback='mysql')
MYSQL_HOST = config.get('MYSQL_HOST', fallback='127.0.0.1')
MYSQL_PORT = config.get('MYSQL_PORT', fallback='3306')
MYSQL_USER = config.get('MYSQL_USER')
MYSQL_PWD = config.get('MYSQL_PWD')
MYSQL_DATABASE = config.get('MYSQL_DATABASE')

### SQL Server (low-driver)
MSSQL_DRIVER = config.get('MSSQL_DRIVER', fallback='mssql')
MSSQL_HOST = config.get('MSSQL_HOST', fallback='127.0.0.1')
MSSQL_PORT = config.get('MSSQL_PORT', fallback='1407')
MSSQL_USER = config.get('MSSQL_USER')
MSSQL_PWD = config.get('MSSQL_PWD')
MSSQL_DATABASE = config.get('MSSQL_DATABASE')

### Microsoft SQL Server
SQLSERVER_DRIVER = config.get('SQLSERVER_DRIVER', fallback='sqlserver')
SQLSERVER_HOST = config.get('SQLSERVER_HOST', fallback='127.0.0.1')
SQLSERVER_PORT = config.get('SQLSERVER_PORT', fallback=1433)
SQLSERVER_USER = config.get('SQLSERVER_USER')
SQLSERVER_PWD = config.get('SQLSERVER_PWD')
SQLSERVER_DATABASE = config.get('SQLSERVER_DATABASE')
SQLSERVER_TDS_VERSION = config.get('SQLSERVER_TDS_VERSION', fallback='8.0')

## ORACLE
ORACLE_DRIVER = config.get('ORACLE_DRIVER', fallback='oracle')
ORACLE_HOST = config.get('ORACLE_HOST', fallback='127.0.0.1')
ORACLE_PORT = config.get('ORACLE_PORT', fallback=1521)
ORACLE_USER = config.get('ORACLE_USER')
ORACLE_PWD = config.get('ORACLE_PWD')
ORACLE_DATABASE = config.get('ORACLE_DATABASE')
ORACLE_CLIENT = config.get('ORACLE_CLIENT')

## JDBC
JDBC_DRIVER = config.get('JDBC_DRIVER', fallback='oracle')
JDBC_HOST = config.get('JDBC_HOST', fallback='127.0.0.1')
JDBC_PORT = config.get('JDBC_PORT', fallback='1521')
JDBC_USER = config.get('JDBC_USER')
JDBC_PWD = config.get('JDBC_PWD')
JDBC_DATABASE = config.get('JDBC_DATABASE')
oracle_jar = BASE_DIR.joinpath('bin', 'jar', 'ojdbc8.jar')
JDBC_JAR = config.getlist('JDBC_JAR', fallback=oracle_jar)
JDBC_CLASSPATH = config.get('JDBC_CLASSPATH', fallback=BASE_DIR.joinpath('bin', 'jar'))

## CASSANDRA
CASSANDRA_DRIVER = config.get('CASSANDRA_DRIVER', fallback='cassandra')
CASSANDRA_HOST = config.get('CASSANDRA_HOST', fallback='127.0.0.1')
CASSANDRA_PORT = config.get('CASSANDRA_PORT', fallback='9042')
CASSANDRA_USER = config.get('CASSANDRA_USER')
CASSANDRA_PWD = config.get('CASSANDRA_PWD')
CASSANDRA_DATABASE = config.get('CASSANDRA_DATABASE')

## SCYLLADB
SCYLLA_DRIVER = config.get('SCYLLA_DRIVER', fallback='scylladb')
SCYLLA_HOST = config.get('SCYLLA_HOST', fallback='127.0.0.1')
SCYLLA_PORT = config.get('SCYLLA_PORT', fallback='9042')
SCYLLA_USER = config.get('SCYLLA_USER')
SCYLLA_PWD = config.get('SCYLLA_PWD')
SCYLLA_DATABASE = config.get('SCYLLA_DATABASE')

## INFLUXDB
INFLUX_DRIVER = config.get('INFLUX_DRIVER', fallback='influx')
INFLUX_HOST = config.get('INFLUX_HOST', fallback='127.0.0.1')
INFLUX_PORT = config.get('INFLUX_PORT', fallback='8086')
INFLUX_USER = config.get('INFLUX_USER')
INFLUX_PWD = config.get('INFLUX_PWD')
INFLUX_DATABASE = config.get('INFLUX_DATABASE')
INFLUX_ORG = config.get('INFLUX_ORG', fallback='navigator')
INFLUX_TOKEN = config.get('INFLUX_TOKEN')
INFLUX_LOGGING = config.get('INFLUX_LOGGING', fallback='navigator_logs')

# BigQuery Service:
bq_file = config.get('BIGQUERY_CREDENTIALS', fallback='env/google/bigquery.json')
bq_file = Path(bq_file).resolve()
if not bq_file.exists():
    bq_file = BASE_DIR.joinpath('env', 'google', 'bigquery.json')

## Bigquery Credentials
BIGQUERY_CREDENTIALS = config.get('BIGQUERY_CREDENTIALS', fallback=bq_file)
if isinstance(BIGQUERY_CREDENTIALS, str):
    BIGQUERY_CREDENTIALS = Path(BIGQUERY_CREDENTIALS).resolve()
BIGQUERY_PROJECT_ID = config.get('BIGQUERY_PROJECT_ID')

# this is the backend for saving Query Execution
ENVIRONMENT = config.get('ENVIRONMENT', fallback='development')
USE_INFLUX = config.getboolean('USE_INFLUX', fallback=True)
QS_EVENT_BACKEND = config.get('QS_EVENT_BACKEND', fallback='influx')
QS_EVENT_TABLE = config.get('QS_EVENT_TABLE', fallback='querysource')
QS_EVENT_CREDENTIALS = {
    "host": INFLUX_HOST,
    "port": INFLUX_PORT,
    "bucket": INFLUX_DATABASE,
    "org": INFLUX_ORG,
    "token": INFLUX_TOKEN
}

# RETHINKDB
RT_DRIVER = config.get('RT_DRIVER', fallback='rethink')
RT_HOST = config.get('RT_HOST', fallback='localhost')
RT_PORT = config.get('RT_PORT', fallback=28015)
RT_DATABASE = config.get('RT_DATABASE', fallback='navigator')
RT_USER = config.get('RT_USER', fallback=None)
RT_PASSWORD = config.get('RT_PWD', fallback=None)

# MongoDB
MONGO_DRIVER = config.get('MONGO_DRIVER', fallback='mongo')
MONGO_HOST = config.get('MONGO_HOST', fallback='localhost')
MONGO_PORT = config.get('MONGO_PORT', fallback=27017)
MONGO_DATABASE = config.get('MONGO_DATABASE', fallback='navigator')
MONGO_USER = config.get('MONGO_USER')
MONGO_PASSWORD = config.get('MONGO_PWD')

# ArangoDB
ARANGODB_DRIVER = config.get('ARANGODB_DRIVER', fallback='arangodb')
ARANGODB_HOST = config.get('ARANGODB_HOST', fallback='localhost')
ARANGODB_PORT = config.getint('ARANGODB_PORT', fallback=8529)
ARANGODB_USER = config.get('ARANGODB_USER', fallback='root')
ARANGODB_PASSWORD = config.get('ARANGODB_PASSWORD')
ARANGODB_DATABASE = config.get('ARANGODB_DATABASE', fallback='_system')

# DocumentDB configuration:
DOCUMENTDB_HOSTNAME = config.get('DOCUMENTDB_HOSTNAME', fallback='localhost')
DOCUMENTDB_PORT = config.get('DOCUMENTDB_PORT', fallback=27017)
DOCUMENTDB_DATABASE = config.get('DOCUMENTDB_DATABASE', fallback='navigator')
DOCUMENTDB_USERNAME = config.get('DOCUMENTDB_USERNAME')
DOCUMENTDB_PASSWORD = config.get('DOCUMENTDB_PASSWORD')
DOCUMENTDB_TLSFILE = config.get('DOCUMENTDB_TLSFILE')
DOCUMENTDB_USE_SSL = config.getboolean('DOCUMENTDB_USE_SSL', fallback=True)
if isinstance(DOCUMENTDB_TLSFILE, str):
    DOCUMENTDB_TLSFILE = Path(DOCUMENTDB_TLSFILE).resolve()
    if not DOCUMENTDB_TLSFILE.exists():
        DOCUMENTDB_TLSFILE = None
if not DOCUMENTDB_TLSFILE:
    DOCUMENTDB_TLSFILE = BASE_DIR.joinpath('env', 'global-bundle.pem')

# Amazon AWS services:
DEFAULT_AWS_REGION = config.get('DEFAULT_AWS_REGION', fallback='us-east-1')

# DYNAMO DB:
DYNAMODB_REGION = config.get('DYNAMODB_REGION')
DYNAMODB_KEY = config.get('DYNAMODB_KEY')
DYNAMODB_SECRET = config.get('DYNAMODB_SECRET')

# Amazon Athena:
ATHENA_REGION = config.get('ATHENA_REGION')
ATHENA_KEY = config.get('ATHENA_KEY')
ATHENA_SECRET = config.get('ATHENA_SECRET')
ATHENA_BUCKET = config.get('ATHENA_BUCKET')
ATHENA_SCHEMA = config.get('ATHENA_SCHEMA')

## Jira JQL
JIRA_HOST = config.get('JIRA_HOST')
JIRA_USERNAME = config.get('JIRA_USERNAME')
JIRA_PASSWORD = config.get('JIRA_PASSWORD')
JIRA_TOKEN = config.get('JIRA_TOKEN')
JIRA_CERT = config.get('JIRA_CERT')

## HTTPClioent
HTTPCLIENT_MAX_SEMAPHORE = config.getint("HTTPCLIENT_MAX_SEMAPHORE", fallback=5)
HTTPCLIENT_MAX_WORKERS = config.getint("HTTPCLIENT_MAX_WORKERS", fallback=1)

## PDF rendering (WeasyPrint) worker pool -- bounds concurrent PDF renders:
PDF_RENDER_WORKERS = config.getint("PDF_RENDER_WORKERS", fallback=4)

## MultiQS thread guardrails:
MULTIQS_MAX_CONCURRENT_THREADS = config.getint(
    "MULTIQS_MAX_CONCURRENT_THREADS",
    fallback=4,
)
MULTIQS_MAX_SOURCES_PER_REQUEST = config.getint(
    "MULTIQS_MAX_SOURCES_PER_REQUEST",
    fallback=25,
)
MULTIQS_SOURCE_TIMEOUT_SECONDS = config.getint(
    "MULTIQS_SOURCE_TIMEOUT_SECONDS",
    fallback=30,
)
MULTIQS_PARQUET_MAX_ROWS = config.getint(
    "MULTIQS_PARQUET_MAX_ROWS",
    fallback=5_000_000,
)
MULTIQS_PARQUET_MAX_BYTES = config.getint(
    "MULTIQS_PARQUET_MAX_BYTES",
    fallback=1_073_741_824,
)

## Google API:
GOOGLE_API_KEY = config.get('GOOGLE_API_KEY')
GOOGLE_SEARCH_API_KEY = config.get('GOOGLE_SEARCH_API_KEY')
GOOGLE_SEARCH_ENGINE_ID = config.get('GOOGLE_SEARCH_ENGINE_ID')
GOOGLE_PLACES_API_KEY = config.get('GOOGLE_PLACES_API_KEY')
GOOGLE_CREDENTIALS_FILE = Path(
    config.get(
        'GOOGLE_CREDENTIALS_FILE',
        fallback=BASE_DIR.joinpath('env', 'google', 'key.json')
    )
)

# Google Analytics
GOOGLE_SERVICE_FILE = config.get('GA_SERVICE_ACCOUNT_NAME', fallback="ga-api-a78f7d886a47.json")
GOOGLE_SERVICE_PATH = config.get('GA_SERVICE_PATH', fallback=BASE_DIR.joinpath("env"))
GA_SERVICE_ACCOUNT_NAME = "google.json"
GA_SERVICE_PATH = "google/"

### SalesForce:
SALESFORCE_COMPANY = config.get('SALESFORCE_COMPANY')
SALESFORCE_INSTANCE = config.get('SALESFORCE_INSTANCE')
SALESFORCE_TOKEN = config.get('SALESFORCE_TOKEN')
SALESFORCE_DOMAIN = config.get('SALESFORCE_DOMAIN', fallback="test")
SALESFORCE_USERNAME = config.get('SALESFORCE_USERNAME')
SALESFORCE_PASSWORD = config.get('SALESFORCE_PASSWORD')

## ClickHouse:
CLICKHOUSE_DRIVER = config.get('CLICKHOUSE_DRIVER', fallback='clickhouse')
CLICKHOUSE_HOST = config.get('CLICKHOUSE_HOST', fallback='localhost')
CLICKHOUSE_PORT = config.getint('CLICKHOUSE_PORT', fallback=9000)
CLICKHOUSE_USER = config.get('CLICKHOUSE_USER')
CLICKHOUSE_PASSWORD = config.get('CLICKHOUSE_PASSWORD')
CLICKHOUSE_DATABASE = config.get('CLICKHOUSE_DATABASE', fallback='default')
CLICKHOUSE_SECURE = config.getboolean('CLICKHOUSE_SECURE', fallback=False)
CLICKHOUSE_CLIENT_NAME = config.get('CLICKHOUSE_CLIENT_NAME', fallback='Navigator')

## Elasticsearch
ELASTIC_DRIVER = config.get('ELASTIC_DRIVER', fallback='elastic')
ELASTIC_HOST = config.get('ELASTIC_HOST', fallback='localhost')
ELASTIC_PORT = config.getint('ELASTIC_PORT', fallback=9200)
ELASTIC_USER = config.get('ELASTIC_USER')
ELASTIC_PASSWORD = config.get('ELASTIC_PASSWORD')
ELASTIC_DATABASE = config.get('ELASTIC_DATABASE', fallback='default')
ELASTIC_PROTOCOL = config.get('ELASTIC_PROTOCOL', fallback='http')
ELASTIC_USE_SSL = config.getboolean('ELASTIC_USE_SSL', fallback=False)

# Oxylabs
OXYLABS_USERNAME = config.get('OXYLABS_USERNAME')
OXYLABS_PASSWORD = config.get('OXYLABS_PASSWORD')
OXYLABS_ENDPOINT = config.get('OXYLABS_ENDPOINT')

## Export Options (Output):
CSV_DEFAULT_DELIMITER = config.get('CSV_DEFAULT_DELIMITER', fallback=',')
CSV_DEFAULT_QUOTING = config.get('CSV_DEFAULT_QUOTING', fallback='string')

## QuerySource Model:
QS_QUERIES_SCHEMA = config.get('QS_QUERIES_SCHEMA', fallback='public')
QS_QUERIES_TABLE = config.get('QS_QUERIES_TABLE', fallback='queries')

## Ad-hoc SQL (queries/run):
# SQL drivers without a known dialect that queries/run accepts anyway. List one only when its
# database user is read-only: the guard cannot prove that its statements only read.
QS_READONLY_ANSI_DRIVERS = frozenset(
    name.strip().lower() for name in config.getlist("QS_READONLY_ANSI_DRIVERS", fallback=[]) if name.strip()
)

## Describe API (FEAT-148):
# Max pre-filtered rows the describe list scans before ABAC + in-memory paging.
QS_DESCRIBE_MAX_SCAN = config.getint('QS_DESCRIBE_MAX_SCAN', fallback=10000)
# Session groups that may see admin-only describe fields (dwh_info, cache_options, ...).
QS_DESCRIBE_ADMIN_GROUPS = [
    g.strip().lower()
    for g in str(config.get('QS_DESCRIBE_ADMIN_GROUPS', fallback='admin,superuser')).split(',')
    if g.strip()
]
# Seconds allowed for GET /api/v1/queries/{slug}/columns to prepare the statement.
QS_DESCRIBE_COLUMNS_TIMEOUT = float(config.get('QS_DESCRIBE_COLUMNS_TIMEOUT', fallback=5))
# FEAT-182: when False, describe list/detail/columns require slug:list / slug:describe
# and no longer accept slug:execute as a fallback.
QS_DESCRIBE_EXECUTE_FALLBACK = config.getboolean('QS_DESCRIBE_EXECUTE_FALLBACK', fallback=True)

## QSScheduler (APScheduler-based query scheduler):
ENABLE_QS_SCHEDULER = config.getboolean('ENABLE_QS_SCHEDULER', fallback=False)
QS_SCHEDULER_TIMEZONE = config.get('QS_SCHEDULER_TIMEZONE', fallback=TIMEZONE)
QS_SCHEDULER_MAX_INSTANCES = config.getint('QS_SCHEDULER_MAX_INSTANCES', fallback=1)
QS_SCHEDULER_COALESCE = config.getboolean('QS_SCHEDULER_COALESCE', fallback=True)
## QSScheduler execution history (FEAT-181): DocumentDB-backed, TTL-retained.
QS_SCHEDULER_HISTORY = config.getboolean('QS_SCHEDULER_HISTORY', fallback=True)
QS_SCHEDULER_HISTORY_DATABASE = config.get('QS_SCHEDULER_HISTORY_DATABASE', fallback=DOCUMENTDB_DATABASE)
QS_SCHEDULER_HISTORY_COLLECTION = config.get('QS_SCHEDULER_HISTORY_COLLECTION', fallback='qs_scheduler_runs')
QS_SCHEDULER_HISTORY_TTL_DAYS = config.getint('QS_SCHEDULER_HISTORY_TTL_DAYS', fallback=90)
QS_SCHEDULER_HISTORY_QUEUE = config.getint('QS_SCHEDULER_HISTORY_QUEUE', fallback=1000)
QS_SCHEDULER_HISTORY_DRAIN_TIMEOUT = float(config.get('QS_SCHEDULER_HISTORY_DRAIN_TIMEOUT', fallback=5))
QS_SCHEDULER_CLAIM_TIMEOUT = float(config.get('QS_SCHEDULER_CLAIM_TIMEOUT', fallback=2.0))
QS_SCHEDULER_HISTORY_READ_TIMEOUT = float(config.get('QS_SCHEDULER_HISTORY_READ_TIMEOUT', fallback=3.0))
QS_SCHEDULER_RUN_TIMEOUT = config.getint('QS_SCHEDULER_RUN_TIMEOUT', fallback=21600)
QS_SCHEDULER_SLOT_LOOKBACK = config.getint('QS_SCHEDULER_SLOT_LOOKBACK', fallback=86400)
QS_SCHEDULER_INTERVAL_ANCHOR = config.get('QS_SCHEDULER_INTERVAL_ANCHOR', fallback='2000-01-01T00:00:00')
QS_SCHEDULER_ERROR_MAX = config.getint('QS_SCHEDULER_ERROR_MAX', fallback=4000)
## Failure alerts (async-notify): telegram | email | slack | none
QS_SCHEDULER_NOTIFY = config.get('QS_SCHEDULER_NOTIFY', fallback='telegram')
QS_SCHEDULER_ALERT_COOLDOWN = config.getint('QS_SCHEDULER_ALERT_COOLDOWN', fallback=600)
QS_SCHEDULER_ALERT_URL = config.get('QS_SCHEDULER_ALERT_URL', fallback=None)
EVENT_CHAT_BOT = config.get('EVENT_CHAT_BOT', fallback=None)
EVENT_CHAT_ID = config.get('EVENT_CHAT_ID', fallback=None)
## Alert recipients for the email (comma-separated) and slack providers.
QS_SCHEDULER_ALERT_EMAILS = config.get('QS_SCHEDULER_ALERT_EMAILS', fallback=None)
QS_SCHEDULER_ALERT_SLACK_CHANNEL = config.get(
    'QS_SCHEDULER_ALERT_SLACK_CHANNEL', fallback=config.get('SLACK_DEFAULT_CHANNEL', fallback=None)
)

## QuerySource Query Timeout:
DEFAULT_QUERY_TIMEOUT = config.getint('DEFAULT_QUERY_TIMEOUT', fallback=3600)
DEFAULT_QUERY_FORMAT = config.get(
    'DEFAULT_QUERY_FORMAT',
    fallback='native'
)

## qsurl (FEAT-152): rows a pushdown result may have before an in-memory residual plan runs.
QSURL_MAX_RESIDUAL_ROWS = config.getint("QSURL_MAX_RESIDUAL_ROWS", fallback=50000)

## OData v4 endpoint for Power BI (FEAT-188).
ODATA_ENABLED = config.getboolean("ODATA_ENABLED", fallback=False)
ODATA_BASE_URL = (config.get("ODATA_BASE_URL", fallback=None) or "").rstrip("/") or None
ODATA_RESOURCE_URI = config.get("ODATA_RESOURCE_URI", fallback=None) or None
ODATA_AUTHORIZATION_URI = config.get("ODATA_AUTHORIZATION_URI", fallback=None)
ODATA_PAGE_SIZE = config.getint("ODATA_PAGE_SIZE", fallback=5000)
ODATA_SCHEMA_CACHE_TTL = config.getint("ODATA_SCHEMA_CACHE_TTL", fallback=900)
ODATA_NAMESPACE = config.get("ODATA_NAMESPACE", fallback="QuerySource")


def odata_resource_uri() -> str | None:
    """Return the configured resource URI or the service root's origin."""
    if ODATA_RESOURCE_URI is not None:
        return ODATA_RESOURCE_URI
    if not ODATA_BASE_URL:
        return None
    parts = urlsplit(ODATA_BASE_URL)
    return f"{parts.scheme}://{parts.netloc}"


def validate_odata_settings() -> None:
    """Validate OData settings when enabled.

    Raises:
        ValueError: If a required setting is invalid.
    """
    if not ODATA_ENABLED:
        return
    if not ODATA_BASE_URL:
        raise ValueError("ODATA_BASE_URL is required")
    try:
        base = urlsplit(ODATA_BASE_URL)
        if (
            base.scheme != "https"
            or not base.hostname
            or base.port is not None
            and base.port < 1
            or base.username is not None
            or base.password is not None
            or not base.path
            or base.query
            or base.fragment
        ):
            raise ValueError("ODATA_BASE_URL must be an HTTPS URL with a path and no userinfo, query or fragment")
    except ValueError:
        raise ValueError("ODATA_BASE_URL must be an HTTPS URL with a path and no userinfo, query or fragment") from None
    if not ODATA_AUTHORIZATION_URI:
        raise ValueError("ODATA_AUTHORIZATION_URI is required")
    try:
        authorization = urlsplit(ODATA_AUTHORIZATION_URI)
        if authorization.scheme != "https" or not authorization.hostname:
            raise ValueError
    except ValueError:
        raise ValueError("ODATA_AUTHORIZATION_URI must be an HTTPS URL") from None
    origin = f"{base.scheme}://{base.netloc}"
    if ODATA_RESOURCE_URI is not None and ODATA_RESOURCE_URI != origin:
        raise ValueError("ODATA_RESOURCE_URI must match the ODATA_BASE_URL origin")
    if ODATA_PAGE_SIZE <= 0:
        raise ValueError("ODATA_PAGE_SIZE must be positive")
    if ODATA_SCHEMA_CACHE_TTL < 0:
        raise ValueError("ODATA_SCHEMA_CACHE_TTL must be non-negative")


## Query parameters that must never reach the query parser.
# Authentication/transport-related params (e.g. ?auth=..., ?apikey=...) get
# appended to API URLs by upstream gateways/clients and would otherwise be
# interpreted as query conditions/filters by QuerySource and MultiQuery.
# Configurable via the EXCLUDED_QUERY_PARAMETERS env var (comma-separated).
# Matched case-insensitively against query-parameter names.
EXCLUDED_QUERY_PARAMETERS: set = {
    p.strip().lower() for p in config.getlist('EXCLUDED_QUERY_PARAMETERS') if p.strip()
} or {'auth', 'apikey', 'api_key', 'authorization'}

## Geoloc Support:
GEOLOC_API_KEY = config.get('GEOLOC_API_KEY')

### Query Cache functionality:
"""
RabbitMQ Configuration.
"""
USE_RABBITMQ = config.getboolean('USE_RABBITMQ', fallback=False)
RABBITMQ_HOST = config.get("RABBITMQ_HOST", fallback="localhost")
RABBITMQ_PORT = config.get("RABBITMQ_PORT", fallback=5672)
RABBITMQ_USER = config.get("RABBITMQ_USER", fallback="guest")
RABBITMQ_PASS = config.get("RABBITMQ_PASS", fallback="guest")
RABBITMQ_VHOST = config.get("RABBITMQ_VHOST", fallback="navigator")
# DSN
rabbitmq_dsn = f"amqp://{RABBITMQ_USER}:{RABBITMQ_PASS}@{RABBITMQ_HOST}:{RABBITMQ_PORT}/{RABBITMQ_VHOST}"
BROKER_MANAGER_QUEUE_SIZE = config.getint(
    "BROKER_MANAGER_QUEUE_SIZE",
    fallback=4
)

# Dask Cluster:
USE_DASK = config.getboolean("USE_DASK", fallback=False)
DASK_SCHEDULER = config.get("DASK_SCHEDULER", fallback="tcp://127.0.0.1:8786")
DASK_SCHEDULER_PORT = config.get(
    "DASK_SCHEDULER_PORT",
    fallback=8786
)

# Modin Cluster:
USE_MODIN = config.getboolean("USE_MODIN", fallback=False)
MODIN_CLUSTER_CONFIG = config.get(
    "MODIN_CLUSTER_CONFIG",
    fallback="local"
)
MODIN_SERVER = config.get("MODIN_SERVER", fallback="tcp://127.0.0.1:8786")

# Vector Models:
USE_VECTORS = config.getboolean("USE_VECTORS", fallback=True)
vector_models = config.getlist("VECTOR_MODELS")
if not vector_models:
    vector_models = ["word2vec-google-news-300"]

# Gensim Folder:
GENSIM_DATA_DIR = config.get(
    'GENSIM_DATA_DIR',
    fallback=BASE_DIR.joinpath('data', 'gensim')
)
os.environ['GENSIM_DATA_DIR'] = str(GENSIM_DATA_DIR)

# PBAC (FEAT-091) — Policy-Based Access Control settings
QS_PBAC_ENABLED = config.getboolean('QS_PBAC_ENABLED', fallback=True)
QS_POLICY_PATH = config.get('QS_POLICY_PATH', fallback=str(BASE_DIR / 'policies'))
QS_PBAC_CACHE_TTL = config.getint('QS_PBAC_CACHE_TTL', fallback=300)
# FEAT-182: abort startup when QS_PBAC_ENABLED is on but the PBAC bootstrap failed,
# instead of silently running with enforcement off.
QS_PBAC_STRICT_BOOT = config.getboolean('QS_PBAC_STRICT_BOOT', fallback=True)

# Allow requests that carry no user session but were authorized by a
# sessionless navigator-auth authz backend (IP / host / User-Agent, e.g.
# authz_allowed_ips, authz_useragent) to be evaluated by PBAC instead of being
# denied outright (fail-closed). The request must be stamped by navigator-auth
# (request[AUTHZ_BACKEND_KEY]); it is then evaluated under a synthetic identity
# with groups ['authorized', <backend>], so an explicit allow policy (see
# policies/authorized.yaml) must still grant access — this is NOT a bypass.
# Default: False (keep fail-closed behaviour).
QS_PBAC_ALLOW_SESSIONLESS_AUTHZ = config.getboolean(
    'QS_PBAC_ALLOW_SESSIONLESS_AUTHZ', fallback=False
)

# ── Semantic layer (FEAT-175) ─────────────────────────────────────────────────
QS_SEMANTIC_MODELS_DIR = config.get('QS_SEMANTIC_MODELS_DIR', fallback=str(BASE_DIR / 'semantic'))
QS_SEMANTIC_DEFAULT_LIMIT = config.getint('QS_SEMANTIC_DEFAULT_LIMIT', fallback=500)
QS_SEMANTIC_MAX_LIMIT = config.getint('QS_SEMANTIC_MAX_LIMIT', fallback=5000)
QS_SEMANTIC_MAX_FILTERS = config.getint('QS_SEMANTIC_MAX_FILTERS', fallback=32)
QS_SEMANTIC_CACHE_SIZE = config.getint('QS_SEMANTIC_CACHE_SIZE', fallback=64)
QS_SEMANTIC_MAX_MODEL_BYTES = config.getint('QS_SEMANTIC_MAX_MODEL_BYTES', fallback=2 * 1024 * 1024)

# ── Airtable Integration (FEAT-096) ───────────────────────────────────────────
# OAuth2 client credentials (server-side; never sent to the browser).
AIRTABLE_CLIENT_ID = config.get('AIRTABLE_CLIENT_ID')
AIRTABLE_CLIENT_SECRET = config.get('AIRTABLE_CLIENT_SECRET')

# Optional: default base id used when YAML does not specify one.
AIRTABLE_BASE_ID = config.get('AIRTABLE_BASE_ID')

# Server-wide Personal Access Token used when no user session is present.
# Per FEAT-096 §1 Non-Goals: a single global PAT only (no per-user PATs).
AIRTABLE_ACCESS_TOKEN = config.get('AIRTABLE_ACCESS_TOKEN')

# Must match the redirect URI registered with the Airtable OAuth2 app.
# Defaults assume QuerySource is reachable at its canonical /api/v1/qs/ path.
AIRTABLE_REDIRECT_URI = config.get(
    'AIRTABLE_REDIRECT_URI',
    fallback='http://localhost:5000/api/v1/qs/integrations/airtable/callback',
)

# Space-separated OAuth2 scopes requested during the consent flow.
# Override via AIRTABLE_OAUTH_SCOPES env var to add or restrict access.
AIRTABLE_OAUTH_SCOPES = config.get(
    'AIRTABLE_OAUTH_SCOPES',
    fallback='data.records:read data.recordComments:read schema.bases:read'
)

# Feature flag — when False (the default), the /connect and /callback
# routes are NOT registered by QuerySource.setup(). PAT-only operation
# of AirtableSource still works regardless.
QS_AIRTABLE_OAUTH_ENABLED = config.getboolean(
    'QS_AIRTABLE_OAUTH_ENABLED', fallback=False
)

# ── QWorker Remote Execution (FEAT-101) ───────────────────────────────────────
# Host/port of the remote qworker server used when MultiQS queries have
# ``remote: true``.  QWORKER_HOST=None means remote execution is not configured
# and any ``remote: true`` query without an explicit ``worker:`` key will raise
# DriverError at dispatch time.
QWORKER_HOST = config.get('QWORKER_HOST', fallback=None)
QWORKER_PORT = config.getint('QWORKER_PORT', fallback=8888)
# TCP connection timeout in seconds (how long QClient waits to establish a
# connection to the qworker server).
QWORKER_TIMEOUT = config.getint('QWORKER_TIMEOUT', fallback=5)
# Query execution timeout in seconds (wraps the entire client.run() call via
# asyncio.wait_for; independent from the TCP connection timeout above).
QWORKER_QUERY_TIMEOUT = config.getint('QWORKER_QUERY_TIMEOUT', fallback=60)

# Pre-parsed worker list for QClient.
# Supports "host1:port1,host2:port2" or plain "host1,host2" (uses QWORKER_PORT).
_qworker_hosts_raw = config.get('QWORKER_HOST', fallback=None)
QWORKER_WORKERS: list = []
if _qworker_hosts_raw:
    for _h in _qworker_hosts_raw.split(','):
        _h = _h.strip()
        if ':' in _h:
            _hh, _hp = _h.rsplit(':', 1)
            QWORKER_WORKERS.append((_hh.strip(), int(_hp)))
        else:
            QWORKER_WORKERS.append((_h, QWORKER_PORT))

try:
    from settings.settings import *  # pylint: disable=W0614,W0401 # noqa
except ImportError:
    pass
