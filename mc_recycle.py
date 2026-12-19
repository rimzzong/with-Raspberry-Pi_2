import json
import math
import requests
import paho.mqtt.client as mqtt
from mcpi.minecraft import Minecraft

# ==================== 1. 서버 및 Mobius 설정 ====================
MOBIUS_HOST = "192.168.35.151"  # 노트북 IP
HTTP_PORT   = 7579
CSE_BASE    = "Mobius"
CSE_ID      = "Mobius2"

MQTT_HOST   = "192.168.35.151"
MQTT_PORT   = 1883

AE_NAME     = "ae_recycle"
AE_ID       = f"S{AE_NAME}"
CLIENT_ID   = "mc_recycle_subscriber"

CNT_NAME    = "status"
SUB_RN      = "sub_recycle"

# ==================== 2. 마인크래프트 연결 및 블록 설정 ====================
mc = Minecraft.create()  # localhost:4711 연결

# (블록 ID, 색상 데이터) -> 35: 양털(Wool)
WASTE_BLOCKS = {
    "plastic": (35, 11),  # 파란색 양털 (플라스틱/병)
    "paper":   (35, 13),  # 초록색 양털 (종이류)
    "ewaste":  (35, 14),  # 빨간색 양털 (폐전자제품)
}
DEFAULT_BLOCK = (35, 0)   # 흰색 양털 (기타)

GUIDE_MESSAGES = {
    "plastic": "[안내] 플라스틱/병 인식 -> 파란색 수거 구역에 배출하세요.",
    "paper":   "[안내] 종이류 인식 -> 초록색 수거 구역에 배출하세요.",
    "ewaste":  "[경고] 폐전자제품 인식 -> 일반 쓰레기 혼합 금지! 빨간색 전용 수거함에 배출하세요.",
}

FRONT_DISTANCE = 2        # 캐릭터 정면 몇 칸 앞에 생성할지 설정
last_block_pos = None     # 이전에 생성한 블록 좌표 기억용


# ==================== 3. 시선 정면 좌표 계산 ====================
def get_front_pos():
    """플레이어의 현재 위치와 바라보는 방향을 계산해 화면 바로 앞 좌표를 반환"""
    pos = mc.player.getPos()
    dx, dz = 0.0, 1.0

    # 1순위: 시선 방향 벡터(getDirection) 조회
    try:
        raw = mc.conn.sendReceive(b"player.getDirection").decode().strip()
        parts = [float(v) for v in raw.split(",")]
        horiz = math.hypot(parts[0], parts[2])
        if horiz > 1e-6:
            dx = parts[0] / horiz
            dz = parts[2] / horiz
    except Exception:
        # 2순위: 수평 회전 각도(getRotation)로 계산
        try:
            yaw = float(mc.conn.sendReceive(b"player.getRotation").decode().strip())
            rad = math.radians(yaw)
            dx = -math.sin(rad)
            dz = math.cos(rad)
        except Exception:
            pass

    target_x = math.floor(pos.x + dx * FRONT_DISTANCE)
    target_y = math.floor(pos.y) + 1  # 발밑(y) + 1 = 화면 정중앙(눈높이)
    target_z = math.floor(pos.z + dz * FRONT_DISTANCE)
    return target_x, target_y, target_z


# ==================== 4. 블록 생성 및 채팅 출력 ====================
def place_waste_block(label: str):
    global last_block_pos

    bid, data = WASTE_BLOCKS.get(label, DEFAULT_BLOCK)
    msg = GUIDE_MESSAGES.get(label, f"[알림] 미분류 항목: {label}")

    try:
        target_pos = get_front_pos()

        # 캐릭터가 이동/회전해서 좌표가 바뀌었다면 이전 양털 블록은 공기(0)로 삭제
        if last_block_pos is not None and last_block_pos != target_pos:
            mc.setBlock(*last_block_pos, 0)

        mc.setBlock(*target_pos, bid, data)
        last_block_pos = target_pos

        mc.postToChat(msg)
        print(f"[MC-OK] {label} -> 좌표 {target_pos} 생성 완료")
    except Exception as e:
        print(f"[MC-ERROR] 블록 생성 실패 (마인크래프트 월드 접속 확인): {e}")


# ==================== 5. Mobius 구독 및 MQTT 수신 ====================
def ensure_subscription():
    url = f"http://{MOBIUS_HOST}:{HTTP_PORT}/{CSE_BASE}/{AE_NAME}/{CNT_NAME}"
    headers = {
        "Accept": "application/json",
        "X-M2M-RI": "ri-sub-recycle",
        "X-M2M-Origin": AE_ID,
        "Content-Type": "application/vnd.onem2m-res+json; ty=23",
    }
    payload = {
        "m2m:sub": {
            "rn": SUB_RN,
            "enc": {"net": [3]},
            "nu": [f"mqtt://{MQTT_HOST}/{AE_ID}?ct=json"],
            "exc": 0,
        }
    }
    try:
        res = requests.post(url, headers=headers, json=payload, timeout=5)
        if res.status_code == 201:
            print("[SUB] created")
        elif res.status_code == 409:
            print("[SUB] already exists -> OK")
        else:
            print(f"[SUB-ERROR] {res.status_code}: {res.text}")
    except Exception as e:
        print(f"[SUB-ERROR] Mobius 연결 실패: {e}")


def on_message(client, userdata, msg):
    try:
        payload = json.loads(msg.payload.decode("utf-8"))
        cin = payload["pc"]["m2m:sgn"]["nev"]["rep"]["m2m:cin"]
        label = str(cin["con"]).strip().lower()
        print(f"[NOTI] Waste = {label}")
        if label:
            place_waste_block(label)
    except Exception as e:
        print(f"[PARSE-ERROR] {e}")


if __name__ == "__main__":
    ensure_subscription()

    client = mqtt.Client(client_id=CLIENT_ID, clean_session=True)
    client.on_message = on_message
    client.connect(MQTT_HOST, MQTT_PORT, 60)

    topic = f"/oneM2M/req/{CSE_ID}/{AE_ID}/json"
    client.subscribe(topic, qos=0)
    print(f"[MQTT] Subscribed : {topic}")

    client.loop_forever()