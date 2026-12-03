import tempfile
from pathlib import Path
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QMessageBox, QComboBox
from .auth import _t


class CameraDialog(QDialog):
    """Simple webcam snapshot dialog using OpenCV. USB webcams are supported."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(_t("Take product photo"))
        self.setMinimumSize(620, 470)
        self.capture = None
        self.last_frame = None
        self.saved_path = None
        layout = QVBoxLayout(self)
        self.preview = QLabel(_t("Camera preview"))
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumSize(560, 350)
        self.preview.setStyleSheet("background:#111827;color:#e5e7eb;border-radius:10px")
        layout.addWidget(self.preview, 1)
        controls = QHBoxLayout()
        self.camera_index = QComboBox()
        self.camera_index.addItems(["Camera 1", "Camera 2", "Camera 3"])
        self.camera_index.currentIndexChanged.connect(self.open_camera)
        self.capture_button = QPushButton(_t("Capture photo"))
        self.capture_button.setObjectName("primary")
        self.capture_button.clicked.connect(self.take_photo)
        cancel = QPushButton(_t("Cancel"))
        cancel.clicked.connect(self.reject)
        controls.addWidget(self.camera_index)
        controls.addStretch()
        controls.addWidget(self.capture_button)
        controls.addWidget(cancel)
        layout.addLayout(controls)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_frame)
        self.open_camera(0)

    def open_camera(self, index):
        self.close_camera()
        try:
            import cv2
        except ImportError:
            QMessageBox.warning(self, _t("Camera"), _t("Webcam capture requires opencv-python. Install the project requirements."))
            self.reject()
            return
        self.capture = cv2.VideoCapture(int(index), cv2.CAP_DSHOW if hasattr(cv2, "CAP_DSHOW") else 0)
        if not self.capture or not self.capture.isOpened():
            self.preview.setText(_t("Camera unavailable"))
            self.capture_button.setEnabled(False)
            return
        self.capture_button.setEnabled(True)
        self.timer.start(35)

    def update_frame(self):
        if not self.capture:
            return
        ok, frame = self.capture.read()
        if not ok:
            return
        self.last_frame = frame
        import cv2
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        h, w, channels = rgb.shape
        image = QImage(rgb.data, w, h, channels * w, QImage.Format_RGB888).copy()
        self.preview.setPixmap(QPixmap.fromImage(image).scaled(self.preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def take_photo(self):
        if self.last_frame is None:
            return
        try:
            import cv2
            path = Path(tempfile.gettempdir()) / f"retail_pos_capture_{next(tempfile._get_candidate_names())}.jpg"
            if not cv2.imwrite(str(path), self.last_frame):
                raise RuntimeError("Could not save camera image.")
            self.saved_path = str(path)
            self.accept()
        except Exception as exc:
            QMessageBox.warning(self, _t("Camera"), str(exc))

    def close_camera(self):
        self.timer.stop()
        if self.capture is not None:
            self.capture.release()
            self.capture = None

    def closeEvent(self, event):
        self.close_camera()
        super().closeEvent(event)

    def reject(self):
        self.close_camera()
        super().reject()

    def accept(self):
        self.close_camera()
        super().accept()
