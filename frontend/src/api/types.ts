// Hand-written TypeScript shapes for /api/v1 (tasks/T001), checked field by field against the
// backend's /openapi.json on 19 Dec 2026. Decimals (temperatures, money) arrive as strings.

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

export type ErrorCode =
  | "UNAUTHENTICATED"
  | "SESSION_EXPIRED"
  | "BAD_ORIGIN"
  | "NOT_FOUND"
  | "METHOD_NOT_ALLOWED"
  | "CONFIRM_REQUIRED"
  | "ALREADY_EXISTS"
  | "ALREADY_BOOKED"
  | "INVALID_TRANSITION"
  | "NOT_IN_PROGRESS"
  | "DEVICE_INSTALLED"
  | "EDIT_CONFLICT"
  | "FILE_TOO_LARGE"
  | "VALIDATION_FAILED"
  | "NOT_A_PDF"
  | "INTERNAL_ERROR";

/** One item of error.details on a 422 (backend/app/main.py strips Pydantic's raw input). */
export interface FieldError {
  loc: (string | number)[];
  msg: string;
  type: string;
}

export interface ErrorEnvelope {
  error: { code: ErrorCode; message: string; details: unknown };
}

/** AdminProfileResponse */
export interface Admin {
  id: number;
  full_name: string;
  email: string;
}

export interface LoginInput {
  email: string;
  password: string;
}

/** CompanyResponse (GET/PATCH one company). */
export interface Company {
  id: number;
  name: string;
  contract_signed_on: string;
  contract_starts_on: string;
  contact_name: string;
  contact_phone: string;
  contact_email: string;
  contact_address: string;
  is_active: boolean;
  version: number;
  created_at: string;
  updated_at: string;
}

/** CompanyListItemResponse: the directory row adds the four counts (P003 rule 2). */
export interface CompanyListItem extends Company {
  trucks_count: number;
  drivers_count: number;
  devices_count: number;
  active_shipments_count: number;
}

export type CompanyInput = Pick<
  Company,
  | "name"
  | "contract_signed_on"
  | "contract_starts_on"
  | "contact_name"
  | "contact_phone"
  | "contact_email"
  | "contact_address"
>;

/** ContractResponse */
export interface Contract {
  id: number;
  company_id: number;
  number: string;
  contractor_name: string;
  signed_on: string;
  starts_on: string;
  ends_on: string | null;
  pdf_file_id: string;
  pdf_original_name: string;
  pdf_size_bytes: number;
  version: number;
  created_at: string;
  updated_at: string;
}

/** SubscriptionResponse (read-only, created by device installations in tasks/T007). */
export interface Subscription {
  id: number;
  company_id: number;
  installation_id: number;
  device_id: number;
  device_code: string;
  device_model: string;
  truck_id: number;
  truck_plate: string;
  starts_on: string;
  ends_on: string | null;
  monthly_amount: string | null;
  currency: string;
}

/** TruckResponse */
export interface Truck {
  id: number;
  company_id: number;
  plate: string;
  model: string | null;
  note: string | null;
  archived_at: string | null;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface TruckInput {
  plate: string;
  model: string | null;
  note: string | null;
}

/** DriverResponse */
export interface Driver {
  id: number;
  company_id: number;
  full_name: string;
  phone: string;
  archived_at: string | null;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface DriverInput {
  full_name: string;
  phone: string;
}

/** Details of a 409 CONFIRM_REQUIRED on archiving a truck or driver (tasks/T013). */
export interface ConfirmDetails {
  shipment_id: number;
  shipment_code: string;
  shipment_status: ShipmentStatus;
}

export type ShipmentStatus = "draft" | "planned" | "in_progress" | "completed" | "cancelled";

/** ShipmentResponse */
export interface Shipment {
  id: number;
  code: string;
  status: ShipmentStatus;
  company_id: number | null;
  company_name: string | null;
  company_is_active: boolean | null;
  truck_id: number | null;
  truck_plate: string | null;
  truck_archived: boolean | null;
  driver_id: number | null;
  driver_name: string | null;
  driver_archived: boolean | null;
  device_id: number | null;
  device_code: string | null;
  origin: string | null;
  destination: string | null;
  temp_min_c: string | null;
  temp_max_c: string | null;
  planned_start: string | null;
  planned_end: string | null;
  actual_start: string | null;
  actual_end: string | null;
  cancel_reason: string | null;
  cancelled_by: number | null;
  cancelled_by_name: string | null;
  cancelled_at: string | null;
  /** Set when a Draft is saved for an Inactive company (P008 rule 2). */
  warning?: string | null;
  version: number;
  created_at: string;
  updated_at: string;
}

/** ShipmentCreate / ShipmentUpdate fields. Datetimes carry their time zone. */
export interface ShipmentInput {
  company_id: number | null;
  truck_id: number | null;
  driver_id: number | null;
  origin: string | null;
  destination: string | null;
  temp_min_c: string | null;
  temp_max_c: string | null;
  planned_start: string | null;
  planned_end: string | null;
}

export interface StatusCounts {
  draft: number;
  planned: number;
  in_progress: number;
  completed: number;
  cancelled: number;
}

/** DailyShipmentStats */
export interface DayCounts extends StatusCounts {
  date: string;
}

// ---- Device stock (tasks/T006, P009) ----

/** PurchaseResponse: one single-model hardware purchase. */
export interface Purchase {
  id: number;
  purchased_on: string;
  model: string;
  quantity: number;
  registered_count: number;
  bought_by: string;
  received_by: string;
  supplier: string | null;
  total_cost: string | null;
  currency: string;
  receipt_file_id: string | null;
  receipt_original_name: string | null;
  receipt_size_bytes: number | null;
  version: number;
  created_at: string;
  updated_at: string;
}

export type DeviceStatus = "in_stock" | "installed" | "fault" | "archived";

/** DeviceResponse: the one record a device keeps from stock to truck (P009 rule 2). */
export interface Device {
  id: number;
  code: string;
  serial_number: string;
  purchase_id: number;
  model: string;
  purchased_on: string;
  purchase_quantity: number;
  status: DeviceStatus;
  fault_on: string | null;
  fault_note: string | null;
  archived_at: string | null;
  archived_by: number | null;
  company_id?: number | null;
  company_name?: string | null;
  truck_id?: number | null;
  truck_plate?: string | null;
  version: number;
  created_at: string;
  updated_at: string;
}

// ---- Installations and alerts (tasks/T007, P007, P014) ----

/** InstallationResponse: one row of a company's installation history. */
export interface Installation {
  id: number;
  company_id: number;
  truck_id: number;
  truck_plate: string;
  device_id: number;
  device_code: string;
  device_serial_number: string;
  device_model: string;
  purchase_id: number;
  purchased_on: string;
  purchase_quantity: number;
  device_status: DeviceStatus;
  installer_name: string;
  installer_phone: string;
  installed_on: string;
  end_reason: "removed" | "fault" | null;
  removed_on: string | null;
  removed_by_name: string | null;
  removed_by_phone: string | null;
  removed_at: string | null;
  created_at: string;
  updated_at: string;
}

/** AlertResponse: a device reported Fault while installed (P014). */
export interface DeviceAlert {
  id: number;
  company_id: number;
  installation_id: number;
  device_id: number;
  device_code: string;
  truck_id: number;
  truck_plate: string;
  fault_on: string;
  fault_note: string;
  status: "open" | "resolved";
  acknowledged_by: number | null;
  acknowledged_by_name: string | null;
  acknowledged_at: string | null;
  resolved_at: string | null;
  created_at: string;
  updated_at: string;
}

// ---- Activity log (tasks/T008, P013) ----

export interface ActivityLogItem {
  id: number;
  occurred_at: string;
  admin_id: number | null;
  admin_name: string | null;
  action: string;
  record_type: string;
  record_id: string;
  company_id: number | null;
  company_name: string | null;
  details: Record<string, unknown>;
}

/** ActivityLogListResponse: a page plus every option the filters can offer. */
export interface ActivityLogPage extends Page<ActivityLogItem> {
  filter_options: {
    admins: { id: number; full_name: string }[];
    companies: { id: number; name: string }[];
    actions: string[];
  };
}

// ---- Live data (tasks/T009, P011) ----

/** LiveReadingResponse for one In Progress shipment. */
export interface LiveReading {
  shipment_id: number;
  shipment_code: string;
  temp_min_c: string;
  temp_max_c: string;
  device: { id: number; code: string; serial_number: string; model: string } | null;
  reading: {
    recorded_at: string;
    latitude: string;
    longitude: string;
    temperature_c: string;
    device_status: string;
    warning_note: string | null;
  } | null;
  out_of_range: boolean;
  is_offline: boolean;
  warnings: string[];
  checked_at: string;
}

/** ActivityStatsResponse (tasks/T014). */
export interface CompanyActivity {
  window_start: string;
  window_end: string;
  shipments_by_status: StatusCounts;
  readings_out_of_limits: number;
  trucks_with_data: number;
  devices_online: number;
  devices_offline: number;
  daily: DayCounts[];
}
