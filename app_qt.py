"""
AFM Box Reader (PySide6)
Next-generation GUI prototype
"""

import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QSplitter,
    QStackedWidget,
    QToolBar,
    QVBoxLayout,
    QWidget,
    QComboBox,
)

from core import load_image, recognize


# ==========================================================
# Image Viewer
# ==========================================================

class ImageViewer(QLabel):

    def __init__(self):
        super().__init__()

        self.setAlignment(Qt.AlignCenter)
        self.setText("Drop or open a photo")
        self.pixmap_original = None

    def set_image(self, filename):
        self.pixmap_original = QPixmap(filename)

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


# ==========================================================
# Main Window
# ==========================================================

class MainWindow(QMainWindow):

    def __init__(self):

        super().__init__()

        self.image_path = None
        self.ocr_result = None

        self.setWindowTitle(
            "AFM Box Reader (PySide6)"
        )

        self.resize(1500, 900)

        self.build_toolbar()
        self.build_ui()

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

        toolbar.addAction(
            export_action
        )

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

        self.image_view = ImageViewer()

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

        self.lab = QLineEdit()
        self.storage = QLineEdit()
        self.number_of_tips = QLineEdit()
        self.tip_class = QLineEdit()

        inventory_form.addRow(
            "Lab",
            self.lab
        )

        inventory_form.addRow(
            "Storage",
            self.storage
        )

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

        self.manufacturer = QLineEdit()
        self.manufacturer_info = QLineEdit()

        general_form.addRow(
            "Manufacturer",
            self.manufacturer
        )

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
        ])

        self.tip_shape = QComboBox()
        self.tip_shape.addItems([
            "SHARP",
            "COLLOIDAL",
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

        self.base_material = QLineEdit()
        self.tip_material = QLineEdit()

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
        self.detector_coating = QLineEdit()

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
            "Thickness",
            self.thickness
        )

        readout_form.addRow(
            "Length",
            self.length
        )

        readout_form.addRow(
            "Width",
            self.width
        )

        readout_form.addRow(
            "Spring Constant",
            self.spring_constant
        )

        readout_form.addRow(
            "Resonance Frequency",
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
            "Tip Height",
            self.tip_height
        )

        sharp_form.addRow(
            "Tip Radius",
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
            "Particle Diameter",
            self.particle_diameter
        )

        colloidal_form.addRow(
            "Particle Tolerance",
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

    def open_photo(self):

        filename, _ = QFileDialog.getOpenFileName(
            self,
            "Open Photo",
            "",
            "Images (*.png *.jpg *.jpeg *.bmp *.tif *.tiff)"
        )

        if not filename:
            return

        self.image_path = filename

        self.image_view.set_image(
            filename
        )

    def run_ocr(self):

        if not self.image_path:
            QMessageBox.warning(
                self,
                "No image",
                "Please load a photo first."
            )

            return

        try:

            image = load_image(
                self.image_path
            )

            result = recognize(
                image
            )

            self.ocr_result = result

            self.ocr_text.setPlainText(
                result["ocr_text"]
            )

            QMessageBox.information(
                self,
                "OCR",
                "OCR completed."
            )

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