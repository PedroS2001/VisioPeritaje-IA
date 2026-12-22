/**
 * Contratos de dominio TypeScript espejados de Pydantic v2 (`backend/app/schemas/` y `models/enums.py`).
 * Todos los importes y porcentajes Decimal del backend se reciben serializados como string.
 */

export type DecimalValue = string;

export type UserRole = "TALLER" | "PERITO_AUDITOR" | "GERENTE_ANTIFRAUDE";

export type PolizaEstado = "VIGENTE" | "SUSPENDIDA" | "ANULADA" | "VENCIDA";

export type FranquiciaTipo = "FIJA" | "PORCENTUAL_SUMA" | "PORCENTUAL_DANO";

export type SiniestroEstado =
  | "BORRADOR"
  | "EVIDENCIA_CARGADA"
  | "EN_ANALISIS_IA"
  | "PENDIENTE_AUDITORIA_HUMANA"
  | "BLOQUEADO_ANTIFRAUDE"
  | "DESTRUCCION_TOTAL"
  | "DERIVADO_PERITAJE_MANUAL"
  | "LIQUIDADO_OFICIAL"
  | "RECHAZADO";

export type AnguloFoto =
  | "FRONTAL"
  | "TRASERA"
  | "LATERAL_IZQ"
  | "LATERAL_DER"
  | "DETALLE_DANO"
  | "TABLERO_KM"
  | "OTRO";

export type PieceCode =
  | "PIEZA_PARAGOLPES_DEL"
  | "PIEZA_PARAGOLPES_TRAS"
  | "PIEZA_CAPOT"
  | "PIEZA_GUARDABARROS_DEL_IZQ"
  | "PIEZA_GUARDABARROS_DEL_DER"
  | "PIEZA_PUERTA_DEL_IZQ"
  | "PIEZA_PUERTA_DEL_DER"
  | "PIEZA_PUERTA_TRAS_IZQ"
  | "PIEZA_PUERTA_TRAS_DER"
  | "PIEZA_PANEL_TRAS_IZQ"
  | "PIEZA_OPTICA_DEL_IZQ"
  | "PIEZA_OPTICA_DEL_DER";

export type PhysicalSeverity =
  | "RAYON_SUPERFICIAL"
  | "ABOLLADURA_LEVE_SIN_PLIEGUE"
  | "ABOLLADURA_MEDIA_SIN_PLIEGUE_ESTRUCTURAL"
  | "PLIEGUE_ESTRUCTURAL_O_ROTURA";

export type TechnicalAction =
  | "PULIR_Y_ABRILLANTAR"
  | "REPARAR_Y_PINTAR"
  | "REEMPLAZAR"
  | "SIN_DANO_NO_INTERVENIR";

export type VlmModelTier =
  | "TIER_1_FLASH_V25"
  | "TIER_2_PRO_V25"
  | "LOCAL_OLLAMA"
  | "MOCK";

export type ItemAuditStatus =
  | "APROBADO_BAREMO"
  | "OBJECION_AUTOMATICA_BAREMO"
  | "AJUSTADO_PANOS"
  | "RECHAZADO_PIEZA_INTACTA"
  | "EXCLUIDO_PREEXISTENCIA";

export type LiquidacionEstado =
  | "BORRADOR"
  | "PENDIENTE_SIGN_OFF"
  | "BLOQUEADA_ANTIFRAUDE"
  | "DESTRUCCION_TOTAL"
  | "APROBADA_OFICIAL"
  | "RECHAZADA";

export type SlaSemaphoreStatus = "VERDE" | "AMARILLO" | "ROJO" | "VENCIDO";

export type SignOffDecision =
  | "APROBAR"
  | "RECHAZAR"
  | "CONFIRMAR_DESTRUCCION_TOTAL";

export type AppView =
  | "claims-inbox"
  | "vehicles-registry"
  | "mobile-capture"
  | "adjuster-console"
  | "finops-dashboard"
  | "admin-catalog"
  | "system-health";

export interface HealthCheckResponse {
  status: "ok" | "degraded";
  service: string;
  environment: string;
  version: string;
  postgres: boolean;
  postgres_pgvector: boolean;
  pgvector_extension_installed: boolean;
  pgvector_extension_available: boolean;
  redis: boolean;
  llm_backend: string;
  timestamp_utc: string;
}

export interface ApiErrorDetail {
  code: string;
  message: string;
  request_id?: string;
  details?: unknown;
}

export interface ApiErrorEnvelope {
  error: ApiErrorDetail;
}

export interface HealthProbeResult {
  data: HealthCheckResponse;
  httpStatus: number;
  requestId: string | null;
  latencyMs: number;
}

export interface LoginRequest {
  email: string;
  password: string;
}

export interface AuthenticatedUserResponse {
  id: string;
  tenant_id: string;
  tenant_slug: string;
  tenant_nombre: string;
  email: string;
  nombre_completo: string;
  rol: UserRole;
  taller_codigo: string | NoneOrString;
  activo: boolean;
}

type NoneOrString = string | null;

export interface TokenResponse {
  access_token: string;
  token_type: "bearer";
  expires_in: number;
  user: AuthenticatedUserResponse;
}

export interface BudgetItemCreateRequest {
  codigo_pieza: PieceCode;
  descripcion_taller: string;
  accion_cotizada: TechnicalAction;
  horas_chapa_cotizadas: string;
  panos_pintura_cotizados: string;
  costo_repuesto_cotizado: string;
  costo_mano_obra_cotizado: string;
  subtotal_item_cotizado: string;
}

export interface ClaimBudgetCreateRequest {
  taller_nombre: string;
  taller_cuit?: string | null;
  numero_presupuesto: string;
  moneda?: string;
  observaciones_taller?: string | null;
  items: BudgetItemCreateRequest[];
}

export interface ClaimCreateRequest {
  vehiculo_id?: string | null;
  patente?: string | null;
  numero_siniestro?: string | null;
  fecha_ocurrencia: string;
  fecha_denuncia?: string | null;
  relato_denuncia: string;
  ubicacion_lat?: string | null;
  ubicacion_lon?: string | null;
  reserva_economica_acid?: string;
  presupuesto_taller?: ClaimBudgetCreateRequest | null;
}

export interface ClaimSummaryResponse {
  id: string;
  numero_siniestro: string;
  estado: SiniestroEstado;
  fecha_ocurrencia: string;
  fecha_denuncia: string;
  sla_vencimiento_art56: string;
  sla_dias_restantes: number;
  patente: string;
  vehiculo_descripcion: string;
  numero_poliza: string;
  suma_asegurada: DecimalValue;
  valor_franquicia: DecimalValue;
  reserva_economica_acid: DecimalValue;
  total_presupuestado: DecimalValue | null;
  total_baremo_cesvi: DecimalValue | null;
  monto_a_indemnizar_neto: DecimalValue | null;
  flag_sospecha_fraude: boolean;
  flag_destruccion_total: boolean;
  flag_alerta_exif: boolean;
  twin_claim_id: string | null;
  creado_por_nombre: string | null;
  creado_por_rol: UserRole | null;
  taller_codigo: string | null;
  taller_origen_nombre: string | null;
}

export interface WorkshopOptionResponse {
  id: string;
  nombre_completo: string;
  taller_codigo: string | null;
}

export interface WorkshopListResponse {
  items: WorkshopOptionResponse[];
  total: number;
}

export interface ClaimListResponse {
  items: ClaimSummaryResponse[];
  total: number;
}

export interface ClaimPolicyResponse {
  id: string;
  numero_poliza: string;
  asegurado_nombre: string;
  estado: PolizaEstado;
  cobertura_tipo: string;
  suma_asegurada: DecimalValue;
  tipo_franquicia: FranquiciaTipo;
  valor_franquicia: DecimalValue;
  vigencia_desde: string;
  vigencia_hasta: string;
}

export interface ClaimVehicleResponse {
  id: string;
  vin: string;
  patente: string;
  marca: string;
  modelo: string;
  version: string | null;
  anio: number;
  color: string | null;
}

export type VehicleOemSegment = "HATCHBACK" | "SEDAN" | "PICKUP_SUV";

export interface VehiclePolicyCreateInput {
  numero_poliza: string;
  asegurado_nombre: string;
  cobertura_tipo?: string;
  suma_asegurada: DecimalValue;
  tipo_franquicia?: FranquiciaTipo;
  valor_franquicia?: DecimalValue;
  vigencia_desde?: string | null;
  vigencia_hasta?: string | null;
}

export interface VehicleCreateRequest {
  patente: string;
  vin: string;
  marca: string;
  modelo: string;
  version?: string | null;
  anio: number;
  color?: string | null;
  segmento_oem?: VehicleOemSegment;
  poliza: VehiclePolicyCreateInput;
}

export interface VehicleSummaryResponse {
  id: string;
  vin: string;
  patente: string;
  marca: string;
  modelo: string;
  version: string | null;
  anio: number;
  color: string | null;
  vehiculo_descripcion: string;
  poliza: ClaimPolicyResponse;
  siniestros_count: number;
  oem_parts_count: number;
  oem_catalog_ready: boolean;
  onboarding_photos_count: number;
  fotos_inspeccion_previa: OnboardingPhotoResponse[];
  created_at: string;
}

export interface VehicleListResponse {
  items: VehicleSummaryResponse[];
  total: number;
}

export interface OnboardingPhotoResponse {
  id: string;
  vehiculo_id: string;
  angulo: AnguloFoto;
  image_url: string;
  storage_key_webp: string;
  sha256_hash: string;
  observaciones_alta: string | null;
  danos_preexistentes_json: Array<Record<string, unknown>>;
  tomada_en: string;
}

export interface OnboardingPhotoListResponse {
  vehiculo_id: string;
  items: OnboardingPhotoResponse[];
  total: number;
}

export interface OnboardingPhotoUploadResponse {
  vehiculo_id: string;
  uploaded_count: number;
  fotos: OnboardingPhotoResponse[];
}

export interface ClaimPhotoResponse {
  id: string;
  angulo: AnguloFoto;
  image_url: string;
  mime_type: string;
  tamano_bytes_raw: number;
  tamano_bytes_webp: number;
  sha256_raw: string;
  server_timestamp_utc: string;
  varianza_laplaciano: DecimalValue;
  brillo_medio: DecimalValue;
  ela_score: DecimalValue | null;
  validacion_forense_ok: boolean;
  alerta_exif: boolean;
  alerta_ela: boolean;
  exif_fecha_captura: string | null;
  exif_lat: DecimalValue | null;
  exif_lon: DecimalValue | null;
  exif_metadata_json: Record<string, unknown>;
  pii_rostros_difuminados: number;
  has_embedding: boolean;
}

export interface ClaimBudgetItemResponse {
  id: string;
  codigo_pieza: PieceCode;
  descripcion_taller: string;
  accion_cotizada: TechnicalAction;
  horas_chapa_cotizadas: DecimalValue;
  panos_pintura_cotizados: DecimalValue;
  costo_repuesto_cotizado: DecimalValue;
  costo_mano_obra_cotizado: DecimalValue;
  subtotal_item_cotizado: DecimalValue;
}

export interface ClaimBudgetResponse {
  id: string;
  taller_nombre: string;
  taller_cuit: string | null;
  numero_presupuesto: string;
  moneda: string;
  total_presupuestado: DecimalValue;
  observaciones_taller: string | null;
  created_at: string;
  items: ClaimBudgetItemResponse[];
}

export interface ClaimAiDetectionResponse {
  id: string;
  foto_siniestro_id: string | null;
  codigo_pieza: PieceCode;
  display_name: string;
  severidad_fisica: PhysicalSeverity;
  accion_tecnica_prescrita: TechnicalAction;
  requiere_reemplazo: boolean;
  bounding_box_normalized: number[];
  presente_en_inspeccion_previa: boolean;
  confianza_perceptual: DecimalValue | null;
  notas_fisicas: string | null;
}

export interface ClaimAiAssessmentSummaryResponse {
  id: string;
  vlm_backend: string;
  vlm_model_tier: VlmModelTier;
  vlm_model_name: string;
  latency_ms: number;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  telemetry_estimated_cost_usd: DecimalValue;
  max_cosine_similarity: DecimalValue;
  duplicate_detected: boolean;
  twin_claim_id: string | null;
  created_at: string;
  detecciones: ClaimAiDetectionResponse[];
}

export interface ClaimSettlementSummaryResponse {
  id: string;
  dictamen_ia_id: string | null;
  presupuesto_taller_id: string | null;
  estado: LiquidacionEstado;
  total_presupuesto_taller: DecimalValue;
  total_baremo_cesvi: DecimalValue;
  ahorro_sobreprecio_detectado: DecimalValue;
  monto_franquicia_aplicada: DecimalValue;
  monto_a_indemnizar_neto: DecimalValue;
  suma_asegurada_referencia: DecimalValue;
  ratio_destruccion_total_pct: DecimalValue;
  es_destruccion_total: boolean;
  bloqueada_por_fraude: boolean;
  desglose_auditoria_json: Array<Record<string, unknown>>;
  aprobado_por_user_id: string | null;
  aprobado_en: string | null;
}

export interface ClaimDetailResponse {
  id: string;
  numero_siniestro: string;
  estado: SiniestroEstado;
  creado_por_user_id: string | null;
  creado_por_nombre: string | null;
  creado_por_rol: UserRole | null;
  taller_codigo: string | null;
  taller_origen_nombre: string | null;
  fecha_ocurrencia: string;
  fecha_denuncia: string;
  sla_vencimiento_art56: string;
  sla_dias_restantes: number;
  relato_denuncia: string;
  ubicacion_lat: DecimalValue | null;
  ubicacion_lon: DecimalValue | null;
  reserva_economica_acid: DecimalValue;
  flag_sospecha_fraude: boolean;
  fraude_desestimado: boolean;
  flag_destruccion_total: boolean;
  flag_alerta_exif: boolean;
  flag_requiere_fosa_mecanica: boolean;
  twin_claim_id: string | null;
  vehiculo: ClaimVehicleResponse;
  poliza: ClaimPolicyResponse;
  fotos_inspeccion_previa: OnboardingPhotoResponse[];
  fotos: ClaimPhotoResponse[];
  presupuestos: ClaimBudgetResponse[];
  dictamenes_ia: ClaimAiAssessmentSummaryResponse[];
  liquidacion_oficial: ClaimSettlementSummaryResponse | null;
}

export interface EvidenceUploadPackResponse {
  job_id: string;
  claim_id: string;
  estado_siniestro: SiniestroEstado;
  queue_status: "QUEUED" | "DEGRADED_INLINE";
  uploaded_count: number;
  alerta_exif_detectada: boolean;
  alerta_ela_detectada: boolean;
  fotos: ClaimPhotoResponse[];
}

export interface ParsedBudgetDraftItem {
  codigo_pieza: PieceCode;
  descripcion_taller: string;
  accion_cotizada: TechnicalAction;
  horas_chapa_cotizadas: DecimalValue;
  panos_pintura_cotizados: DecimalValue;
  costo_repuesto_cotizado: DecimalValue;
  costo_mano_obra_cotizado: DecimalValue;
  subtotal_item_cotizado: DecimalValue;
}

export interface ParsedBudgetDraftResponse {
  taller_nombre: string;
  taller_cuit: string | null;
  numero_presupuesto: string;
  moneda: string;
  observaciones_taller: string | null;
  items: ParsedBudgetDraftItem[];
  total_presupuestado: DecimalValue;
  source_filename: string;
  source_mime_type: string;
  llm_backend: string;
  model_name: string;
  latency_ms: number;
  prompt_injection_detected: boolean;
  detected_injection_patterns: string[];
  pii_masked: boolean;
  requires_human_confirmation: boolean;
  warnings: string[];
}

export interface DetectedDamageItem {
  piece_id: PieceCode;
  display_name: string;
  physical_severity: PhysicalSeverity;
  technical_action_prescribed: TechnicalAction;
  requires_piece_replacement: boolean;
  bounding_box_normalized: number[];
  preexistence_check: {
    present_in_onboarding_photos: boolean;
  };
  confidence: DecimalValue | null;
  foto_siniestro_id: string | null;
  physical_notes: string | null;
}

export interface TokensUsage {
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
}

export interface AiExecutionTelemetry {
  vlm_backend: string;
  vlm_model_tier: VlmModelTier;
  vlm_model_name: string;
  latency_ms: number;
  tokens_usage: TokensUsage;
  estimated_cost_usd: DecimalValue;
  fallback_triggered: boolean;
  circuit_breaker_state: "CLOSED" | "OPEN" | "HALF_OPEN";
  degraded_reason: string | null;
}

export interface FraudAndDuplicateScreening {
  max_cosine_similarity: DecimalValue;
  duplicate_detected: boolean;
  twin_claim_id: string | null;
  matched_photo_id: string | null;
}

export interface VisionDamageAssessmentResponse {
  claim_id: string;
  dictamen_id: string | null;
  claim_status: SiniestroEstado | null;
  ai_execution_telemetry: AiExecutionTelemetry;
  fraud_and_duplicate_screening: FraudAndDuplicateScreening;
  detected_damages: DetectedDamageItem[];
  requires_mechanical_pit_inspection: boolean;
}

export interface AnalyzeDamageRequest {
  force_tier?: "TIER_1" | "TIER_2" | null;
  include_budget_context?: boolean;
  prefer_failover?: boolean;
}

export interface SlaArt56StatusResponse {
  fecha_denuncia: string;
  sla_vencimiento_art56: string;
  dias_restantes: number;
  plazo_legal_dias: number;
  semaforo: SlaSemaphoreStatus;
  vencido: boolean;
}

export interface SettlementAuditLineItem {
  codigo_pieza: PieceCode;
  display_name: string;
  status: ItemAuditStatus;
  accion_cotizada: TechnicalAction | null;
  accion_oficial: TechnicalAction | null;
  severidad_fisica: PhysicalSeverity | null;
  horas_chapa_cotizadas: DecimalValue;
  horas_chapa_baremo: DecimalValue;
  panos_pintura_cotizados: DecimalValue;
  panos_pintura_baremo: DecimalValue;
  costo_repuesto_cotizado: DecimalValue;
  costo_repuesto_oem_ars: DecimalValue;
  numero_parte_oem: string | null;
  costo_mano_obra_baremo_ars: DecimalValue;
  cotizado_ars: DecimalValue;
  homologado_ars: DecimalValue;
  desvio_ars: DecimalValue;
  presente_en_inspeccion_previa: boolean;
  ajuste_manual_aplicado: boolean;
  nota: string;
}

export interface SettlementCalculateRequest {
  dictamen_ia_id?: string | null;
  presupuesto_taller_id?: string | null;
}

export interface SettlementItemAdjustmentInput {
  codigo_pieza: PieceCode;
  horas_chapa_baremo?: string | null;
  panos_pintura_baremo?: string | null;
  costo_repuesto_oem_ars?: string | null;
  excluir_item?: boolean;
  nota_ajuste?: string | null;
}

export interface SettlementAdjustRequest {
  motivo: string;
  ajustes: SettlementItemAdjustmentInput[];
}

export interface SettlementSignOffRequest {
  decision: SignOffDecision;
  motivo?: string | null;
  codigo_taller_asignado?: string | null;
}

export interface FraudClearRequest {
  motivo: string;
}

export interface FraudRejectRequest {
  motivo: string;
}

export interface ClaimAuditLogItemResponse {
  id: string;
  siniestro_id: string | null;
  entidad: string;
  entidad_id: string;
  accion: string;
  motivo: string | null;
  user_id: string | null;
  user_email: string | null;
  user_nombre: string | null;
  user_rol: UserRole | null;
  valores_anteriores_json: Record<string, unknown> | null;
  valores_nuevos_json: Record<string, unknown> | null;
  request_id: string | null;
  ip_origen: string | null;
  created_at: string;
}

export interface ClaimAuditLogListResponse {
  siniestro_id: string;
  items: ClaimAuditLogItemResponse[];
  total: number;
}

export interface SettlementResponse {
  id: string;
  siniestro_id: string;
  numero_siniestro: string;
  estado_siniestro: SiniestroEstado;
  estado_liquidacion: LiquidacionEstado;
  dictamen_ia_id: string | null;
  presupuesto_taller_id: string | null;
  total_presupuesto_taller: DecimalValue;
  total_baremo_cesvi: DecimalValue;
  ahorro_sobreprecio_detectado: DecimalValue;
  tipo_franquicia: FranquiciaTipo;
  valor_franquicia_poliza: DecimalValue;
  monto_franquicia_aplicada: DecimalValue;
  monto_a_indemnizar_neto: DecimalValue;
  suma_asegurada_referencia: DecimalValue;
  ratio_destruccion_total_pct: DecimalValue;
  es_destruccion_total: boolean;
  bloqueada_por_fraude: boolean;
  twin_claim_id: string | null;
  sla_art56: SlaArt56StatusResponse;
  desglose_auditoria: SettlementAuditLineItem[];
  aprobado_por_user_id: string | null;
  aprobado_en: string | null;
  erp_payload_json: Record<string, unknown> | null;
  audit_log_id: string | null;
}

export interface TierUsageBreakdown {
  vlm_model_tier: VlmModelTier;
  analyses_count: number;
  total_tokens: number;
  estimated_cost_usd: DecimalValue;
  avg_latency_ms: DecimalValue;
}

export interface SlaUrgentClaimItem {
  claim_id: string;
  numero_siniestro: string;
  estado: SiniestroEstado;
  sla_vencimiento_art56: string;
  dias_restantes: number;
  semaforo: SlaSemaphoreStatus;
}

export interface FinOpsAnalyticsResponse {
  generated_at_utc: string;
  active_llm_backend: string;
  total_claims: number;
  claims_by_status: Record<string, number>;
  ai_analyses_count: number;
  total_prompt_tokens: number;
  total_completion_tokens: number;
  total_tokens: number;
  total_ai_cost_usd: DecimalValue;
  avg_ai_cost_per_analysis_usd: DecimalValue;
  daily_ai_cost_usd: DecimalValue;
  daily_budget_usd: DecimalValue;
  max_cost_per_claim_usd: DecimalValue;
  avg_latency_ms: DecimalValue;
  tier_breakdown: TierUsageBreakdown[];
  circuit_breaker_state: "CLOSED" | "OPEN";
  dlq_vlm_failed_count: number;
  total_presupuesto_taller_ars: DecimalValue;
  total_baremo_cesvi_ars: DecimalValue;
  total_ahorro_sobreprecio_ars: DecimalValue;
  total_indemnizacion_neta_ars: DecimalValue;
  porcentaje_ahorro_promedio: DecimalValue;
  fraud_alerts_count: number;
  exif_alerts_count: number;
  total_loss_claims_count: number;
  max_cosine_similarity_observed: DecimalValue;
  sla_art56_summary: Record<SlaSemaphoreStatus, number>;
  sla_urgent_claims: SlaUrgentClaimItem[];
}

export interface DlqIncidentItemResponse {
  dlq_id: string;
  claim_id: string;
  numero_siniestro: string;
  claim_estado: SiniestroEstado | null;
  backend: string;
  tier: string;
  reason: string;
  error_code: string;
  circuit_breaker_state: "CLOSED" | "OPEN" | "HALF_OPEN";
  request_id: string | null;
  sla_vencimiento_art56: string | null;
  failed_at_utc: string;
}

export interface DlqListResponse {
  generated_at_utc: string;
  active_llm_backend: string;
  circuit_breaker_state: "CLOSED" | "OPEN";
  total: number;
  items: DlqIncidentItemResponse[];
}

export interface DlqRetryResponse {
  claim_id: string;
  numero_siniestro: string;
  retried_at_utc: string;
  removed_dlq_entries: number;
  fallback_triggered: boolean;
  degraded_reason: string | null;
  claim_status: SiniestroEstado;
  vlm_backend: string;
  vlm_model_tier: string;
  audit_log_id: string;
}

export interface BaremoRuleResponse {
  id: string;
  codigo_pieza: PieceCode;
  severidad_dano: PhysicalSeverity;
  accion_oficial: TechnicalAction;
  horas_chapa_baremo: DecimalValue;
  panos_pintura_baremo: DecimalValue;
  tarifa_hora_chapa_ars: DecimalValue;
  tarifa_pano_pintura_ars: DecimalValue;
  version_baremo: string;
  vigente: boolean;
  created_at: string;
  updated_at: string;
}

export interface BaremoRuleListResponse {
  items: BaremoRuleResponse[];
  total: number;
  versions: string[];
  active_version: string | null;
}

export interface BaremoRuleCreateRequest {
  codigo_pieza: PieceCode;
  severidad_dano: PhysicalSeverity;
  accion_oficial: TechnicalAction;
  horas_chapa_baremo: string;
  panos_pintura_baremo: string;
  tarifa_hora_chapa_ars: string;
  tarifa_pano_pintura_ars: string;
  version_baremo: string;
  vigente?: boolean;
  motivo?: string;
}

export interface BaremoRuleUpdateRequest {
  accion_oficial?: TechnicalAction;
  horas_chapa_baremo?: string;
  panos_pintura_baremo?: string;
  tarifa_hora_chapa_ars?: string;
  tarifa_pano_pintura_ars?: string;
  vigente?: boolean;
  motivo?: string;
}

export interface BaremoBulkTariffUpdateRequest {
  tarifa_hora_chapa_ars?: string;
  tarifa_pano_pintura_ars?: string;
  version_baremo?: string;
  motivo: string;
}

export interface BaremoBulkTariffUpdateResponse {
  updated_count: number;
  version_baremo: string | null;
  tarifa_hora_chapa_ars: DecimalValue | null;
  tarifa_pano_pintura_ars: DecimalValue | null;
  updated_at: string;
}

export interface BaremoExcelImportErrorRow {
  row: number;
  column: string;
  message: string;
}

export interface BaremoExcelImportResponse {
  version_baremo: string;
  filename: string;
  total_rows_processed: number;
  inserted_count: number;
  updated_count: number;
  deactivated_previous_count: number;
  replace_active_version: boolean;
  imported_at: string;
}

export interface OemPartResponse {
  id: string;
  vin_prefijo_wmi_vds: string;
  marca: string;
  modelo: string;
  anio: number;
  codigo_pieza: PieceCode;
  numero_parte_oem: string;
  descripcion_oem: string;
  precio_lista_oem_ars: DecimalValue;
  disponibilidad_stock: boolean;
  created_at: string;
  updated_at: string;
}

export interface OemPartListResponse {
  items: OemPartResponse[];
  total: number;
}

export interface OemPartCreateRequest {
  vin_prefijo_wmi_vds: string;
  marca: string;
  modelo: string;
  anio: number;
  codigo_pieza: PieceCode;
  numero_parte_oem: string;
  descripcion_oem: string;
  precio_lista_oem_ars: string;
  disponibilidad_stock?: boolean;
  motivo?: string;
}

export interface OemPartUpdateRequest {
  marca?: string;
  modelo?: string;
  anio?: number;
  numero_parte_oem?: string;
  descripcion_oem?: string;
  precio_lista_oem_ars?: string;
  disponibilidad_stock?: boolean;
  motivo?: string;
}

export interface AdminUserResponse {
  id: string;
  email: string;
  nombre_completo: string;
  rol: UserRole;
  taller_codigo: string | null;
  activo: boolean;
  created_at: string;
  updated_at: string;
}

export interface AdminUserListResponse {
  items: AdminUserResponse[];
  total: number;
}

export interface AdminUserCreateRequest {
  email: string;
  password: string;
  nombre_completo: string;
  rol: UserRole;
  taller_codigo?: string | null;
  activo?: boolean;
}

export interface AdminUserUpdateRequest {
  nombre_completo?: string;
  rol?: UserRole;
  taller_codigo?: string | null;
  activo?: boolean;
  password?: string;
  motivo?: string;
}

export const ROLE_LABELS: Record<UserRole, string> = {
  TALLER: "Taller Homologado",
  PERITO_AUDITOR: "Perito Auditor Senior",
  GERENTE_ANTIFRAUDE: "Gerencia Antifraude",
};

export const CLAIM_STATUS_LABELS: Record<SiniestroEstado, string> = {
  BORRADOR: "Borrador",
  EVIDENCIA_CARGADA: "Evidencia Cargada",
  EN_ANALISIS_IA: "En Análisis IA",
  PENDIENTE_AUDITORIA_HUMANA: "Pendiente Auditoría",
  BLOQUEADO_ANTIFRAUDE: "Bloqueado Antifraude",
  DESTRUCCION_TOTAL: "Destrucción Total (≥80%)",
  DERIVADO_PERITAJE_MANUAL: "Derivado Peritaje Manual",
  LIQUIDADO_OFICIAL: "Liquidado Oficial",
  RECHAZADO: "Rechazado",
};

export const PIECE_LABELS: Record<PieceCode, string> = {
  PIEZA_PARAGOLPES_DEL: "Paragolpes Delantero",
  PIEZA_PARAGOLPES_TRAS: "Paragolpes Trasero",
  PIEZA_CAPOT: "Capot Delantero",
  PIEZA_GUARDABARROS_DEL_IZQ: "Guardabarros Delantero Izquierdo",
  PIEZA_GUARDABARROS_DEL_DER: "Guardabarros Delantero Derecho",
  PIEZA_PUERTA_DEL_IZQ: "Puerta Delantera Izquierda",
  PIEZA_PUERTA_DEL_DER: "Puerta Delantera Derecha",
  PIEZA_PUERTA_TRAS_IZQ: "Puerta Trasera Izquierda",
  PIEZA_PUERTA_TRAS_DER: "Puerta Trasera Derecha",
  PIEZA_PANEL_TRAS_IZQ: "Panel Lateral Trasero Izquierdo",
  PIEZA_OPTICA_DEL_IZQ: "Óptica Delantera Izquierda",
  PIEZA_OPTICA_DEL_DER: "Óptica Delantera Derecha",
};

export const SEVERITY_LABELS: Record<PhysicalSeverity, string> = {
  RAYON_SUPERFICIAL: "Rayón superficial",
  ABOLLADURA_LEVE_SIN_PLIEGUE: "Abolladura leve sin pliegue",
  ABOLLADURA_MEDIA_SIN_PLIEGUE_ESTRUCTURAL:
    "Abolladura media sin pliegue estructural",
  PLIEGUE_ESTRUCTURAL_O_ROTURA: "Pliegue estructural o rotura",
};

export const ACTION_LABELS: Record<TechnicalAction, string> = {
  PULIR_Y_ABRILLANTAR: "Pulir y abrillantar",
  REPARAR_Y_PINTAR: "Reparar y pintar",
  REEMPLAZAR: "Reemplazar pieza",
  SIN_DANO_NO_INTERVENIR: "Sin daño — no intervenir",
};

export const AUDIT_STATUS_LABELS: Record<ItemAuditStatus, string> = {
  APROBADO_BAREMO: "APROBADO POR BAREMO",
  OBJECION_AUTOMATICA_BAREMO: "OBJECIÓN AUTOMÁTICA POR BAREMO",
  AJUSTADO_PANOS: "AJUSTADO A PAÑO OFICIAL",
  RECHAZADO_PIEZA_INTACTA: "RECHAZADO: PIEZA INTACTA",
  EXCLUIDO_PREEXISTENCIA: "EXCLUIDO: PREEXISTENCIA",
};

export const ANGLE_LABELS: Record<AnguloFoto, string> = {
  FRONTAL: "Frontal y Ópticas",
  TRASERA: "Trasera",
  LATERAL_IZQ: "Lateral Delantero Izquierdo",
  LATERAL_DER: "Lateral Derecho",
  DETALLE_DANO: "Detalle del Daño (50 cm)",
  TABLERO_KM: "Tablero / Odómetro",
  OTRO: "Otro Ángulo",
};

export const LIQUIDATION_STATUS_LABELS: Record<LiquidacionEstado, string> = {
  BORRADOR: "Borrador",
  PENDIENTE_SIGN_OFF: "Pendiente Sign-Off Perito",
  BLOQUEADA_ANTIFRAUDE: "Bloqueada Antifraude (EXC-03)",
  DESTRUCCION_TOTAL: "Destrucción Total (EXC-07)",
  APROBADA_OFICIAL: "Aprobada Oficial ERP",
  RECHAZADA: "Rechazada",
};

export const SLA_SEMAPHORE_LABELS: Record<SlaSemaphoreStatus, string> = {
  VERDE: "En Plazo",
  AMARILLO: "Atención (4–10d)",
  ROJO: "Urgente (≤ 3d)",
  VENCIDO: "Plazo Vencido",
};

export const VLM_BACKEND_LABELS: Record<string, string> = {
  gemini: "Gemini Cloud (3.5 Flash / Flash-Lite)",
  local_ollama: "Ollama Local (SLM/VLM)",
  mock: "Mock Determinístico (CI/Demo)",
};

export const VLM_TIER_LABELS: Record<VlmModelTier, string> = {
  TIER_1_FLASH_V25: "Tier 1 · Gemini 3.5 Flash",
  TIER_2_PRO_V25: "Tier 2 · Gemini Escalamiento (Flash-Lite)",
  LOCAL_OLLAMA: "Local · Ollama SLM",
  MOCK: "Mock · Determinístico",
};

export const OEM_SEGMENT_LABELS: Record<VehicleOemSegment, string> = {
  HATCHBACK: "Hatchback / Compacto",
  SEDAN: "Sedán / Mediano",
  PICKUP_SUV: "SUV / Pickup",
};

export const POLICY_STATUS_LABELS: Record<PolizaEstado, string> = {
  VIGENTE: "Vigente",
  SUSPENDIDA: "Suspendida",
  ANULADA: "Anulada",
  VENCIDA: "Vencida",
};

export const FRANQUICIA_TYPE_LABELS: Record<FranquiciaTipo, string> = {
  FIJA: "Fija (ARS)",
  PORCENTUAL_SUMA: "% Suma asegurada",
  PORCENTUAL_DANO: "% Daño homologado",
};

export const AUDIT_ACTION_LABELS: Record<string, string> = {
  SETTLEMENT_CALCULATE: "Cálculo determinístico CESVI",
  SETTLEMENT_MANUAL_ADJUST: "Ajuste manual de baremo",
  SETTLEMENT_SIGN_OFF: "Resolución y firma ERP",
  ANTIFRAUD_FALSE_POSITIVE_CLEARED: "Falso positivo antifraude desestimado",
  FRAUD_CONFIRMED_REJECTED: "Fraude confirmado · Siniestro rechazado",
  VEHICLE_ONBOARDING_PHOTOS_UPLOADED: "Carga de fotos de inspección previa",
  BAREMO_EXCEL_IMPORTED: "Importación Excel oficial CESVI",
  BAREMO_RULE_CREATED: "Alta de regla baremo CESVI",
  BAREMO_RULE_UPDATED: "Actualización de regla baremo CESVI",
  BAREMO_BULK_TARIFFS_UPDATED: "Ajuste masivo de tarifas CESVI",
  OEM_PART_CREATED: "Alta de repuesto OEM por VIN",
  OEM_PART_UPDATED: "Actualización de repuesto OEM por VIN",
  USER_CREATED: "Alta de usuario",
  USER_UPDATED: "Actualización de usuario",
  BUDGET_SUPPLEMENT_CREATED: "Ampliación de presupuesto de taller",
  DLQ_VLM_RETRY: "Reprocesamiento manual desde cola DLQ",
};

/**
 * Formatea una cadena decimal serializada por Pydantic en ARS sin usar aritmética float.
 */
export function formatArs(
  raw: DecimalValue | number | null | undefined,
  options: { decimals?: number } = {},
): string {
  if (raw === null || raw === undefined || raw === "") {
    return "—";
  }
  const decimals = options.decimals ?? 2;
  const text = String(raw).trim();
  const negative = text.startsWith("-");
  const unsigned = negative ? text.slice(1) : text;
  const [intRaw, fracRaw = ""] = unsigned.split(".");
  const cleanInt = (intRaw || "0").replace(/\D/g, "") || "0";
  const groupedInt = cleanInt.replace(/\B(?=(\d{3})+(?!\d))/g, ".");
  const signPrefix = negative ? "- " : "";
  if (decimals === 0) {
    return `${signPrefix}$ ${groupedInt}`;
  }
  const paddedFrac = `${fracRaw.replace(/\D/g, "")}${"0".repeat(decimals)}`.slice(
    0,
    decimals,
  );
  return `${signPrefix}$ ${groupedInt},${paddedFrac}`;
}

export function formatUsd(
  raw: DecimalValue | number | null | undefined,
  decimals = 4,
): string {
  if (raw === null || raw === undefined || raw === "") {
    return "—";
  }
  const num = Number(raw);
  if (!Number.isFinite(num)) {
    return `USD ${String(raw)}`;
  }
  return `USD ${num.toFixed(decimals)}`;
}

export function parseDecimalDisplay(
  raw: DecimalValue | number | null | undefined,
  fallback = 0,
): number {
  if (raw === null || raw === undefined || raw === "") {
    return fallback;
  }
  const parsed = Number(raw);
  return Number.isFinite(parsed) ? parsed : fallback;
}

export function formatDateAr(isoUtc: string | null | undefined): string {
  if (!isoUtc) {
    return "—";
  }
  const parsed = new Date(isoUtc);
  if (Number.isNaN(parsed.getTime())) {
    return isoUtc;
  }
  return new Intl.DateTimeFormat("es-AR", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
  }).format(parsed);
}

export function formatDateTimeAr(isoUtc: string | null | undefined): string {
  if (!isoUtc) {
    return "—";
  }
  const parsed = new Date(isoUtc);
  if (Number.isNaN(parsed.getTime())) {
    return isoUtc;
  }
  return new Intl.DateTimeFormat("es-AR", {
    dateStyle: "short",
    timeStyle: "short",
  }).format(parsed);
}

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) {
    return "—";
  }
  if (bytes < 1024) {
    return `${bytes} B`;
  }
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(1)} KB`;
  }
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function computeSlaSemaphoreFromDays(
  diasRestantes: number,
): SlaSemaphoreStatus {
  if (diasRestantes < 0) {
    return "VENCIDO";
  }
  if (diasRestantes <= 3) {
    return "ROJO";
  }
  if (diasRestantes <= 10) {
    return "AMARILLO";
  }
  return "VERDE";
}

/**
 * Guardia defensiva ante registros legacy que pudieran conservar hashes sintéticos repetitivos
 * ('aaaa...a', 'bbbb...b', etc.) sin binario en Storage. Los casos seedeados actuales usan
 * WebP reales en Storage con SHA-256 verificado.
 */
export function isSyntheticSeedPhotoHash(sha256: string | null | undefined): boolean {
  if (!sha256) {
    return true;
  }
  return /^([a-f0-9])\1{63}$/i.test(sha256.trim());
}
