---
kind: inline
jira_key: null
fetched_at: 2026-12-27T23:26:49Z
summary_oneline: "Endpoint OData v4 en QuerySource para Power BI con auth Entra ID + API key y gateway para clientes externos"
attached_file: artifacts/querysource-odata-powerbi-brief.md
---

## Inline request (verbatim)

querysource-powerbi -- Actualmente usuarios que requieren PowerBI acceden a query-slugs usando PowerQuery pero con las limitaciones de la imposibilidad de iniciar sesión Oauth2, Device Flow o BasicAuth reduciendo todo a api keys, la idea de este proposal es construir un Endpoint Odata v4 de PowerBI para exponer consultas con soporte Entra ID (usando para ello navigator-auth como base, con repositorio en ../navigator-auth y su integración actual a Azure), aunque el brief explica parte del funcionamiento @artifacts/querysource-odata-powerbi-brief.md necesitamos plantear la posibilidad de si podemos además definir un Gateway para accesos de clientes externos fuera de Microsoft Entra ID, sin dejar de soportar Entra ID y API Keys, la investigación debe ser exhaustiva para permitir el desarrollo end-to-end de un Endpoint Odata v4 para Querysource.

## Attached brief (verbatim): artifacts/querysource-odata-powerbi-brief.md

# QuerySource → Power BI vía endpoint OData v4

Brief de trabajo para (1) explorar el codebase de QuerySource y (2) ejecutar un research contra la documentación de Microsoft y la especificación OData.
Fecha: 2026-12-28. Estado: decisión tomada, nada implementado.

## 1. Objetivo

Que los clientes consuman los queries guardados de QuerySource (slugs) desde Power BI usando el **conector OData nativo**, sin instalar nada y sin gateway.

Problema que resuelve: hoy acceden con `Web.Contents` contra `/api/v2/services/queries/<slug>` y les cuesta gestionar la autenticación.

## 2. Decisiones tomadas

| Decisión | Motivo |
|---|---|
| Exponer un endpoint OData v4 en QuerySource | Power BI lo consume con su conector nativo; permite query folding |
| No hacer conector propio (`.mez`) | Exige gateway para refrescar en Power BI Service, incluso con la API en la nube |
| No buscar certificación de Microsoft | Proceso largo, requiere contacto de Microsoft y base de usuarios previa |
| Auth dual en el mismo endpoint: Entra ID ("Organizational account") y API key ("Web API") | Solo algunos clientes están en Microsoft 365 |
| Reutilizar navigator-auth para Entra ID | Ya existe configuración de Azure Entra ID |

Fuera de alcance: escritura (OData es solo lectura aquí), DirectQuery, conector certificado.

## 3. Arquitectura propuesta

OData como **tercer front-end** que compila al IR JSON existente (mismo principio que qsurl: la URL es la piel, el IR es el cuerpo).

| OData | IR de QuerySource |
|---|---|
| Entity set | slug |
| `$select` | `fields` |
| `$filter` (`eq ne gt ge lt le and or not`, `contains`, `startswith`, `endswith`, `in`) | árbol `filter` (`and`/`or`/`not` + hojas `{column, expression, value}`) |
| `$orderby` | `sort` |
| `$top` / `$skip` | `limit` / `offset` |
| `$count` | conteo (a decidir) |

El pushdown parcial ya previsto aplica igual: lo que el driver soporta va al backend, el residuo se aplica en dataframe.

Piezas nuevas:

1. **Service document** (`GET /odata/`): lista de entity sets visibles para la credencial.
2. **`$metadata`** (CSDL XML): esquema tipado de cada slug. Es el trabajo real.
3. **Parser de `$filter`/`$select`/`$orderby`** → IR.
4. **Serializador JSON OData** (`@odata.context`, `value`, `@odata.nextLink`).
5. **Middleware de auth** (sección 4).

## 4. Autenticación y autorización

### 4.1 Tipos de credencial del conector OData Feed

Según la documentación del conector: Anonymous, Windows (requiere gateway), Basic (requiere gateway), Web API, Organizational Account. Las dos útiles son **Web API** y **Organizational Account**.

### 4.2 Opción A: API key ("Web API")

- Una key por cliente o workspace; hasheada, solo lectura, revocable, con rotación.
- En conectores custom el motor envía la key en `Authorization` como contraseña de un Basic sin usuario. **Sin verificar** que `OData.Feed` nativo haga lo mismo: loguear headers en la primera prueba.
- El servidor debe aceptar la key como contraseña Basic con cualquier usuario o vacío.

### 4.3 Opción B: Entra ID ("Organizational account")

QuerySource actúa como **API protegida (resource)**, no como app que inicia sesión. Requisitos:

1. Responder 401 a peticiones sin credenciales con
   `WWW-Authenticate: Bearer authorization_uri=https://login.microsoftonline.com/<tenant>/oauth2/authorize`
2. **Application ID URI = URL base del servicio** (p. ej. `https://api.midominio.com`). Requiere dominio propio verificado en el tenant.
3. Scope `user_impersonation` definido en la app registration.
4. Preautorizar los client IDs de Power Query:
   - `a672d62c-fc7b-4e81-a576-e60dc46e951d` (Power Query for Excel, escritorio)
   - `b52893c8-bc2e-47fc-918b-77022b299bbc` (Power BI Data Refresh, servicio)
5. Validar el JWT entrante: firma (JWKS), `aud` = dominio, `iss`/`tid`, y mapear usuario o tenant → cliente.

Restricciones conocidas:

- Si el flujo necesita un 302 o el Application ID URI no coincide con la URL, Microsoft remite a un conector propio.
- Según un hilo de la comunidad, Power Query ignora `client_id` y `scope` del header.
- La guía de troubleshooting describe un intercambio en dos pasos (`Bearer realm=...` primero, `authorization_uri` después). Verificar cuál aplica hoy.

Clientes en otros tenants (**sin verificar**, dos caminos):

- **Invitados B2B** en el tenant propio: sin código, control de alta y baja. Probar primero.
- **App multi-tenant** con consentimiento de admin por cliente y mapeo `tid` → cliente.

### 4.4 Autorización (común a A y B)

- La credencial resuelve a un cliente; service document y `$metadata` listan solo sus slugs.
- En slugs compartidos, el filtro de cliente se inyecta en servidor. Nunca confiar en el `$filter` entrante.
- Power BI Service guarda una credencial por modelo semántico: QuerySource identifica al cliente, no al usuario final. La seguridad por usuario se hace con RLS de Power BI.

## 5. Tareas en el codebase de QuerySource

1. Localizar el handler de `/api/v2/services/queries/{slug}` y cómo resuelve slug → consulta guardada → `{fields}`/`{filter}`.
2. Ver cómo se negocia el formato de salida y dónde encaja un serializador OData.
3. **Esquema por slug**: ¿existe metadata de columnas y tipos? Si no, decidir entre declararla en el slug o inferirla (consulta con límite 0, caché).
4. Confirmar si el ejecutor acepta ya el filtro en árbol (`and`/`or`/`not`) o solo lista plana.
5. Revisar `filters.py`, `flt.py` y `transforms.py` para el residuo post-filtro.
6. Identificar el modelo de cliente/tenant/programa existente para el mapeo credencial → slugs permitidos.
7. En navigator-auth: ¿el backend de Azure valida tokens `Bearer` entrantes o solo hace login interactivo? ¿Hay backend de API key?
8. Límite de coste: rechazar full scans provocados por filtros que no se pueden empujar.

## 6. Preguntas de research (documentación Microsoft y spec OData)

### OData y Power Query

1. ¿Qué subconjunto mínimo de OData v4 necesita `OData.Feed` para funcionar (service document, `$metadata`, formato JSON, headers `OData-Version`)?
2. ¿Qué operadores y funciones de `$filter` genera Power Query al hacer folding? ¿Qué pasa si el servidor rechaza uno (¿fallback local o error?)?
3. ¿Cómo declara el servidor sus capacidades (anotaciones `Capabilities` en CSDL) y las respeta Power Query?
4. Paginación: comportamiento de `@odata.nextLink` y tamaño de página recomendado.
5. ¿Exige el CSDL una `Key` por entity type? ¿Qué hacer con slugs sin clave natural?
6. Mapeo de tipos pandas/Postgres → `Edm.*` (fechas con zona, decimales, JSON, arrays).
7. ¿Conviene modelar slugs con parámetros obligatorios como function imports en vez de entity sets?
8. Opciones de `OData.Feed` relevantes (`Implementation="2.0"`, `ODataVersion`, `ApiKeyName`, `Headers`) y cuáles obligan al usuario a escribir M.
9. Refresh incremental sobre OData: requisitos de folding en columnas de fecha.

### Autenticación

10. ¿Cómo viaja exactamente la key en modo "Web API" con `OData.Feed`?
11. ¿Basic requiere gateway en modelos semánticos de Power BI Service, o solo en Power Query Online?
12. ¿Funciona "Organizational account" con `authorization_uri` en `/organizations` o `/common` para una app multi-tenant?
13. ¿Puede un invitado B2B configurar la credencial en Power BI Service de su propio tenant apuntando al tenant del proveedor?
14. Endpoint v1 (`/oauth2/authorize`) frente a v2 (`/oauth2/v2.0/authorize`) en el header: ¿cuál espera Power Query hoy?
15. Caducidad y refresh del token en refrescos programados.

## 7. Spike (1 día)

1. Endpoint OData mínimo en el dominio definitivo: service document, `$metadata` y una entidad fija.
2. Challenge 401 + validación de JWT con navigator-auth.
3. Power BI Desktop con cuenta del tenant propio; luego con invitado B2B.
4. Publicar y programar refresh en Power BI Service (usa otro client ID; aquí suelen aparecer los fallos).
5. Repetir con API key en modo "Web API" y capturar headers.

Criterio de éxito: refresh programado sin gateway con ambas credenciales, y folding de `$select` + `$filter` visible en los logs del servidor.

## 8. Fuentes

- Conector OData Feed: https://learn.microsoft.com/en-us/power-query/connectors/odata-feed
- Autenticación con Entra ID en conectores Web y OData: https://learn.microsoft.com/en-us/power-query/connectorauthentication
- Configurar Entra para Power Query (client IDs, scopes): https://learn.microsoft.com/en-nz/power-query/configure-microsoft-entra-for-connector
- Handling authentication (tipos Key, Aad, OAuth): https://learn.microsoft.com/en-us/power-query/handling-authentication
- Troubleshooting OData en Power BI Desktop: https://learn.microsoft.com/zh-tw/power-bi/connect-data/desktop-troubleshoot-odata
- Ejemplo de Microsoft (SAP OData + API Management + Power Query): https://learn.microsoft.com/en-gb/Azure/sap/workloads/expose-sap-odata-to-power-query
- Ejemplo de la comunidad (.NET + OAuth + OData + Power Query): https://dev.to/mdesenfants/custom-net-6-odata-service-with-oauth-for-power-query-1f3k
- Hilo sobre límites de "Organizational account": https://community.fabric.microsoft.com/t5/Power-Query/How-to-Power-Query-with-Excel-and-Organizational-account/m-p/4993066
- Conectores custom y gateway: https://learn.microsoft.com/en-us/power-bi/connect-data/service-gateway-custom-connectors

