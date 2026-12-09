/**
 * Pre-escalado y compresión WebP 1024×1024 en navegador (Canvas API)
 * + validación óptica preliminar (varianza Laplaciana > 100 y brillo > 30)
 * incorporando la devolución docente para evitar saturación de ancho de banda y consumo de tokens.
 */

export const TARGET_IMAGE_SIZE = 1024;
export const WEBP_QUALITY = 0.85;
export const MAX_UPLOAD_BYTES = 15 * 1024 * 1024;
export const LAPLACIAN_THRESHOLD = 100;
export const BRIGHTNESS_THRESHOLD = 30;
export const ALLOWED_MIME_TYPES = [
  "image/jpeg",
  "image/png",
  "image/webp",
] as const;

export interface CompressedImageResult {
  file: File;
  previewUrl: string;
  originalName: string;
  originalBytes: number;
  compressedBytes: number;
  savingsPercent: number;
  outputMime: string;
  width: number;
  height: number;
  laplacianVariance: number;
  meanBrightness: number;
  isSharpOk: boolean;
  isBrightnessOk: boolean;
  edgePassed: boolean;
  warnings: string[];
  processingMs: number;
}

interface DecodedSource {
  width: number;
  height: number;
  drawTo: (
    ctx: CanvasRenderingContext2D,
    dx: number,
    dy: number,
    dw: number,
    dh: number,
  ) => void;
  cleanup: () => void;
}

async function decodeImageFile(file: File): Promise<DecodedSource> {
  if (typeof createImageBitmap === "function") {
    const bitmap = await createImageBitmap(file);
    return {
      width: bitmap.width,
      height: bitmap.height,
      drawTo: (ctx, dx, dy, dw, dh) => ctx.drawImage(bitmap, dx, dy, dw, dh),
      cleanup: () => bitmap.close(),
    };
  }

  const objectUrl = URL.createObjectURL(file);
  try {
    const img = await new Promise<HTMLImageElement>((resolve, reject) => {
      const el = new Image();
      el.onload = () => resolve(el);
      el.onerror = () =>
        reject(new Error("No se pudo decodificar la imagen seleccionada."));
      el.src = objectUrl;
    });
    return {
      width: img.naturalWidth || img.width,
      height: img.naturalHeight || img.height,
      drawTo: (ctx, dx, dy, dw, dh) => ctx.drawImage(img, dx, dy, dw, dh),
      cleanup: () => URL.revokeObjectURL(objectUrl),
    };
  } catch (err) {
    URL.revokeObjectURL(objectUrl);
    throw err;
  }
}

function computeOpticalMetrics(imageData: ImageData): {
  laplacianVariance: number;
  meanBrightness: number;
} {
  const { data, width, height } = imageData;
  const totalPixels = width * height;
  if (width < 3 || height < 3 || totalPixels === 0) {
    return { laplacianVariance: 0, meanBrightness: 0 };
  }

  const gray = new Float32Array(totalPixels);
  let sumLuminance = 0;

  for (let i = 0, p = 0; i < data.length; i += 4, p += 1) {
    // Misma ponderación Rec.601 que cv2.cvtColor(BGR2GRAY)
    const lum = 0.299 * data[i] + 0.587 * data[i + 1] + 0.114 * data[i + 2];
    gray[p] = lum;
    sumLuminance += lum;
  }

  const meanBrightness = sumLuminance / totalPixels;

  let lapSum = 0;
  let lapSqSum = 0;
  let count = 0;

  for (let y = 1; y < height - 1; y += 1) {
    const rowOffset = y * width;
    for (let x = 1; x < width - 1; x += 1) {
      const idx = rowOffset + x;
      const lap =
        gray[idx - width] +
        gray[idx + width] +
        gray[idx - 1] +
        gray[idx + 1] -
        4 * gray[idx];
      lapSum += lap;
      lapSqSum += lap * lap;
      count += 1;
    }
  }

  if (count === 0) {
    return { laplacianVariance: 0, meanBrightness };
  }

  const meanLap = lapSum / count;
  const laplacianVariance = Math.max(0, lapSqSum / count - meanLap * meanLap);

  return {
    laplacianVariance: Number(laplacianVariance.toFixed(1)),
    meanBrightness: Number(meanBrightness.toFixed(1)),
  };
}

function canvasToBlob(
  canvas: HTMLCanvasElement,
  mime: string,
  quality: number,
): Promise<Blob | null> {
  return new Promise((resolve) => {
    canvas.toBlob((blob) => resolve(blob), mime, quality);
  });
}

function replaceFileExtension(name: string, ext: string): string {
  const base = name.replace(/\.[^/.]+$/, "").trim() || "evidencia";
  return `${base}.${ext}`;
}

export async function compressAndValidateImage(
  inputFile: File,
): Promise<CompressedImageResult> {
  const startedAt = performance.now();

  if (inputFile.size <= 0) {
    throw new Error("El archivo seleccionado está vacío.");
  }
  if (inputFile.size > MAX_UPLOAD_BYTES) {
    throw new Error(
      "La imagen supera el límite máximo permitido de 15 MB por archivo.",
    );
  }
  if (
    inputFile.type &&
    !ALLOWED_MIME_TYPES.includes(
      inputFile.type as (typeof ALLOWED_MIME_TYPES)[number],
    )
  ) {
    throw new Error(
      `Formato no soportado (${inputFile.type}). Utilice JPEG, PNG o WebP.`,
    );
  }

  const decoded = await decodeImageFile(inputFile);
  try {
    const canvas = document.createElement("canvas");
    canvas.width = TARGET_IMAGE_SIZE;
    canvas.height = TARGET_IMAGE_SIZE;
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    if (!ctx) {
      throw new Error("El navegador no pudo inicializar el contexto Canvas 2D.");
    }

    // Letterbox oscuro preservando relación de aspecto sin deformar abolladuras
    ctx.fillStyle = "#0b1120";
    ctx.fillRect(0, 0, TARGET_IMAGE_SIZE, TARGET_IMAGE_SIZE);

    const scale = Math.min(
      TARGET_IMAGE_SIZE / Math.max(1, decoded.width),
      TARGET_IMAGE_SIZE / Math.max(1, decoded.height),
    );
    const drawW = Math.max(1, Math.round(decoded.width * scale));
    const drawH = Math.max(1, Math.round(decoded.height * scale));
    const offsetX = Math.floor((TARGET_IMAGE_SIZE - drawW) / 2);
    const offsetY = Math.floor((TARGET_IMAGE_SIZE - drawH) / 2);

    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = "high";
    decoded.drawTo(ctx, offsetX, offsetY, drawW, drawH);

    // Métricas ópticas sobre el recorte útil antes de subir (Nielsen #5)
    const sampleData = ctx.getImageData(offsetX, offsetY, drawW, drawH);
    const { laplacianVariance, meanBrightness } =
      computeOpticalMetrics(sampleData);

    let outputBlob = await canvasToBlob(canvas, "image/webp", WEBP_QUALITY);
    let outputMime = "image/webp";
    let outputExt = "webp";

    if (!outputBlob || outputBlob.type !== "image/webp") {
      outputBlob = await canvasToBlob(canvas, "image/jpeg", 0.88);
      outputMime = "image/jpeg";
      outputExt = "jpg";
    }

    if (!outputBlob) {
      throw new Error("No se pudo generar el archivo WebP comprimido.");
    }

    const compressedFile = new File(
      [outputBlob],
      replaceFileExtension(inputFile.name, outputExt),
      {
        type: outputMime,
        lastModified: Date.now(),
      },
    );

    const savingsPercent =
      inputFile.size > 0
        ? Math.max(
            0,
            Math.round(
              ((inputFile.size - compressedFile.size) / inputFile.size) * 100,
            ),
          )
        : 0;

    const isSharpOk = laplacianVariance > LAPLACIAN_THRESHOLD;
    const isBrightnessOk = meanBrightness > BRIGHTNESS_THRESHOLD;
    const warnings: string[] = [];

    if (!isSharpOk) {
      warnings.push(
        `Imagen desenfocada (Laplaciano ${laplacianVariance} ≤ ${LAPLACIAN_THRESHOLD}). Sostenga firme el celular y repita la toma.`,
      );
    }
    if (!isBrightnessOk) {
      warnings.push(
        `Iluminación insuficiente (brillo ${meanBrightness} ≤ ${BRIGHTNESS_THRESHOLD}). Acerque el vehículo a una zona iluminada o active flash.`,
      );
    }

    const previewUrl = URL.createObjectURL(compressedFile);

    return {
      file: compressedFile,
      previewUrl,
      originalName: inputFile.name,
      originalBytes: inputFile.size,
      compressedBytes: compressedFile.size,
      savingsPercent,
      outputMime,
      width: TARGET_IMAGE_SIZE,
      height: TARGET_IMAGE_SIZE,
      laplacianVariance,
      meanBrightness,
      isSharpOk,
      isBrightnessOk,
      edgePassed: isSharpOk && isBrightnessOk,
      warnings,
      processingMs: Math.round(performance.now() - startedAt),
    };
  } finally {
    decoded.cleanup();
  }
}

/**
 * Genera una fotografía sintética de alta resolución y alto contraste (2048×1536 PNG > 400 KB)
 * para demostrar compresión MB -> KB y aprobación del filtro Laplaciano (> 100) en cliente y backend.
 */
export async function createDemoSharpPhotoFile(
  angleCode: string,
): Promise<File> {
  const width = 2048;
  const height = 1536;
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d");
  if (!ctx) {
    throw new Error("Canvas 2D no disponible.");
  }

  // Fondo taller iluminado con textura fina de alto contraste (garantiza Laplaciano > 100)
  const bg = ctx.createLinearGradient(0, 0, width, height);
  bg.addColorStop(0, "#475569");
  bg.addColorStop(0.5, "#64748b");
  bg.addColorStop(1, "#334155");
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, width, height);

  // Grilla de calibración técnica nítida
  ctx.strokeStyle = "rgba(241, 245, 249, 0.45)";
  ctx.lineWidth = 2;
  for (let x = 0; x < width; x += 32) {
    ctx.beginPath();
    ctx.moveTo(x, 0);
    ctx.lineTo(x, height);
    ctx.stroke();
  }
  for (let y = 0; y < height; y += 32) {
    ctx.beginPath();
    ctx.moveTo(0, y);
    ctx.lineTo(width, y);
    ctx.stroke();
  }

  // Patrón de alta frecuencia en bordes para asegurar textura real
  for (let i = 0; i < 420; i += 1) {
    const rx = (i * 97) % (width - 60);
    const ry = (i * 53) % (height - 60);
    ctx.fillStyle = i % 2 === 0 ? "#f8fafc" : "#0f172a";
    ctx.fillRect(rx, ry, 6, 6);
  }

  // Carrocería de vehículo nítida con reflejos y zona de impacto
  ctx.fillStyle = "#cbd5e1";
  ctx.strokeStyle = "#0f172a";
  ctx.lineWidth = 6;
  ctx.beginPath();
  ctx.moveTo(320, 980);
  ctx.lineTo(420, 620);
  ctx.lineTo(840, 460);
  ctx.lineTo(1420, 460);
  ctx.lineTo(1690, 700);
  ctx.lineTo(1760, 980);
  ctx.closePath();
  ctx.fill();
  ctx.stroke();

  // Ruedas con llantas multi-rayo
  for (const cx of [620, 1440]) {
    ctx.fillStyle = "#0f172a";
    ctx.beginPath();
    ctx.arc(cx, 990, 150, 0, Math.PI * 2);
    ctx.fill();
    ctx.strokeStyle = "#e2e8f0";
    ctx.lineWidth = 8;
    ctx.beginPath();
    ctx.arc(cx, 990, 95, 0, Math.PI * 2);
    ctx.stroke();
  }

  // Marcador de impacto nítido en guardabarros
  ctx.strokeStyle = "#ef4444";
  ctx.lineWidth = 8;
  ctx.strokeRect(460, 680, 340, 220);
  ctx.fillStyle = "#0f172a";
  ctx.fillRect(460, 620, 380, 52);
  ctx.fillStyle = "#f8fafc";
  ctx.font = "bold 28px monospace";
  ctx.fillText(`ANGULO: ${angleCode} · AF-324-KP`, 480, 656);

  const pngBlob = await canvasToBlob(canvas, "image/png", 1);
  if (!pngBlob) {
    throw new Error("No se pudo generar la imagen demo nítida.");
  }
  return new File([pngBlob], `captura_${angleCode.toLowerCase()}_4k_demo.png`, {
    type: "image/png",
    lastModified: Date.now(),
  });
}

/**
 * Genera una imagen deliberadamente borrosa (gradiente suave, Laplaciano < 15)
 * para demostrar prevención en cliente (Nielsen #5) y rechazo HTTP 422 a costo USD 0.
 */
export async function createDemoBlurryPhotoFile(): Promise<File> {
  const width = 1024;
  const height = 1024;
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d");
  if (!ctx) {
    throw new Error("Canvas 2D no disponible.");
  }

  const grad = ctx.createRadialGradient(512, 512, 40, 512, 512, 620);
  grad.addColorStop(0, "#94a3b8");
  grad.addColorStop(0.5, "#64748b");
  grad.addColorStop(1, "#475569");
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, width, height);

  const blob = await canvasToBlob(canvas, "image/jpeg", 0.75);
  if (!blob) {
    throw new Error("No se pudo generar la imagen borrosa de prueba.");
  }
  return new File([blob], "prueba_borrosa_laplaciano_bajo.jpg", {
    type: "image/jpeg",
    lastModified: Date.now(),
  });
}
