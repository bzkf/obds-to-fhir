"""pointblank validations, one per table in tables.Tables.

Only checks what validating against the FHIR profiles doesn't: no required
bindings, fixed units, etc."""

import pointblank as pb
from config import MAX_DATE, MIN_DATE
from pyspark.sql import Column, DataFrame
from pyspark.sql import functions as F
from tables import CODE_SYSTEMS, PROFILES

TOD = CODE_SYSTEMS.MiiCsOnkoTod
STUDIENTEILNAHME = CODE_SYSTEMS.MiiCsOnkoStudienteilnahme
SIDE = CODE_SYSTEMS.MiiCsOnkoSeitenlokalisation

# steps that only warn: a failure is worth a look, but may be correct
WARN_ONLY = pb.Thresholds(warning=1)


def warn_from(share: float) -> pb.Thresholds:
    """For completeness: only warns if at least this share of the rows fails."""
    return pb.Thresholds(warning=share)


# haematological and brain tumors have no TNM classification, nor have metastases
# and unknown primaries (C77-C80) and benign or uncertain tumors (D10-D48)
NO_TNM_ICD = r"^(C7[0-2]|C7[7-9]|C[89]|D[1-4])"

# ICD-10-GM codes of tumors, as causes of death. Includes the benign CNS tumors
# (D32, D33, D35.2-D35.4) and those of uncertain behaviour (D37-D48).
TUMOR_ICD = r"^(C|D0|D3[23]|D35\.[2-4]|D3[7-9]|D4[0-8])"
MALE_ONLY_ICD = r"^(C6[0-3]|D07\.[4-6]|D40)"
FEMALE_ONLY_ICD = r"^(C5[1-8]|D06|D07\.[0-3]|D39)"
# organs with a left and a right side, and organs without (incl. haematological)
PAIRED_ORGAN_ICD = r"^(C34|C50|C56|C62|C6[4-6]|C69|C74)"
UNPAIRED_ORGAN_ICD = r"^(C1[5-9]|C2[0-2]|C25|C5[34]|C61|C67|C8[1-9]|C9[0-6])"
# ICD-10 categories that equal the ICD-O-3 topography category. Not melanoma and
# skin (C43, C44), mesothelioma (C45), Kaposi (C46) and lymphoma/leukaemia.
SAME_AS_TOPOGRAPHY_ICD = r"^C([0-3]\d|4[0-1]|4[7-9]|[56]\d|7[0-6])"
SKIN_TOPOGRAPHY = r"^(C44|C51|C60|C63)"
# behaviour codes of the ICD-O-3 morphology: malignant, metastatic, uncertain
MALIGNANT_BEHAVIOURS = ["3", "6", "9"]
# primary + secondary Gleason pattern -> ISUP grade group code of
# mii-vs-onko-prostata-gleason-score
GLEASON_GRADE_GROUPS = {
    "3+3": "1279715000",
    "3+4": "1279714001",
    "4+3": "1279716004",
    "3+5": "1279718003",
    "4+4": "1279717008",
    "5+3": "1279719006",
    "4+5": "1279720000",
    "5+4": "1279721001",
    "5+5": "1279722008",
}


def where(condition: Column):
    """A `pre` function that only validates the rows matching `condition`."""

    def pre(df: DataFrame) -> DataFrame:
        return df.filter(condition)

    return pre


def implies(condition: Column, rule: Column) -> Column:
    """Rows not matching `condition` pass (also if it is null), the others must
    match `rule`. A null rule fails.

    Used instead of `pre=where(condition)`, as pointblank treats a step without
    rows as an error, and the condition may match no rows, e.g. when there are no
    prostate cancer patients."""
    return F.when(condition, F.coalesce(rule, F.lit(False))).otherwise(F.lit(True))


def rule(
    v: pb.Validate, condition: Column, check: Column, brief: str, **kwargs
) -> pb.Validate:
    return v.col_vals_expr(implies(condition, check), brief=brief, **kwargs)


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
    # partial dates only fail if even their last day is before `other`
    return v.col_vals_ge(
        f"{column}_latest",
        value=pb.col(other),
        na_pass=True,
        brief=description,
        **kwargs,
    )


def no_duplicates(
    v: pb.Validate,
    same: list[str],
    key: str,
    brief: str,
    required: list[str],
    condition: Column | None = None,
) -> pb.Validate:
    """At most one resource per combination of the columns `same`, ignoring rows
    without a value in `required`. The failing rows list the resources."""

    def pre(df: DataFrame) -> DataFrame:
        rows = df if condition is None else df.filter(condition)
        return (
            rows.dropna(subset=required)
            .groupBy(*same)
            .agg(
                F.count_distinct(key).alias("resource_count"),
                F.concat_ws(", ", F.array_sort(F.collect_set(key))).alias("resources"),
            )
        )

    return v.col_vals_le("resource_count", 1, pre=pre, brief=brief)


def unique(v: pb.Validate, column: str, resource: str) -> pb.Validate:
    return v.rows_distinct(
        [column], brief=f"there is only one version of each {resource} resource"
    )


# functions, as Spark columns can only be created once Spark is running
def is_profile(*profiles: str) -> Column:
    return F.col("profile").isin(*profiles)


def is_reported_death() -> Column:
    """Not from the Onkostar patient table, which only has the date of death."""
    return is_profile(PROFILES.MII_PR_ONKO_TOD) & ~F.col("is_from_patient_table")


def is_primary_tumor() -> Column:
    return is_profile(PROFILES.MII_PR_ONKO_DIAGNOSE_PRIMAERTUMOR)


def icd(pattern: str) -> Column:
    return F.col("icd_code").rlike(pattern)


def has_death_observation() -> Column:
    return F.col("death_observation_count") > 0


def patients(v: pb.Validate) -> pb.Validate:
    v = unique(v, "patient_key", "Patient")
    v = in_date_range(v, "birth_date", "date of birth")
    v = in_date_range(v, "deceased_date_time", "deceased date")
    v = not_before(
        v, "deceased_date_time", "birth_date", "deceased date >= date of birth"
    )
    v = (
        v.col_vals_not_null("gender", brief="Patient.gender is set")
        .col_vals_in_set(
            "gender",
            ["male", "female", None],
            thresholds=WARN_ONLY,
            brief="Patient.gender is male or female (the checks of diagnoses and "
            "procedures by gender skip other and unknown)",
        )
        .col_vals_ge(
            "condition_count", 1, brief="every patient has at least one Condition"
        )
    )
    return death(v)


def death(v: pb.Validate) -> pb.Validate:
    tumor_cause = F.exists("death_causes", lambda cause: cause.rlike(TUMOR_ICD))
    tumor_related = F.array_contains("death_tumor_related", TOD.J.code)
    v = (
        v.col_vals_le(
            "distinct_death_date_count",
            1,
            brief="all death observations of a patient have the same date",
        )
        .col_vals_le(
            "death_cause_count",
            1,
            brief="there is at most one cause of death per patient. oBDS allows "
            "several, but each creates its own death observation, so a corrected "
            "cause leaves the death observation of the old one behind.",
        )
        .col_vals_le(
            "death_tumor_related_count",
            1,
            brief="all death observations of a patient agree on whether the death "
            "was tumor-related",
        )
    )
    v = rule(
        v,
        tumor_related & (F.col("death_cause_count") > 0),
        tumor_cause,
        "if the death was tumor-related ('J'), a cause of death is a tumor "
        "(C, D00-D09, D32, D33, D35.2-D35.4, D37-D48)",
    )
    v = rule(
        v,
        tumor_cause,
        tumor_related,
        "if a cause of death is a tumor, the death was tumor-related ('J')",
    )
    return (
        # col_vals_eq/col_vals_in_set refuse boolean columns
        v.col_vals_expr(
            F.col("is_deceased"),
            pre=where(has_death_observation()),
            brief="if there is a death observation, Patient.deceased[x] is set",
        ).col_vals_not_null(
            "deceased_date_time",
            pre=where(has_death_observation()),
            brief="if there is a death observation, Patient.deceasedDateTime is set",
        )
    )


def conditions(v: pb.Validate) -> pb.Validate:
    v = unique(v, "condition_key", "Condition")
    v = (
        v.col_vals_not_null("icd_code", brief="the ICD-10-GM code is set")
        .col_vals_not_null("icd_version", brief="the ICD-10-GM version is set")
        .col_vals_not_null(
            "asserted_date", brief="the asserted date (Diagnosedatum) is set"
        )
        .col_vals_not_null(
            "recorded_date", brief="the recorded date (Meldedatum) is set"
        )
    )
    v = in_date_range(v, "asserted_date", "asserted date")
    v = not_before(v, "asserted_date", "birth_date", "asserted date >= date of birth")
    v = not_before(v, "recorded_date", "birth_date", "recorded date >= date of birth")
    v = in_date_range(v, "recorded_date", "recorded date")
    v = not_before(v, "recorded_date", "asserted_date", "recorded >= asserted date")
    v = no_duplicates(
        v,
        ["patient_key", "icd_code", "side_code", "asserted_date"],
        "condition_key",
        "a tumor is only recorded once (primary tumors with the same patient, "
        "ICD-10 code, side and asserted date)",
        required=["patient_key", "icd_code", "asserted_date"],
        condition=is_primary_tumor(),
    )
    # not the recorded date: reports may arrive after the death
    v = not_before(
        v, "deceased_date_time", "asserted_date", "asserted date <= deceased date"
    )
    v = rule(
        v,
        F.col("gender") == "male",
        ~icd(FEMALE_ONLY_ICD),
        "male patients have no diagnosis of the female genital organs "
        "(C51-C58, D06, D07.0-D07.3, D39)",
    )
    v = rule(
        v,
        F.col("gender") == "female",
        ~icd(MALE_ONLY_ICD),
        "female patients have no diagnosis of the male genital organs "
        "(C60-C63, D07.4-D07.6, D40)",
    )
    return completeness(histology(side_and_topography(v)))


def completeness(v: pb.Validate) -> pb.Validate:
    def tumors(condition: Column | None = None):
        def pre(df: DataFrame) -> DataFrame:
            rows = df.filter(is_primary_tumor())
            if condition is not None:
                rows = rows.filter(condition)
            # one row per tumor, not per version of the resource
            return rows.select(
                "condition_key", "icd_code", "has_histology", "has_tnm", "has_therapy"
            ).drop_duplicates()

        return pre

    return (
        v.col_vals_expr(
            F.col("has_histology"),
            pre=tumors(),
            thresholds=warn_from(0.1),
            brief="primary tumors have a histology (warns from 10 % without)",
        )
        .col_vals_expr(
            F.col("has_tnm"),
            pre=tumors(~icd(NO_TNM_ICD)),
            thresholds=warn_from(0.2),
            brief="primary tumors have a TNM classification, except for entities "
            "without TNM (warns from 20 % without)",
        )
        .col_vals_expr(
            F.col("has_therapy"),
            pre=tumors(),
            thresholds=warn_from(0.2),
            brief="primary tumors have an operation, radiotherapy or systemic "
            "therapy (warns from 20 % without)",
        )
    )


def side_and_topography(v: pb.Validate) -> pb.Validate:
    side = F.col("side_code")
    topography = F.col("topography_code")
    v = rule(
        v,
        is_primary_tumor() & icd(PAIRED_ORGAN_ICD),
        side.isin(SIDE.L.code, SIDE.R.code, SIDE.B.code),
        "primary tumors of paired organs (C34, C50, C56, C62, C64-C66, C69, C74) "
        "are left, right or both (Seitenlokalisation L, R or B)",
    )
    v = rule(
        v,
        is_primary_tumor() & icd(UNPAIRED_ORGAN_ICD),
        side.isin(SIDE.T.code, SIDE.M.code),
        "primary tumors of unpaired organs (C15-C22, C25, C53, C54, C61, C67, "
        "C81-C96) have no side (Seitenlokalisation T or M)",
    )
    v = rule(
        v,
        is_primary_tumor() & icd(SAME_AS_TOPOGRAPHY_ICD) & topography.isNotNull(),
        F.substring(topography, 1, 3) == F.col("icd_category"),
        "the ICD-O-3 topography is in the ICD-10 category of the primary tumor "
        "(C00-C41, C47-C76)",
    )
    return rule(
        v,
        is_primary_tumor() & icd("^C4[34]") & topography.isNotNull(),
        topography.rlike(SKIN_TOPOGRAPHY),
        "the topography of melanoma and skin tumors (C43, C44) is skin "
        "(C44, C51, C60, C63)",
    )


def histology(v: pb.Validate) -> pb.Validate:
    behaviours = F.col("histology_behaviours")
    has_histology = F.size(behaviours) > 0
    v = rule(
        v,
        icd("^C") & has_histology,
        F.arrays_overlap(behaviours, F.array(*map(F.lit, MALIGNANT_BEHAVIOURS))),
        "a malignant tumor (C) has a malignant histology (ICD-O-3 behaviour "
        "/3, /6 or /9)",
    )
    v = rule(
        v,
        icd("^D0") & has_histology,
        F.forall(behaviours, lambda behaviour: behaviour == "2"),
        "all histologies of an in-situ tumor (D00-D09) are in situ "
        "(ICD-O-3 behaviour /2)",
    )
    v = rule(
        v,
        F.col("only_tis"),
        icd("^D0"),
        "a tumor only ever classified as Tis is in situ (D00-D09). Excludes "
        "Tis(Paget) and y- and r-classifications",
    )
    v = rule(
        v,
        F.col("has_m1"),
        F.col("has_fernmetastasen"),
        "a tumor classified as M1 has a Fernmetastasen observation",
    )
    return rule(
        v,
        F.col("has_fernmetastasen"),
        F.col("has_m1"),
        "a tumor with a Fernmetastasen observation is classified as M1 "
        "(may be correct for metastases found during follow-up)",
        thresholds=WARN_ONLY,
    )


def observations(v: pb.Validate) -> pb.Validate:
    v = unique(v, "observation_key", "Observation")
    v = (
        v.col_vals_not_null(
            ["code_system", "code"],
            pre=where(
                F.col("profile") != PROFILES.MII_PR_ONKO_WEITERE_KLASSIFIKATIONEN
            ),
            brief="Observation.{col} is set, except for Weitere Klassifikationen",
        )
        .col_vals_not_null(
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
        .col_vals_not_null(
            "focus_key",
            pre=where(~F.col("is_from_patient_table")),
            brief="Observation.focus references the tumor (Condition), except for "
            "observations from the Onkostar patient table",
        )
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
    v = (
        v.rows_distinct(
            ["focus_key", "effective_date_time"],
            pre=lambda df: df.filter(
                is_profile(PROFILES.MII_PR_ONKO_ALLGEMEINER_LEISTUNGSZUSTAND_ECOG)
            )
            .select("focus_key", "effective_date_time", "observation_key")
            .drop_duplicates(),
            brief="there is only one ECOG observation per tumor and date",
        )
        .rows_distinct(
            ["focus_key", "effective_date_time"],
            pre=lambda df: df.filter(
                is_profile(PROFILES.MII_PR_ONKO_ALLGEMEINER_LEISTUNGSZUSTAND_ECOG)
            )
            .select("focus_key", "effective_date_time", "value_code")
            .drop_duplicates(),
            brief="the ECOG observations of a tumor and date have the same value",
        )
        .col_vals_not_null(
            "value_code",
            pre=where(is_reported_death()),
            brief="the death observation contains the ICD-10 code "
            "of the cause of death",
        )
        .col_vals_not_null(
            "death_tumor_related_code",
            pre=where(is_reported_death()),
            brief="the death observation states whether the death was tumor-related",
        )
        .col_vals_in_set(
            "death_tumor_related_code",
            [TOD.J.code, TOD.N.code],
            pre=where(is_reported_death()),
            brief="whether the death was tumor-related is known, not 'U'",
        )
        .rows_distinct(
            # the value is the location of the metastasis
            ["patient_key", "effective_date_time", "value_code"],
            pre=lambda df: df.filter(
                is_profile(PROFILES.MII_PR_ONKO_FERNMETASTASEN)
            ).dropna(subset=["patient_key", "effective_date_time", "value_code"]),
            brief="there are no duplicate Fernmetastasen "
            "(same patient, date and location)",
        )
    )
    v = no_duplicates(
        v,
        [
            "focus_key",
            "effective_date_time",
            "profile",
            "tnm_prefix",
            "is_y_or_r",
        ],
        "value_code",
        "the TNM classifications of a tumor and date have the same T, N and M "
        "(per c/p prefix, y- and r-classifications separately)",
        required=["focus_key", "effective_date_time", "value_code"],
        condition=is_profile(
            PROFILES.MII_PR_ONKO_TNM_T_KATEGORIE,
            PROFILES.MII_PR_ONKO_TNM_N_KATEGORIE,
            PROFILES.MII_PR_ONKO_TNM_M_KATEGORIE,
        ),
    )
    return values(v)


def values(v: pb.Validate) -> pb.Validate:
    quantity = F.col("value_quantity")
    for profile, description, minimum in [
        (PROFILES.MII_PR_ONKO_PROSTATE_PSA, "PSA", 0),
        (PROFILES.MII_PR_ONKO_MELANOM_BRESLOW_TIEFE, "the Breslow depth", None),
        # 0 e.g. for the size of a DCIS component that does not exist
        (PROFILES.MII_PR_ONKO_TUMORGROESSE, "the tumor size", 0),
    ]:
        has_value = is_profile(profile) & quantity.isNotNull()
        positive = quantity > 0 if minimum is None else quantity >= minimum
        sign = "> 0" if minimum is None else f">= {minimum}"
        v = rule(v, has_value, positive, f"{description} is {sign}")
    counts = [
        PROFILES.MII_PR_ONKO_ANZAHL_UNTERSUCHTE_LYMPHKNOTEN,
        PROFILES.MII_PR_ONKO_ANZAHL_BEFALLENE_LYMPHKNOTEN,
        PROFILES.MII_PR_ONKO_ANZAHL_UNTERSUCHTE_SENTINEL_LYMPHKNOTEN,
        PROFILES.MII_PR_ONKO_ANZAHL_BEFALLENE_SENTINEL_LYMPHKNOTEN,
        PROFILES.MII_PR_ONKO_PROSTATE_ANZAHL_STANZEN,
        PROFILES.MII_PR_ONKO_PROSTATE_ANZAHL_POSITIVE_STANZEN,
    ]
    count = F.coalesce(quantity, F.col("value_integer").cast("double"))
    return rule(
        v,
        is_profile(*counts),
        count >= 0,
        "the numbers of lymph nodes and prostate biopsy cores are set and >= 0",
    )


def findings(v: pb.Validate) -> pb.Validate:
    def not_more(positive: str, total: str, description: str):
        return rule(
            v,
            F.col(positive).isNotNull() & F.col(total).isNotNull(),
            F.col(positive) <= F.col(total),
            description,
        )

    v = not_more(
        "lymph_nodes_positive",
        "lymph_nodes_examined",
        "positive lymph nodes <= examined lymph nodes",
    )
    v = not_more(
        "sentinel_nodes_positive",
        "sentinel_nodes_examined",
        "positive sentinel lymph nodes <= examined sentinel lymph nodes",
    )
    v = not_more(
        "cores_positive",
        "cores_total",
        "positive prostate biopsy cores <= all prostate biopsy cores",
    )
    pn = F.col("pn_category")
    v = rule(
        v,
        pn.rlike("^N[0-3]") & F.col("any_nodes_positive").isNotNull(),
        (F.col("any_nodes_positive") == 0) == pn.rlike("^N0"),
        "pN0 if and only if no (sentinel) lymph node of the same date is positive",
    )
    grade_groups = F.create_map(
        *(F.lit(x) for item in GLEASON_GRADE_GROUPS.items() for x in item)
    )
    patterns = F.concat_ws(
        "+", F.col("gleason_primary").cast("string"), F.col("gleason_secondary")
    )
    return rule(
        v,
        F.col("gleason_primary").isNotNull()
        & F.col("gleason_secondary").isNotNull()
        & F.col("gleason_grade_group_code").isNotNull(),
        F.col("gleason_grade_group_code") == F.element_at(grade_groups, patterns),
        "the ISUP grade group matches the primary and secondary Gleason pattern "
        "of the same date",
    )


def procedures(v: pb.Validate) -> pb.Validate:
    v = unique(v, "procedure_key", "Procedure")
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
    v = in_date_range(v, "performed_period_end", "performedPeriod.end")
    v = not_before(
        v,
        "performed_period_end",
        "performed_period_start",
        "performedPeriod.end >= performedPeriod.start",
    )
    v = not_before(
        v,
        "deceased_date_time",
        "performed_period_end",
        "deceased date >= performedPeriod.end",
    )
    v = no_duplicates(
        v,
        [
            "reason_condition_key",
            "profile",
            "ops_code",
            "therapy_type",
            "performed_start",
        ],
        "procedure_key",
        "a therapy is only recorded once (procedures for the same tumor with the "
        "same OPS code, therapy type and date)",
        required=["reason_condition_key", "ops_code", "performed_start"],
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
    v = unique(v, "medication_statement_key", "MedicationStatement")
    v = in_date_range(v, "effective_period_start", "effectivePeriod.start")
    v = not_before(
        v,
        "effective_period_start",
        "birth_date",
        "effectivePeriod.start >= date of birth",
    )
    v = not_before(
        v,
        "deceased_date_time",
        "effective_period_start",
        "deceased date >= effectivePeriod.start",
    )
    v = in_date_range(v, "effective_period_end", "effectivePeriod.end")
    v = not_before(
        v,
        "effective_period_end",
        "effective_period_start",
        "effectivePeriod.end >= effectivePeriod.start",
    )
    v = no_duplicates(
        v,
        ["reason_condition_key", "atc_code", "effective_period_start"],
        "medication_statement_key",
        "a medication is only recorded once (for the same tumor with the same ATC "
        "code and start)",
        required=["reason_condition_key", "atc_code", "effective_period_start"],
    )
    return v.col_vals_not_null(
        "atc_code",
        thresholds=warn_from(0.1),
        brief="the medication has an ATC code (warns from 10 % without)",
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


def conditions_with_medications(v: pb.Validate) -> pb.Validate:
    atc = F.col("atc_code")
    v = not_before(
        v,
        "effective_period_start",
        "asserted_date",
        "medication start >= date of the diagnosis it treats",
    )
    return rule(
        v,
        (F.col("icd_category") == "C50") & F.col("hormone_receptor_negative"),
        ~F.coalesce(atc.rlike("^L02"), F.lit(False)),
        "estrogen and progesterone receptor negative breast cancer is not "
        "treated with endocrine therapy (L02)",
    )


def references(v: pb.Validate) -> pb.Validate:
    # one step per element, which is why the elements are read from the data
    elements = v.data.select("source_type", "element").distinct().collect()
    for resource, element in sorted(elements):
        v = v.col_vals_expr(
            F.col("target_exists"),
            pre=where(
                (F.col("source_type") == resource) & (F.col("element") == element)
            ),
            brief=f"{resource}.{element} references an existing resource",
        )
    return v


VALIDATIONS = {
    "patients": patients,
    "conditions": conditions,
    "observations": observations,
    "findings": findings,
    "procedures": procedures,
    "medication_statements": medication_statements,
    "conditions_with_procedures": conditions_with_procedures,
    "conditions_with_medications": conditions_with_medications,
    "references": references,
}
