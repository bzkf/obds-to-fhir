package io.github.bzkf.obdstofhir.mapper.mii;

import static org.apache.commons.lang3.StringUtils.normalizeSpace;

import de.basisdatensatz.obds.v3.SYSTTyp;
import de.basisdatensatz.obds.v3.SYSTTyp.Meldeanlass;
import de.basisdatensatz.obds.v3.SYSTTyp.MengeSubstanz;
import de.medizininformatikinitiative.kerndatensatz.medikation.Medikation;
import de.medizininformatikinitiative.kerndatensatz.onkologie.Onkologie;
import io.github.bzkf.obdstofhir.FhirProperties;
import io.github.bzkf.obdstofhir.SubstanzToAtcMapper;
import io.github.bzkf.obdstofhir.mapper.ObdsToFhirMapper;
import io.github.dizuker.tofhir.FhirExtensions.DataAbsentReason;
import io.github.dizuker.tofhir.IdUtils;
import io.github.dizuker.tofhir.ReferenceUtils;
import java.util.ArrayList;
import java.util.Collection;
import java.util.HashMap;
import java.util.List;
import org.apache.commons.lang3.Validate;
import org.hl7.fhir.r4.model.*;
import org.jspecify.annotations.NonNull;
import org.jspecify.annotations.Nullable;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.slf4j.MDC;
import org.springframework.stereotype.Service;
import org.springframework.util.StringUtils;

@Service
public class SystemischeTherapieMedicationStatementMapper extends ObdsToFhirMapper {
  public record SystemischeTherapieMappingResults(
      MedicationStatement medicationStatement, Medication medication) {}

  private static final Logger LOG =
      LoggerFactory.getLogger(SystemischeTherapieMedicationStatementMapper.class);

  private final SubstanzToAtcMapper substanzToAtcMapper;

  public SystemischeTherapieMedicationStatementMapper(
      FhirProperties fhirProperties, SubstanzToAtcMapper substanzToAtcMapper) {
    super(fhirProperties);

    this.substanzToAtcMapper = substanzToAtcMapper;
  }

  public List<SystemischeTherapieMappingResults> map(
      @NonNull SYSTTyp syst,
      @NonNull Reference patient,
      @NonNull Reference procedure,
      @NonNull Reference primaryConditionReference) {

    Validate.notBlank(syst.getSYSTID(), "Required SYST_ID is unset");
    verifyReference(patient, ResourceType.Patient);
    verifyReference(procedure, ResourceType.Procedure);
    verifyReference(primaryConditionReference, ResourceType.Condition);

    MDC.put("SYST_ID", syst.getSYSTID());

    // the condition reference is made from the patient_id + tumor_id so we can be
    // sure that the created resource is now unique per patient, tumor, systid
    var identifierBase =
        String.format(
            "%s-%s", primaryConditionReference.getReferenceElement().getIdPart(), syst.getSYSTID());

    var result = new ArrayList<SystemischeTherapieMappingResults>();

    var distinctSubstanzen = getDistinctSubstanzen(syst.getMengeSubstanz().getSubstanz());

    for (var substanz : distinctSubstanzen) {
      var systMedicationStatement = new MedicationStatement();
      systMedicationStatement
          .getMeta()
          .addProfile(Onkologie.Profiles.miiPrOnkoSystemischeTherapieMedikation());

      if ((substanz.getATC() == null || !StringUtils.hasText(substanz.getATC().getCode()))
          && !StringUtils.hasText(substanz.getBezeichnung())) {
        LOG.warn("Substanz in Systemische Therapie is missing ATC code or Bezeichnung.");
      }

      var substanzId = "";
      Coding atcCode = null;

      if (substanz.getATC() != null && StringUtils.hasText(substanz.getATC().getCode())) {
        substanzId = substanz.getATC().getCode();
        atcCode =
            // only use the ATC version from the oBDS message, never the configured default one
            createAtcCoding(substanz.getATC().getCode(), substanz.getATC().getVersion())
                .setUserSelected(true);
      } else {
        // previously, we overwrote substanzId with the ATC code if it was present in
        // the mapping, however this will also end up changing the resource ID, in
        // particular if we update the mapping table, then multiple MedicationStatements
        // would be
        // created
        // for the same Substanz (a new one with the ATC code as its identifier, the old
        // one
        // with just the Substanz).
        substanzId = substanz.getBezeichnung();

        atcCode = findAtcCoding(substanz.getBezeichnung());
      }

      var medication = createMedication(atcCode, substanz.getBezeichnung());
      systMedicationStatement.setMedication(
          ReferenceUtils.createReferenceTo(medication).setDisplay(substanz.getBezeichnung()));

      setIdentifierAndId(
          systMedicationStatement,
          fhirProperties
              .getSystems()
              .getIdentifiers()
              .getSystemischeTherapieMedicationStatementId(),
          identifierBase + "-" + substanzId);

      // Status
      var meldeanlass = syst.getMeldeanlass();
      var period = new Period();
      if (meldeanlass == Meldeanlass.BEHANDLUNGSENDE) {
        systMedicationStatement.setStatus(MedicationStatement.MedicationStatementStatus.COMPLETED);
      } else {
        systMedicationStatement.setStatus(MedicationStatement.MedicationStatementStatus.ACTIVE);
      }

      convertObdsDatumToDateTimeType(syst.getBeginn())
          .ifPresent(start -> period.setStart(start.getValue(), start.getPrecision()));
      convertObdsDatumToDateTimeType(syst.getEnde())
          .ifPresent(end -> period.setEnd(end.getValue(), end.getPrecision()));

      systMedicationStatement.setEffective(period);

      // Subject
      systMedicationStatement.setSubject(patient);

      // Part of
      systMedicationStatement.setPartOf(List.of(procedure));

      systMedicationStatement.addReasonReference(primaryConditionReference);

      result.add(new SystemischeTherapieMappingResults(systMedicationStatement, medication));
    }

    MDC.remove("SYST_ID");

    return result;
  }

  private @Nullable Coding findAtcCoding(@Nullable String bezeichnung) {
    if (!StringUtils.hasText(bezeichnung)) {
      return null;
    }

    var mappedCode = substanzToAtcMapper.getCode(bezeichnung);
    if (mappedCode.isEmpty()) {
      LOG.warn(
          "Substanz in Systemische Therapie with Bezeichnung '{}' could not be mapped to an ATC code.",
          bezeichnung);
      return null;
    }

    // the version is from the mapping file, or the configured one if the file has none
    var version = mappedCode.get().version();
    if (version == null) {
      version = fhirProperties.getCodings().atc().getVersion();
    }
    return createAtcCoding(mappedCode.get().code(), version).setUserSelected(false);
  }

  /**
   * Creates the Medication referenced by the MedicationStatement. Without an ATC code, it only has
   * the Bezeichnung as text: the profile doesn't require a coding.
   */
  private Medication createMedication(@Nullable Coding atcCode, @Nullable String bezeichnung) {
    var medication = new Medication();
    medication.getMeta().addProfile(Medikation.Profiles.miiPrMedikationMedication());

    var code = new CodeableConcept();
    String identifierValue;
    if (atcCode != null) {
      code.addCoding(atcCode).setText(bezeichnung);
      identifierValue = atcCode.getCode();
    } else if (StringUtils.hasText(bezeichnung)) {
      code.setText(bezeichnung);
      // the prefix makes sure that a Bezeichnung is never the same as an ATC code
      identifierValue = "Bezeichnung-" + normalizeSpace(bezeichnung);
    } else {
      code.addExtension(DataAbsentReason.unknown());
      identifierValue = "unknown";
    }
    medication.setCode(code);

    // not slugified, since different Bezeichnungen could then end up as the same Medication
    var identifier =
        new Identifier()
            .setSystem(
                fhirProperties.getSystems().getIdentifiers().getSystemischeTherapieMedicationId())
            .setValue(identifierValue);
    medication.addIdentifier(identifier);
    medication.setId(IdUtils.fromIdentifier(identifier));

    return medication;
  }

  private Coding createAtcCoding(String code, @Nullable String version) {
    var coding = fhirProperties.getCodings().atc().setCode(code);
    if (StringUtils.hasText(version)) {
      coding.setVersion(version);
    } else {
      // the Medication profile requires Medication.code.coding:atcClassDe.version (1..1)
      var absentVersion = new StringType();
      absentVersion.addExtension(DataAbsentReason.unknown());
      coding.setVersionElement(absentVersion);
    }
    return coding;
  }

  private static Collection<MengeSubstanz.Substanz> getDistinctSubstanzen(
      List<MengeSubstanz.Substanz> substanzen) {
    var substanzMap = new HashMap<String, MengeSubstanz.Substanz>();

    for (var substanz : substanzen) {
      String key;
      if (substanz.getATC() != null && StringUtils.hasText(substanz.getATC().getCode())) {
        key = substanz.getATC().getCode();
      } else {
        key = substanz.getBezeichnung();
      }

      if (!substanzMap.containsKey(key)) {
        substanzMap.put(key, substanz);
      } else {
        LOG.debug("Duplicate Substanz found with key: {}", key);

        if (substanz.getATC() != null && StringUtils.hasText(substanz.getATC().getCode())) {
          // note that version is a mandatory field in oBDS
          var version = substanz.getATC().getVersion();

          var existing = substanzMap.get(key);
          // getATC() should always return a non-null value, if not, then someone placed
          // an ATC-code as a Bezeichnung.
          var existingVersion = existing.getATC().getVersion();

          if (version == null || existingVersion == null) {
            LOG.error(
                "ATC version is missing when comparing duplicates. Defaulting to keeping the current one.");
            continue;
          }

          if (version.compareTo(existingVersion) > 0) {
            LOG.debug(
                "Duplicate Substanzen with ATC code {} found. Updating version {} over version {}.",
                key,
                version,
                existingVersion);
            substanzMap.put(key, substanz);
          }
        }
      }
    }

    return substanzMap.values();
  }
}
