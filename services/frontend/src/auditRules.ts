// Nombres de las reglas de limpieza para /audit. Los códigos son los de analysis/ANOMALIAS.md;
// el backend manda solo el código, igual que manda los géneros en inglés (genres.ts).

import type { AuditCollection } from "./audit";

interface RuleText {
  name: string;
  description: string;
}

// G2 significa cosas distintas en cada colección: la clave lleva la colección.
const RULES: Record<string, RuleText> = {
  "movies:P1": { name: "Año rescatado", description: "Texto, «è», «circa» o negativo → número de 4 dígitos." },
  "movies:P2": { name: "Duración en minutos", description: "«1h 25m», «100 min» o negativa → minutos." },
  "movies:P3": { name: "Géneros corregidos", description: "Texto partido en lista y espacios sobrantes recortados." },
  "movies:P4": { name: "Título recortado", description: "Espacios al inicio o al final." },
  "movies:P5": { name: "Rating de IMDb ajustado", description: "Escala ×10 → ÷10, y texto → número." },
  "movies:A5": { name: "Completado desde una copia", description: "Al fusionar duplicados, el dato faltante se toma de otra copia." },
  "movies:A12": { name: "Rating de IMDb centinela", description: "14.5, -1 o vacío no son ratings: pasan a null." },
  "movies:A14": { name: "Votos de IMDb", description: "Texto con comas → número; vacíos → null." },
  "movies:A15": { name: "Rating de IMDb sin votos", description: "Un promedio sin cantidad de votos no tiene respaldo: null." },
  "movies:A16": { name: "Contador de reseñas recalculado", description: "num_mflix_comments no coincidía con las reseñas visibles." },
  "movies:A17": { name: "Guionistas reunidos", description: "Nombres cortados por comas dentro de un paréntesis, vueltos a unir." },
  "movies:A18": { name: "Personas repetidas", description: "Copias idénticas en guionistas, elenco o dirección." },
  "movies:A20": { name: "Clasificación normalizada", description: "Mayúsculas; UNRATED → NOT RATED." },
  "movies:A23": { name: "Servidor del póster", description: "Dominio viejo de IMDb → m.media-amazon.com." },
  "movies:A25": { name: "Premios recalculados", description: "Victorias y nominaciones mal sumadas, recalculadas desde el texto." },
  "movies:G2": { name: "Película duplicada descartada", description: "Copia sobrante: se fusionó en la ganadora (soft delete)." },
  "reviews:B2": { name: "Fecha normalizada", description: "Texto dd/mm/aaaa, ISO o epoch → fecha." },
  "reviews:B4": { name: "Reseña anónima descartada", description: "Sin usuario o con usr_0000 (soft delete)." },
  "reviews:B5": { name: "Rating inválido", description: "Fuera de 1–5 (10, 100, 999, -1…): pasa a null." },
  "reviews:B6": { name: "Rating desde el texto", description: "Recuperado de «N stars» en el comentario." },
  "reviews:B7": { name: "Comentario basura oculto", description: "Vacío o sin contenido: se oculta el texto, el voto queda." },
  "reviews:B9": { name: "Fecha «yesterday» o «circa»", description: "«yesterday» → null; «circa 2023» → 2023 con precisión de año." },
  "reviews:B10": { name: "Fecha futura", description: "Posterior a la creación del dataset: null." },
  "reviews:B11": { name: "Reseña huérfana descartada", description: "Apunta a una película que no existe (soft delete)." },
  "reviews:B13": { name: "Voto duplicado descartado", description: "Mismo usuario y película: gana el voto válido más reciente." },
  "reviews:B14": { name: "Rating en texto", description: "'4' → 4." },
  "reviews:B15": { name: "Rating inferido por el LLM", description: "Gemini lo infiere del comentario, con justificación." },
  "reviews:B16": { name: "Rating copiado de reseñas iguales", description: "Otras reseñas con el mismo texto tienen todas el mismo rating." },
  "reviews:G2": { name: "Reseña reasignada", description: "Apuntaba a una copia duplicada: pasa a la película ganadora." },
};

export function ruleText(collection: AuditCollection, rule: string): RuleText {
  return RULES[`${collection}:${rule}`] ?? { name: rule, description: "" };
}

export const DELETED_REASONS: Record<string, string> = {
  duplicateMovie: "película duplicada",
  orphan: "huérfana",
  anonymous: "anónima",
  duplicateVote: "voto duplicado",
};

export const COLLECTION_NAMES: Record<AuditCollection, string> = { movies: "Películas", reviews: "Reseñas" };

/** Las métricas que nombra la consigna, en su orden. Suman cambios de esas reglas. */
export const HIGHLIGHTS: { label: string; collection: AuditCollection; rules: string[] }[] = [
  { label: "Películas deduplicadas", collection: "movies", rules: ["G2"] },
  { label: "Años normalizados", collection: "movies", rules: ["P1"] },
  { label: "Géneros corregidos", collection: "movies", rules: ["P3"] },
  { label: "Ratings de IMDb ajustados", collection: "movies", rules: ["P5", "A12", "A15"] },
  { label: "Comentarios basura ocultados", collection: "reviews", rules: ["B7"] },
  { label: "Reseñas huérfanas descartadas", collection: "reviews", rules: ["B11"] },
  { label: "Notas imputadas por el LLM", collection: "reviews", rules: ["B15"] },
  { label: "Votos duplicados descartados", collection: "reviews", rules: ["B13"] },
];
