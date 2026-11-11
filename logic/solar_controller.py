# logic/solar_controller.py
import numpy as np
import math
import traceback

# Importación segura de analíticas
try:
    from logic import pv_analytics
except Exception as e:
    print("CRÍTICO: No se pudo importar pv_analytics.py")
    traceback.print_exc()
    pv_analytics = None

from logic.instrument_worker import InstrumentWorker

class SolarController:
    """Capa Lógica: Gestiona la comunicación entre UI, Hardware y Almacenamiento."""
    def __init__(self, db_manager, file_manager, keithley_driver=None, motor=None, thermal=None):
        self.db = db_manager
        self.file_manager = file_manager
        self.driver = keithley_driver
        self.motor = motor
        self.thermal = thermal
        self.active_worker = None

    def start_sweep_execution(self, params: dict, parent_ui=None):
        """Prepara el hardware y crea el worker de adquisición."""

        config = self.file_manager.load_json_config()
        demo_mode = config.get("demo_mode", True)

        if not demo_mode:
            if not self.driver or not self.driver.is_connected:
                raise RuntimeError(
                    "La Keithley 2401 no está conectada. "
                    "Conecta y verifica el instrumento antes de iniciar."
                )

        self.active_worker = InstrumentWorker(
            controller=self,
            params=params,
            parent=parent_ui
        )

        return self.active_worker

    def calculate_metrics(self, v_list: list, i_list: list, area_cm2: float, irradiance: float) -> dict:
        """Calcula métricas fotovoltaicas puras filtrando fallos matemáticos."""
        metrics = {"voc": None, "jsc": None, "isc": None, "ff": None, "eta": None}
        
        if pv_analytics and hasattr(pv_analytics, 'calculate_pv_parameters'):
            try:
                i_arr = np.array(i_list)
                i_calc = i_arr if np.mean(i_arr) < 0 else -i_arr 
                
                config = self.file_manager.load_json_config()
                polarity = config.get("graph_polarity", "Direct")

                calc = pv_analytics.calculate_pv_parameters(
                    voltage=[float(x) for x in v_list],
                    current=[float(x) for x in i_list], # Crudos
                    area_cm2=float(area_cm2),
                    irradiance_w_m2=float(irradiance),
                    polarity=polarity # Se pasa a la capa analítica
                )

                if calc:
                    for k, v in calc.items():
                        clean_val = v
                        if v is None or (isinstance(v, float) and math.isnan(v)):
                            clean_val = None
                        metrics[k.lower()] = clean_val
                        
            except Exception as calc_err:
                print("\n--- AVISO: Fallo interno en pv_analytics.py ---")
                print(f"Motivo: {calc_err}")
        return metrics

    def delete_experiments(self, exp_ids: list) -> bool:
        if hasattr(self, 'db'):
            return self.db.delete_experiments(exp_ids)
        return False
        
    def export_report(self, filepath: str, meta_file: dict, curves_points: dict, curves_metrics: dict) -> bool:
        if filepath.endswith('.csv'):
            return self.file_manager.write_csv_report(filepath, meta_file, curves_points, curves_metrics)
        elif filepath.endswith('.xlsx'):
            return self.file_manager.write_excel_report(filepath, meta_file, curves_points, curves_metrics)
        return False

    def save_settings(self, config_dict: dict):
        self.file_manager.save_json_config(config_dict)

    def get_full_history(self):
        return self.db.get_full_history()

    def get_historical_metrics(self, exp_id: int):
        meta = self.db.get_experiment_meta(exp_id)
        if not meta: return {}
        return {
            "voc": meta.get("voc"), "isc": meta.get("isc"), 
            "jsc": meta.get("jsc"), "ff": meta.get("ff"), "eta": meta.get("eficiencia")
        }

    def calculate_motor_steps(self, target_irradiance: float) -> int:
        """
        Calcula la posición Z (en pasos) requerida para la irradiancia objetivo.
        Soporta los modos: 'Tabla (Interpolación)' y 'Ecuación (FHL-102)'.
        """
        if target_irradiance <= 0:
            return 0  # 0 W/m² (Oscuridad) envía el motor a Home (Z = 0)

        config = self.file_manager.load_json_config()
        calc_mode = config.get("calib_mode", "Tabla (Interpolación)")

        motor = getattr(self, "motor", None)

        if motor is not None:
            # Lee dinámicamente el límite físico exacto con el que fue instanciado el motor (ej. 22.5 o 23.0 vueltas)
            max_physical = motor.max_steps_physical 
        else:
            # Respaldo solo en caso de que el motor no esté inicializado
            steps_rev = int(config.get("motor_steps_rev", 800))
            vueltas_cfg = float(config.get("vueltas_maximas", 22.5))
            max_physical = int(vueltas_cfg * steps_rev)

        z_focus = int(config.get("z_focus", 0))
        if z_focus <= 0:
            z_focus = max_physical

        # =========================================================================
        # OPCIÓN 1: MODO TABLA (Empírico - Requiere datos guardados en BD)
        # =========================================================================
        if "Tabla" in calc_mode:
            calib_data = self.db.get_calibration_data()
            if not calib_data:
                raise RuntimeError(
                    "No existe una tabla de calibración guardada.\n"
                    "Por favor, ejecute el 'Protocolo de Calibración' con el sensor BPW20RF en la pestaña Metrología."
                )

            pasos_arr = np.array([row['numero_pasos'] for row in calib_data])
            irr_arr = np.array([row['irradiancia_medida'] for row in calib_data])

            # Aseguramos orden ascendente de irradiancia para np.interp
            sort_idx = np.argsort(irr_arr)
            target_steps = np.interp(target_irradiance, irr_arr[sort_idx], pasos_arr[sort_idx])
            return max(0, int(target_steps))

        # =========================================================================
        # OPCIÓN 2: MODO ECUACIÓN (Analítico - Basado en caracterización FHL-102)
        # =========================================================================
        else:
            # 1. Configuración Cinemática (Husillo SFU8010)
            p_husillo_m = float(config.get("spindle_pitch_m", 0.010))  # 10 mm/rev (SFU8010)
            steps_rev = int(config.get("motor_steps_rev", 800))       # Leído del ComboBox (SW1-SW3)
            pasos_por_metro = steps_rev / p_husillo_m                   # Pasos por metro de recorrido

            # 2. Constantes Ópticas Caracterizadas (FHL-102 + BPW20RF)
            H_1SOL = 0.04915    # 49.15 mm: Distancia requerida para 1 Sol (1000 W/m²)
            K_OPT = 1500.0      # Constante de regresión experimental
            N_EXP = 1.85        # Exponente de atenuación 'n'
            H0_OFFSET = 0.02    # Offset h0 (20 mm)

            # 3. Cálculo de la distancia objetivo h (en metros)
            if target_irradiance == 1000.0:
                h_destino = H_1SOL
            else:
                g_safe = max(1.0, target_irradiance)
                h_destino = (K_OPT / g_safe) ** (1.0 / N_EXP) - H0_OFFSET

            # 4. Cálculo del delta de posición respecto a Z_focal (1 Sol)
            # Si h_destino > H_1SOL (ej. 500 W/m²), la muestra debe estar MÁS LEJOS (más abajo).
            # Como alejarse implica reducir Z, la diferencia delta_h es negativa sobre Z_focal.
            delta_h = h_destino - H_1SOL
            target_steps = z_focus + int(round(-delta_h * pasos_por_metro))

            return max(0, target_steps)