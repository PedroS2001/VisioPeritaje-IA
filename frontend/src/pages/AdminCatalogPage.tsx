import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
} from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  Lock,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  SlidersHorizontal,
  Upload,
  UserCheck,
  UserX,
  Users,
  Wrench,
} from "lucide-react";

import {
  ApiClientError,
  bulkUpdateBaremoTariffs,
  createAdminUser,
  createBaremoRule,
  createOemPart,
  downloadBaremoTemplateXlsx,
  importBaremoExcel,
  listAdminUsers,
  listBaremoRules,
  listOemParts,
  updateAdminUser,
  updateBaremoRule,
  updateOemPart,
} from "../api/client";
import {
  ACTION_LABELS,
  formatArs,
  PIECE_LABELS,
  ROLE_LABELS,
  SEVERITY_LABELS,
  type AdminUserResponse,
  type AuthenticatedUserResponse,
  type BaremoExcelImportErrorRow,
  type BaremoExcelImportResponse,
  type BaremoRuleResponse,
  type OemPartResponse,
  type PhysicalSeverity,
  type PieceCode,
  type TechnicalAction,
  type UserRole,
} from "../types/domain";

interface AdminCatalogPageProps {
  currentUser: AuthenticatedUserResponse;
}

type AdminTab = "baremo" | "oem" | "users";

const PIECE_ENTRIES = Object.entries(PIECE_LABELS) as [PieceCode, string][];
const SEVERITY_ENTRIES = Object.entries(SEVERITY_LABELS) as [
  PhysicalSeverity,
  string,
][];
const ACTION_ENTRIES = Object.entries(ACTION_LABELS) as [
  TechnicalAction,
  string,
][];

function getRoleBadgeClasses(role: UserRole): string {
  switch (role) {
    case "GERENTE_ANTIFRAUDE":
      return "border-rose-500/40 bg-rose-500/15 text-rose-200";
    case "PERITO_AUDITOR":
      return "border-sky-500/40 bg-sky-500/15 text-sky-200";
    case "TALLER":
      return "border-amber-500/40 bg-amber-500/15 text-amber-200";
  }
}

export function AdminCatalogPage({ currentUser }: AdminCatalogPageProps) {
  const isAntifraudManager = currentUser.rol === "GERENTE_ANTIFRAUDE";

  const [activeTab, setActiveTab] = useState<AdminTab>("baremo");
  const tabButtonRefs = useRef<Partial<Record<AdminTab, HTMLButtonElement | null>>>(
    {},
  );

  // Baremo CESVI state
  const [baremoRules, setBaremoRules] = useState<BaremoRuleResponse[]>([]);
  const [baremoVersions, setBaremoVersions] = useState<string[]>([]);
  const [activeBaremoVersion, setActiveBaremoVersion] = useState<string | null>(
    null,
  );
  const [filterVersion, setFilterVersion] = useState<string>("");
  const [filterBaremoPiece, setFilterBaremoPiece] = useState<PieceCode | "">(
    "",
  );
  const [onlyVigente, setOnlyVigente] = useState<boolean>(true);
  const [baremoLoading, setBaremoLoading] = useState<boolean>(true);
  const [baremoError, setBaremoError] = useState<string | null>(null);

  // Excel import / template state
  const [selectedExcelFile, setSelectedExcelFile] = useState<File | null>(null);
  const [excelVersionInput, setExcelVersionInput] = useState<string>("");
  const [replaceActiveVersion, setReplaceActiveVersion] =
    useState<boolean>(true);
  const [excelImporting, setExcelImporting] = useState<boolean>(false);
  const [templateDownloading, setTemplateDownloading] =
    useState<boolean>(false);
  const [excelImportSuccess, setExcelImportSuccess] =
    useState<BaremoExcelImportResponse | null>(null);
  const [excelImportError, setExcelImportError] = useState<string | null>(null);
  const [excelErrorRows, setExcelErrorRows] = useState<
    BaremoExcelImportErrorRow[]
  >([]);
  const excelInputRef = useRef<HTMLInputElement | null>(null);

  // OEM catalog state
  const [oemParts, setOemParts] = useState<OemPartResponse[]>([]);
  const [oemSearch, setOemSearch] = useState<string>("");
  const [oemPieceFilter, setOemPieceFilter] = useState<PieceCode | "">("");
  const [oemLoading, setOemLoading] = useState<boolean>(true);
  const [oemError, setOemError] = useState<string | null>(null);

  // Users state (GERENTE_ANTIFRAUDE only)
  const [adminUsers, setAdminUsers] = useState<AdminUserResponse[]>([]);
  const [usersLoading, setUsersLoading] = useState<boolean>(false);
  const [usersError, setUsersError] = useState<string | null>(null);
  const [togglingUserId, setTogglingUserId] = useState<string | null>(null);

  // Native <dialog> refs
  const baremoRuleDialogRef = useRef<HTMLDialogElement | null>(null);
  const bulkTariffDialogRef = useRef<HTMLDialogElement | null>(null);
  const oemDialogRef = useRef<HTMLDialogElement | null>(null);
  const userDialogRef = useRef<HTMLDialogElement | null>(null);

  // Baremo create/edit modal state
  const [editingRule, setEditingRule] = useState<BaremoRuleResponse | null>(null);
  const [rulePiece, setRulePiece] = useState<PieceCode>("PIEZA_PARAGOLPES_DEL");
  const [ruleSeverity, setRuleSeverity] = useState<PhysicalSeverity>(
    "RAYON_SUPERFICIAL",
  );
  const [ruleAction, setRuleAction] =
    useState<TechnicalAction>("REPARAR_Y_PINTAR");
  const [ruleHoras, setRuleHoras] = useState<string>("2.00");
  const [rulePanos, setRulePanos] = useState<string>("1.00");
  const [ruleTarifaHora, setRuleTarifaHora] = useState<string>("40000.00");
  const [ruleTarifaPano, setRuleTarifaPano] = useState<string>("90000.00");
  const [ruleVersion, setRuleVersion] = useState<string>("CESVI-AR-2026.1");
  const [ruleVigente, setRuleVigente] = useState<boolean>(true);
  const [ruleMotivo, setRuleMotivo] = useState<string>("");
  const [ruleSubmitting, setRuleSubmitting] = useState<boolean>(false);
  const [ruleModalError, setRuleModalError] = useState<string | null>(null);

  // Bulk tariff modal state
  const [bulkHoraTariff, setBulkHoraTariff] = useState<string>("");
  const [bulkPanoTariff, setBulkPanoTariff] = useState<string>("");
  const [bulkTargetVersion, setBulkTargetVersion] = useState<string>("");
  const [bulkMotivo, setBulkMotivo] = useState<string>("");
  const [bulkSubmitting, setBulkSubmitting] = useState<boolean>(false);
  const [bulkError, setBulkError] = useState<string | null>(null);
  const [bulkSuccessMessage, setBulkSuccessMessage] = useState<string | null>(
    null,
  );

  // OEM create/edit modal state
  const [editingOemPart, setEditingOemPart] = useState<OemPartResponse | null>(
    null,
  );
  const [oemVinPrefix, setOemVinPrefix] = useState<string>("");
  const [oemMarca, setOemMarca] = useState<string>("");
  const [oemModelo, setOemModelo] = useState<string>("");
  const [oemAnio, setOemAnio] = useState<string>("2024");
  const [oemPiece, setOemPiece] = useState<PieceCode>("PIEZA_PARAGOLPES_DEL");
  const [oemPartNumber, setOemPartNumber] = useState<string>("");
  const [oemDescription, setOemDescription] = useState<string>("");
  const [oemPrice, setOemPrice] = useState<string>("");
  const [oemStock, setOemStock] = useState<boolean>(true);
  const [oemMotivo, setOemMotivo] = useState<string>("");
  const [oemSubmitting, setOemSubmitting] = useState<boolean>(false);
  const [oemModalError, setOemModalError] = useState<string | null>(null);

  // User create/edit modal state
  const [editingUser, setEditingUser] = useState<AdminUserResponse | null>(
    null,
  );
  const [userName, setUserName] = useState<string>("");
  const [userEmail, setUserEmail] = useState<string>("");
  const [userPassword, setUserPassword] = useState<string>("");
  const [userRole, setUserRole] = useState<UserRole>("PERITO_AUDITOR");
  const [userTallerCode, setUserTallerCode] = useState<string>("");
  const [userActive, setUserActive] = useState<boolean>(true);
  const [userMotivo, setUserMotivo] = useState<string>("");
  const [userSubmitting, setUserSubmitting] = useState<boolean>(false);
  const [userModalError, setUserModalError] = useState<string | null>(null);

  const visibleTabs = useMemo<Array<{ id: AdminTab; label: string }>>(() => {
    const tabs: Array<{ id: AdminTab; label: string }> = [
      { id: "baremo", label: "Baremo CESVI" },
      { id: "oem", label: "Repuestos OEM" },
    ];
    if (isAntifraudManager) {
      tabs.push({ id: "users", label: "Usuarios" });
    }
    return tabs;
  }, [isAntifraudManager]);

  const loadBaremo = useCallback(
    async (signal?: AbortSignal) => {
      setBaremoLoading(true);
      setBaremoError(null);
      try {
        const res = await listBaremoRules({
          versionBaremo: filterVersion || undefined,
          onlyVigente,
          codigoPieza: filterBaremoPiece || undefined,
          signal,
        });
        if (!signal?.aborted) {
          setBaremoRules(res.data.items);
          setBaremoVersions(res.data.versions);
          setActiveBaremoVersion(res.data.active_version);
        }
      } catch (err) {
        if (!signal?.aborted) {
          setBaremoError(
            err instanceof ApiClientError
              ? err.message
              : "No se pudieron cargar las reglas de baremo CESVI.",
          );
        }
      } finally {
        if (!signal?.aborted) {
          setBaremoLoading(false);
        }
      }
    },
    [filterVersion, onlyVigente, filterBaremoPiece],
  );

  const loadOemParts = useCallback(
    async (signal?: AbortSignal) => {
      setOemLoading(true);
      setOemError(null);
      try {
        const res = await listOemParts({
          q: oemSearch || undefined,
          codigoPieza: oemPieceFilter || undefined,
          signal,
        });
        if (!signal?.aborted) {
          setOemParts(res.data.items);
        }
      } catch (err) {
        if (!signal?.aborted) {
          setOemError(
            err instanceof ApiClientError
              ? err.message
              : "No se pudo cargar el catálogo OEM por VIN.",
          );
        }
      } finally {
        if (!signal?.aborted) {
          setOemLoading(false);
        }
      }
    },
    [oemSearch, oemPieceFilter],
  );

  const loadUsers = useCallback(
    async (signal?: AbortSignal) => {
      if (!isAntifraudManager) {
        return;
      }
      setUsersLoading(true);
      setUsersError(null);
      try {
        const res = await listAdminUsers(signal);
        if (!signal?.aborted) {
          setAdminUsers(res.data.items);
        }
      } catch (err) {
        if (!signal?.aborted) {
          setUsersError(
            err instanceof ApiClientError
              ? err.message
              : "No se pudo cargar la nómina de usuarios del tenant.",
          );
        }
      } finally {
        if (!signal?.aborted) {
          setUsersLoading(false);
        }
      }
    },
    [isAntifraudManager],
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadBaremo(controller.signal);
    return () => controller.abort();
  }, [loadBaremo]);

  useEffect(() => {
    const controller = new AbortController();
    void loadOemParts(controller.signal);
    return () => controller.abort();
  }, [loadOemParts]);

  useEffect(() => {
    if (!isAntifraudManager) {
      return;
    }
    const controller = new AbortController();
    void loadUsers(controller.signal);
    return () => controller.abort();
  }, [isAntifraudManager, loadUsers]);

  const handleTabKeyDown = (
    event: KeyboardEvent<HTMLButtonElement>,
    index: number,
  ) => {
    let nextIndex: number | null = null;
    if (event.key === "ArrowRight") {
      nextIndex = (index + 1) % visibleTabs.length;
    } else if (event.key === "ArrowLeft") {
      nextIndex = (index - 1 + visibleTabs.length) % visibleTabs.length;
    } else if (event.key === "Home") {
      nextIndex = 0;
    } else if (event.key === "End") {
      nextIndex = visibleTabs.length - 1;
    }

    if (nextIndex !== null) {
      event.preventDefault();
      const targetTab = visibleTabs[nextIndex].id;
      setActiveTab(targetTab);
      tabButtonRefs.current[targetTab]?.focus();
    }
  };

  const handleDownloadTemplate = async () => {
    setTemplateDownloading(true);
    setExcelImportError(null);
    try {
      const blob = await downloadBaremoTemplateXlsx();
      const objectUrl = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = objectUrl;
      link.download = "baremo_cesvi_oficial.xlsx";
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(objectUrl);
    } catch (err) {
      setExcelImportError(
        err instanceof ApiClientError
          ? err.message
          : "No se pudo descargar la plantilla Excel de baremo CESVI.",
      );
    } finally {
      setTemplateDownloading(false);
    }
  };

  const handleImportExcel = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!selectedExcelFile) {
      setExcelImportError(
        "Seleccione un archivo Excel (.xlsx) con el baremo oficial CESVI.",
      );
      setExcelErrorRows([]);
      return;
    }

    setExcelImporting(true);
    setExcelImportSuccess(null);
    setExcelImportError(null);
    setExcelErrorRows([]);

    try {
      const res = await importBaremoExcel(selectedExcelFile, {
        versionBaremo: excelVersionInput.trim() || undefined,
        replaceActiveVersion,
      });
      setExcelImportSuccess(res.data);
      setSelectedExcelFile(null);
      setExcelVersionInput("");
      if (excelInputRef.current) {
        excelInputRef.current.value = "";
      }
      setFilterVersion("");
      await loadBaremo();
    } catch (err) {
      if (err instanceof ApiClientError) {
        setExcelImportError(err.message);
        const details = err.details as
          | { errors?: BaremoExcelImportErrorRow[] }
          | null
          | undefined;
        if (details && Array.isArray(details.errors)) {
          setExcelErrorRows(details.errors);
        }
      } else {
        setExcelImportError(
          "Error inesperado al importar el archivo Excel CESVI.",
        );
      }
    } finally {
      setExcelImporting(false);
    }
  };

  const openBaremoRuleModal = (rule: BaremoRuleResponse | null) => {
    setEditingRule(rule);
    setRuleModalError(null);
    if (rule) {
      setRulePiece(rule.codigo_pieza);
      setRuleSeverity(rule.severidad_dano);
      setRuleAction(rule.accion_oficial);
      setRuleHoras(rule.horas_chapa_baremo);
      setRulePanos(rule.panos_pintura_baremo);
      setRuleTarifaHora(rule.tarifa_hora_chapa_ars);
      setRuleTarifaPano(rule.tarifa_pano_pintura_ars);
      setRuleVersion(rule.version_baremo);
      setRuleVigente(rule.vigente);
    } else {
      setRulePiece("PIEZA_PARAGOLPES_DEL");
      setRuleSeverity("RAYON_SUPERFICIAL");
      setRuleAction("REPARAR_Y_PINTAR");
      setRuleHoras("2.00");
      setRulePanos("1.00");
      setRuleTarifaHora(
        baremoRules[0]?.tarifa_hora_chapa_ars ?? "40000.00",
      );
      setRuleTarifaPano(
        baremoRules[0]?.tarifa_pano_pintura_ars ?? "90000.00",
      );
      setRuleVersion(activeBaremoVersion ?? "CESVI-AR-2026.1");
      setRuleVigente(true);
    }
    setRuleMotivo("");
    baremoRuleDialogRef.current?.showModal();
  };

  const handleSaveBaremoRule = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setRuleSubmitting(true);
    setRuleModalError(null);
    try {
      if (editingRule) {
        await updateBaremoRule(editingRule.id, {
          accion_oficial: ruleAction,
          horas_chapa_baremo: ruleHoras.trim(),
          panos_pintura_baremo: rulePanos.trim(),
          tarifa_hora_chapa_ars: ruleTarifaHora.trim(),
          tarifa_pano_pintura_ars: ruleTarifaPano.trim(),
          vigente: ruleVigente,
          motivo: ruleMotivo.trim() || undefined,
        });
      } else {
        await createBaremoRule({
          codigo_pieza: rulePiece,
          severidad_dano: ruleSeverity,
          accion_oficial: ruleAction,
          horas_chapa_baremo: ruleHoras.trim(),
          panos_pintura_baremo: rulePanos.trim(),
          tarifa_hora_chapa_ars: ruleTarifaHora.trim(),
          tarifa_pano_pintura_ars: ruleTarifaPano.trim(),
          version_baremo: ruleVersion.trim(),
          vigente: ruleVigente,
          motivo: ruleMotivo.trim() || undefined,
        });
      }
      baremoRuleDialogRef.current?.close();
      await loadBaremo();
    } catch (err) {
      setRuleModalError(
        err instanceof ApiClientError
          ? err.message
          : "No se pudo guardar la regla del baremo CESVI.",
      );
    } finally {
      setRuleSubmitting(false);
    }
  };

  const openBulkTariffModal = () => {
    setBulkHoraTariff(baremoRules[0]?.tarifa_hora_chapa_ars ?? "40000.00");
    setBulkPanoTariff(baremoRules[0]?.tarifa_pano_pintura_ars ?? "90000.00");
    setBulkTargetVersion(filterVersion || activeBaremoVersion || "");
    setBulkMotivo("");
    setBulkError(null);
    bulkTariffDialogRef.current?.showModal();
  };

  const handleBulkTariffSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setBulkSubmitting(true);
    setBulkError(null);
    try {
      const res = await bulkUpdateBaremoTariffs({
        tarifa_hora_chapa_ars: bulkHoraTariff.trim() || undefined,
        tarifa_pano_pintura_ars: bulkPanoTariff.trim() || undefined,
        version_baremo: bulkTargetVersion.trim() || undefined,
        motivo: bulkMotivo.trim(),
      });
      bulkTariffDialogRef.current?.close();
      setBulkSuccessMessage(
        `Tarifas actualizadas en ${res.data.updated_count} regla(s) CESVI vigentes.`,
      );
      await loadBaremo();
    } catch (err) {
      setBulkError(
        err instanceof ApiClientError
          ? err.message
          : "No se pudo ejecutar la actualización masiva de tarifas.",
      );
    } finally {
      setBulkSubmitting(false);
    }
  };

  const openOemModal = (part: OemPartResponse | null) => {
    setEditingOemPart(part);
    setOemModalError(null);
    if (part) {
      setOemVinPrefix(part.vin_prefijo_wmi_vds);
      setOemMarca(part.marca);
      setOemModelo(part.modelo);
      setOemAnio(String(part.anio));
      setOemPiece(part.codigo_pieza);
      setOemPartNumber(part.numero_parte_oem);
      setOemDescription(part.descripcion_oem);
      setOemPrice(part.precio_lista_oem_ars);
      setOemStock(part.disponibilidad_stock);
    } else {
      setOemVinPrefix("");
      setOemMarca("");
      setOemModelo("");
      setOemAnio("2024");
      setOemPiece("PIEZA_PARAGOLPES_DEL");
      setOemPartNumber("");
      setOemDescription("");
      setOemPrice("");
      setOemStock(true);
    }
    setOemMotivo("");
    oemDialogRef.current?.showModal();
  };

  const handleSaveOemPart = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setOemSubmitting(true);
    setOemModalError(null);
    const parsedYear = Number.parseInt(oemAnio.trim(), 10);
    if (!Number.isFinite(parsedYear) || parsedYear < 1950 || parsedYear > 2100) {
      setOemModalError("El año del vehículo debe estar entre 1950 y 2100.");
      setOemSubmitting(false);
      return;
    }

    try {
      if (editingOemPart) {
        await updateOemPart(editingOemPart.id, {
          marca: oemMarca.trim(),
          modelo: oemModelo.trim(),
          anio: parsedYear,
          numero_parte_oem: oemPartNumber.trim(),
          descripcion_oem: oemDescription.trim(),
          precio_lista_oem_ars: oemPrice.trim(),
          disponibilidad_stock: oemStock,
          motivo: oemMotivo.trim() || undefined,
        });
      } else {
        await createOemPart({
          vin_prefijo_wmi_vds: oemVinPrefix.trim().toUpperCase(),
          marca: oemMarca.trim(),
          modelo: oemModelo.trim(),
          anio: parsedYear,
          codigo_pieza: oemPiece,
          numero_parte_oem: oemPartNumber.trim(),
          descripcion_oem: oemDescription.trim(),
          precio_lista_oem_ars: oemPrice.trim(),
          disponibilidad_stock: oemStock,
          motivo: oemMotivo.trim() || undefined,
        });
      }
      oemDialogRef.current?.close();
      await loadOemParts();
    } catch (err) {
      setOemModalError(
        err instanceof ApiClientError
          ? err.message
          : "No se pudo guardar el repuesto OEM.",
      );
    } finally {
      setOemSubmitting(false);
    }
  };

  const openUserModal = (user: AdminUserResponse | null) => {
    setEditingUser(user);
    setUserModalError(null);
    if (user) {
      setUserName(user.nombre_completo);
      setUserEmail(user.email);
      setUserPassword("");
      setUserRole(user.rol);
      setUserTallerCode(user.taller_codigo ?? "");
      setUserActive(user.activo);
    } else {
      setUserName("");
      setUserEmail("");
      setUserPassword("");
      setUserRole("PERITO_AUDITOR");
      setUserTallerCode("");
      setUserActive(true);
    }
    setUserMotivo("");
    userDialogRef.current?.showModal();
  };

  const handleSaveUser = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setUserSubmitting(true);
    setUserModalError(null);
    try {
      if (editingUser) {
        await updateAdminUser(editingUser.id, {
          nombre_completo: userName.trim(),
          rol: userRole,
          taller_codigo:
            userRole === "TALLER" ? userTallerCode.trim().toUpperCase() : null,
          activo: userActive,
          password: userPassword.trim() ? userPassword.trim() : undefined,
          motivo: userMotivo.trim() || undefined,
        });
      } else {
        await createAdminUser({
          email: userEmail.trim().toLowerCase(),
          password: userPassword.trim(),
          nombre_completo: userName.trim(),
          rol: userRole,
          taller_codigo:
            userRole === "TALLER"
              ? userTallerCode.trim().toUpperCase()
              : undefined,
          activo: userActive,
        });
      }
      userDialogRef.current?.close();
      await loadUsers();
    } catch (err) {
      setUserModalError(
        err instanceof ApiClientError
          ? err.message
          : "No se pudo guardar el usuario.",
      );
    } finally {
      setUserSubmitting(false);
    }
  };

  const handleToggleUserActive = async (targetUser: AdminUserResponse) => {
    setTogglingUserId(targetUser.id);
    setUsersError(null);
    try {
      await updateAdminUser(targetUser.id, {
        activo: !targetUser.activo,
        motivo: !targetUser.activo
          ? "Reactivación administrativa de usuario"
          : "Baja / desactivación administrativa de usuario",
      });
      await loadUsers();
    } catch (err) {
      setUsersError(
        err instanceof ApiClientError
          ? err.message
          : "No se pudo cambiar el estado del usuario.",
      );
    } finally {
      setTogglingUserId(null);
    }
  };

  const activeUsersCount = adminUsers.filter((u) => u.activo).length;

  return (
    <div className="space-y-5">
      {/* Encabezado */}
      <header className="flex flex-col gap-3 rounded-xl border border-slate-800 bg-[#111827] p-5 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <div className="flex items-center gap-2 text-xs font-medium tracking-wider text-sky-400 uppercase">
            <SlidersHorizontal className="h-4 w-4" aria-hidden="true" />
            <span>Catálogos Oficiales y Administración</span>
          </div>
          <h1 className="mt-1 text-xl font-semibold text-white">
            Baremo CESVI, Repuestos OEM por VIN y Usuarios
          </h1>
          <p className="mt-1 text-sm text-slate-400">
            Parámetros oficiales en ARS utilizados por el motor determinístico
            de liquidación y control de acceso multi-tenant.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <span
            className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium ${getRoleBadgeClasses(currentUser.rol)}`}
          >
            {isAntifraudManager ? (
              <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
            ) : (
              <Lock className="h-3.5 w-3.5" aria-hidden="true" />
            )}
            <span>
              {ROLE_LABELS[currentUser.rol]} ·{" "}
              {isAntifraudManager ? "Edición e importación Excel" : "Solo lectura"}
            </span>
          </span>
        </div>
      </header>

      {/* KPIs */}
      <section
        aria-label="Resumen de catálogos"
        className="grid grid-cols-1 gap-3 sm:grid-cols-3"
      >
        <div className="rounded-xl border border-slate-800 bg-[#111827] p-4">
          <p className="text-xs font-medium text-slate-400 uppercase">
            Reglas Baremo CESVI (vista)
          </p>
          <p className="mt-1 text-2xl font-semibold text-white">
            {baremoRules.length}
          </p>
          <p className="mt-1 text-xs text-slate-400">
            Versión activa:{" "}
            <span className="font-mono text-sky-300">
              {activeBaremoVersion ?? "Sin definir"}
            </span>
          </p>
        </div>

        <div className="rounded-xl border border-slate-800 bg-[#111827] p-4">
          <p className="text-xs font-medium text-slate-400 uppercase">
            Repuestos OEM indexados
          </p>
          <p className="mt-1 text-2xl font-semibold text-white">
            {oemParts.length}
          </p>
          <p className="mt-1 text-xs text-slate-400">
            Cruce automático por prefijo VIN (WMI + VDS)
          </p>
        </div>

        <div className="rounded-xl border border-slate-800 bg-[#111827] p-4">
          <p className="text-xs font-medium text-slate-400 uppercase">
            Usuarios del tenant
          </p>
          <p className="mt-1 text-2xl font-semibold text-white">
            {isAntifraudManager ? `${activeUsersCount} / ${adminUsers.length}` : "Restringido"}
          </p>
          <p className="mt-1 text-xs text-slate-400">
            {isAntifraudManager
              ? "Activos sobre nómina total"
              : "Gestión exclusiva de Gerencia Antifraude"}
          </p>
        </div>
      </section>

      {!isAntifraudManager ? (
        <div
          role="status"
          className="flex items-start gap-2.5 rounded-xl border border-amber-500/30 bg-amber-500/10 p-4 text-sm text-amber-200"
        >
          <Lock className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <p>
            Modo consulta habilitado para <strong>Perito Auditor</strong>. La
            importación del Excel oficial CESVI, edición de tarifas/repuestos y
            alta de usuarios están reservadas a{" "}
            <strong>Gerencia Antifraude</strong> para preservar la separación de
            funciones.
          </p>
        </div>
      ) : null}

      {/* Pestañas accesibles (Modern Web Guidance: tabs) */}
      <div className="rounded-xl border border-slate-800 bg-[#111827]">
        <div
          role="tablist"
          aria-label="Secciones administrativas"
          className="flex flex-nowrap overflow-x-auto border-b border-slate-800 px-3"
        >
          {visibleTabs.map((tab, index) => {
            const selected = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                ref={(el) => {
                  tabButtonRefs.current[tab.id] = el;
                }}
                type="button"
                role="tab"
                id={`tab-${tab.id}`}
                aria-selected={selected}
                tabIndex={selected ? 0 : -1}
                onClick={() => setActiveTab(tab.id)}
                onKeyDown={(e) => handleTabKeyDown(e, index)}
                className={`relative shrink-0 cursor-pointer px-4 py-3.5 text-sm font-medium whitespace-nowrap transition-colors ${
                  selected
                    ? "text-sky-300"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <span>{tab.label}</span>
                {selected ? (
                  <span
                    aria-hidden="true"
                    className="absolute inset-x-2 bottom-0 border-b-[3px] border-sky-400"
                  />
                ) : null}
              </button>
            );
          })}
        </div>

        {/* TabPanel 1: Baremo CESVI */}
        <div
          role="tabpanel"
          aria-labelledby="tab-baremo"
          hidden={activeTab !== "baremo"}
        >
          <div className="space-y-5 p-5">
            {/* Tarjeta Excel Oficial CESVI */}
            <section className="rounded-xl border border-sky-500/25 bg-[#0f172a] p-4">
              <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
                <div className="space-y-1">
                  <div className="flex items-center gap-2 text-sm font-semibold text-white">
                    <FileSpreadsheet
                      className="h-4 w-4 text-emerald-400"
                      aria-hidden="true"
                    />
                    <h2>Planilla Excel Oficial de Baremo CESVI (.xlsx)</h2>
                  </div>
                  <p className="text-xs text-slate-400">
                    Descargá el libro oficial vigente con la matriz completa
                    (12 piezas × 4 severidades y hoja de códigos permitidos).
                    {isAntifraudManager
                      ? " Subí una nueva planilla .xlsx para actualizar horas, paños y tarifas ARS de forma atómica y auditada."
                      : ""}
                  </p>
                </div>

                <button
                  type="button"
                  onClick={() => void handleDownloadTemplate()}
                  disabled={templateDownloading}
                  className="inline-flex min-h-10 shrink-0 cursor-pointer items-center justify-center gap-2 rounded-lg border border-slate-700 bg-slate-800 px-3.5 py-2 text-xs font-medium text-slate-100 transition-colors hover:border-sky-500/50 hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-60"
                >
                  <Download className="h-4 w-4 text-sky-400" aria-hidden="true" />
                  <span>
                    {templateDownloading
                      ? "Generando Excel…"
                      : "Descargar plantilla Excel (.xlsx)"}
                  </span>
                </button>
              </div>

              {isAntifraudManager ? (
                <form
                  onSubmit={(e) => void handleImportExcel(e)}
                  className="mt-4 grid grid-cols-1 gap-3 border-t border-slate-800 pt-4 md:grid-cols-12 md:items-end"
                >
                  <div className="md:col-span-5">
                    <label
                      htmlFor="cesvi-excel-file"
                      className="mb-1 block text-xs font-medium text-slate-300"
                    >
                      Archivo Excel oficial CESVI (.xlsx, máx. 5 MB)
                    </label>
                    <input
                      ref={excelInputRef}
                      id="cesvi-excel-file"
                      type="file"
                      accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                      onChange={(e) => {
                        const file = e.target.files?.[0] ?? null;
                        setSelectedExcelFile(file);
                        setExcelImportError(null);
                        setExcelErrorRows([]);
                      }}
                      className="block w-full cursor-pointer rounded-lg border border-slate-700 bg-[#111827] px-3 py-2 text-xs text-slate-200 file:mr-3 file:cursor-pointer file:rounded-md file:border-0 file:bg-sky-600 file:px-2.5 file:py-1 file:text-xs file:font-semibold file:text-white hover:file:bg-sky-500"
                    />
                  </div>

                  <div className="md:col-span-3">
                    <label
                      htmlFor="cesvi-excel-version"
                      className="mb-1 block text-xs font-medium text-slate-300"
                    >
                      Versión CESVI (opcional)
                    </label>
                    <input
                      id="cesvi-excel-version"
                      type="text"
                      maxLength={32}
                      value={excelVersionInput}
                      onChange={(e) => setExcelVersionInput(e.target.value)}
                      placeholder="Ej. CESVI-AR-2026.2"
                      className="w-full rounded-lg border border-slate-700 bg-[#111827] px-3 py-2 text-xs text-white placeholder-slate-500"
                    />
                  </div>

                  <div className="md:col-span-2">
                    <label className="flex cursor-pointer items-center gap-2 py-2 text-xs text-slate-300">
                      <input
                        type="checkbox"
                        checked={replaceActiveVersion}
                        onChange={(e) =>
                          setReplaceActiveVersion(e.target.checked)
                        }
                        className="h-4 w-4 rounded border-slate-600 bg-slate-800"
                      />
                      <span>Activar y reemplazar</span>
                    </label>
                  </div>

                  <div className="md:col-span-2">
                    <button
                      type="submit"
                      disabled={excelImporting || !selectedExcelFile}
                      className="inline-flex min-h-10 w-full cursor-pointer items-center justify-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-2 text-xs font-semibold text-white transition-colors hover:bg-emerald-500 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      <Upload className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>
                        {excelImporting ? "Importando…" : "Importar Excel"}
                      </span>
                    </button>
                  </div>
                </form>
              ) : null}

              {excelImportSuccess ? (
                <div
                  role="status"
                  className="mt-3 rounded-lg border border-emerald-500/40 bg-emerald-500/10 p-3 text-xs text-emerald-200"
                >
                  <p className="font-semibold">
                    Baremo Excel importado correctamente (versión{" "}
                    <span className="font-mono">
                      {excelImportSuccess.version_baremo}
                    </span>
                    ).
                  </p>
                  <p className="mt-1 text-emerald-300/90">
                    Archivo: {excelImportSuccess.filename} · Filas procesadas:{" "}
                    {excelImportSuccess.total_rows_processed} · Nuevas:{" "}
                    {excelImportSuccess.inserted_count} · Actualizadas:{" "}
                    {excelImportSuccess.updated_count} · Reglas anteriores
                    desactivadas: {excelImportSuccess.deactivated_previous_count}
                  </p>
                </div>
              ) : null}

              {excelImportError ? (
                <div
                  role="alert"
                  className="mt-3 space-y-2 rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-200"
                >
                  <div className="flex items-center gap-2 font-semibold">
                    <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
                    <span>{excelImportError}</span>
                  </div>
                  {excelErrorRows.length > 0 ? (
                    <div className="max-h-44 overflow-y-auto rounded border border-rose-500/30 bg-[#0b1120]">
                      <table className="w-full text-left text-xs">
                        <thead className="bg-rose-950/50 text-rose-200">
                          <tr>
                            <th className="px-2.5 py-1.5">Fila</th>
                            <th className="px-2.5 py-1.5">Columna</th>
                            <th className="px-2.5 py-1.5">Detalle</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-rose-900/40">
                          {excelErrorRows.map((errRow, idx) => (
                            <tr key={`${errRow.row}-${errRow.column}-${idx}`}>
                              <td className="px-2.5 py-1.5 font-mono">
                                {errRow.row}
                              </td>
                              <td className="px-2.5 py-1.5 font-mono">
                                {errRow.column}
                              </td>
                              <td className="px-2.5 py-1.5">
                                {errRow.message}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  ) : null}
                </div>
              ) : null}
            </section>

            {/* Controles y filtros Baremo */}
            <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
              <div className="flex flex-wrap items-center gap-2.5">
                <select
                  aria-label="Filtrar por versión de baremo"
                  value={filterVersion}
                  onChange={(e) => setFilterVersion(e.target.value)}
                  className="rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 text-xs text-slate-200"
                >
                  <option value="">Todas las versiones</option>
                  {baremoVersions.map((ver) => (
                    <option key={ver} value={ver}>
                      {ver}
                    </option>
                  ))}
                </select>

                <select
                  aria-label="Filtrar por pieza"
                  value={filterBaremoPiece}
                  onChange={(e) =>
                    setFilterBaremoPiece(e.target.value as PieceCode | "")
                  }
                  className="rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 text-xs text-slate-200"
                >
                  <option value="">Todas las piezas (12)</option>
                  {PIECE_ENTRIES.map(([code, label]) => (
                    <option key={code} value={code}>
                      {label}
                    </option>
                  ))}
                </select>

                <label className="flex cursor-pointer items-center gap-2 text-xs text-slate-300">
                  <input
                    type="checkbox"
                    checked={onlyVigente}
                    onChange={(e) => setOnlyVigente(e.target.checked)}
                    className="h-4 w-4 rounded border-slate-600 bg-slate-800"
                  />
                  <span>Solo vigentes</span>
                </label>

                <button
                  type="button"
                  onClick={() => void loadBaremo()}
                  className="inline-flex min-h-9 cursor-pointer items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-700"
                >
                  <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Actualizar</span>
                </button>
              </div>

              {isAntifraudManager ? (
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={openBulkTariffModal}
                    className="inline-flex min-h-9 cursor-pointer items-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/15 px-3 py-1.5 text-xs font-medium text-amber-200 hover:bg-amber-500/25"
                  >
                    <Wrench className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Ajuste masivo de tarifas</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => openBaremoRuleModal(null)}
                    className="inline-flex min-h-9 cursor-pointer items-center gap-1.5 rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-500"
                  >
                    <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Nueva regla</span>
                  </button>
                </div>
              ) : null}
            </div>

            {bulkSuccessMessage ? (
              <div
                role="status"
                className="flex items-center justify-between rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-3.5 py-2.5 text-xs text-emerald-200"
              >
                <span>{bulkSuccessMessage}</span>
                <button
                  type="button"
                  onClick={() => setBulkSuccessMessage(null)}
                  className="cursor-pointer text-emerald-300 underline"
                >
                  Ocultar
                </button>
              </div>
            ) : null}

            {baremoError ? (
              <div
                role="alert"
                className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-sm text-rose-200"
              >
                {baremoError}
              </div>
            ) : null}

            {/* Tabla Baremo CESVI */}
            <div className="table-wrapper rounded-xl border border-slate-800 bg-[#0b1120]">
              <table className="w-full min-w-[820px] text-left text-xs">
                <thead className="bg-slate-900/95 text-[11px] font-semibold tracking-wider text-slate-400 uppercase">
                  <tr>
                    <th className="px-3 py-3">Pieza</th>
                    <th className="px-3 py-3">Severidad</th>
                    <th className="px-3 py-3">Acción oficial</th>
                    <th className="px-3 py-3 text-right">Hs chapa</th>
                    <th className="px-3 py-3 text-right">Paños</th>
                    <th className="px-3 py-3 text-right">Tarifa hora</th>
                    <th className="px-3 py-3 text-right">Tarifa paño</th>
                    <th className="px-3 py-3">Versión</th>
                    {isAntifraudManager ? (
                      <th className="px-3 py-3 text-right">Acciones</th>
                    ) : null}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/80">
                  {baremoLoading ? (
                    <tr>
                      <td
                        colSpan={isAntifraudManager ? 9 : 8}
                        className="px-4 py-8 text-center text-slate-400"
                      >
                        Cargando reglas oficiales de baremo CESVI…
                      </td>
                    </tr>
                  ) : baremoRules.length === 0 ? (
                    <tr>
                      <td
                        colSpan={isAntifraudManager ? 9 : 8}
                        className="px-4 py-8 text-center text-slate-400"
                      >
                        No hay reglas CESVI para los filtros seleccionados.
                      </td>
                    </tr>
                  ) : (
                    baremoRules.map((rule) => (
                      <tr
                        key={rule.id}
                        className="transition-colors hover:bg-slate-900/50"
                      >
                        <td className="px-3 py-2.5 font-medium text-slate-100">
                          {PIECE_LABELS[rule.codigo_pieza]}
                        </td>
                        <td className="px-3 py-2.5 text-slate-300">
                          {SEVERITY_LABELS[rule.severidad_dano]}
                        </td>
                        <td className="px-3 py-2.5 text-sky-300">
                          {ACTION_LABELS[rule.accion_oficial]}
                        </td>
                        <td className="px-3 py-2.5 text-right font-mono text-slate-200">
                          {rule.horas_chapa_baremo} h
                        </td>
                        <td className="px-3 py-2.5 text-right font-mono text-slate-200">
                          {rule.panos_pintura_baremo}
                        </td>
                        <td className="px-3 py-2.5 text-right font-mono text-emerald-300">
                          {formatArs(rule.tarifa_hora_chapa_ars)}
                        </td>
                        <td className="px-3 py-2.5 text-right font-mono text-emerald-300">
                          {formatArs(rule.tarifa_pano_pintura_ars)}
                        </td>
                        <td className="px-3 py-2.5">
                          <span
                            className={`inline-flex items-center rounded-full border px-2 py-0.5 font-mono text-[11px] ${
                              rule.vigente
                                ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-200"
                                : "border-slate-700 bg-slate-800 text-slate-400"
                            }`}
                          >
                            {rule.version_baremo}
                          </span>
                        </td>
                        {isAntifraudManager ? (
                          <td className="px-3 py-2.5 text-right">
                            <button
                              type="button"
                              onClick={() => openBaremoRuleModal(rule)}
                              className="inline-flex cursor-pointer items-center gap-1 rounded-md border border-slate-700 bg-slate-800 px-2.5 py-1 text-[11px] font-medium text-slate-200 hover:border-sky-500/50 hover:text-white"
                            >
                              <Pencil className="h-3 w-3" aria-hidden="true" />
                              <span>Editar</span>
                            </button>
                          </td>
                        ) : null}
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>

        {/* TabPanel 2: Repuestos OEM por VIN */}
        <div
          role="tabpanel"
          aria-labelledby="tab-oem"
          hidden={activeTab !== "oem"}
        >
          <div className="space-y-4 p-5">
            <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
              <div className="flex flex-wrap items-center gap-2.5">
                <div className="relative">
                  <Search
                    className="pointer-events-none absolute top-2.5 left-3 h-3.5 w-3.5 text-slate-400"
                    aria-hidden="true"
                  />
                  <input
                    type="search"
                    aria-label="Buscar repuesto OEM por VIN, marca o parte"
                    value={oemSearch}
                    onChange={(e) => setOemSearch(e.target.value)}
                    placeholder="Buscar VIN (ej. 8AD2C5F2), marca, parte…"
                    className="w-64 rounded-lg border border-slate-700 bg-[#0b1120] py-2 pr-3 pl-8 text-xs text-white placeholder-slate-500"
                  />
                </div>

                <select
                  aria-label="Filtrar repuestos OEM por pieza"
                  value={oemPieceFilter}
                  onChange={(e) =>
                    setOemPieceFilter(e.target.value as PieceCode | "")
                  }
                  className="rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 text-xs text-slate-200"
                >
                  <option value="">Todas las piezas (12)</option>
                  {PIECE_ENTRIES.map(([code, label]) => (
                    <option key={code} value={code}>
                      {label}
                    </option>
                  ))}
                </select>
              </div>

              {isAntifraudManager ? (
                <button
                  type="button"
                  onClick={() => openOemModal(null)}
                  className="inline-flex min-h-9 cursor-pointer items-center gap-1.5 self-start rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-500 lg:self-auto"
                >
                  <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Nuevo repuesto OEM</span>
                </button>
              ) : null}
            </div>

            {oemError ? (
              <div
                role="alert"
                className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-sm text-rose-200"
              >
                {oemError}
              </div>
            ) : null}

            <div className="table-wrapper rounded-xl border border-slate-800 bg-[#0b1120]">
              <table className="w-full min-w-[820px] text-left text-xs">
                <thead className="bg-slate-900/95 text-[11px] font-semibold tracking-wider text-slate-400 uppercase">
                  <tr>
                    <th className="px-3 py-3">Prefijo VIN</th>
                    <th className="px-3 py-3">Vehículo</th>
                    <th className="px-3 py-3">Pieza</th>
                    <th className="px-3 py-3">N° Parte OEM</th>
                    <th className="px-3 py-3">Descripción</th>
                    <th className="px-3 py-3 text-right">Precio lista ARS</th>
                    <th className="px-3 py-3">Stock</th>
                    {isAntifraudManager ? (
                      <th className="px-3 py-3 text-right">Acciones</th>
                    ) : null}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/80">
                  {oemLoading ? (
                    <tr>
                      <td
                        colSpan={isAntifraudManager ? 8 : 7}
                        className="px-4 py-8 text-center text-slate-400"
                      >
                        Cargando catálogo oficial OEM por VIN…
                      </td>
                    </tr>
                  ) : oemParts.length === 0 ? (
                    <tr>
                      <td
                        colSpan={isAntifraudManager ? 8 : 7}
                        className="px-4 py-8 text-center text-slate-400"
                      >
                        No hay repuestos OEM que coincidan con el criterio.
                      </td>
                    </tr>
                  ) : (
                    oemParts.map((part) => (
                      <tr
                        key={part.id}
                        className="transition-colors hover:bg-slate-900/50"
                      >
                        <td className="px-3 py-2.5 font-mono font-semibold text-sky-300">
                          {part.vin_prefijo_wmi_vds}
                        </td>
                        <td className="px-3 py-2.5 text-slate-200">
                          {part.marca} {part.modelo} ({part.anio})
                        </td>
                        <td className="px-3 py-2.5 text-slate-100">
                          {PIECE_LABELS[part.codigo_pieza]}
                        </td>
                        <td className="px-3 py-2.5 font-mono text-slate-300">
                          {part.numero_parte_oem}
                        </td>
                        <td className="px-3 py-2.5 text-slate-400">
                          {part.descripcion_oem}
                        </td>
                        <td className="px-3 py-2.5 text-right font-mono font-medium text-emerald-300">
                          {formatArs(part.precio_lista_oem_ars)}
                        </td>
                        <td className="px-3 py-2.5">
                          <span
                            className={`inline-flex rounded-full border px-2 py-0.5 text-[11px] font-medium ${
                              part.disponibilidad_stock
                                ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-200"
                                : "border-amber-500/40 bg-amber-500/15 text-amber-200"
                            }`}
                          >
                            {part.disponibilidad_stock
                              ? "En stock"
                              : "Demora / pedido"}
                          </span>
                        </td>
                        {isAntifraudManager ? (
                          <td className="px-3 py-2.5 text-right">
                            <button
                              type="button"
                              onClick={() => openOemModal(part)}
                              className="inline-flex cursor-pointer items-center gap-1 rounded-md border border-slate-700 bg-slate-800 px-2.5 py-1 text-[11px] font-medium text-slate-200 hover:border-sky-500/50 hover:text-white"
                            >
                              <Pencil className="h-3 w-3" aria-hidden="true" />
                              <span>Editar</span>
                            </button>
                          </td>
                        ) : null}
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>

        {/* TabPanel 3: Usuarios (GERENTE_ANTIFRAUDE) */}
        {isAntifraudManager ? (
          <div
            role="tabpanel"
            aria-labelledby="tab-users"
            hidden={activeTab !== "users"}
          >
            <div className="space-y-4 p-5">
              <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                <div className="flex items-center gap-2 text-sm font-medium text-slate-200">
                  <Users className="h-4 w-4 text-sky-400" aria-hidden="true" />
                  <span>Nómina de usuarios del tenant</span>
                </div>

                <button
                  type="button"
                  onClick={() => openUserModal(null)}
                  className="inline-flex min-h-9 cursor-pointer items-center gap-1.5 self-start rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-500 sm:self-auto"
                >
                  <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Nuevo usuario</span>
                </button>
              </div>

              {usersError ? (
                <div
                  role="alert"
                  className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-sm text-rose-200"
                >
                  {usersError}
                </div>
              ) : null}

              <div className="table-wrapper rounded-xl border border-slate-800 bg-[#0b1120]">
                <table className="w-full min-w-[720px] text-left text-xs">
                  <thead className="bg-slate-900/95 text-[11px] font-semibold tracking-wider text-slate-400 uppercase">
                    <tr>
                      <th className="px-3 py-3">Nombre</th>
                      <th className="px-3 py-3">Correo electrónico</th>
                      <th className="px-3 py-3">Rol</th>
                      <th className="px-3 py-3">Código taller</th>
                      <th className="px-3 py-3">Estado</th>
                      <th className="px-3 py-3 text-right">Acciones</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/80">
                    {usersLoading ? (
                      <tr>
                        <td
                          colSpan={6}
                          className="px-4 py-8 text-center text-slate-400"
                        >
                          Cargando usuarios habilitados…
                        </td>
                      </tr>
                    ) : adminUsers.length === 0 ? (
                      <tr>
                        <td
                          colSpan={6}
                          className="px-4 py-8 text-center text-slate-400"
                        >
                          No hay usuarios registrados en este tenant.
                        </td>
                      </tr>
                    ) : (
                      adminUsers.map((usr) => {
                        const isSelf = usr.id === currentUser.id;
                        return (
                          <tr
                            key={usr.id}
                            className="transition-colors hover:bg-slate-900/50"
                          >
                            <td className="px-3 py-2.5 font-medium text-slate-100">
                              {usr.nombre_completo}
                              {isSelf ? (
                                <span className="ml-2 text-[10px] text-sky-400">
                                  (Sesión actual)
                                </span>
                              ) : null}
                            </td>
                            <td className="px-3 py-2.5 font-mono text-slate-300">
                              {usr.email}
                            </td>
                            <td className="px-3 py-2.5">
                              <span
                                className={`inline-flex rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${getRoleBadgeClasses(usr.rol)}`}
                              >
                                {ROLE_LABELS[usr.rol]}
                              </span>
                            </td>
                            <td className="px-3 py-2.5 font-mono text-slate-300">
                              {usr.taller_codigo ?? "—"}
                            </td>
                            <td className="px-3 py-2.5">
                              <span
                                className={`inline-flex rounded-full border px-2 py-0.5 text-[11px] font-medium ${
                                  usr.activo
                                    ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-200"
                                    : "border-slate-700 bg-slate-800 text-slate-400"
                                }`}
                              >
                                {usr.activo ? "Activo" : "Inactivo"}
                              </span>
                            </td>
                            <td className="px-3 py-2.5 text-right">
                              <div className="inline-flex items-center gap-1.5">
                                <button
                                  type="button"
                                  onClick={() => openUserModal(usr)}
                                  className="inline-flex cursor-pointer items-center gap-1 rounded-md border border-slate-700 bg-slate-800 px-2.5 py-1 text-[11px] font-medium text-slate-200 hover:border-sky-500/50 hover:text-white"
                                >
                                  <Pencil
                                    className="h-3 w-3"
                                    aria-hidden="true"
                                  />
                                  <span>Editar</span>
                                </button>
                                <button
                                  type="button"
                                  disabled={isSelf || togglingUserId === usr.id}
                                  title={
                                    isSelf
                                      ? "No puede desactivar su propio usuario activo"
                                      : usr.activo
                                        ? "Desactivar acceso"
                                        : "Reactivar acceso"
                                  }
                                  onClick={() => void handleToggleUserActive(usr)}
                                  className="inline-flex cursor-pointer items-center gap-1 rounded-md border border-slate-700 bg-slate-800 px-2.5 py-1 text-[11px] font-medium text-slate-200 hover:border-amber-500/50 hover:text-white disabled:cursor-not-allowed disabled:opacity-45"
                                >
                                  {usr.activo ? (
                                    <UserX
                                      className="h-3 w-3 text-amber-300"
                                      aria-hidden="true"
                                    />
                                  ) : (
                                    <UserCheck
                                      className="h-3 w-3 text-emerald-300"
                                      aria-hidden="true"
                                    />
                                  )}
                                  <span>
                                    {usr.activo ? "Desactivar" : "Activar"}
                                  </span>
                                </button>
                              </div>
                            </td>
                          </tr>
                        );
                      })
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        ) : null}
      </div>

      {/* Modal nativo <dialog>: Regla Baremo CESVI */}
      <dialog
        ref={baremoRuleDialogRef}
        onClose={() => {
          if (baremoRuleDialogRef.current) {
            baremoRuleDialogRef.current.returnValue = "";
          }
          setRuleModalError(null);
        }}
      >
        <form
          onSubmit={(e) => void handleSaveBaremoRule(e)}
          className="space-y-4 p-6"
        >
          <div className="border-b border-slate-800 pb-3">
            <h1 className="text-base font-semibold text-white">
              {editingRule
                ? "Editar regla de baremo CESVI"
                : "Nueva regla de baremo CESVI"}
            </h1>
            <p className="mt-1 text-xs text-slate-400">
              Todos los tiempos y tarifas se validan en decimal exacto ARS.
            </p>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label
                htmlFor="modal-rule-piece"
                className="mb-1 block text-xs font-medium text-slate-300"
              >
                Pieza
              </label>
              <select
                id="modal-rule-piece"
                disabled={Boolean(editingRule)}
                value={rulePiece}
                onChange={(e) => setRulePiece(e.target.value as PieceCode)}
                className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 text-xs text-white disabled:opacity-60"
              >
                {PIECE_ENTRIES.map(([code, label]) => (
                  <option key={code} value={code}>
                    {label}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label
                htmlFor="modal-rule-severity"
                className="mb-1 block text-xs font-medium text-slate-300"
              >
                Severidad física
              </label>
              <select
                id="modal-rule-severity"
                disabled={Boolean(editingRule)}
                value={ruleSeverity}
                onChange={(e) =>
                  setRuleSeverity(e.target.value as PhysicalSeverity)
                }
                className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 text-xs text-white disabled:opacity-60"
              >
                {SEVERITY_ENTRIES.map(([code, label]) => (
                  <option key={code} value={code}>
                    {label}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label
                htmlFor="modal-rule-action"
                className="mb-1 block text-xs font-medium text-slate-300"
              >
                Acción oficial
              </label>
              <select
                id="modal-rule-action"
                value={ruleAction}
                onChange={(e) =>
                  setRuleAction(e.target.value as TechnicalAction)
                }
                className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 text-xs text-white"
              >
                {ACTION_ENTRIES.map(([code, label]) => (
                  <option key={code} value={code}>
                    {label}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label
                htmlFor="modal-rule-version"
                className="mb-1 block text-xs font-medium text-slate-300"
              >
                Versión baremo
              </label>
              <input
                id="modal-rule-version"
                type="text"
                required
                disabled={Boolean(editingRule)}
                maxLength={32}
                value={ruleVersion}
                onChange={(e) => setRuleVersion(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 text-xs text-white disabled:opacity-60"
              />
            </div>

            <div>
              <label
                htmlFor="modal-rule-horas"
                className="mb-1 block text-xs font-medium text-slate-300"
              >
                Horas de chapa
              </label>
              <input
                id="modal-rule-horas"
                type="text"
                inputMode="decimal"
                required
                value={ruleHoras}
                onChange={(e) => setRuleHoras(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 font-mono text-xs text-white"
              />
            </div>

            <div>
              <label
                htmlFor="modal-rule-panos"
                className="mb-1 block text-xs font-medium text-slate-300"
              >
                Paños de pintura
              </label>
              <input
                id="modal-rule-panos"
                type="text"
                inputMode="decimal"
                required
                value={rulePanos}
                onChange={(e) => setRulePanos(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 font-mono text-xs text-white"
              />
            </div>

            <div>
              <label
                htmlFor="modal-rule-tarifa-hora"
                className="mb-1 block text-xs font-medium text-slate-300"
              >
                Tarifa hora chapa (ARS)
              </label>
              <input
                id="modal-rule-tarifa-hora"
                type="text"
                inputMode="decimal"
                required
                value={ruleTarifaHora}
                onChange={(e) => setRuleTarifaHora(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 font-mono text-xs text-white"
              />
            </div>

            <div>
              <label
                htmlFor="modal-rule-tarifa-pano"
                className="mb-1 block text-xs font-medium text-slate-300"
              >
                Tarifa paño pintura (ARS)
              </label>
              <input
                id="modal-rule-tarifa-pano"
                type="text"
                inputMode="decimal"
                required
                value={ruleTarifaPano}
                onChange={(e) => setRuleTarifaPano(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 font-mono text-xs text-white"
              />
            </div>
          </div>

          <label className="flex cursor-pointer items-center gap-2 text-xs text-slate-200">
            <input
              type="checkbox"
              checked={ruleVigente}
              onChange={(e) => setRuleVigente(e.target.checked)}
              className="h-4 w-4 rounded border-slate-600 bg-slate-800"
            />
            <span>Regla vigente para liquidaciones</span>
          </label>

          <div>
            <label
              htmlFor="modal-rule-motivo"
              className="mb-1 block text-xs font-medium text-slate-300"
            >
              Motivo de auditoría (opcional)
            </label>
            <input
              id="modal-rule-motivo"
              type="text"
              maxLength={500}
              value={ruleMotivo}
              onChange={(e) => setRuleMotivo(e.target.value)}
              placeholder="Ej. Ajuste tabla CESVI regional"
              className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 text-xs text-white"
            />
          </div>

          {ruleModalError ? (
            <p role="alert" className="text-xs text-rose-300">
              {ruleModalError}
            </p>
          ) : null}

          <div className="flex justify-end gap-2 border-t border-slate-800 pt-3">
            <button
              type="button"
              onClick={() => baremoRuleDialogRef.current?.close()}
              className="cursor-pointer rounded-lg border border-slate-700 px-3.5 py-2 text-xs font-medium text-slate-300 hover:bg-slate-800"
            >
              Cancelar
            </button>
            <button
              type="submit"
              disabled={ruleSubmitting}
              className="cursor-pointer rounded-lg bg-sky-600 px-4 py-2 text-xs font-semibold text-white hover:bg-sky-500 disabled:opacity-50"
            >
              {ruleSubmitting ? "Guardando…" : "Guardar regla"}
            </button>
          </div>
        </form>
      </dialog>

      {/* Modal nativo <dialog>: Ajuste masivo de tarifas CESVI */}
      <dialog
        ref={bulkTariffDialogRef}
        onClose={() => {
          if (bulkTariffDialogRef.current) {
            bulkTariffDialogRef.current.returnValue = "";
          }
          setBulkError(null);
        }}
      >
        <form
          onSubmit={(e) => void handleBulkTariffSubmit(e)}
          className="space-y-4 p-6"
        >
          <div className="border-b border-slate-800 pb-3">
            <h1 className="text-base font-semibold text-white">
              Actualización masiva de tarifas CESVI
            </h1>
            <p className="mt-1 text-xs text-slate-400">
              Aplica nuevos valores ARS de mano de obra chapa y pintura sobre
              todas las reglas vigentes.
            </p>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label
                htmlFor="bulk-tarifa-hora"
                className="mb-1 block text-xs font-medium text-slate-300"
              >
                Nueva tarifa hora chapa (ARS)
              </label>
              <input
                id="bulk-tarifa-hora"
                type="text"
                inputMode="decimal"
                value={bulkHoraTariff}
                onChange={(e) => setBulkHoraTariff(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 font-mono text-xs text-white"
              />
            </div>

            <div>
              <label
                htmlFor="bulk-tarifa-pano"
                className="mb-1 block text-xs font-medium text-slate-300"
              >
                Nueva tarifa paño pintura (ARS)
              </label>
              <input
                id="bulk-tarifa-pano"
                type="text"
                inputMode="decimal"
                value={bulkPanoTariff}
                onChange={(e) => setBulkPanoTariff(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 font-mono text-xs text-white"
              />
            </div>
          </div>

          <div>
            <label
              htmlFor="bulk-version"
              className="mb-1 block text-xs font-medium text-slate-300"
            >
              Versión específica (vacío = todas las vigentes)
            </label>
            <input
              id="bulk-version"
              type="text"
              maxLength={32}
              value={bulkTargetVersion}
              onChange={(e) => setBulkTargetVersion(e.target.value)}
              placeholder="Opcional"
              className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 text-xs text-white"
            />
          </div>

          <div>
            <label
              htmlFor="bulk-motivo"
              className="mb-1 block text-xs font-medium text-slate-300"
            >
              Justificación obligatoria (mín. 5 caracteres)
            </label>
            <input
              id="bulk-motivo"
              type="text"
              required
              minLength={5}
              maxLength={500}
              value={bulkMotivo}
              onChange={(e) => setBulkMotivo(e.target.value)}
              placeholder="Ej. Actualización paritaria talleres homologados"
              className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 text-xs text-white"
            />
          </div>

          {bulkError ? (
            <p role="alert" className="text-xs text-rose-300">
              {bulkError}
            </p>
          ) : null}

          <div className="flex justify-end gap-2 border-t border-slate-800 pt-3">
            <button
              type="button"
              onClick={() => bulkTariffDialogRef.current?.close()}
              className="cursor-pointer rounded-lg border border-slate-700 px-3.5 py-2 text-xs font-medium text-slate-300 hover:bg-slate-800"
            >
              Cancelar
            </button>
            <button
              type="submit"
              disabled={bulkSubmitting}
              className="cursor-pointer rounded-lg bg-amber-600 px-4 py-2 text-xs font-semibold text-white hover:bg-amber-500 disabled:opacity-50"
            >
              {bulkSubmitting ? "Aplicando…" : "Aplicar tarifas"}
            </button>
          </div>
        </form>
      </dialog>

      {/* Modal nativo <dialog>: Repuesto OEM por VIN */}
      <dialog
        ref={oemDialogRef}
        onClose={() => {
          if (oemDialogRef.current) {
            oemDialogRef.current.returnValue = "";
          }
          setOemModalError(null);
        }}
      >
        <form
          onSubmit={(e) => void handleSaveOemPart(e)}
          className="space-y-4 p-6"
        >
          <div className="border-b border-slate-800 pb-3">
            <h1 className="text-base font-semibold text-white">
              {editingOemPart
                ? "Editar repuesto OEM por VIN"
                : "Nuevo repuesto OEM por VIN"}
            </h1>
            <p className="mt-1 text-xs text-slate-400">
              Precio lista oficial consultado por prefijo VIN (WMI + VDS).
            </p>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label
                htmlFor="modal-oem-vin"
                className="mb-1 block text-xs font-medium text-slate-300"
              >
                Prefijo VIN (8 caracteres)
              </label>
              <input
                id="modal-oem-vin"
                type="text"
                required
                disabled={Boolean(editingOemPart)}
                maxLength={8}
                minLength={8}
                value={oemVinPrefix}
                onChange={(e) => setOemVinPrefix(e.target.value.toUpperCase())}
                placeholder="Ej. 8AD2C5F2"
                className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 font-mono text-xs text-white disabled:opacity-60"
              />
            </div>

            <div>
              <label
                htmlFor="modal-oem-piece"
                className="mb-1 block text-xs font-medium text-slate-300"
              >
                Pieza
              </label>
              <select
                id="modal-oem-piece"
                disabled={Boolean(editingOemPart)}
                value={oemPiece}
                onChange={(e) => setOemPiece(e.target.value as PieceCode)}
                className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 text-xs text-white disabled:opacity-60"
              >
                {PIECE_ENTRIES.map(([code, label]) => (
                  <option key={code} value={code}>
                    {label}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label
                htmlFor="modal-oem-marca"
                className="mb-1 block text-xs font-medium text-slate-300"
              >
                Marca
              </label>
              <input
                id="modal-oem-marca"
                type="text"
                required
                value={oemMarca}
                onChange={(e) => setOemMarca(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 text-xs text-white"
              />
            </div>

            <div>
              <label
                htmlFor="modal-oem-modelo"
                className="mb-1 block text-xs font-medium text-slate-300"
              >
                Modelo
              </label>
              <input
                id="modal-oem-modelo"
                type="text"
                required
                value={oemModelo}
                onChange={(e) => setOemModelo(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 text-xs text-white"
              />
            </div>

            <div>
              <label
                htmlFor="modal-oem-anio"
                className="mb-1 block text-xs font-medium text-slate-300"
              >
                Año
              </label>
              <input
                id="modal-oem-anio"
                type="number"
                required
                min={1950}
                max={2100}
                value={oemAnio}
                onChange={(e) => setOemAnio(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 text-xs text-white"
              />
            </div>

            <div>
              <label
                htmlFor="modal-oem-partnum"
                className="mb-1 block text-xs font-medium text-slate-300"
              >
                N° Parte OEM
              </label>
              <input
                id="modal-oem-partnum"
                type="text"
                required
                value={oemPartNumber}
                onChange={(e) => setOemPartNumber(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 font-mono text-xs text-white"
              />
            </div>

            <div className="sm:col-span-2">
              <label
                htmlFor="modal-oem-desc"
                className="mb-1 block text-xs font-medium text-slate-300"
              >
                Descripción OEM
              </label>
              <input
                id="modal-oem-desc"
                type="text"
                required
                value={oemDescription}
                onChange={(e) => setOemDescription(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 text-xs text-white"
              />
            </div>

            <div>
              <label
                htmlFor="modal-oem-price"
                className="mb-1 block text-xs font-medium text-slate-300"
              >
                Precio lista OEM (ARS)
              </label>
              <input
                id="modal-oem-price"
                type="text"
                inputMode="decimal"
                required
                value={oemPrice}
                onChange={(e) => setOemPrice(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 font-mono text-xs text-white"
              />
            </div>

            <div className="flex items-end pb-2">
              <label className="flex cursor-pointer items-center gap-2 text-xs text-slate-200">
                <input
                  type="checkbox"
                  checked={oemStock}
                  onChange={(e) => setOemStock(e.target.checked)}
                  className="h-4 w-4 rounded border-slate-600 bg-slate-800"
                />
                <span>Disponibilidad inmediata en stock</span>
              </label>
            </div>
          </div>

          <div>
            <label
              htmlFor="modal-oem-motivo"
              className="mb-1 block text-xs font-medium text-slate-300"
            >
              Motivo (opcional)
            </label>
            <input
              id="modal-oem-motivo"
              type="text"
              maxLength={500}
              value={oemMotivo}
              onChange={(e) => setOemMotivo(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 text-xs text-white"
            />
          </div>

          {oemModalError ? (
            <p role="alert" className="text-xs text-rose-300">
              {oemModalError}
            </p>
          ) : null}

          <div className="flex justify-end gap-2 border-t border-slate-800 pt-3">
            <button
              type="button"
              onClick={() => oemDialogRef.current?.close()}
              className="cursor-pointer rounded-lg border border-slate-700 px-3.5 py-2 text-xs font-medium text-slate-300 hover:bg-slate-800"
            >
              Cancelar
            </button>
            <button
              type="submit"
              disabled={oemSubmitting}
              className="cursor-pointer rounded-lg bg-sky-600 px-4 py-2 text-xs font-semibold text-white hover:bg-sky-500 disabled:opacity-50"
            >
              {oemSubmitting ? "Guardando…" : "Guardar repuesto"}
            </button>
          </div>
        </form>
      </dialog>

      {/* Modal nativo <dialog>: Usuario */}
      <dialog
        ref={userDialogRef}
        onClose={() => {
          if (userDialogRef.current) {
            userDialogRef.current.returnValue = "";
          }
          setUserModalError(null);
        }}
      >
        <form
          onSubmit={(e) => void handleSaveUser(e)}
          className="space-y-4 p-6"
        >
          <div className="border-b border-slate-800 pb-3">
            <h1 className="text-base font-semibold text-white">
              {editingUser ? "Editar usuario" : "Nuevo usuario del tenant"}
            </h1>
            <p className="mt-1 text-xs text-slate-400">
              Las credenciales se protegen con hash Argon2id y nunca se registran
              en texto plano.
            </p>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="sm:col-span-2">
              <label
                htmlFor="modal-user-name"
                className="mb-1 block text-xs font-medium text-slate-300"
              >
                Nombre completo
              </label>
              <input
                id="modal-user-name"
                type="text"
                required
                minLength={2}
                value={userName}
                onChange={(e) => setUserName(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 text-xs text-white"
              />
            </div>

            <div className="sm:col-span-2">
              <label
                htmlFor="modal-user-email"
                className="mb-1 block text-xs font-medium text-slate-300"
              >
                Correo electrónico
              </label>
              <input
                id="modal-user-email"
                type="email"
                required
                disabled={Boolean(editingUser)}
                value={userEmail}
                onChange={(e) => setUserEmail(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 text-xs text-white disabled:opacity-60"
              />
            </div>

            <div>
              <label
                htmlFor="modal-user-role"
                className="mb-1 block text-xs font-medium text-slate-300"
              >
                Rol RBAC
              </label>
              <select
                id="modal-user-role"
                value={userRole}
                onChange={(e) => setUserRole(e.target.value as UserRole)}
                className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 text-xs text-white"
              >
                <option value="TALLER">Taller Homologado</option>
                <option value="PERITO_AUDITOR">Perito Auditor Senior</option>
                <option value="GERENTE_ANTIFRAUDE">Gerencia Antifraude</option>
              </select>
            </div>

            <div>
              <label
                htmlFor="modal-user-taller"
                className="mb-1 block text-xs font-medium text-slate-300"
              >
                Código de taller {userRole === "TALLER" ? "(obligatorio)" : "(N/A)"}
              </label>
              <input
                id="modal-user-taller"
                type="text"
                required={userRole === "TALLER"}
                disabled={userRole !== "TALLER"}
                value={userTallerCode}
                onChange={(e) =>
                  setUserTallerCode(e.target.value.toUpperCase())
                }
                placeholder={userRole === "TALLER" ? "Ej. TAL-CABA-02" : "—"}
                className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 font-mono text-xs text-white disabled:opacity-50"
              />
            </div>

            <div className="sm:col-span-2">
              <label
                htmlFor="modal-user-password"
                className="mb-1 block text-xs font-medium text-slate-300"
              >
                {editingUser
                  ? "Nueva contraseña (dejar vacío para mantener)"
                  : "Contraseña inicial (mín. 8 caracteres)"}
              </label>
              <input
                id="modal-user-password"
                type="password"
                required={!editingUser}
                minLength={editingUser ? undefined : 8}
                value={userPassword}
                onChange={(e) => setUserPassword(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 text-xs text-white"
              />
            </div>
          </div>

          <label className="flex cursor-pointer items-center gap-2 text-xs text-slate-200">
            <input
              type="checkbox"
              disabled={editingUser?.id === currentUser.id}
              checked={userActive}
              onChange={(e) => setUserActive(e.target.checked)}
              className="h-4 w-4 rounded border-slate-600 bg-slate-800"
            />
            <span>Usuario activo habilitado para iniciar sesión</span>
          </label>

          {editingUser ? (
            <div>
              <label
                htmlFor="modal-user-motivo"
                className="mb-1 block text-xs font-medium text-slate-300"
              >
                Motivo (opcional)
              </label>
              <input
                id="modal-user-motivo"
                type="text"
                maxLength={500}
                value={userMotivo}
                onChange={(e) => setUserMotivo(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 text-xs text-white"
              />
            </div>
          ) : null}

          {userModalError ? (
            <p role="alert" className="text-xs text-rose-300">
              {userModalError}
            </p>
          ) : null}

          <div className="flex justify-end gap-2 border-t border-slate-800 pt-3">
            <button
              type="button"
              onClick={() => userDialogRef.current?.close()}
              className="cursor-pointer rounded-lg border border-slate-700 px-3.5 py-2 text-xs font-medium text-slate-300 hover:bg-slate-800"
            >
              Cancelar
            </button>
            <button
              type="submit"
              disabled={userSubmitting}
              className="cursor-pointer rounded-lg bg-sky-600 px-4 py-2 text-xs font-semibold text-white hover:bg-sky-500 disabled:opacity-50"
            >
              {userSubmitting ? "Guardando…" : "Guardar usuario"}
            </button>
          </div>
        </form>
      </dialog>
    </div>
  );
}
