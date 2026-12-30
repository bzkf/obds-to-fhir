"""Creates the Spark session, which downloads the required packages if needed.

Kept separate from the checks: the Dockerfile only downloads the packages again if this
file, config.py or requirements.txt change.
"""

from config import Config, config
from pathling import PathlingContext
from pathling._version import __hadoop_version__


def create_pathling_context(config: Config) -> PathlingContext:
    s3 = "spark.hadoop.fs.s3a"
    return PathlingContext.create(
        spark_conf={
            "spark.master": config.spark_master,
            "spark.app.name": "obds-to-fhir-dq-checks",
            "spark.driver.memory": config.spark_driver_memory,
            "spark.sql.shuffle.partitions": config.spark_sql_shuffle_partitions,
            "spark.sql.session.timeZone": config.spark_session_timezone,
            "spark.sql.warehouse.dir": config.spark_warehouse_dir,
            "spark.serializer": "org.apache.spark.serializer.KryoSerializer",
            # merged with the Pathling and Delta Lake packages managed by Pathling
            "spark.jars.packages": f"org.apache.hadoop:hadoop-aws:{__hadoop_version__}",
            f"{s3}.endpoint": config.s3_endpoint,
            f"{s3}.connection.ssl.enabled": config.s3_connection_ssl_enabled,
            f"{s3}.path.style.access": "true",
            f"{s3}.committer.name": "magic",
            f"{s3}.committer.magic.enabled": "true",
            f"{s3}.access.key": config.aws_access_key_id,
            f"{s3}.secret.key": config.aws_secret_access_key,
        },
        enable_extensions=True,
        enable_delta=True,
        enable_terminology=False,
    )


if __name__ == "__main__":
    create_pathling_context(config)
