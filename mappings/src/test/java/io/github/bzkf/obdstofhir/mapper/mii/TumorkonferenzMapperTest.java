package io.github.bzkf.obdstofhir.mapper.mii;

import static org.assertj.core.api.Assertions.assertThat;

import de.basisdatensatz.obds.v3.DatumTagOderMonatOderJahrOderNichtGenauTyp.DatumsgenauigkeitTagOderMonatOderJahrOderNichtGenau;
import de.basisdatensatz.obds.v3.OBDS;
import de.basisdatensatz.obds.v3.TumorkonferenzTyp;
import io.github.bzkf.obdstofhir.FhirProperties;
import java.io.IOException;
import java.util.Objects;
import org.hl7.fhir.r4.model.*;
import org.jspecify.annotations.Nullable;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.junit.jupiter.params.provider.NullSource;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.boot.test.context.SpringBootTest;

@SpringBootTest(classes = {FhirProperties.class})
@EnableConfigurationProperties
class TumorkonferenzMapperTest extends MapperTest {
  private static TumorkonferenzMapper tmk;

  @BeforeAll
  static void beforeEach(@Autowired FhirProperties fhirProps) {
    tmk = new TumorkonferenzMapper(fhirProps);
  }

  @ParameterizedTest
  @CsvSource({
    "Testpatient_1.xml",
    "Testpatient_2.xml",
    "Testpatient_CLL.xml",
    "Testpatient_Prostata.xml",
    "Therapieempfehlung_Typ_Null.xml"
  })
  void map_withGivenObds_shouldCreateValidCarePlan(String sourceFile) throws IOException {
    final var resource = this.getClass().getClassLoader().getResource("obds3/" + sourceFile);
    assertThat(resource).isNotNull();

    final var obds = xmlMapper().readValue(resource.openStream(), OBDS.class);

    var obdsPatient = obds.getMengePatient().getPatient().getFirst();

    var subject = new Reference("Patient/any");
    var primaerdiagnose = new Reference("Condition/any");
    var tumorMeldung =
        obdsPatient.getMengeMeldung().getMeldung().stream()
            .map(m -> m.getTumorkonferenz())
            .filter(Objects::nonNull)
            .findFirst()
            .orElse(null);

    if (tumorMeldung != null) {
      var carePlan = tmk.map(tumorMeldung, subject, primaerdiagnose, "any-meldung");
      verify(carePlan, sourceFile);
    }
  }

  @Test
  void map_withCompletelyEstimatedDate_shouldSetCreatedAsAbsent() throws IOException {
    final var resource = this.getClass().getClassLoader().getResource("obds3/Testpatient_1.xml");
    assertThat(resource).isNotNull();

    final var obds = xmlMapper().readValue(resource.openStream(), OBDS.class);
    var tumorkonferenz =
        obds.getMengePatient().getPatient().getFirst().getMengeMeldung().getMeldung().stream()
            .map(m -> m.getTumorkonferenz())
            .filter(Objects::nonNull)
            .findFirst()
            .orElseThrow();
    tumorkonferenz
        .getDatum()
        .setDatumsgenauigkeit(DatumsgenauigkeitTagOderMonatOderJahrOderNichtGenau.V);

    var created =
        tmk.map(
                tumorkonferenz,
                new Reference("Patient/any"),
                new Reference("Condition/any"),
                "any-meldung")
            .getCreatedElement();

    assertThat(created.getValue()).isNull();
    assertThat(
            created
                .getExtensionByUrl("http://hl7.org/fhir/StructureDefinition/data-absent-reason")
                .getValue()
                .primitiveValue())
        .isEqualTo("unknown");
  }

  @ParameterizedTest
  @NullSource
  @ValueSource(strings = {"", " "})
  void map_withoutTumorkonferenzId_shouldUseTheMeldungIdAsIdentifier(
      @Nullable String tumorkonferenzId) {
    var tumorkonferenz = new TumorkonferenzTyp();
    tumorkonferenz.setTumorkonferenzID(tumorkonferenzId);
    tumorkonferenz.setMeldeanlass(TumorkonferenzTyp.Meldeanlass.BEHANDLUNGSBEGINN);

    var first =
        tmk.map(tumorkonferenz, new Reference("Patient/1"), new Reference("Condition/1"), "m1");
    var second =
        tmk.map(tumorkonferenz, new Reference("Patient/2"), new Reference("Condition/2"), "m2");

    assertThat(first.getIdentifierFirstRep().getValue()).isEqualTo("Tumorkonferenz-m1");
    assertThat(second.getId()).isNotEqualTo(first.getId());
  }
}
