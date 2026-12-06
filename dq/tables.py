"""Flattens the FHIR resources into the tables the data quality checks run on.

Every resource table has one row per (distinct) resource. Resources and
references are joined via Pathling's getResourceKey()/getReferenceKey(), which
are of the form "<ResourceType>/<id>".
"""

from dataclasses import dataclass, fields

from config import Config
from de.medizininformatikinitiative.kerndatensatz.onkologie.onkologie import Onkologie
from pathling import DataSource, PathlingContext
from pathling._version import __hadoop_version__
from pyspark.sql import Column, DataFrame
from pyspark.sql import functions as F

PROFILES = Onkologie.Profiles.Versionless
CODE_SYSTEMS = Onkologie.CodeSystems

# not part of the MII IGs and therefore not in fhir-ig-constants
ICD_10_GM = "http://fhir.de/CodeSystem/bfarm/icd-10-gm"
OPS = "http://fhir.de/CodeSystem/bfarm/ops"
CONDITION_ASSERTED_DATE = (
    "http://hl7.org/fhir/StructureDefinition/condition-assertedDate"
)

RESOURCE_TYPES = [
    "Patient",
    "Condition",
    "Observation",
    "Procedure",
    "MedicationStatement",
]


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


def read_data(pc: PathlingContext, config: Config) -> DataSource:
    if config.read_from_delta:
        return pc.read.delta(config.delta_dir)
    return pc.read.bundles(config.bundles_dir, RESOURCE_TYPES)


def _coding(element: str, system: str, part: str = "code") -> str:
    return f"{element}.coding.where(system='{system}').{part}.first()"


# SQL on FHIR v2 view definitions: one row per resource, one column per path.
VIEWS: dict[str, dict[str, str]] = {
    "Patient": {
        "patient_key": "getResourceKey()",
        "gender": "gender",
        "birth_date": "birthDate",
        "deceased_date_time": "deceased.ofType(dateTime)",
        "deceased_boolean": "deceased.ofType(boolean)",
    },
    "Condition": {
        "condition_key": "getResourceKey()",
        "patient_key": "subject.getReferenceKey(Patient)",
        "profile": "meta.profile.first()",
        "icd_code": _coding("code", ICD_10_GM),
        "icd_version": _coding("code", ICD_10_GM, "version"),
        "asserted_date": (
            f"extension('{CONDITION_ASSERTED_DATE}').value.ofType(dateTime).first()"
        ),
        "recorded_date": "recordedDate",
    },
    "Observation": {
        "observation_key": "getResourceKey()",
        "patient_key": "subject.getReferenceKey(Patient)",
        "profile": "meta.profile.first()",
        "code_system": "code.coding.system.first()",
        "code": "code.coding.code.first()",
        "value_system": "value.ofType(CodeableConcept).coding.system.first()",
        "value_code": "value.ofType(CodeableConcept).coding.code.first()",
        "effective_date_time": "effective.ofType(dateTime)",
        "death_tumor_related_code": _coding(
            "interpretation", CODE_SYSTEMS.MII_CS_ONKO_TOD
        ),
    },
    "Procedure": {
        "procedure_key": "getResourceKey()",
        "patient_key": "subject.getReferenceKey(Patient)",
        "profile": "meta.profile.first()",
        "ops_code": _coding("code", OPS),
        "ops_version": _coding("code", OPS, "version"),
        "performed_date_time": "performed.ofType(dateTime)",
        "performed_period_start": "performed.ofType(Period).start",
        "reason_condition_key": "reasonReference.getReferenceKey(Condition).first()",
    },
    "MedicationStatement": {
        "medication_statement_key": "getResourceKey()",
        "patient_key": "subject.getReferenceKey(Patient)",
        "profile": "meta.profile.first()",
        "effective_period_start": "effective.ofType(Period).start",
        "effective_period_end": "effective.ofType(Period).end",
    },
}

# FHIR date/dateTime strings (incl. partial dates like "2020-05") to timestamps
DATE_COLUMNS = {
    "birth_date",
    "deceased_date_time",
    "asserted_date",
    "recorded_date",
    "effective_date_time",
    "performed_date_time",
    "performed_period_start",
    "effective_period_start",
    "effective_period_end",
}

PATIENT_ATTRIBUTES = ["gender", "birth_date", "deceased_date_time"]


def view(data: DataSource, resource: str) -> DataFrame:
    columns = [{"name": name, "path": path} for name, path in VIEWS[resource].items()]
    df = data.view(resource, select=[{"column": columns}])
    for name in DATE_COLUMNS & set(df.columns):
        df = df.withColumn(name, F.col(name).try_cast("timestamp"))
    if "profile" in df.columns:
        # meta.profile may be versioned: "<url>|<version>"
        df = df.withColumn("profile", F.regexp_replace("profile", r"\|.*$", ""))
    # the same resource may be contained in multiple bundles
    return df.drop_duplicates()


@dataclass(frozen=True)
class Tables:
    patients: DataFrame
    conditions: DataFrame
    observations: DataFrame
    procedures: DataFrame
    medication_statements: DataFrame
    conditions_with_procedures: DataFrame

    def items(self):
        return [(f.name, getattr(self, f.name)) for f in fields(self)]


# columns that identify a row, used to report the failing rows
KEY_COLUMNS = {
    "patients": ["patient_key"],
    "conditions": ["condition_key"],
    "observations": ["observation_key"],
    "procedures": ["procedure_key"],
    "medication_statements": ["medication_statement_key"],
    "conditions_with_procedures": ["condition_key", "procedure_key"],
}


def _is_profile(profile: str) -> Column:
    return F.col("profile") == profile


def build_tables(data: DataSource) -> Tables:
    patients = view(data, "Patient").withColumn(
        "is_deceased",
        F.coalesce(F.col("deceased_boolean"), F.lit(False))
        | F.col("deceased_date_time").isNotNull(),
    )
    conditions = view(data, "Condition").withColumn(
        "icd_category", F.substring("icd_code", 1, 3)
    )
    observations = view(data, "Observation")
    procedures = view(data, "Procedure").withColumn(
        "performed_start",
        F.coalesce("performed_date_time", "performed_period_start"),
    )
    medication_statements = view(data, "MedicationStatement")

    # patient attributes the resource checks compare against, one row per patient
    # so joins don't multiply rows. If the versions of a patient differ, the max
    # is used, e.g. the deceased date only known to later reports.
    # A missing `patient_exists` means the subject reference does not resolve.
    patient_attributes = patients.groupBy("patient_key").agg(
        *(F.max(c).alias(c) for c in PATIENT_ATTRIBUTES),
        F.lit(True).alias("patient_exists"),
    )

    def with_patient(df: DataFrame) -> DataFrame:
        return df.join(patient_attributes, on="patient_key", how="left")

    is_death = _is_profile(PROFILES.MII_PR_ONKO_TOD)
    observations_per_patient = observations.groupBy("patient_key").agg(
        F.count_distinct(F.when(is_death, F.col("observation_key"))).alias(
            "death_observation_count"
        ),
        F.count_distinct(F.when(is_death, F.col("effective_date_time"))).alias(
            "distinct_death_date_count"
        ),
    )
    conditions_per_patient = conditions.groupBy("patient_key").agg(
        F.count_distinct("condition_key").alias("condition_count")
    )
    patients_summary = (
        patients.join(observations_per_patient, on="patient_key", how="left")
        .join(conditions_per_patient, on="patient_key", how="left")
        .fillna(
            {
                "death_observation_count": 0,
                "distinct_death_date_count": 0,
                "condition_count": 0,
            }
        )
    )

    # selecting only the needed columns before deduplicating removes versions
    # that only differ in other columns (e.g. the recorded date)
    conditions_with_procedures = (
        conditions.select(
            "condition_key",
            "patient_key",
            "icd_code",
            "icd_category",
            "asserted_date",
            F.col("profile").alias("condition_profile"),
        )
        .drop_duplicates()
        .join(
            procedures.select(
                "procedure_key",
                F.col("reason_condition_key").alias("condition_key"),
                "ops_code",
                "performed_start",
                F.col("profile").alias("procedure_profile"),
            ).drop_duplicates(),
            on="condition_key",
            how="inner",
        )
        .join(
            patient_attributes.select("patient_key", "gender"),
            on="patient_key",
            how="left",
        )
    )

    return Tables(
        patients=patients_summary.cache(),
        conditions=with_patient(conditions).cache(),
        observations=with_patient(observations).cache(),
        procedures=with_patient(procedures).cache(),
        medication_statements=with_patient(medication_statements).cache(),
        conditions_with_procedures=conditions_with_procedures.cache(),
    )
