package io.github.bzkf.obdstofhir.model;

import org.hl7.fhir.r4.model.Reference;

public record PatientLookupResult(Reference reference, boolean existsOnServer) {

  /**
   * Whether a lookup strategy didn't find the patient. The other strategies always set a reference,
   * without knowing whether the patient exists.
   */
  public boolean isUnresolved() {
    return !existsOnServer && !reference.hasReference();
  }
}
