---
id: F093
query_id: "Q081"
type: web_research
intent: "Credential kinds of the native OData Feed connector (Desktop vs Power BI Service) and which work for a cloud source without a gateway; does Basic need a gateway for semantic-model scheduled refresh"
executed_at: 2026-12-27T23:40:00Z
duration_ms: null
parent_id: null
depth: 0
merged_from: [FY-001]
---

# F093 — OData Feed credential kinds and which need a gateway in Power BI Service

## Summary

DOCUMENTED: the OData Feed connector page lists five authentication kinds — Anonymous, "Windows (requires Gateway)", "Basic (requires Gateway)", Web API, Organizational Account — for Excel, Power BI semantic models and Power Query Online, without saying which product the "(requires Gateway)" annotation is scoped to. DOCUMENTED: online hosts present "a different selection of authentication methods" than Desktop, and semantic models over cloud sources "don't require a data gateway if Power BI can establish a direct network connection", with credentials managed under Data source credentials. DOCUMENTED and contradicting the annotation: the Fabric Data Factory OData connector page lists Dataflow Gen2 with gateway "None / On-premises / Virtual network" and authentication "Anonymous, Basic, Organizational account" (pipelines and Copy job: Anonymous, Basic), i.e. Basic without a gateway is supported there. OBSERVED (community threads and a vendor guide): for an internet-reachable OData feed, the Service's Data source credentials dialog offers Anonymous, Basic, Windows and OAuth2 (no Web API) and scheduled refresh with Basic works with no gateway. UNVERIFIED: no primary source states explicitly that Basic works for a semantic model's scheduled refresh without a gateway, nor that the "(requires Gateway)" note is limited to Power Query Online/dataflows; the question "only in PQO?" therefore stays open and must be settled by the spike. Net for the design: Anonymous, Basic (observed) and Organizational account are the gateway-less candidates in the Service; Windows needs a gateway; Web API is Desktop/Excel only (see FY-002).

## Citations

- url: https://learn.microsoft.com/en-us/power-query/connectors/odata-feed
  title: "Power Query OData Feed connector"
  kind: primary
  excerpt: |
    Products: Excel, Power BI (semantic models), Power Query Online.
    Authentication kinds: Anonymous; Windows (requires Gateway); Basic (requires Gateway); Web API; Organizational Account.
    "In cases where you're passing in a URL to the OData connector that's not just the service root ... when you set up refresh in the service you should select Skip Test Connection."

- url: https://learn.microsoft.com/en-us/power-query/connectorauthentication
  title: "Authentication in desktop apps (Power Query)"
  kind: primary
  excerpt: |
    "As you can see, a different selection of authentication methods is presented from an online app. Also in the online app, some connectors might ask you to enter the name of an on-premises data gateway to be able to connect to your data."

- url: https://learn.microsoft.com/en-us/power-bi/connect-data/refresh-data
  title: "Data refresh in Power BI"
  kind: primary
  excerpt: |
    "Semantic models that use cloud data sources, such as Azure SQL DB, don't require a data gateway if Power BI can establish a direct network connection to the source. Accordingly, you can manage the configuration of these data sources by using the Data source credentials section in the semantic model settings."
    "Each user can only have one set of credentials per data source, across all of the semantic models they own".

- url: https://learn.microsoft.com/en-us/fabric/data-factory/connector-odata-overview
  title: "OData connector overview (Fabric Data Factory)"
  kind: primary
  excerpt: |
    Dataflow Gen2 (source): Gateway = None, On-premises, Virtual network; Authentication = Anonymous, Basic, Organizational account.
    Pipeline copy/lookup and Copy job: Gateway = None, On-premises, Virtual network; Authentication = Anonymous, Basic.

- url: https://learn.microsoft.com/en-us/power-query/connection-authentication-pqo
  title: "Connections and authentication in Power Query Online"
  kind: primary
  excerpt: |
    Cloud connection: "Any connection for data source that's cloud-based and doesn't use a gateway." On-premises: "Any connection that requires a gateway."
    Data Gateway is "An optional field that lets you bind a gateway to your connection."

- url: https://community.fabric.microsoft.com/t5/Power-Query/Scheduled-refresh-OData-source-invalid-credentials-with/td-p/857222
  title: "Scheduled refresh OData source - invalid credentials (Fabric community)"
  kind: community
  excerpt: |
    "Because the data in the data source comes from an OData feed online, you do not need to install a gateway, but you will need to go into the dataset's settings and sign in to the OData data source."
    (as quoted in the web-search result summary; the forum page itself returned HTTP 403 to automated fetch, so re-read it in a browser before relying on the wording)

- url: https://community.fabric.microsoft.com/t5/Desktop/Credentials-ODATA-feed-in-Power-Bi-Online/td-p/2381096
  title: "Credentials ODATA feed in Power BI Online (Fabric community)"
  kind: community
  excerpt: |
    Paraphrase of the search summary: the authentication methods offered in the Service were Anonymous, Basic, Windows and OAuth 2.0, the Web API option was missing; using Basic with the login name and the application key fixed the refresh and the data refreshed on schedule.
    (as quoted in the web-search result summary; the forum page itself returned HTTP 403 to automated fetch, so re-read it in a browser before relying on the wording)

- url: https://metricasoftware.com/docs/sap/schedule-refresh-in-power-bi-service/
  title: "Metrica docs: Schedule refresh in Power BI service"
  kind: blog
  excerpt: |
    "Choose Basic, set your connector user name as the user, and paste the access token as the password." ... "Open Settings → Data source credentials." (vendor guide for a cloud OData feed; it does not mention a gateway at all).

## Notes

- Contradiction: the connector page says "Basic (requires Gateway)"; the Fabric connector page (same Power Query Online engine for Dataflow Gen2) lists Basic with Gateway = None; community reports show Basic refreshing in the Service without a gateway. A counter-report exists (https://community.fabric.microsoft.com/t5/Desktop/OData-Feed-using-basic-authentication-quot-We-couldn-t/td-p/4685974, "We couldn't authenticate with the credentials provided") where forum advice was to add a gateway; cause not established.
- The connector authentication-kind list is not split by product anywhere in the primary docs; the Service dialog names differ (Organizational account is shown as OAuth2).
- Spike must verify, on the final public HTTPS domain: (1) publish a PBIX using OData.Feed + Basic, set Basic in Data source credentials with no gateway, run on-demand and scheduled refresh; (2) record which authentication methods the Service dropdown offers for the OData source; (3) repeat in a Dataflow Gen1 (Power Query Online) to see whether a gateway is demanded there; (4) check "Skip test connection" behaviour when the URL is not the service root.
