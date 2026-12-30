package io.github.bzkf.obdstofhir;

import static org.assertj.core.api.Assertions.assertThat;

import io.github.dizuker.tofhir.FhirSystems;
import io.github.dizuker.tofhir.config.ToFhirProperties;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.boot.test.context.SpringBootTest;

@SpringBootTest(
    classes = FhirProperties.class,
    properties = "fhir.systems.ucum=http://example.com/ucum")
@EnableConfigurationProperties
class FhirPropertiesTest {

  @Autowired private FhirProperties sut;

  @Test
  void systems_shouldHaveTheApplicationSpecificAndTheInheritedOnes() {
    var systems = sut.getSystems();

    assertThat(systems.getIcd10who()).isEqualTo("http://hl7.org/fhir/sid/icd-10");
    assertThat(systems.icd10gm()).isEqualTo(FhirSystems.ICD10GM);
    // the inherited ones can still be configured
    assertThat(systems.ucum()).isEqualTo("http://example.com/ucum");
    // to-fhir has to see the same ones
    assertThat(((ToFhirProperties) sut).systems()).isSameAs(systems);
  }
}
