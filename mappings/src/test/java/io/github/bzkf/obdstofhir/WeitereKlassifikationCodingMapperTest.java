package io.github.bzkf.obdstofhir;

import static org.assertj.core.api.Assertions.assertThat;

import io.github.dizuker.tofhir.FhirCodings;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Optional;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.test.util.ReflectionTestUtils;

class WeitereKlassifikationCodingMapperTest {
  private static final String SNOMED = "http://snomed.info/sct";

  @TempDir private Path tempDir;

  @Test
  void lookup_withDefaultMapping_shouldUseTheConfiguredSnomedVersion() throws IOException {
    var result = createSut(Optional.empty()).lookup("WHO-2021", "II").orElseThrow();

    var expected = FhirCodings.snomed().getVersion();
    assertThat(result.code().getVersion()).isEqualTo(expected);
    assertThat(result.value().orElseThrow().getVersion()).isEqualTo(expected);
  }

  @Test
  void lookup_withNonSnomedValue_shouldKeepItsVersion() throws IOException {
    var result = createSut(Optional.empty()).lookup("Binet", "C").orElseThrow();

    assertThat(result.value().orElseThrow().getVersion()).isEqualTo("3.0.0");
  }

  @Test
  void lookup_withExtraMapping_shouldOnlyDefaultTheVersionOfSnomedCodes() throws IOException {
    var file = tempDir.resolve("extra.csv");
    Files.writeString(
        file,
        """
        name;stadium;code_system;code_version;code_code;code_display;value_system;value_version;value_code;value_display
        Test;1;%s;custom;1;a;https://example.com;;2;b
        """
            .formatted(SNOMED));

    var result = createSut(Optional.of(file)).lookup("Test", "1").orElseThrow();

    assertThat(result.code().getVersion()).isEqualTo("custom");
    assertThat(result.value().orElseThrow().hasVersion()).isFalse();
  }

  private static WeitereKlassifikationCodingMapper createSut(Optional<Path> extraMappings)
      throws IOException {
    var sut = new WeitereKlassifikationCodingMapper(new FhirProperties());
    ReflectionTestUtils.setField(sut, "extraMappingsFilePath", extraMappings);
    sut.init();
    return sut;
  }
}
