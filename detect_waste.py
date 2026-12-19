import time
import cv2
import requests
import mediapipe as mp
from mediapipe.tasks import python
from mediapipe.tasks.python import vision

# ==================== 1. Mobius 서버 및 oneM2M 설정 ====================
MOBIUS_IP = "192.168.35.151"  # PC(Mobius 서버) IP 및 생성한 리소스와 일치
MOBIUS_PORT = "7579"          # oneM2M HTTP 포트
AE_NAME = "ae_recycle"        # 응용 개체(AE) 이름
CNT_NAME = "status"           # 콘텐츠 인스턴스(cin)가 적재될 컨테이너 이름

URL = f"http://{MOBIUS_IP}:{MOBIUS_PORT}/Mobius/{AE_NAME}/{CNT_NAME}"
HEADERS = {
    "Accept": "application/json",
    "X-M2M-RI": "12345",
    "X-M2M-Origin": "S" + AE_NAME,
    "Content-Type": "application/vnd.onem2m-res+json; ty=4"  # ty=4: ContentInstance 생성
}

# ==================== 2. 카테고리 매핑 및 모델 초기화 ====================
# COCO 탐지 클래스를 분리배출 카테고리(3종)로 변환
CATEGORY_MAP = {
    "bottle": "plastic",
    "cup": "plastic",
    "book": "paper",
    "cell phone": "ewaste",
    "mouse": "ewaste"
}

base_options = python.BaseOptions(model_asset_path='efficientdet_lite0.tflite')
options = vision.ObjectDetectorOptions(
    base_options=base_options,
    score_threshold=0.7  # 신뢰도 0.7 이상만 유효 탐지로 필터링
)
detector = vision.ObjectDetector.create_from_options(options)

# ==================== 3. 카메라 및 전송 쿨타임 설정 ====================
cap = cv2.VideoCapture(0)  # 기본 카메라(0번) 오픈
last_sent_time = 0         # 마지막 서버 전송 시각(초)
COOLDOWN = 2.0             # 연속 프레임 중복 전송 방지 쿨타임(초)

print("사물 인식 시작... 종료하려면 창에서 'q'를 누르세요.")

# ==================== 4. 실시간 탐지 및 Mobius 전송 루프 ====================
while cap.isOpened():
    ret, frame = cap.read()
    if not ret:
        print("카메라 프레임을 읽을 수 없습니다.")
        break

    # OpenCV(BGR) -> MediaPipe(RGB) 변환 후 객체 탐지 수행
    rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb_frame)
    detection_result = detector.detect(mp_image)

    for detection in detection_result.detections:
        category = detection.categories[0]
        class_name = category.category_name
        score = round(category.score, 2)

        # 바운딩 박스 및 라벨/신뢰도 오버레이
        bbox = detection.bounding_box
        start_point = (bbox.origin_x, bbox.origin_y)
        end_point = (bbox.origin_x + bbox.width, bbox.origin_y + bbox.height)
        cv2.rectangle(frame, start_point, end_point, (0, 255, 0), 2)
        cv2.putText(frame, f"{class_name} ({score})", (bbox.origin_x, bbox.origin_y - 10),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)

        # 대상 폐기물 클래스이고 쿨타임이 지났으면 Mobius로 cin 전송
        if class_name in CATEGORY_MAP:
            current_time = time.time()
            if current_time - last_sent_time >= COOLDOWN:
                waste_type = CATEGORY_MAP[class_name]
                body = {"m2m:cin": {"con": waste_type}}
                try:
                    res = requests.post(URL, headers=HEADERS, json=body, timeout=2)
                    print(f"[전송 완료] {class_name} -> {waste_type} (응답: {res.status_code})")
                    last_sent_time = current_time
                except Exception as e:
                    print(f"[전송 실패] {e}")

    cv2.imshow("Smart Recycling Detector", frame)
    if cv2.waitKey(1) & 0xFF == ord('q'):  # 'q' 입력 시 종료
        break

# ==================== 5. 리소스 해제 ====================
cap.release()
cv2.destroyAllWindows()