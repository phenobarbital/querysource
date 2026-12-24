# PostgreSQL users per function

QuerySource can use a different PostgreSQL user for each function. Every user is optional.
Only the user and password change: the host, port and database are those of the fallback.

| Function | Variables | When unset |
|---|---|---|
| Datasource management | `QS_DATASOURCES_USER`, `QS_DATASOURCES_PWD` | `DB*` (lookup of a datasource that is not in memory: `PG_*`) |
| Query management | `QS_MANAGEMENT_USER`, `QS_MANAGEMENT_PWD` | `DB*` |
| Query executor | `QS_EXECUTOR_USER`, `QS_EXECUTOR_PWD` | `PG_*` |
| MultiQuery, read | `QS_MULTIQUERY_USER`, `QS_MULTIQUERY_PWD` | `PG_*` |
| MultiQuery, write | `QS_MULTIQUERY_WRITE_USER`, `QS_MULTIQUERY_WRITE_PWD` | `DB*` |

Here `DB*` means `DBUSER` and `DBPWD` at `DBHOST`, `DBPORT` and `DBNAME`. `PG_*` means
`PG_USER` and `PG_PWD` at `PG_HOST`, `PG_PORT` and `PG_DATABASE`.

Set both variables of a function or neither. With only one, QuerySource does not start, and
the error names both variables. An empty value counts as unset. The passwords of these ten
variables may contain characters such as `@`, `/`, `:` or `%`: QuerySource encodes them.

## What each user covers

**Datasource management**

- The datasources API, when it reads and writes `public.datasources`.
- The load of the datasources at startup.
- The lookup of a datasource that is not in memory.

**Query management**

This user replaces `DB*` in the main connection pool, so it covers everything that uses that pool:

- The query management API (`/api/v1/management/queries`), including moves between stores.
- The discovery of tenant query stores at startup.
- The reads of query definitions on the HTTP event loop, including describe and the slugs
  that users run.

**Query executor**

- Requests to the query executor (run, test and schema) with `driver: pg`.

**MultiQuery, read**

- MultiQuery child queries that use the default PostgreSQL connection: slugs, raw queries
  with `driver: pg`, and semantic queries whose model names no datasource.

**MultiQuery, write**

- The `TableDelete` step.
- The `ExecuteSQL` step and the source hooks.
- The `Table` and `TableOutput` steps when they write to PostgreSQL.

**What keeps its current user**

- Single queries and slugs run outside MultiQuery keep `PG_*`. Their definitions are still
  read with the query management user on the HTTP event loop.
- Named datasources and the `pg_admin` driver keep their own credentials. This also applies
  to a semantic model that names a datasource.
- The variables API (`/api/v2/qs/variables`) and the `querysource` command line keep `DB*`.
- In lazy mode, the main connection and the reads of query definitions keep `PG_*`. The
  query management user is not used.
- Reads of query definitions outside the HTTP event loop keep `PG_*`.

## Permissions

These are the minimum permissions of each user. Replace the database name (`querysource`),
the tenant schema (`tenant_a`), the data schema (`sales`) and the passwords with your own
values. Skip a user that you do not plan to configure.

### Datasource management

```sql
CREATE ROLE qs_datasources LOGIN PASSWORD 'change-me';
GRANT CONNECT ON DATABASE querysource TO qs_datasources;
GRANT USAGE ON SCHEMA public TO qs_datasources;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.datasources TO qs_datasources;
-- If the table uses sequences, also grant USAGE on each of them.
```

### Query management

```sql
CREATE ROLE qs_management LOGIN PASSWORD 'change-me';
GRANT CONNECT ON DATABASE querysource TO qs_management;
GRANT USAGE ON SCHEMA public, tenant_a TO qs_management;
-- public.queries is the default store (QS_QUERIES_SCHEMA and QS_QUERIES_TABLE).
GRANT SELECT, INSERT, UPDATE, DELETE ON public.queries TO qs_management;
-- Repeat for the queries table of every tenant schema.
GRANT SELECT, INSERT, UPDATE, DELETE ON tenant_a.queries TO qs_management;
```

A store with scheduled queries may also have an audit table named `<table>_run_as_audit`.
Where it exists, this user must be able to write to it. Without that permission, changes to
the run-as identity of a scheduled query fail, including its move to another store.

```sql
GRANT SELECT, INSERT ON public.queries_run_as_audit TO qs_management;
-- If the table uses sequences, also grant USAGE on each of them.
```

### Query executor and MultiQuery read

```sql
CREATE ROLE qs_executor LOGIN PASSWORD 'change-me';
CREATE ROLE qs_multiquery LOGIN PASSWORD 'change-me';
GRANT CONNECT ON DATABASE querysource TO qs_executor, qs_multiquery;
GRANT USAGE ON SCHEMA sales TO qs_executor, qs_multiquery;
GRANT SELECT ON ALL TABLES IN SCHEMA sales TO qs_executor, qs_multiquery;
```

Do not give these users access to `public.datasources`: that table holds credentials, and
the executor runs the SQL that the request sends. Take care if your data is in `public`,
because `GRANT SELECT ON ALL TABLES IN SCHEMA public` includes that table.

`GRANT ... ON ALL TABLES` covers only the tables that exist now. For tables created later,
use `ALTER DEFAULT PRIVILEGES` for each role that creates them. For example, for tables
that the MultiQuery write user creates:

```sql
ALTER DEFAULT PRIVILEGES FOR ROLE qs_multiquery_write IN SCHEMA sales
    GRANT SELECT ON TABLES TO qs_executor, qs_multiquery;
```

### MultiQuery write

```sql
CREATE ROLE qs_multiquery_write LOGIN PASSWORD 'change-me';
GRANT CONNECT ON DATABASE querysource TO qs_multiquery_write;
-- TableDelete stages the keys in a temporary table.
GRANT TEMP ON DATABASE querysource TO qs_multiquery_write;
GRANT USAGE ON SCHEMA sales TO qs_multiquery_write;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA sales TO qs_multiquery_write;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA sales TO qs_multiquery_write;
```

Add these only where your pipelines need them:

- `TRUNCATE` on a table that a step empties before it loads the data.
- `CREATE` on a schema where an output creates tables.
- Ownership of a table (or membership in the owner role) where an output drops the table or
  adds a primary key or unique constraint to it.
- Whatever else the statements of your `ExecuteSQL` steps and hooks need.

## Enable the users

1. Create the PostgreSQL users.
2. Grant their permissions.
3. Set both variables of **one** function. If you use qworker, set them there too.
4. Restart QuerySource (and qworker).
5. Check the startup log. There is one line per function:

   ```text
   PostgreSQL role datasources: user=nav_rw (fallback)
   PostgreSQL role management: user=qs_management (configured)
   PostgreSQL role executor: user=nav_ro (fallback)
   PostgreSQL role multiquery: user=nav_ro (fallback)
   PostgreSQL role multiquery_write: user=nav_rw (fallback)
   ```

   An unset datasource function shows the `DB*` user, although the lookup of a datasource
   that is not in memory uses `PG_*`.
6. Test that function, then repeat from step 3 for the next one.

To go back, remove both variables of the function and restart.

## Before you enable them

- **Tenants can disappear without an error.** QuerySource finds tenant stores in
  `information_schema`, which lists only the tables the user can access. If the query
  management user has no permission on a tenant's table, that tenant is not found.
- **A missing permission on `public.datasources` can stop startup.** The datasources are
  loaded at startup with the datasource management user. If only the query management user
  is set, `DB*` still loads them and still needs access to that table.
- **The main pool is shared.** Applications that take connections from
  `app['qs_connection']` also get the query management user.
- **`PG_*` still reads the query tables.** It needs `SELECT` on them for reads of query
  definitions in lazy mode and outside the HTTP event loop. It also needs `SELECT` on
  `public.datasources` while the datasource management user is unset.
- **Flowtask.** It shares the PostgreSQL output with QuerySource. If Flowtask loads the
  same variables, it also writes with the MultiQuery write user.
- **qworker has its own environment.** It reads the variables from its own environment.
  Set them there too, or remote MultiQuery children keep `PG_*`.
- **Table ownership.** A table that an output creates belongs to the MultiQuery write user.
  `DB*` may need membership in that role to change the table later.
- **`CONNECTION LIMIT`.** These users add no connection pools, but their short-lived
  connections count against the `CONNECTION LIMIT` of each PostgreSQL user.
- **Per-user credentials (FEAT-091)** have no effect on the `pg` driver today, because a
  connection string takes precedence over them. These variables do not change that.
