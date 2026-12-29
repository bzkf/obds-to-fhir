package io.github.bzkf.obdstofhir.mapper.mii;

import de.basisdatensatz.obds.v3.NebenwirkungTyp;
import de.medizininformatikinitiative.kerndatensatz.onkologie.Onkologie;
import de.medizininformatikinitiative.kerndatensatz.onkologie.Onkologie.CodeSystems.MiiCsOnkoNebenwirkungCtcaeVersion;
import io.github.bzkf.obdstofhir.FhirProperties;
import io.github.bzkf.obdstofhir.mapper.ObdsToFhirMapper;
import io.github.dizuker.tofhir.FhirExtensions.DataAbsentReason;
import java.util.ArrayList;
import java.util.List;
import java.util.Objects;
import org.hl7.fhir.r4.model.*;
import org.jspecify.annotations.Nullable;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;

@Service
public class NebenwirkungMapper extends ObdsToFhirMapper {

  private static final Logger LOG = LoggerFactory.getLogger(NebenwirkungMapper.class);

  public NebenwirkungMapper(FhirProperties fhirProperties) {
    super(fhirProperties);
  }

  public List<AdverseEvent> map(
      NebenwirkungTyp nebenwirkung,
      Reference patient,
      Reference suspectedEntity,
      String sourceElementId) {

    Objects.requireNonNull(nebenwirkung, "Nebenwirkung must not be null");
    Objects.requireNonNull(sourceElementId, "Source element id (SYST_ID, ST_ID) must not be null");
    verifyReference(patient, ResourceType.Patient);

    var result = new ArrayList<AdverseEvent>();
    if (nebenwirkung.getMengeNebenwirkung() != null) {
      result.addAll(createAdverseEvent(nebenwirkung, patient, suspectedEntity, sourceElementId));
    }
    if (nebenwirkung.getGradMaximal2OderUnbekannt() != null) {
      result.add(createAdverseEventMax2(nebenwirkung, patient, suspectedEntity, sourceElementId));
    }
    return result;
  }

  private List<AdverseEvent> createAdverseEvent(
      NebenwirkungTyp nebenwirkung,
      Reference patient,
      Reference suspectedEntity,
      String sourceElementId) {

    var adverseEvents = new ArrayList<AdverseEvent>();
    if (nebenwirkung.getMengeNebenwirkung() != null) {
      for (int i = 0; i < nebenwirkung.getMengeNebenwirkung().getNebenwirkung().size(); i++) {
        var adverseEvent = createAdverseEventBase(patient, suspectedEntity);
        setIdentifierAndId(
            adverseEvent,
            fhirProperties.getSystems().getIdentifiers().getNebenwirkungAdverseEventId(),
            "mii-pr-onko-nebenwirkung-" + sourceElementId + "-" + i);
        // event
        var code = new CodeableConcept();
        var nb = nebenwirkung.getMengeNebenwirkung().getNebenwirkung().get(i);
        if (nb.getArt().getMedDRACode() == null) {
          code.addExtension(DataAbsentReason.unknown());
          code.setText(nb.getArt().getBezeichnung());
        } else {
          code.addCoding(
              new Coding()
                  .setSystem(fhirProperties.getSystems().getMeddra())
                  .setCode(nb.getArt().getMedDRACode())
                  .setDisplay(nb.getArt().getBezeichnung()));
        }
        adverseEvent.setEvent(code);

        var ctcaeVersion = mapCtcaeVersion(nb.getVersion());
        adverseEvent.addExtension(
            Onkologie.Extensions.miiExOnkoNebenwirkungCtcaeVersion(ctcaeVersion));

        // seriousness
        var seriousness =
            new CodeableConcept()
                .addCoding(
                    Onkologie.CodeSystems.MiiCsOnkoNebenwirkungCtcaeGrad.fromValueOrThrow(
                            nb.getGrad())
                        .coding());
        adverseEvent.setSeriousness(seriousness);
        adverseEvents.add(adverseEvent);
      }
    }
    return adverseEvents;
  }

  /**
   * Versions the CodeSystem doesn't have are mapped to Sonstige: 6.0, which is new in oBDS 3.1.0,
   * but also missing or non-conformant ones, so that they don't prevent the report from being
   * mapped.
   */
  private static MiiCsOnkoNebenwirkungCtcaeVersion mapCtcaeVersion(@Nullable String version) {
    return MiiCsOnkoNebenwirkungCtcaeVersion.fromValue(version)
        .orElseGet(() -> {
          LOG.warn(
              "CTCAE version '{}' is not supported by the Onkologie module, using Sonstige.",
              version);
          return MiiCsOnkoNebenwirkungCtcaeVersion.SONSTIGE;
        });
  }

  private AdverseEvent createAdverseEventMax2(
      NebenwirkungTyp nebenwirkung,
      Reference patient,
      Reference suspectedEntity,
      String sourceElementId) {
    var adverseEvent = createAdverseEventBase(patient, suspectedEntity);
    setIdentifierAndId(
        adverseEvent,
        fhirProperties.getSystems().getIdentifiers().getNebenwirkungAdverseEventId(),
        "mii-pr-onko-nebenwirkung-" + sourceElementId + "-Grad-maximal-2-unbekannt");
    // event
    // If the element used to create the AdverseEvent is of type `Grad_maximal_2_unbekannt`,
    // we can't fill the event code with a MedDRA code or similar.
    var code = new CodeableConcept();
    code.addExtension(DataAbsentReason.notApplicable());
    adverseEvent.setEvent(code);

    // seriousness
    var seriousness =
        new CodeableConcept()
            .addCoding(
                Onkologie.CodeSystems.MiiCsOnkoNebenwirkungCtcaeGrad.fromValueOrThrow(
                        nebenwirkung.getGradMaximal2OderUnbekannt())
                    .coding());
    adverseEvent.setSeriousness(seriousness);
    return adverseEvent;
  }

  private AdverseEvent createAdverseEventBase(Reference patient, Reference suspectedEntity) {
    var adverseEvent = new AdverseEvent();
    adverseEvent.getMeta().addProfile(Onkologie.Profiles.miiPrOnkoNebenwirkungAdverseEvent());
    adverseEvent.setActuality(AdverseEvent.AdverseEventActuality.ACTUAL);
    adverseEvent.setSubject(patient);
    adverseEvent.addSuspectEntity(
        new AdverseEvent.AdverseEventSuspectEntityComponent(suspectedEntity));
    return adverseEvent;
  }
}
