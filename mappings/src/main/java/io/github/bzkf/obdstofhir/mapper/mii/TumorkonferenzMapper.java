package io.github.bzkf.obdstofhir.mapper.mii;

import de.basisdatensatz.obds.v3.JNU;
import de.basisdatensatz.obds.v3.TumorkonferenzTyp;
import de.medizininformatikinitiative.kerndatensatz.onkologie.Onkologie;
import io.github.bzkf.obdstofhir.FhirProperties;
import io.github.bzkf.obdstofhir.mapper.ObdsToFhirMapper;
import io.github.dizuker.tofhir.FhirExtensions.DataAbsentReason;
import java.util.ArrayList;
import org.hl7.fhir.r4.model.*;
import org.jspecify.annotations.NonNull;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;
import org.springframework.util.StringUtils;

@Service
public class TumorkonferenzMapper extends ObdsToFhirMapper {

  private static final Logger LOG = LoggerFactory.getLogger(TumorkonferenzMapper.class);

  public TumorkonferenzMapper(FhirProperties fhirProperties) {
    super(fhirProperties);
  }

  public CarePlan map(
      @NonNull TumorkonferenzTyp tk,
      @NonNull Reference patient,
      Reference primaerDiagnose,
      @NonNull String meldungsId) {

    verifyReference(patient, ResourceType.Patient);
    verifyReference(primaerDiagnose, ResourceType.Condition);

    var identifierValue = tk.getTumorkonferenzID();
    if (!StringUtils.hasText(identifierValue)) {
      LOG.debug(
          "Tumorkonferenz_ID is unset. Defaulting to Meldung_ID as the identifier for the CarePlan.");
      identifierValue = meldungsId;
    }

    CarePlan carePlan = new CarePlan();
    // Meta
    carePlan.getMeta().addProfile(Onkologie.Profiles.miiPrOnkoTumorkonferenz());
    setIdentifierAndId(
        carePlan,
        fhirProperties.getSystems().getIdentifiers().getTumorkonferenzCarePlanId(),
        "Tumorkonferenz-" + identifierValue);
    // Status
    if (tk.getMeldeanlass().equals(TumorkonferenzTyp.Meldeanlass.BEHANDLUNGSENDE)) {
      carePlan.setStatus(CarePlan.CarePlanStatus.COMPLETED);
    } else {
      carePlan.setStatus(CarePlan.CarePlanStatus.ACTIVE);
    }

    // intent
    carePlan.setIntent(CarePlan.CarePlanIntent.PLAN);

    // category 1..1
    var category = new CodeableConcept();
    if (tk.getTyp() != null) {
      category.addCoding(
          Onkologie.CodeSystems.MiiCsOnkoTherapieplanungTyp.fromValueOrThrow(tk.getTyp()).coding());
    } else {
      // the profile requires a coding with a system and code
      category
          .addCoding()
          .setSystem(Onkologie.CodeSystems.miiCsOnkoTherapieplanungTyp())
          .getCodeElement()
          .addExtension(DataAbsentReason.unknown());
    }

    carePlan.addCategory(category);

    // subject
    carePlan.setSubject(patient);
    // created is 1..1, but a completely estimated date (precision V) has no value
    carePlan.setCreatedElement(
        convertObdsDatumToDateTimeType(tk.getDatum()).orElseGet(ObdsToFhirMapper::absentDateTime));
    // addresses
    ArrayList<Reference> adresse = new ArrayList<>();
    adresse.add(primaerDiagnose);
    carePlan.setAddresses(adresse);

    // activity - detail
    // detail.code
    if (tk.getTherapieempfehlung() != null) {
      for (String typ :
          tk.getTherapieempfehlung().getMengeTypTherapieempfehlung().getTypTherapieempfehlung()) {
        CodeableConcept therapieEmpfehlungen =
            new CodeableConcept(
                Onkologie.CodeSystems.MiiCsOnkoTherapieTyp.fromValueOrThrow(typ).coding());

        CarePlan.CarePlanActivityDetailComponent cpadc =
            new CarePlan.CarePlanActivityDetailComponent();
        cpadc.setCode(therapieEmpfehlungen);
        // detail.Status
        CodeableConcept statusReason =
            new CodeableConcept(
                Onkologie.CodeSystems.MiiCsOnkoTherapieabweichung.fromValueOrThrow(
                        tk.getTherapieempfehlung().getAbweichungPatientenwunsch().value())
                    .coding());
        switch (tk.getTherapieempfehlung().getAbweichungPatientenwunsch()) {
          case JNU.J -> cpadc.setStatus(CarePlan.CarePlanActivityStatus.CANCELLED);
          case JNU.N -> {
            if (carePlan.getStatus() == CarePlan.CarePlanStatus.COMPLETED) {
              cpadc.setStatus(CarePlan.CarePlanActivityStatus.COMPLETED);
            } else if (carePlan.getStatus() == CarePlan.CarePlanStatus.ACTIVE) {
              cpadc.setStatus(CarePlan.CarePlanActivityStatus.INPROGRESS);
            }
          }
          case JNU.U -> cpadc.setStatus(CarePlan.CarePlanActivityStatus.UNKNOWN);
        }
        // detail.StatusReason
        cpadc.setStatusReason(statusReason);
        // add Activity.Detail
        carePlan.addActivity().setDetail(cpadc);
      }
    }
    return carePlan;
  }
}
