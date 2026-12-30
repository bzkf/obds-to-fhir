package io.github.bzkf.obdstofhir.mapper;

import org.springframework.stereotype.Component;
import org.springframework.util.StringUtils;

/** The version of this library, as reported in the Device and Provenance resources. */
@Component
public class LibraryVersion {

  private final String value;

  /**
   * Uses the Implementation-Version of the library jar's manifest, or {@code unknown} if the
   * classes are not loaded from the jar, e.g. in the IDE.
   *
   * <p>The manifest is looked up via this class' package, so the package must not also exist in the
   * application.
   */
  public LibraryVersion() {
    this(fromManifest());
  }

  /** Uses a fixed version, e.g. to keep test snapshots stable across releases. */
  public LibraryVersion(String value) {
    this.value = value;
  }

  public String value() {
    return value;
  }

  private static String fromManifest() {
    var version = LibraryVersion.class.getPackage().getImplementationVersion();
    return StringUtils.hasText(version) ? version : "unknown";
  }
}
