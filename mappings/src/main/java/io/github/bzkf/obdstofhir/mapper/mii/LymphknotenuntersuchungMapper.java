package io.github.bzkf.obdstofhir.mapper.mii;

import de.basisdatensatz.obds.v3.*;
import de.medizininformatikinitiative.kerndatensatz.onkologie.Onkologie;
import io.github.bzkf.obdstofhir.FhirProperties;
import io.github.bzkf.obdstofhir.mapper.ObdsToFhirMapper;
import java.util.ArrayList;
import java.util.List;
import java.util.Objects;
import java.util.Optional;
import org.hl7.fhir.r4.model.*;
import org.hl7.fhir.r4.model.codesystems.ObservationCategory;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;
import org.springframework.util.StringUtils;

@Service
public class LymphknotenuntersuchungMapper extends ObdsToFhirMapper {

  private static final Logger LOG = LoggerFactory.getLogger(LymphknotenuntersuchungMapper.class);

  public LymphknotenuntersuchungMapper(FhirProperties fhirProperties) {
    super(fhirProperties);
  }

  public List<Observation> map(
      HistologieTyp histologie,
      Reference patient,
      Reference diagnosis,
      Reference specimen,
      String meldungsId) {
    Objects.requireNonNull(histologie, "HistologieTyp must not be null");
    verifyReference(patient, ResourceType.Patient);
    verifyReference(diagnosis, ResourceType.Condition);
    verifyReference(specimen, ResourceType.Specimen);

    var result = new ArrayList<Observation>();

    var effectiveDate = convertObdsDatumToDateTimeType(histologie.getTumorHistologiedatum());

    var identifierValueBase = histologie.getHistologieID();
    if (!StringUtils.hasText(identifierValueBase)) {
      LOG.debug(
          "Histologie_ID is unset. Defaulting to Meldung_ID as the identifier for the Histologie Specimen.");
      identifierValueBase = meldungsId;
    }

    if (histologie.getLKBefallen() != null) {
      result.add(
          createObservation(
              identifierValueBase + "-befallen",
              Onkologie.Profiles.miiPrOnkoAnzahlBefalleneLymphknoten(),
              loinc("21893-3", "Regional lymph nodes positive [#] Specimen"),
              snomed(
                  "443527007",
                  "Number of lymph nodes containing metastatic neoplasm in excised specimen (observable entity)"),
              effectiveDate,
              histologie.getLKBefallen().intValue(),
              patient,
              diagnosis,
              specimen));
    }

    if (histologie.getLKUntersucht() != null) {
      result.add(
          createObservation(
              identifierValueBase + "-untersucht",
              Onkologie.Profiles.miiPrOnkoAnzahlUntersuchteLymphknoten(),
              loinc("21894-1", "Regional lymph nodes examined [#] Specimen"),
              snomed(
                  "444025001",
                  "Number of lymph nodes examined by microscopy in excised specimen (observable entity)"),
              effectiveDate,
              histologie.getLKUntersucht().intValue(),
              patient,
              diagnosis,
              specimen));
    }

    if (histologie.getSentinelLKBefallen() != null) {
      result.add(
          createObservation(
              identifierValueBase + "-befallen-sentinel",
              Onkologie.Profiles.miiPrOnkoAnzahlBefalleneSentinelLymphknoten(),
              loinc("92832-5", "Sentinel lymph nodes with metastasis [#] in Cancer specimen"),
              snomed(
                  "1264491009",
                  "Number of sentinel lymph nodes containing metastatic neoplasm in excised specimen (observable entity)"),
              effectiveDate,
              histologie.getSentinelLKBefallen().intValue(),
              patient,
              diagnosis,
              specimen));
    }

    if (histologie.getSentinelLKUntersucht() != null) {
      result.add(
          createObservation(
              identifierValueBase + "-untersucht-sentinel",
              Onkologie.Profiles.miiPrOnkoAnzahlUntersuchteSentinelLymphknoten(),
              loinc(
                  "85347-3",
                  "Sentinel lymph nodes examined [#] in Cancer specimen by Light microscopy"),
              snomed(
                  "444411008",
                  "Number of sentinel lymph nodes examined by microscopy in excised tissue specimen (observable entity)"),
              effectiveDate,
              histologie.getSentinelLKUntersucht().intValue(),
              patient,
              diagnosis,
              specimen));
    }
    return result;
  }

  private Observation createObservation(
      String identifierValue,
      String profileUrl,
      Coding loincCode,
      Coding snomedCode,
      Optional<DateTimeType> effectiveDate,
      Integer valueQuantity,
      Reference patientReference,
      Reference diagnosisReference,
      Reference specimenReference) {
    Observation observation = new Observation();

    setIdentifierAndId(
        observation,
        fhirProperties.getSystems().getIdentifiers().getLymphknotenuntersuchungObservationId(),
        identifierValue);

    // Meta
    observation.getMeta().addProfile(profileUrl);

    // Status
    observation.setStatus(Observation.ObservationStatus.FINAL);

    // Category
    observation.addCategory(observationCategory(ObservationCategory.LABORATORY));

    // Code
    observation.setCode(new CodeableConcept().addCoding(loincCode).addCoding(snomedCode));

    // Subject
    observation.setSubject(patientReference);

    // focus
    observation.addFocus(diagnosisReference);

    // Effective Date
    effectiveDate.ifPresentOrElse(
        observation::setEffective,
        () -> {
          LOG.warn(
              "TumorHistologiedatum is unset. Setting data absent extension for Observation.effective.");
          observation.setEffective(absentDateTime());
        });

    observation.setSpecimen(specimenReference);

    // Value
    var quantity =
        new Quantity()
            .setCode("1")
            .setSystem(fhirProperties.getSystems().ucum())
            .setValue(valueQuantity)
            .setUnit("#");
    observation.setValue(quantity);

    return observation;
  }
}
