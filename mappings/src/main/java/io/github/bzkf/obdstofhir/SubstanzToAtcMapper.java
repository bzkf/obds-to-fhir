package io.github.bzkf.obdstofhir;

import static org.apache.commons.lang3.StringUtils.normalizeSpace;

import jakarta.annotation.PostConstruct;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.Reader;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.HashMap;
import java.util.Map;
import java.util.Optional;
import org.apache.commons.csv.CSVFormat;
import org.apache.commons.csv.CSVRecord;
import org.jspecify.annotations.NonNull;
import org.jspecify.annotations.Nullable;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.core.io.ClassPathResource;
import org.springframework.stereotype.Service;

@Service
public class SubstanzToAtcMapper {
  private static final String ATC_CODE_VALID_UNTIL_COLUMN =
      "ATC-Code g\u00FCltig bis (WHO-ATC alterations)";

  private static final String ATC_VERSION_COLUMN = "atc_version";

  /**
   * An ATC code and the version of the ATC classification it is from, which is null if the mapping
   * file doesn't specify one.
   */
  public record AtcCode(@NonNull String code, @Nullable String version) {}

  private final Map<String, AtcCode> substanzToCode = new HashMap<>();
  private static CSVFormat csvFormat =
      CSVFormat.DEFAULT
          .builder()
          .setHeader()
          .setSkipHeaderRecord(true)
          .setDelimiter(";")
          .setCommentMarker('#')
          .get();

  @Value("${fhir.mappings.substanz-to-atc.extra-mappings-file-path}")
  private Optional<Path> extraMappingsFilePath;

  @PostConstruct
  public void init() throws IOException {
    var resource = new ClassPathResource("mappings/Umsetzungsleitfaden_Substanzen_2026-07.csv");

    try (var reader = new InputStreamReader(resource.getInputStream(), StandardCharsets.UTF_8)) {
      loadMappings(reader, false);
    }

    if (extraMappingsFilePath.isPresent()) {
      try (var reader = Files.newBufferedReader(extraMappingsFilePath.get())) {
        // site-specific mappings always take precedence
        loadMappings(reader, true);
      }
    }
  }

  // normalizeSpace also handles non-breaking spaces, unlike strip() and Spring's StringUtils
  void loadMappings(Reader reader, boolean override) throws IOException {
    // whether the code currently stored for a Substanz comes from an expired row
    var storedIsExpired = new HashMap<String, Boolean>();
    for (var row : csvFormat.parse(reader)) {
      var substanz = normalizeSpace(row.get("Substanzbezeichnung"));
      var code = normalizeSpace(row.get("ATC-Code"));

      if (code.isEmpty() || "fehlt".equals(code)) {
        continue;
      }

      // The Umsetzungsleitfaden lists a Substanz once per ATC code it had, and marks codes
      // that WHO changed with an end date. The current code is the one without such a date,
      // which isn't necessarily the last row (e.g. Romidepsin, Sorafenib, Vismodegib).
      // Later rows still overwrite earlier ones, except that an expired row never replaces a
      // current one.
      var expired =
          row.isMapped(ATC_CODE_VALID_UNTIL_COLUMN)
              && !normalizeSpace(row.get(ATC_CODE_VALID_UNTIL_COLUMN)).isEmpty();
      var storedIsCurrent =
          substanzToCode.containsKey(substanz) && !storedIsExpired.getOrDefault(substanz, false);

      if (override || !expired || !storedIsCurrent) {
        substanzToCode.put(substanz, new AtcCode(code, getVersion(row)));
        storedIsExpired.put(substanz, expired);
      }
    }
  }

  private static @Nullable String getVersion(CSVRecord row) {
    // isSet, since the column is optional in the extra mappings file
    if (!row.isSet(ATC_VERSION_COLUMN)) {
      return null;
    }
    var version = normalizeSpace(row.get(ATC_VERSION_COLUMN));
    return version.isEmpty() ? null : version;
  }

  public Optional<AtcCode> getCode(@NonNull String substanz) {
    var code = substanzToCode.get(normalizeSpace(substanz));
    return Optional.ofNullable(code);
  }
}
