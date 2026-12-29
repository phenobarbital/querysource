# OData spike for Power BI (FEAT-188, Module 0)

## Run

Use the repository Python environment or an isolated deployment environment with
`aiohttp` and `lxml` installed. Deploy only the standalone script on a test
host. Use synthetic data only. The spike accepts any non-empty bearer so it can
observe the Power BI sign-in flow, and its claims are unverified.

Configure the deployment environment with these settings:

| Variable | Value |
|---|---|
| `ODATA_SPIKE_KEY` | Disposable test key supplied by the deployment secret store |
| `ODATA_SPIKE_BASE_URL` | Public HTTPS service root, including `/odata`, such as `https://spike.example.test/odata` |
| `ODATA_SPIKE_AUTHORIZATION_URI` | `https://login.microsoftonline.com/<owning-tenant-id>/oauth2/authorize` |
| `PORT` | Backend listener port, defaults to `8080` |

Start from the repository root with `python scripts/odata_spike/server.py`.
Terminate TLS at the deployment proxy and forward `/odata` and its subpaths to
the backend without changing the path. Use the same HTTPS service root for
Desktop, Service and gateway credentials. Configure the proxy to omit
Authorization headers and request query strings from its logs. The app logs
decoded OData query options itself.

## Entra registration

1. Register an app for accounts in the owning organizational directory only.
2. In **Expose an API**, set the Application ID URI to the verified HTTPS
   origin of the service root, such as `https://spike.example.test`.
3. Add and enable the delegated scope `user_impersonation`. Under
   **Authorized client applications**, select that scope for both clients:

   | Client | Application ID |
   |---|---|
   | Power Query Desktop and gateway | `a672d62c-fc7b-4e81-a576-e60dc46e951d` |
   | Power BI Service refresh | `b52893c8-bc2e-47fc-918b-77022b299bbc` |

4. Confirm the injected authorization URI names that tenant. Use a test account
   in that tenant for the Organizational account trial.

## Trials

Record the Desktop version, trial date and each outcome in
[spike-results.md](../../sdd/state/FEAT-188/spike-results.md). Record whether
each credential mode was offered, whether refresh completed, and any redacted
error. Keep Desktop import, on-demand refresh and scheduled refresh evidence
separate. Use the evidence cell for related results that share a table row.

1. **Basic key.** In Power BI Desktop, choose **Get data → OData Feed** and use
   the HTTPS service root. Choose **Basic**. Enter a test username and use
   the disposable key as the password. Import **Events** and check for IDs
   1 through 12. Publish the semantic model, configure a gateway connection
   to the same OData root with Basic credentials, and run both **Refresh now**
   and scheduled refresh. Then try the same connection in the Service without
   a gateway. Record whether Basic is offered and the outcome of each refresh.
2. **Organizational account.** Start a fresh Desktop connection or clear the
   saved Basic permission for the root. Select **Organizational account** and
   sign in with the test account. Import **Events**, publish the model, and
   configure Service credentials for the same tenant. Run on-demand and
   scheduled refresh and record whether a gateway was used. Record the
   authorization URI and redacted `aud`, `tid`, `scp` and `appid` observations.
   Keep any exploratory second-tenant result separate.
3. **Incremental folding.** In Power Query, create the Date/Time parameters
   `RangeStart` and `RangeEnd`. In separate runs against the original Events
   table, use these filters on the corresponding columns:

   ```powerquery
   Table.SelectRows(Events, each
       [created_at_date] >= Date.From(RangeStart) and [created_at_date] < Date.From(RangeEnd))
   ```

   ```powerquery
   Table.SelectRows(Events, each
       [created_at] >= DateTime.AddZone(RangeStart, 0) and [created_at] < DateTime.AddZone(RangeEnd, 0))
   ```

   Preview with adjacent UTC midnight windows such as January 1–3 and January
   3–5, 2026. Apply the query and enable **Incremental refresh** for the Events
   table. For a published refresh, choose a policy whose archive window includes
   the synthetic dates. Capture the decoded `$filter` text for each trial
   window from the app logs. Check for both bounds, verify that each window
   returns six events, and verify that the January 3 midnight event appears
   only in the second window. Record a full download followed by local
   filtering as a folding failure. Save the exact observed filters and
   decisions for Modules 2 and 7 before those modules start.

## Teardown

Remove the deployment and its HTTPS route, delete the disposable key from the
deployment secret store, and remove trial connections and app registrations
created for this spike. Keep the redacted results record.
