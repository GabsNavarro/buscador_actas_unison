"""
Excepciones personalizadas del dominio de la aplicación.
"""

from errors.catalog import build_error_payload


class AppSystemError(Exception):
    """
    Excepción base del sistema que transporta el payload del catálogo de errores
    y el identificador exacto de la función donde ocurrió el fallo.
    """

    def __init__(self, error_key: str, failed_function: str = None, detail: str = None):
        self.payload = build_error_payload(
            error_key=error_key,
            failed_function=failed_function,
            detail=detail
        )
        self.status_code = self.payload["status"]
        super().__init__(f"[{self.payload['code']}] {self.payload['message']} ({failed_function})")
