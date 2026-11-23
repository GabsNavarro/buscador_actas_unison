# Sistema de Recopilación e Indexación de Actas en PDF (FI - UNISON)

## Integrantes
- **Angel Gabriel Ascaño Navarro**

## Descripción del Sistema
Aplicación web desarrollada en Python con Flask que automatiza la recopilación mediante web scraping de actas en formato PDF publicadas por la Facultad Interdisciplinaria de Ingeniería de la Universidad de Sonora (`https://fi-ing.unison.mx/actas/`), extrae e indexa su contenido en una base de datos SQLite persistente y ofrece un motor de búsqueda tolerante a diferencias de escritura basado en la distancia de **Levenshtein**.

---

## Instalación y Compilación de Estilos

### 1. Requisitos previos
- Python 3.11 o superior
- Node.js 18+ y npm (para compilar Sass y optimizar Bootstrap con PurgeCSS)

### 2. Instalación de dependencias
```bash
python -m venv venv
# Windows:
venv\Scripts\activate
# Linux / macOS:
source venv/bin/activate

pip install -r requirements.txt
npm install
npm run build:prod
```

*(Nota: El paquete incluye una compilación inicial de `static/css/app.min.css` para que pueda ejecutarse de inmediato sin esperar a instalar Node.js, y `npm run build:prod` regenera y purga los estilos desde `static/scss/main.scss`).*

---

## Ejecución en Entorno Productivo (`main`) y de Pruebas (`dev`)

El sistema separa las bases de datos y carpetas de PDFs mediante la variable `APP_ENV`:

- **Modo Productivo (puerto 5000, almacenamiento en `storage/prod/`):**
  ```bash
  # Windows PowerShell:
  $env:APP_ENV="production"; python app.py
  # Linux / macOS:
  APP_ENV=production python app.py
  ```
- **Modo Pruebas (puerto 5001, almacenamiento en `storage/test/`):**
  ```bash
  # Windows PowerShell:
  $env:APP_ENV="testing"; python app.py
  # Linux / macOS:
  APP_ENV=testing python app.py
  ```

---

## Flujo de Uso (Descarga, Nuevas URLs, Indexación y Búsqueda)

1. **Agregar nuevas URLs sin modificar código:**
   - Desde la interfaz web, en el panel lateral **«Agregar nueva URL»**, ingresa la dirección HTTP/HTTPS y una etiqueta opcional.
   - También es posible registrarla por consola con: `python cli.py add-url "https://..." "Etiqueta"`.
   - Las fuentes se almacenan en la tabla `fuentes` de SQLite y persisten entre reinicios.

2. **Descargar e indexar actas:**
   - Presiona **«Descargar nuevos PDFs e indexar»** en la interfaz web (o ejecuta `python cli.py sync`).
   - El crawler recorre la URL oficial y subpáginas pertinentes respetando límites de profundidad (`MAX_CRAWL_DEPTH = 3`), pausas entre solicitudes (`0.8 s`) y control de dominio.
   - Si se vuelve a ejecutar el proceso, los archivos ya existentes en disco y registrados en SQLite se omiten sin generar duplicados.

3. **Realizar búsquedas:**
   - Escribe la consulta en el buscador principal. La consulta lee directamente desde `actas_prod.db` sin volver a ejecutar scraping ni re-leer PDFs.
   - Incluso si se reinicia el servidor Flask (`Ctrl+C`), toda la información permanece disponible de inmediato.

---

## Almacenamiento y Control de Archivos Descargados
- Cada PDF encontrado recibe un identificador único calculado mediante **SHA-256 sobre su URL original** (`<hash>.pdf`) dentro de `storage/prod/pdfs/`. Esto impide que dos documentos distintos con el mismo nombre de archivo en origen se sobrescriban.
- Antes de descargar un documento, el sistema aplica doble verificación: comprueba su existencia en la tabla `documentos` de SQLite y valida con `Path.is_file()` que el archivo siga presente físicamente y tenga tamaño mayor a 0 bytes.
- Se conservan la URL original, el texto del enlace publicado (`titulo_enlace`) y la ruta local.

---

## Criterio de Similitud y Ordenamiento (Levenshtein)
1. **Normalización dual:** Cada fragmento de página (~55 palabras con traslape de 10 palabras) se guarda en dos columnas: `texto_original` (para despliegue con contexto) y `texto_normalizado` (minúsculas, sin acentos Unicode ni signos de puntuación).
2. **Ventana deslizante + `Levenshtein.ratio()`:** Para consultas de $N$ palabras, se desliza una ventana de tamaño $N$ sobre el fragmento normalizado calculando `Levenshtein.ratio(consulta, ventana)` y conservando el puntaje máximo. Adicionalmente, se calcula el promedio de similitud por palabra individual (ponderado al `0.85`) para capturar términos no adyacentes dentro del mismo párrafo.
3. **Umbral de descarte:** Todo fragmento cuya similitud sea inferior a **`0.65` (65%)** se descarta para evitar ruido.
4. **Ordenamiento:** Los resultados se ordenan de mayor a menor porcentaje de similitud.

---

## Limitaciones Conocidas y Extras Implementados
- **Limitaciones:** Los PDFs compuestos únicamente por imágenes escaneadas sin capa de texto incrustada no pueden ser indexados mediante extracción directa; el sistema los detecta automáticamente y los reporta en la vista **«Estado del Índice»**.
- **Extras implementados:**
  - Interfaz responsiva y accesible construida con **Bootstrap 5 selectivo + Sass + PurgeCSS** (`app.min.css`).
  - Catálogo centralizado de errores (`errors/catalog.py`) con trazabilidad exacta de la función que falló ante errores `500`.
  - Aislamiento de entornos `production` y `testing`.
