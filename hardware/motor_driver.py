# hardware/motor_driver.py
import time
try:
    import RPi.GPIO as GPIO
except ImportError:
    GPIO = None

class MotorDriver:
    """Controlador para Eje Z (Enfoque Óptico) mediante NEMA y OKY7417 / TB6600."""
    
    def __init__(self, pin_step: int = 17, pin_dir: int = 27, pin_limit: int = 22,
                 pulsos_por_vuelta: int = 800, vueltas_maximas: float = 23.0):
        self.pin_step = pin_step
        self.pin_dir = pin_dir
        self.pin_limit = pin_limit
        
        self.pulsos_por_vuelta = pulsos_por_vuelta
        self.vueltas_maximas = vueltas_maximas
        self.max_steps_physical = int(self.pulsos_por_vuelta * self.vueltas_maximas)
        self.max_steps_security = int(self.max_steps_physical * 1.05)
        
        self.current_position = 0
        self.is_homed = False
        self.is_running = True # Para cancelación cooperativa

        # MAPEO SEGÚN HARDWARE: HIGH = Hacia Home (Bajar), LOW = Alejar (Subir)
        if GPIO:
            self.DIR_DOWN = GPIO.HIGH # 1: Antihorario -> Hacia Home
            self.DIR_UP = GPIO.LOW    # 0: Horario -> Se aleja de Home
            
            GPIO.setmode(GPIO.BCM)
            GPIO.setwarnings(False)
            GPIO.setup(self.pin_step, GPIO.OUT, initial=GPIO.LOW)
            GPIO.setup(self.pin_dir, GPIO.OUT, initial=GPIO.LOW)
            GPIO.setup(self.pin_limit, GPIO.IN, pull_up_down=GPIO.PUD_UP)
        else:
            self.DIR_DOWN = 1
            self.DIR_UP = 0

    def _check_limit_stable(self, target_state: int, reads: int = 3, delay: float = 0.003) -> bool:
        """Rutina de antirrebote: confirma el estado del limit-switch tras lecturas consecutivas."""
        if not GPIO:
            return False
        for _ in range(reads):
            if GPIO.input(self.pin_limit) != target_state:
                return False
            time.sleep(delay)
        return True

    def home(self):
        """Secuencia de referenciación segura con despresurización y antirrebote."""
        if not GPIO:
            raise RuntimeError("Hardware GPIO no disponible en el sistema.")
        
        self.is_homed = False
        
        # 1. Si el interruptor ya está presionado al iniciar, libera la presión subiendo (DIR_UP)
        if self._check_limit_stable(GPIO.LOW):
            self.move_relative(steps=200, direction=self.DIR_UP)
            
        # 2. Desplazamiento continuo hacia Home (DIR_DOWN)
        GPIO.output(self.pin_dir, self.DIR_DOWN)
        steps_taken = 0
        
        while not self._check_limit_stable(GPIO.LOW) and steps_taken < self.max_steps_security:
            if not self.is_running:
                raise RuntimeError("Homing abortado por el usuario.")
            self._step(delay=0.005)
            steps_taken += 1
            
        if steps_taken >= self.max_steps_security:
            raise RuntimeError("ERROR CRÍTICO: Limit-switch no detectado. Timeout de Homing.")
            
        # 3. Pequeño retroceso en dirección de subida (DIR_UP) para liberar el pulsador
        self.move_relative(steps=50, direction=self.DIR_UP)
        
        # 4. Verificar que el interruptor haya quedado despresurizado (HIGH)
        if self._check_limit_stable(GPIO.LOW):
            raise RuntimeError("ERROR MECÁNICO: El interruptor no se liberó tras el rebote.")
            
        self.current_position = 0
        self.is_homed = True

    def move_relative(self, steps: int, direction: int, speed_delay: float = 0.005) -> int:
        """Mueve el motor y devuelve los pasos reales ejecutados para evitar descalibración."""
        if not GPIO:
            return 0
            
        GPIO.output(self.pin_dir, direction)
        step_inc = 1 if direction == self.DIR_UP else -1
        steps_executed = 0
        
        for _ in range(steps):
            if not self.is_running:
                break
                
            # Protección física inferior (Limit Switch en Bajar)
            if direction == self.DIR_DOWN and self._check_limit_stable(GPIO.LOW, reads=2):
                self.current_position = 0
                break
                
            # Protección física superior (Límite Virtual en Subir)
            if direction == self.DIR_UP and self.current_position >= self.max_steps_physical:
                break
                
            self._step(speed_delay)
            self.current_position += step_inc
            steps_executed += 1
            
        return steps_executed

    def move_to_z(self, target_steps: int) -> int:
        """Lleva el motor a una posición Z absoluta basándose en pasos reales ejecutados."""
        if not self.is_homed:
            raise RuntimeError("El eje Z no está referenciado (Home).")
            
        target_steps = min(max(0, target_steps), self.max_steps_physical)
        steps_to_move = target_steps - self.current_position
        
        if steps_to_move == 0:
            return self.current_position
            
        direction = self.DIR_UP if steps_to_move > 0 else self.DIR_DOWN
        self.move_relative(abs(steps_to_move), direction)
        return self.current_position

    def _step(self, delay: float):
        GPIO.output(self.pin_step, GPIO.HIGH)
        time.sleep(delay)
        GPIO.output(self.pin_step, GPIO.LOW)
        time.sleep(delay)