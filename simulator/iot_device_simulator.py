"""Smart Office IoT Edge Hub simulator.

Supports two transport modes:
1. Local MQTT broker (e.g., Eclipse Mosquitto) via ``MQTT_BROKER_URL=mqtt://host:port``
2. AWS IoT Core mTLS X.509 via ``--endpoint``, ``--cert``, ``--key``, ``--ca``

Unified topics (SRS FR-04..FR-07):
- Telemetry (Device -> Cloud): smart-office/{officeId}/{roomId}/telemetry
- Config    (Cloud -> Device): smart-office/{officeId}/{roomId}/config
- Shadow    (Device -> Cloud): $aws/things/{thingName}/shadow/update
"""

from __future__ import annotations

import argparse
import json
import os
import random
import signal
import sys
import time
from typing import Any
from urllib.parse import urlparse


def telemetry_topic(office_id: str, room_id: str) -> str:
    return f"smart-office/{office_id}/{room_id}/telemetry"


def config_topic(office_id: str, room_id: str) -> str:
    return f"smart-office/{office_id}/{room_id}/config"


def shadow_update_topic(thing_name: str) -> str:
    return f"$aws/things/{thing_name}/shadow/update"


class SimulatedRoomState:
    """In-memory state machine mimicking an ESP32 Smart Office hub."""

    def __init__(self, office_id: str, room_id: str, thing_name: str) -> None:
        self.office_id = office_id
        self.room_id = room_id
        self.thing_name = thing_name
        self.device_status = "ON"
        self.target_temperature = 25.0
        self.target_humidity = 55.0
        self.target_light = 300
        self.auto_control = "OFF"
        self.temperature = 25.0
        self.humidity = 55.0
        self.light = 300

    def apply_command(self, payload: dict[str, Any]) -> None:
        if payload.get("action") == "SET_STATE" and payload.get("state") in {"ON", "OFF"}:
            self.device_status = payload["state"]
        if "temp" in payload:
            self.target_temperature = float(payload["temp"])
        if "hum" in payload:
            self.target_humidity = float(payload["hum"])
        if "light" in payload:
            self.target_light = int(payload["light"])
        if "autoControl" in payload:
            self.auto_control = str(payload["autoControl"])

    def next_telemetry(self, anomaly: bool = False) -> dict[str, Any]:
        if anomaly:
            self.temperature = round(random.uniform(36.0, 42.0), 2)
            self.humidity = round(random.uniform(86.0, 96.0), 2)
        else:
            self.temperature = round(self.target_temperature + random.uniform(-1.2, 1.2), 2)
            self.humidity = round(self.target_humidity + random.uniform(-3.0, 3.0), 2)
        self.light = max(0, int(self.target_light + random.randint(-40, 40)))
        return {
            "officeId": self.office_id,
            "roomId": self.room_id,
            "thingName": self.thing_name,
            "timestamp": int(time.time()),
            "temperature": self.temperature,
            "humidity": self.humidity,
            "light": self.light,
            "deviceStatus": self.device_status,
        }

    def shadow_payload(self, connection_status: str = "ONLINE") -> dict[str, Any]:
        return {
            "state": {
                "reported": {
                    "deviceStatus": self.device_status,
                    "connectionStatus": connection_status,
                    "autoControl": self.auto_control,
                    "targetTemperature": self.target_temperature,
                    "targetHumidity": self.target_humidity,
                    "targetLight": self.target_light,
                }
            }
        }


def run_local_mqtt(args: argparse.Namespace, state: SimulatedRoomState) -> None:
    import paho.mqtt.client as mqtt

    parsed = urlparse(args.broker_url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or 1883

    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2,
        client_id=state.thing_name,
    )
    lwt_payload = json.dumps(state.shadow_payload("OFFLINE"))
    client.will_set(shadow_update_topic(state.thing_name), lwt_payload, qos=1, retain=False)

    sub_topic = config_topic(state.office_id, state.room_id)
    pub_topic = telemetry_topic(state.office_id, state.room_id)

    def on_connect(cli: Any, _userdata: Any, _flags: Any, reason_code: Any, _props: Any) -> None:
        print(f"[MQTT] Connected to {host}:{port} (rc={reason_code})")
        cli.subscribe(sub_topic, qos=1)
        cli.publish(
            shadow_update_topic(state.thing_name),
            json.dumps(state.shadow_payload("ONLINE")),
            qos=1,
        )

    def on_message(_cli: Any, _userdata: Any, msg: Any) -> None:
        try:
            payload = json.loads(msg.payload.decode("utf-8"))
            state.apply_command(payload)
            print(f"[CONFIG] {msg.topic} -> {payload}")
        except Exception as exc:
            print(f"[CONFIG ERROR] {exc}", file=sys.stderr)

    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(host, port, keepalive=60)
    client.loop_start()

    running = True

    def _stop(_sig: int, _frame: Any) -> None:
        nonlocal running
        running = False

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    sent = 0
    try:
        while running and (args.count <= 0 or sent < args.count):
            data = state.next_telemetry(anomaly=args.anomaly)
            client.publish(pub_topic, json.dumps(data), qos=1)
            print(f"[TELEMETRY] {pub_topic} -> {data}")
            sent += 1
            time.sleep(args.interval)
    finally:
        info = client.publish(
            shadow_update_topic(state.thing_name),
            json.dumps(state.shadow_payload("OFFLINE")),
            qos=1,
        )
        info.wait_for_publish(timeout=2)
        client.loop_stop()
        client.disconnect()


def run_aws_iot(args: argparse.Namespace, state: SimulatedRoomState) -> None:
    from awscrt import mqtt
    from awsiot import mqtt_connection_builder

    lwt_payload = json.dumps(state.shadow_payload("OFFLINE")).encode("utf-8")
    conn = mqtt_connection_builder.mtls_from_path(
        endpoint=args.endpoint,
        cert_filepath=args.cert,
        pri_key_filepath=args.key,
        ca_filepath=args.ca,
        client_id=state.thing_name,
        clean_session=False,
        keep_alive_secs=30,
        will=mqtt.Will(
            topic=shadow_update_topic(state.thing_name),
            qos=mqtt.QoS.AT_LEAST_ONCE,
            payload=lwt_payload,
            retain=False,
        ),
    )

    conn.connect().result()
    sub_topic = config_topic(state.office_id, state.room_id)
    pub_topic = telemetry_topic(state.office_id, state.room_id)

    def on_message(_topic: str, payload: bytes, **_kwargs: Any) -> None:
        try:
            data = json.loads(payload.decode("utf-8"))
            state.apply_command(data)
            print(f"[CONFIG] {_topic} -> {data}")
        except Exception as exc:
            print(f"[CONFIG ERROR] {exc}", file=sys.stderr)

    sub_future, _ = conn.subscribe(
        topic=sub_topic,
        qos=mqtt.QoS.AT_LEAST_ONCE,
        callback=on_message,
    )
    sub_future.result()

    conn.publish(
        topic=shadow_update_topic(state.thing_name),
        payload=json.dumps(state.shadow_payload("ONLINE")),
        qos=mqtt.QoS.AT_LEAST_ONCE,
    )

    sent = 0
    try:
        while args.count <= 0 or sent < args.count:
            data = state.next_telemetry(anomaly=args.anomaly)
            conn.publish(
                topic=pub_topic,
                payload=json.dumps(data),
                qos=mqtt.QoS.AT_LEAST_ONCE,
            )
            print(f"[TELEMETRY] {pub_topic} -> {data}")
            sent += 1
            time.sleep(args.interval)
    except KeyboardInterrupt:
        pass
    finally:
        conn.publish(
            topic=shadow_update_topic(state.thing_name),
            payload=json.dumps(state.shadow_payload("OFFLINE")),
            qos=mqtt.QoS.AT_LEAST_ONCE,
        )
        conn.disconnect().result()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Smart Office IoT Edge Hub Simulator")
    parser.add_argument("--office-id", default=os.environ.get("OFFICE_ID", "office-01"))
    parser.add_argument("--room-id", default=os.environ.get("ROOM_ID", "room-101"))
    parser.add_argument("--thing-name", default=os.environ.get("THING_NAME", "Office01_room-101"))
    parser.add_argument("--interval", type=float, default=5.0, help="Seconds between telemetry messages")
    parser.add_argument("--count", type=int, default=0, help="Number of messages to send (0 = infinite)")
    parser.add_argument("--anomaly", action="store_true", help="Emit out-of-range readings to test alerts")
    parser.add_argument(
        "--broker-url",
        default=os.environ.get("MQTT_BROKER_URL", ""),
        help="Local MQTT broker URL (e.g. mqtt://127.0.0.1:1883)",
    )
    parser.add_argument("--endpoint", default=os.environ.get("AWS_IOT_ENDPOINT", ""))
    parser.add_argument("--cert", default=os.environ.get("IOT_CERT_PATH", ""))
    parser.add_argument("--key", default=os.environ.get("IOT_KEY_PATH", ""))
    parser.add_argument("--ca", default=os.environ.get("IOT_CA_PATH", "AmazonRootCA1.pem"))
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    state = SimulatedRoomState(args.office_id, args.room_id, args.thing_name)
    if args.broker_url:
        run_local_mqtt(args, state)
    elif args.endpoint and args.cert and args.key:
        run_aws_iot(args, state)
    else:
        print(
            "Provide either --broker-url (local Mosquitto) or --endpoint/--cert/--key (AWS IoT Core).",
            file=sys.stderr,
        )
        sys.exit(2)


if __name__ == "__main__":
    main()
