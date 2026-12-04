void setup() {
  Serial.begin(115200);
  pinMode(LED_BUILTIN, OUTPUT);
}

void loop() {
  digitalWrite(LED_BUILTIN, LOW);   // XIAO's LED is on when LOW
  Serial.println("Hello from XIAO");
  delay(500);
  digitalWrite(LED_BUILTIN, HIGH);
  delay(500);
}
