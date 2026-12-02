// yard_light.ino - an outdoor light that knows dusk from a burglar.
//
// A PIR and a light sensor decide the lamp's brightness right here on the ESP32, so the
// lights work with Wi-Fi, the broker or the PC down. MQTT only reports what happened and
// carries the alarm panel's arm/disarm.
//
// Board: any ESP32 or ESP32-S3 (Arduino core 3.x). Libraries (Library Manager):
//   PubSubClient (Nick O'Leary), ArduinoJson 7 (Benoit Blanchon), Adafruit NeoPixel (pixel lamps)
//
// Topics (NODE = NODE_NAME in config.h):
//   home/yard/NODE/status        online / offline (Last Will)               retained
//   home/yard/NODE/state         JSON: level, dark, light, motion, mode...  retained
//   home/yard/NODE/event         JSON: {"ev":"motion"} ...                  not retained
//   home/yard/NODE/config        JSON: the settings in use                  retained
//   home/yard/NODE/light/set     AUTO / ON / OFF                            (to the node)
//   home/yard/NODE/config/set    JSON with any settings to change           (to the node)
//   home/alarm/mode              OFF / HOME / AWAY, from the panel          retained
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>
#include <Preferences.h>
#include <Wire.h>
#include <time.h>
#include <math.h>

#include "config.h"
#include "secrets.h"
#include "yardlight.h"
#include "sun.h"

#if defined(LAMP_PIXELS) && !defined(LAMP_PWM)
  #include <Adafruit_NeoPixel.h>
  Adafruit_NeoPixel pixels(LAMP_PIXELS, PIN_PIXELS, NEO_GRB + NEO_KHZ800);
#endif

static const String ROOT = String("home/yard/") + NODE_NAME;

yard::Light logic;
Preferences prefs;

// ---- messages between the light loop and the network task ---------------------------
// Only the network task touches WiFi and PubSubClient. The light loop hands it messages
// through a queue and never waits on the network.
struct OutMsg { char topic[64]; char payload[320]; bool retain; };
struct InMsg  { char topic[64]; char payload[200]; };
QueueHandle_t outQ, inQ;
volatile bool mqttUp = false;
volatile int  wifiRssi = 0;
volatile uint32_t netBeat = 0;     // the network task stamps this every pass; the loop watches it
volatile bool wifiUp = false;
uint32_t netfixCount = 0;          // watchdog restarts so far, kept in Preferences

void send(const String& topic, const String& payload, bool retain) {
  OutMsg m;
  strlcpy(m.topic, topic.c_str(), sizeof m.topic);
  strlcpy(m.payload, payload.c_str(), sizeof m.payload);
  m.retain = retain;
  xQueueSend(outQ, &m, 0);          // queue full (network down a long time): drop it
}

// ---- the network task ------------------------------------------------------------------
#ifdef MQTT_CA
WiFiClientSecure net;
#else
WiFiClient net;
#endif
PubSubClient mqtt(net);

void onMessage(char* topic, byte* payload, unsigned int len) {
  InMsg m;
  strlcpy(m.topic, topic, sizeof m.topic);
  len = min(len, (unsigned int)(sizeof m.payload - 1));
  memcpy(m.payload, payload, len); m.payload[len] = 0;
  xQueueSend(inQ, &m, 0);
}

void netTask(void*) {
#ifdef MQTT_CA
  net.setCACert(MQTT_CA);
  net.setHandshakeTimeout(10);      // seconds (the core's default is 120)
#endif
  net.setTimeout(5000);             // ms, for every socket read and write (default 30 s):
                                    // a dead socket mustn't hold the task for minutes
  mqtt.setServer(MQTT_HOST, MQTT_PORT);
  mqtt.setCallback(onMessage);
  mqtt.setBufferSize(512);
  mqtt.setSocketTimeout(5);
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  uint32_t lastTry = 0;
  for (;;) {
    netBeat = millis();
    wifiUp = WiFi.status() == WL_CONNECTED;
    if (wifiUp) {
      wifiRssi = WiFi.RSSI();
      if (!mqtt.connected()) {
        mqttUp = false;
        if (millis() - lastTry > 5000) {
          lastTry = millis();
          String id = String("yard-") + NODE_NAME + "-" + String((uint32_t)ESP.getEfuseMac(), HEX);
          String will = ROOT + "/status";
          const char* user = strlen(MQTT_USER) ? MQTT_USER : nullptr;
          const char* pass = strlen(MQTT_PASS) ? MQTT_PASS : nullptr;
          if (mqtt.connect(id.c_str(), user, pass, will.c_str(), 1, true, "offline")) {
            mqtt.publish(will.c_str(), "online", true);
            mqtt.subscribe("home/alarm/mode");
            mqtt.subscribe((ROOT + "/light/set").c_str());
            mqtt.subscribe((ROOT + "/config/set").c_str());
            mqttUp = true;
            Serial.println("MQTT connected");
          } else {
            Serial.printf("MQTT connect failed (state %d), retrying\n", mqtt.state());
          }
        }
      } else {
        mqtt.loop();
        OutMsg m;
        while (xQueueReceive(outQ, &m, 0) == pdTRUE) {
          netBeat = millis();
          if (!mqtt.publish(m.topic, m.payload, m.retain)) { mqtt.disconnect(); break; }   // reconnect next pass
        }
      }
    } else {
      mqttUp = false;
    }
    vTaskDelay(pdMS_TO_TICKS(20));
  }
}

// ---- the light sensor --------------------------------------------------------------------
#if defined(SENSOR_BH1750)
const char* UNIT = "lx";
bool bhStarted = false;
bool readLight(float* value) {
  // BH1750 at 0x23: continuous high-resolution mode, 1 lx steps, a new reading every 120 ms.
  if (!bhStarted) {
    Wire.beginTransmission(0x23); Wire.write(0x10);
    bhStarted = Wire.endTransmission() == 0;
    if (!bhStarted) return false;
  }
  if (Wire.requestFrom(0x23, 2) != 2) { bhStarted = false; return false; }
  uint16_t raw = (Wire.read() << 8) | Wire.read();
  *value = raw / 1.2f;                        // the datasheet's counts-to-lux factor
  return true;
}
#else
const char* UNIT = "%";
uint32_t zeroSince = 0;
bool readLight(float* value) {
  // The LDR module's output rises with light. Average 8 readings to take out ADC noise.
  uint32_t sum = 0;
  for (int i = 0; i < 8; i++) sum += analogRead(PIN_LDR);
  float raw = sum / 8.0f;
#if defined(LDR_INVERT)
  *value = (4095.0f - raw) * 100.0f / 4095.0f;   // this module reads lower in brighter light
#else
  *value = raw * 100.0f / 4095.0f;
#endif
  // A reading stuck at 0 for a minute means a broken wire or a dead module.
  // (A floating pin can read anything, so an LDR can't report every fault; a BH1750 can.)
  if (raw > 2) { zeroSince = 0; return true; }
  if (!zeroSince) zeroSince = millis();
  return millis() - zeroSince < 60000;
}
#endif

// ---- the lamp ------------------------------------------------------------------------------
// Our eyes aren't linear: 15 % of the power looks like about 40 % brightness. The gamma
// curve maps "percent brightness" to "percent power" so the steps look even.
float gammaPower(float pct) { return powf(pct / 100.0f, 2.2f); }

void lampBegin() {
#if defined(LAMP_PWM)
  ledcAttach(PIN_LAMP, 20000, 10);           // 20 kHz (silent), 10-bit
  ledcWrite(PIN_LAMP, 0);
#else
  pixels.begin(); pixels.clear(); pixels.show();
#endif
}

void lampWrite(float pct) {
  float p = gammaPower(pct);
#if defined(LAMP_PWM)
  ledcWrite(PIN_LAMP, (uint32_t)lroundf(p * 1023));
#else
  uint32_t c = pixels.Color(lroundf(PIXEL_R * p), lroundf(PIXEL_G * p), lroundf(PIXEL_B * p));
  for (int i = 0; i < LAMP_PIXELS; i++) pixels.setPixelColor(i, c);
  pixels.show();
#endif
}

// ---- the sun ---------------------------------------------------------------------------------
bool clockSet() { return time(nullptr) > 1700000000; }    // NTP has answered
double riseUtc = 0, setUtc = 0; int sunDay = -1; bool sunOk = false;
void sunUpdate(bool* known, bool* down) {
  *known = false; *down = false;
  if (!clockSet()) return;
  time_t now = time(nullptr);
  struct tm u; gmtime_r(&now, &u);
  if (u.tm_yday != sunDay) {
    sunDay = u.tm_yday;
    sunOk = sun::riseSet(u.tm_year + 1900, u.tm_mon + 1, u.tm_mday, SITE_LAT, SITE_LON, &riseUtc, &setUtc);
  }
  if (!sunOk) return;
  *known = true;
  *down = sun::isDown(u.tm_hour * 60 + u.tm_min + u.tm_sec / 60.0, riseUtc, setUtc);
}
String localHHMM(double utcMin) {                 // today's sunrise/sunset, in local time
  if (!clockSet() || !sunOk) return "--:--";
  time_t now = time(nullptr);
  time_t t = now - (now % 86400) + (time_t)lround(utcMin * 60);
  struct tm l; localtime_r(&t, &l);
  char b[6]; strftime(b, sizeof b, "%H:%M", &l);
  return b;
}

String localClock() {                            // "21:04" local time, or "" before NTP answers
  if (!clockSet()) return "";
  time_t now = time(nullptr);
  struct tm l; localtime_r(&now, &l);
  char b[6]; strftime(b, sizeof b, "%H:%M", &l);
  return b;
}

// ---- settings --------------------------------------------------------------------------------
void loadSettings() {
  prefs.begin("yard", false);
  auto& c = logic.cfg;
  c.glow     = prefs.getUChar("glow", 15);
  c.hold_s   = prefs.getUInt("hold", 180);
  c.dark_on  = prefs.getFloat("dark_on", DEFAULT_DARK_ON);
  c.dark_off = prefs.getFloat("dark_off", DEFAULT_DARK_OFF);
  c.flash    = prefs.getBool("flash", true);
}

String configJson() {
  auto& c = logic.cfg;
  JsonDocument d;
  d["glow"] = c.glow; d["hold"] = c.hold_s; d["dark_on"] = c.dark_on; d["dark_off"] = c.dark_off;
  d["flash"] = c.flash; d["unit"] = UNIT; d["lat"] = SITE_LAT; d["lon"] = SITE_LON;
  String s; serializeJson(d, s); return s;
}

void applyConfig(const char* json) {
  JsonDocument d;
  if (deserializeJson(d, json)) return;           // not JSON: ignore it
  auto& c = logic.cfg;
  if (d["glow"].is<int>())       { c.glow = constrain(d["glow"].as<int>(), 0, 100); prefs.putUChar("glow", c.glow); }
  if (d["hold"].is<int>())       { c.hold_s = constrain(d["hold"].as<int>(), 10, 3600); prefs.putUInt("hold", c.hold_s); }
  if (d["dark_on"].is<float>())  { c.dark_on = d["dark_on"]; prefs.putFloat("dark_on", c.dark_on); }
  if (d["dark_off"].is<float>()) { c.dark_off = d["dark_off"]; prefs.putFloat("dark_off", c.dark_off); }
  if (c.dark_off <= c.dark_on)   { c.dark_off = c.dark_on * 2 + 1; prefs.putFloat("dark_off", c.dark_off); }
  if (d["flash"].is<bool>())     { c.flash = d["flash"]; prefs.putBool("flash", c.flash); }
  send(ROOT + "/config", configJson(), true);     // echo what we actually took
}

// ---- messages from MQTT ---------------------------------------------------------------------
void handleIncoming() {
  InMsg m;
  while (xQueueReceive(inQ, &m, 0) == pdTRUE) {
    String t = m.topic, p = m.payload;
    p.trim(); p.toUpperCase();
    if (t == "home/alarm/mode") {
      // Only OFF / HOME / AWAY change the mode. An empty message (a cleared retained mode) or a
      // garbled one must not disarm the yard, nor overwrite the saved mode. (Found on the bench.)
      yard::Mode md;
      if (p == "AWAY") md = yard::MODE_AWAY;
      else if (p == "HOME") md = yard::MODE_HOME;
      else if (p == "OFF") md = yard::MODE_OFF;
      else continue;
      if (md != logic.mode()) { logic.setMode(md, millis()); prefs.putUChar("mode", md); }
    } else if (t == ROOT + "/light/set") {
      if (p == "ON") logic.setManual(yard::MAN_ON, millis());
      else if (p == "OFF") logic.setManual(yard::MAN_OFF, millis());
      else if (p == "AUTO") logic.setManual(yard::MAN_AUTO, millis());
    } else if (t == ROOT + "/config/set") {
      applyConfig(m.payload);
    }
  }
}

// ---- reports --------------------------------------------------------------------------------
float lightNow = 0; bool lightOk = true; bool motionNow = false; bool sunKnown = false;
String lastKey; uint32_t lastState = 0;

void publishState(bool force) {
  // Publish on any change that matters, and every 30 s anyway (the panel's heartbeat).
  char key[64];
  // While the alarm flashes, the level changes twice a second: report "flash" once instead of
  // every edge (62 messages in 30 s on the bench), and let the panel draw the flashing.
  int lvlKey = logic.flashing() ? 255 : logic.level();
  snprintf(key, sizeof key, "%d%d%d%d%d%d%d%d", lvlKey, logic.dark(), motionNow, logic.mode(),
           logic.alarm(), logic.manual(), lightOk, logic.testing());
  if (!force && lastKey == key && millis() - lastState < 30000) return;
  lastKey = key; lastState = millis();
  JsonDocument d;
  d["level"] = logic.flashing() ? 100 : logic.level(); d["dark"] = logic.dark();
  d["flash"] = logic.flashing();
  d["light"] = roundf(lightNow * 10) / 10; d["unit"] = UNIT; d["light_ok"] = lightOk;
  d["src"] = lightOk ? "sensor" : (sunKnown ? "sun" : "last");
  d["motion"] = motionNow; d["mode"] = yard::modeName(logic.mode());
  d["alarm"] = logic.alarm(); d["manual"] = yard::manualName(logic.manual());
  d["testing"] = logic.testing();
  d["rise"] = localHHMM(riseUtc); d["set"] = localHHMM(setUtc);
  d["rssi"] = wifiRssi; d["up"] = millis() / 1000;
  d["netfix"] = netfixCount;                     // watchdog restarts so far (0 is good)
  String clk = localClock();
  if (clk.length()) d["clock"] = clk;
  String s; serializeJson(d, s);
  send(ROOT + "/state", s, true);
}

void publishEvents(uint16_t ev) {
  struct { uint16_t bit; const char* name; } names[] = {
    {yard::EV_MOTION, "motion"}, {yard::EV_DUSK, "dusk"}, {yard::EV_DAWN, "dawn"},
    {yard::EV_ALARM, "alarm"}, {yard::EV_SENSOR_FAULT, "sensor_fault"}, {yard::EV_SENSOR_OK, "sensor_ok"},
    {yard::EV_SELF_LIGHT, "self_light"}, {yard::EV_MANUAL_END, "manual_end"}};
  for (auto& n : names) {
    if (!(ev & n.bit)) continue;
    char b[128];
    String clk = localClock();
    snprintf(b, sizeof b, "{\"ev\":\"%s\",\"light\":%.1f,\"level\":%d,\"clock\":\"%s\"}",
             n.name, lightNow, logic.level(), clk.c_str());
    send(ROOT + "/event", b, false);
    Serial.printf("event: %s\n", n.name);
  }
}

// ---- network watchdog --------------------------------------------------------------------
// On the bench (2 Dec) the MQTT side once went quiet with no error and no retry while the
// lights carried on, until a reset. So the light loop watches the network task: if it stops
// ticking for 90 s, or Wi-Fi is up but MQTT has been down for 10 minutes, the board restarts.
// The lamp is dark for about a second; the arm mode and settings come back from flash.
uint32_t mqttDownSince = 0;
void netWatchdog(uint32_t now) {
  if (now < 120000) return;                                  // give it 2 minutes after boot
  const char* why = nullptr;
  // signed: the task may stamp netBeat just after we read millis(), which must not wrap
  if ((int32_t)(now - netBeat) > 90000) why = "network task stuck 90 s";
  if (mqttUp || !wifiUp) mqttDownSince = 0;
  else if (!mqttDownSince) mqttDownSince = now;
  else if (now - mqttDownSince > 600000) why = "Wi-Fi up, no MQTT for 10 min";
  if (!why) return;
  Serial.printf("watchdog: %s, restarting\n", why);
  prefs.putUInt("netfix", netfixCount + 1);
  prefs.putString("why", why);
  delay(100);
  ESP.restart();
}

// ---- setup and loop ---------------------------------------------------------------------------
float shown = 0;           // what the lamp is showing now (it fades towards the target)
uint32_t lastLoop = 0, lastSense = 0;

void setup() {
  Serial.begin(115200);
  delay(200);
  Serial.printf("\nyard_light: node %s\n", NODE_NAME);
  pinMode(PIN_PIR, INPUT_PULLDOWN);
#if defined(SENSOR_BH1750)
  Wire.begin(PIN_SDA, PIN_SCL);
#else
  analogReadResolution(12);
  analogSetPinAttenuation(PIN_LDR, ADC_11db);
#endif
  lampBegin();
  loadSettings();
  netfixCount = prefs.getUInt("netfix", 0);
  String lastWhy = prefs.getString("why", "");
  if (lastWhy.length()) { Serial.printf("last watchdog restart: %s (%lu so far)\n", lastWhy.c_str(), (unsigned long)netfixCount); prefs.remove("why"); }

  readLight(&lightNow);
  logic.begin(millis(), lightNow < logic.cfg.dark_on);   // decide at power-up, no settle wait
  // Come back armed the way we were: a power cut mustn't disarm the yard.
  logic.setMode((yard::Mode)prefs.getUChar("mode", yard::MODE_OFF), millis());

  configTzTime(SITE_TZ, "pool.ntp.org", "time.nist.gov");
  outQ = xQueueCreate(16, sizeof(OutMsg));
  inQ  = xQueueCreate(8, sizeof(InMsg));
  xTaskCreatePinnedToCore(netTask, "net", 8192, nullptr, 1, nullptr, 0);
  send(ROOT + "/config", configJson(), true);
}

void loop() {
  uint32_t now = millis();
  if (now - lastLoop < 20) return;               // 50 updates a second is plenty
  float dt = (now - lastLoop) / 1000.0f;
  lastLoop = now;

  handleIncoming();
  motionNow = digitalRead(PIN_PIR) == HIGH;
  if (now - lastSense >= 250) {                  // the light sensor, four times a second
    lastSense = now;
    lightOk = readLight(&lightNow);
  }
  bool sunDown;
  sunUpdate(&sunKnown, &sunDown);

  yard::Inputs in{now, motionNow, lightNow, lightOk, sunKnown, sunDown};
  uint8_t target = logic.update(in);
  uint16_t ev = logic.takeEvents();
  if (ev) publishEvents(ev);

  // Fade: up to full in about 1.5 s, down in about 4 s. Flashing and dawn tests jump.
  if (logic.flashing() || logic.testing()) shown = target;
  else if (shown < target) shown = min((float)target, shown + 66.0f * dt);
  else if (shown > target) shown = max((float)target, shown - 25.0f * dt);
  lampWrite(shown);

  publishState(ev != 0);
  netWatchdog(now);
}
