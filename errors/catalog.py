"""
Catálogo único de errores del sistema.
Centraliza códigos, estados HTTP, categorías y mensajes para ser invocados
sin duplicar cadenas en controladores ni servicios.
"""

ERROR_CATALOG = {
    # --- Errores de entrada en Controllers (400 / 422 / 409) ---
    "INPUT_EMPTY_QUERY": {
        "code": "INPUT_EMPTY_QUERY",
        "status": 400,
        "category": "Validación de Entrada",
        "message": "La consulta está vacía. Escribe al menos una palabra para buscar en las actas."
    },
    "INPUT_QUERY_TOO_LONG": {
        "code": "INPUT_QUERY_TOO_LONG",
        "status": 400,
        "category": "Validación de Entrada",
        "message": "La consulta excede el límite máximo de 150 caracteres permitidos."
    },
    "INPUT_EMPTY_URL": {
        "code": "INPUT_EMPTY_URL",
        "status": 400,
        "category": "Validación de Entrada",
        "message": "Debes proporcionar una dirección URL válida antes de registrarla."
    },
    "INPUT_INVALID_URL": {
        "code": "INPUT_INVALID_URL",
        "status": 422,
        "category": "Validación de Entrada",
        "message": "La URL ingresada no tiene un formato HTTP/HTTPS válido o contiene caracteres no permitidos."
    },
    "INPUT_DUPLICATE_URL": {
        "code": "INPUT_DUPLICATE_URL",
        "status": 409,
        "category": "Validación de Entrada",
        "message": "Esa URL ya se encuentra registrada en el catálogo de fuentes."
    },

    # --- Errores operativos controlados (502 / 422) ---
    "SCRAPER_SOURCE_UNREACHABLE": {
        "code": "SCRAPER_SOURCE_UNREACHABLE",
        "status": 502,
        "category": "Recopilación Web",
        "message": "No fue posible establecer conexión con una o más URLs fuente."
    },
    "PDF_CORRUPT_OR_UNREADABLE": {
        "code": "PDF_CORRUPT_OR_UNREADABLE",
        "status": 422,
        "category": "Extracción PDF",
        "message": "El documento PDF está dañado o no contiene una capa de texto extraíble."
    },

    # --- Error interno de ejecución (500 con trazabilidad exacta de función) ---
    "SYS_INTERNAL_FUNCTION_ERROR": {
        "code": "SYS_INTERNAL_FUNCTION_ERROR",
        "status": 500,
        "category": "Error Interno del Servidor (500)",
        "message": "Ocurrió un fallo interno inesperado durante la ejecución del proceso."
    }
}


def build_error_payload(error_key: str, failed_function: str = None, detail: str = None) -> dict:
    """
    Construye un diccionario estandarizado a partir de una clave del catálogo.

    Parámetros:
        error_key (str): Clave registrada en ERROR_CATALOG.
        failed_function (str, opcional): Nombre calificado de la función que falló.
        detail (str, opcional): Información técnica adicional del fallo.

    Retorna:
        dict: Estructura lista para renderizar en vistas o devolver como respuesta HTTP.
    """
    template = ERROR_CATALOG.get(error_key, ERROR_CATALOG["SYS_INTERNAL_FUNCTION_ERROR"]).copy()
    template["failed_function"] = failed_function
    template["detail"] = detail
    return template
