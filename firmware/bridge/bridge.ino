#include <WiFi.h>
#include <PubSubClient.h>
#include "secrets.h"

const char* CMD_TOPIC   = "robots/turret/cmd";
const char* STATE_TOPIC = "robots/turret/state";

WiFiClient net;
PubSubClient mqtt(net);

void onMessage(char* topic, byte* payload, unsigned int len) {
  Serial.print("MQTT -> serial: ");
  Serial.write(payload, len);
  Serial.println();
  Serial1.write(payload, len);   // forward to the Nano
  Serial1.write('\n');
}

void connectMqtt() {
  while (!mqtt.connected()) {
    Serial.print("Connecting to MQTT... ");
    if (mqtt.connect("turret-xiao")) {
      Serial.println("connected");
      mqtt.subscribe(CMD_TOPIC);
      mqtt.publish(STATE_TOPIC, "online");
    } else {
      Serial.print("failed, state=");
      Serial.println(mqtt.state());
      delay(2000);
    }
  }
}

void setup() {
  Serial.begin(115200);
  Serial1.begin(9600, SERIAL_8N1, D7, D6);   // RX=D7, TX=D6 (Grove UART port)
  pinMode(LED_BUILTIN, OUTPUT);
  digitalWrite(LED_BUILTIN, HIGH);           // LED off until connected

  Serial.print("Connecting to Wi-Fi");
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  while (WiFi.status() != WL_CONNECTED) { delay(250); Serial.print("."); }
  Serial.print("\nWi-Fi connected, IP: ");
  Serial.println(WiFi.localIP());

  mqtt.setServer(MQTT_HOST, 1883);
  mqtt.setCallback(onMessage);
}

void loop() {
  if (!mqtt.connected()) connectMqtt();
  mqtt.loop();
  digitalWrite(LED_BUILTIN, LOW);            // LED on = Wi-Fi + MQTT good

  static String line;                        // serial (Nano) -> MQTT
  while (Serial1.available()) {
    char c = Serial1.read();
    if (c == '\n') {
      Serial.print("serial -> MQTT: ");
      Serial.println(line);
      mqtt.publish(STATE_TOPIC, line.c_str());
      line = "";
    } else if (c != '\r') {
      line += c;
    }
  }
}
