package io.github.bzkf.obdstofhir.mapper.mii;

import static org.assertj.core.api.Assertions.assertThat;

import de.basisdatensatz.obds.v3.OBDS;
import de.medizininformatikinitiative.kerndatensatz.onkologie.Onkologie;
import io.github.bzkf.obdstofhir.FhirProperties;
import java.io.IOException;
import org.hl7.fhir.r4.model.CodeableConcept;
import org.hl7.fhir.r4.model.Reference;
import org.jspecify.annotations.Nullable;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.boot.test.context.SpringBootTest;

@SpringBootTest(classes = {FhirProperties.class})
@EnableConfigurationProperties
class NebenwirkungMapperTest extends MapperTest {
  private static NebenwirkungMapper sut;

  @BeforeAll
  static void beforeAll(@Autowired FhirProperties fhirProps) {
    sut = new NebenwirkungMapper(fhirProps);
  }

  @ParameterizedTest
  @CsvSource({"Testpatient_1.xml", "Testpatient_2.xml", "Testpatient_3.xml"})
  void map_withGivenObds_shouldCreateValidAdverseEvent(String sourceFile) throws IOException {
    final var resource = this.getClass().getClassLoader().getResource("obds3/" + sourceFile);
    assertThat(resource).isNotNull();

    final var obds = xmlMapper().readValue(resource.openStream(), OBDS.class);
    var obdsPatient = obds.getMengePatient().getPatient().getFirst();
    var subject = new Reference("Patient/any");
    var suspectedEntity = new Reference("Procedure/any");
    var nebenwirkung =
        obdsPatient.getMengeMeldung().getMeldung().stream()
            .filter(m -> m.getSYST() != null)
            .findFirst()
            .get()
            .getSYST()
            .getNebenwirkungen();
    var sourceElementId = "SystId_01";

    final var list = sut.map(nebenwirkung, subject, suspectedEntity, sourceElementId);

    verifyAll(list, sourceFile);
  }

  @ParameterizedTest
  @CsvSource({
    "4,4",
    "4.03,4.03",
    "5.0,5.0",
    "6.0,Sonstige",
    "Sonstige,Sonstige",
    "Version 4,Sonstige",
    "'',Sonstige",
    ",Sonstige"
  })
  void map_withCtcaeVersion_shouldSetTheVersionExtension(
      @Nullable String version, String expectedCode) throws IOException {
    final var resource = this.getClass().getClassLoader().getResource("obds3/Testpatient_1.xml");
    final var obds = xmlMapper().readValue(resource.openStream(), OBDS.class);
    var nebenwirkungen =
        obds.getMengePatient().getPatient().getFirst().getMengeMeldung().getMeldung().stream()
            .filter(m -> m.getSYST() != null)
            .map(m -> m.getSYST().getNebenwirkungen())
            .filter(n -> n != null && n.getMengeNebenwirkung() != null)
            .findFirst()
            .orElseThrow();
    nebenwirkungen.getMengeNebenwirkung().getNebenwirkung().getFirst().setVersion(version);

    var adverseEvent =
        sut.map(nebenwirkungen, new Reference("Patient/any"), new Reference("Procedure/any"), "id")
            .getFirst();

    var versionConcept =
        (CodeableConcept)
            adverseEvent
                .getExtensionByUrl(Onkologie.Extensions.Urls.miiExOnkoNebenwirkungCtcaeVersion())
                .getValue();
    assertThat(versionConcept.getCodingFirstRep().getCode()).isEqualTo(expectedCode);
  }
}
