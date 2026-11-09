import time
try:
    import RPi.GPIO as GPIO
except ImportError:
    GPIO = None

class MotorDriver:
    """Controlador para Eje Z (Enfoque Óptico) mediante NEMA y OKY7417."""
    
    def __init__(self, pin_step: int = 17, pin_dir: int = 27, pin_limit: int = 22,
                 pulsos_por_vuelta: int = 800, vueltas_maximas: float = 23.0):
        self.pin_step = pin_step
        self.pin_dir = pin_dir
        self.pin_limit = pin_limit
        
        # Parametrización del hardware mecánico
        self.pulsos_por_vuelta = pulsos_por_vuelta
        self.vueltas_maximas = vueltas_maximas
        
        # LÍMITES VIRTUALES Y DE SEGURIDAD
        self.max_steps_physical = int(self.pulsos_por_vuelta * self.vueltas_maximas)
        self.max_steps_security = int(self.max_steps_physical * 1.05) # Solo para timeout de Homing
        
        self.current_position = 0
        self.is_homed = False
        
        # MAPEO DE DIRECCIÓN (Protegido para pruebas en Windows)
        if GPIO:
            self.DIR_UP = GPIO.HIGH   
            self.DIR_DOWN = GPIO.LOW  
        else:
            self.DIR_UP = 1   # Valor de fallback simulado
            self.DIR_DOWN = 0 # Valor de fallback simulado

        if GPIO:
            GPIO.setmode(GPIO.BCM)
            GPIO.setwarnings(False)
            # Inicialización calcada de tu script de prueba
            GPIO.setup(self.pin_step, GPIO.OUT, initial=GPIO.LOW)
            GPIO.setup(self.pin_dir, GPIO.OUT, initial=GPIO.LOW)
            GPIO.setup(self.pin_limit, GPIO.IN, pull_up_down=GPIO.PUD_UP)

    def home(self):
        if not GPIO: return
        GPIO.output(self.pin_dir, self.DIR_DOWN)
        steps_taken = 0
        
        while GPIO.input(self.pin_limit) == GPIO.HIGH and steps_taken < self.max_steps_security:
            self._step(delay=0.005) # Velocidad probada
            steps_taken += 1
            
        if steps_taken >= self.max_steps_security:
            self.is_homed = False
            raise RuntimeError("ERROR CRÍTICO: Limit-switch no detectado. Homing abortado.")
            
        self.current_position = 0
        self.is_homed = True
        # Pequeño rebote seguro
        self.move_relative(steps=50, direction=self.DIR_UP, speed_delay=0.005)
        self.current_position = 0

    def move_to_z(self, target_steps: int):
        """Mueve el motor a una coordenada Z absoluta respetando el límite virtual."""
        if not self.is_homed:
            raise RuntimeError("El eje Z no está referenciado (Home).")
            
        # Forzar límite superior virtual (23 vueltas)
        if target_steps > self.max_steps_physical:
            print(f"Límite virtual alcanzado. Restringiendo a {self.max_steps_physical} pasos.")
            target_steps = self.max_steps_physical
            
        steps_to_move = target_steps - self.current_position
        direction = self.DIR_UP if steps_to_move > 0 else self.DIR_DOWN
        self.move_relative(abs(steps_to_move), direction)
        self.current_position = target_steps

    def move_relative(self, steps: int, direction: int, speed_delay: float = 0.005):
        if not GPIO: return
        GPIO.output(self.pin_dir, direction)
        step_inc = 1 if direction == self.DIR_UP else -1 
        
        for _ in range(steps):
            # 1. Protección inferior (Interruptor Home)
            if direction == self.DIR_DOWN and GPIO.input(self.pin_limit) == GPIO.LOW:
                print("Límite inferior físico alcanzado.")
                self.current_position = 0
                break
                
            # 2. Protección superior (Límite Virtual)
            if direction == self.DIR_UP and self.current_position >= self.max_steps_physical:
                print("Límite superior virtual alcanzado.")
                break

            self._step(speed_delay)
            self.current_position += step_inc

    def _step(self, delay: float):
        # Secuencia exacta de tu prueba
        GPIO.output(self.pin_step, GPIO.HIGH)
        time.sleep(delay)
        GPIO.output(self.pin_step, GPIO.LOW)
        time.sleep(delay)