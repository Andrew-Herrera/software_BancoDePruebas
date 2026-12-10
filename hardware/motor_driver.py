import time

try:
    import RPi.GPIO as GPIO
except ImportError:
    GPIO = None


class MotorDriver:
    """Controlador para Eje Z mediante NEMA 17, driver OKY7417/TB6600 y 3 limit switches NA."""

    def __init__(
        self,
        pin_step: int = 17,
        pin_dir: int = 27,
        pin_limit_home: int = 22,
        pin_limit_top: int = 23,
        pin_presence: int = 24,
        pulsos_por_vuelta: int = 200,
        vueltas_maximas: float = 22.5,
    ):
        self.pin_step = pin_step
        self.pin_dir = pin_dir
        self.pin_limit_home = pin_limit_home
        self.pin_limit_top = pin_limit_top
        self.pin_presence = pin_presence

        self.pulsos_por_vuelta = int(pulsos_por_vuelta)
        self.vueltas_maximas = float(vueltas_maximas)
        self.max_steps_physical = int(self.pulsos_por_vuelta * self.vueltas_maximas)
        self.max_steps_security = int(self.max_steps_physical * 1.05)

        self.current_position = 0
        self.is_homed = False
        self.is_running = True

        # Mapeo físico confirmado: HIGH (1) = Antihorario -> Hacia Home; LOW (0) = Horario -> Subir
        if GPIO is not None:
            self.DIR_DOWN = GPIO.HIGH
            self.DIR_UP = GPIO.LOW

            GPIO.setmode(GPIO.BCM)
            GPIO.setwarnings(False)
            GPIO.setup(self.pin_step, GPIO.OUT, initial=GPIO.LOW)
            GPIO.setup(self.pin_dir, GPIO.OUT, initial=GPIO.LOW)
            GPIO.setup(self.pin_limit_home, GPIO.IN, pull_up_down=GPIO.PUD_UP)
            GPIO.setup(self.pin_limit_top, GPIO.IN, pull_up_down=GPIO.PUD_UP)
            GPIO.setup(self.pin_presence, GPIO.IN, pull_up_down=GPIO.PUD_UP)
        else:
            self.DIR_DOWN = 1
            self.DIR_UP = 0

    def _require_gpio(self) -> None:
        if GPIO is None:
            raise RuntimeError("Hardware GPIO no disponible. Verifica la ejecución en Raspberry Pi.")

    def _check_pin_stable(self, pin: int, target_state: int, reads: int = 3, delay: float = 0.002) -> bool:
        """Rutina antirrebote: confirma que el pin mantenga el estado esperado."""
        if GPIO is None:
            return False
        for _ in range(reads):
            if GPIO.input(pin) != target_state:
                return False
            time.sleep(delay)
        return True

    def is_sample_present(self, reads: int = 2) -> bool:
        """Devuelve True si el holder o sensor está colocado (switch NA cerrado -> LOW)."""
        if GPIO is None:
            return False
        return self._check_pin_stable(self.pin_presence, GPIO.LOW, reads=reads, delay=0.001)

    def _require_sample_present(self) -> None:
        if not self.is_sample_present(reads=3):
            raise RuntimeError(
                "Seguridad mecánica: No se detecta holder ni sensor en la plataforma. "
                "Coloca la pieza antes de mover el eje Z."
            )

    def reset_abort(self) -> None:
        """Rearma el permiso de movimiento antes de iniciar una nueva operación."""
        self.is_running = True

    def stop(self) -> None:
        """Detiene cooperativamente cualquier desplazamiento en curso."""
        self.is_running = False

    def home(self) -> None:
        """Referencia el eje Z en el switch inferior y libera la presión mecánica."""
        self._require_gpio()
        self._require_sample_present()
        self.is_homed = False

        # 1. Si el switch Home ya está activado, subir primero para liberarlo
        if self._check_pin_stable(self.pin_limit_home, GPIO.LOW):
            self.move_relative(steps=100, direction=self.DIR_UP)

        # 2. Descender hasta activar el switch Home con confirmación antirrebote
        GPIO.output(self.pin_dir, self.DIR_DOWN)
        steps_taken = 0

        while not self._check_pin_stable(self.pin_limit_home, GPIO.LOW) and steps_taken < self.max_steps_security:
            if not self.is_running:
                raise RuntimeError("Rutina de Home cancelada por el usuario.")
            if GPIO.input(self.pin_presence) != GPIO.LOW:
                raise RuntimeError("Seguridad: Holder o sensor retirado durante Homing. Movimiento detenido.")
            self._step(delay=0.010)
            steps_taken += 1

        if steps_taken >= self.max_steps_security:
            raise RuntimeError("ERROR CRÍTICO: Limit switch inferior no detectado. Homing abortado.")

        # 3. Retroceso seguro hacia arriba para despresurizar el interruptor
        self.move_relative(steps=25, direction=self.DIR_UP)

        # 4. Confirmar que el switch quedó libre (HIGH)
        if self._check_pin_stable(self.pin_limit_home, GPIO.LOW):
            raise RuntimeError("ERROR MECÁNICO: El limit switch inferior permanece presionado tras el retroceso.")

        self.current_position = 0
        self.is_homed = True

    def move_relative(self, steps: int, direction: int, speed_delay: float = 0.010) -> int:
        """Desplaza el motor verificando los 3 switches en cada paso y retorna pasos reales."""
        self._require_gpio()
        self._require_sample_present()

        GPIO.output(self.pin_dir, direction)
        step_inc = 1 if direction == self.DIR_UP else -1
        steps_executed = 0

        for _ in range(int(steps)):
            if not self.is_running:
                break

            # Protección 1: Presencia continua de holder/sensor
            if GPIO.input(self.pin_presence) != GPIO.LOW:
                raise RuntimeError("Seguridad: Holder o sensor retirado durante el movimiento. Eje detenido.")

            # Protección 2: Tope inferior físico (Home)
            if direction == self.DIR_DOWN and self._check_pin_stable(self.pin_limit_home, GPIO.LOW, reads=2):
                self.current_position = 0
                break

            # Protección 3: Tope superior (límite virtual 22.5 vueltas + switch físico superior)
            if direction == self.DIR_UP:
                if self.current_position >= self.max_steps_physical:
                    break
                if self._check_pin_stable(self.pin_limit_top, GPIO.LOW, reads=2):
                    print("ALERTA: Limit switch superior físico activado. Subida detenida.")
                    break

            self._step(speed_delay)
            self.current_position += step_inc
            steps_executed += 1

        return steps_executed

    def move_to_z(self, target_steps: int) -> int:
        """Posiciona el eje Z en coordenada absoluta usando los pasos reales ejecutados."""
        if not self.is_homed:
            raise RuntimeError("El eje Z no está referenciado. Ejecuta Home primero.")

        target_steps = min(max(0, int(target_steps)), self.max_steps_physical)
        steps_to_move = target_steps - self.current_position

        if steps_to_move == 0:
            return self.current_position

        direction = self.DIR_UP if steps_to_move > 0 else self.DIR_DOWN
        self.move_relative(abs(steps_to_move), direction)
        return self.current_position

    def _step(self, delay: float) -> None:
        GPIO.output(self.pin_step, GPIO.HIGH)
        time.sleep(delay)
        GPIO.output(self.pin_step, GPIO.LOW)
        time.sleep(delay)

    def cleanup(self) -> None:
        """Libera los pines GPIO de forma segura al cerrar la aplicación."""
        if GPIO is not None:
            try:
                GPIO.cleanup([
                    self.pin_step,
                    self.pin_dir,
                    self.pin_limit_home,
                    self.pin_limit_top,
                    self.pin_presence,
                ])
            except Exception:
                pass