package io.github.bzkf.obdstofhir.processor;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.when;

import ca.uhn.fhir.context.FhirContext;
import ca.uhn.fhir.util.BundleUtil;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.SerializationFeature;
import com.fasterxml.jackson.datatype.jsr310.JavaTimeModule;
import de.basisdatensatz.obds.v3.OBDS;
import io.github.bzkf.obdstofhir.FhirProperties;
import io.github.bzkf.obdstofhir.PatientReferenceGenerator;
import io.github.bzkf.obdstofhir.mapper.DeviceMapper;
import io.github.bzkf.obdstofhir.mapper.LibraryVersion;
import io.github.bzkf.obdstofhir.mapper.mii.MapperTest;
import io.github.bzkf.obdstofhir.mapper.mii.TodMapper;
import io.github.bzkf.obdstofhir.mapper.mii.VitalStatusMapper;
import io.github.bzkf.obdstofhir.model.OnkoPatient;
import io.github.bzkf.obdstofhir.model.PatientLookupResult;
import java.io.IOException;
import java.time.LocalDate;
import java.util.Properties;
import java.util.function.Function;
import org.apache.kafka.common.serialization.Serdes;
import org.apache.kafka.common.serialization.StringDeserializer;
import org.apache.kafka.common.serialization.StringSerializer;
import org.apache.kafka.streams.StreamsBuilder;
import org.apache.kafka.streams.StreamsConfig;
import org.apache.kafka.streams.TopologyTestDriver;
import org.apache.kafka.streams.kstream.Consumed;
import org.apache.kafka.streams.kstream.KStream;
import org.apache.kafka.streams.kstream.KTable;
import org.hl7.fhir.r4.model.Bundle;
import org.hl7.fhir.r4.model.Device;
import org.hl7.fhir.r4.model.Identifier;
import org.hl7.fhir.r4.model.Observation;
import org.hl7.fhir.r4.model.Provenance;
import org.hl7.fhir.r4.model.Reference;
import org.json.JSONException;
import org.json.JSONObject;
import org.junit.jupiter.api.Nested;
import org.junit.jupiter.api.Test;
import org.miracum.kafka.serializers.KafkaFhirDeserializer;
import org.miracum.kafka.serializers.KafkaFhirSerde;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.kafka.support.serializer.JacksonJsonSerde;
import org.springframework.kafka.support.serializer.JsonSerializer;
import org.springframework.test.context.TestPropertySource;
import org.springframework.test.context.bean.override.mockito.MockitoBean;

@SpringBootTest(
    classes = {
      PatientVSObservationProcessor.class,
      FhirProperties.class,
      TodMapper.class,
      VitalStatusMapper.class,
      DeviceMapper.class,
      LibraryVersion.class,
      PatientReferenceGenerator.class
    })
@EnableConfigurationProperties(value = {FhirProperties.class})
class PatientVSObservationProcessorTest extends MapperTest {

  private static final String INPUT_TOPIC_NAME = "patient-table";
  private static final String OUTPUT_TOPIC_NAME = "onko-fhir";
  private static final FhirContext ctx = FhirContext.forR4();

  @Autowired private PatientVSObservationProcessor processor;

  @Test
  void testPatientVSObservationProcessor_MapsPatientToObsBundle() throws IOException {
    try (var driver =
        buildStream(
            processor.getPatientVSObservationProcessor(), INPUT_TOPIC_NAME, OUTPUT_TOPIC_NAME)) {

      var inputTopic =
          driver.createInputTopic(INPUT_TOPIC_NAME, new StringSerializer(), new JsonSerializer<>());
      var outputTopic =
          driver.createOutputTopic(
              OUTPUT_TOPIC_NAME, new StringDeserializer(), new KafkaFhirDeserializer());

      // pipe test data
      inputTopic.pipeInput(
          "key1",
          buildOnkoPatient(
              "1", "12356789", "2011-01-01T00:00:00.000000", "2011-01-01T00:00:00.000000"));
      inputTopic.pipeInput(
          "key1", buildOnkoPatient("2", "22356789", null, "2022-02-02T00:00:00.000000"));

      var outputRecords = outputTopic.readKeyValuesToList();
      assertThat(outputRecords).hasSize(2);

      var firstObs =
          BundleUtil.toListOfResourcesOfType(
                  ctx, (Bundle) outputRecords.getFirst().value, Observation.class)
              .getFirst();
      assertThat(firstObs.getEffective()).hasToString("DateTimeType[2011-01-01]");
      var bundles = outputRecords.stream().map(kv -> (Bundle) kv.value).toList();

      assertThat(bundles.get(0).getEntry()).hasSize(2);
      var obs1 = (Observation) bundles.get(0).getEntry().get(0).getResource();
      assertThat(obs1.getValueCodeableConcept().getCodingFirstRep().getCode()).isEqualTo("T");
      assertThat(obs1.getEffectiveDateTimeType().getValueAsString()).isEqualTo("2011-01-01");

      assertThat(bundles.get(1).getEntry()).hasSize(1);
      var obs2 = (Observation) bundles.get(1).getEntry().get(0).getResource();
      assertThat(obs2.getValueCodeableConcept().getCodingFirstRep().getCode()).isEqualTo("L");
      assertThat(obs2.getEffectiveDateTimeType().getValueAsString()).isEqualTo("2022-02-02");

      // fhir.mappings.meta.source is empty by default, so no meta.source is set
      assertThat(bundles)
          .flatMap(Bundle::getEntry)
          .noneMatch(entry -> entry.getResource().getMeta().hasSource());

    } catch (JSONException e) {
      throw new RuntimeException(e);
    }
  }

  @Nested
  @TestPropertySource(
      properties = {
        "fhir.mappings.meta.source=onkostar-bestoftumor",
        "fhir.mappings.create-provenance-resources.enabled=true"
      })
  class WithMetaSource {

    @Autowired private PatientVSObservationProcessor processor;

    @Test
    void getTodObsBundleMapper_withMetaSource_shouldSetItOnAllResources() throws Exception {
      var bundle =
          processor
              .getTodObsBundleMapper()
              .apply(
                  buildOnkoPatient(
                      "1", "12356789", "2011-01-01T00:00:00.000000", "2011-01-01T00:00:00.000000"));

      // the vital status and the death Observation, plus the Device and the Provenance
      assertThat(bundle.getEntry())
          .hasSize(4)
          .allSatisfy(entry ->
              assertThat(entry.getResource().getMeta().getSource())
                  .isEqualTo("onkostar-bestoftumor"));
      assertThat(bundle.getEntry()).anyMatch(entry -> entry.getResource() instanceof Provenance);
    }
  }

  @Nested
  @TestPropertySource(properties = "fhir.mappings.create-provenance-resources.enabled=true")
  class WithProvenance {

    @Autowired private PatientVSObservationProcessor processor;

    @Test
    void getTodObsBundleMapper_withCsvPatients_shouldCreateOneProvenancePerPatient() {
      var first = getProvenance(map(processor, null, "1"));
      var second = getProvenance(map(processor, null, "2"));

      assertThat(first.getId()).isNotEqualTo(second.getId());
    }

    @Test
    void getTodObsBundleMapper_shouldAddTheDeviceReferencedByTheProvenance() {
      var bundle = map(processor, "1", "1");

      var device = BundleUtil.toListOfResourcesOfType(ctx, bundle, Device.class).getFirst();
      assertThat(getProvenance(bundle).getAgentFirstRep().getWho().getReference())
          .isEqualTo("Device/" + device.getIdElement().getIdPart());
    }

    private Provenance getProvenance(Bundle bundle) {
      return BundleUtil.toListOfResourcesOfType(ctx, bundle, Provenance.class).getFirst();
    }
  }

  @Nested
  @TestPropertySource(properties = "fhir.mappings.patient-id-regex=^0*([1-9]\\\\d*)$")
  class WithPatientIdRegex {

    @Autowired private PatientVSObservationProcessor processor;

    @Autowired
    private Function<OBDS.MengePatient.Patient, PatientLookupResult> patientReferenceGenerator;

    @Test
    void getTodObsBundleMapper_shouldReferenceThePatientByTheExtractedId() {
      var patient = new OBDS.MengePatient.Patient();
      patient.setPatientID("12345");
      var expected = patientReferenceGenerator.apply(patient).reference().getReference();

      assertThat(getSubject(map(processor, "1", "0012345")).getReference()).isEqualTo(expected);
    }

    @Test
    void getTodObsBundleMapper_withNonMatchingPatientId_shouldThrowLikeTheBundleMapper() {
      assertThatThrownBy(() -> map(processor, "1", "abc"))
          .isInstanceOf(IllegalArgumentException.class);
    }
  }

  @Nested
  @TestPropertySource(properties = "fhir.mappings.skip-patient-if-it-does-not-already-exist=true")
  class WithSkipPatientIfItDoesNotAlreadyExist {

    @Autowired private PatientVSObservationProcessor processor;

    @MockitoBean
    private Function<OBDS.MengePatient.Patient, PatientLookupResult> patientReferenceGenerator;

    @Test
    void getTodObsBundleMapper_withUnknownPatient_shouldCreateNoResources() {
      when(patientReferenceGenerator.apply(any()))
          .thenReturn(
              new PatientLookupResult(
                  new Reference().setIdentifier(new Identifier().setValue("1")), false));

      assertThat(map(processor, "1", "1")).isNull();
    }

    @Test
    void getTodObsBundleMapper_withKnownPatient_shouldCreateResources() {
      when(patientReferenceGenerator.apply(any()))
          .thenReturn(
              new PatientLookupResult(
                  new Reference("Patient/known").setIdentifier(new Identifier().setValue("1")),
                  true));

      assertThat(getSubject(map(processor, "1", "1")).getReference()).isEqualTo("Patient/known");
    }
  }

  private static Bundle map(PatientVSObservationProcessor processor, String id, String patientId) {
    return processor
        .getTodObsBundleMapper()
        .apply(
            OnkoPatient.builder()
                .id(id)
                .patientId(patientId)
                .letzteInformation(LocalDate.of(2024, 1, 1))
                .build());
  }

  private static Reference getSubject(Bundle bundle) {
    return BundleUtil.toListOfResourcesOfType(ctx, bundle, Observation.class)
        .getFirst()
        .getSubject();
  }

  private OnkoPatient buildOnkoPatient(
      String id, String patId, String sterbedatum, String letzteInformation)
      throws IOException, JSONException {

    var onkoPatient =
        new JSONObject()
            .put("ID", id)
            .put("LETZTEINFORMATION", letzteInformation)
            .put("STERBEDATUM", sterbedatum)
            .put("PATIENTEN_ID", patId)
            .put(
                "BEARBEITET_AM",
                "2020-01-01T00:00:00") // keep it here to test @JsonIgnoreProperties handling of
            // unknown fields
            .toString();

    var mapper = new ObjectMapper();
    mapper.registerModule(new JavaTimeModule());
    mapper.disable(SerializationFeature.WRITE_DATES_AS_TIMESTAMPS);
    return mapper.readValue(onkoPatient, OnkoPatient.class);
  }

  private TopologyTestDriver buildStream(
      Function<KTable<String, OnkoPatient>, KStream<String, Bundle>> processor,
      String inputTopic,
      String outputTopic) {

    // StreamConfig props
    var props = new Properties();
    props.put(StreamsConfig.DEFAULT_KEY_SERDE_CLASS_CONFIG, Serdes.StringSerde.class);
    props.put(StreamsConfig.DEFAULT_VALUE_SERDE_CLASS_CONFIG, KafkaFhirSerde.class);

    var builder = new StreamsBuilder();
    final KTable<String, OnkoPatient> stream =
        builder.table(
            inputTopic, Consumed.with(Serdes.String(), new JacksonJsonSerde<>(OnkoPatient.class)));

    processor.apply(stream).to(outputTopic);

    return new TopologyTestDriver(builder.build(), props);
  }
}
