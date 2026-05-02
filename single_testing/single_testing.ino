/*
  MQ Sensor Raw Value Tester
  --------------------------
  Works with any MQ-series sensor (MQ-2, MQ-3, MQ-4, MQ-5, MQ-6,
  MQ-7, MQ-8, MQ-9, MQ-135, etc.)

  Wiring (MQ sensor module -> Arduino):
    VCC -> 5V
    GND -> GND
    AO  -> A0   (analog output)
    DO  -> not used

  Note: MQ sensors need a warm-up period.
        - First-time use: 24-48 hours
        - Normal use:     1-3 minutes before readings stabilize
*/

const int MQ_PIN = A0;           // Analog pin connected to sensor's AO
const int WARMUP_SECONDS = 20;   // Short warm-up before printing readings
const unsigned long SAMPLE_INTERVAL_MS = 500;  // How often to read

void setup() {
  Serial.begin(9600);
  pinMode(MQ_PIN, INPUT);

  Serial.println(F("=== MQ Sensor Raw Value Tester ==="));
  Serial.print(F("Warming up sensor for "));
  Serial.print(WARMUP_SECONDS);
  Serial.println(F(" seconds..."));

  for (int i = WARMUP_SECONDS; i > 0; i--) {
    Serial.print(F("  "));
    Serial.print(i);
    Serial.println(F("s remaining"));
    delay(1000);
  }

  Serial.println(F("Warm-up done. Starting readings..."));
  Serial.println(F("---------------------------------"));
  Serial.println(F("Raw (0-1023) | Voltage (V) | Percent (%)"));
}

void loop() {
  int rawValue = analogRead(MQ_PIN);

  // Convert raw ADC to voltage (assumes 5V reference, 10-bit ADC)
  float voltage = rawValue * (5.0 / 1023.0);

  // Convert raw ADC to percentage of full scale
  float percent = (rawValue / 1023.0) * 100.0;

  Serial.print(rawValue);
  Serial.print(F("\t\t"));
  Serial.print(voltage, 3);
  Serial.print(F("\t\t"));
  Serial.println(percent, 1);

  delay(SAMPLE_INTERVAL_MS);
}
