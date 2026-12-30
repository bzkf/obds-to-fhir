package io.github.bzkf.obdstofhir.processor;

import static org.assertj.core.api.Assertions.assertThat;

import ca.uhn.fhir.context.FhirContext;
import ca.uhn.fhir.util.BundleUtil;
import de.medizininformatikinitiative.kerndatensatz.onkologie.Onkologie;
import io.github.bzkf.obds2toobds3.ObdsMapper;
import io.github.bzkf.obdstofhir.FhirProperties;
import io.github.bzkf.obdstofhir.PatientReferenceGenerator;
import io.github.bzkf.obdstofhir.SubstanzToAtcMapper;
import io.github.bzkf.obdstofhir.WeitereKlassifikationCodingMapper;
import io.github.bzkf.obdstofhir.config.Obdsv2v3MapperConfig;
import io.github.bzkf.obdstofhir.config.Obdsv2v3MapperProperties;
import io.github.bzkf.obdstofhir.config.WriteGroupedObdsToKafkaConfig;
import io.github.bzkf.obdstofhir.mapper.DeviceMapper;
import io.github.bzkf.obdstofhir.mapper.LibraryVersion;
import io.github.bzkf.obdstofhir.mapper.ProvenanceMapper;
import io.github.bzkf.obdstofhir.mapper.mii.*;
import io.github.bzkf.obdstofhir.model.MeldungExportV3;
import io.github.bzkf.obdstofhir.serde.Obdsv3Deserializer;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.HashSet;
import java.util.List;
import java.util.Objects;
import java.util.Properties;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.function.Function;
import javax.xml.datatype.DatatypeConfigurationException;
import javax.xml.datatype.DatatypeFactory;
import org.apache.kafka.common.serialization.Serdes;
import org.apache.kafka.common.serialization.Serdes.StringSerde;
import org.apache.kafka.common.serialization.StringDeserializer;
import org.apache.kafka.common.serialization.StringSerializer;
import org.apache.kafka.streams.*;
import org.apache.kafka.streams.kstream.Consumed;
import org.apache.kafka.streams.kstream.KStream;
import org.apache.kafka.streams.kstream.KTable;
import org.hl7.fhir.r4.model.Bundle;
import org.hl7.fhir.r4.model.CarePlan;
import org.hl7.fhir.r4.model.Condition;
import org.hl7.fhir.r4.model.DiagnosticReport;
import org.hl7.fhir.r4.model.Patient;
import org.hl7.fhir.r4.model.Procedure;
import org.hl7.fhir.r4.model.ResourceType;
import org.hl7.fhir.r4.model.Specimen;
import org.junit.jupiter.api.Nested;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.junit.jupiter.params.provider.ValueSource;
import org.miracum.kafka.serializers.KafkaFhirDeserializer;
import org.miracum.kafka.serializers.KafkaFhirSerde;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.core.io.ClassPathResource;
import org.springframework.core.io.Resource;
import org.springframework.kafka.support.serializer.JacksonJsonSerde;
import org.springframework.kafka.support.serializer.JacksonJsonSerializer;
import org.springframework.test.context.TestPropertySource;

@SpringBootTest(
    classes = {
      Obdsv3Processor.class,
      FhirProperties.class,
      ObdsToFhirBundleMapper.class,
      PatientMapper.class,
      ConditionMapper.class,
      SystemischeTherapieProcedureMapper.class,
      SystemischeTherapieMedicationStatementMapper.class,
      StrahlentherapieMapper.class,
      TodMapper.class,
      LeistungszustandMapper.class,
      OperationMapper.class,
      ResidualstatusMapper.class,
      Obdsv3Deserializer.class,
      JacksonJsonSerializer.class,
      FernmetastasenMapper.class,
      GradingObservationMapper.class,
      HistologiebefundMapper.class,
      LymphknotenuntersuchungMapper.class,
      SpecimenMapper.class,
      VerlaufshistologieObservationMapper.class,
      StudienteilnahmeObservationMapper.class,
      VerlaufObservationMapper.class,
      GenetischeVarianteMapper.class,
      TumorkonferenzMapper.class,
      TNMMapper.class,
      GleasonScoreMapper.class,
      ModulProstataMapper.class,
      ModulDarmMapper.class,
      ModulMammaMapper.class,
      ModulMalignesMelanomMapper.class,
      WeitereKlassifikationMapper.class,
      Obdsv2v3MapperConfig.class,
      Obdsv2v3MapperProperties.class,
      NebenwirkungMapper.class,
      PatientReferenceGenerator.class,
      SubstanzToAtcMapper.class,
      FruehereTumorerkrankungenMapper.class,
      WeitereKlassifikationCodingMapper.class,
      ProvenanceMapper.class,
      DeviceMapper.class,
      LibraryVersion.class,
      VitalStatusMapper.class,
    })
@EnableConfigurationProperties(value = {FhirProperties.class, WriteGroupedObdsToKafkaConfig.class})
class Obdsv3ProcessorTest extends MapperTest {

  private static final String INPUT_TOPIC_NAME = "meldung-obds";
  private static final String OUTPUT_TOPIC_NAME = "onko-fhir";
  private static final FhirContext ctx = FhirContext.forR4();

  @Autowired private Obdsv3Processor processor;
  @Autowired private ObdsMapper obdsV2ToV3Mapper;
  @Autowired private Obdsv3Deserializer deserializer;
  @Autowired private ObdsToFhirBundleMapper bundleMapper;

  @Value("classpath:obds3/*.xml")
  private Resource[] obdsResources;

  @Value("classpath:adt/*.xml")
  private Resource[] adtResources;

  public Resource getResourceByName(String filename, Resource[] resources) {
    return Arrays.stream(resources)
        .filter(resource -> Objects.equals(resource.getFilename(), filename))
        .findFirst()
        .orElseThrow(
            () -> new IllegalArgumentException("Test OBDS resource not found: " + filename));
  }

  private void pipeInput(
      TestInputTopic<String, Object> inputTopic,
      String key,
      String resourceName,
      Resource[] resources,
      String lkrnum,
      int versnum)
      throws IOException {
    inputTopic.pipeInput(
        key,
        buildMeldungExport(
            getResourceByName(resourceName, resources), key, "12356789", lkrnum, versnum));
  }

  @Test
  void testMeldungExportObdsV3Processor_MapsObdsToBundle() throws IOException {
    try (var driver =
        buildStream(
            processor.getMeldungExportObdsV3Processor(), INPUT_TOPIC_NAME, OUTPUT_TOPIC_NAME)) {

      var inputTopic =
          driver.createInputTopic(
              INPUT_TOPIC_NAME, new StringSerializer(), new JacksonJsonSerializer<>());
      var outputTopic =
          driver.createOutputTopic(
              OUTPUT_TOPIC_NAME, new StringDeserializer(), new KafkaFhirDeserializer());

      // pipe test data
      pipeInput(inputTopic, "key1", "test1.xml", obdsResources, "123", 1);

      assertThat(outputTopic.readRecordsToList()).isNotEmpty();
    }
  }

  @Test
  void testMeldungExportObdsV3Processor_MapsAdtToBundle() throws IOException {
    try (var driver =
        buildStream(
            processor.getMeldungExportObdsV3Processor(), INPUT_TOPIC_NAME, OUTPUT_TOPIC_NAME)) {

      var inputTopic =
          driver.createInputTopic(
              INPUT_TOPIC_NAME, new StringSerializer(), new JacksonJsonSerializer<>());
      var outputTopic =
          driver.createOutputTopic(
              OUTPUT_TOPIC_NAME, new StringDeserializer(), new KafkaFhirDeserializer());

      // pipe test data
      pipeInput(inputTopic, "key1", "Testpatient_ADT_Diagnose.xml", adtResources, "123", 1);

      assertThat(outputTopic.readRecordsToList()).isNotEmpty();
    }
  }

  @ParameterizedTest
  @ValueSource(
      strings = {
        "001_1.Pat_2Tumoren_TumorID_1_Diagnose.xml",
        "002_1.Pat_2Tumoren_TumorID_2_Diagnose.xml",
        "003_Pat1_Tumor1_Therapie1_Behandlungsende_OP.xml",
        "004_Pat1_Tumor2_Therapie2_Behandlungsende_ST.xml",
        "005_Pat2_Tumor1_TumorID_1_Diagnose.xml",
        "006_Pat2_Tumor1_Behandlungsbeginn.xml",
        "007_Pat2_Tumor1_Behandlungsende_ST.xml",
        "008_Pat3_Tumor1_Behandlungsende_SYST.xml",
        "009_Pat1_Tumor1_Statusaenderung_Fernmeta_3x-überschreibt2xFernMetaausDIAGNOSE.xml",
        "010_Pat2_Tumor1_Tod.xml",
        "011_Pat3_Tumor1_Behandlungsende_SYST_empty_nebenwirkung.xml",
        "adt/Testpatient_ADT_Diagnose.xml",
        "diagnosis_set.xml",
        "diagnosis_unset.xml"
      })
  void mapObdsV2ToV3ToFhir_withGivenAdt_shouldCreateBundlesMatchingSnapshot(String sourceFile)
      throws IOException {
    var xml =
        new String(
            new ClassPathResource(sourceFile).getInputStream().readAllBytes(),
            StandardCharsets.UTF_8);

    var obds = obdsV2ToV3Mapper.map(deserializer.deserializeAsObdsOrAdt(xml).getAdt());
    var bundles = bundleMapper.map(obds).stream().map(BundleMapperResult::bundle).toList();

    verifyAll(bundles, sourceFile.replace('/', '_'));
  }

  @Test
  void testVersionsnummerPrioritization() throws IOException {
    try (var driver =
        buildStream(
            processor.getMeldungExportObdsV3Processor(), INPUT_TOPIC_NAME, OUTPUT_TOPIC_NAME)) {

      var inputTopic =
          driver.createInputTopic(
              INPUT_TOPIC_NAME, new StringSerializer(), new JacksonJsonSerializer<>());
      var outputTopic =
          driver.createOutputTopic(
              OUTPUT_TOPIC_NAME, new StringDeserializer(), new KafkaFhirDeserializer());

      // pipe test data
      pipeInput(inputTopic, "key1", "Priopatient_1.xml", obdsResources, "123", 1); // gitleaks:allow
      pipeInput(inputTopic, "key2", "Priopatient_2.xml", obdsResources, "123", 3); // gitleaks:allow
      pipeInput(inputTopic, "key3", "Priopatient_3.xml", obdsResources, "123", 2); // gitleaks:allow

      var outputRecords = outputTopic.readKeyValuesToList();
      assertThat(outputRecords).hasSize(3);

      var kafkaKeys = outputRecords.stream().map(r -> r.key).distinct().toList();
      assertThat(kafkaKeys).hasSize(1); // Ensure all records have the same key

      var conditions =
          outputRecords.stream()
              .map(r ->
                  BundleUtil.toListOfResourcesOfType(ctx, (Bundle) r.value, Condition.class)
                      .getFirst()
                      .getCode()
                      .getCoding()
                      .getFirst()
                      .getCode())
              .toList();

      // validate prioritization
      assertThat(conditions).containsExactly("C50.9", "C61", "C61");
    }
  }

  private TopologyTestDriver buildStream(
      Function<KTable<String, MeldungExportV3>, KStream<String, Bundle>> processor,
      String inputTopic,
      String outputTopic) {

    // StreamConfig props
    var props = new Properties();
    props.put(StreamsConfig.DEFAULT_KEY_SERDE_CLASS_CONFIG, StringSerde.class);
    props.put(StreamsConfig.DEFAULT_VALUE_SERDE_CLASS_CONFIG, KafkaFhirSerde.class);

    var builder = new StreamsBuilder();
    final KTable<String, MeldungExportV3> stream =
        builder.table(
            inputTopic,
            Consumed.with(Serdes.String(), new JacksonJsonSerde<>(MeldungExportV3.class)));

    processor.apply(stream).to(outputTopic);

    return new TopologyTestDriver(builder.build(), props);
  }

  private MeldungExportV3 buildMeldungExport(
      Resource xmlObds, String id, String refNummer, String lkrMeldung, int versionsnummer)
      throws IOException {
    var xml = xmlObds.getContentAsString(StandardCharsets.UTF_8);
    var obdsOrAdt = new Obdsv3Deserializer().deserializeAsObdsOrAdt(xml);
    return MeldungExportV3.builder()
        .id(id)
        .referenzNummer(refNummer)
        .lkrMeldung(lkrMeldung)
        .versionsnummer(versionsnummer)
        .obdsOrAdt(obdsOrAdt)
        .build();
  }

  @Test
  void getMeldungExportObdsV3Processor_MultiInputToBundle() throws IOException {
    try (var driver =
        buildStream(
            processor.getMeldungExportObdsV3Processor(), INPUT_TOPIC_NAME, OUTPUT_TOPIC_NAME)) {

      var inputTopic =
          driver.createInputTopic(
              INPUT_TOPIC_NAME, new StringSerializer(), new JacksonJsonSerializer<>());
      var outputTopic =
          driver.createOutputTopic(
              OUTPUT_TOPIC_NAME, new StringDeserializer(), new KafkaFhirDeserializer());

      // pipe test data
      pipeInput(inputTopic, "key1", "GroupSequence01.xml", obdsResources, "123", 1);
      pipeInput(inputTopic, "key2", "GroupSequence02.xml", obdsResources, "124", 1);
      pipeInput(inputTopic, "key3", "GroupSequence03.xml", obdsResources, "125", 1);
      pipeInput(inputTopic, "key4", "GroupSequence04.xml", obdsResources, "126", 1);

      // get records from output topic
      var outputRecords = outputTopic.readKeyValuesToList();

      // get bundle with more than one entry
      Bundle bundle =
          (Bundle)
              outputRecords.stream()
                  .filter(a -> ((Bundle) a.value).getEntry().size() > 1)
                  .findAny()
                  .get()
                  .value;

      // assert coding exists
      assertThat(outputRecords).isNotEmpty();
      assertThat(
              bundle.getEntry().stream()
                  .filter(a -> a.getResource().getResourceType() != ResourceType.Patient)
                  .count())
          .as("result should contain more than a Patient resource")
          .isGreaterThan(0);

      var keys = outputRecords.stream().map(entry -> entry.key).toList();

      var kafkaMessageKeys = new HashSet<>();
      AtomicInteger dulpicateKeyCount = new AtomicInteger();
      keys.forEach(keyInTopic -> {
        if (kafkaMessageKeys.add(keyInTopic)) {
          dulpicateKeyCount.getAndIncrement();
        }
      });
      assertThat(dulpicateKeyCount.get()).isLessThan(2);
    }
  }

  /**
   * Pipes each of the given files as its own Meldung export through the processor and returns the
   * output bundles in the order they were produced.
   */
  private List<Bundle> processAll(String... resourceNames) throws IOException {
    try (var driver =
        buildStream(
            processor.getMeldungExportObdsV3Processor(), INPUT_TOPIC_NAME, OUTPUT_TOPIC_NAME)) {
      var inputTopic =
          driver.createInputTopic(
              INPUT_TOPIC_NAME, new StringSerializer(), new JacksonJsonSerializer<>());
      var outputTopic =
          driver.createOutputTopic(
              OUTPUT_TOPIC_NAME, new StringDeserializer(), new KafkaFhirDeserializer());

      for (int i = 0; i < resourceNames.length; i++) {
        pipeInput(inputTopic, "key" + i, resourceNames[i], obdsResources, String.valueOf(i + 1), 1);
      }

      return outputTopic.readValuesToList().stream().map(Bundle.class::cast).toList();
    }
  }

  @Test
  void process_withPathologieMeldungen_shouldMapThem() throws IOException {
    // 3 Pathologie Meldungen, 2 of them with a Histologie
    var bundles = processAll("Testpatient_Patho.xml");

    assertThat(bundles).isNotEmpty();
    var bundle = bundles.getLast();
    // every Pathologie Meldung results in a Histologiebefund
    assertThat(BundleUtil.toListOfResourcesOfType(ctx, bundle, DiagnosticReport.class)).hasSize(3);
    assertThat(BundleUtil.toListOfResourcesOfType(ctx, bundle, Specimen.class)).hasSize(2);
  }

  @Test
  void process_withFruehereTumorerkrankung_shouldKeepItsDiagnosisYear() throws IOException {
    var bundle = processAll("Testpatient_1.xml").getLast();

    var fruehereTumorerkrankungen =
        BundleUtil.toListOfResourcesOfType(ctx, bundle, Condition.class).stream()
            .filter(
                c -> c.getMeta().hasProfile(Onkologie.Profiles.miiPrOnkoFruehereTumorerkrankung()))
            .toList();

    assertThat(fruehereTumorerkrankungen)
        .isNotEmpty()
        .allSatisfy(condition -> {
          var assertedDate =
              condition.getExtensionByUrl(
                  "http://hl7.org/fhir/StructureDefinition/condition-assertedDate");
          assertThat(assertedDate.getValue().primitiveValue()).matches("20\\d{2}");
          assertThat(condition.getIdentifierFirstRep().getValue()).matches(".*-20\\d{2}");
        });
  }

  @Test
  void process_withTodMeldungOfAnotherTumor_shouldSetPatientDeceasedInEveryBundle()
      throws IOException {
    // both belong to patient 10: Testpatient_1.xml contains the Tod Meldung and is grouped as
    // tumor 101, Test_ST_1.xml is a Meldung of tumor 1
    var bundles = processAll("Testpatient_1.xml", "Test_ST_1.xml");

    // one bundle for the first file, then one per tumor for the second file
    assertThat(bundles)
        .hasSize(3)
        .allSatisfy(bundle ->
            assertThat(BundleUtil.toListOfResourcesOfType(ctx, bundle, Patient.class))
                .singleElement()
                .extracting(patient -> patient.getDeceasedDateTimeType().getValueAsString())
                .isEqualTo("2022-08-01"));
  }

  @Test
  void process_withBeginAndEndOfSameTumorkonferenz_shouldKeepTheEndState() throws IOException {
    // both describe Tumorkonferenz_ID 221: behandlungsbeginn and behandlungsende
    var bundle =
        processAll("Testpatient_Tumorkonferenz1.xml", "Testpatient_Tumorkonferenz2.xml").getLast();

    assertThat(BundleUtil.toListOfResourcesOfType(ctx, bundle, CarePlan.class))
        .singleElement()
        .extracting(CarePlan::getStatus)
        .isEqualTo(CarePlan.CarePlanStatus.COMPLETED);
  }

  /**
   * A behandlungsbeginn of Tumorkonferenz 221 of patient 10, tumor 101. All exports built by this
   * are distinct Meldungen that map to the same CarePlan, so only one of them can win.
   */
  private MeldungExportV3 buildTumorkonferenzExport(
      String exportId, String meldedatum, String plz, String typ)
      throws IOException, DatatypeConfigurationException {
    var export =
        buildMeldungExport(
            getResourceByName("Testpatient_Tumorkonferenz1.xml", obdsResources),
            exportId,
            "12356789",
            "123",
            1);

    var obds = export.getObds();
    obds.setMeldedatum(DatatypeFactory.newInstance().newXMLGregorianCalendar(meldedatum));

    var patient = obds.getMengePatient().getPatient().getFirst();
    patient.getPatientenStammdaten().getAdresse().setPLZ(plz);

    var meldung = patient.getMengeMeldung().getMeldung().getFirst();
    meldung.setMeldungID("meldung-" + exportId);
    meldung.getTumorkonferenz().setTyp(typ);

    return export;
  }

  @ParameterizedTest
  @CsvSource({
    "1, 2020-01-01, 2, 2024-06-30, 2024-06-30, 22222, postop",
    "1, 2024-06-30, 2, 2020-01-01, 2024-06-30, 11111, praeth",
    // same Meldedatum: the higher export ID is the newer one, compared as a number
    "9, 2024-06-30, 10, 2024-06-30, 2024-06-30, 22222, postop",
  })
  void process_withMeldungenOfSameTumor_shouldPreferTheLatestReported(
      String firstId,
      String firstMeldedatum,
      String secondId,
      String secondMeldedatum,
      String expectedRecordedDate,
      String expectedPlz,
      String expectedTyp)
      throws IOException, DatatypeConfigurationException {
    var first = buildTumorkonferenzExport(firstId, firstMeldedatum, "11111", "praeth");
    var second = buildTumorkonferenzExport(secondId, secondMeldedatum, "22222", "postop");

    try (var driver =
        buildStream(
            processor.getMeldungExportObdsV3Processor(), INPUT_TOPIC_NAME, OUTPUT_TOPIC_NAME)) {
      var inputTopic =
          driver.createInputTopic(
              INPUT_TOPIC_NAME, new StringSerializer(), new JacksonJsonSerializer<>());
      var outputTopic =
          driver.createOutputTopic(
              OUTPUT_TOPIC_NAME, new StringDeserializer(), new KafkaFhirDeserializer());

      inputTopic.pipeInput(first.getId(), first);
      inputTopic.pipeInput(second.getId(), second);

      var bundle = (Bundle) outputTopic.readValuesToList().getLast();

      var condition = BundleUtil.toListOfResourcesOfType(ctx, bundle, Condition.class).getFirst();
      assertThat(condition.getRecordedDateElement().getValueAsString())
          .isEqualTo(expectedRecordedDate);

      var patient = BundleUtil.toListOfResourcesOfType(ctx, bundle, Patient.class).getFirst();
      assertThat(patient.getAddressFirstRep().getPostalCode()).isEqualTo(expectedPlz);

      assertThat(BundleUtil.toListOfResourcesOfType(ctx, bundle, CarePlan.class))
          .singleElement()
          .extracting(c -> c.getCategoryFirstRep().getCodingFirstRep().getCode())
          .isEqualTo(expectedTyp);
    }
  }

  @Test
  void testMultipleStMeldungen() throws IOException {
    try (var driver =
        buildStream(
            processor.getMeldungExportObdsV3Processor(), INPUT_TOPIC_NAME, OUTPUT_TOPIC_NAME)) {

      var inputTopic =
          driver.createInputTopic(
              INPUT_TOPIC_NAME, new StringSerializer(), new JacksonJsonSerializer<>());
      var outputTopic =
          driver.createOutputTopic(
              OUTPUT_TOPIC_NAME, new StringDeserializer(), new KafkaFhirDeserializer());

      // pipe test data
      pipeInput(inputTopic, "key1", "Test_ST_1.xml", obdsResources, "1", 1);
      pipeInput(inputTopic, "key2", "Test_ST_2.xml", obdsResources, "2", 1);
      pipeInput(inputTopic, "key3", "Test_ST_2_2.xml", obdsResources, "3", 1);

      var outputRecords = outputTopic.readKeyValuesToList();
      assertThat(outputRecords).hasSize(3);

      // Patient + ST_1-Procedure behandlungsende (2 Procedure: 1 bestrahlung + 1 'bracket')
      validateMultiStBundle(
          (Bundle) outputRecords.getFirst().value,
          5,
          Procedure.ProcedureStatus.COMPLETED,
          Procedure.ProcedureStatus.COMPLETED);
      // Patient + ST_1-Procedure behandlungsende + ST_2-Procedure behandlungsbeginn
      validateMultiStBundle(
          (Bundle) outputRecords.get(1).value,
          8,
          Procedure.ProcedureStatus.INPROGRESS,
          Procedure.ProcedureStatus.INPROGRESS,
          Procedure.ProcedureStatus.COMPLETED,
          Procedure.ProcedureStatus.COMPLETED);
      // Patient + ST_1-Procedure behandlungsende + ST_2-Procedure behandlungsbeginn
      validateMultiStBundle(
          (Bundle) outputRecords.getLast().value,
          8,
          Procedure.ProcedureStatus.COMPLETED,
          Procedure.ProcedureStatus.COMPLETED,
          Procedure.ProcedureStatus.COMPLETED,
          Procedure.ProcedureStatus.COMPLETED);

      verifyAll(outputRecords.stream().map(r -> r.value).toList(), "Test_ST");
    }
  }

  private void validateMultiStBundle(
      Bundle bundle, int expectedSize, Procedure.ProcedureStatus... expectedStatuses) {
    assertThat(bundle.getEntry()).hasSize(expectedSize);

    var procedureStatuses =
        BundleUtil.toListOfResourcesOfType(ctx, bundle, Procedure.class).stream()
            .map(Procedure::getStatus)
            .toList();

    assertThat(procedureStatuses).containsExactly(expectedStatuses);
  }

  @Test
  void process_withMultipleSystIds_shouldKeepOneProcedurePerSystInItsEndState() throws IOException {
    // Test_SysT_0/1: behandlungsbeginn/-ende of SYST 101_IN-1,
    // Test_SysT_2: behandlungsende of SYST 101_IN-2
    var bundle = processAll("Test_SysT_0.xml", "Test_SysT_1.xml", "Test_SysT_2.xml").getLast();

    var systProcedures =
        BundleUtil.toListOfResourcesOfType(ctx, bundle, Procedure.class).stream()
            .filter(p -> p.getMeta().hasProfile(Onkologie.Profiles.miiPrOnkoSystemischeTherapie()))
            .toList();

    assertThat(systProcedures)
        .as("one Procedure per SYST_ID, the behandlungsende overriding the behandlungsbeginn")
        .hasSize(2)
        .allSatisfy(p -> assertThat(p.getStatus()).isEqualTo(Procedure.ProcedureStatus.COMPLETED));
  }

  @ParameterizedTest
  @CsvSource({
    // same Meldedatum: the higher export ID is the newer one
    "1, 2024-06-30, 2, 2024-06-30",
    "2, 2024-06-30, 3, 2024-06-30",
    "9, 2024-06-30, 10, 2024-06-30",
    "15, 2024-06-30, 16, 2024-06-30",
    "1000, 2024-06-30, 1001, 2024-06-30",
    // the Meldedatum takes precedence over the export ID
    "2, 2020-01-01, 1, 2024-06-30",
    "16, 2020-01-01, 15, 2024-06-30",
    "17, 2020-01-01, 16, 2024-06-30",
  })
  void process_withSameVersionExportedTwice_shouldKeepTheLatestExport(
      String olderId, String olderMeldedatum, String newerId, String newerMeldedatum)
      throws IOException, DatatypeConfigurationException {
    var older = buildTumorkonferenzExport(olderId, olderMeldedatum, "11111", "praeth");
    var newer = buildTumorkonferenzExport(newerId, newerMeldedatum, "22222", "postop");
    for (var export : List.of(older, newer)) {
      var patient = export.getObds().getMengePatient().getPatient().getFirst();
      patient.getMengeMeldung().getMeldung().getFirst().setMeldungID("same-meldung");
    }

    // the older one arriving last must not make a difference
    for (var exports : List.of(List.of(older, newer), List.of(newer, older))) {
      try (var driver =
          buildStream(
              processor.getMeldungExportObdsV3Processor(), INPUT_TOPIC_NAME, OUTPUT_TOPIC_NAME)) {
        var inputTopic =
            driver.createInputTopic(
                INPUT_TOPIC_NAME, new StringSerializer(), new JacksonJsonSerializer<>());
        var outputTopic =
            driver.createOutputTopic(
                OUTPUT_TOPIC_NAME, new StringDeserializer(), new KafkaFhirDeserializer());

        exports.forEach(export -> inputTopic.pipeInput(export.getId(), export));

        var bundle = (Bundle) outputTopic.readValuesToList().getLast();
        var patient = BundleUtil.toListOfResourcesOfType(ctx, bundle, Patient.class).getFirst();
        assertThat(patient.getAddressFirstRep().getPostalCode()).isEqualTo("22222");
      }
    }
  }

  @Nested
  @TestPropertySource(properties = "fhir.mappings.create-provenance-resources.enabled=true")
  class WithProvenance {

    @Autowired private Obdsv3Processor processor;

    @Test
    void process_shouldKeyEachProvenanceByItsId() throws IOException {
      try (var driver =
          buildStream(
              processor.getMeldungExportObdsV3Processor(), INPUT_TOPIC_NAME, OUTPUT_TOPIC_NAME)) {
        var inputTopic =
            driver.createInputTopic(
                INPUT_TOPIC_NAME, new StringSerializer(), new JacksonJsonSerializer<>());
        var provenanceTopic =
            driver.createOutputTopic(
                "fhir.obds.provenance", new StringDeserializer(), new KafkaFhirDeserializer());

        pipeInput(inputTopic, "key1", "Testpatient_1.xml", obdsResources, "123", 1);

        var records = provenanceTopic.readKeyValuesToList();
        assertThat(records)
            .hasSizeGreaterThan(1)
            .allSatisfy(r -> assertThat(r.key).isEqualTo(r.value.getIdElement().getIdPart()));
        assertThat(records).extracting(r -> r.key).doesNotHaveDuplicates();
      }
    }
  }
}
