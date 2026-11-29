# Buscador de Actas — Facultad Interdisciplinaria de Ingeniería (UNISON) v2.4

Sistema web y CLI desarrollado en **Python + Flask + SQLite** para recopilar, indexar y realizar búsquedas difusas de alto rendimiento sobre las actas académicas del H. Consejo Divisional de Ingeniería de la Universidad de Sonora.

## Funcionalidades Principales

* **Recopilación Completa desde el Portal Oficial UNISON**:
  * Analiza `https://fi-ing.unison.mx/historial-de-acuerdos-de-sesiones-del-h-consejo-divisional-de-ingenieria-2018-2023/` y entra automáticamente en todos los apartados y subpáginas de años (`ACTAS 2000` hasta `ACTAS 2023` y años posteriores), evitando colisiones cuando dos años distintos tienen archivos con el mismo nombre (`Acta-1.pdf`).
* **Identificación Precisa del Año de Creación (5 Niveles)**:
  * Hereda el año del apartado/subpágina (`ACTAS 2000`..`ACTAS 2023`+), inspecciona el texto del enlace, nombre del archivo, fecha en la portada del PDF y ruta URL.
* **Sincronización Automática Inteligente por Año Vigente**:
  * Detecta dinámicamente el año calendario actual (`datetime.now().year`).
  * Completa la descarga e indexado de todos los años históricos (`< año actual`) y los congela una vez indexados.
  * Monitorea y actualiza automáticamente **solo el año en curso** (y cualquier año nuevo que se publique). Al cambiar de año calendario (por ejemplo, de `2026` a `2027`), deja de actualizar el año anterior y pasa automáticamente al nuevo año.
* **Soporte OCR e Híbrido (`Tesseract` + `Pillow` + `PyMuPDF`)**: Procesa documentos PDF nativos, escaneados e híbridos.
* **Motor de Búsqueda Optimizado ($O(1)$ Bitmask + Caché LRU)**:
  * Pre-filtrado mediante **máscaras de bits de 36 bits** (`a-z` + `0-9`) + similitud difusa `rapidfuzz` con caché LRU (`functools.lru_cache`).
  * Consultas largas de hasta **600 caracteres** y apertura directa en la página exacta mediante `#page=N` (RFC 3778).
* **Índice de Documentos Analizados**:
  * Catálogo completo con filtro instantáneo, apertura en navegador y eliminación individual (base de datos + archivo físico `.pdf` en `data/pdfs/`).

---

## Instalación y Ejecución

```bash
python -m venv venv
source venv/bin/activate        # En PowerShell: .\venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```

### Comandos CLI (`cli.py`)

```bash
python cli.py status
python cli.py sync
python cli.py list-actas
python cli.py remove-acta 1
python cli.py search "aprobacion plan de estudios"
```
