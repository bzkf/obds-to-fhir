package io.github.bzkf.obdstofhir.config;

import static org.assertj.core.api.Assertions.assertThat;

import io.github.bzkf.obdstofhir.model.OnkoPatient;
import java.nio.charset.StandardCharsets;
import java.time.LocalDate;
import org.apache.kafka.clients.producer.ProducerConfig;
import org.apache.kafka.common.serialization.Serializer;
import org.junit.jupiter.api.Test;
import org.springframework.boot.kafka.autoconfigure.KafkaProperties;
import org.springframework.kafka.support.serializer.JacksonJsonSerde;

class KafkaProducerConfigTest {

  @Test
  void onkoPatientProducerFactory_shouldUseASerializerTheProcessorCanReadTheDatesOf()
      throws Exception {
    var factory = new KafkaProducerConfig().onkoPatientProducerFactory(new KafkaProperties());
    var serializerClass =
        (Class<?>)
            factory.getConfigurationProperties().get(ProducerConfig.VALUE_SERIALIZER_CLASS_CONFIG);
    var patient =
        OnkoPatient.builder()
            .patientId("1")
            .letzteInformation(LocalDate.of(2024, 2, 1))
            .sterbeDatum(LocalDate.of(2024, 1, 3))
            .build();

    try (@SuppressWarnings("unchecked")
            var serializer =
                (Serializer<OnkoPatient>) serializerClass.getDeclaredConstructor().newInstance();
        var serde = new JacksonJsonSerde<>(OnkoPatient.class)) {
      var json = serializer.serialize("patients", patient);

      assertThat(new String(json, StandardCharsets.UTF_8))
          .contains("\"STERBEDATUM\":\"2024-01-03\"");

      var read = serde.deserializer().deserialize("patients", json);
      assertThat(read.getPatientId()).isEqualTo("1");
      assertThat(read.getLetzteInformation()).isEqualTo(patient.getLetzteInformation());
      assertThat(read.getSterbeDatum()).isEqualTo(patient.getSterbeDatum());
    }
  }
}
