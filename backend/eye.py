import cv2

_latest_frame = None


def get_snapshot_jpeg() -> bytes | None:
    """Encodes the newest webcam frame as a 512px JPEG tile, or None if the camera is off."""
    frame = _latest_frame
    if frame is None:
        return None

    tile = cv2.resize(frame, (512, 384))
    ok, jpeg = cv2.imencode(".jpg", tile, [int(cv2.IMWRITE_JPEG_QUALITY), 70])
    return jpeg.tobytes() if ok else None


def vision():
    global _latest_frame
    print("[SYSTEM]: Powering on visual sensor lenses...")
    cap = cv2.VideoCapture(0)

    if not cap.isOpened():
        print("[VISION ERROR]: Could not open webcam device.")
        return

    window_name = 'Chloro Visual Input Stream'

    while True:
        ret, frame = cap.read()
        if not ret:
            print("[VISION ERROR]: Failed to read frame.")
            break

        # 🖥️ 1. Display the high-res stream to YOU on your desktop
        cv2.imshow(window_name, frame)

        # 📸 2. Hold the newest frame in memory until CHLORO needs to look
        _latest_frame = frame

        if cv2.waitKey(1) & 0xFF == ord('q') or cv2.getWindowProperty(window_name, cv2.WND_PROP_VISIBLE) < 1:
            break

    _latest_frame = None
    cap.release()
    cv2.destroyAllWindows()
    print("[SYSTEM]: Visual cortex arrays powered down cleanly.")