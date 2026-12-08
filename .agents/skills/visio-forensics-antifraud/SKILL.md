---
name: visio-forensics-antifraud
description: >-
  Use this skill when building or auditing client-side WebP compression, the
  StorageAdapter, the CPU forensic pipeline (OpenCV, EXIF, ELA, SHA-256, PII
  blur), 768d visual embeddings, or pgvector HNSW duplicate/fraud queries.
---

# Pipeline Forense CPU y Antifraude `pgvector`

Estándar técnico para el procesamiento determinístico de evidencia fotográfica a **costo USD 0 en tokens** y detección de imágenes recicladas/alteradas.

## 1. Pre-procesamiento en Cliente (`frontend/src/utils/imageCompressor.ts`)

Incorporación directa de la devolución docente de Entrega 1:
- Redimensionar y comprimir en el navegador mediante **Canvas API** a formato **WebP `1024x1024`** (preservando relación de aspecto con letterbox o encuadre controlado) antes de enviar por red.
- Ejecutar chequeo preliminar de nitidez/brillo en edge (Prevención de Errores Nielsen #5) e informar ahorro de peso (`MB -> KB`) en la UI.

## 2. Almacenamiento Inmutable (`StorageAdapter` en `backend/app/services/storage.py`)

- Soportar MinIO/S3 (`boto3`) en Docker/Cloud y fallback seguro a filesystem local para tests unitarios.
- Separar estrictamente dos prefijos/buckets:
  - `evidence-raw/`: binario original sin alterar, identificado por `SHA-256` inmutable + timestamp UTC del servidor.
  - `evidence-webp/`: copia normalizada `1024x1024` WebP anonimizada lista para inferencia VLM y visor del perito.

## 3. Barrera Forense CPU (`backend/app/services/forensics.py`)

Timeout duro por imagen de **800 ms**. Si falla el decodificado por corrupción, rechazar antes de invocar cualquier API de IA:

1. **Validación Física:** verificar magic bytes / MIME real (`image/jpeg`, `image/png`, `image/webp`) y límite estricto `<= 15 MB`.
2. **Integridad Criptográfica:** calcular `SHA-256` del binario recibido y registrar timestamp UTC del servidor.
3. **Calidad Óptica (`EXC-01` -> `HTTP 422`):**
   - Varianza del Laplaciano en OpenCV (`cv2.Laplacian(..., cv2.CV_64F).var()`) debe ser `> 100`.
   - Brillo medio en escala de grises debe ser `> 30`.
   - Ante fallo: retornar `HTTP 422 Unprocessable Entity` con mensaje accionable en `< 50 ms` y **USD 0 de consumo IA**.
4. **Metadatos EXIF (`EXC-02`):** extraer fecha/hora y coordenadas GPS con `ExifRead`. Si la fecha es posterior a la denuncia o inconsistente, admitir la foto pero marcar `alerta_exif = True` (inhabilita pre-aprobación automática).
5. **Análisis ELA (*Error Level Analysis*):** recomprimir temporalmente a calidad conocida y medir diferencia de residuos para detectar edición/inpainting local, registrando score forense.
6. **Privacidad en Origen (Ley 25.326):** aplicar difuminado gaussiano determinístico sobre rostros detectados (Haar Cascade OpenCV) antes de persistir en `evidence-webp/` o enviar al VLM.
7. **Normalización Final:** generar WebP `1024x1024` (calidad 85, letterbox).

## 4. Embeddings Visuales 768d y Búsqueda HNSW `pgvector`

- **Embeddings (`backend/app/services/embeddings.py`):** implementar `EmbeddingProviderInterface` con:
  - Modo por defecto **`perceptual_768`** (cloud-safe, determinístico sobre estructuras/bordes/histogramas espaciales normalizados a vector L2 unitario de 768 dimensiones, evitando OOM en contenedores free-tier de 512 MB RAM).
  - Modo opcional **`siglip_local`** para entornos con mayor RAM/GPU.
- **Índice PostgreSQL HNSW:** columna `Vector(768)` en `FotoSiniestro` con índice `hnsw (embedding vector_cosine_ops)` (`m=16, ef_construction=64`), timeout de consulta `<= 500 ms`.
- **Regla Antifraude (`EXC-03`):** excluir fotos del mismo `claim_id`; si la similitud de cosenos (`1 - (embedding <=> target)`) contra otro siniestro es `>= 0.88`, activar `flag_sospecha_fraude = True` y registrar `twin_claim_id`.

## 5. Pasos de Verificación

1. Ejecutar `pytest tests/test_forensics.py` verificando que una foto borrosa o subexpuesta retorna `422` en `< 50 ms` sin llamar al VLM, y una foto 4K nítida normaliza a WebP `< 450 KB`.
2. Ejecutar `pytest tests/test_pgvector_fraud.py` verificando que una foto recortada un 5% y con brillo alterado supera `cosine_similarity >= 0.88` contra la original en `pgvector` y dispara `EXC-03`.
