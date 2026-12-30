package io.github.bzkf.obdstofhir.mapper;

import io.github.bzkf.obdstofhir.FhirProperties;
import io.github.dizuker.tofhir.IdUtils;
import java.time.Instant;
import java.util.Date;
import java.util.List;
import org.hl7.fhir.r4.model.CodeableConcept;
import org.hl7.fhir.r4.model.Coding;
import org.hl7.fhir.r4.model.DateTimeType;
import org.hl7.fhir.r4.model.Identifier;
import org.hl7.fhir.r4.model.Provenance;
import org.hl7.fhir.r4.model.Provenance.ProvenanceEntityRole;
import org.hl7.fhir.r4.model.Reference;
import org.hl7.fhir.r4.model.codesystems.ProvenanceAgentType;
import org.hl7.fhir.r4.model.codesystems.V3DataOperation;
import org.hl7.fhir.r4.model.codesystems.V3ParticipationType;
import org.jspecify.annotations.NonNull;
import org.springframework.stereotype.Service;

@Service
public class ProvenanceMapper extends ObdsToFhirMapper {

  private final DeviceMapper deviceMapper;

  public ProvenanceMapper(FhirProperties fhirProperties, DeviceMapper deviceMapper) {
    super(fhirProperties);
    this.deviceMapper = deviceMapper;
  }

  public Provenance map(@NonNull List<Reference> targets, @NonNull String meldungId) {
    var device = deviceMapper.map();
    var deviceIdentifier = device.getIdentifierFirstRep();

    var provenance = new Provenance();
    var identifier =
        new Identifier()
            .setSystem(fhirProperties.getSystems().getIdentifiers().getProvenanceId())
            .setValue(slugifier.slugify(deviceIdentifier.getValue() + "-" + meldungId));
    // weirdly, the Provenance resource does not have an identifier element,
    // we still create it to compute the Provenance.id.
    provenance.setId(IdUtils.fromIdentifier(identifier));

    provenance.setTarget(targets);
    provenance.setOccurred(new DateTimeType(Date.from(Instant.now())));
    provenance.setRecorded(Date.from(Instant.now()));

    provenance
        .addAgent()
        .setType(
            concept(
                ProvenanceAgentType.ASSEMBLER.getSystem(),
                ProvenanceAgentType.ASSEMBLER.toCode(),
                ProvenanceAgentType.ASSEMBLER.getDisplay()))
        .addRole(
            concept(
                V3ParticipationType.AUT.getSystem(),
                V3ParticipationType.AUT.toCode(),
                V3ParticipationType.AUT.getDisplay()))
        .setWho(
            new Reference()
                .setIdentifier(deviceIdentifier)
                .setDisplay("oBDS-to-FHIR v" + device.getVersionFirstRep().getValue()));

    provenance.setActivity(
        concept(
            V3DataOperation.CREATE.getSystem(),
            V3DataOperation.CREATE.toCode(),
            V3DataOperation.CREATE.getDisplay()));

    provenance
        .addEntity()
        .setRole(ProvenanceEntityRole.SOURCE)
        .setWhat(
            new Reference()
                .setIdentifier(
                    new Identifier()
                        .setSystem(fhirProperties.getSystems().getIdentifiers().getObdsMeldungId())
                        .setValue(meldungId)));
    return provenance;
  }

  // the generated code system enums share no common interface
  private static CodeableConcept concept(String system, String code, String display) {
    return new CodeableConcept(new Coding(system, code, display));
  }
}
