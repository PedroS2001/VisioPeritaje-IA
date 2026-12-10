import detalleDanoGuide from "../assets/guides/detalle_dano.png";
import frontalGuide from "../assets/guides/frontal.png";
import lateralDerGuide from "../assets/guides/lateral_der.png";
import lateralIzqGuide from "../assets/guides/lateral_izq.png";
import tableroKmGuide from "../assets/guides/tablero_km.png";
import traseraGuide from "../assets/guides/trasera.png";
import type { AnguloFoto } from "../types/domain";

interface GuideAsset {
  src: string;
  alt: string;
}

const GUIDE_ASSETS: Record<AnguloFoto, GuideAsset> = {
  FRONTAL: {
    src: frontalGuide,
    alt: "Silueta guía frontal del vehículo para alinear ópticas y paragolpes",
  },
  LATERAL_IZQ: {
    src: lateralIzqGuide,
    alt: "Silueta guía lateral izquierda del vehículo mirando hacia la izquierda",
  },
  LATERAL_DER: {
    src: lateralDerGuide,
    alt: "Silueta guía lateral derecha del vehículo mirando hacia la derecha",
  },
  DETALLE_DANO: {
    src: detalleDanoGuide,
    alt: "Guía de encuadre de detalle del daño a 50 cm perpendicular al panel",
  },
  TABLERO_KM: {
    src: tableroKmGuide,
    alt: "Guía de tablero instrumental y odómetro legible",
  },
  TRASERA: {
    src: traseraGuide,
    alt: "Silueta guía trasera del vehículo para alinear baúl y ópticas",
  },
  OTRO: {
    src: traseraGuide,
    alt: "Silueta guía de referencia del vehículo",
  },
};

export function VehicleSilhouetteOverlay({ angulo }: { angulo: AnguloFoto }) {
  const guide = GUIDE_ASSETS[angulo];

  return (
    <img
      src={guide.src}
      alt={guide.alt}
      draggable={false}
      className="block aspect-[4/3] w-full select-none bg-black object-contain"
    />
  );
}
