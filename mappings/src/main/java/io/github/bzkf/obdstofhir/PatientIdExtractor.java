package io.github.bzkf.obdstofhir;

import java.util.regex.Pattern;
import org.jspecify.annotations.NonNull;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/**
 * Applies {@code fhir.mappings.patient-id-regex} to a Patient_ID. Everything that references a
 * Patient has to use this, otherwise the references of the same patient differ.
 */
public final class PatientIdExtractor {

  private static final Logger LOG = LoggerFactory.getLogger(PatientIdExtractor.class);

  private PatientIdExtractor() {}

  /**
   * @param regex the configured regex, with the actual Patient_ID as its first capture group. If
   *     it's blank, the Patient_ID is returned as is.
   * @throws IllegalArgumentException if the Patient_ID doesn't match the regex
   */
  public static String extract(@NonNull Pattern regex, @NonNull String patientId) {
    if (regex.pattern().isBlank()) {
      return patientId;
    }

    var matcher = regex.matcher(patientId.trim());
    if (!matcher.matches()) {
      LOG.debug("Patient_ID {} failed to match {}", patientId, regex);
      throw new IllegalArgumentException(
          String.format("Regex %s failed to match the Patient_ID", regex));
    }

    var extracted = matcher.group(1);
    LOG.debug("Patient_ID {} matched {} as {}", patientId, regex, extracted);
    return extracted;
  }
}
