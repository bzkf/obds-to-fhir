package io.github.bzkf.obdstofhir;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.atLeast;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import io.github.bzkf.obdstofhir.model.OnkoPatient;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.LocalDate;
import java.util.concurrent.CompletableFuture;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.mockito.ArgumentCaptor;
import org.springframework.kafka.core.KafkaTemplate;

class OnkoPatientCsvImporterTest {

  @Test
  @SuppressWarnings("unchecked")
  void processCsvDeathData_withInvalidSterbedatum_shouldSkipTheRow(@TempDir Path directory)
      throws Exception {
    var csv = directory.resolve("patients.csv");
    Files.writeString(
        csv,
        """
        Patienten-ID;Letzte Information (LetzteInformation);Sterbedatum
        alive;01.02.2024;
        dead;01.02.2024;03.01.2024
        invalid;01.02.2024;2024-01-03
        """);
    KafkaTemplate<String, OnkoPatient> kafkaTemplate = mock();
    when(kafkaTemplate.send(any(), any(), any()))
        .thenReturn(CompletableFuture.completedFuture(null));

    new OnkoPatientCsvImporter(kafkaTemplate, csv.toString(), "patients").processCsvDeathData();

    var sent = ArgumentCaptor.forClass(OnkoPatient.class);
    verify(kafkaTemplate, atLeast(1)).send(eq("patients"), any(), sent.capture());
    // reporting the patient with the invalid Sterbedatum would make them look alive
    assertThat(sent.getAllValues())
        .extracting(OnkoPatient::getPatientId)
        .containsExactly("alive", "dead");
    assertThat(sent.getAllValues().getLast().getSterbeDatum()).isEqualTo(LocalDate.of(2024, 1, 3));
  }
}
