# Data quality checks

Validates the FHIR resources created by obds-to-fhir with
[pointblank](https://github.com/posit-dev/pointblank).

- [tables.py](tables.py) flattens the resources into tables using
  [Pathling](https://pathling.csiro.au/)'s SQL on FHIR views: one per resource type,
  plus a patient summary, the measurements of a tumor per date side by side
  (`findings`), Condition-Procedure and Condition-MedicationStatement joins, and all
  references with whether their target exists.
- [validations.py](validations.py) defines one validation per table. Steps created
  with `thresholds=WARN_ONLY` only warn and don't fail the run.
- [check_dq.py](check_dq.py) runs them, logs the results including the keys of
  the first failing rows, and writes an HTML report to `reports/index.html`. The
  report contains all failing rows (up to 500 per step) as CSV downloads.

Profile URLs and codes come from
[fhir-ig-constants](https://pypi.org/project/fhir-ig-constants/), generated from
the MII Onkologie IG.

## Running locally

Requires Java 17 or 21 for Spark 4.0, e.g. `sdk use java 21.0.12-tem`.

```sh
uv venv -p 3.13 .venv
uv pip install -r requirements-dev.txt
SPARK_SQL_SHUFFLE_PARTITIONS=4 .venv/bin/python check_dq.py
```

By default, the snapshot bundles of the mapper tests are checked. Settings are read
from environment variables, see [config.py](config.py), e.g.:

| Variable                       | Default                | Description                                      |
| ------------------------------ | ---------------------- | ------------------------------------------------ |
| `BUNDLES_DIR`                  | the snapshot bundles   | directory of FHIR bundles to check               |
| `READ_FROM_DELTA`              | `false`                | read Delta tables from `DELTA_DIR` instead       |
| `DELTA_DIR`                    | `s3a://fhir/warehouse` | Delta Lake warehouse                             |
| `SPARK_SESSION_TIMEZONE`       | `Europe/Berlin`        | time zone of dates without one                   |
| `SPARK_SQL_SHUFFLE_PARTITIONS` | `200`                  | use a small value (e.g. `4`) for small data sets |
| `REPORTS_DIR`                  | `./reports`            | where the HTML report is written                 |
| `FAIL_ON_ERROR`                | `false`                | exit with 1 if any validation step fails         |
