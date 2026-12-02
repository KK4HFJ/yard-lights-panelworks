// Copy this file to secrets.h and fill it in. secrets.h is in .gitignore: never commit it.
#pragma once

#define WIFI_SSID   "your-wifi"
#define WIFI_PASS   "your-wifi-password"

#define MQTT_HOST   "192.168.1.10"     // your broker (a Pi running Mosquitto, say)
#define MQTT_PORT   1883               // 8883 with TLS
#define MQTT_USER   ""                 // leave empty if the broker has no login
#define MQTT_PASS   ""

// For TLS, uncomment and paste your broker's CA certificate (PEM):
// #define MQTT_CA R"EOF(
// -----BEGIN CERTIFICATE-----
// ...
// -----END CERTIFICATE-----
// )EOF"
