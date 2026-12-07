"""
Services Package.

Contains domain business logic separated cleanly from HTTP controllers and
SQLAlchemy persistence repositories:
    - `bootstrap/`: Idempotent seed loading.
    - `ingestion/`: Ordered telemetry validation and concurrency-safe ingestion.
    - `analytics/`: Time-series queries, gap detection, local-timezone rollups,
      and irrigation event segmentation.
"""
