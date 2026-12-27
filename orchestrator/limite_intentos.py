"""Límite de intentos por ventana de tiempo, en memoria y por clave (IP o usuario)."""

import time
from collections import deque
from threading import Lock

# Por encima de este número de claves se barren las que ya no tienen intentos recientes, para que
# quien prueba miles de nombres distintos no haga crecer la memoria.
CLAVES_ANTES_DE_BARRER = 1024


class LimiteIntentos:
    def __init__(self, maximo: int, ventana_s: float = 60.0) -> None:
        self.maximo = maximo
        self.ventana_s = ventana_s
        self._intentos: dict[str, deque[float]] = {}
        self._candado = Lock()

    def registrar(self, clave: str) -> bool:
        """Anota un intento. Devuelve False, sin anotarlo, si la clave ya llegó al máximo."""
        with self._candado:
            momento = time.monotonic()
            if len(self._intentos) > CLAVES_ANTES_DE_BARRER:
                self._barrer(momento)
            recientes = self._intentos.setdefault(clave, deque())
            self._descartar_vencidos(recientes, momento)
            if len(recientes) >= self.maximo:
                return False
            recientes.append(momento)
            return True

    def reiniciar(self) -> None:
        with self._candado:
            self._intentos.clear()

    def _descartar_vencidos(self, recientes: deque[float], momento: float) -> None:
        while recientes and recientes[0] <= momento - self.ventana_s:
            recientes.popleft()

    def _barrer(self, momento: float) -> None:
        for clave in list(self._intentos):
            self._descartar_vencidos(self._intentos[clave], momento)
            if not self._intentos[clave]:
                del self._intentos[clave]
