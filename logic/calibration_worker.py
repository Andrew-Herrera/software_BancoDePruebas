import time
import numpy as np
from datetime import datetime
from PySide6.QtCore import QThread, Signal

class CalibrationWorker(QThread):
    """Ejecuta el barrido óptico automatizado para mapear Irradiancia vs Pasos Z."""
    
    progress = Signal(int, int, str)  # (pasos_actuales, pasos_totales, mensaje)
    finished = Signal(bool)
    error = Signal(str)

    def __init__(self, controller, z_limit: int, num_samples: int = 20, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.z_limit = int(z_limit)
        self.num_samples = max(2, int(num_samples))  # Variable de muestras (Default: 20)
        self.is_running = True

    def run(self):
        driver = None
        try:
            motor = getattr(self.controller, "motor", None)
            driver = getattr(self.controller, "driver", None)
            if not motor or not driver:
                raise RuntimeError("El hardware (Motor o Keithley) no está inicializado.")

            # 1. Referenciación inicial a Home (Liberando tensión en el switch)
            self.progress.emit(0, self.z_limit, "Haciendo Home del eje Z...")
            motor.is_running = True
            motor.home()

            # 2. Configurar la Keithley a 0V Bias para actuar como fotodetector
            driver.set_bias_voltage(0.0)

            # Leer factor de conversión Amperes -> W/m² de la configuración
            config = self.controller.file_manager.load_json_config()
            conversion_factor = float(config.get("k_sensor", 200000.0))

            # 3. Generar 20 puntos equidistantes entre 0 y z_limit (incluye extremos)
            puntos_evaluacion = np.linspace(0, self.z_limit, num=self.num_samples, dtype=int)
            calibration_data = []

            # 4. Barrido espacial de calibración
            for step_idx, current_steps in enumerate(puntos_evaluacion, start=1):
                if not self.is_running:
                    break

                mensaje = f"Muestreando punto {step_idx}/{self.num_samples} ({current_steps} pasos)..."
                self.progress.emit(int(current_steps), self.z_limit, mensaje)

                # Desplazar motor a la posición Z absoluta
                motor.move_to_z(int(current_steps))

                # Medición de corriente fotogenerada con tiempo de estabilización
                v_meas, i_meas = driver.measure_iv_point(0.0, delay_s=0.2)
                corriente_abs = abs(i_meas)
                irradiancia = corriente_abs * conversion_factor

                calibration_data.append((int(current_steps), float(irradiancia), float(corriente_abs)))

            # 5. Finalización y guardado
            driver.disable_output()

            if self.is_running and len(calibration_data) == len(puntos_evaluacion):
                # Guarda los 20 puntos en la tabla SQLite (reemplaza la calibración previa)
                self.controller.db.save_calibration_data(calibration_data)

                # Guardar fecha de última calibración en config.json
                config["last_calib"] = datetime.now().strftime("%Y-%m-%d")
                self.controller.file_manager.save_json_config(config)

                self.finished.emit(True)
            else:
                self.finished.emit(False)  # Cancelado por el usuario

        except Exception as e:
            self.error.emit(str(e))
        finally:
            if driver:
                try:
                    driver.disable_output()
                except Exception:
                    pass

    def stop(self):
        self.is_running = False
        motor = getattr(self.controller, "motor", None)
        if motor:
            motor.is_running = False