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
| `REPORTS_DIR`                  | `./reports`            | where the reports and results are written        |
| `HISTORY_DIR`                  |                        | additional directory with results of older runs  |
| `FAIL_ON_ERROR`                | `false`                | exit with 1 if any validation step fails         |

## Comparing runs

Each run saves its results as one JSON file per table to `REPORTS_DIR/results`. The files
contain the number of passed and failed rows per step, but no rows or patient data.
All results found there and in `HISTORY_DIR` are compared in
`REPORTS_DIR/history/<table>.html`. A step is matched with earlier runs by its
definition, so changing a check starts a new history for it.

With Docker, mount a folder that is writable by the user 65532:

```sh
docker run --rm \
  -v ./bundles:/bundles:ro -e BUNDLES_DIR=/bundles \
  -v ./dq-reports:/app/reports \
  <image>
```

With Argo Workflows, load the earlier results from an S3 artifact, and save only
those of the current run:

```yaml
- name: dq-checks
  inputs:
    artifacts:
      - name: history
        path: /tmp/history
        optional: true # there are no results before the first run
        s3:
          key: dq/results
  container:
    image: <image>
    env:
      - name: HISTORY_DIR
        value: /tmp/history
  outputs:
    artifacts:
      - name: results
        path: /app/reports/results
        archive:
          none: {} # so that the JSON files can be read by the next run
        s3:
          key: dq/results/{{workflow.name}}/
        artifactGC:
          strategy: Never # keep the history when the workflow is deleted
      - name: report
        path: /app/reports
        archive:
          none: {}
        s3:
          key: dq/reports/{{workflow.name}}/ # GC needs the "/" at the end
        artifactGC:
          strategy: OnWorkflowDeletion
```

This uses the default artifact repository. The report contains the failing rows, so
restrict access to it like to the data itself. Every run downloads all earlier
results: use a lifecycle rule on `dq/results` to delete old ones. The report is
deleted together with its workflow, which requires a service account with the
[permissions for artifact GC](https://argo-workflows.readthedocs.io/en/latest/walk-through/artifacts/#artifact-garbage-collection).
