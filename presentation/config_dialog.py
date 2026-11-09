# presentation/config_dialog.py
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QTabWidget, QWidget, 
    QFormLayout, QComboBox, QCheckBox, QLineEdit, QPushButton,
    QMessageBox,QLabel
)
from presentation.touch_keyboard import TouchKeyboard

class ConfigDialog(QDialog):
    # Se añade el parámetro 'controller' para interactuar con hardware y motores
    def __init__(self, parent, current_config: dict, texts: dict, controller=None):
        super().__init__(parent)
        self.config = current_config.copy()
        self.t = texts
        self.controller = controller
        
        self.setWindowTitle("Configuración del Sistema / System Settings")
        self.setFixedSize(540, 420)
        if parent and hasattr(parent, 'styleSheet'):
            self.setStyleSheet(parent.styleSheet())
            
        self._setup_ui()
        self._load_config_values()
        self._on_demo_toggled() # Ajustar el estado visual inicial

    def _setup_ui(self):
        main_layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        
        # --- Tab 1: Hardware & SCPI ---
        self.tab_hw = QWidget()
        f_hw = QFormLayout(self.tab_hw)
        self.cb_demo = QCheckBox("Modo Simulación (Demo Mode)")
        self.cb_demo.stateChanged.connect(self._on_demo_toggled) # Evento para la casilla
        self.cb_demo_motor = QCheckBox("Permitir mover el motor en Modo Demo")
        self.cb_demo_motor.setStyleSheet("margin-left: 20px; color: #757575;")
        
        self.txt_gpib = self._create_input("10")
        
        self.cb_baud = QComboBox()
        self.cb_baud.addItems(["9600", "19200", "38400", "57600", "115200"])
        
        self.cb_term = QComboBox()
        self.cb_term.addItems(["\\r\\n", "\\n", "\\r"])
        
        self.cb_route = QComboBox()
        self.cb_route.addItems(["Front (FRONT)", "Rear (REAR)"])
        
        self.cb_wire = QComboBox()
        self.cb_wire.addItems(["2 Wire (LOCAL)", "4 Wire (REMOTE)"])
        
        self.btn_connect = QPushButton(self.t.get("btn_connect", "Probar Conexión Hardware"))
        self.btn_connect.setStyleSheet("background-color: #1976D2; color: white; font-weight: bold;")
        self.btn_connect.clicked.connect(self._test_hardware_connection) # Acción conectada
        
        f_hw.addRow(self.cb_demo)
        f_hw.addRow(self.cb_demo_motor)
        f_hw.addRow("Dirección GPIB:", self.txt_gpib)
        f_hw.addRow("Baudrate:", self.cb_baud)
        f_hw.addRow("Terminación SCPI:", self.cb_term)
        f_hw.addRow("Ruta de Terminales:", self.cb_route)
        f_hw.addRow("Modo de Conexión (Sense):", self.cb_wire)
        f_hw.addWidget(self.btn_connect)
        self.tabs.addTab(self.tab_hw, "Hardware")

        # --- Tab 2: Metrología ---
        self.tab_metro = QWidget()
        f_metro = QFormLayout(self.tab_metro)
        
        self.txt_sensor = self._create_input("BPW20RF", mode="alpha")
        self.txt_calib_date = self._create_input("2026-04-09", mode="alpha")
        self.txt_remind_days = self._create_input("10")
        
        self.cb_polarity = QComboBox()
        self.cb_polarity.addItems(["Direct (PV - Quadrant I)", "Reverse (Quadrant III)"])
        
        self.btn_calib = QPushButton(self.t.get("btn_calib", "Protocolo de Calibración"))
        self.btn_calib.clicked.connect(self._run_calibration_routine)
        
        f_metro.addRow("Sensor de Referencia:", self.txt_sensor)
        f_metro.addRow("Última Calibración:", self.txt_calib_date)
        f_metro.addRow("Días de Recordatorio:", self.txt_remind_days)
        f_metro.addRow("Polaridad de Gráfico:", self.cb_polarity)
        f_metro.addWidget(self.btn_calib)
        self.tabs.addTab(self.tab_metro, "Metrología")

       # --- Tab 3: Calibración Óptica (Eje Z) ---
        self.tab_cnc = QWidget()
        f_cnc = QFormLayout(self.tab_cnc)
        
        self.btn_home = QPushButton("Ir a Posición Segura (Home limit-switch)")
        self.btn_home.clicked.connect(self._motor_home)
        
        box_jog = QHBoxLayout()
        self.btn_z_up = QPushButton("▲ Acercar (Subir)")
        self.btn_z_down = QPushButton("▼ Alejar (Bajar)")
        
        # Lógica para mantener presionado (QTimer)
        from PySide6.QtCore import QTimer
        self.jog_timer = QTimer(self)
        self.jog_timer.setInterval(100) # Se ejecuta cada 100 milisegundos
        self.jog_timer.timeout.connect(self._do_jog_step)
        self.current_jog_dir = None

        self.btn_z_up.pressed.connect(lambda: self._start_jog(1))
        self.btn_z_up.released.connect(self._stop_jog)
        self.btn_z_down.pressed.connect(lambda: self._start_jog(-1))
        self.btn_z_down.released.connect(self._stop_jog)
        
        box_jog.addWidget(self.btn_z_down)
        box_jog.addWidget(self.btn_z_up)
        
        # Etiqueta en vivo y campo protegido
        self.lbl_live_z = QLabel("Posición en vivo: 0 pasos")
        self.lbl_live_z.setStyleSheet("font-weight: bold; color: #1976D2;")
        
        self.txt_motor_steps = self._create_input("800") 
        
        # El campo de Z focal ahora es SOLO de lectura
        self.txt_z_focus = QLineEdit("0")
        self.txt_z_focus.setReadOnly(True)
        self.txt_z_focus.setStyleSheet("background-color: #e0e0e0; color: #424242; font-weight: bold;")
        
        self.btn_save_z = QPushButton("Guardar Posición Actual como Z máximo")
        self.btn_save_z.clicked.connect(self._save_current_z)
        
        self.cb_calib_mode = QComboBox()
        self.cb_calib_mode.addItems(["Tabla (Interpolación)", "Ecuación (FHL-102)"])
        
        f_cnc.addRow(self.btn_home)
        f_cnc.addRow("Control Manual Z (Mantener presionado):", box_jog)
        f_cnc.addRow("", self.lbl_live_z) # Muestra la posición actual
        f_cnc.addRow("Pasos por revolución (Micropasos):", self.txt_motor_steps)
        f_cnc.addRow("Z focal guardado (pasos):", self.txt_z_focus)
        f_cnc.addRow("Modo de Irradiancia:", self.cb_calib_mode) 
        f_cnc.addRow(self.btn_save_z)
        self.tabs.addTab(self.tab_cnc, "Óptica CNC")

        # --- Tab 4: UI & Preferencias ---
        self.tab_ui = QWidget()
        f_ui = QFormLayout(self.tab_ui)
        self.cb_lang = QComboBox()
        self.cb_lang.addItems(["Español", "English"])
        self.cb_dark = QCheckBox("Modo Oscuro (Dark Theme)")
        self.cb_touch = QCheckBox("Teclado Táctil Virtual (7\")")
        self.cb_strict = QCheckBox("Validación Metrológica Estricta")
        
        f_ui.addRow("Idioma / Language:", self.cb_lang)
        f_ui.addRow(self.cb_dark)
        f_ui.addRow(self.cb_touch)
        f_ui.addRow(self.cb_strict)
        self.tabs.addTab(self.tab_ui, "UI & Pantalla")

        main_layout.addWidget(self.tabs)

        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        self.btn_save = QPushButton("Guardar / Save")
        self.btn_save.setFixedSize(130, 40)
        self.btn_save.setStyleSheet("background-color: #2E7D32; color: white; font-weight: bold;")
        self.btn_save.clicked.connect(self._save_config)
        
        self.btn_cancel = QPushButton("Cancelar")
        self.btn_cancel.setFixedSize(110, 40)
        self.btn_cancel.setStyleSheet("background-color: #C62828; color: white; font-weight: bold;")
        self.btn_cancel.clicked.connect(self.reject)
        
        btn_layout.addWidget(self.btn_save)
        btn_layout.addWidget(self.btn_cancel)
        main_layout.addLayout(btn_layout)

        # --- Tab 5: Límites de Seguridad (NUEVO) ---
        self.tab_safety = QWidget()
        f_safety = QFormLayout(self.tab_safety)
        
        lbl_info = QLabel("Define los límites máximos permitidos de voltaje para proteger las celdas.\nSi se intenta un barrido fuera de este rango, el sistema abortará.")
        lbl_info.setStyleSheet("color: #D32F2F; font-weight: bold; margin-bottom: 10px;")
        
        self.txt_safe_vmin = self._create_input("-2.0")
        self.txt_safe_vmax = self._create_input("5.0")
        
        f_safety.addRow(lbl_info)
        f_safety.addRow("Voltaje Mínimo Permitido [V]:", self.txt_safe_vmin)
        f_safety.addRow("Voltaje Máximo Permitido [V]:", self.txt_safe_vmax)
        
        self.tabs.addTab(self.tab_safety, "Seguridad y Límites")
        # ---------------------------------------------

    def _create_input(self, text: str, mode: str = "numeric") -> QLineEdit:
        line = QLineEdit(text)
        line.mousePressEvent = lambda e: self._open_touch(line, mode)
        return line

    def _open_touch(self, target: QLineEdit, mode: str):
        if self.config.get('touch_mode', True):
            kbd = TouchKeyboard(self, target, mode=mode, dark_mode=self.config.get('dark_mode', True))
            kbd.exec()

    def _on_demo_toggled(self):
        """Activa o desactiva la sección de hardware en base al Modo Demo"""
        is_demo = self.cb_demo.isChecked()
        self.txt_gpib.setEnabled(not is_demo)
        self.btn_connect.setEnabled(not is_demo)
        # Cambiamos visualmente para indicar que está inhabilitado
        color = "#757575" if is_demo else "#1976D2"
        self.btn_connect.setStyleSheet(f"background-color: {color}; color: white; font-weight: bold;")

    def _test_hardware_connection(self):
        """Intenta realizar la comunicación con la Keithley utilizando la dirección ingresada"""
        if not self.controller or not hasattr(self.controller, 'driver') or not self.controller.driver:
            QMessageBox.warning(self, "Error", "El controlador de hardware no está inicializado en la aplicación principal.")
            return
            
        # Asignamos temporalmente el GPIB que el usuario haya escrito en la caja de texto
        self.controller.driver.gpib_id = self.txt_gpib.text().strip()
        
        QMessageBox.information(self, "Conectando...", "Intentando comunicación SCPI, esto podría tardar un momento...")
        if self.controller.driver.connect():
            QMessageBox.information(self, "Conexión Exitosa", "Instrumento Keithley detectado y configurado correctamente.")
        else:
            QMessageBox.critical(self, "Fallo de Conexión", "No se pudo conectar al hardware. Compruebe la dirección GPIB, los cables y que el equipo esté encendido.")

    def _motor_home(self):
        if self.controller and hasattr(self.controller, 'motor') and self.controller.motor:
            self.controller.motor.home()
            self.txt_z_focus.setText("0")
        else:
            QMessageBox.warning(self, "Hardware", "Motor no configurado en el sistema.")

    def _motor_jog(self, steps: int):
        if self.controller and hasattr(self.controller, 'motor') and self.controller.motor:
            if not self.controller.motor.is_homed:
                QMessageBox.warning(self, "Advertencia", "El eje Z debe enviarse a Home primero.")
                return
            direction = 1 if steps > 0 else 0
            self.controller.motor.move_relative(abs(steps), direction)
            self.txt_z_focus.setText(str(self.controller.motor.current_position))

    def _save_current_z(self):
        if self.controller and hasattr(self.controller, 'motor') and self.controller.motor:
            pos = self.controller.motor.current_position
            self.txt_z_focus.setText(str(pos))
            QMessageBox.information(self, "Guardado", f"Posición Z={pos} establecida como distancia focal óptima.")

    def _load_config_values(self):
        self.cb_demo.setChecked(self.config.get("demo_mode", True))
        self.cb_demo_motor.setChecked(self.config.get("demo_moves_motor", False))
        self.txt_gpib.setText(str(self.config.get("gpib_id", "10")))
        self.cb_baud.setCurrentText(str(self.config.get("baud", "9600")))
        self.cb_term.setCurrentText(self.config.get("termination", "\\r\\n"))
        self.cb_route.setCurrentText(self.config.get("term_route", "Front (FRONT)"))
        self.cb_wire.setCurrentText(self.config.get("wire_mode", "2 Wire (LOCAL)"))
        
        self.txt_sensor.setText(self.config.get("sensor", "BPW20RF"))
        self.txt_calib_date.setText(self.config.get("last_calib", "2026-04-09"))
        self.txt_remind_days.setText(str(self.config.get("remind_days", 10)))
        self.cb_polarity.setCurrentText(self.config.get("graph_polarity", "Direct (PV - Quadrant I)"))
        self.cb_strict.setChecked(self.config.get("strict_validation", True))
        
        self.txt_z_focus.setText(str(self.config.get("z_focus", 0)))
        self.txt_motor_steps.setText(str(self.config.get("motor_steps_rev", 3200)))
        self.cb_calib_mode.setCurrentText(self.config.get("calib_mode", "Tabla (Interpolación)"))

        self.txt_safe_vmin.setText(str(self.config.get("safe_v_min", -2.0)))
        self.txt_safe_vmax.setText(str(self.config.get("safe_v_max", 5.0)))
        
        self.cb_lang.setCurrentText(self.config.get("lang", "Español"))
        self.cb_dark.setChecked(self.config.get("dark_mode", True))
        self.cb_touch.setChecked(self.config.get("touch_mode", True))

    def _save_config(self):
        self.config["demo_mode"] = self.cb_demo.isChecked()
        self.config["demo_moves_motor"] = self.cb_demo_motor.isChecked()
        self.config["gpib_id"] = self.txt_gpib.text().strip()
        self.config["baud"] = self.cb_baud.currentText()
        self.config["termination"] = self.cb_term.currentText()
        self.config["term_route"] = self.cb_route.currentText()
        self.config["wire_mode"] = self.cb_wire.currentText()
        
        self.config["sensor"] = self.txt_sensor.text().strip()
        self.config["last_calib"] = self.txt_calib_date.text().strip()
        try: self.config["remind_days"] = int(self.txt_remind_days.text())
        except ValueError: self.config["remind_days"] = 10
            
        try: self.config["z_focus"] = int(self.txt_z_focus.text())
        except ValueError: self.config["z_focus"] = 0
        
        try: self.config["motor_steps_rev"] = int(self.txt_motor_steps.text())
        except ValueError: self.config["motor_steps_rev"] = 800

        try:
            self.config["safe_v_min"] = float(self.txt_safe_vmin.text())
            self.config["safe_v_max"] = float(self.txt_safe_vmax.text())
        except ValueError:
            pass # Si el usuario introdujo texto inválido, conserva el valor anterior

        self.config["calib_mode"] = self.cb_calib_mode.currentText()
            
        self.config["graph_polarity"] = self.cb_polarity.currentText()
        self.config["strict_validation"] = self.cb_strict.isChecked()
        
        self.config["lang"] = self.cb_lang.currentText()
        self.config["dark_mode"] = self.cb_dark.isChecked()
        self.config["touch_mode"] = self.cb_touch.isChecked()
        
        self.accept()

    def _run_calibration_routine(self):
        """Inicia el barrido óptico mediante el CalibrationWorker."""
        if not self.controller or not getattr(self.controller, 'motor', None) or not getattr(self.controller, 'driver', None):
            QMessageBox.critical(self, "Error de Hardware", "El motor o la Keithley no están inicializados.")
            return
            
        try:
            z_limit = int(self.txt_z_focus.text())
        except ValueError:
            QMessageBox.warning(self, "Error", "Guarde primero un límite Z válido focalizado en la celda.")
            return
            
        if z_limit <= 0:
            QMessageBox.warning(self, "Error", "El límite Z debe ser mayor a cero para realizar un barrido.")
            return

        reply = QMessageBox.question(
            self, "Calibración Óptica", 
            f"¿Desea iniciar la rutina de calibración?\n\nEl sensor BPW20RF debe estar conectado. El motor escaneará desde Home hasta {z_limit} pasos.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        
        if reply == QMessageBox.StandardButton.Yes:
            from PySide6.QtWidgets import QProgressDialog
            from logic.calibration_worker import CalibrationWorker
            
            # Crear barra de progreso modal
            self.progress_dlg = QProgressDialog("Inicializando...", "Cancelar", 0, z_limit, self)
            self.progress_dlg.setWindowTitle("Calibración Óptica")
            self.progress_dlg.setWindowModality(Qt.WindowModality.WindowModal)
            self.progress_dlg.setMinimumDuration(0)
            
            # Instanciar el worker
            self.calib_worker = CalibrationWorker(self.controller, z_limit=z_limit, step_increment=800)
            
            # Conectar señales
            self.calib_worker.progress.connect(
                lambda curr, total, msg: (self.progress_dlg.setValue(curr), self.progress_dlg.setLabelText(msg))
            )
            self.calib_worker.finished.connect(self._on_calibration_finished)
            self.calib_worker.error.connect(
                lambda e: QMessageBox.critical(self, "Error de Calibración", f"Fallo durante el barrido:\n{e}")
            )
            self.progress_dlg.canceled.connect(self.calib_worker.stop)
            
            # Iniciar
            self.calib_worker.start()

    def _on_calibration_finished(self, success: bool):
        self.progress_dlg.close()
        if success:
            from datetime import datetime
            hoy = datetime.now().strftime("%Y-%m-%d")
            self.txt_calib_date.setText(hoy)
            QMessageBox.information(self, "Calibración Exitosa", "La tabla de irradiancia ha sido mapeada y guardada correctamente.")
            self._save_config() # Guardamos la fecha en la UI
        else:
            QMessageBox.warning(self, "Calibración Cancelada", "El barrido óptico fue interrumpido.")

    def _start_jog(self, direction):
        if self.controller and hasattr(self.controller, 'motor') and self.controller.motor:
            if not self.controller.motor.is_homed:
                QMessageBox.warning(self, "Advertencia", "El eje Z debe enviarse a Home primero.")
                return
            self.current_jog_dir = direction
            self.jog_timer.start()

    def _stop_jog(self):
        self.jog_timer.stop()
        self.current_jog_dir = None

    def _do_jog_step(self):
        if not self.controller or not self.controller.motor or self.current_jog_dir is None:
            return
        # Mueve 10 pasos rápidos por cada tick del temporizador (aprox. 1/80 de revolución)
        direction = self.controller.motor.DIR_UP if self.current_jog_dir > 0 else self.controller.motor.DIR_DOWN
        self.controller.motor.move_relative(10, direction, speed_delay=0.005)
        # Actualiza la etiqueta en vivo
        self.lbl_live_z.setText(f"Posición en vivo: {self.controller.motor.current_position} pasos")