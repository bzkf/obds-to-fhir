"""Flattens the FHIR resources into the tables the data quality checks run on.

Every resource table has one row per (distinct) resource. Resources and
references are joined via Pathling's getResourceKey()/getReferenceKey(), which
are of the form "<ResourceType>/<id>".
"""

from dataclasses import dataclass, fields
from functools import reduce

from config import Config
from de.medizininformatikinitiative.kerndatensatz.onkologie.onkologie import Onkologie
from pathling import DataSource, PathlingContext
from pathling._version import __hadoop_version__
from pyspark.sql import Column, DataFrame
from pyspark.sql import functions as F
from pyspark.sql.types import StringType, StructField, StructType

PROFILES = Onkologie.Profiles.Versionless
CODE_SYSTEMS = Onkologie.CodeSystems
EXTENSIONS = Onkologie.Extensions

# not part of the MII Onkologie IG and therefore not in fhir-ig-constants
ICD_10_GM = "http://fhir.de/CodeSystem/bfarm/icd-10-gm"
ICD_O_3 = "http://terminology.hl7.org/CodeSystem/icd-o-3"
OPS = "http://fhir.de/CodeSystem/bfarm/ops"
ATC = "http://fhir.de/CodeSystem/bfarm/atc"
CONDITION_ASSERTED_DATE = (
    "http://hl7.org/fhir/StructureDefinition/condition-assertedDate"
)
ITEM_WEIGHT = "http://hl7.org/fhir/StructureDefinition/itemWeight"
# SNOMED CT codes of Observation.code of mii-pr-onko-prostate-gleason-patterns
GLEASON_PRIMARY_PATTERN = "384994009"
GLEASON_SECONDARY_PATTERN = "384995005"
# LOINC answers of the estrogen and progesterone receptor status
RECEPTOR_POSITIVE = "LA6576-8"
RECEPTOR_NEGATIVE = "LA6577-6"

RESOURCE_TYPES = [
    "Patient",
    "Condition",
    "Observation",
    "Procedure",
    "MedicationStatement",
    "Medication",
    "Specimen",
    "List",
    "AdverseEvent",
    "CarePlan",
    "DiagnosticReport",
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
        "topography_code": _coding("bodySite", ICD_O_3),
        "side_code": _coding("bodySite", CODE_SYSTEMS.MII_CS_ONKO_SEITENLOKALISATION),
        "asserted_date": (
            f"extension('{CONDITION_ASSERTED_DATE}').value.ofType(dateTime).first()"
        ),
        "recorded_date": "recordedDate",
    },
    "Observation": {
        "observation_key": "getResourceKey()",
        "identifier_system": "identifier.system.first()",
        "patient_key": "subject.getReferenceKey(Patient)",
        "focus_key": "focus.getReferenceKey(Condition).first()",
        "profile": "meta.profile.first()",
        "code_system": "code.coding.system.first()",
        "code": "code.coding.code.first()",
        "tnm_prefix": (
            f"code.extension('{EXTENSIONS.MII_EX_ONKO_TNM_CP_PRAEFIX}')"
            ".value.ofType(CodeableConcept).coding.code.first()"
        ),
        "value_system": "value.ofType(CodeableConcept).coding.system.first()",
        "value_code": "value.ofType(CodeableConcept).coding.code.first()",
        "value_weight": (
            f"value.ofType(CodeableConcept).coding.extension('{ITEM_WEIGHT}')"
            ".value.ofType(decimal).first()"
        ),
        "value_quantity": "value.ofType(Quantity).value",
        "value_integer": "value.ofType(integer)",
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
        # systemic therapies share generic OPS codes, e.g. 8-54
        "therapy_type": _coding("code", CODE_SYSTEMS.MII_CS_ONKO_THERAPIE_TYP),
        "performed_date_time": "performed.ofType(dateTime)",
        "performed_period_start": "performed.ofType(Period).start",
        "performed_period_end": "performed.ofType(Period).end",
        "reason_condition_key": "reasonReference.getReferenceKey(Condition).first()",
    },
    "MedicationStatement": {
        "medication_statement_key": "getResourceKey()",
        "patient_key": "subject.getReferenceKey(Patient)",
        "profile": "meta.profile.first()",
        "medication_key": "medication.ofType(Reference).getReferenceKey(Medication)",
        "medication_atc_code": _coding("medication.ofType(CodeableConcept)", ATC),
        "reason_condition_key": "reasonReference.getReferenceKey(Condition).first()",
        "effective_period_start": "effective.ofType(Period).start",
        "effective_period_end": "effective.ofType(Period).end",
    },
    "Medication": {
        "medication_key": "getResourceKey()",
        "atc_code": _coding("code", ATC),
    },
}

# element name -> path of the references checked to resolve, per resource type
REFERENCES: dict[str, dict[str, str]] = {
    "Condition": {
        "subject": "subject",
        "evidence.detail": "evidence.detail",
        "extension": "extension.value.ofType(Reference)",
    },
    "Observation": {
        "subject": "subject",
        "focus": "focus",
        "hasMember": "hasMember",
        "derivedFrom": "derivedFrom",
        "specimen": "specimen",
    },
    "Procedure": {
        "subject": "subject",
        "reasonReference": "reasonReference",
        "partOf": "partOf",
    },
    "MedicationStatement": {
        "subject": "subject",
        "medicationReference": "medication.ofType(Reference)",
        "reasonReference": "reasonReference",
        "partOf": "partOf",
    },
    "Specimen": {"subject": "subject"},
    "List": {"subject": "subject", "entry.item": "entry.item"},
    "AdverseEvent": {
        "subject": "subject",
        "suspectEntity.instance": "suspectEntity.instance",
    },
    "CarePlan": {"subject": "subject", "addresses": "addresses"},
    "DiagnosticReport": {
        "subject": "subject",
        "specimen": "specimen",
        "result": "result",
    },
}

# FHIR date/dateTime strings to dates: partial dates like "2020-05" become the
# first day, dateTimes keep the date as written, regardless of time zones.
# Not timestamps: pointblank collects failing rows via toPandas(), whose
# nanosecond timestamps end in 2262, so a date like 2999-12-31 crashed the run.
DATE_COLUMNS = {
    "birth_date",
    "deceased_date_time",
    "asserted_date",
    "recorded_date",
    "effective_date_time",
    "performed_date_time",
    "performed_period_start",
    "performed_period_end",
    "effective_period_start",
    "effective_period_end",
}
NUMBER_COLUMNS = {"value_weight": "int", "value_quantity": "double"}

PATIENT_ATTRIBUTES = [
    "gender",
    "birth_date",
    "deceased_date_time",
    "deceased_date_time_latest",
]

# identifier systems of the observations created from the Onkostar patient table
# instead of an oBDS report. The base URL is configurable.
ONKOSTAR_PATIENT_TABLE = "/onkostar-patient-table-"


def _empty(data: DataSource, columns) -> DataFrame:
    schema = StructType([StructField(c, StringType()) for c in columns])
    return data.spark.createDataFrame([], schema)


def view(data: DataSource, resource: str) -> DataFrame:
    if resource in data.resource_types():
        columns = [{"name": n, "path": p} for n, p in VIEWS[resource].items()]
        df = data.view(resource, select=[{"column": columns}])
    else:
        # e.g. a Delta Lake warehouse without Medication resources
        df = _empty(data, VIEWS[resource])
    for name in DATE_COLUMNS & set(df.columns):
        value = F.col(name)
        date = value.try_cast("date")
        # the last day a partial date may stand for: "2020-05" is 2020-05-01, but
        # not before 2020-05-20
        latest = (
            F.when(F.length(value) == 4, F.last_day(F.add_months(date, 11)))
            .when(F.length(value) == 7, F.last_day(date))
            .otherwise(date)
        )
        df = df.withColumn(f"{name}_latest", latest).withColumn(name, date)
    for name, type_ in NUMBER_COLUMNS.items():
        if name in df.columns:
            df = df.withColumn(name, F.col(name).try_cast(type_))
    if "profile" in df.columns:
        # meta.profile may be versioned: "<url>|<version>"
        df = df.withColumn("profile", F.regexp_replace("profile", r"\|.*$", ""))
    # the same resource may be contained in multiple bundles
    return df.drop_duplicates()


def references_view(data: DataSource) -> DataFrame:
    """One row per (source resource, element, target), with `target_exists`."""

    def references(resource: str, elements: dict[str, str]) -> DataFrame:
        return data.view(
            resource,
            select=[
                {"column": [{"name": "source_key", "path": "getResourceKey()"}]},
                {
                    "unionAll": [
                        {
                            "forEach": path,
                            "column": [
                                {"name": "element", "path": f"'{element}'"},
                                {"name": "target_key", "path": "getReferenceKey()"},
                            ],
                        }
                        for element, path in elements.items()
                    ]
                },
            ],
        )

    def keys(resource: str) -> DataFrame:
        return data.view(
            resource,
            select=[{"column": [{"name": "target_key", "path": "getResourceKey()"}]}],
        )

    available = data.resource_types()
    refs = reduce(
        DataFrame.unionByName,
        (references(r, e) for r, e in REFERENCES.items() if r in available),
    )
    existing = (
        reduce(DataFrame.unionByName, (keys(r) for r in available))
        .drop_duplicates()
        .withColumn("target_exists", F.lit(True))
    )
    return (
        # references without a reference (e.g. display only) can't dangle
        refs.filter(F.col("target_key").isNotNull())
        .drop_duplicates()
        .withColumn("source_type", F.split("source_key", "/")[0])
        .join(existing, on="target_key", how="left")
        .fillna(False, subset=["target_exists"])
        .select("source_type", "element", "source_key", "target_key", "target_exists")
    )


@dataclass(frozen=True)
class Tables:
    patients: DataFrame
    conditions: DataFrame
    observations: DataFrame
    findings: DataFrame
    procedures: DataFrame
    medication_statements: DataFrame
    conditions_with_procedures: DataFrame
    conditions_with_medications: DataFrame
    references: DataFrame

    def items(self):
        return [(f.name, getattr(self, f.name)) for f in fields(self)]


# columns that identify a row, used to report the failing rows
KEY_COLUMNS = {
    "patients": ["patient_key"],
    "conditions": ["condition_key"],
    "observations": ["observation_key"],
    "findings": ["focus_key", "effective_date_time"],
    "procedures": ["procedure_key"],
    "medication_statements": ["medication_statement_key"],
    "conditions_with_procedures": ["condition_key", "procedure_key"],
    "conditions_with_medications": ["condition_key", "medication_statement_key"],
    "references": ["source_key", "element", "target_key"],
}


def _is_profile(*profiles: str) -> Column:
    return F.col("profile").isin(*profiles)


def _value_of(profile: str, column: str, condition: Column | None = None) -> Column:
    """The (max) value of `column` of the observations of `profile`."""
    matches = _is_profile(profile)
    if condition is not None:
        matches &= condition
    return F.max(F.when(matches, F.col(column)))


def _only_negative(statuses: str, negative: str, positive: str) -> Column:
    return F.array_contains(statuses, negative) & ~F.array_contains(statuses, positive)


def _mark_y_and_r_classifications(
    observations: DataFrame, references: DataFrame
) -> DataFrame:
    """Adds `is_y_or_r`: the observation is part of a TNM classification with a
    y-symbol (after neoadjuvant therapy) or r-symbol (recurrence)."""
    has_member = references.filter(F.col("element") == "hasMember")
    symbols = observations.filter(
        _is_profile(
            PROFILES.MII_PR_ONKO_TNM_Y_SYMBOL, PROFILES.MII_PR_ONKO_TNM_R_SYMBOL
        )
    ).select(F.col("observation_key").alias("target_key"))
    classifications = has_member.join(symbols, on="target_key").select("source_key")
    members = (
        has_member.join(classifications, on="source_key")
        .select(F.col("target_key").alias("observation_key"))
        .drop_duplicates()
        .withColumn("is_y_or_r", F.lit(True))
    )
    return observations.join(members, on="observation_key", how="left").fillna(
        False, subset=["is_y_or_r"]
    )


def _condition_features(observations: DataFrame) -> DataFrame:
    """Facts about a tumor from the observations about it, one row per Condition."""
    value = F.col("value_code")
    is_tis = value.rlike("^Tis") & ~value.contains("Paget")
    return (
        observations.filter(F.col("focus_key").isNotNull())
        .groupBy(F.col("focus_key").alias("condition_key"))
        .agg(
            # behaviour code of the ICD-O-3 morphology, e.g. "3" of "8500/3"
            F.collect_set(
                F.when(
                    _is_profile(PROFILES.MII_PR_ONKO_HISTOLOGIE_ICDO3)
                    & (F.col("value_system") == ICD_O_3),
                    F.regexp_extract(value, r"/(\d)$", 1),
                )
            ).alias("histology_behaviours"),
            # all T categories are Tis, a tumor may progress from Tis to T2.
            # ypTis after neoadjuvant therapy is not an in-situ tumor.
            F.min(
                F.when(
                    _is_profile(PROFILES.MII_PR_ONKO_TNM_T_KATEGORIE)
                    & ~F.col("is_y_or_r"),
                    is_tis,
                )
            ).alias("only_tis"),
            F.max(
                _is_profile(PROFILES.MII_PR_ONKO_TNM_M_KATEGORIE) & value.rlike("^M1")
            ).alias("has_m1"),
            F.max(_is_profile(PROFILES.MII_PR_ONKO_HISTOLOGIE_ICDO3)).alias(
                "has_histology"
            ),
            F.max(
                _is_profile(
                    PROFILES.MII_PR_ONKO_TNM_KLASSIFIKATION,
                    PROFILES.MII_PR_ONKO_TNM_T_KATEGORIE,
                    PROFILES.MII_PR_ONKO_TNM_N_KATEGORIE,
                    PROFILES.MII_PR_ONKO_TNM_M_KATEGORIE,
                )
            ).alias("has_tnm"),
            F.max(_is_profile(PROFILES.MII_PR_ONKO_FERNMETASTASEN)).alias(
                "has_fernmetastasen"
            ),
            F.collect_set(
                F.when(
                    _is_profile(PROFILES.MII_PR_ONKO_MAMMA_REZEPTORSTATUS_ESTROGEN),
                    value,
                )
            ).alias("estrogen_status"),
            F.collect_set(
                F.when(
                    _is_profile(PROFILES.MII_PR_ONKO_MAMMA_REZEPTORSTATUS_PROGESTERON),
                    value,
                )
            ).alias("progesterone_status"),
        )
        .withColumn(
            "hormone_receptor_negative",
            _only_negative("estrogen_status", RECEPTOR_NEGATIVE, RECEPTOR_POSITIVE)
            & _only_negative(
                "progesterone_status", RECEPTOR_NEGATIVE, RECEPTOR_POSITIVE
            ),
        )
    )


def _findings(observations: DataFrame) -> DataFrame:
    """The measurements of a tumor on the same date side by side, e.g. the number
    of examined and of positive lymph nodes. One row per (Condition, date)."""
    gleason = PROFILES.MII_PR_ONKO_PROSTATE_GLEASON_PATTERNS
    columns = {
        "lymph_nodes_examined": _value_of(
            PROFILES.MII_PR_ONKO_ANZAHL_UNTERSUCHTE_LYMPHKNOTEN, "value_quantity"
        ),
        "lymph_nodes_positive": _value_of(
            PROFILES.MII_PR_ONKO_ANZAHL_BEFALLENE_LYMPHKNOTEN, "value_quantity"
        ),
        "sentinel_nodes_examined": _value_of(
            PROFILES.MII_PR_ONKO_ANZAHL_UNTERSUCHTE_SENTINEL_LYMPHKNOTEN,
            "value_quantity",
        ),
        "sentinel_nodes_positive": _value_of(
            PROFILES.MII_PR_ONKO_ANZAHL_BEFALLENE_SENTINEL_LYMPHKNOTEN,
            "value_quantity",
        ),
        "pn_category": _value_of(
            PROFILES.MII_PR_ONKO_TNM_N_KATEGORIE,
            "value_code",
            F.col("tnm_prefix") == "p",
        ),
        "cores_total": _value_of(
            PROFILES.MII_PR_ONKO_PROSTATE_ANZAHL_STANZEN, "value_integer"
        ),
        "cores_positive": _value_of(
            PROFILES.MII_PR_ONKO_PROSTATE_ANZAHL_POSITIVE_STANZEN, "value_integer"
        ),
        "gleason_primary": _value_of(
            gleason, "value_weight", F.col("code") == GLEASON_PRIMARY_PATTERN
        ),
        "gleason_secondary": _value_of(
            gleason, "value_weight", F.col("code") == GLEASON_SECONDARY_PATTERN
        ),
        "gleason_grade_group_code": _value_of(
            PROFILES.MII_PR_ONKO_PROSTATE_GLEASON_GRADE_GROUP, "value_code"
        ),
    }
    return (
        observations.filter(
            F.col("focus_key").isNotNull() & F.col("effective_date_time").isNotNull()
        )
        .groupBy("focus_key", "effective_date_time")
        .agg(*(column.alias(name) for name, column in columns.items()))
        .filter(F.greatest(*(F.col(c).isNotNull() for c in columns)))
        .withColumn(
            # oBDS counts the sentinel lymph nodes separately
            "any_nodes_positive",
            F.greatest("lymph_nodes_positive", "sentinel_nodes_positive"),
        )
    )


def build_tables(data: DataSource) -> Tables:
    patients = view(data, "Patient").withColumn(
        "is_deceased",
        F.coalesce(F.col("deceased_boolean"), F.lit(False))
        | F.col("deceased_date_time").isNotNull(),
    )
    conditions = view(data, "Condition").withColumn(
        "icd_category", F.substring("icd_code", 1, 3)
    )
    references = references_view(data).cache()
    # cached as several tables are derived from them
    patients, conditions = patients.cache(), conditions.cache()
    observations = (
        _mark_y_and_r_classifications(view(data, "Observation"), references)
        .withColumn(
            "is_from_patient_table",
            F.coalesce(
                F.col("identifier_system").contains(ONKOSTAR_PATIENT_TABLE),
                F.lit(False),
            ),
        )
        .cache()
    )
    procedures = (
        view(data, "Procedure")
        .withColumn(
            "performed_start",
            F.coalesce("performed_date_time", "performed_period_start"),
        )
        .withColumn(
            "performed_start_latest",
            F.coalesce("performed_date_time_latest", "performed_period_start_latest"),
        )
    )
    medications = view(data, "Medication").withColumnRenamed(
        "atc_code", "referenced_atc_code"
    )
    medication_statements = (
        view(data, "MedicationStatement")
        .join(medications, on="medication_key", how="left")
        .withColumn(
            "atc_code", F.coalesce("medication_atc_code", "referenced_atc_code")
        )
        .drop("referenced_atc_code")
        .cache()
    )

    # patient attributes the resource checks compare against, one row per patient
    # so joins don't multiply rows. If the versions of a patient differ, the max
    # is used, e.g. the deceased date only known to later reports.
    patient_attributes = patients.groupBy("patient_key").agg(
        *(F.max(c).alias(c) for c in PATIENT_ATTRIBUTES)
    )

    def with_patient(df: DataFrame) -> DataFrame:
        return df.join(patient_attributes, on="patient_key", how="left")

    death_cause = F.when(F.col("value_system") == ICD_10_GM, F.col("value_code"))
    deaths_per_patient = (
        observations.filter(_is_profile(PROFILES.MII_PR_ONKO_TOD))
        .groupBy("patient_key")
        .agg(
            F.count_distinct("observation_key").alias("death_observation_count"),
            F.count_distinct("effective_date_time").alias("distinct_death_date_count"),
            F.count_distinct(death_cause).alias("death_cause_count"),
            F.count_distinct("death_tumor_related_code").alias(
                "death_tumor_related_count"
            ),
            F.collect_set(death_cause).alias("death_causes"),
            F.collect_set("death_tumor_related_code").alias("death_tumor_related"),
        )
    )
    conditions_per_patient = conditions.groupBy("patient_key").agg(
        F.count_distinct("condition_key").alias("condition_count")
    )
    patients_summary = (
        patients.join(deaths_per_patient, on="patient_key", how="left")
        .join(conditions_per_patient, on="patient_key", how="left")
        .fillna(
            {
                "death_observation_count": 0,
                "distinct_death_date_count": 0,
                "death_cause_count": 0,
                "death_tumor_related_count": 0,
                "condition_count": 0,
            }
        )
    )

    therapies = procedures.filter(
        _is_profile(
            PROFILES.MII_PR_ONKO_OPERATION,
            PROFILES.MII_PR_ONKO_STRAHLENTHERAPIE,
            PROFILES.MII_PR_ONKO_SYSTEMISCHE_THERAPIE,
        )
    ).select("reason_condition_key")
    treated_conditions = (
        therapies.union(medication_statements.select("reason_condition_key"))
        .withColumnRenamed("reason_condition_key", "condition_key")
        .drop_duplicates()
        .withColumn("has_therapy", F.lit(True))
    )
    conditions = (
        with_patient(conditions)
        .join(_condition_features(observations), on="condition_key", how="left")
        .join(treated_conditions, on="condition_key", how="left")
        # conditions without any observation or therapy
        .fillna(
            False,
            subset=[
                "only_tis",
                "has_m1",
                "has_fernmetastasen",
                "has_histology",
                "has_tnm",
                "has_therapy",
                "hormone_receptor_negative",
            ],
        )
    )

    # selecting only the needed columns before deduplicating removes versions
    # that only differ in other columns (e.g. the recorded date)
    condition_columns = conditions.select(
        "condition_key",
        "patient_key",
        "gender",
        "icd_code",
        "icd_category",
        "asserted_date",
        F.col("profile").alias("condition_profile"),
        "hormone_receptor_negative",
    ).drop_duplicates()

    conditions_with_procedures = condition_columns.join(
        procedures.select(
            "procedure_key",
            F.col("reason_condition_key").alias("condition_key"),
            "ops_code",
            "performed_start",
            "performed_start_latest",
            F.col("profile").alias("procedure_profile"),
        ).drop_duplicates(),
        on="condition_key",
        how="inner",
    )
    conditions_with_medications = condition_columns.join(
        medication_statements.select(
            "medication_statement_key",
            F.col("reason_condition_key").alias("condition_key"),
            "atc_code",
            "effective_period_start",
            "effective_period_start_latest",
        ).drop_duplicates(),
        on="condition_key",
        how="inner",
    )

    tables = {
        "patients": patients_summary,
        "conditions": conditions,
        "observations": with_patient(observations),
        "findings": _findings(observations),
        "procedures": with_patient(procedures),
        "medication_statements": with_patient(medication_statements),
        "conditions_with_procedures": conditions_with_procedures,
        "conditions_with_medications": conditions_with_medications,
        "references": references,
    }
    # Materializes the tables and truncates their lineage. With .cache(), Spark
    # still analyzes the whole lineage for each query, i.e. each validation step,
    # which took ~3 s per step even for the small snapshot data.
    return Tables(**{name: df.localCheckpoint() for name, df in tables.items()})
