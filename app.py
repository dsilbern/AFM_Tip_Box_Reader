"""
AFM Box Reader (PySide6)
Next-generation GUI prototype
"""

import re
import sys
from pathlib import Path
from shutil import which
from subprocess import TimeoutExpired

from PIL import Image
from PySide6.QtCore import QProcess, Qt, Signal
from PySide6.QtGui import QAction, QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QToolBar,
    QVBoxLayout,
    QWidget,
    QComboBox,
)

from brother_label import DEFAULT_TEMPLATE, create_label
from core import (
    FIELDS,
    blank,
    load_image,
    recognize,
    export,
)

from preferences import DEFAULTS, Preferences

from tip_class import (
    generate_tip_class,
)


def readout_label(key, label):
    unit = FIELDS[key][1]
    return f"{label} ({'µm' if unit == 'um' else unit})"


def format_readout(readout):
    first = readout["first"]
    second = readout["second"]
    if first is None:
        return ""
    if second is None:
        return f"{first:g}"

    if readout["kind"] == "range" or readout["source"] == "ocr_assumed":
        return f"{(first + second) / 2:.12g} ± {abs(second - first) / 2:.12g}"
    return f"{first:.12g} ± {second:.12g}"


# ==========================================================
# Image Viewer
# ==========================================================

class ImageViewer(QLabel):

    file_dropped = Signal(str)

    def __init__(self, accept_files=False):
        super().__init__()

        self.setAlignment(Qt.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.setAcceptDrops(accept_files)
        self.pixmap_original = None

    @staticmethod
    def dropped_file(event):
        urls = event.mimeData().urls()
        if len(urls) == 1 and urls[0].isLocalFile():
            path = urls[0].toLocalFile()
            if Path(path).is_file():
                return path
        return None

    def dragEnterEvent(self, event):
        if self.dropped_file(event):
            event.acceptProposedAction()

    def dropEvent(self, event):
        filename = self.dropped_file(event)
        if filename:
            event.acceptProposedAction()
            self.file_dropped.emit(filename)

    def set_image(self, image):
        self.pixmap_original = QPixmap.fromImage(image)
        self.update_view()

    def resizeEvent(self, event):
        super().resizeEvent(event)

        self.update_view()

    def update_view(self):
        if self.pixmap_original is None:
            return

        self.setPixmap(

            self.pixmap_original.scaled(
                self.size(),
                Qt.KeepAspectRatio,
                Qt.SmoothTransformation,
            )

        )


class CameraDialog(QDialog):
    WIDTH = 1280
    HEIGHT = 720
    FRAME_SIZE = WIDTH * HEIGHT * 3

    def __init__(self, ffmpeg, device, parent):
        super().__init__(parent)
        self.setWindowTitle(f"USB Camera ({device})")
        self.resize(900, 600)
        self.frame = None
        self.pending = bytearray()

        layout = QVBoxLayout(self)
        self.preview = ImageViewer()
        self.preview.setText("Waiting for camera…")
        layout.addWidget(self.preview, stretch=1)

        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        buttons = QHBoxLayout()
        self.capture = QPushButton("Capture")
        self.capture.setEnabled(False)
        self.capture.clicked.connect(self.accept)
        buttons.addWidget(self.capture)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        buttons.addWidget(close)
        layout.addLayout(buttons)

        self.process = QProcess(self)
        self.process.readyReadStandardOutput.connect(self.read_frames)
        self.process.errorOccurred.connect(self.camera_error)
        self.process.finished.connect(self.camera_finished)
        self.finished.connect(self.stop_camera)
        self.process.start(ffmpeg, [
            "-nostdin", "-loglevel", "error", "-f", "v4l2", "-i", device,
            "-vf", f"scale={self.WIDTH}:{self.HEIGHT}:force_original_aspect_ratio=decrease,"
                   f"pad={self.WIDTH}:{self.HEIGHT}:(ow-iw)/2:(oh-ih)/2,setsar=1",
            "-an", "-c:v", "rawvideo", "-threads:v", "1", "-pix_fmt", "rgb24",
            "-f", "rawvideo", "pipe:1",
        ])

    def read_frames(self):
        self.pending.extend(bytes(self.process.readAllStandardOutput()))
        # Pipe reads may contain partial frames or several frames at once.
        complete = len(self.pending) // self.FRAME_SIZE * self.FRAME_SIZE
        if complete == 0:
            return
        self.frame = bytes(self.pending[complete - self.FRAME_SIZE:complete])
        del self.pending[:complete]
        image = QImage(
            self.frame, self.WIDTH, self.HEIGHT, self.WIDTH * 3, QImage.Format.Format_RGB888
        )
        self.preview.set_image(image)
        self.capture.setEnabled(True)

    def camera_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.status.setText(self.process.errorString())

    def camera_finished(self):
        details = bytes(self.process.readAllStandardError()).decode(errors="replace").strip()
        self.status.setText(details or "The camera feed ended.")

    def stop_camera(self):
        self.process.readyReadStandardOutput.disconnect(self.read_frames)
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
            self.process.waitForFinished(1000)

    def captured_image(self):
        return Image.frombytes("RGB", (self.WIDTH, self.HEIGHT), self.frame)


class MainWindow(QMainWindow):

    def __init__(self):

        super().__init__()

        self.image = None
        self.ocr_result = None
        self.data = blank()
        try:
            self.preferences = Preferences()
        except (OSError, ValueError, AttributeError) as exc:
            self.preferences = None
            self.statusBar().showMessage(f"Could not load selection lists: {exc}")

        self.setWindowTitle(
            "AFM Box Reader (PySide6)"
        )

        self.resize(1500, 900)

        self.build_toolbar()
        self.build_ui()

    @staticmethod
    def editable_choice(values):
        combo = QComboBox()
        combo.setEditable(True)
        combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        combo.addItems(values)
        return combo

    def add_choice_row(self, form, key, label):
        choices = self.preferences.choices if self.preferences else DEFAULTS
        combo = self.editable_choice(["", *choices[key]])
        row = QHBoxLayout()
        row.addWidget(combo, stretch=1)
        button = QPushButton("Add…")
        button.setEnabled(self.preferences is not None)
        button.clicked.connect(lambda: self.add_choice(key, label, combo))
        row.addWidget(button)
        form.addRow(label, row)
        return combo

    def add_choice(self, key, label, combo):
        value, accepted = QInputDialog.getText(
            self, "Add selection", label, text=combo.currentText()
        )
        if not accepted:
            return
        try:
            value = self.preferences.add(key, value)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Save selection", str(exc))
            return
        if combo.findText(value) == -1:
            combo.addItem(value)
        combo.setCurrentText(value)

    # ------------------------------------------------------
    # Toolbar
    # ------------------------------------------------------

    def build_toolbar(self):

        toolbar = QToolBar()

        self.addToolBar(toolbar)

        open_action = QAction(
            "Open",
            self
        )

        open_action.triggered.connect(
            self.open_photo
        )

        toolbar.addAction(
            open_action
        )

        camera_action = QAction("USB Camera", self)
        camera_action.triggered.connect(self.open_camera)
        toolbar.addAction(camera_action)

        ocr_action = QAction(
            "OCR",
            self
        )

        ocr_action.triggered.connect(
            self.run_ocr
        )

        toolbar.addAction(
            ocr_action
        )

        export_action = QAction(
            "Export",
            self
        )

        export_action.triggered.connect(
            self.export_record
        )

        toolbar.addAction(
            export_action
        )

        label_action = QAction("Download Label", self)
        label_action.triggered.connect(self.download_label)
        toolbar.addAction(label_action)

    # ------------------------------------------------------
    # UI
    # ------------------------------------------------------

    def build_ui(self):

        root = QWidget()

        self.setCentralWidget(root)

        layout = QHBoxLayout(root)

        # ==================================================
        # LEFT SIDE
        # ==================================================

        left = QVBoxLayout()

        self.image_view = ImageViewer(accept_files=True)
        self.image_view.setText("Drop a photo here or use Open")
        self.image_view.file_dropped.connect(self.load_photo)

        self.image_view.setMinimumHeight(
            400
        )

        left.addWidget(
            self.image_view,
            stretch=2
        )

        self.ocr_text = QPlainTextEdit()

        self.ocr_text.setPlaceholderText(
            "OCR text..."
        )

        left.addWidget(
            self.ocr_text,
            stretch=1
        )

        # ==================================================
        # RIGHT SIDE
        # ==================================================

        right = QVBoxLayout()

        # --------------------------------------------------
        # Inventory
        # --------------------------------------------------

        inventory = QGroupBox(
            "Inventory"
        )

        inventory_form = QFormLayout(
            inventory
        )

        self.premounted_type = QComboBox()
        self.premounted_type.addItems(["", "NON_PROPRIETARY", "NANO_TA", "NANO_IR"])
        self.number_of_tips = QLineEdit()
        self.tip_class = QLineEdit()
        self.tip_class.setReadOnly(
            True
        )

        inventory_form.addRow("Premounted type", self.premounted_type)
        self.lab = self.add_choice_row(inventory_form, "lab", "Lab")
        self.storage = self.add_choice_row(inventory_form, "storage_compartment", "Storage")

        inventory_form.addRow(
            "Number of Tips",
            self.number_of_tips
        )

        inventory_form.addRow(
            "TIP_CLASS",
            self.tip_class
        )

        right.addWidget(
            inventory
        )

        # --------------------------------------------------
        # General
        # --------------------------------------------------

        general = QGroupBox(
            "General"
        )

        general_form = QFormLayout(
            general
        )

        self.manufacturer = self.add_choice_row(general_form, "manufacturer", "Manufacturer")
        self.manufacturer_info = QLineEdit()

        general_form.addRow(
            "Manufacturer Information",
            self.manufacturer_info
        )

        right.addWidget(
            general
        )

        # --------------------------------------------------
        # Geometry
        # --------------------------------------------------

        geometry = QGroupBox(
            "Geometry"
        )

        geometry_form = QFormLayout(
            geometry
        )

        self.base_shape = QComboBox()
        self.base_shape.addItems([
            "RECTANGULAR",
            "V_SHAPED",
            "ELSE",
        ])

        self.tip_shape = QComboBox()
        self.tip_shape.addItems([
            "SHARP",
            "COLLOIDAL",
            "SPHERICAL",
            "ELSE",
        ])

        geometry_form.addRow(
            "Base Shape",
            self.base_shape
        )

        geometry_form.addRow(
            "Tip Shape",
            self.tip_shape
        )

        right.addWidget(
            geometry
        )

        # --------------------------------------------------
        # Materials
        # --------------------------------------------------

        materials = QGroupBox(
            "Materials"
        )

        materials_form = QFormLayout(
            materials
        )

        self.base_material = self.editable_choice(["Si", "ELSE"])
        self.tip_material = self.editable_choice(["Si", "ELSE", "NONE"])

        materials_form.addRow(
            "Base Material",
            self.base_material
        )

        materials_form.addRow(
            "Tip Material",
            self.tip_material
        )

        right.addWidget(
            materials
        )

        # --------------------------------------------------
        # Coatings
        # --------------------------------------------------

        coatings = QGroupBox(
            "Coatings"
        )

        coatings_form = QFormLayout(
            coatings
        )

        self.tip_coating = QLineEdit()
        self.detector_coating = self.editable_choice(["", "NONE", "Cr/Au", "Al", "ELSE"])

        coatings_form.addRow(
            "Tip Coating",
            self.tip_coating
        )

        coatings_form.addRow(
            "Detector Coating",
            self.detector_coating
        )

        right.addWidget(
            coatings
        )

        # --------------------------------------------------
        # Readouts
        # --------------------------------------------------

        readouts = QGroupBox(
            "Readouts"
        )

        readout_form = QFormLayout(
            readouts
        )

        self.thickness = QLineEdit()
        self.length = QLineEdit()
        self.width = QLineEdit()
        self.spring_constant = QLineEdit()
        self.resonance_frequency = QLineEdit()

        readout_form.addRow(
            readout_label("thickness", "Thickness"),
            self.thickness
        )

        readout_form.addRow(
            readout_label("length", "Length"),
            self.length
        )

        readout_form.addRow(
            readout_label("width", "Width"),
            self.width
        )

        readout_form.addRow(
            readout_label("spring_constant", "Spring Constant"),
            self.spring_constant
        )

        readout_form.addRow(
            readout_label("resonance_frequency", "Resonance Frequency"),
            self.resonance_frequency
        )

        right.addWidget(
            readouts
        )

        # --------------------------------------------------
        # Sharp / Colloidal Widget
        # --------------------------------------------------

        details = QGroupBox(
            "Tip Details"
        )

        details_layout = QVBoxLayout(
            details
        )

        self.tip_stack = QStackedWidget()

        # Sharp

        sharp_page = QWidget()

        sharp_form = QFormLayout(
            sharp_page
        )

        self.tip_height = QLineEdit()
        self.tip_radius = QLineEdit()

        sharp_form.addRow(
            readout_label("tip_height", "Tip Height"),
            self.tip_height
        )

        sharp_form.addRow(
            readout_label("tip_radius", "Tip Radius"),
            self.tip_radius
        )

        # Colloidal

        colloidal_page = QWidget()

        colloidal_form = QFormLayout(
            colloidal_page
        )

        self.particle_diameter = QLineEdit()
        self.particle_tolerance = QLineEdit()
        self.particle_material = QLineEdit()

        colloidal_form.addRow(
            "Particle Diameter (µm)",
            self.particle_diameter
        )

        colloidal_form.addRow(
            "Particle Tolerance (%)",
            self.particle_tolerance
        )

        colloidal_form.addRow(
            "Particle Material",
            self.particle_material
        )

        self.tip_stack.addWidget(
            sharp_page
        )

        self.tip_stack.addWidget(
            colloidal_page
        )

        details_layout.addWidget(
            self.tip_stack
        )

        self.tip_shape.currentTextChanged.connect(
            self.update_tip_widget
        )

        right.addWidget(
            details
        )

        right.addStretch()

        # ==================================================
        # MAIN SPLIT
        # ==================================================

        left_widget = QWidget()
        left_widget.setLayout(left)

        right_widget = QWidget()
        right_widget.setLayout(right)

        splitter = QSplitter()

        splitter.addWidget(
            left_widget
        )

        splitter.addWidget(
            right_widget
        )

        splitter.setStretchFactor(
            0,
            3
        )

        splitter.setStretchFactor(
            1,
            2
        )

        layout.addWidget(
            splitter
        )

        self.update_tip_widget()

    # ------------------------------------------------------
    # Tip Widget Switch
    # ------------------------------------------------------

    def update_tip_widget(self):

        if (
                self.tip_shape.currentText()
                == "COLLOIDAL"
        ):
            self.tip_stack.setCurrentIndex(1)

        else:
            self.tip_stack.setCurrentIndex(0)

    # ------------------------------------------------------
    # Actions
    # ------------------------------------------------------

    def fill_from_data(self, d):

        self.manufacturer.setCurrentText(
            d.get("manufacturer", "")
        )

        self.manufacturer_info.setText(
            d.get("manufacturer_info", "")
        )

        self.base_shape.setCurrentText(
            d.get("base_shape", "RECTANGULAR")
        )

        self.tip_shape.setCurrentText(
            d.get("tip_shape", "SHARP")
        )

        self.base_material.setCurrentText(
            d.get("base_material", "")
        )

        self.tip_material.setCurrentText(
            d.get("tip_material", "")
        )

        self.tip_coating.setText(
            d.get("tip_coating", "")
        )

        self.detector_coating.setCurrentText(
            d.get("detector_coating", "")
        )

        # ---------------------
        # Readouts
        # ---------------------

        for key, readout in d["readouts"].items():
            getattr(self, key).setText(format_readout(readout))

        # ---------------------
        # Colloidal
        # ---------------------

        self.particle_diameter.setText(
            ""
            if d.get(
                "particle_diameter_um"
            ) is None
            else str(
                d["particle_diameter_um"]
            )
        )

        self.particle_tolerance.setText(
            ""
            if d.get(
                "particle_tolerance_percent"
            ) is None
            else str(
                d["particle_tolerance_percent"]
            )
        )

        self.particle_material.setText(
            d.get(
                "particle_material",
                ""
            )
        )

        # ---------------------
        # Inventory
        # ---------------------

        self.premounted_type.setCurrentText(d.get("premounted_type") or "")
        self.lab.setCurrentText(
            d.get("lab", "")
        )

        self.storage.setCurrentText(
            d.get(
                "storage_compartment",
                ""
            )
        )

        self.number_of_tips.setText(
            ""
            if d.get(
                "number_of_tips"
            ) is None
            else str(
                d["number_of_tips"]
            )
        )

        self.update_tip_widget()

        self.update_tip_class()

    def collect(self):

        d = dict(self.data)

        d["manufacturer"] = (
            self.manufacturer.currentText().strip()
        )

        d["manufacturer_info"] = (
            self.manufacturer_info.text().strip()
        )

        d["base_shape"] = (
            self.base_shape.currentText()
        )

        d["tip_shape"] = (
            self.tip_shape.currentText()
        )

        d["base_material"] = (
            self.base_material.currentText().strip()
        )

        d["tip_material"] = (
            self.tip_material.currentText().strip()
        )

        d["tip_coating"] = (
            self.tip_coating.text().strip()
        )

        d["detector_coating"] = (
            self.detector_coating.currentText().strip()
        )

        d["particle_material"] = (
            self.particle_material.text().strip()
        )

        d.update(self.inventory_choices())

        return d

    def inventory_choices(self):
        return {
            "lab": self.lab.currentText().strip(),
            "storage_compartment": self.storage.currentText().strip(),
            "premounted_type": self.premounted_type.currentText() or None,
        }

    def update_tip_class(self):

        try:

            d = self.collect()

            value = generate_tip_class(d)

            self.tip_class.setText(
                value
            )

        except Exception:

            self.tip_class.clear()

    def export_record(self):

        if not self.data:
            return

        filename, _ = QFileDialog.getSaveFileName(
            self,
            "Export",
            "",
            "JSON (*.json)"
        )

        if not filename:
            return

        export(
            self.collect(),
            filename,
        )

    def download_label(self):
        self.update_tip_class()
        tip_class = self.tip_class.text()
        if not tip_class:
            QMessageBox.warning(self, "Download Label", "A TIP_CLASS is required for the label.")
            return

        qr_pdf = DEFAULT_TEMPLATE.with_name("barcodes (1).pdf")

        filename = re.sub(r"[^\w.-]", "_", tip_class)
        output, _ = QFileDialog.getSaveFileName(
            self, "Save Brother Label", f"{filename}.lbt",
            "Brother Label (*.lbt)", options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if not output:
            return

        path = Path(output)
        if not path.suffix:
            path = path.with_suffix(".lbt")

        try:
            # The supplied PDF has an identifier printed below the QR symbol.
            create_label(qr_pdf, tip_class, path, crop=(0, 0, 1, 0.86))
        except FileExistsError:
            QMessageBox.warning(self, "Download Label", "Choose a filename that does not already exist.")
        except (OSError, ValueError, TimeoutExpired) as exc:
            QMessageBox.warning(self, "Download Label", str(exc))
        else:
            self.statusBar().showMessage(f"Label saved to {path}", 8000)

    def open_photo(self):

        filename, _ = QFileDialog.getOpenFileName(
            self,
            "Open Photo",
            "",
            "Images (*.png *.jpg *.jpeg *.bmp *.tif *.tiff)"
        )

        if filename:
            self.load_photo(filename)

    def load_photo(self, filename):
        try:
            image = load_image(filename)
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            QMessageBox.warning(self, "Image Error", str(exc))
            return

        self.set_photo(image)

    def set_photo(self, image):
        preview = QImage(
            image.tobytes(), image.width, image.height, image.width * 3,
            QImage.Format.Format_RGB888,
        )
        self.image_view.set_image(preview)
        self.image = image

    def open_camera(self):
        devices = sorted(Path("/dev").glob("video[0-9]*"))
        if not devices:
            QMessageBox.warning(self, "USB Camera", "No camera device found.")
            return

        ffmpeg = which("ffmpeg")
        if ffmpeg is None:
            QMessageBox.warning(self, "USB Camera", "FFmpeg is required for the camera feed.")
            return

        cameras = []
        for device in devices:
            name_file = Path("/sys/class/video4linux") / device.name / "name"
            try:
                name = name_file.read_text().strip()
            except OSError:
                name = "Camera"
            cameras.append(f"{name} ({device})")

        index = 0
        if len(cameras) > 1:
            selection, accepted = QInputDialog.getItem(
                self, "USB Camera", "Camera device", cameras, editable=False
            )
            if not accepted:
                return
            index = cameras.index(selection)

        dialog = CameraDialog(ffmpeg, str(devices[index]), self)
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.set_photo(dialog.captured_image())
        finally:
            dialog.deleteLater()

    def run_ocr(self):

        if self.image is None:
            QMessageBox.warning(
                self,
                "No image",
                "Please load a photo first."
            )

            return

        try:

            result = recognize(
                self.image
            )
            result.update({
                key: value for key, value in self.inventory_choices().items() if value
            })

            self.ocr_result = result
            self.data = result

            self.fill_from_data(
                result
            )

            self.ocr_text.setPlainText(
                result["ocr_text"]
            )

            message = QMessageBox(self)
            message.setWindowTitle("OCR")
            if result["warnings"]:
                message.setIcon(QMessageBox.Icon.Warning)
                message.setText("OCR completed. Review the flagged values against the photo.")
                message.setDetailedText("\n".join(result["warnings"]))
            else:
                message.setIcon(QMessageBox.Icon.Information)
                message.setText("OCR completed.")
            message.exec()

        except Exception as exc:

            QMessageBox.critical(
                self,
                "OCR Error",
                str(exc)
            )


def main():
    app = QApplication(sys.argv)

    window = MainWindow()

    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
