package io.github.bzkf.obdstofhir;

import io.github.bzkf.obdstofhir.mapper.LibraryVersion;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

/** The Provenance ids depend on the version, so a fixed one keeps the snapshots stable. */
@Configuration
public class LibraryVersionTestConfig {

  @Bean
  LibraryVersion libraryVersion() {
    return new LibraryVersion("0.0.0-test");
  }
}
