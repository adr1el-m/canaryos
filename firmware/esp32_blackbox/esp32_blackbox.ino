/*
 * CanaryOS — ESP32 Wireless Black-Box Flight Recorder & Remote Chaos Trigger
 *
 * Zero extra wiring required! Uses the standard ESP32 DevKit's built-in hardware:
 *   - Built-in Blue LED (GPIO 2): Solid during healthy prod, rapid strobe during rollback!
 *   - Built-in BOOT Button (GPIO 0): Press to trigger a live Chaos & Rollback Drill remotely!
 *   - Built-in Wi-Fi HTTP Server (port 80): Live Independent Coroner Timeline proving exact
 *     AdmiralOS crash-to-rollback recovery milliseconds even while Pi 5 containers restart.
 */

#include <WiFi.h>
#include <WebServer.h>
#include <HTTPClient.h>

// ---- Edit these 3 lines before flashing to your ESP32 ----
const char *WIFI_SSID   = "YOUR_WIFI_SSID";
const char *WIFI_PASS   = "YOUR_WIFI_PASSWORD";
const char *CANARY_BASE = "http://192.168.1.100:8080"; // Your Pi 5 IP on LAN
// ----------------------------------------------------------

const uint8_t PIN_LED      = 2;
const uint8_t PIN_BOOT_BTN = 0;

WebServer server(80);

bool canaryHealthy         = false;
bool inOutage              = false;
unsigned long outageStart  = 0;
float lastRecoverySeconds  = 0.0f;
int totalRollbacksObserved = 0;
String lastReleaseSeen     = "unknown";
String eventLogHtml        = "";

void prependEvent(const String &tag, const String &detail) {
  String row = "<li><strong>[" + String(millis() / 1000.0f, 1) + "s] " + tag + "</strong> &mdash; " + detail + "</li>";
  eventLogHtml = row + eventLogHtml;
  if (eventLogHtml.length() > 3800) {
    eventLogHtml = eventLogHtml.substring(0, 3800);
  }
}

void triggerRemoteChaosDrill() {
  HTTPClient http;
  http.setTimeout(1500);
  http.begin(String(CANARY_BASE) + "/api/drill/start");
  int code = http.POST("");
  http.end();
  prependEvent("REMOTE_DRILL_TRIGGERED", "Sent POST /api/drill/start (HTTP " + String(code) + ")");
}

void pollCanaryHealth() {
  HTTPClient http;
  http.setTimeout(900);
  http.begin(String(CANARY_BASE) + "/healthz");
  int code = http.GET();
  String body = (code > 0) ? http.getString() : "";
  http.end();

  bool healthyNow = (code == 200);
  int verIdx = body.indexOf("\"release_version\":\"");
  if (verIdx >= 0) {
    int start = verIdx + 19;
    int end = body.indexOf('"', start);
    if (end > start) lastReleaseSeen = body.substring(start, end);
  }

  if (!healthyNow && !inOutage) {
    inOutage = true;
    outageStart = millis();
    prependEvent("PROBATION_FAILURE_OBSERVED", "HTTP " + String(code) + " on " + lastReleaseSeen);
  } else if (healthyNow && inOutage) {
    inOutage = false;
    lastRecoverySeconds = (millis() - outageStart) / 1000.0f;
    totalRollbacksObserved++;
    prependEvent(
      "ADMIRAL_ROLLBACK_VERIFIED",
      "Recovered to " + lastReleaseSeen + " in " + String(lastRecoverySeconds, 2) + "s"
    );
  }
  canaryHealthy = healthyNow;
}

void handleRoot() {
  String html = "<!DOCTYPE html><html><head><meta charset='utf-8'/>"
                "<meta http-equiv='refresh' content='1'/>"
                "<title>ESP32 Black-Box Coroner</title>"
                "<style>body{background:#0b101b;color:#e2e8f0;font-family:sans-serif;padding:20px;}"
                ".ok{color:#34d399;}.bad{color:#f87171;}li{margin-bottom:6px;}</style></head><body>"
                "<h2>ESP32 Independent Fleet Black-Box Flight Recorder</h2>"
                "<p>Target: <code>" + String(CANARY_BASE) + "</code> | Status: <strong class='" +
                String(canaryHealthy ? "ok'>HEALTHY" : "bad'>PROBATION / ROLLING BACK") + "</strong></p>"
                "<p>Active Release: <strong>" + lastReleaseSeen + "</strong> | "
                "Rollbacks Witnessed: <strong>" + String(totalRollbacksObserved) + "</strong> | "
                "Last Recovery Time: <strong>" + String(lastRecoverySeconds, 2) + "s</strong></p>"
                "<form method='POST' action='/drill'><button style='padding:10px 14px;font-weight:bold;'>"
                "Trigger Remote Chaos Drill</button></form>"
                "<h3>Forensic Timeline</h3><ul>" + eventLogHtml + "</ul></body></html>";
  server.send(200, "text/html", html);
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_LED, OUTPUT);
  pinMode(PIN_BOOT_BTN, INPUT_PULLUP);

  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  Serial.print("Connecting ESP32 Black-Box to Wi-Fi");
  while (WiFi.status() != WL_CONNECTED) {
    digitalWrite(PIN_LED, !digitalRead(PIN_LED));
    delay(300);
    Serial.print(".");
  }
  Serial.println("\nESP32 Black-Box IP: " + WiFi.localIP().toString());
  prependEvent("BLACKBOX_BOOT", "Listening at http://" + WiFi.localIP().toString());

  server.on("/", HTTP_GET, handleRoot);
  server.on("/drill", HTTP_POST, []() {
    triggerRemoteChaosDrill();
    server.sendHeader("Location", "/");
    server.send(303);
  });
  server.begin();
}

unsigned long lastPollMs = 0;
int lastBtn = HIGH;

void loop() {
  server.handleClient();

  int btn = digitalRead(PIN_BOOT_BTN);
  if (btn == LOW && lastBtn == HIGH) {
    triggerRemoteChaosDrill();
  }
  lastBtn = btn;

  if (millis() - lastPollMs >= 500UL) {
    lastPollMs = millis();
    if (WiFi.status() == WL_CONNECTED) {
      pollCanaryHealth();
    }
  }

  if (canaryHealthy) {
    digitalWrite(PIN_LED, HIGH);
  } else {
    digitalWrite(PIN_LED, (millis() / 120) % 2);
  }
}
