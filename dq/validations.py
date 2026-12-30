"""pointblank validations, one per table in tables.Tables.

Only checks what validating against the FHIR profiles doesn't: no required
bindings, fixed units, etc."""

import pointblank as pb
from pyspark.sql import DataFrame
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
NO_TNM_ICD = "^(C7[0-2]|C7[7-9]|C[89]|D[1-4])"

# ICD-10-GM codes of tumors, as causes of death. Includes the benign CNS tumors
# (D32, D33, D35.2-D35.4) and those of uncertain behaviour (D37-D48).
TUMOR_ICD = "^(C|D0|D3[23]|D35[.][2-4]|D3[7-9]|D4[0-8])"
MALE_ONLY_ICD = "^(C6[0-3]|D07[.][4-6]|D40)"
FEMALE_ONLY_ICD = "^(C5[1-8]|D06|D07[.][0-3]|D39)"
# organs with a left and a right side, and organs without (incl. haematological)
PAIRED_ORGAN_ICD = "^(C34|C50|C56|C62|C6[4-6]|C69|C74)"
UNPAIRED_ORGAN_ICD = "^(C1[5-9]|C2[0-2]|C25|C5[34]|C61|C67|C8[1-9]|C9[0-6])"
# ICD-10 categories that equal the ICD-O-3 topography category. Not melanoma and
# skin (C43, C44), mesothelioma (C45), Kaposi (C46) and lymphoma/leukaemia.
SAME_AS_TOPOGRAPHY_ICD = "^C([0-3][0-9]|4[0-1]|4[7-9]|[56][0-9]|7[0-6])"
SKIN_TOPOGRAPHY = "^(C44|C51|C60|C63)"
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


def in_date_range(v: pb.Validate, column: str, description: str) -> pb.Validate:
    return v.col_vals_sql(
        f"{column} BETWEEN DATE'1900-01-01' AND current_date()",
        na_pass=True,
        brief=f"{description} is between 1900-01-01 and today",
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
    condition: str = "true",
) -> pb.Validate:
    """At most one resource per combination of the columns `same`, ignoring rows
    without a value in `required`. The failing rows list the resources."""

    def pre(df: DataFrame) -> DataFrame:
        return (
            df.filter(condition)
            .dropna(subset=required)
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


# SQL conditions. Conditional checks are written as "if(condition, check, true)": rows
# not matching the condition pass, and a check that is null fails. This is used instead
# of `pre=` where the condition may match no rows, which is an error in pointblank.
#
# Write conditions in SQL, not as Python functions: pointblank finds a step in earlier
# runs by a key made from them, and functions with different conditions share a key.
IS_PRIMARY_TUMOR = f"profile = '{PROFILES.MII_PR_ONKO_DIAGNOSE_PRIMAERTUMOR}'"
IS_ECOG = f"profile = '{PROFILES.MII_PR_ONKO_ALLGEMEINER_LEISTUNGSZUSTAND_ECOG}'"
# not from the Onkostar patient table, which only has the date of death
IS_REPORTED_DEATH = (
    f"profile = '{PROFILES.MII_PR_ONKO_TOD}' AND NOT is_from_patient_table"
)
HAS_DEATH_OBSERVATION = "death_observation_count > 0"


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
    tumor_cause = f"exists(death_causes, cause -> cause RLIKE '{TUMOR_ICD}')"
    tumor_related = f"array_contains(death_tumor_related, '{TOD.J.code}')"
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
    v = v.col_vals_sql(
        f"if({tumor_related} AND death_cause_count > 0, {tumor_cause}, true)",
        brief="if the death was tumor-related ('J'), a cause of death is a tumor "
        "(C, D00-D09, D32, D33, D35.2-D35.4, D37-D48)",
    )
    v = v.col_vals_sql(
        f"if({tumor_cause}, {tumor_related}, true)",
        brief="if a cause of death is a tumor, the death was tumor-related ('J')",
    )
    return v.col_vals_sql(
        "is_deceased",
        pre=pb.where(HAS_DEATH_OBSERVATION),
        brief="if there is a death observation, Patient.deceased[x] is set",
    ).col_vals_not_null(
        "deceased_date_time",
        pre=pb.where(HAS_DEATH_OBSERVATION),
        brief="if there is a death observation, Patient.deceasedDateTime is set",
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
        condition=IS_PRIMARY_TUMOR,
    )
    # not the recorded date: reports may arrive after the death
    v = not_before(
        v, "deceased_date_time", "asserted_date", "asserted date <= deceased date"
    )
    v = v.col_vals_sql(
        f"if(gender = 'male', NOT icd_code RLIKE '{FEMALE_ONLY_ICD}', true)",
        brief="male patients have no diagnosis of the female genital organs "
        "(C51-C58, D06, D07.0-D07.3, D39)",
    )
    v = v.col_vals_sql(
        f"if(gender = 'female', NOT icd_code RLIKE '{MALE_ONLY_ICD}', true)",
        brief="female patients have no diagnosis of the male genital organs "
        "(C60-C63, D07.4-D07.6, D40)",
    )
    return completeness(histology(side_and_topography(v)))


def completeness(v: pb.Validate) -> pb.Validate:
    def tumors(df: DataFrame) -> DataFrame:
        # one row per tumor, not per version of the resource
        return (
            df.filter(IS_PRIMARY_TUMOR)
            .select(
                "condition_key", "icd_code", "has_histology", "has_tnm", "has_therapy"
            )
            .drop_duplicates()
        )

    return (
        v.col_vals_sql(
            "has_histology",
            pre=tumors,
            thresholds=warn_from(0.1),
            brief="primary tumors have a histology (warns from 10 % without)",
        )
        .col_vals_sql(
            "has_tnm",
            pre=lambda df: tumors(df).filter(f"NOT icd_code RLIKE '{NO_TNM_ICD}'"),
            thresholds=warn_from(0.2),
            brief="primary tumors have a TNM classification, except for entities "
            "without TNM (warns from 20 % without)",
        )
        .col_vals_sql(
            "has_therapy",
            pre=tumors,
            thresholds=warn_from(0.2),
            brief="primary tumors have an operation, radiotherapy or systemic "
            "therapy (warns from 20 % without)",
        )
    )


def side_and_topography(v: pb.Validate) -> pb.Validate:
    v = v.col_vals_sql(
        f"if({IS_PRIMARY_TUMOR} AND icd_code RLIKE '{PAIRED_ORGAN_ICD}', "
        f"side_code IN ('{SIDE.L.code}', '{SIDE.R.code}', '{SIDE.B.code}'), true)",
        brief="primary tumors of paired organs (C34, C50, C56, C62, C64-C66, C69, C74) "
        "are left, right or both (Seitenlokalisation L, R or B)",
    )
    v = v.col_vals_sql(
        f"if({IS_PRIMARY_TUMOR} AND icd_code RLIKE '{UNPAIRED_ORGAN_ICD}', "
        f"side_code IN ('{SIDE.T.code}', '{SIDE.M.code}'), true)",
        brief="primary tumors of unpaired organs (C15-C22, C25, C53, C54, C61, C67, "
        "C81-C96) have no side (Seitenlokalisation T or M)",
    )
    v = v.col_vals_sql(
        f"if({IS_PRIMARY_TUMOR} AND icd_code RLIKE '{SAME_AS_TOPOGRAPHY_ICD}' "
        "AND topography_code IS NOT NULL, "
        "substring(topography_code, 1, 3) = icd_category, true)",
        brief="the ICD-O-3 topography is in the ICD-10 category of the primary tumor "
        "(C00-C41, C47-C76)",
    )
    return v.col_vals_sql(
        f"if({IS_PRIMARY_TUMOR} AND icd_code RLIKE '^C4[34]' "
        "AND topography_code IS NOT NULL, "
        f"topography_code RLIKE '{SKIN_TOPOGRAPHY}', true)",
        brief="the topography of melanoma and skin tumors (C43, C44) is skin "
        "(C44, C51, C60, C63)",
    )


def histology(v: pb.Validate) -> pb.Validate:
    v = v.col_vals_sql(
        "if(icd_code RLIKE '^C' AND size(histology_behaviours) > 0, "
        "arrays_overlap(histology_behaviours, array('3', '6', '9')), true)",
        brief="a malignant tumor (C) has a malignant histology (ICD-O-3 behaviour "
        "/3, /6 or /9)",
    )
    v = v.col_vals_sql(
        "if(icd_code RLIKE '^D0' AND size(histology_behaviours) > 0, "
        "forall(histology_behaviours, behaviour -> behaviour = '2'), true)",
        brief="all histologies of an in-situ tumor (D00-D09) are in situ "
        "(ICD-O-3 behaviour /2)",
    )
    v = v.col_vals_sql(
        "if(only_tis, icd_code RLIKE '^D0', true)",
        brief="a tumor only ever classified as Tis is in situ (D00-D09). Excludes "
        "Tis(Paget) and y- and r-classifications",
    )
    v = v.col_vals_sql(
        "if(has_m1, has_fernmetastasen, true)",
        brief="a tumor classified as M1 has a Fernmetastasen observation",
    )
    return v.col_vals_sql(
        "if(has_fernmetastasen, has_m1, true)",
        brief="a tumor with a Fernmetastasen observation is classified as M1 "
        "(may be correct for metastases found during follow-up)",
        thresholds=WARN_ONLY,
    )


def observations(v: pb.Validate) -> pb.Validate:
    v = unique(v, "observation_key", "Observation")
    v = (
        v.col_vals_not_null(
            ["code_system", "code"],
            pre=pb.where(
                f"profile != '{PROFILES.MII_PR_ONKO_WEITERE_KLASSIFIKATIONEN}'"
            ),
            brief="Observation.{col} is set, except for Weitere Klassifikationen",
        )
        .col_vals_not_null(
            "effective_date_time",
            pre=pb.where(
                f"NOT (profile <=> '{PROFILES.MII_PR_ONKO_STUDIENTEILNAHME}' "
                f"AND value_code <=> '{STUDIENTEILNAHME.N.code}')"
            ),
            brief="Observation.effectiveDateTime is set, "
            "except for Studienteilnahme with value 'N'",
        )
        .col_vals_not_null(
            "focus_key",
            pre=pb.where("NOT is_from_patient_table"),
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
            pre=lambda df: df.filter(IS_ECOG)
            .select("focus_key", "effective_date_time", "observation_key")
            .drop_duplicates(),
            brief="there is only one ECOG observation per tumor and date",
        )
        .rows_distinct(
            ["focus_key", "effective_date_time"],
            pre=lambda df: df.filter(IS_ECOG)
            .select("focus_key", "effective_date_time", "value_code")
            .drop_duplicates(),
            brief="the ECOG observations of a tumor and date have the same value",
        )
        .col_vals_not_null(
            "value_code",
            pre=pb.where(IS_REPORTED_DEATH),
            brief="the death observation contains the ICD-10 code "
            "of the cause of death",
        )
        .col_vals_not_null(
            "death_tumor_related_code",
            pre=pb.where(IS_REPORTED_DEATH),
            brief="the death observation states whether the death was tumor-related",
        )
        .col_vals_in_set(
            "death_tumor_related_code",
            [TOD.J.code, TOD.N.code],
            pre=pb.where(IS_REPORTED_DEATH),
            brief="whether the death was tumor-related is known, not 'U'",
        )
        .rows_distinct(
            # the value is the location of the metastasis
            ["patient_key", "effective_date_time", "value_code"],
            pre=lambda df: df.filter(
                f"profile = '{PROFILES.MII_PR_ONKO_FERNMETASTASEN}'"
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
        condition=f"profile IN ('{PROFILES.MII_PR_ONKO_TNM_T_KATEGORIE}', "
        f"'{PROFILES.MII_PR_ONKO_TNM_N_KATEGORIE}', "
        f"'{PROFILES.MII_PR_ONKO_TNM_M_KATEGORIE}')",
    )
    return values(v)


def values(v: pb.Validate) -> pb.Validate:
    for profile, description, limit in [
        (PROFILES.MII_PR_ONKO_PROSTATE_PSA, "PSA", ">= 0"),
        (PROFILES.MII_PR_ONKO_MELANOM_BRESLOW_TIEFE, "the Breslow depth", "> 0"),
        # 0 e.g. for the size of a DCIS component that does not exist
        (PROFILES.MII_PR_ONKO_TUMORGROESSE, "the tumor size", ">= 0"),
    ]:
        v = v.col_vals_sql(
            f"if(profile = '{profile}' AND value_quantity IS NOT NULL, "
            f"value_quantity {limit}, true)",
            brief=f"{description} is {limit}",
        )
    counts = ", ".join(
        f"'{profile}'"
        for profile in [
            PROFILES.MII_PR_ONKO_ANZAHL_UNTERSUCHTE_LYMPHKNOTEN,
            PROFILES.MII_PR_ONKO_ANZAHL_BEFALLENE_LYMPHKNOTEN,
            PROFILES.MII_PR_ONKO_ANZAHL_UNTERSUCHTE_SENTINEL_LYMPHKNOTEN,
            PROFILES.MII_PR_ONKO_ANZAHL_BEFALLENE_SENTINEL_LYMPHKNOTEN,
            PROFILES.MII_PR_ONKO_PROSTATE_ANZAHL_STANZEN,
            PROFILES.MII_PR_ONKO_PROSTATE_ANZAHL_POSITIVE_STANZEN,
        ]
    )
    return v.col_vals_sql(
        f"if(profile IN ({counts}), "
        "coalesce(value_quantity, CAST(value_integer AS DOUBLE)) >= 0, true)",
        brief="the numbers of lymph nodes and prostate biopsy cores are set and >= 0",
    )


def findings(v: pb.Validate) -> pb.Validate:
    for positive, total, description in [
        ("lymph_nodes_positive", "lymph_nodes_examined", "lymph nodes"),
        (
            "sentinel_nodes_positive",
            "sentinel_nodes_examined",
            "sentinel lymph nodes",
        ),
        ("cores_positive", "cores_total", "prostate biopsy cores"),
    ]:
        v = v.col_vals_sql(
            f"{positive} <= {total}",
            na_pass=True,
            brief=f"positive {description} <= examined {description}",
        )
    v = v.col_vals_sql(
        "if(pn_category RLIKE '^N[0-3]' AND any_nodes_positive IS NOT NULL, "
        "(any_nodes_positive = 0) = (pn_category RLIKE '^N0'), true)",
        brief="pN0 if and only if no (sentinel) lymph node of the same date is "
        "positive",
    )
    grade_groups = ", ".join(f"'{k}', '{v}'" for k, v in GLEASON_GRADE_GROUPS.items())
    return v.col_vals_sql(
        "if(gleason_primary IS NOT NULL AND gleason_secondary IS NOT NULL "
        "AND gleason_grade_group_code IS NOT NULL, "
        f"gleason_grade_group_code = element_at(map({grade_groups}), "
        "concat(gleason_primary, '+', gleason_secondary)), true)",
        brief="the ISUP grade group matches the primary and secondary Gleason "
        "pattern of the same date",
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
        pre=pb.where("gender = 'male'"),
        brief="male patients have no OPS 5-65 to 5-71 "
        "(operations on the female genital organs)",
    ).col_vals_regex(
        "ops_code",
        pattern=r"^5-6[0-4]",
        inverse=True,
        na_pass=True,
        pre=pb.where("gender = 'female'"),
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
        pre=pb.where("gender = 'male' AND icd_category != 'C50'"),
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
        pre=pb.where(
            f"condition_profile = '{PROFILES.MII_PR_ONKO_DIAGNOSE_PRIMAERTUMOR}' "
            f"AND procedure_profile = '{PROFILES.MII_PR_ONKO_OPERATION}'"
        ),
    )


def conditions_with_medications(v: pb.Validate) -> pb.Validate:
    v = not_before(
        v,
        "effective_period_start",
        "asserted_date",
        "medication start >= date of the diagnosis it treats",
    )
    return v.col_vals_sql(
        "if(icd_category = 'C50' AND hormone_receptor_negative, "
        "NOT coalesce(atc_code RLIKE '^L02', false), true)",
        brief="estrogen and progesterone receptor negative breast cancer is not "
        "treated with endocrine therapy (L02)",
    )


def references(v: pb.Validate) -> pb.Validate:
    # one step per element, which is why the elements are read from the data
    elements = v.data.select("source_type", "element").distinct().collect()
    for resource, element in sorted(elements):
        v = v.col_vals_sql(
            "target_exists",
            pre=pb.where(f"source_type = '{resource}' AND element = '{element}'"),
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
