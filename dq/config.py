from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import typed_settings as ts

HERE = Path(__file__).resolve().parent

SNAPSHOTS_DIR = (
    HERE.parent
    / "mappings/src/test/java/snapshots/io/github/bzkf"
    / "obdstofhir/mapper/mii/ObdsToFhirBundleMapperTest"
)


@ts.settings
class Config:
    spark_master: str = "local[*]"
    spark_driver_memory: str = "8g"
    # Spark's default of 200 makes every shuffle slow for small data sets
    spark_sql_shuffle_partitions: str = "200"
    # dates without a time zone (e.g. birthDate) are interpreted in this zone when
    # compared to dateTimes with an offset. Must match the zone of the source data.
    spark_session_timezone: str = "Europe/Berlin"
    spark_install_packages_and_exit: bool = False
    spark_warehouse_dir: str = (HERE / "warehouse").as_posix()
    aws_access_key_id: str = "admin"
    aws_secret_access_key: str = ts.secret(default="miniopass")
    s3_endpoint: str = "localhost:9000"
    s3_connection_ssl_enabled: str = "false"
    bundles_dir: str = SNAPSHOTS_DIR.as_posix()
    delta_dir: str = "s3a://fhir/warehouse"
    read_from_delta: bool = False
    reports_dir: str = (HERE / "reports").as_posix()
    # exit with a non-zero code if any validation step fails
    fail_on_error: bool = False


config = ts.load(Config, appname="obds-to-fhir-dq-checks", env_prefix="")

# plausible range for any clinical date, as midnight in the Spark session time
# zone: naive datetimes would be converted using the time zone of the Python
# process instead, which differs e.g. in a container running in UTC.
_tz = ZoneInfo(config.spark_session_timezone)
MIN_DATE = datetime(1900, 1, 1, tzinfo=_tz)
MAX_DATE = datetime.combine(datetime.now(_tz).date() + timedelta(days=1), time(), _tz)
