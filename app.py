"""
AFM Box Reader (PySide6)
Next-generation GUI prototype
"""

import math
import re
import sys
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory

from PIL import Image
from PySide6.QtCore import QProcess, QThread, Qt, Signal
from PySide6.QtGui import QAction, QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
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

from brother_label import DEFAULT_TEMPLATE, create_openbis_label
from core import (
    FIELDS,
    blank,
    load_image,
    recognize,
)

from preferences import DEFAULTS, Preferences
from remembered_boxes import MODEL_FIELDS, remember_model, supplement_ocr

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


def read_manual_readout(text, readout, label):
    if text == format_readout(readout):
        return readout
    values = re.split(r"\s*(?:±|\+/-)\s*", text) if text else []
    try:
        numbers = [float(value.replace(",", ".")) for value in values]
        if len(numbers) > 2 or any(not math.isfinite(n) or n < 0 for n in numbers):
            raise ValueError
        first, second = (numbers + [None, None])[:2]
        if first is not None and second is not None and readout["kind"] == "range":
            if second > first or not math.isfinite(first + second):
                raise ValueError
            first, second = first - second, first + second
    except ValueError:
        raise ValueError(f"{label}: enter a non-negative number or a value ± tolerance.") from None
    return dict(readout, first=first, second=second, source="manual" if text else "missing", evidence="")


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


class OpenbisLoginDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Sign in to openBIS")

        self.method = QComboBox()
        self.method.addItems(["Username and password", "Personal access token"])
        self.username = QLineEdit()
        self.secret = QLineEdit()
        self.secret.setEchoMode(QLineEdit.EchoMode.Password)
        self.secret_label = QLabel("Password")
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Sign in")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)

        form = QFormLayout(self)
        form.addRow("Server", QLabel("main.datastore.bam.de"))
        form.addRow("Sign-in method", self.method)
        form.addRow("Username", self.username)
        form.addRow(self.secret_label, self.secret)
        form.addRow(self.buttons)
        self.form = form

        self.method.currentIndexChanged.connect(self.change_method)
        self.username.textChanged.connect(self.validate_fields)
        self.secret.textChanged.connect(self.validate_fields)
        self.validate_fields()

    def change_method(self, index):
        self.form.setRowVisible(self.username, index == 0)
        self.secret_label.setText("Password" if index == 0 else "Token")
        self.secret.clear()
        self.validate_fields()

    def validate_fields(self):
        if self.method.currentIndex() == 0:
            valid = bool(self.username.text().strip() and self.secret.text())
        else:
            valid = bool(self.secret.text().strip())
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(valid)


class OpenbisSessionTask(QThread):
    def __init__(self, parent, *, username=None, secret="", client=None):
        super().__init__(parent)
        self.username = username
        self.secret = secret
        self.client = client
        self.error = None

    def run(self):
        if self.client is not None:
            try:
                self.client.logout()
            except Exception:
                self.error = "Could not close the session on the openBIS server."
            finally:
                self.client = None
            return

        try:
            from pybis import Openbis

            client = Openbis("https://main.datastore.bam.de", verify_certificates=True)
            if self.username is None:
                client.set_token(self.secret.strip(), save_token=False)
            else:
                client.login(self.username, self.secret, save_token=False)
            self.client = client
        except ImportError:
            self.error = "Install pybis in the Python environment used to start the app."
        except Exception:
            self.error = "Sign-in failed. Check your credentials and access to the BAM network."
        finally:
            self.secret = ""


OPENBIS_TEST_COLLECTION = "/6.2_EQUIPMENT/AFM_PROBES/AFM_PROBES_NON_PRIPORITARY"


class OpenbisExportTask(QThread):
    def __init__(self, parent, client, tip_class, output):
        super().__init__(parent)
        self.client = client
        self.tip_class = tip_class
        self.output = output
        self.perm_id = None
        self.error = None

    def run(self):
        try:
            import qrcode  # Check the label dependency before creating the object.

            if self.output.exists() or self.output.is_symlink():
                raise FileExistsError(f"Label already exists: {self.output}")
            DEFAULT_TEMPLATE.read_bytes()
            with TemporaryDirectory(dir=self.output.parent) as staging:
                try:
                    sample = self.client.new_object(
                        type="SAMPLE",
                        space="6.2_EQUIPMENT",
                        experiment=OPENBIS_TEST_COLLECTION,
                        props={"$name": self.tip_class, "bam_oe": "OE_6.2"},
                    )
                    sample.save()
                    self.perm_id = str(sample.permId)
                except Exception as exc:
                    secret = getattr(self.client, "token", None)
                    detail = str(exc)
                    if isinstance(secret, str) and secret:
                        detail = detail.replace(secret, "[redacted]")
                    self.error = f"openBIS export failed: {detail}"
                    return
                label = create_openbis_label(self.perm_id, self.tip_class, Path(staging) / "label.lbt")
                self.output.hardlink_to(label)
        except (ImportError, OSError, ValueError) as exc:
            self.error = str(exc)
        finally:
            self.client = None


class MainWindow(QMainWindow):

    def __init__(self):

        super().__init__()

        self.image = None
        self.ocr_result = None
        self.remembered_styles = {}
        self.data = blank()
        self.openbis_client = None
        self.openbis_uses_token = False
        self.openbis_task = None
        self.close_after_openbis_task = False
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
        for field in (*MODEL_FIELDS, *FIELDS):
            widget = self.model_field_widget(field)
            changed = widget.currentTextChanged if isinstance(widget, QComboBox) else widget.textChanged
            changed.connect(lambda _text, widget=widget: self.clear_remembered_style(widget))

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

        remember_action = toolbar.addAction("Remember")
        remember_action.triggered.connect(self.remember_box)

        self.export_action = QAction(
            "Export",
            self
        )

        self.export_action.triggered.connect(
            self.export_record
        )

        toolbar.addAction(
            self.export_action
        )

        label_action = QAction("Download Label", self)
        label_action.triggered.connect(self.download_label)
        toolbar.addAction(label_action)

        toolbar.addSeparator()
        self.openbis_action = toolbar.addAction("openBIS Sign In…")
        self.openbis_action.triggered.connect(self.toggle_openbis_session)

    def toggle_openbis_session(self):
        if self.openbis_client is not None:
            self.disconnect_openbis()
            return

        dialog = OpenbisLoginDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.openbis_uses_token = dialog.method.currentIndex() == 1
            username = None if self.openbis_uses_token else dialog.username.text().strip()
            task = OpenbisSessionTask(self, username=username, secret=dialog.secret.text())
            self.start_openbis_task(task, "Signing in to openBIS…")
        dialog.secret.clear()
        dialog.deleteLater()

    def disconnect_openbis(self):
        client = self.openbis_client
        self.openbis_client = None
        if self.openbis_uses_token:
            self.openbis_action.setText("openBIS Sign In…")
            self.statusBar().showMessage("Disconnected from openBIS.")
            return
        self.start_openbis_task(OpenbisSessionTask(self, client=client), "Signing out of openBIS…")

    def start_openbis_task(self, task, message):
        self.openbis_task = task
        self.openbis_action.setEnabled(False)
        self.statusBar().showMessage(message)
        task.finished.connect(self.finish_openbis_task)
        task.start()

    def finish_openbis_task(self):
        task = self.openbis_task
        self.openbis_task = None
        self.openbis_client = task.client
        task.deleteLater()
        connected = self.openbis_client is not None
        self.openbis_action.setText("openBIS Disconnect" if connected else "openBIS Sign In…")
        self.openbis_action.setEnabled(True)
        if task.error:
            self.statusBar().showMessage(task.error)
            if not self.close_after_openbis_task:
                QMessageBox.warning(self, "openBIS", task.error)
        else:
            self.statusBar().showMessage(
                "Signed in to openBIS." if connected else "Disconnected from openBIS."
            )
        if self.close_after_openbis_task:
            self.close()

    def closeEvent(self, event):
        if self.openbis_task is None and self.openbis_client is not None:
            self.disconnect_openbis()
        if self.openbis_task is not None:
            self.close_after_openbis_task = True
            event.ignore()
            return
        super().closeEvent(event)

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

        d["readouts"] = {
            field: read_manual_readout(
                getattr(self, field).text().strip(), readout, FIELDS[field][0]
            )
            for field, readout in self.data["readouts"].items()
        }
        for field, widget in (
            ("particle_diameter_um", self.particle_diameter),
            ("particle_tolerance_percent", self.particle_tolerance),
        ):
            if d["tip_shape"] != "COLLOIDAL":
                d[field] = None
                continue
            text = widget.text().strip().replace(",", ".")
            value = float(text) if text else None
            if value is not None and (not math.isfinite(value) or value < 0):
                raise ValueError("Particle dimensions require finite, non-negative values.")
            d[field] = value

        d.update(self.inventory_choices())

        return d

    def remember_box(self):
        if self.ocr_result is None:
            QMessageBox.information(self, "Remember", "Run OCR on the current photo first.")
            return
        try:
            model = remember_model(self.collect())
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Remember", str(exc))
        else:
            self.statusBar().showMessage(f"Remembered model {model}.", 8000)

    def model_field_widget(self, field):
        return getattr(self, {
            "particle_diameter_um": "particle_diameter",
            "particle_tolerance_percent": "particle_tolerance",
        }.get(field, field))

    def clear_remembered_style(self, widget):
        previous = self.remembered_styles.pop(widget, None)
        if previous is not None:
            style, tooltip = previous
            widget.setStyleSheet(style)
            widget.setToolTip(tooltip)

    def mark_remembered_fields(self, fields):
        for widget in list(self.remembered_styles):
            self.clear_remembered_style(widget)
        for field in fields:
            widget = self.model_field_widget(field)
            self.remembered_styles[widget] = (widget.styleSheet(), widget.toolTip())
            widget.setStyleSheet(widget.styleSheet() + "\nQLineEdit, QComboBox { color: #d32f2f; }")
            widget.setToolTip("Filled from a remembered box model. Verify against the current box.")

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
        if self.openbis_task is not None:
            return
        if self.openbis_client is None:
            QMessageBox.information(self, "Export", "Sign in to openBIS before exporting.")
            return
        if self.premounted_type.currentText() in {"NANO_TA", "NANO_IR"}:
            QMessageBox.warning(self, "Export", "This test export only supports Non-Proprietary boxes.")
            return
        tip_class = self.label_tip_class()
        if not tip_class:
            return
        output = self.choose_label_path(tip_class, "Export SAMPLE to openBIS and Save Label")
        if output is None:
            return
        task = OpenbisExportTask(self, self.openbis_client, tip_class, output)
        self.openbis_task = task
        self.openbis_action.setEnabled(False)
        self.export_action.setEnabled(False)
        self.statusBar().showMessage("Creating SAMPLE in openBIS and generating label…")
        task.finished.connect(self.finish_openbis_export)
        task.start()

    def finish_openbis_export(self):
        task = self.openbis_task
        self.openbis_task = None
        self.openbis_action.setEnabled(True)
        self.export_action.setEnabled(True)
        if task.error:
            message = task.error
            if task.perm_id:
                message = (
                    f"openBIS object created (permId: {task.perm_id}).\n"
                    f"Label could not be saved: {task.error}\n"
                    "Use Download Label with this permId to save it again."
                )
            self.statusBar().showMessage(message)
            self.close_after_openbis_task = False
            QMessageBox.warning(self, "Export", message)
        else:
            self.statusBar().showMessage(
                f"openBIS object {task.perm_id} created. Label saved to {task.output}"
            )
        task.deleteLater()
        if self.close_after_openbis_task:
            self.close()

    def label_tip_class(self):
        self.update_tip_class()
        tip_class = self.tip_class.text().strip()
        if not tip_class or not tip_class.isprintable():
            QMessageBox.warning(self, "Brother Label", "A printable TIP_CLASS is required for the label.")
            return None
        return tip_class

    def choose_label_path(self, tip_class, caption):
        filename = re.sub(r"[^\w.-]", "_", tip_class)
        output, _ = QFileDialog.getSaveFileName(
            self, caption, f"{filename}.lbt",
            "Brother Label (*.lbt)", options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if not output:
            return None
        path = Path(output)
        if not path.suffix:
            path = path.with_suffix(".lbt")
        if path.suffix.lower() != ".lbt" or path.resolve() == DEFAULT_TEMPLATE.resolve():
            QMessageBox.warning(self, "Brother Label", "Choose a new .lbt output path.")
            return None
        if path.exists() or path.is_symlink():
            QMessageBox.warning(self, "Brother Label", "Choose a filename that does not already exist.")
            return None
        return path

    def download_label(self):
        tip_class = self.label_tip_class()
        if not tip_class:
            return
        perm_id, accepted = QInputDialog.getText(self, "Download Label", "openBIS permId")
        if not accepted:
            return
        perm_id = perm_id.strip()
        if not re.fullmatch(r"[0-9]+-[0-9]+", perm_id):
            QMessageBox.warning(self, "Download Label", "Enter an openBIS object permId.")
            return
        path = self.choose_label_path(tip_class, "Save Brother Label")
        if path is None:
            return
        try:
            create_openbis_label(perm_id, tip_class, path)
        except (ImportError, OSError, ValueError) as exc:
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
        self.ocr_result = None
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
            try:
                remembered = supplement_ocr(result)
            except (OSError, ValueError) as exc:
                remembered = set()
                result["warnings"].append(f"Could not load remembered box models: {exc}")

            self.ocr_result = result
            self.data = result

            self.fill_from_data(
                result
            )
            self.mark_remembered_fields(remembered)

            self.ocr_text.setPlainText(
                result["ocr_text"]
            )

            message = QMessageBox(self)
            message.setWindowTitle("OCR")
            if result["warnings"] or remembered:
                message.setIcon(QMessageBox.Icon.Warning)
                if remembered:
                    message.setText("OCR completed. Values filled from a remembered model are shown in red.")
                else:
                    message.setText("OCR completed. Review the flagged values against the photo.")
                if result["warnings"]:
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
