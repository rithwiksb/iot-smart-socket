// ESP32 sketch that reads sensors and POSTs telemetry over WiFi to a backend
#include <WiFi.h>
#include <HTTPClient.h>
#include <DHT.h>
#include <PZEM004Tv30.h>

#define PIR_PIN 13
#define RELAY_PIN 26

#define DHTPIN 14
#define DHTTYPE DHT22

#define RXD2 16
#define TXD2 17

// Configure these for your network and backend
const char* WIFI_SSID = "YOUR_SSID";
const char* WIFI_PASS = "YOUR_PASS";
const char* BACKEND_URL = "http://192.168.1.100:8000/v1/projects/demo/databases/(default)/documents/readings";

DHT dht(DHTPIN, DHTTYPE);
PZEM004Tv30 pzem(Serial2, RXD2, TXD2);

unsigned long lastMotionTime = 0;
const unsigned long relayOffDelay = 7000; // 7 seconds

void connectWifi() {
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  Serial.print("Connecting to WiFi");
  int tries = 0;
  while (WiFi.status() != WL_CONNECTED && tries < 30) {
    delay(500);
    Serial.print('.');
    tries++;
  }
  if (WiFi.status() == WL_CONNECTED) {
    Serial.println();
    Serial.print("Connected, IP: ");
    Serial.println(WiFi.localIP());
  } else {
    Serial.println();
    Serial.println("WiFi connect failed");
  }
}

String jsonFloat(float v) {
  if (isnan(v)) return String("null");
  return String(v, 3);
}

String jsonBool(bool b) {
  return b ? "true" : "false";
}

void postTelemetry(String payload) {
  if (WiFi.status() != WL_CONNECTED) return;
  HTTPClient http;
  http.begin(BACKEND_URL);
  http.addHeader("Content-Type", "application/json");
  int httpCode = http.POST(payload);
  if (httpCode > 0) {
    Serial.print("POST "); Serial.print(httpCode); Serial.print(" ");
    Serial.println(http.getString());
  } else {
    Serial.print("POST failed: "); Serial.println(httpCode);
  }
  http.end();
}

void setup() {
  Serial.begin(115200);

  pinMode(PIR_PIN, INPUT);
  pinMode(RELAY_PIN, OUTPUT);
  digitalWrite(RELAY_PIN, HIGH); // active-low relay off

  dht.begin();

  connectWifi();

  Serial.println("ESP32 Smart Energy Logger starting");
}

void loop() {
  float temperature = dht.readTemperature();
  float humidity = dht.readHumidity();

  int motion = digitalRead(PIR_PIN);
  if (motion == HIGH) {
    lastMotionTime = millis();
    digitalWrite(RELAY_PIN, LOW); // turn on
  }
  if (millis() - lastMotionTime > relayOffDelay) {
    digitalWrite(RELAY_PIN, HIGH); // turn off
  }
  bool relayOn = digitalRead(RELAY_PIN) == LOW;

  float voltage = pzem.voltage();
  float current = pzem.current();
  float power   = pzem.power();
  float energy  = pzem.energy();

  // Build a compact JSON payload matching the dashboard contract
  String payload = "{";
  payload += "\"timestamp_ms\":" + String(millis());
  payload += ",\"temperature\":" + jsonFloat(temperature);
  payload += ",\"humidity\":" + jsonFloat(humidity);
  payload += ",\"motion\":" + jsonBool(motion == HIGH);
  payload += ",\"relay_on\":" + jsonBool(relayOn);
  payload += ",\"voltage\":" + jsonFloat(voltage);
  payload += ",\"current\":" + jsonFloat(current);
  payload += ",\"power\":" + jsonFloat(power);
  payload += ",\"energy\":" + jsonFloat(energy);
  payload += "}";

  Serial.println(payload);
  postTelemetry(payload);

  delay(2000);
}