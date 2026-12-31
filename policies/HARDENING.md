# QuerySource PBAC — Política de Endurecimiento

Guía para migrar desde la *baseline permisiva* (`baseline.yaml`) hacia un control
de acceso de mínimo privilegio, sin interrumpir la operación en ningún paso.

> Aplica con `QS_PBAC_ENABLED=True`. Todos los archivos `policies/*.yaml` se
> fusionan en un único conjunto al arranque. Cambiar un YAML requiere
> **reiniciar el servicio** (o disparar un `reload()` explícito).

---

## 1. Reglas del motor (lo que debes tener presente)

Por cada request QS evalúa `(resource_type, resource_name, action)`. El motor Rust
(`rs_pep`) decide así:

1. Conserva las políticas que matchean **tenant + resource + action + subject + environment**.
2. **`enforcing: true`** → la primera que matchea (mayor `priority`) decide al instante.
3. Si no hay enforcing → gana el mejor `allow` vs. el mejor `deny`:
   **el allow gana solo si su `priority` es estrictamente mayor; el deny gana en empate.**
4. Si nada matchea → `ABAC_DEFAULT_EFFECT` (env, default **`deny`**).

Capa del handler QS: **sin sesión autenticada → 404 siempre** (fail-closed),
independientemente de las políticas.

### Semántica de matching

| Campo | Vacío / omitido | Comodín | Notas |
|-------|-----------------|---------|-------|
| `resources` | matchea **todos** | `"*"` o `"*:*"` | debe ser `tipo:patrón`; glob (`*` `?`) y regex. Un token sin `:` **no matchea nada**. |
| `actions` | matchea **todas** | `"*"` | exacto o `*`. |
| `subjects` | `groups`+`users`+`roles` vacíos → **todos** | `groups: ["*"]` → todos | `exclude_*` se evalúa primero: pertenecer = no-match inmediato. |

**Tipos de recurso**: `slug`, `datasource`, `driver`, `raw_query`.
**Acciones en uso**: `slug:execute`, `slug:list`, `slug:read`, `datasource:use`,
`datasource:list`, `driver:use`, `driver:list`, `raw_query:execute`, y (FEAT-182)
`slug:view`, `slug:manage`, `driver:query`, y (FEAT-189, solo claves API)
`slug:multi_execute`, `slug:multi_source`, `slug:multi_export`, `slug:multi_write`,
`slug:multi_raw`, `slug:multi_remote`.

| Acción (FEAT-182) | Recurso | La comprueba |
|---|---|---|
| `slug:view` | `slug:<slug>` (uno) / `slug:*` (listado, `:meta`, catálogo de stores) | `GET /api/v1/management/queries*`, `GET /api/v1/management/query-stores` |
| `slug:manage` | `slug:<slug>` | `POST/PUT/PATCH/DELETE /api/v1/management/queries*`, `POST …/queries/{slug}/move` |
| `driver:query` | `driver:<driver>` | ruta directa `/api/v2/queries/{driver}/{source}/{attribute}` (sin slug) |
| `raw_query:execute` + `driver:use` | `raw_query:raw_query` / `driver:<driver>` | `POST /api/v2/test/queries` (igual que `/api/v1/queries/run`) |

El listado de gestión es **todo-o-nada** (`slug:view` sobre `slug:*`): no se
filtra por slug porque pagina y cuenta en SQL. La visibilidad por slug es
cometido de la API *describe*. Sin `slug:view` la respuesta es 404.

> `effect` debe ir en **minúsculas** (`allow` / `deny`).

> **Políticas que no cargan (FEAT-196)**: si una política declarada en el directorio
> no se puede cargar (por ejemplo, un recurso que no es texto como `5` o `null`),
> QuerySource rechaza el directorio al arrancar en vez de continuar sin ella.

> **Exclusiones con `!` (FEAT-196)**: un recurso que empieza por `!` (por ejemplo `"!slug:secret"`)
> **no está soportado**. QuerySource rechaza el directorio de políticas al arrancar
> (`PBAC bootstrap failed ...`, y con `QS_PBAC_STRICT_BOOT` el servicio no inicia).
> Para excluir un recurso, escribe una política `deny` aparte con mayor `priority`
> que el `allow`, con **las mismas `actions`** que este (las que no liste el `deny`
> siguen concedidas) y con `enforcing: true` si el `allow` es `enforcing` (§1).

```yaml
# Excluye `secret` de un allow sobre `slug:*` con actions execute y list.
- name: deny_secret_slug
  effect: deny
  resources: ["slug:secret"]
  actions: ["slug:execute", "slug:list"]
  subjects:
    groups: ["*"]
  priority: 110        # mayor que la del allow
  enforcing: true      # necesario si el allow es enforcing
```

### Escritura de datasources (FEAT-185)

Las operaciones `PUT`, `POST` y `DELETE` sobre cualquier endpoint de
datasources requieren pertenecer a `superuser`, `admin` o `dba`, tanto con PBAC
activado como desactivado. Una petición sin identidad recibe `401`; una
identidad sin uno de esos grupos recibe `403`. Cada denegación genera una línea
de WARNING. Las peticiones autorizadas por grupo siguen estando sujetas a PBAC
cuando está activado.

La tabla `public.datasources` está protegida contra escrituras fuera de la API
de datasources. Destinos, SQL protegido, hooks, raw queries, slugs y variables
no pueden insertar, actualizar, truncar ni borrar esa tabla, para ningún
usuario. Los slugs o pipelines existentes que la mantengan deben migrarse a la
API; antes del despliegue, busca `datasources` en las definiciones almacenadas
para localizar los afectados. Esta comprobación de SQL es conservadora y no
puede detectar escrituras ocultas dentro de funciones o vistas.

Las instalaciones con un directorio de políticas propio no reciben la política
incluida en QuerySource. Para permitir que `dba` lea y liste datasources, añade
esta regla (sin `enforcing`, para poder restringirla con una política de mayor
prioridad):

```yaml
- name: dba_datasource_management
  effect: allow
  description: "DBA group may read and list datasources; writes are also gated by group."
  resources: ["datasource:*"]
  actions: ["datasource:read", "datasource:list"]
  subjects:
    groups: [dba]
  priority: 50
```

Como defensa adicional, concede a la cuenta de solo lectura únicamente los
permisos necesarios y revoca los permisos de escritura:

```sql
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.datasources FROM <PG_USER>;
```

La comprobación SQL no puede ver escrituras realizadas dentro de funciones o
vistas; el `REVOKE` es el respaldo para esos casos.

---

## 2. Estrategia de endurecimiento progresivo

La baseline (`authenticated_allow_all`, priority 1, non-enforcing) es un **piso**.
Endurecer = colocar políticas con **priority mayor** que la corrijan, en este orden:

```
priority 100  enforcing  →  admin_full_access      (intocable; admins siempre pasan)
priority  90  enforcing  →  service accounts        (CI/CD, bots)
priority  50             →  deny duros              (raw_query, recursos sensibles)
priority  30             →  allow específicos       (grupo ↔ recurso)
priority   1  non-enforc →  authenticated_allow_all (baseline; se elimina al final)
```

**Tácticas clave (derivadas de las reglas del motor):**

- **Deny gana en empate** → para prohibir algo a *casi* todos pero permitir a un
  grupo, da al `allow` una `priority` mayor que la del `deny` (no igual).
- **`enforcing: true` corta** → úsalo solo para reglas absolutas (admin, o un
  deny de cumplimiento que nadie debe poder sobreescribir). No lo uses en reglas
  que quieras poder matizar después.
- **Migra por recurso**, no de golpe: añade políticas explícitas, observa los
  `PBAC denied` en logs, y solo cuando todo grupo legítimo tenga su `allow`
  explícito, **elimina `baseline.yaml`** (ese borrado es el que activa el
  mínimo privilegio real: lo no permitido pasa a deny por default).

---

## 3. Ejemplos de políticas de endurecimiento

### 3.1 Bloquear raw queries para todos salvo data-engineers

`raw_queries.yaml`:

```yaml
version: "1.0"
defaults:
  effect: deny
policies:
  # Deny duro para cualquiera: tapa la baseline (priority 1).
  - name: deny_raw_queries_default
    effect: deny
    description: "Las raw queries (SQL inline) están prohibidas por defecto."
    resources: ["raw_query:*"]
    actions: ["raw_query:execute"]
    subjects:
      groups: ["*"]
    priority: 40

  # Excepción: data-engineers SÍ pueden. priority > deny → el allow gana.
  - name: allow_raw_queries_data_engineers
    effect: allow
    description: "Data engineers pueden ejecutar raw queries."
    resources: ["raw_query:*"]
    actions: ["raw_query:execute"]
    subjects:
      groups: ["data-engineers"]
    priority: 50
```

### 3.2 Restringir un grupo a slugs con cierto prefijo

`slugs.yaml`:

```yaml
version: "1.0"
defaults:
  effect: deny
policies:
  # Analysts solo ven/ejecutan slugs "finance_*".
  - name: analysts_finance_slugs
    effect: allow
    description: "Analysts ejecutan y listan únicamente slugs finance_*."
    resources: ["slug:finance_*"]
    actions: ["slug:execute", "slug:list", "slug:read"]
    subjects:
      groups: ["analysts"]
    priority: 30

  # Cualquier slug que NO sea finance_* queda denegado para analysts.
  - name: analysts_deny_other_slugs
    effect: deny
    description: "Analysts no acceden a slugs fuera de finance_*."
    resources: ["slug:*"]
    actions: ["slug:execute", "slug:list", "slug:read"]
    subjects:
      groups: ["analysts"]
    priority: 35   # > 30: este deny gana sobre la baseline y acota el allow anterior
```

> Mientras `baseline.yaml` siga presente, los analysts conservan acceso amplio por
> el piso (priority 1) salvo donde un deny de mayor priority los acote. El recorte
> total ocurre al **eliminar la baseline**.

### 3.3 Datasource/driver sensible: solo lectura para un grupo

`datasources.yaml`:

```yaml
version: "1.0"
defaults:
  effect: deny
policies:
  - name: deny_prod_db_default
    effect: deny
    description: "El datasource de producción está vetado por defecto."
    resources: ["datasource:prod_*"]
    actions: ["datasource:use", "datasource:list"]
    subjects:
      groups: ["*"]
    priority: 40

  - name: allow_prod_db_reporting
    effect: allow
    description: "Solo el grupo reporting usa los datasources prod_*."
    resources: ["datasource:prod_*"]
    actions: ["datasource:use", "datasource:list"]
    subjects:
      groups: ["reporting"]
      exclude_groups: ["contractors"]   # ni siquiera si están en reporting
    priority: 50
```

### 3.4 Cuenta de servicio (CI/CD) — acceso total, inamovible

`superusers.yaml`:

```yaml
version: "1.0"
defaults:
  effect: deny
policies:
  - name: service_account_ci
    effect: allow
    description: "Cuenta de servicio de CI/CD con acceso total."
    resources: ["*:*"]
    actions: ["*"]
    subjects:
      users: ["ci-service@acme.com"]
    priority: 90
    enforcing: true   # corta: ninguna política posterior puede degradarla
```

### 3.5 Restricción por atributo de entorno (horario laboral)

```yaml
  - name: analysts_business_hours_only
    effect: allow
    description: "Analysts ejecutan slugs solo en horario laboral."
    resources: ["slug:*"]
    actions: ["slug:execute"]
    subjects:
      groups: ["analysts"]
    conditions:
      environment:
        is_business_hours: true   # atributos disponibles: hour, dow,
                                  # is_business_hours, is_weekend, day_segment
    priority: 30
```

---

### 3.6 Catálogo y gestión para un grupo; ejecución abierta (FEAT-182)

Caso típico: todo usuario autenticado ejecuta slugs (los dashboards), pero solo
el grupo `qs-team` ve el catálogo, lee/edita definiciones (incluido `query_raw`)
y usa SQL libre. La ruta directa a drivers queda abierta solo para `http`.

```yaml
  - name: everyone_execute
    effect: allow
    resources: ["slug:*", "datasource:*", "driver:*"]
    actions: ["slug:execute", "datasource:use", "driver:use"]
    subjects:
      groups: ["*"]
    priority: 20

  - name: everyone_direct_http_driver
    effect: allow
    description: "Ruta /api/v2/queries/http/... abierta; pg/mysql/... siguen cerradas."
    resources: ["driver:http"]
    actions: ["driver:query"]
    subjects:
      groups: ["*"]
    priority: 20

  - name: qs_team_catalogue_and_management
    effect: allow
    resources: ["slug:*"]
    actions: ["slug:view", "slug:manage", "slug:list", "slug:describe", "slug:describe_raw"]
    subjects:
      groups: ["qs-team"]
    priority: 30

  - name: qs_team_free_sql
    effect: allow
    resources: ["raw_query:raw_query", "driver:*"]
    actions: ["raw_query:execute", "driver:query"]
    subjects:
      groups: ["qs-team"]
    priority: 30
```

Para que el catálogo *describe* (`slug:list` / `slug:describe`) quede realmente
restringido al grupo mientras `slug:execute` sigue abierto a todos, define
`QS_DESCRIBE_EXECUTE_FALLBACK=false`: sin ello, `slug:execute` sigue valiendo
como alternativa en list/detalle/columns.

### 3.7 Consultas de un programa y consultas compartidas

El [ejemplo de Pokémon](../docs/pokemon_query_scope.yaml) permite al grupo
`pokemon_users` listar, describir y ejecutar consultas del programa 123 en
`pokemon` o `public`. Para compartir una consulta exige el esquema `public`,
el ID 1 y el programa `default` o `public`. El modelo de otros esquemas
también puede asignar 1 por defecto. Las dos concesiones separadas evitan
aceptar combinaciones imprevistas de esos valores.

| Condición YAML bajo `conditions` | Valor comprobado por el servidor |
|---|---|
| `query_tenant` | Esquema propietario resuelto, incluso con la ruta por defecto |
| `query_program_id` | Entero de la definición |
| `query_program_slug` | Valor de la definición o nombre del esquema si la tabla carece de esa columna |

Cada condición admite un valor o una lista no vacía de alternativas del mismo
tipo. Los nombres distinguen mayúsculas y minúsculas. Todas las condiciones
de una regla deben cumplirse. La ausencia de un atributo impide que coincida
esa regla. Conserva la denegación explícita de prioridad 300 para cerrar el
paso a permisos generales de menor prioridad. Revisa las demás reglas
`enforcing` antes de activar el ejemplo.

1. Instala `navigator-auth` 1.1.4 o posterior, que expone
   `PolicyEvaluator.condition_keys` y valida las tres condiciones YAML.
   La extensión nativa debe exponer `rs_pep.CONTEXT_CONDITIONS_V1`.
2. Despliega QuerySource con `QS_PBAC_ENABLED=true` y `QS_PBAC_STRICT_BOOT=true`.
   Adapta el ejemplo al grupo y a los esquemas reales y cópialo a
   `QS_POLICY_PATH`. Reinicia los workers. Mantén los permisos necesarios
   de datasource, driver y dispositivo por separado.
3. Prueba el mismo slug en dos esquemas, una consulta compartida y una hija
   de otro programa. Una denegación de ejecución HTTP devuelve 404. Una hija
   denegada impide iniciar el conjunto.

Con alguna de estas condiciones activa, los campos superiores `tenant`,
`program_id` y `program_slug` del JSON o de la URL deben coincidir con la
definición seleccionada. La ruta sigue eligiendo el almacén. Por ejemplo,
`POST /api/v1/pokemon/queries/report` admite
`{"tenant":"pokemon","program_slug":"pokemon","program_id":123}` cuando
la definición corresponde a esos valores. Declarar otro tenant devuelve 404.
Revisa los clientes que ya envían esos nombres como parámetros de negocio.

El listado por tenant aplica `slug:list` antes de paginar. Solo devuelve la
definición completa con `slug:view`. El límite `QS_DESCRIBE_MAX_SCAN` acota
el conjunto examinado y `X-Truncated: true` indica que el recuento cubre
solo ese conjunto. Describe y OData mantienen además sus comprobaciones de
pertenencia a programas. La API administrativa conserva sus propios permisos
globales. El ejemplo bloquea la gestión y el SQL libre para este grupo.
Para limitar las filas devueltas por una consulta compartida configura
[user_filtering](../docs/USER_FILTERING.md).

**Power BI.** Una concesión de mayor prioridad puede decidir antes que la
restricción de red. Si una clave requiere ambos controles, incluye los
atributos de consulta y `environment.source_networks: [powerbi]` en la
misma concesión específica de la clave. Conserva la denegación para las
demás claves y los permisos del propietario para cada hija.

### navigator-auth 1.0.0

`QS_PBAC_ENABLED` y `QS_PBAC_STRICT_BOOT` valen `true` por defecto. Distribuye los
YAML de `policies/` o apunta `QS_POLICY_PATH` al directorio desplegado. Si falta
el directorio o falla la carga, `QuerySource.setup()` lanza `RuntimeError`.
La política `authenticated_allow_all` sigue vigente. Revisa los permisos de
las cuentas propietarias de las claves antes de habilitarlas en producción.

Sigue la [guía de actualización de navigator-auth](https://github.com/phenobarbital/navigator-auth/tree/main/docs/upgrade-1.0)
en todos los servicios que comparten la base de autenticación. Retira
`CYPHER_TYPE`, `PARTNER_KEY` y los secretos literales del archivo local
`settings/settings.py`. Configura `AUTH_SECRET_KEY` y un `AUTH_DEVICE_API_KEY`
independiente de exactamente 32 caracteres ASCII. Coordina la migración con
plataforma y vuelve a emitir las claves antiguas.

La aplicación de `app.py` añade `navigator_auth.backends.APIKeyAuth` a los
backends configurados. Al integrar QS en otra aplicación, habilita ese
backend y mantén las rutas de consultas fuera de las exclusiones de auth.
Envía la clave en la cabecera `X-API-KEY` en cada GET o POST a
`/api/v1/service/queries/{slug}` o, para un MultiQuery guardado con
`provider: multi`, a `/api/v3/queries/{slug}`. Ambas rutas usan el almacén
por defecto. La primera reserva el segmento literal `service`. Para un tenant llamado `service`,
usa `/api/v1/queries/service/{slug}` con sesión o bearer.

La clave no crea sesión. QS evalúa `slug:execute`, `datasource:use`,
`driver:use` y los filtros con la identidad verificada del propietario. Las
claves requieren PBAC operativo. Las credenciales en `?apikey=`, el Query
Executor, MultiQuery en línea, las rutas de otros tenants y el acceso directo a
drivers quedan fuera de este permiso. Un MultiQuery guardado solo se ejecuta
con clave si existe una concesión explícita (ver «MultiQuery guardado con clave
API»). Las sesiones y bearer conservan sus controles habituales.

### MultiQuery guardado con clave API

#### Informes desde Power BI

Para `GET` o `POST /api/v3/queries/sales_report`, instala `navigator-auth`
1.1.3 o posterior con `navigator_auth.rs_pep.SOURCE_NETWORKS_V1` activo.
Configura el proceso que ejecuta `AuthHandler` y reinicia sus workers.

```dotenv
ABAC_POWERBI_ENABLED=true
POWERBI_SERVICE_TAGS=PowerBI
QS_PBAC_ENABLED=true
```

Adapta [powerbi_multiquery.yaml](../docs/powerbi_multiquery.yaml) y copia
el archivo a `QS_POLICY_PATH` junto a `apikeys.yaml`. Sustituye el slug, el
`user_id` y el `device_id` por los del informe y la clave. La regla de prioridad
201 permite `slug:execute` al grupo `powerbi_users` desde la red de Power BI.
La de prioridad 200 deniega las demás claves para ese slug, incluso si hay
permisos generales de menor prioridad. La de prioridad 600 concede
`slug:multi_execute` al dispositivo registrado. El propietario necesita además
los permisos de cada hija, datasource y driver. Estas reglas se aplican
también al mismo slug por la ruta de servicio v1.

Si hay un proxy inverso, configura solo sus direcciones en
`ALLOWED_IP_TRUSTED_PROXIES` y comprueba la IP de salida del gateway.
Para exigir siempre la clave, evita habilitar `powerbi` o `authz_powerbi`
en `AUTHORIZATION_BACKENDS`, ya que permiten acceso por IP sin sesión.

#### Permisos y límites de las claves

1. **Acciones concedibles.** Las cuatro acciones se evalúan sobre el slug
   padre. Solo `slug:multi_execute` admite el comodín `slug:*` del apartado 5.

   | Acción | Se necesita cuando el pipeline guardado… |
   |---|---|
   | `slug:multi_execute` | siempre; permite ejecutar el pipeline y sus hijos autorizados. |
   | `slug:multi_source` | contiene entradas `files` o `sources`; permite usar esas fuentes. |
   | `slug:multi_export` | tiene un paso `Output` `ToS3` o `ToSharepoint`, o una transformación `GoogleMaps`. |
   | `slug:multi_write` | tiene un paso `Output` `Table`, `TableOutput`, `tableOutput`, `DWH`, `TableDelete` o `ExecuteSQL`, o un hijo con pre/post-hook. |

   El propietario también debe conservar los permisos ordinarios del pipeline:
   `slug:execute` sobre el padre y cada hijo, `slug:execute` sobre cada clave de
   archivo y `datasource:use` sobre `pg_admin` para `TableDelete`, `ExecuteSQL`
   y hooks.

2. **Acciones reservadas.** `slug:multi_raw` y `slug:multi_remote` se anuncian
   para completar la clasificación, pero no se pueden conceder en la fase 1.
   Se rechaza el pipeline antes de iniciar hijos si contiene SQL sin slug o una
   directiva `remote` verdadera: el SQL todavía no tiene resolución de conexión
   autorizada y ejecución de solo lectura garantizada, y la ejecución remota aún
   no tiene la aplicación verificada de las restricciones del propietario.

3. **Denegación predeterminada obligatoria.** Debe estar cargado
   `policies/apikeys.yaml`; su política `apikey_multiquery_default_deny` deniega
   las seis acciones a todas las claves. Sin ese archivo, un MultiQuery guardado
   con clave responde 403, aunque la cuenta propietaria sea superusuario. La
   concesión no sustituye la denegación predeterminada.

4. **Dispositivo reservado.** El UUID
   `00000000-0000-0000-0000-000000000000` se reserva para la comprobación de la
   denegación sintética. Si una política de claves nombra ese dispositivo,
   QuerySource deshabilita el MultiQuery con clave y responde 403.

5. **Cómo escribir una concesión.** Identifica cada clave mediante `user_id`
   y `device_id`, usa `enforcing: true` y una prioridad superior a la denegación
   predeterminada (500). Para limitar el acceso a uno o varios pipelines,
   enumera los slugs y las acciones exactas. Ejemplo de `policies/apikeys.yaml`:

   ```yaml
   # - name: powerbi_roadshows_key
   #   effect: allow
   #   resources: ["slug:Roadshows_projected_exec"]
   #   actions: ["slug:multi_execute"]
   #   subjects:
   #     auth_methods: ["apikey"]
   #     api_keys:
   #       - user_id: 1234
   #         device_id: "00000000-0000-4000-8000-000000000001"
   #   priority: 600
   #   enforcing: true
   ```

   **Todos los MultiQueries guardados para claves concretas.** Añade la regla
   siguiente a `policies` junto a `apikey_multiquery_default_deny`. Sustituye el
   par de ejemplo por el de la clave. Puedes enumerar varios pares completos.
   Esta variante restringe la ejecución al grupo y a la red de Power BI.

   ```yaml
   - name: powerbi_all_multiqueries
     effect: allow
     priority: 600
     enforcing: true
     resources: ["slug:*"]
     actions: ["slug:multi_execute"]
     subjects:
       auth_methods: [apikey]
       groups: [powerbi_users]
       api_keys:
         - user_id: 1234
           device_id: "00000000-0000-4000-8000-000000000001"
     conditions:
       environment:
         source_networks: [powerbi]
   ```

   La regla cubre los pipelines actuales y futuros autorizados al propietario,
   tanto en v3 como en la ruta de servicio v1. El comodín debe ser el único
   recurso, `slug:multi_execute` la única acción y `apikey` el único método.
   No se admiten patrones parciales como `slug:Roadshows_*`. Para excluir un
   pipeline, deniega `slug:multi_execute` en su slug exacto con una regla
   `enforcing` de mayor prioridad. Mantén las concesiones de fuentes,
   exportación y escritura en reglas separadas con slugs exactos.

   Además, igual que en una consulta guardada individual, cada llamada HTTP
   necesita `datasource:use` y `driver:use` sobre cada consulta hija, incluidas
   las hijas SQL en línea, antes de iniciar los hijos. Para resolver los nombres,
   `db` usa `driver:db`; un datasource registrado usa su propio driver; cualquier
   otro proveedor usa su propio nombre. En una solicitud con clave, una
   denegación de estos recursos responde 404 en la comprobación previa. Una
   denegación de filtro de filas durante la ejecución también responde 404 para
   la clave, mientras que la misma denegación conserva 403 para una sesión o un
   bearer; otros hijos y sus hooks concedidos pueden haber empezado ya.

   Una hija semántica se comprueba con el datasource que nombra su recurso (o
   `datasource:default` si no nombra ninguno) y el driver de ese datasource, no
   con `semantic`. Ejecutar SQL libre con el driver `pg_admin`, como hija raw o
   en las rutas de consulta individual, exige además `datasource:use` sobre
   `pg_admin` (hoy `asyncdb` no incluye un backend `pg_admin`, así que esa
   conexión falla antes de ejecutar SQL). En la ruta raw, un `driver` que nombra
   un datasource registrado exige `datasource:use` sobre él. Las rutas qsurl,
   OData, `test_slug`, de columnas y del executor comprueban el datasource y el
   driver igual que la consulta individual.

   Las variables `PG_<USER>_*` y `PG_<PROFILE>_*` ahora son efectivas. Un
   datasource con nombre conserva su host, puerto y base de datos de destino;
   el override solo puede cambiar las credenciales compatibles. El override de
   usuario tiene prioridad sobre `QS_MULTIQUERY_USER`, por lo que ese usuario
   debe ser de solo lectura. Los nombres de usuario y de perfil comparten
   espacio de nombres: si colisionan, y también cuando las variantes `a.b`,
   `a-b` y `a_b` se normalizan al mismo nombre, se seleccionan las mismas
   credenciales.

   Antes de actualizar, revise lo siguiente. Las definiciones con `provider: db` no reciben overrides. Los
   hijos ejecutados en un worker remoto conectan con las credenciales del
   worker. Una política que concede `driver:use` solo sobre `driver:db` deja de
   cubrir las consultas que usan otros drivers.

6. **Rotación.** Una clave rotada recibe un `device_id` nuevo y pierde las
   concesiones anteriores. Actualiza la política con el nuevo par
   `user_id`/`device_id` durante el periodo de gracia; después retira la
   concesión del dispositivo anterior.

7. **Respuestas de error.** Una solicitud con clave que no supera la validación
   del cuerpo responde 400. La evidencia de política ausente, insegura o
   inconclusa, un componente no compatible o una concesión que incumple
   las condiciones del apartado 5 responde 403. Una denegación ordinaria de la política,
   incluida la denegación predeterminada de una clave sin concesión, responde
   404. Estos estados corresponden, respectivamente, a la validación del cuerpo,
   a los rechazos inconclusos de `_authorize_key` y a sus denegaciones ordinarias;
   una denegación de `UserFilterDenied` mantiene 403 para sesiones/bearer y se
   transforma en 404 para una clave. Los rechazos de la comprobación previa
   ocurren antes de iniciar los hijos. Si un hijo es denegado durante su
   ejecución, las transformaciones y los destinos de esa ejecución no se
   ejecutan, pero otros hijos y sus hooks concedidos pueden haberse ejecutado
   ya; la respuesta no revierte sus efectos.

8. **Cuenta de baja confianza.** Emite las claves de informes a un usuario
   dedicado y de privilegios mínimos, nunca a una cuenta personal o de
   superusuario: una clave filtrada puede leer todos los slugs que su propietario
   pueda leer, aunque no tenga concesiones de MultiQuery.

9. **Versión requerida.** Esta integración requiere `navigator-auth` 1.1.0 o
   posterior, porque las concesiones usan los selectores `auth_methods` y
   `api_keys` con el par verificado de usuario y dispositivo.

Cada ejecución HTTP genera un log de invocación y un evento final
`querysource.query.usage` en el AuditLog compartido. Incluye operación,
slug, estado HTTP, resultado, duración en milisegundos y estado de caché
(`hit`, `miss`, `refresh`, `disabled`, `error` o `unknown`). Solo se registra
`hit` tras recuperar y decodificar el resultado. La cancelación se contabiliza
con 499. El evento omite SQL, parámetros, claves y mensajes de error.

Activa `ENABLE_AUDIT_LOG=true` y `AUDIT_OTEL_ENABLED=true` para enviar una
copia al colector OTLP, o usa `AUDIT_BACKEND=otel` para enviar solo por OTLP.
Configura `NAVAUTH_OTEL_EXPORTER_OTLP_ENDPOINT` y `NAVAUTH_OTEL_SERVICE_NAME=querysource`
en el entorno del proceso. Con un MeterProvider en la aplicación, OpenTelemetry
también publica el contador `querysource.query.calls` y el histograma
`querysource.query.duration` (segundos). Las etiquetas se limitan a operación,
resultado y caché. Consulta [docs/env.example](../docs/env.example).

**Seguimiento del Query Executor.** Exigir un datasource explícito autorizado
para el usuario y eliminar la conexión administrativa implícita. Mientras tanto
se puede configurar una cuenta restringida mediante
[`QS_EXECUTOR_USER` y `QS_EXECUTOR_PWD`](../docs/DATABASE_USERS.md).

---

## 4. Procedimiento de corte (de baseline a mínimo privilegio)

1. **Inventaria** grupos y los recursos que cada uno usa hoy.
2. Por cada recurso sensible, añade su `deny` (priority 40) + los `allow`
   específicos (priority 30/50) — la baseline sigue de red de seguridad.
3. Despliega, **reinicia**, y vigila los logs `PBAC denied` (info-level) y los
   patrones de uso reales durante un periodo de observación.
4. Cuando **todo grupo legítimo tenga su `allow` explícito**, elimina
   `baseline.yaml` y reinicia. A partir de aquí, lo no permitido = **deny** por
   default → mínimo privilegio efectivo.
5. (Opcional) revisa que `ABAC_DEFAULT_EFFECT` siga en `deny`.

## 5. Verificación

Validar sintaxis y resumen de políticas cargadas:

```bash
python3 -c "
import yaml, glob
for f in sorted(glob.glob('policies/*.yaml')):
    d = yaml.safe_load(open(f)) or {}
    for p in d.get('policies', []):
        print(f\"{p['priority']:>4} {'ENF' if p.get('enforcing') else '   '} \"
              f\"{p['effect']:<5} {p['name']:<35} {p['resources']}\")
" | sort -rn
```

Lee de mayor a menor priority: así ves el orden real de resolución.
