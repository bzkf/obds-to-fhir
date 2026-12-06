"""pointblank validations, one per table in tables.Tables."""

import pointblank as pb
from config import MAX_DATE, MIN_DATE
from pyspark.sql import Column, DataFrame
from pyspark.sql import functions as F
from tables import CODE_SYSTEMS, PROFILES

TOD = CODE_SYSTEMS.MiiCsOnkoTod
ECOG = CODE_SYSTEMS.MiiCsOnkoAllgemeinerLeistungszustandEcog
STUDIENTEILNAHME = CODE_SYSTEMS.MiiCsOnkoStudienteilnahme


def where(condition: Column):
    """A `pre` function that only validates the rows matching `condition`."""

    def pre(df: DataFrame) -> DataFrame:
        return df.filter(condition)

    return pre


def in_date_range(v: pb.Validate, column: str, description: str) -> pb.Validate:
    return v.col_vals_between(
        column,
        left=MIN_DATE,
        right=MAX_DATE,
        na_pass=True,
        brief=f"{description} is between {MIN_DATE:%Y-%m-%d} and today",
    )


def not_before(
    v: pb.Validate, column: str, other: str, description: str, **kwargs
) -> pb.Validate:
    return v.col_vals_ge(
        column, value=pb.col(other), na_pass=True, brief=description, **kwargs
    )


def unique(v: pb.Validate, column: str, resource: str) -> pb.Validate:
    return v.rows_distinct(
        [column], brief=f"there is only one version of each {resource} resource"
    )


def subject_exists(v: pb.Validate) -> pb.Validate:
    return v.col_vals_not_null(
        "patient_exists",
        brief="the subject reference resolves to a Patient resource",
    )


# functions, as Spark columns can only be created once Spark is running
def is_death_observation() -> Column:
    return F.col("profile") == PROFILES.MII_PR_ONKO_TOD


def has_death_observation() -> Column:
    return F.col("death_observation_count") > 0


def patients(v: pb.Validate) -> pb.Validate:
    v = unique(v, "patient_key", "Patient")
    v = in_date_range(v, "birth_date", "date of birth")
    v = in_date_range(v, "deceased_date_time", "deceased date")
    v = not_before(
        v, "deceased_date_time", "birth_date", "deceased date >= date of birth"
    )
    return (
        v.col_vals_ge(
            "condition_count", 1, brief="every patient has at least one Condition"
        )
        .col_vals_le(
            "death_observation_count",
            1,
            brief="there is at most one death observation per patient",
        )
        .col_vals_le(
            "distinct_death_date_count",
            1,
            brief="all death observations of a patient have the same date",
        )
        # col_vals_eq/col_vals_in_set refuse boolean columns
        .col_vals_expr(
            F.col("is_deceased"),
            pre=where(has_death_observation()),
            brief="if there is a death observation, Patient.deceased[x] is set",
        )
        .col_vals_not_null(
            "deceased_date_time",
            pre=where(has_death_observation()),
            brief="if there is a death observation, Patient.deceasedDateTime is set",
        )
    )


def conditions(v: pb.Validate) -> pb.Validate:
    v = subject_exists(unique(v, "condition_key", "Condition"))
    v = (
        v.col_vals_not_null("icd_code", brief="the ICD-10-GM code is set")
        .col_vals_not_null("icd_version", brief="the ICD-10-GM version is set")
        .col_vals_not_null(
            "asserted_date", brief="the asserted date (Diagnosedatum) is set"
        )
        .col_vals_not_null(
            "recorded_date", brief="the recorded date (Meldedatum) is set"
        )
        .col_vals_in_set(
            "gender",
            ["male"],
            pre=where(F.col("icd_code") == "C61"),
            brief="prostate cancer (C61) patients are male",
        )
    )
    v = in_date_range(v, "asserted_date", "asserted date")
    v = not_before(v, "asserted_date", "birth_date", "asserted date >= date of birth")
    return not_before(
        v, "recorded_date", "birth_date", "recorded date >= date of birth"
    )


def observations(v: pb.Validate) -> pb.Validate:
    v = subject_exists(unique(v, "observation_key", "Observation"))
    v = v.col_vals_not_null(
        ["code_system", "code"],
        pre=where(F.col("profile") != PROFILES.MII_PR_ONKO_WEITERE_KLASSIFIKATIONEN),
        brief="Observation.{col} is set, except for Weitere Klassifikationen",
    ).col_vals_not_null(
        "effective_date_time",
        pre=where(
            ~(
                F.col("profile").eqNullSafe(PROFILES.MII_PR_ONKO_STUDIENTEILNAHME)
                & F.col("value_code").eqNullSafe(STUDIENTEILNAHME.N.code)
            )
        ),
        brief="Observation.effectiveDateTime is set, "
        "except for Studienteilnahme with value 'N'",
    )
    v = in_date_range(v, "effective_date_time", "effective date")
    v = not_before(
        v, "effective_date_time", "birth_date", "effective date >= date of birth"
    )
    v = not_before(
        v,
        "deceased_date_time",
        "effective_date_time",
        "deceased date >= effective date",
    )
    return (
        v.col_vals_in_set(
            "value_code",
            [concept.code for concept in ECOG],
            pre=where(
                F.col("value_system")
                == CODE_SYSTEMS.MII_CS_ONKO_ALLGEMEINER_LEISTUNGSZUSTAND_ECOG
            ),
            brief="the ECOG value is a code of the ECOG CodeSystem",
        )
        .col_vals_not_null(
            "value_code",
            pre=where(is_death_observation()),
            brief="the death observation contains the ICD-10 code "
            "of the cause of death",
        )
        .col_vals_not_null(
            "death_tumor_related_code",
            pre=where(is_death_observation()),
            brief="the death observation states whether the death was tumor-related",
        )
        .col_vals_in_set(
            "death_tumor_related_code",
            [TOD.J.code, TOD.N.code],
            pre=where(is_death_observation()),
            brief="whether the death was tumor-related is known, not 'U'",
        )
        .rows_distinct(
            # the value is the location of the metastasis
            ["patient_key", "effective_date_time", "value_code"],
            pre=lambda df: df.filter(
                F.col("profile") == PROFILES.MII_PR_ONKO_FERNMETASTASEN
            ).dropna(subset=["patient_key", "effective_date_time", "value_code"]),
            brief="there are no duplicate Fernmetastasen "
            "(same patient, date and location)",
        )
    )


def procedures(v: pb.Validate) -> pb.Validate:
    v = subject_exists(unique(v, "procedure_key", "Procedure"))
    v = v.col_vals_not_null(
        "performed_start", brief="performedDateTime or performedPeriod.start is set"
    )
    v = in_date_range(v, "performed_start", "performed date")
    v = not_before(
        v, "performed_start", "birth_date", "performed date >= date of birth"
    )
    v = not_before(
        v, "deceased_date_time", "performed_start", "deceased date >= performed date"
    )
    return v.col_vals_regex(
        "ops_code",
        pattern=r"^5-(6[5-9]|7[01])",
        inverse=True,
        na_pass=True,
        pre=where(F.col("gender") == "male"),
        brief="male patients have no OPS 5-65 to 5-71 "
        "(operations on the female genital organs)",
    ).col_vals_regex(
        "ops_code",
        pattern=r"^5-6[0-4]",
        inverse=True,
        na_pass=True,
        pre=where(F.col("gender") == "female"),
        brief="female patients have no OPS 5-60 to 5-64 "
        "(operations on the male genital organs)",
    )


def medication_statements(v: pb.Validate) -> pb.Validate:
    v = subject_exists(unique(v, "medication_statement_key", "MedicationStatement"))
    v = in_date_range(v, "effective_period_start", "effectivePeriod.start")
    v = not_before(
        v,
        "effective_period_start",
        "birth_date",
        "effectivePeriod.start >= date of birth",
    )
    return not_before(
        v,
        "effective_period_end",
        "effective_period_start",
        "effectivePeriod.end >= effectivePeriod.start",
    )


def conditions_with_procedures(v: pb.Validate) -> pb.Validate:
    v = v.col_vals_regex(
        "ops_code",
        pattern=r"^5-8[78]",
        inverse=True,
        na_pass=True,
        pre=where((F.col("gender") == "male") & (F.col("icd_category") != "C50")),
        brief="male patients have no OPS 5-87 to 5-88 (operations on the "
        "breast), unless the procedure is for breast cancer (C50.-)",
    )
    v = not_before(
        v,
        "performed_start",
        "asserted_date",
        "procedure date >= date of the diagnosis it treats",
    )
    return not_before(
        v,
        "performed_start",
        "asserted_date",
        "operation date (mii-pr-onko-operation) >= "
        "diagnosis date (mii-pr-onko-diagnose-primaertumor)",
        pre=where(
            (F.col("condition_profile") == PROFILES.MII_PR_ONKO_DIAGNOSE_PRIMAERTUMOR)
            & (F.col("procedure_profile") == PROFILES.MII_PR_ONKO_OPERATION)
        ),
    )


VALIDATIONS = {
    "patients": patients,
    "conditions": conditions,
    "observations": observations,
    "procedures": procedures,
    "medication_statements": medication_statements,
    "conditions_with_procedures": conditions_with_procedures,
}
