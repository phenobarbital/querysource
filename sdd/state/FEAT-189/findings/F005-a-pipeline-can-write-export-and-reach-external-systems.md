---
id: F005
query_id: Q005
type: read
intent: "What can a stored pipeline do beyond reading?"
executed_at: 2026-12-28T16:57:15Z
duration_ms: 0
parent_id: null
depth: 0
---

# F005 — a pipeline can write export and reach external systems

## Summary

WRITE_DESTINATIONS holds only TableDelete and ExecuteSQL. The destination registry also has Table (append, upsert, truncate, drop), DWH, S3 and SharePoint, all dispatched by name without an extra grant. Sources include S3, SharePoint, OneDrive, Airtable, SmartSheet and direct tables, usually with service credentials.

## Citations

- path: `querysource/queries/multi/__init__.py`
  lines: 1062-1064
  symbol: `MultiQS.query`
  excerpt: |
                            destination_cls = get_destination(step_name)
                            obj = destination_cls(data=result, **component)
                            result = await obj.run()

- path: `querysource/queries/multi/destinations/table.py`
  lines: 60-72
  symbol: `TableDestination`
  excerpt: |
    class TableDestination(AbstractDestination):
        """
        Write a DataFrame to a database table.

        Uses the existing engine classes from ``TableOutput`` to avoid
        duplicating database write logic.  The ``method`` parameter controls
        the write behaviour:

- path: `querysource/queries/multi/destinations/dwh.py`
  lines: 53-56
  symbol: `DWHDestination`
  excerpt: |
    class DWHDestination(AbstractDestination):
        """
        Write a DataFrame to a data warehouse backend.

- path: `querysource/queries/multi/destinations/s3.py`
  lines: 73-75
  symbol: `ToS3`
  excerpt: |
    class ToS3(AbstractDestination):
        """
        Upload a DataFrame to an AWS S3 bucket.

- path: `querysource/queries/multi/destinations/sharepoint.py`
  lines: 30-32
  symbol: `ToSharepoint`
  excerpt: |
    class ToSharepoint(AbstractDestination):
        """
        Upload a DataFrame as an Excel or CSV file to a SharePoint document library.

- path: `querysource/queries/multi/sources/__init__.py`
  lines: 35-45
  symbol: `SOURCE_REGISTRY`
  excerpt: |
    SOURCE_REGISTRY: dict = {
        "AirtableSource": AirtableSource,
        "OneDriveSource": OneDriveSource,
        "SharepointSource": SharepointSource,
        "SmartSheetSource": SmartSheetSource,
        "S3Source": S3Source,
        "TableSource": TableSource,
        "ParquetFileSource": ParquetFileSource,
