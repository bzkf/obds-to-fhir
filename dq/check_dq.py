import sys
from pathlib import Path

import pointblank as pb
from config import config
from loguru import logger
from tables import KEY_COLUMNS, build_tables, create_pathling_context, read_data
from validations import VALIDATIONS

# number of failing rows whose keys are logged per step. All failing rows (up to
# 500) can be downloaded as CSV from the report.
LOGGED_KEYS = 5


def is_error(step) -> bool:
    """Whether the step failed, other than steps only meant to warn."""
    return bool(step.eval_error or step.error)


def log_result(name: str, validation: pb.Validate):
    for step in validation.validation_info:
        if step.eval_error:
            status, level = "ERROR ", "ERROR"
        elif step.all_passed:
            status, level = "PASSED", "INFO"
        elif step.error:
            status, level = "FAILED", "ERROR"
        elif step.warning:
            status, level = "WARN  ", "WARNING"
        else:
            # some rows fail, but fewer than the step warns from
            status, level = "PASSED", "INFO"
        logger.log(
            level,
            f"{status} [{name}] {step.brief} (failed: {step.n_failed} of {step.n})",
        )
        if step.n_failed:
            extract = validation.get_data_extracts(i=step.i, frame=True)
            # the extract of rows_distinct(columns_subset) only has those columns
            columns = [c for c in KEY_COLUMNS[name] if c in extract.columns] or [
                c for c in extract.columns if c != "_row_num_"
            ]
            keys = extract[columns].drop_duplicates().head(LOGGED_KEYS)
            logger.log(level, f"  first failing rows: {keys.to_dict(orient='records')}")


def write_report(reports: dict[str, str]):
    report_dir = Path(config.reports_dir)
    report_dir.mkdir(parents=True, exist_ok=True)
    body = "\n".join(f"<section>{html}</section>" for html in reports.values())
    (report_dir / "index.html").write_text(
        "<!DOCTYPE html>\n<html><head><meta charset='utf-8'>"
        "<title>obds-to-fhir data quality</title></head>"
        f"<body>{body}</body></html>",
        encoding="utf-8",
    )
    logger.info(f"Report written to {report_dir / 'index.html'}")


def main() -> int:
    pc = create_pathling_context(config)
    if config.spark_install_packages_and_exit:
        logger.info("Exiting after having installed packages")
        return 0

    tables = build_tables(read_data(pc, config))

    success = True
    reports = {}
    for name, df in tables.items():
        logger.info(f"Validating table {name} with {df.count()} rows")
        validation = VALIDATIONS[name](
            # a single failing row is an error
            pb.Validate(
                data=df,
                tbl_name=name,
                label=f"obds-to-fhir data quality: {name}",
                thresholds=pb.Thresholds(error=1),
            )
        ).interrogate()
        log_result(name, validation)
        reports[name] = validation.get_tabular_report().as_raw_html()
        success &= not any(is_error(step) for step in validation.validation_info)

    write_report(reports)
    if not success:
        logger.error("At least one validation step failed")
        return 1 if config.fail_on_error else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
